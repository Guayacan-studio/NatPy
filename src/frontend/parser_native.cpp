// parser_native.cpp -- native CPython-linked AST dump (see parser_native.h).
//
// Parses source with the curated native CPython core and hand-walks CPython's
// C AST (mod_ty), serializing it to JSON text that is byte-identical to what
// tools/natpy_ast_dump.py (the out-of-process python3 `ast` bridge) produces:
//
//   - Every ast.AST node => the generic shape
//       {"kind": <class name>, "lineno": ..|null, "col_offset": ..|null,
//        "end_lineno": ..|null, "end_col_offset": ..|null,
//        "fields": { <field>: <value> ... }}
//     with fields in ast.iter_fields() (= _fields) declaration order.
//   - list      => JSON array (elements may be nodes / primitives / null).
//   - bytes     => {"__bytes__": <latin-1 decoded str>}.
//   - Ellipsis  => the string "Ellipsis".
//   - None      => null; bool => true/false; int => integer; float => number;
//                  str => string (json.dump escaping, ensure_ascii).
//   - operator / cmpop / boolop / unaryop / expr_context fields serialize as
//     AST node objects (e.g. {"kind":"Add",...,"fields":{}}), NOT as ints --
//     this matches what ast_dump.py's generic _serialize emits for the host
//     `ast` module (observed on both CPython 3.13 and 3.14).
//   - identifiers => string (NULL => null).
//
// NOTE: this walker is a *deviation* from the STEP-3 brief's "enums serialize
// as their integer value" instruction. That instruction does not hold for the
// actual reference output ast_dump.py / the `ast` module produce for parsed
// source: op/cmpop/boolop/unaryop/expr_context members are ast.AST node
// objects and therefore serialize as node objects. To hit byte-identical
// output we emit node objects for them (see the STEP-3 report).
#include "Python.h"
#include "pycore_parser.h"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <mutex>
#include <sstream>
#include <string>

#include "parser_native.h"
#include "../cli/terminal.h"

// Defined in cpython_glue/stubs.c.
extern "C" int natpy_cpython_bootstrap(void);
extern "C" int natpy_cpython_init_interpreter(void);

namespace natpy::frontend {

namespace {

// ---------------------------------------------------------------------------
// Per-thread interpreter state for parallel S1 native parsing
// (docs/04-compiler-internals/pipeline.md's parallelism plan).
//
// natpy_cpython_bootstrap() runs exactly once, process-wide, and leaves its
// one main interpreter's thread state current on whichever thread happens to
// call it first (the "boot thread"). A CPython interpreter's GIL only
// protects against other threads sharing *that same* interpreter, so a
// second thread calling into the native bridge against the main
// interpreter would still serialize behind (or race with, absent explicit
// locking) the first. Instead, every thread OTHER than the boot thread gets
// its own subinterpreter with its own independent GIL
// (Py_NewInterpreterFromConfig + PyInterpreterConfig_OWN_GIL, PEP 684) --
// created lazily on that thread's first native parse call and reused for
// every subsequent one, so N worker threads parse in genuine parallel
// instead of contending on one process-global GIL.
//
// No explicit Py_EndInterpreter() teardown: natpy is a one-shot batch
// compiler process, worker threads live for the process's whole run, and
// process exit reclaims everything -- matching the existing bootstrap's own
// lack of a Py_FinalizeEx() call for the main interpreter.
std::once_flag g_boot_once;
int g_boot_result = 0;
thread_local bool g_is_boot_thread = false;
thread_local bool g_has_worker_interpreter = false;

// Guards Py_NewInterpreterFromConfig itself, NOT the parsing that follows.
// PEP 684 gives each subinterpreter its own independent GIL for genuinely
// parallel *use*, but interpreter *creation* still walks CPython's
// process-global runtime state (new_interpreter(), _PyExc_InitTypes(),
// init_static_exctypes(), _PyBuiltins_AddExceptions() -- all confirmed by a
// ThreadSanitizer run of this exact race) to populate the static builtin
// exception-type table shared by every interpreter in the process. Two
// threads calling Py_NewInterpreterFromConfig at the same moment race on
// that shared table with no synchronization of their own, which can leave
// one interpreter's view of a builtin exception type's __init__ silently
// malformed -- reproduced for real as tests/cases/exceptions.py's
// super().__init__(msg) losing its argument, but only at aggregate-fixture
// scale (S1's parallel_for over 100+ modules is what actually spins up
// enough concurrent first-parse threads to hit the race window; a 2-3
// module fixture never allocates enough worker threads to collide).
// Serializing only the create call (not the parse work after it) keeps this
// thread-local-interpreter design's whole point -- N threads parsing in
// genuine parallel -- intact; each thread still pays this cost at most once.
std::mutex g_interp_create_mutex;

int ensure_bootstrapped() {
    std::call_once(g_boot_once, [] {
        g_boot_result = natpy_cpython_bootstrap();
        if (g_boot_result >= 0) {
            // This thread now holds the main interpreter's thread state as
            // "current" (Py_InitializeFromConfig binds it) -- reuse it
            // directly rather than spinning up a redundant subinterpreter.
            g_is_boot_thread = true;
        }
    });
    return g_boot_result;
}

// Ensures the calling thread has a CPython thread state current to parse
// against, with the state natpy_cpython_init_interpreter() installs (no
// interpreter of this bridge gets one from CPython itself). Returns false
// (with `err` set) only on genuine subinterpreter-creation failure or when
// that state cannot be allocated.
bool ensure_thread_interpreter(std::string& err) {
    if (!g_is_boot_thread && !g_has_worker_interpreter) {
        PyInterpreterConfig config = _PyInterpreterConfig_INIT;  // gil = PyInterpreterConfig_OWN_GIL
        PyThreadState* tstate = nullptr;
        PyStatus status;
        {
            std::lock_guard<std::mutex> guard(g_interp_create_mutex);
            status = Py_NewInterpreterFromConfig(&tstate, &config);
        }
        if (PyStatus_Exception(status)) {
            err = (status.err_msg != nullptr) ? status.err_msg : "Py_NewInterpreterFromConfig failed";
            return false;
        }
        g_has_worker_interpreter = true;
    }
    if (natpy_cpython_init_interpreter() < 0) {
        PyErr_Clear();
        err = "cannot allocate the interpreter's parser state";
        return false;
    }
    return true;
}

// ---------------------------------------------------------------------------
// Minimal JSON text writer (produces text the src/frontend/json.cpp parser
// can round-trip: valid JSON with standard escapes + \uXXXX / surrogate pairs).
// ---------------------------------------------------------------------------
class J {
public:
    std::string s;

    void raw(const char* t) { s += t; }
    void raw(const std::string& t) { s += t; }
    void ch(char c) { s.push_back(c); }

    void key(const char* k) { ch('"'); s += k; raw("\":"); }
};

// Applies Python's json.dump string escaping to a single code point.
void emit_escaped_codepoint(J& w, uint32_t cp) {
    char buf[16];
    switch (cp) {
        case '"': w.raw("\\\""); break;
        case '\\': w.raw("\\\\"); break;
        case '\b': w.raw("\\b"); break;
        case '\f': w.raw("\\f"); break;
        case '\n': w.raw("\\n"); break;
        case '\r': w.raw("\\r"); break;
        case '\t': w.raw("\\t"); break;
        default:
            if (cp < 0x20) {
                std::snprintf(buf, sizeof buf, "\\u%04x", cp);
                w.raw(buf);
            } else if (cp < 0x80) {
                w.ch(static_cast<char>(cp));
            } else if (cp < 0x10000) {
                std::snprintf(buf, sizeof buf, "\\u%04x", cp);
                w.raw(buf);
            } else {
                // Astral: emit a UTF-16 surrogate pair, as ensure_ascii does.
                uint32_t v = cp - 0x10000;
                std::snprintf(buf, sizeof buf, "\\u%04x\\u%04x",
                              0xD800 + (v >> 10), 0xDC00 + (v & 0x3FF));
                w.raw(buf);
            }
    }
}

// Escapes the code points of a str object into a JSON string body (no
// surrounding quotes), read from the object itself rather than from a UTF-8
// encoding of it: a str may hold a lone surrogate (the literal for U+D800 is
// legal Python), which has no UTF-8 encoding, and json.dump's ensure_ascii
// writes it as its own \u escape, as emit_escaped_codepoint does. The length
// comes from the object, so an embedded NUL is kept too.
void emit_escaped_unicode(J& w, PyObject* str) {
    const int kind = PyUnicode_KIND(str);
    const void* data = PyUnicode_DATA(str);
    const Py_ssize_t length = PyUnicode_GET_LENGTH(str);
    for (Py_ssize_t i = 0; i < length; ++i) {
        emit_escaped_codepoint(w, PyUnicode_READ(kind, data, i));
    }
}

// Latin-1 (byte -> code point 1:1, so every byte is already a code point).
void emit_escaped_latin1(J& w, const char* bytes, size_t len) {
    for (size_t i = 0; i < len; ++i) {
        emit_escaped_codepoint(w, static_cast<unsigned char>(bytes[i]));
    }
}

void write_json_ascii(J& w, const char* ascii) {
    w.ch('"');
    emit_escaped_latin1(w, ascii, std::strlen(ascii));
    w.ch('"');
}

void write_json_int(J& w, int64_t v) {
    w.s += std::to_string(v);
}

void write_json_null(J& w) { w.raw("null"); }

// Replicates Python's json.dump default separators (', ', ': ') by inserting a
// space after every ',' and ':' that appears outside a JSON string literal.
// String bodies contain no raw '"' (all quotes are emitted escaped as \", so
// toggling on unescaped '"' correctly tracks string boundaries).
std::string json_dump_spacing(const std::string& json) {
    std::string out;
    out.reserve(json.size() + json.size() / 8);
    bool in_string = false;
    bool escaped = false;
    for (char c : json) {
        out.push_back(c);
        if (in_string) {
            if (escaped) {
                escaped = false;
            } else if (c == '\\') {
                escaped = true;
            } else if (c == '"') {
                in_string = false;
            }
        } else {
            if (c == '"') {
                in_string = true;
            } else if (c == ',' || c == ':') {
                out.push_back(' ');
            }
        }
    }
    return out;
}

// ---------------------------------------------------------------------------
// Forward declarations
// ---------------------------------------------------------------------------
void serialize_expr(J& w, expr_ty e);
void serialize_stmt_seq(J& w, asdl_stmt_seq* seq);
void serialize_arguments(J& w, arguments_ty a);
void serialize_arg(J& w, arg_ty a);
void serialize_arg_or_null(J& w, arg_ty a);
void serialize_type_param_seq(J& w, asdl_type_param_seq* seq);
void serialize_pattern(J& w, pattern_ty p);
void serialize_comprehension_seq(J& w, asdl_comprehension_seq* seq);
void serialize_expr_seq(J& w, asdl_expr_seq* seq, bool nullable_items);
void serialize_identifier_seq(J& w, asdl_identifier_seq* seq);
void serialize_int_seq(J& w, asdl_int_seq* seq);
void serialize_match_case_seq(J& w, asdl_match_case_seq* seq);
void serialize_pattern_seq(J& w, asdl_pattern_seq* seq);
void write_nullable_pattern(J& w, pattern_ty p);
void write_nullable_expr(J& w, expr_ty e);

// ---------------------------------------------------------------------------
// Node-kind -> Python class name, and node-object emission for enum singletons
// ---------------------------------------------------------------------------
void write_singleton(J& w, const char* kind) {
    w.raw("{\"kind\":\"");
    w.raw(kind);
    w.raw("\",\"lineno\":null,\"col_offset\":null,\"end_lineno\":null,"
          "\"end_col_offset\":null,\"fields\":{}}");
}

void write_expr_context(J& w, expr_context_ty ctx) {
    const char* name = "Load";
    if (ctx == Store) name = "Store";
    else if (ctx == Del) name = "Del";
    write_singleton(w, name);
}

void write_boolop(J& w, boolop_ty op) {
    write_singleton(w, op == And ? "And" : "Or");
}

void write_unaryop(J& w, unaryop_ty op) {
    switch (op) {
        case Invert: write_singleton(w, "Invert"); break;
        case Not: write_singleton(w, "Not"); break;
        case UAdd: write_singleton(w, "UAdd"); break;
        case USub: write_singleton(w, "USub"); break;
        default: write_singleton(w, "USub"); break;
    }
}

void write_operator(J& w, operator_ty op) {
    switch (op) {
        case Add: write_singleton(w, "Add"); break;
        case Sub: write_singleton(w, "Sub"); break;
        case Mult: write_singleton(w, "Mult"); break;
        case MatMult: write_singleton(w, "MatMult"); break;
        case Div: write_singleton(w, "Div"); break;
        case Mod: write_singleton(w, "Mod"); break;
        case Pow: write_singleton(w, "Pow"); break;
        case LShift: write_singleton(w, "LShift"); break;
        case RShift: write_singleton(w, "RShift"); break;
        case BitOr: write_singleton(w, "BitOr"); break;
        case BitXor: write_singleton(w, "BitXor"); break;
        case BitAnd: write_singleton(w, "BitAnd"); break;
        case FloorDiv: write_singleton(w, "FloorDiv"); break;
        default: write_singleton(w, "Add"); break;
    }
}

void write_cmpop(J& w, cmpop_ty op) {
    switch (op) {
        case Eq: write_singleton(w, "Eq"); break;
        case NotEq: write_singleton(w, "NotEq"); break;
        case Lt: write_singleton(w, "Lt"); break;
        case LtE: write_singleton(w, "LtE"); break;
        case Gt: write_singleton(w, "Gt"); break;
        case GtE: write_singleton(w, "GtE"); break;
        case Is: write_singleton(w, "Is"); break;
        case IsNot: write_singleton(w, "IsNot"); break;
        case In: write_singleton(w, "In"); break;
        case NotIn: write_singleton(w, "NotIn"); break;
        default: write_singleton(w, "Eq"); break;
    }
}

// ---------------------------------------------------------------------------
// Span writing helpers.
//
// Nodes carrying the four span ints: stmt, expr, excepthandler, arg, keyword,
// alias, pattern, type_param -- all read from their struct's lineno fields.
// Nodes without spans (Module/mod, arguments, comprehension, withitem,
// match_case, type_ignore) and enum singletons emit null for all four.
// ---------------------------------------------------------------------------
#define WRITE_SPAN_FIELDS(w, node)                                        \
    do {                                                                  \
        (w).key("lineno"); write_json_int((w), (node)->lineno);           \
        (w).ch(','); (w).key("col_offset"); write_json_int((w), (node)->col_offset); \
        (w).ch(','); (w).key("end_lineno"); write_json_int((w), (node)->end_lineno); \
        (w).ch(','); (w).key("end_col_offset"); write_json_int((w), (node)->end_col_offset); \
        (w).ch(',');                                                      \
    } while (0)

#define WRITE_NULL_SPAN_FIELDS(w)                                         \
    do {                                                                  \
        (w).key("lineno"); write_json_null((w));                          \
        (w).ch(','); (w).key("col_offset"); write_json_null((w));         \
        (w).ch(','); (w).key("end_lineno"); write_json_null((w));         \
        (w).ch(','); (w).key("end_col_offset"); write_json_null((w));     \
        (w).ch(',');                                                      \
    } while (0)

#define NODE_HEADER(w, kind, node)                                        \
    do {                                                                  \
        (w).raw("{\"kind\":\""); (w).raw((kind));                         \
        (w).raw("\","); WRITE_SPAN_FIELDS((w), (node));                   \
        (w).key("fields"); (w).ch('{');                                   \
    } while (0)

#define NODE_HEADER_NULLSPAN(w, kind)                                     \
    do {                                                                  \
        (w).raw("{\"kind\":\""); (w).raw((kind));                         \
        (w).raw("\","); WRITE_NULL_SPAN_FIELDS((w));                      \
        (w).key("fields"); (w).ch('{');                                   \
    } while (0)

#define NODE_FOOTER(w) (w).raw("}}")

// ---------------------------------------------------------------------------
// Primitives
// ---------------------------------------------------------------------------
// A str object (an identifier, a Constant.value string, a message) as a JSON
// string; null for NULL.
void write_string_pyobject(J& w, PyObject* str) {
    if (str == nullptr || !PyUnicode_Check(str)) { write_json_null(w); return; }
    w.ch('"');
    emit_escaped_unicode(w, str);
    w.ch('"');
}

void write_identifier(J& w, PyObject* id) { write_string_pyobject(w, id); }

// Thrown by the Constant_kind case below and caught in dump_ast_json_native,
// mirroring tools/natpy_ast_dump.py's _find_non_finite_float_literal (same
// deliberate NatPy-vs-CPython deviation, same reason: a bare `Infinity`/
// `NaN` JSON token -- what this bridge's own float serialization would
// otherwise emit -- is not valid JSON to the C++ consumer's strict parser,
// so this must be caught before serialization ever writes one, not after).
struct NonFiniteFloatLiteral {
    int lineno;
    int col_offset;
};

// Constant.value classification -- mirrors ast_dump.py _serialize primitives.
void write_constant_value(J& w, PyObject* value) {
    if (value == nullptr) { write_json_null(w); return; }
    if (value == Py_None) { write_json_null(w); return; }
    if (value == Py_Ellipsis) { write_json_ascii(w, "Ellipsis"); return; }
    if (PyBool_Check(value)) { w.raw(Py_IsTrue(value) ? "true" : "false"); return; }
    if (PyLong_Check(value)) {
        PyObject* s = PyObject_Str(value);
        if (s) {
            const char* utf8 = PyUnicode_AsUTF8(s);
            if (utf8) w.raw(utf8);   // valid JSON int literal
            Py_DECREF(s);
        }
        return;
    }
    if (PyFloat_Check(value)) {
        PyObject* s = PyObject_Str(value);  // repr-like, matches json.dump
        if (s) {
            const char* utf8 = PyUnicode_AsUTF8(s);
            if (utf8) w.raw(utf8);
            Py_DECREF(s);
        }
        return;
    }
    if (PyBytes_Check(value)) {
        // {"__bytes__": <latin-1 decoded str>}
        char* data = PyBytes_AS_STRING(value);
        Py_ssize_t n = PyBytes_GET_SIZE(value);
        w.raw("{\"__bytes__\":\"");
        emit_escaped_latin1(w, data, static_cast<size_t>(n));
        w.raw("\"}");
        return;
    }
    if (PyUnicode_Check(value)) {
        write_string_pyobject(w, value);
        return;
    }
    // A complex constant (the python bridge's json.dump would crash on one) or
    // any other object: its repr as a JSON string.
    PyObject* r = PyObject_Repr(value);
    write_string_pyobject(w, r);
    Py_XDECREF(r);
}

// ---------------------------------------------------------------------------
// Lists
// ---------------------------------------------------------------------------
void begin_list(J& w) { w.ch('['); }
void end_list(J& w) { w.ch(']'); }

void serialize_expr_seq(J& w, asdl_expr_seq* seq, bool nullable_items) {
    begin_list(w);
    if (seq) {
        for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
            if (i) w.ch(',');
            expr_ty e = (expr_ty)asdl_seq_GET(seq, i);
            if (nullable_items && e == nullptr) write_json_null(w);
            else serialize_expr(w, e);
        }
    }
    end_list(w);
}

void serialize_identifier_seq(J& w, asdl_identifier_seq* seq) {
    begin_list(w);
    if (seq) {
        for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
            if (i) w.ch(',');
            write_identifier(w, (PyObject*)asdl_seq_GET(seq, i));
        }
    }
    end_list(w);
}

void serialize_int_seq(J& w, asdl_int_seq* seq) {
    begin_list(w);
    if (seq) {
        for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
            if (i) w.ch(',');
            write_cmpop(w, (cmpop_ty)asdl_seq_GET(seq, i));
        }
    }
    end_list(w);
}

// ---------------------------------------------------------------------------
// arguments / arg / keyword / alias / withitem / comprehension / match_case
// ---------------------------------------------------------------------------
void serialize_arguments(J& w, arguments_ty a) {
    NODE_HEADER_NULLSPAN(w, "arguments");
    if (a) {
        bool first = true;
        auto sep = [&]() { if (!first) w.ch(','); first = false; };

        sep(); w.key("posonlyargs");
        { begin_list(w); if (a->posonlyargs) for (Py_ssize_t i = 0; i < asdl_seq_LEN(a->posonlyargs); ++i) { if (i) w.ch(','); serialize_arg(w, (arg_ty)asdl_seq_GET(a->posonlyargs, i)); } end_list(w); }
        sep(); w.key("args");
        { begin_list(w); if (a->args) for (Py_ssize_t i = 0; i < asdl_seq_LEN(a->args); ++i) { if (i) w.ch(','); serialize_arg(w, (arg_ty)asdl_seq_GET(a->args, i)); } end_list(w); }
        sep(); w.key("vararg"); serialize_arg_or_null(w, a->vararg);
        sep(); w.key("kwonlyargs");
        { begin_list(w); if (a->kwonlyargs) for (Py_ssize_t i = 0; i < asdl_seq_LEN(a->kwonlyargs); ++i) { if (i) w.ch(','); serialize_arg(w, (arg_ty)asdl_seq_GET(a->kwonlyargs, i)); } end_list(w); }
        sep(); w.key("kw_defaults"); serialize_expr_seq(w, a->kw_defaults, /*nullable=*/true);
        sep(); w.key("kwarg"); serialize_arg_or_null(w, a->kwarg);
        sep(); w.key("defaults"); serialize_expr_seq(w, a->defaults, /*nullable=*/false);
    }
    NODE_FOOTER(w);
}

void serialize_arg(J& w, arg_ty a) {
    NODE_HEADER(w, "arg", a);
    bool first = true;
    auto sep = [&]() { if (!first) w.ch(','); first = false; };
    sep(); w.key("arg"); write_identifier(w, a->arg);
    sep(); w.key("annotation"); write_nullable_expr(w, a->annotation);
    sep(); w.key("type_comment"); write_string_pyobject(w, a->type_comment);
    NODE_FOOTER(w);
}

void serialize_keyword(J& w, keyword_ty k) {
    NODE_HEADER(w, "keyword", k);
    w.key("arg"); write_identifier(w, k->arg);   // NULL for **kwargs
    w.ch(',');
    w.key("value"); serialize_expr(w, k->value);
    NODE_FOOTER(w);
}

void serialize_alias(J& w, alias_ty a) {
    NODE_HEADER(w, "alias", a);
    w.key("name"); write_identifier(w, a->name);
    w.ch(',');
    w.key("asname"); write_identifier(w, a->asname);
    NODE_FOOTER(w);
}

void serialize_arg_or_null(J& w, arg_ty a) {
    if (a) serialize_arg(w, a); else write_json_null(w);
}

// ---------------------------------------------------------------------------
// Expressions
// ---------------------------------------------------------------------------
void serialize_expr(J& w, expr_ty e) {
    if (!e) { write_json_null(w); return; }
    switch (e->kind) {
        case BoolOp_kind: {
            NODE_HEADER(w, "BoolOp", e);
            w.key("op"); write_boolop(w, e->v.BoolOp.op);
            w.ch(',');
            w.key("values"); serialize_expr_seq(w, e->v.BoolOp.values, false);
            NODE_FOOTER(w);
            break;
        }
        case NamedExpr_kind: {
            NODE_HEADER(w, "NamedExpr", e);
            w.key("target"); serialize_expr(w, e->v.NamedExpr.target);
            w.ch(',');
            w.key("value"); serialize_expr(w, e->v.NamedExpr.value);
            NODE_FOOTER(w);
            break;
        }
        case BinOp_kind: {
            NODE_HEADER(w, "BinOp", e);
            w.key("left"); serialize_expr(w, e->v.BinOp.left);
            w.ch(',');
            w.key("op"); write_operator(w, e->v.BinOp.op);
            w.ch(',');
            w.key("right"); serialize_expr(w, e->v.BinOp.right);
            NODE_FOOTER(w);
            break;
        }
        case UnaryOp_kind: {
            NODE_HEADER(w, "UnaryOp", e);
            w.key("op"); write_unaryop(w, e->v.UnaryOp.op);
            w.ch(',');
            w.key("operand"); serialize_expr(w, e->v.UnaryOp.operand);
            NODE_FOOTER(w);
            break;
        }
        case Lambda_kind: {
            NODE_HEADER(w, "Lambda", e);
            w.key("args"); serialize_arguments(w, e->v.Lambda.args);
            w.ch(',');
            w.key("body"); serialize_expr(w, e->v.Lambda.body);
            NODE_FOOTER(w);
            break;
        }
        case IfExp_kind: {
            NODE_HEADER(w, "IfExp", e);
            w.key("test"); serialize_expr(w, e->v.IfExp.test);
            w.ch(',');
            w.key("body"); serialize_expr(w, e->v.IfExp.body);
            w.ch(',');
            w.key("orelse"); serialize_expr(w, e->v.IfExp.orelse);
            NODE_FOOTER(w);
            break;
        }
        case Dict_kind: {
            NODE_HEADER(w, "Dict", e);
            w.key("keys"); serialize_expr_seq(w, e->v.Dict.keys, /*nullable=*/true);
            w.ch(',');
            w.key("values"); serialize_expr_seq(w, e->v.Dict.values, false);
            NODE_FOOTER(w);
            break;
        }
        case Set_kind: {
            NODE_HEADER(w, "Set", e);
            w.key("elts"); serialize_expr_seq(w, e->v.Set.elts, false);
            NODE_FOOTER(w);
            break;
        }
        case ListComp_kind: {
            NODE_HEADER(w, "ListComp", e);
            w.key("elt"); serialize_expr(w, e->v.ListComp.elt);
            w.ch(',');
            w.key("generators"); serialize_comprehension_seq(w, e->v.ListComp.generators);
            NODE_FOOTER(w);
            break;
        }
        case SetComp_kind: {
            NODE_HEADER(w, "SetComp", e);
            w.key("elt"); serialize_expr(w, e->v.SetComp.elt);
            w.ch(',');
            w.key("generators"); serialize_comprehension_seq(w, e->v.SetComp.generators);
            NODE_FOOTER(w);
            break;
        }
        case DictComp_kind: {
            NODE_HEADER(w, "DictComp", e);
            w.key("key"); serialize_expr(w, e->v.DictComp.key);
            w.ch(',');
            w.key("value"); serialize_expr(w, e->v.DictComp.value);
            w.ch(',');
            w.key("generators"); serialize_comprehension_seq(w, e->v.DictComp.generators);
            NODE_FOOTER(w);
            break;
        }
        case GeneratorExp_kind: {
            NODE_HEADER(w, "GeneratorExp", e);
            w.key("elt"); serialize_expr(w, e->v.GeneratorExp.elt);
            w.ch(',');
            w.key("generators"); serialize_comprehension_seq(w, e->v.GeneratorExp.generators);
            NODE_FOOTER(w);
            break;
        }
        case Await_kind: {
            NODE_HEADER(w, "Await", e);
            w.key("value"); serialize_expr(w, e->v.Await.value);
            NODE_FOOTER(w);
            break;
        }
        case Yield_kind: {
            NODE_HEADER(w, "Yield", e);
            w.key("value"); write_nullable_expr(w, e->v.Yield.value);
            NODE_FOOTER(w);
            break;
        }
        case YieldFrom_kind: {
            NODE_HEADER(w, "YieldFrom", e);
            w.key("value"); serialize_expr(w, e->v.YieldFrom.value);
            NODE_FOOTER(w);
            break;
        }
        case Compare_kind: {
            NODE_HEADER(w, "Compare", e);
            w.key("left"); serialize_expr(w, e->v.Compare.left);
            w.ch(',');
            w.key("ops"); serialize_int_seq(w, e->v.Compare.ops);
            w.ch(',');
            w.key("comparators"); serialize_expr_seq(w, e->v.Compare.comparators, false);
            NODE_FOOTER(w);
            break;
        }
        case Call_kind: {
            NODE_HEADER(w, "Call", e);
            w.key("func"); serialize_expr(w, e->v.Call.func);
            w.ch(',');
            w.key("args"); serialize_expr_seq(w, e->v.Call.args, false);
            w.ch(',');
            w.key("keywords");
            { begin_list(w); if (e->v.Call.keywords) for (Py_ssize_t i = 0; i < asdl_seq_LEN(e->v.Call.keywords); ++i) { if (i) w.ch(','); serialize_keyword(w, (keyword_ty)asdl_seq_GET(e->v.Call.keywords, i)); } end_list(w); }
            NODE_FOOTER(w);
            break;
        }
        case FormattedValue_kind: {
            NODE_HEADER(w, "FormattedValue", e);
            w.key("value"); serialize_expr(w, e->v.FormattedValue.value);
            w.ch(',');
            w.key("conversion"); write_json_int(w, e->v.FormattedValue.conversion);
            w.ch(',');
            w.key("format_spec"); write_nullable_expr(w, e->v.FormattedValue.format_spec);
            NODE_FOOTER(w);
            break;
        }
        case JoinedStr_kind: {
            NODE_HEADER(w, "JoinedStr", e);
            w.key("values"); serialize_expr_seq(w, e->v.JoinedStr.values, false);
            NODE_FOOTER(w);
            break;
        }
        case TemplateStr_kind: {
            NODE_HEADER(w, "TemplateStr", e);
            w.key("values"); serialize_expr_seq(w, e->v.TemplateStr.values, false);
            NODE_FOOTER(w);
            break;
        }
        case Constant_kind: {
            // A source-level float literal token that overflows to +/-inf
            // (e.g. `1e400`) -- `ast.parse` never constant-folds arithmetic
            // (`1e300 * 1e300` stays a BinOp of two finite Constants), so
            // a non-finite Constant.value can only come from the literal
            // token itself overflowing; `-1e400` is UnaryOp(USub,
            // Constant(inf)), so the Constant here is always the positive
            // value regardless of the written sign. See
            // NonFiniteFloatLiteral's own comment above.
            if (PyFloat_Check(e->v.Constant.value) && !std::isfinite(PyFloat_AS_DOUBLE(e->v.Constant.value))) {
                throw NonFiniteFloatLiteral{e->lineno, e->col_offset};
            }
            NODE_HEADER(w, "Constant", e);
            w.key("value"); write_constant_value(w, e->v.Constant.value);
            w.ch(',');
            w.key("kind"); write_string_pyobject(w, e->v.Constant.kind);
            NODE_FOOTER(w);
            break;
        }
        case Attribute_kind: {
            NODE_HEADER(w, "Attribute", e);
            w.key("value"); serialize_expr(w, e->v.Attribute.value);
            w.ch(',');
            w.key("attr"); write_identifier(w, e->v.Attribute.attr);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.Attribute.ctx);
            NODE_FOOTER(w);
            break;
        }
        case Subscript_kind: {
            NODE_HEADER(w, "Subscript", e);
            w.key("value"); serialize_expr(w, e->v.Subscript.value);
            w.ch(',');
            w.key("slice"); serialize_expr(w, e->v.Subscript.slice);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.Subscript.ctx);
            NODE_FOOTER(w);
            break;
        }
        case Starred_kind: {
            NODE_HEADER(w, "Starred", e);
            w.key("value"); serialize_expr(w, e->v.Starred.value);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.Starred.ctx);
            NODE_FOOTER(w);
            break;
        }
        case Name_kind: {
            NODE_HEADER(w, "Name", e);
            w.key("id"); write_identifier(w, e->v.Name.id);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.Name.ctx);
            NODE_FOOTER(w);
            break;
        }
        case List_kind: {
            NODE_HEADER(w, "List", e);
            w.key("elts"); serialize_expr_seq(w, e->v.List.elts, false);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.List.ctx);
            NODE_FOOTER(w);
            break;
        }
        case Tuple_kind: {
            NODE_HEADER(w, "Tuple", e);
            w.key("elts"); serialize_expr_seq(w, e->v.Tuple.elts, false);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.Tuple.ctx);
            NODE_FOOTER(w);
            break;
        }
        case Slice_kind: {
            NODE_HEADER(w, "Slice", e);
            w.key("lower"); write_nullable_expr(w, e->v.Slice.lower);
            w.ch(',');
            w.key("upper"); write_nullable_expr(w, e->v.Slice.upper);
            w.ch(',');
            w.key("step"); write_nullable_expr(w, e->v.Slice.step);
            NODE_FOOTER(w);
            break;
        }
        case Interpolation_kind: {
            // t-string interpolation; not expected in fixtures, but avoid
            // crashing. Serialize the value similarly to FormattedValue would,
            // marking kind so the JSON stays valid.
            NODE_HEADER(w, "Interpolation", e);
            w.key("value"); serialize_expr(w, e->v.Interpolation.value);
            w.ch(',');
            w.key("str"); write_string_pyobject(w, e->v.Interpolation.str);
            w.ch(',');
            w.key("conversion"); write_json_int(w, e->v.Interpolation.conversion);
            w.ch(',');
            w.key("format_spec"); write_nullable_expr(w, e->v.Interpolation.format_spec);
            NODE_FOOTER(w);
            break;
        }
        default:
            // Unknown expr kind -- keep the JSON well-formed.
            NODE_HEADER_NULLSPAN(w, "UnknownExpr");
            NODE_FOOTER(w);
            break;
    }
}

void write_nullable_expr(J& w, expr_ty e) {
    if (e) serialize_expr(w, e); else write_json_null(w);
}

// ---------------------------------------------------------------------------
// comprehension / withitem / excepthandler
// ---------------------------------------------------------------------------
void serialize_comprehension(J& w, comprehension_ty c) {
    NODE_HEADER_NULLSPAN(w, "comprehension");
    w.key("target"); serialize_expr(w, c->target);
    w.ch(',');
    w.key("iter"); serialize_expr(w, c->iter);
    w.ch(',');
    w.key("ifs"); serialize_expr_seq(w, c->ifs, false);
    w.ch(',');
    w.key("is_async"); write_json_int(w, c->is_async);
    NODE_FOOTER(w);
}

void serialize_comprehension_seq(J& w, asdl_comprehension_seq* seq) {
    begin_list(w);
    if (seq) for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
        if (i) w.ch(',');
        serialize_comprehension(w, (comprehension_ty)asdl_seq_GET(seq, i));
    }
    end_list(w);
}

void serialize_withitem(J& w, withitem_ty item) {
    NODE_HEADER_NULLSPAN(w, "withitem");
    w.key("context_expr"); serialize_expr(w, item->context_expr);
    w.ch(',');
    w.key("optional_vars"); write_nullable_expr(w, item->optional_vars);
    NODE_FOOTER(w);
}

void serialize_withitem_seq(J& w, asdl_withitem_seq* seq) {
    begin_list(w);
    if (seq) for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
        if (i) w.ch(',');
        serialize_withitem(w, (withitem_ty)asdl_seq_GET(seq, i));
    }
    end_list(w);
}

void serialize_excepthandler(J& w, excepthandler_ty h) {
    NODE_HEADER(w, "ExceptHandler", h);
    w.key("type"); write_nullable_expr(w, h->v.ExceptHandler.type);
    w.ch(',');
    w.key("name"); write_identifier(w, h->v.ExceptHandler.name);
    w.ch(',');
    w.key("body"); serialize_stmt_seq(w, h->v.ExceptHandler.body);
    NODE_FOOTER(w);
}

void serialize_excepthandler_seq(J& w, asdl_excepthandler_seq* seq) {
    begin_list(w);
    if (seq) for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
        if (i) w.ch(',');
        serialize_excepthandler(w, (excepthandler_ty)asdl_seq_GET(seq, i));
    }
    end_list(w);
}

// ---------------------------------------------------------------------------
// Statements
// ---------------------------------------------------------------------------
void serialize_stmt(J& w, stmt_ty s);

void serialize_stmt_seq(J& w, asdl_stmt_seq* seq) {
    begin_list(w);
    if (seq) for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
        if (i) w.ch(',');
        serialize_stmt(w, (stmt_ty)asdl_seq_GET(seq, i));
    }
    end_list(w);
}

void serialize_stmt(J& w, stmt_ty s) {
    switch (s->kind) {
        case FunctionDef_kind:
        case AsyncFunctionDef_kind: {
            NODE_HEADER(w, s->kind == FunctionDef_kind ? "FunctionDef" : "AsyncFunctionDef", s);
            w.key("name"); write_identifier(w, s->v.FunctionDef.name);
            w.ch(',');
            w.key("args"); serialize_arguments(w, s->v.FunctionDef.args);
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.FunctionDef.body);
            w.ch(',');
            w.key("decorator_list"); serialize_expr_seq(w, s->v.FunctionDef.decorator_list, false);
            w.ch(',');
            w.key("returns"); write_nullable_expr(w, s->v.FunctionDef.returns);
            w.ch(',');
            w.key("type_comment"); write_string_pyobject(w, s->v.FunctionDef.type_comment);
            w.ch(',');
            w.key("type_params"); serialize_type_param_seq(w, s->v.FunctionDef.type_params);
            NODE_FOOTER(w);
            break;
        }
        case ClassDef_kind: {
            NODE_HEADER(w, "ClassDef", s);
            w.key("name"); write_identifier(w, s->v.ClassDef.name);
            w.ch(',');
            w.key("bases"); serialize_expr_seq(w, s->v.ClassDef.bases, false);
            w.ch(',');
            w.key("keywords");
            { begin_list(w); if (s->v.ClassDef.keywords) for (Py_ssize_t i = 0; i < asdl_seq_LEN(s->v.ClassDef.keywords); ++i) { if (i) w.ch(','); serialize_keyword(w, (keyword_ty)asdl_seq_GET(s->v.ClassDef.keywords, i)); } end_list(w); }
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.ClassDef.body);
            w.ch(',');
            w.key("decorator_list"); serialize_expr_seq(w, s->v.ClassDef.decorator_list, false);
            w.ch(',');
            w.key("type_params"); serialize_type_param_seq(w, s->v.ClassDef.type_params);
            NODE_FOOTER(w);
            break;
        }
        case Return_kind: {
            NODE_HEADER(w, "Return", s);
            w.key("value"); write_nullable_expr(w, s->v.Return.value);
            NODE_FOOTER(w);
            break;
        }
        case Delete_kind: {
            NODE_HEADER(w, "Delete", s);
            w.key("targets"); serialize_expr_seq(w, s->v.Delete.targets, false);
            NODE_FOOTER(w);
            break;
        }
        case Assign_kind: {
            NODE_HEADER(w, "Assign", s);
            w.key("targets"); serialize_expr_seq(w, s->v.Assign.targets, false);
            w.ch(',');
            w.key("value"); serialize_expr(w, s->v.Assign.value);
            w.ch(',');
            w.key("type_comment"); write_string_pyobject(w, s->v.Assign.type_comment);
            NODE_FOOTER(w);
            break;
        }
        case TypeAlias_kind: {
            NODE_HEADER(w, "TypeAlias", s);
            w.key("name"); serialize_expr(w, s->v.TypeAlias.name);
            w.ch(',');
            w.key("type_params"); serialize_type_param_seq(w, s->v.TypeAlias.type_params);
            w.ch(',');
            w.key("value"); serialize_expr(w, s->v.TypeAlias.value);
            NODE_FOOTER(w);
            break;
        }
        case AugAssign_kind: {
            NODE_HEADER(w, "AugAssign", s);
            w.key("target"); serialize_expr(w, s->v.AugAssign.target);
            w.ch(',');
            w.key("op"); write_operator(w, s->v.AugAssign.op);
            w.ch(',');
            w.key("value"); serialize_expr(w, s->v.AugAssign.value);
            NODE_FOOTER(w);
            break;
        }
        case AnnAssign_kind: {
            NODE_HEADER(w, "AnnAssign", s);
            w.key("target"); serialize_expr(w, s->v.AnnAssign.target);
            w.ch(',');
            w.key("annotation"); serialize_expr(w, s->v.AnnAssign.annotation);
            w.ch(',');
            w.key("value"); write_nullable_expr(w, s->v.AnnAssign.value);
            w.ch(',');
            w.key("simple"); write_json_int(w, s->v.AnnAssign.simple);
            NODE_FOOTER(w);
            break;
        }
        case For_kind:
        case AsyncFor_kind: {
            NODE_HEADER(w, s->kind == For_kind ? "For" : "AsyncFor", s);
            w.key("target"); serialize_expr(w, s->v.For.target);
            w.ch(',');
            w.key("iter"); serialize_expr(w, s->v.For.iter);
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.For.body);
            w.ch(',');
            w.key("orelse"); serialize_stmt_seq(w, s->v.For.orelse);
            w.ch(',');
            w.key("type_comment"); write_string_pyobject(w, s->v.For.type_comment);
            NODE_FOOTER(w);
            break;
        }
        case While_kind: {
            NODE_HEADER(w, "While", s);
            w.key("test"); serialize_expr(w, s->v.While.test);
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.While.body);
            w.ch(',');
            w.key("orelse"); serialize_stmt_seq(w, s->v.While.orelse);
            NODE_FOOTER(w);
            break;
        }
        case If_kind: {
            NODE_HEADER(w, "If", s);
            w.key("test"); serialize_expr(w, s->v.If.test);
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.If.body);
            w.ch(',');
            w.key("orelse"); serialize_stmt_seq(w, s->v.If.orelse);
            NODE_FOOTER(w);
            break;
        }
        case With_kind:
        case AsyncWith_kind: {
            NODE_HEADER(w, s->kind == With_kind ? "With" : "AsyncWith", s);
            w.key("items"); serialize_withitem_seq(w, s->v.With.items);
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.With.body);
            w.ch(',');
            w.key("type_comment"); write_string_pyobject(w, s->v.With.type_comment);
            NODE_FOOTER(w);
            break;
        }
        case Match_kind: {
            NODE_HEADER(w, "Match", s);
            w.key("subject"); serialize_expr(w, s->v.Match.subject);
            w.ch(',');
            w.key("cases"); serialize_match_case_seq(w, s->v.Match.cases);
            NODE_FOOTER(w);
            break;
        }
        case Raise_kind: {
            NODE_HEADER(w, "Raise", s);
            w.key("exc"); write_nullable_expr(w, s->v.Raise.exc);
            w.ch(',');
            w.key("cause"); write_nullable_expr(w, s->v.Raise.cause);
            NODE_FOOTER(w);
            break;
        }
        case Try_kind:
        case TryStar_kind: {
            NODE_HEADER(w, s->kind == Try_kind ? "Try" : "TryStar", s);
            w.key("body"); serialize_stmt_seq(w, s->v.Try.body);
            w.ch(',');
            w.key("handlers"); serialize_excepthandler_seq(w, s->v.Try.handlers);
            w.ch(',');
            w.key("orelse"); serialize_stmt_seq(w, s->v.Try.orelse);
            w.ch(',');
            w.key("finalbody"); serialize_stmt_seq(w, s->v.Try.finalbody);
            NODE_FOOTER(w);
            break;
        }
        case Assert_kind: {
            NODE_HEADER(w, "Assert", s);
            w.key("test"); serialize_expr(w, s->v.Assert.test);
            w.ch(',');
            w.key("msg"); write_nullable_expr(w, s->v.Assert.msg);
            NODE_FOOTER(w);
            break;
        }
        case Import_kind: {
            NODE_HEADER(w, "Import", s);
            w.key("names");
            { begin_list(w); if (s->v.Import.names) for (Py_ssize_t i = 0; i < asdl_seq_LEN(s->v.Import.names); ++i) { if (i) w.ch(','); serialize_alias(w, (alias_ty)asdl_seq_GET(s->v.Import.names, i)); } end_list(w); }
            NODE_FOOTER(w);
            break;
        }
        case ImportFrom_kind: {
            NODE_HEADER(w, "ImportFrom", s);
            w.key("module"); write_string_pyobject(w, s->v.ImportFrom.module);
            w.ch(',');
            w.key("names");
            { begin_list(w); if (s->v.ImportFrom.names) for (Py_ssize_t i = 0; i < asdl_seq_LEN(s->v.ImportFrom.names); ++i) { if (i) w.ch(','); serialize_alias(w, (alias_ty)asdl_seq_GET(s->v.ImportFrom.names, i)); } end_list(w); }
            w.ch(',');
            w.key("level"); write_json_int(w, s->v.ImportFrom.level);
            NODE_FOOTER(w);
            break;
        }
        case Global_kind: {
            NODE_HEADER(w, "Global", s);
            w.key("names"); serialize_identifier_seq(w, s->v.Global.names);
            NODE_FOOTER(w);
            break;
        }
        case Nonlocal_kind: {
            NODE_HEADER(w, "Nonlocal", s);
            w.key("names"); serialize_identifier_seq(w, s->v.Nonlocal.names);
            NODE_FOOTER(w);
            break;
        }
        case Expr_kind: {
            NODE_HEADER(w, "Expr", s);
            w.key("value"); serialize_expr(w, s->v.Expr.value);
            NODE_FOOTER(w);
            break;
        }
        case Pass_kind: {
            NODE_HEADER(w, "Pass", s);
            NODE_FOOTER(w);
            break;
        }
        case Break_kind: {
            NODE_HEADER(w, "Break", s);
            NODE_FOOTER(w);
            break;
        }
        case Continue_kind: {
            NODE_HEADER(w, "Continue", s);
            NODE_FOOTER(w);
            break;
        }
        default: {
            NODE_HEADER_NULLSPAN(w, "UnknownStmt");
            NODE_FOOTER(w);
            break;
        }
    }
}

// ---------------------------------------------------------------------------
// match_case / pattern / type_param / type_ignore
// ---------------------------------------------------------------------------
void serialize_match_case(J& w, match_case_ty m) {
    NODE_HEADER_NULLSPAN(w, "match_case");
    w.key("pattern"); serialize_pattern(w, m->pattern);
    w.ch(',');
    w.key("guard"); write_nullable_expr(w, m->guard);
    w.ch(',');
    w.key("body"); serialize_stmt_seq(w, m->body);
    NODE_FOOTER(w);
}

void serialize_match_case_seq(J& w, asdl_match_case_seq* seq) {
    begin_list(w);
    if (seq) for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
        if (i) w.ch(',');
        serialize_match_case(w, (match_case_ty)asdl_seq_GET(seq, i));
    }
    end_list(w);
}

void serialize_pattern(J& w, pattern_ty p) {
    switch (p->kind) {
        case MatchValue_kind: {
            NODE_HEADER(w, "MatchValue", p);
            w.key("value"); serialize_expr(w, p->v.MatchValue.value);
            NODE_FOOTER(w);
            break;
        }
        case MatchSingleton_kind: {
            NODE_HEADER(w, "MatchSingleton", p);
            w.key("value"); write_constant_value(w, p->v.MatchSingleton.value);
            NODE_FOOTER(w);
            break;
        }
        case MatchSequence_kind: {
            NODE_HEADER(w, "MatchSequence", p);
            w.key("patterns"); serialize_pattern_seq(w, p->v.MatchSequence.patterns);
            NODE_FOOTER(w);
            break;
        }
        case MatchMapping_kind: {
            NODE_HEADER(w, "MatchMapping", p);
            w.key("keys"); serialize_expr_seq(w, p->v.MatchMapping.keys, false);
            w.ch(',');
            w.key("patterns"); serialize_pattern_seq(w, p->v.MatchMapping.patterns);
            w.ch(',');
            w.key("rest"); write_identifier(w, p->v.MatchMapping.rest);
            NODE_FOOTER(w);
            break;
        }
        case MatchClass_kind: {
            NODE_HEADER(w, "MatchClass", p);
            w.key("cls"); serialize_expr(w, p->v.MatchClass.cls);
            w.ch(',');
            w.key("patterns"); serialize_pattern_seq(w, p->v.MatchClass.patterns);
            w.ch(',');
            w.key("kwd_attrs"); serialize_identifier_seq(w, p->v.MatchClass.kwd_attrs);
            w.ch(',');
            w.key("kwd_patterns"); serialize_pattern_seq(w, p->v.MatchClass.kwd_patterns);
            NODE_FOOTER(w);
            break;
        }
        case MatchStar_kind: {
            NODE_HEADER(w, "MatchStar", p);
            w.key("name"); write_identifier(w, p->v.MatchStar.name);
            NODE_FOOTER(w);
            break;
        }
        case MatchAs_kind: {
            NODE_HEADER(w, "MatchAs", p);
            w.key("pattern"); write_nullable_pattern(w, p->v.MatchAs.pattern);
            w.ch(',');
            w.key("name"); write_identifier(w, p->v.MatchAs.name);
            NODE_FOOTER(w);
            break;
        }
        case MatchOr_kind: {
            NODE_HEADER(w, "MatchOr", p);
            w.key("patterns"); serialize_pattern_seq(w, p->v.MatchOr.patterns);
            NODE_FOOTER(w);
            break;
        }
        default: {
            NODE_HEADER_NULLSPAN(w, "UnknownPattern");
            NODE_FOOTER(w);
            break;
        }
    }
}

void serialize_pattern_seq(J& w, asdl_pattern_seq* seq) {
    begin_list(w);
    if (seq) for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
        if (i) w.ch(',');
        serialize_pattern(w, (pattern_ty)asdl_seq_GET(seq, i));
    }
    end_list(w);
}

void write_nullable_pattern(J& w, pattern_ty p) {
    if (p) serialize_pattern(w, p); else write_json_null(w);
}

void serialize_type_param(J& w, type_param_ty t) {
    switch (t->kind) {
        case TypeVar_kind: {
            NODE_HEADER(w, "TypeVar", t);
            w.key("name"); write_identifier(w, t->v.TypeVar.name);
            w.ch(',');
            w.key("bound"); write_nullable_expr(w, t->v.TypeVar.bound);
            w.ch(',');
            w.key("default_value"); write_nullable_expr(w, t->v.TypeVar.default_value);
            NODE_FOOTER(w);
            break;
        }
        case ParamSpec_kind: {
            NODE_HEADER(w, "ParamSpec", t);
            w.key("name"); write_identifier(w, t->v.ParamSpec.name);
            w.ch(',');
            w.key("default_value"); write_nullable_expr(w, t->v.ParamSpec.default_value);
            NODE_FOOTER(w);
            break;
        }
        case TypeVarTuple_kind: {
            NODE_HEADER(w, "TypeVarTuple", t);
            w.key("name"); write_identifier(w, t->v.TypeVarTuple.name);
            w.ch(',');
            w.key("default_value"); write_nullable_expr(w, t->v.TypeVarTuple.default_value);
            NODE_FOOTER(w);
            break;
        }
        default: {
            NODE_HEADER_NULLSPAN(w, "UnknownTypeParam");
            NODE_FOOTER(w);
            break;
        }
    }
}

void serialize_type_param_seq(J& w, asdl_type_param_seq* seq) {
    begin_list(w);
    if (seq) for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
        if (i) w.ch(',');
        serialize_type_param(w, (type_param_ty)asdl_seq_GET(seq, i));
    }
    end_list(w);
}

void serialize_type_ignore_seq(J& w, asdl_type_ignore_seq* seq) {
    begin_list(w);
    if (seq) for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
        if (i) w.ch(',');
        type_ignore_ty t = (type_ignore_ty)asdl_seq_GET(seq, i);
        NODE_HEADER_NULLSPAN(w, "TypeIgnore");
        w.key("lineno"); write_json_int(w, t->v.TypeIgnore.lineno);
        w.ch(',');
        w.key("tag"); write_string_pyobject(w, t->v.TypeIgnore.tag);
        NODE_FOOTER(w);
    }
    end_list(w);
}

// ---------------------------------------------------------------------------
// Module / top level
// ---------------------------------------------------------------------------
void serialize_mod(J& w, mod_ty mod) {
    if (mod->kind != Module_kind) {
        // Only Py_file_input (a Module) is produced by this bridge's parse.
        NODE_HEADER_NULLSPAN(w, "UnknownMod");
        NODE_FOOTER(w);
        return;
    }
    NODE_HEADER_NULLSPAN(w, "Module");
    w.key("body"); serialize_stmt_seq(w, mod->v.Module.body);
    w.ch(',');
    w.key("type_ignores"); serialize_type_ignore_seq(w, mod->v.Module.type_ignores);
    NODE_FOOTER(w);
}

// ---------------------------------------------------------------------------
// Error JSON (SyntaxError shape), matching ast_dump.py exactly:
//   {"error":"SyntaxError","message":<msg>,"lineno":<int|null>,"col_offset":<int|null>}\n
// ---------------------------------------------------------------------------
void fetch_exc_attr_and_decref(PyObject* exc, const char* name, J& w, bool* wrote) {
    PyObject* attr = PyObject_GetAttrString(exc, name);
    if (attr) {
        *wrote = true;
        if (attr == Py_None) {
            write_json_null(w);
        } else if (PyLong_Check(attr)) {
            PyObject* s = PyObject_Str(attr);
            const char* utf8 = s ? PyUnicode_AsUTF8(s) : nullptr;
            if (utf8) w.raw(utf8);
            Py_XDECREF(s);
        } else if (PyUnicode_Check(attr)) {
            write_string_pyobject(w, attr);
        } else {
            write_json_null(w);
        }
        Py_DECREF(attr);
    } else {
        PyErr_Clear();
    }
}

std::string syntax_error_json(PyObject* exc) {
    J w;
    w.raw("{\"error\":\"SyntaxError\",\"message\":");
    PyObject* msg = PyObject_GetAttrString(exc, "msg");
    if (msg == nullptr || !PyUnicode_Check(msg)) {
        // Not a SyntaxError (a MemoryError past the parser's nesting limit, ...): its type and text.
        PyErr_Clear();
        Py_XDECREF(msg);
        PyObject* text = PyObject_Str(exc);
        const bool has_text = text != nullptr && PyUnicode_GetLength(text) > 0;
        msg = has_text ? PyUnicode_FromFormat("%s: %U", Py_TYPE(exc)->tp_name, text)
                       : PyUnicode_FromString(Py_TYPE(exc)->tp_name);
        Py_XDECREF(text);
        if (msg == nullptr) PyErr_Clear();
    }
    write_string_pyobject(w, msg);
    Py_XDECREF(msg);
    bool wrote;
    w.raw(",\"lineno\":");
    wrote = false;
    fetch_exc_attr_and_decref(exc, "lineno", w, &wrote);
    if (!wrote) write_json_null(w);
    w.raw(",\"col_offset\":");
    wrote = false;
    fetch_exc_attr_and_decref(exc, "offset", w, &wrote);
    if (!wrote) write_json_null(w);
    w.raw("}\n");
    return json_dump_spacing(w.s);
}

// {"error":"OverflowError","message":<msg>,"lineno":<int>,"col_offset":<int>}
// -- thrown as NonFiniteFloatLiteral from the Constant_kind case above,
// caught in dump_ast_json_native. Message text matches
// tools/natpy_ast_dump.py's _find_non_finite_float_literal handling
// verbatim, so the two bridges are indistinguishable to the diagnostic
// consumer (parser.cpp) and to whoever reads the resulting error.
std::string overflow_error_json(const NonFiniteFloatLiteral& err) {
    J w;
    w.raw("{\"error\":\"OverflowError\",\"message\":\"float literal overflows to "
          "inf, which is not representable as a finite float; NatPy rejects a "
          "non-finite float literal at compile time (unlike CPython, where "
          "e.g. 1e400 == inf silently) -- construct the value at runtime "
          "instead, e.g. float(\\\"1e400\\\")\",\"lineno\":");
    write_json_int(w, err.lineno);
    w.raw(",\"col_offset\":");
    write_json_int(w, err.col_offset);
    w.raw("}\n");
    return json_dump_spacing(w.s);
}

// Returns false only on a genuine open/read failure -- a real, empty (0-byte)
// source file is a valid, successfully-read empty module, not a failure, and
// must not be conflated with one via an empty-string sentinel (a Python
// package's `__init__.py` is conventionally 0 bytes).
bool read_source_file(const std::string& path, std::string& out) {
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        return false;
    }
    std::ostringstream ss;
    ss << in.rdbuf();
    out = ss.str();
    return true;
}

}  // namespace

std::string dump_ast_json_native(const std::string& source_path, bool verbose) {
    if (verbose) {
        const std::string line = cli::decorate_log_line("native AST dump: " + source_path, cli::terminal_style()) + "\n";
        std::fputs(line.c_str(), stderr);
    }

    int boot = ensure_bootstrapped();
    if (boot < 0) {
        return "{\"error\":\"SyntaxError\",\"message\":\"native bootstrap "
               "failed\",\"lineno\":null,\"col_offset\":null}\n";
    }
    std::string thread_err;
    if (!ensure_thread_interpreter(thread_err)) {
        return "{\"error\":\"SyntaxError\",\"message\":\"native subinterpreter "
               "creation failed: " +
               thread_err + "\",\"lineno\":null,\"col_offset\":null}\n";
    }
    // Every return leaves this thread's interpreter with no exception set: the
    // parser of the next module on this thread would take one for its own.
    struct ClearPendingException {
        ~ClearPendingException() { PyErr_Clear(); }
    } clear_pending_exception;

    std::string source;
    if (!read_source_file(source_path, source)) {
        // Match the subprocess bridge's read-failure behavior is an exit-2
        // stderr message, but a native function has no exit code; produce a
        // well-formed error JSON so callers can detect the failure. A
        // genuinely empty file is NOT a failure here -- source stays "" and
        // falls through to parse as an empty module.
        return "{\"error\":\"SyntaxError\",\"message\":\"could not read "
               "source\",\"lineno\":null,\"col_offset\":null}\n";
    }

    PyArena* arena = _PyArena_New();
    if (arena == nullptr) {
        return "{\"error\":\"SyntaxError\",\"message\":\"arena alloc "
               "failed\",\"lineno\":null,\"col_offset\":null}\n";
    }

    // Not _PyCompilerFlags_INIT: that macro expands to a C99
    // designated-initializer compound literal ((PyCompilerFlags){.cf_flags
    // = ...}), valid C tolerated by Clang/GCC as a C++ extension but a hard
    // MSVC error (C4576, "non-standard explicit type conversion syntax").
    // Field-by-field init is standard C++ and produces the identical value.
    PyCompilerFlags flags{};
    flags.cf_flags = 0;
    flags.cf_feature_version = PY_MINOR_VERSION;
    // The parser only quotes the file name in error messages. natpy's paths
    // are UTF-8, but a POSIX file name may be any bytes (and a Windows that
    // ignores natpy.exe's UTF-8 code page manifest spells paths in its ANSI
    // code page), so undecodable bytes become U+FFFD instead of an error.
    PyObject* filename = PyUnicode_DecodeUTF8(source_path.data(),
                                              (Py_ssize_t)source_path.size(), "replace");
    if (filename == nullptr) {
        _PyArena_Free(arena);
        return "{\"error\":\"SyntaxError\",\"message\":\"filename alloc "
               "failed\",\"lineno\":null,\"col_offset\":null}\n";
    }

    mod_ty mod = _PyParser_ASTFromString(source.data(), filename, Py_file_input,
                                         &flags, arena);
    Py_DECREF(filename);

    if (mod == nullptr) {
        PyObject* exc = PyErr_GetRaisedException();
        _PyArena_Free(arena);
        if (exc == nullptr) {
            return "{\"error\":\"SyntaxError\",\"message\":\"parse "
                   "failed\",\"lineno\":null,\"col_offset\":null}\n";
        }
        std::string result = syntax_error_json(exc);
        Py_DECREF(exc);
        return result;
    }

    J w;
    try {
        serialize_mod(w, mod);
    } catch (const NonFiniteFloatLiteral& err) {
        _PyArena_Free(arena);
        return overflow_error_json(err);
    }
    w.ch('\n');
    _PyArena_Free(arena);
    return json_dump_spacing(w.s);
}

}  // namespace natpy::frontend
