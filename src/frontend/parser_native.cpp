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
#include <memory>
#include <mutex>
#include <sstream>
#include <stdexcept>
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
thread_local bool g_has_interpreter = false;

// Every CPython call checked here fails only when memory runs out; parse_module reports it.
void require(bool ok, const char* what) {
    if (!ok) throw std::runtime_error(std::string("CPython could not ") + what);
}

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

// Gives the calling thread a CPython thread state to parse against, with the state natpy_cpython_init_interpreter()
// installs (no interpreter of this bridge gets one from CPython itself).
void ensure_thread_interpreter() {
    std::call_once(g_boot_once, [] {
        require(natpy_cpython_bootstrap() >= 0, "start");
        // Py_InitializeFromConfig leaves the main interpreter's thread state current on this thread.
        g_has_interpreter = true;
    });
    if (!g_has_interpreter) {
        PyInterpreterConfig config = _PyInterpreterConfig_INIT;  // gil = PyInterpreterConfig_OWN_GIL
        PyThreadState* tstate = nullptr;
        std::lock_guard<std::mutex> guard(g_interp_create_mutex);
        require(!PyStatus_Exception(Py_NewInterpreterFromConfig(&tstate, &config)), "create a subinterpreter");
        g_has_interpreter = true;
    }
    require(natpy_cpython_init_interpreter() >= 0, "allocate the parser's state");
}

// ---------------------------------------------------------------------------
// Minimal JSON text writer (produces text the src/frontend/json.cpp parser
// can round-trip: valid JSON with standard escapes + \uXXXX / surrogate pairs).
// ---------------------------------------------------------------------------
class J {
public:
    std::string s;

    void raw(const char* t) { s += t; }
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
void serialize_stmt(J& w, stmt_ty s);
void serialize_pattern(J& w, pattern_ty p);

// ---------------------------------------------------------------------------
// Node-kind -> Python class name, and node-object emission for enum singletons
// ---------------------------------------------------------------------------
void write_singleton(J& w, const char* kind) {
    w.raw("{\"kind\":\"");
    w.raw(kind);
    w.raw("\",\"lineno\":null,\"col_offset\":null,\"end_lineno\":null,"
          "\"end_col_offset\":null,\"fields\":{}}");
}

// Each table is in the order of its enum in pycore_ast.h, whose first value is 1.
void write_expr_context(J& w, expr_context_ty ctx) {
    static const char* const kNames[] = {"Load", "Store", "Del"};
    write_singleton(w, kNames[ctx - Load]);
}

void write_boolop(J& w, boolop_ty op) {
    static const char* const kNames[] = {"And", "Or"};
    write_singleton(w, kNames[op - And]);
}

void write_unaryop(J& w, unaryop_ty op) {
    static const char* const kNames[] = {"Invert", "Not", "UAdd", "USub"};
    write_singleton(w, kNames[op - Invert]);
}

void write_operator(J& w, operator_ty op) {
    static const char* const kNames[] = {"Add",    "Sub",    "Mult",  "MatMult", "Div",    "Mod",     "Pow",
                                         "LShift", "RShift", "BitOr", "BitXor",  "BitAnd", "FloorDiv"};
    write_singleton(w, kNames[op - Add]);
}

void write_cmpop(J& w, cmpop_ty op) {
    static const char* const kNames[] = {"Eq", "NotEq", "Lt", "LtE", "Gt", "GtE", "Is", "IsNot", "In", "NotIn"};
    write_singleton(w, kNames[op - Eq]);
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
    if (str == nullptr) { write_json_null(w); return; }
    w.ch('"');
    emit_escaped_unicode(w, str);
    w.ch('"');
}

void write_identifier(J& w, PyObject* id) { write_string_pyobject(w, id); }

// Thrown for a literal NatPy has no value for, and caught in dump_ast_json_native. A float that overflows is
// rejected as tools/natpy_ast_dump.py's _find_non_finite_float_literal does: `ast.parse` never folds arithmetic, so
// only the literal token itself (`1e400`) can be infinite, and JSON has no way to write it.
struct UnsupportedLiteral {
    const char* error;
    const char* message;
    int lineno;
    int col_offset;
};

void check_literal(expr_ty e) {
    PyObject* value = e->v.Constant.value;
    if (PyFloat_Check(value) && !std::isfinite(PyFloat_AS_DOUBLE(value))) {
        throw UnsupportedLiteral{"OverflowError",
                                 "float literal overflows to inf, which is not representable as a finite float; NatPy "
                                 "rejects a non-finite float literal at compile time (unlike CPython, where e.g. "
                                 "1e400 == inf silently) -- construct the value at runtime instead, e.g. "
                                 "float(\"1e400\")",
                                 e->lineno, e->col_offset};
    }
    if (PyComplex_Check(value)) {
        throw UnsupportedLiteral{"SyntaxError", "complex numbers are not supported", e->lineno, e->col_offset};
    }
}

// Constant.value classification -- mirrors ast_dump.py _serialize primitives.
void write_constant_value(J& w, PyObject* value) {
    if (value == Py_None) {
        write_json_null(w);
    } else if (value == Py_Ellipsis) {
        write_json_ascii(w, "Ellipsis");
    } else if (PyBool_Check(value)) {
        w.raw(value == Py_True ? "true" : "false");
    } else if (PyLong_Check(value) || PyFloat_Check(value)) {
        PyObject* text = PyObject_Str(value);  // repr-like, matches json.dump
        require(text != nullptr, "print a number");
        w.raw(PyUnicode_AsUTF8(text));
        Py_DECREF(text);
    } else if (PyBytes_Check(value)) {
        // {"__bytes__": <latin-1 decoded str>}
        w.raw("{\"__bytes__\":\"");
        emit_escaped_latin1(w, PyBytes_AS_STRING(value), static_cast<size_t>(PyBytes_GET_SIZE(value)));
        w.raw("\"}");
    } else {
        write_string_pyobject(w, value);
    }
}

// ---------------------------------------------------------------------------
// Lists
// ---------------------------------------------------------------------------
// Any of CPython's sequences, NULL for an empty one, each element written by `write`.
template <typename Seq, typename Write>
void serialize_seq(J& w, const Seq* seq, Write write) {
    w.ch('[');
    for (Py_ssize_t i = 0; i < asdl_seq_LEN(seq); ++i) {
        if (i > 0) w.ch(',');
        write(w, asdl_seq_GET(seq, i));
    }
    w.ch(']');
}

void serialize_expr_seq(J& w, asdl_expr_seq* seq) { serialize_seq(w, seq, serialize_expr); }
void serialize_stmt_seq(J& w, asdl_stmt_seq* seq) { serialize_seq(w, seq, serialize_stmt); }
void serialize_pattern_seq(J& w, asdl_pattern_seq* seq) { serialize_seq(w, seq, serialize_pattern); }
void serialize_identifier_seq(J& w, asdl_identifier_seq* seq) {
    serialize_seq(w, seq, [](J& out, void* name) { write_identifier(out, static_cast<PyObject*>(name)); });
}

// ---------------------------------------------------------------------------
// arguments / arg / keyword / alias / withitem / comprehension / match_case
// ---------------------------------------------------------------------------
void serialize_arg(J& w, arg_ty a) {
    if (a == nullptr) { write_json_null(w); return; }
    NODE_HEADER(w, "arg", a);
    w.key("arg"); write_identifier(w, a->arg);
    w.ch(',');
    w.key("annotation"); serialize_expr(w, a->annotation);
    w.ch(',');
    w.key("type_comment"); write_string_pyobject(w, a->type_comment);
    NODE_FOOTER(w);
}

void serialize_arguments(J& w, arguments_ty a) {
    NODE_HEADER_NULLSPAN(w, "arguments");
    w.key("posonlyargs"); serialize_seq(w, a->posonlyargs, serialize_arg);
    w.ch(',');
    w.key("args"); serialize_seq(w, a->args, serialize_arg);
    w.ch(',');
    w.key("vararg"); serialize_arg(w, a->vararg);
    w.ch(',');
    w.key("kwonlyargs"); serialize_seq(w, a->kwonlyargs, serialize_arg);
    w.ch(',');
    w.key("kw_defaults"); serialize_expr_seq(w, a->kw_defaults);
    w.ch(',');
    w.key("kwarg"); serialize_arg(w, a->kwarg);
    w.ch(',');
    w.key("defaults"); serialize_expr_seq(w, a->defaults);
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

void serialize_comprehension(J& w, comprehension_ty c) {
    NODE_HEADER_NULLSPAN(w, "comprehension");
    w.key("target"); serialize_expr(w, c->target);
    w.ch(',');
    w.key("iter"); serialize_expr(w, c->iter);
    w.ch(',');
    w.key("ifs"); serialize_expr_seq(w, c->ifs);
    w.ch(',');
    w.key("is_async"); write_json_int(w, c->is_async);
    NODE_FOOTER(w);
}

void serialize_comprehension_seq(J& w, asdl_comprehension_seq* seq) { serialize_seq(w, seq, serialize_comprehension); }

// ---------------------------------------------------------------------------
// Expressions
// ---------------------------------------------------------------------------
void serialize_expr(J& w, expr_ty e) {
    if (e == nullptr) { write_json_null(w); return; }  // an optional child, a hole of `kw_defaults` or `keys`
    switch (e->kind) {
        case BoolOp_kind:
            NODE_HEADER(w, "BoolOp", e);
            w.key("op"); write_boolop(w, e->v.BoolOp.op);
            w.ch(',');
            w.key("values"); serialize_expr_seq(w, e->v.BoolOp.values);
            break;
        case NamedExpr_kind:
            NODE_HEADER(w, "NamedExpr", e);
            w.key("target"); serialize_expr(w, e->v.NamedExpr.target);
            w.ch(',');
            w.key("value"); serialize_expr(w, e->v.NamedExpr.value);
            break;
        case BinOp_kind:
            NODE_HEADER(w, "BinOp", e);
            w.key("left"); serialize_expr(w, e->v.BinOp.left);
            w.ch(',');
            w.key("op"); write_operator(w, e->v.BinOp.op);
            w.ch(',');
            w.key("right"); serialize_expr(w, e->v.BinOp.right);
            break;
        case UnaryOp_kind:
            NODE_HEADER(w, "UnaryOp", e);
            w.key("op"); write_unaryop(w, e->v.UnaryOp.op);
            w.ch(',');
            w.key("operand"); serialize_expr(w, e->v.UnaryOp.operand);
            break;
        case Lambda_kind:
            NODE_HEADER(w, "Lambda", e);
            w.key("args"); serialize_arguments(w, e->v.Lambda.args);
            w.ch(',');
            w.key("body"); serialize_expr(w, e->v.Lambda.body);
            break;
        case IfExp_kind:
            NODE_HEADER(w, "IfExp", e);
            w.key("test"); serialize_expr(w, e->v.IfExp.test);
            w.ch(',');
            w.key("body"); serialize_expr(w, e->v.IfExp.body);
            w.ch(',');
            w.key("orelse"); serialize_expr(w, e->v.IfExp.orelse);
            break;
        case Dict_kind:
            NODE_HEADER(w, "Dict", e);
            w.key("keys"); serialize_expr_seq(w, e->v.Dict.keys);
            w.ch(',');
            w.key("values"); serialize_expr_seq(w, e->v.Dict.values);
            break;
        case Set_kind:
            NODE_HEADER(w, "Set", e);
            w.key("elts"); serialize_expr_seq(w, e->v.Set.elts);
            break;
        case ListComp_kind:
            NODE_HEADER(w, "ListComp", e);
            w.key("elt"); serialize_expr(w, e->v.ListComp.elt);
            w.ch(',');
            w.key("generators"); serialize_comprehension_seq(w, e->v.ListComp.generators);
            break;
        case SetComp_kind:
            NODE_HEADER(w, "SetComp", e);
            w.key("elt"); serialize_expr(w, e->v.SetComp.elt);
            w.ch(',');
            w.key("generators"); serialize_comprehension_seq(w, e->v.SetComp.generators);
            break;
        case DictComp_kind:
            NODE_HEADER(w, "DictComp", e);
            w.key("key"); serialize_expr(w, e->v.DictComp.key);
            w.ch(',');
            w.key("value"); serialize_expr(w, e->v.DictComp.value);
            w.ch(',');
            w.key("generators"); serialize_comprehension_seq(w, e->v.DictComp.generators);
            break;
        case GeneratorExp_kind:
            NODE_HEADER(w, "GeneratorExp", e);
            w.key("elt"); serialize_expr(w, e->v.GeneratorExp.elt);
            w.ch(',');
            w.key("generators"); serialize_comprehension_seq(w, e->v.GeneratorExp.generators);
            break;
        case Await_kind:
            NODE_HEADER(w, "Await", e);
            w.key("value"); serialize_expr(w, e->v.Await.value);
            break;
        case Yield_kind:
            NODE_HEADER(w, "Yield", e);
            w.key("value"); serialize_expr(w, e->v.Yield.value);
            break;
        case YieldFrom_kind:
            NODE_HEADER(w, "YieldFrom", e);
            w.key("value"); serialize_expr(w, e->v.YieldFrom.value);
            break;
        case Compare_kind:
            NODE_HEADER(w, "Compare", e);
            w.key("left"); serialize_expr(w, e->v.Compare.left);
            w.ch(',');
            w.key("ops"); serialize_seq(w, e->v.Compare.ops, [](J& out, int op) { write_cmpop(out, static_cast<cmpop_ty>(op)); });
            w.ch(',');
            w.key("comparators"); serialize_expr_seq(w, e->v.Compare.comparators);
            break;
        case Call_kind:
            NODE_HEADER(w, "Call", e);
            w.key("func"); serialize_expr(w, e->v.Call.func);
            w.ch(',');
            w.key("args"); serialize_expr_seq(w, e->v.Call.args);
            w.ch(',');
            w.key("keywords");
            serialize_seq(w, e->v.Call.keywords, serialize_keyword);
            break;
        case FormattedValue_kind:
            NODE_HEADER(w, "FormattedValue", e);
            w.key("value"); serialize_expr(w, e->v.FormattedValue.value);
            w.ch(',');
            w.key("conversion"); write_json_int(w, e->v.FormattedValue.conversion);
            w.ch(',');
            w.key("format_spec"); serialize_expr(w, e->v.FormattedValue.format_spec);
            break;
        case JoinedStr_kind:
            NODE_HEADER(w, "JoinedStr", e);
            w.key("values"); serialize_expr_seq(w, e->v.JoinedStr.values);
            break;
        case TemplateStr_kind:
            NODE_HEADER(w, "TemplateStr", e);
            w.key("values"); serialize_expr_seq(w, e->v.TemplateStr.values);
            break;
        case Constant_kind:
            check_literal(e);
            NODE_HEADER(w, "Constant", e);
            w.key("value"); write_constant_value(w, e->v.Constant.value);
            w.ch(',');
            w.key("kind"); write_string_pyobject(w, e->v.Constant.kind);
            break;
        case Attribute_kind:
            NODE_HEADER(w, "Attribute", e);
            w.key("value"); serialize_expr(w, e->v.Attribute.value);
            w.ch(',');
            w.key("attr"); write_identifier(w, e->v.Attribute.attr);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.Attribute.ctx);
            break;
        case Subscript_kind:
            NODE_HEADER(w, "Subscript", e);
            w.key("value"); serialize_expr(w, e->v.Subscript.value);
            w.ch(',');
            w.key("slice"); serialize_expr(w, e->v.Subscript.slice);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.Subscript.ctx);
            break;
        case Starred_kind:
            NODE_HEADER(w, "Starred", e);
            w.key("value"); serialize_expr(w, e->v.Starred.value);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.Starred.ctx);
            break;
        case Name_kind:
            NODE_HEADER(w, "Name", e);
            w.key("id"); write_identifier(w, e->v.Name.id);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.Name.ctx);
            break;
        case List_kind:
            NODE_HEADER(w, "List", e);
            w.key("elts"); serialize_expr_seq(w, e->v.List.elts);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.List.ctx);
            break;
        case Tuple_kind:
            NODE_HEADER(w, "Tuple", e);
            w.key("elts"); serialize_expr_seq(w, e->v.Tuple.elts);
            w.ch(',');
            w.key("ctx"); write_expr_context(w, e->v.Tuple.ctx);
            break;
        case Slice_kind:
            NODE_HEADER(w, "Slice", e);
            w.key("lower"); serialize_expr(w, e->v.Slice.lower);
            w.ch(',');
            w.key("upper"); serialize_expr(w, e->v.Slice.upper);
            w.ch(',');
            w.key("step"); serialize_expr(w, e->v.Slice.step);
            break;
        default:  // Interpolation_kind
            NODE_HEADER(w, "Interpolation", e);
            w.key("value"); serialize_expr(w, e->v.Interpolation.value);
            w.ch(',');
            w.key("str"); write_string_pyobject(w, e->v.Interpolation.str);
            w.ch(',');
            w.key("conversion"); write_json_int(w, e->v.Interpolation.conversion);
            w.ch(',');
            w.key("format_spec"); serialize_expr(w, e->v.Interpolation.format_spec);
            break;
    }
    NODE_FOOTER(w);
}

// ---------------------------------------------------------------------------
// withitem / excepthandler
// ---------------------------------------------------------------------------
void serialize_withitem(J& w, withitem_ty item) {
    NODE_HEADER_NULLSPAN(w, "withitem");
    w.key("context_expr"); serialize_expr(w, item->context_expr);
    w.ch(',');
    w.key("optional_vars"); serialize_expr(w, item->optional_vars);
    NODE_FOOTER(w);
}

void serialize_excepthandler(J& w, excepthandler_ty h) {
    NODE_HEADER(w, "ExceptHandler", h);
    w.key("type"); serialize_expr(w, h->v.ExceptHandler.type);
    w.ch(',');
    w.key("name"); write_identifier(w, h->v.ExceptHandler.name);
    w.ch(',');
    w.key("body"); serialize_stmt_seq(w, h->v.ExceptHandler.body);
    NODE_FOOTER(w);
}

// ---------------------------------------------------------------------------
// match_case / pattern / type_param
// ---------------------------------------------------------------------------
void serialize_match_case(J& w, match_case_ty m) {
    NODE_HEADER_NULLSPAN(w, "match_case");
    w.key("pattern"); serialize_pattern(w, m->pattern);
    w.ch(',');
    w.key("guard"); serialize_expr(w, m->guard);
    w.ch(',');
    w.key("body"); serialize_stmt_seq(w, m->body);
    NODE_FOOTER(w);
}

void serialize_pattern(J& w, pattern_ty p) {
    if (p == nullptr) { write_json_null(w); return; }
    switch (p->kind) {
        case MatchValue_kind:
            NODE_HEADER(w, "MatchValue", p);
            w.key("value"); serialize_expr(w, p->v.MatchValue.value);
            break;
        case MatchSingleton_kind:
            NODE_HEADER(w, "MatchSingleton", p);
            w.key("value"); write_constant_value(w, p->v.MatchSingleton.value);
            break;
        case MatchSequence_kind:
            NODE_HEADER(w, "MatchSequence", p);
            w.key("patterns"); serialize_pattern_seq(w, p->v.MatchSequence.patterns);
            break;
        case MatchMapping_kind:
            NODE_HEADER(w, "MatchMapping", p);
            w.key("keys"); serialize_expr_seq(w, p->v.MatchMapping.keys);
            w.ch(',');
            w.key("patterns"); serialize_pattern_seq(w, p->v.MatchMapping.patterns);
            w.ch(',');
            w.key("rest"); write_identifier(w, p->v.MatchMapping.rest);
            break;
        case MatchClass_kind:
            NODE_HEADER(w, "MatchClass", p);
            w.key("cls"); serialize_expr(w, p->v.MatchClass.cls);
            w.ch(',');
            w.key("patterns"); serialize_pattern_seq(w, p->v.MatchClass.patterns);
            w.ch(',');
            w.key("kwd_attrs"); serialize_identifier_seq(w, p->v.MatchClass.kwd_attrs);
            w.ch(',');
            w.key("kwd_patterns"); serialize_pattern_seq(w, p->v.MatchClass.kwd_patterns);
            break;
        case MatchStar_kind:
            NODE_HEADER(w, "MatchStar", p);
            w.key("name"); write_identifier(w, p->v.MatchStar.name);
            break;
        case MatchAs_kind:
            NODE_HEADER(w, "MatchAs", p);
            w.key("pattern"); serialize_pattern(w, p->v.MatchAs.pattern);
            w.ch(',');
            w.key("name"); write_identifier(w, p->v.MatchAs.name);
            break;
        default:  // MatchOr_kind
            NODE_HEADER(w, "MatchOr", p);
            w.key("patterns"); serialize_pattern_seq(w, p->v.MatchOr.patterns);
            break;
    }
    NODE_FOOTER(w);
}

void serialize_type_param(J& w, type_param_ty t) {
    switch (t->kind) {
        case TypeVar_kind:
            NODE_HEADER(w, "TypeVar", t);
            w.key("name"); write_identifier(w, t->v.TypeVar.name);
            w.ch(',');
            w.key("bound"); serialize_expr(w, t->v.TypeVar.bound);
            w.ch(',');
            w.key("default_value"); serialize_expr(w, t->v.TypeVar.default_value);
            break;
        case ParamSpec_kind:
            NODE_HEADER(w, "ParamSpec", t);
            w.key("name"); write_identifier(w, t->v.ParamSpec.name);
            w.ch(',');
            w.key("default_value"); serialize_expr(w, t->v.ParamSpec.default_value);
            break;
        default:  // TypeVarTuple_kind
            NODE_HEADER(w, "TypeVarTuple", t);
            w.key("name"); write_identifier(w, t->v.TypeVarTuple.name);
            w.ch(',');
            w.key("default_value"); serialize_expr(w, t->v.TypeVarTuple.default_value);
            break;
    }
    NODE_FOOTER(w);
}

void serialize_type_param_seq(J& w, asdl_type_param_seq* seq) { serialize_seq(w, seq, serialize_type_param); }

// ---------------------------------------------------------------------------
// Statements
// ---------------------------------------------------------------------------
void serialize_stmt(J& w, stmt_ty s) {
    switch (s->kind) {
        case FunctionDef_kind:
        case AsyncFunctionDef_kind:
            NODE_HEADER(w, s->kind == FunctionDef_kind ? "FunctionDef" : "AsyncFunctionDef", s);
            w.key("name"); write_identifier(w, s->v.FunctionDef.name);
            w.ch(',');
            w.key("args"); serialize_arguments(w, s->v.FunctionDef.args);
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.FunctionDef.body);
            w.ch(',');
            w.key("decorator_list"); serialize_expr_seq(w, s->v.FunctionDef.decorator_list);
            w.ch(',');
            w.key("returns"); serialize_expr(w, s->v.FunctionDef.returns);
            w.ch(',');
            w.key("type_comment"); write_string_pyobject(w, s->v.FunctionDef.type_comment);
            w.ch(',');
            w.key("type_params"); serialize_type_param_seq(w, s->v.FunctionDef.type_params);
            break;
        case ClassDef_kind:
            NODE_HEADER(w, "ClassDef", s);
            w.key("name"); write_identifier(w, s->v.ClassDef.name);
            w.ch(',');
            w.key("bases"); serialize_expr_seq(w, s->v.ClassDef.bases);
            w.ch(',');
            w.key("keywords");
            serialize_seq(w, s->v.ClassDef.keywords, serialize_keyword);
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.ClassDef.body);
            w.ch(',');
            w.key("decorator_list"); serialize_expr_seq(w, s->v.ClassDef.decorator_list);
            w.ch(',');
            w.key("type_params"); serialize_type_param_seq(w, s->v.ClassDef.type_params);
            break;
        case Return_kind:
            NODE_HEADER(w, "Return", s);
            w.key("value"); serialize_expr(w, s->v.Return.value);
            break;
        case Delete_kind:
            NODE_HEADER(w, "Delete", s);
            w.key("targets"); serialize_expr_seq(w, s->v.Delete.targets);
            break;
        case Assign_kind:
            NODE_HEADER(w, "Assign", s);
            w.key("targets"); serialize_expr_seq(w, s->v.Assign.targets);
            w.ch(',');
            w.key("value"); serialize_expr(w, s->v.Assign.value);
            w.ch(',');
            w.key("type_comment"); write_string_pyobject(w, s->v.Assign.type_comment);
            break;
        case TypeAlias_kind:
            NODE_HEADER(w, "TypeAlias", s);
            w.key("name"); serialize_expr(w, s->v.TypeAlias.name);
            w.ch(',');
            w.key("type_params"); serialize_type_param_seq(w, s->v.TypeAlias.type_params);
            w.ch(',');
            w.key("value"); serialize_expr(w, s->v.TypeAlias.value);
            break;
        case AugAssign_kind:
            NODE_HEADER(w, "AugAssign", s);
            w.key("target"); serialize_expr(w, s->v.AugAssign.target);
            w.ch(',');
            w.key("op"); write_operator(w, s->v.AugAssign.op);
            w.ch(',');
            w.key("value"); serialize_expr(w, s->v.AugAssign.value);
            break;
        case AnnAssign_kind:
            NODE_HEADER(w, "AnnAssign", s);
            w.key("target"); serialize_expr(w, s->v.AnnAssign.target);
            w.ch(',');
            w.key("annotation"); serialize_expr(w, s->v.AnnAssign.annotation);
            w.ch(',');
            w.key("value"); serialize_expr(w, s->v.AnnAssign.value);
            w.ch(',');
            w.key("simple"); write_json_int(w, s->v.AnnAssign.simple);
            break;
        case For_kind:
        case AsyncFor_kind:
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
            break;
        case While_kind:
            NODE_HEADER(w, "While", s);
            w.key("test"); serialize_expr(w, s->v.While.test);
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.While.body);
            w.ch(',');
            w.key("orelse"); serialize_stmt_seq(w, s->v.While.orelse);
            break;
        case If_kind:
            NODE_HEADER(w, "If", s);
            w.key("test"); serialize_expr(w, s->v.If.test);
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.If.body);
            w.ch(',');
            w.key("orelse"); serialize_stmt_seq(w, s->v.If.orelse);
            break;
        case With_kind:
        case AsyncWith_kind:
            NODE_HEADER(w, s->kind == With_kind ? "With" : "AsyncWith", s);
            w.key("items"); serialize_seq(w, s->v.With.items, serialize_withitem);
            w.ch(',');
            w.key("body"); serialize_stmt_seq(w, s->v.With.body);
            w.ch(',');
            w.key("type_comment"); write_string_pyobject(w, s->v.With.type_comment);
            break;
        case Match_kind:
            NODE_HEADER(w, "Match", s);
            w.key("subject"); serialize_expr(w, s->v.Match.subject);
            w.ch(',');
            w.key("cases"); serialize_seq(w, s->v.Match.cases, serialize_match_case);
            break;
        case Raise_kind:
            NODE_HEADER(w, "Raise", s);
            w.key("exc"); serialize_expr(w, s->v.Raise.exc);
            w.ch(',');
            w.key("cause"); serialize_expr(w, s->v.Raise.cause);
            break;
        case Try_kind:
        case TryStar_kind:
            NODE_HEADER(w, s->kind == Try_kind ? "Try" : "TryStar", s);
            w.key("body"); serialize_stmt_seq(w, s->v.Try.body);
            w.ch(',');
            w.key("handlers"); serialize_seq(w, s->v.Try.handlers, serialize_excepthandler);
            w.ch(',');
            w.key("orelse"); serialize_stmt_seq(w, s->v.Try.orelse);
            w.ch(',');
            w.key("finalbody"); serialize_stmt_seq(w, s->v.Try.finalbody);
            break;
        case Assert_kind:
            NODE_HEADER(w, "Assert", s);
            w.key("test"); serialize_expr(w, s->v.Assert.test);
            w.ch(',');
            w.key("msg"); serialize_expr(w, s->v.Assert.msg);
            break;
        case Import_kind:
            NODE_HEADER(w, "Import", s);
            w.key("names");
            serialize_seq(w, s->v.Import.names, serialize_alias);
            break;
        case ImportFrom_kind:
            NODE_HEADER(w, "ImportFrom", s);
            w.key("module"); write_string_pyobject(w, s->v.ImportFrom.module);
            w.ch(',');
            w.key("names");
            serialize_seq(w, s->v.ImportFrom.names, serialize_alias);
            w.ch(',');
            w.key("level"); write_json_int(w, s->v.ImportFrom.level);
            break;
        case Global_kind:
            NODE_HEADER(w, "Global", s);
            w.key("names"); serialize_identifier_seq(w, s->v.Global.names);
            break;
        case Nonlocal_kind:
            NODE_HEADER(w, "Nonlocal", s);
            w.key("names"); serialize_identifier_seq(w, s->v.Nonlocal.names);
            break;
        case Expr_kind:
            NODE_HEADER(w, "Expr", s);
            w.key("value"); serialize_expr(w, s->v.Expr.value);
            break;
        case Pass_kind:
            NODE_HEADER(w, "Pass", s);
            break;
        case Break_kind:
            NODE_HEADER(w, "Break", s);
            break;
        default:  // Continue_kind
            NODE_HEADER(w, "Continue", s);
            break;
    }
    NODE_FOOTER(w);
}

// ---------------------------------------------------------------------------
// Module / top level
// ---------------------------------------------------------------------------
// `type_ignores` is always empty: the parser records them only under PyCF_TYPE_COMMENTS.
void serialize_module(J& w, mod_ty mod) {
    NODE_HEADER_NULLSPAN(w, "Module");
    w.key("body"); serialize_stmt_seq(w, mod->v.Module.body);
    w.ch(',');
    w.key("type_ignores"); w.raw("[]");
    NODE_FOOTER(w);
}

// ---------------------------------------------------------------------------
// Error JSON, matching ast_dump.py exactly:
//   {"error":<kind>,"message":<msg>,"lineno":<int|null>,"col_offset":<int|null>}\n
// ---------------------------------------------------------------------------
// An int attribute of `exc`, null without it: only a SyntaxError has a position.
void write_int_attribute(J& w, PyObject* exc, const char* name) {
    PyObject* attr = PyObject_GetAttrString(exc, name);
    if (attr != nullptr) {
        write_json_int(w, PyLong_AsLongLong(attr));
    } else {
        write_json_null(w);
    }
    Py_XDECREF(attr);
    PyErr_Clear();
}

std::string syntax_error_json(PyObject* exc) {
    J w;
    PyObject* msg = PyObject_GetAttrString(exc, "msg");
    if (msg == nullptr) {
        // Not a SyntaxError (a MemoryError past the parser's nesting limit, ...): its type and text.
        PyErr_Clear();
        // The parser imports `unicodedata` for an identifier outside ASCII, the one module it ever asks for.
        msg = PyErr_GivenExceptionMatches(exc, PyExc_SystemError)
                  ? PyUnicode_FromString("an identifier with characters outside ASCII is read only with '--ast-bridge python'")
                  : PyUnicode_FromFormat("%s: %S", Py_TYPE(exc)->tp_name, exc);
    }
    w.raw("{\"error\":\"SyntaxError\",\"message\":"); write_string_pyobject(w, msg);
    Py_XDECREF(msg);
    w.raw(",\"lineno\":"); write_int_attribute(w, exc, "lineno");
    w.raw(",\"col_offset\":"); write_int_attribute(w, exc, "offset");
    w.raw("}\n");
    return json_dump_spacing(w.s);
}

std::string literal_error_json(const UnsupportedLiteral& err) {
    J w;
    w.raw("{\"error\":"); write_json_ascii(w, err.error);
    w.raw(",\"message\":"); write_json_ascii(w, err.message);
    w.raw(",\"lineno\":"); write_json_int(w, err.lineno);
    w.raw(",\"col_offset\":"); write_json_int(w, err.col_offset);
    w.raw("}\n");
    return json_dump_spacing(w.s);
}

std::string read_source_file(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) throw std::runtime_error("could not read '" + path + "'");
    std::ostringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

}  // namespace

std::string dump_ast_json_native(const std::string& source_path, bool verbose) {
    if (verbose) {
        const std::string line = cli::decorate_log_line("native AST dump: " + source_path, cli::terminal_style()) + "\n";
        std::fputs(line.c_str(), stderr);
    }

    const std::string source = read_source_file(source_path);
    ensure_thread_interpreter();
    // Every return leaves this thread's interpreter with no exception set: the
    // parser of the next module on this thread would take one for its own.
    struct ClearPendingException {
        ~ClearPendingException() { PyErr_Clear(); }
    } clear_pending_exception;

    // Freed on every path, a literal the serializer rejects included.
    const std::unique_ptr<PyArena, void (*)(PyArena*)> arena(_PyArena_New(), _PyArena_Free);
    require(arena != nullptr, "allocate an arena");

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
    require(filename != nullptr, "decode a file name");

    mod_ty mod = _PyParser_ASTFromString(source.data(), filename, Py_file_input, &flags, arena.get());
    Py_DECREF(filename);
    if (mod == nullptr) {
        PyObject* exc = PyErr_GetRaisedException();
        std::string result = syntax_error_json(exc);
        Py_DECREF(exc);
        return result;
    }

    J w;
    try {
        serialize_module(w, mod);
    } catch (const UnsupportedLiteral& err) {
        return literal_error_json(err);
    }
    w.ch('\n');
    return json_dump_spacing(w.s);
}

}  // namespace natpy::frontend
