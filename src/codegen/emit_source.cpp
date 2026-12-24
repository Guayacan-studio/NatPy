#include "emit_source.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <limits>
#include <functional>
#include <map>
#include <set>
#include <unordered_set>
#include <sstream>
#include <vector>

#include "cpp_text.h"
#include "emit_header.h"
#include "emit_runtime_owner.h"
#include "evaluation_order.h"
#include "header_deps.h"
#include "int_range.h"
#include "local_decl_plan.h"
#include "noexcept_check.h"
#include "type_mapping.h"
#include "../sema/redefinitions.h"
#include "../sema/settle_conversions.h"
#include "../sema/variance.h"

namespace natpy::codegen {

using namespace natpy::frontend;
using namespace natpy::ir;
using namespace natpy::sema;

namespace {

// The two C++ spellings of a handle to `object` (memory-model.md): the
// storage type every boxed/erased slot renders as -- non-nullable `object`
// and nullable `object | None` respectively -- and therefore the exact
// strings a container literal's element type is compared against to decide
// whether its elements need boxing (emit_literal_element).
constexpr const char* kObjectRefCppType = "NatPy::rt::Ref<NatPy::rt::object>";
constexpr const char* kNullableObjectRefCppType = "NatPy::rt::NullableRef<NatPy::rt::object>";

// The three names of a decorator wrapper's forwarding call `func(*args,
// **kwargs)` (function-decorators.md §6). The checker recognized the call
// syntactically (TypedNodeKind::ForwardingCall, node.ast == the Call node),
// so the names are read off that AST rather than derived from any resolved
// bindings -- they are exactly the wrapper template's own parameter names,
// which the S6 wrapper emission declares (and the S4 template synthesis made
// match the wrapper body's words). The `**kwargs` keyword entry is the
// argless (arg == nullptr) keyword, per CPython's AST.
struct ForwardCallNames {
    std::string callee;
    std::string args;
    std::string kwargs;
};
ForwardCallNames forwarding_call_names(const AstNode* call) {
    ForwardCallNames n;
    if (call == nullptr) return n;
    if (const AstNode* f = call->child("func")) n.callee = f->string_field("id").value_or("");
    const std::vector<AstValue>& pos = call->list("args");
    if (pos.size() == 1 && pos[0].is_node()) {
        const AstNode& star = pos[0].as_node();
        if (const AstNode* v = star.child("value")) n.args = v->string_field("id").value_or("");
    }
    for (const AstValue& kwv : call->list("keywords")) {
        if (!kwv.is_node()) continue;
        const AstNode& kw = kwv.as_node();
        if (kw.child("arg") != nullptr) continue;
        if (const AstNode* v = kw.child("value")) n.kwargs = v->string_field("id").value_or("");
    }
    return n;
}

// Bare expression statements that only contain literal values have no runtime
// side effects and can be dropped entirely. This intentionally excludes
// f-strings (JoinedStr) because their embedded expressions may have side
// effects.
bool is_pure_literal_expression(const TypedNode& node) {
    switch (node.kind) {
        case TypedNodeKind::Constant:
            return true;
        case TypedNodeKind::TupleExpr:
        case TypedNodeKind::ListExpr:
        case TypedNodeKind::SetExpr: {
            for (const TypedNode& child : node.children) {
                if (!is_pure_literal_expression(child)) return false;
            }
            return true;
        }
        case TypedNodeKind::DictExpr: {
            size_t n = node.children.size() / 2;
            if (node.children.size() != n * 2) return false;
            for (size_t i = 0; i < n; ++i) {
                if (!is_pure_literal_expression(node.children[i]) ||
                    !is_pure_literal_expression(node.children[n + i])) {
                    return false;
                }
            }
            return true;
        }
        default:
            return false;
    }
}

// An int literal, possibly negated (`-1` parses as `UnaryOp(USub, Constant(1))`).
static std::optional<int64_t> literal_int_index(const AstNode& expr) {
    if (expr.kind() == "Constant") {
        const AstValue* v = expr.get("value");
        if (v != nullptr && v->is_int()) return v->as_int();
        return std::nullopt;
    }
    if (expr.kind() == "UnaryOp") {
        const AstNode* op = expr.child("op");
        const AstNode* operand = expr.child("operand");
        if (op == nullptr || operand == nullptr) return std::nullopt;
        std::optional<int64_t> inner = literal_int_index(*operand);
        if (!inner.has_value()) return std::nullopt;
        if (op->kind() == "USub") return -*inner;
        if (op->kind() == "UAdd") return inner;
    }
    return std::nullopt;
}

// Whether `n`'s subtree could rebind the name `id` (any store/delete of it, a def/class/handler/pattern/import
// binding it, a `global`/`nonlocal` naming it, a parameter spelled like it). Conservative: a keyword argument or
// attribute spelled `id` is not told apart from a binding only where the AST has the same field name.
static bool ast_may_rebind_name(const AstNode& n, const std::string& id) {
    if (n.kind() == "Name") {
        const AstNode* ctx = n.child("ctx");
        return ctx != nullptr && (ctx->kind() == "Store" || ctx->kind() == "Del") &&
               n.string_field("id").value_or("") == id;
    }
    for (const auto& [field, value] : n.fields()) {
        if (value.is_string()) {
            if ((field == "name" || field == "asname" || field == "rest" || field == "arg") && value.as_string() == id) {
                return true;
            }
        } else if (value.is_node()) {
            if (ast_may_rebind_name(value.as_node(), id)) return true;
        } else if (value.is_list()) {
            for (const AstValue& e : value.as_list()) {
                if (e.is_node() && ast_may_rebind_name(e.as_node(), id)) return true;
                if (e.is_string() && field == "names" && e.as_string() == id) return true;
            }
        }
    }
    return false;
}


// Whether a nullable value of resolved type `t` is stored as `std::optional<...>`
// (needing `.has_value()`/`.value()`) rather than `NatPy::rt::NullableRef<...>` (needing
// `.is_none()`/`.unwrap()`). Ordinarily this is exactly `t.category ==
// TypeCategory::Value` (int/float/bool/@value_type), but `Callable[...]` and
// `tuple[...]` are special-cased to `std::optional<...>` storage in
// type_mapping.cpp's `cpp_storage_type` regardless of their tracked
// TypeCategory (both stay `TypeCategory::Reference`, a classification that
// predates that std::optional carve-out) -- mirror that same special-case
// here so every std::optional-vs-NullableRef codegen decision (`is not None`
// narrowing tests, narrowed-shadow unwrap declarations) agrees with the type
// actually emitted for the parameter/variable, instead of the plain-Reference
// default.
//
// A nullable bracketed type parameter (`T | None`, generics.md §7) is
// neither: its storage is `NatPy::rt::Nullable<T>`, which resolves to one
// shape or the other only at instantiation, so every such test has to route
// through the storage-agnostic `NatPy::rt::is_none`/`unwrap` helpers
// (object.h) instead of picking an API here. Callers must check
// `is_type_param` before asking this.
bool is_optional_storage(const natpy::sema::ResolvedType& t) {
    if (t.category == natpy::sema::TypeCategory::Value) return true;
    return t.id.module.empty() && (t.id.name == "Callable" || t.id.name == "tuple");
}

// The non-null value behind `expr`, whose pre-narrowing type is `t`. The
// checker has already proven it non-null (nullability.md §4), so none of
// these re-check. An opaque type parameter goes through `NatPy::rt::unwrap`,
// which resolves the `Nullable<T>` storage at instantiation (and is the
// identity for a `T` that never was nullable).
std::string narrowed_unwrap_expr(const std::string& expr, const natpy::sema::ResolvedType& t) {
    if (t.is_type_param) return "NatPy::rt::natpy_unwrap(" + expr + ")";
    return expr + (is_optional_storage(t) ? ".value()" : ".unwrap()");
}

// The C++ spelling of a `None` literal stored into a slot of type `target`.
// One rule, three shapes: an opaque type parameter's nullable storage isn't
// known until instantiation, so it takes `natpy_none`, which converts to
// whichever of the two it turns out to be; a std::optional-backed slot takes
// `std::nullopt`; every other nullable slot is a `NullableRef<T>`, which
// takes `nullptr`. `emit_constant` itself is context-blind (it renders a bare
// `None` as `nullptr`), so every slot-typed position calls this instead.
std::string none_literal_for(const natpy::sema::ResolvedType& target) {
    if (target.is_type_param) return "NatPy::rt::natpy_none";
    if (is_optional_storage(target)) return "std::nullopt";
    return "nullptr";
}

// Bare names out of a resolved type-parameter list, mirroring checker.cpp's
// own type_param_names -- SourceEmitter::set_active_type_params only tracks
// active names, not the resolved bound/default carried alongside them.
std::vector<std::string> type_param_names(const std::vector<natpy::sema::ResolvedTypeParam>& type_params) {
    std::vector<std::string> names;
    names.reserve(type_params.size());
    for (const auto& tp : type_params) names.push_back(tp.name);
    return names;
}

// Exception-type name mapping (mapping-tables.md §6): the builtin runtime-
// library exception names -- not found via ordinary symbol_table lookup
// (they aren't user- or import-declared, see sema/types.cpp's matching
// resolve_name case) -- each map to their own real, dedicated runtime
// class. No bare std:: exception type stands in for any of them.
std::string cpp_exception_type(const std::string& python_name) {
    static const std::map<std::string, std::string> table = {
        {"Exception", "NatPy::rt::Exception"},         {"BaseException", "NatPy::rt::Exception"},
        {"LookupError", "NatPy::rt::LookupError"},     {"KeyError", "NatPy::rt::KeyError"},
        {"TypeError", "NatPy::rt::TypeError"},         {"IndexError", "NatPy::rt::IndexError"},
        {"ValueError", "NatPy::rt::ValueError"},       {"AssertionError", "NatPy::rt::AssertionError"},
        {"NullPointerException", "NatPy::rt::NullPointerException"},
    };
    auto it = table.find(python_name);
    return it != table.end() ? it->second : std::string();
}

std::string binop_symbol(const std::string& opkind) {
    static const std::map<std::string, std::string> table = {
        {"Add", "+"}, {"Sub", "-"},    {"Mult", "*"},   {"Mod", "%"},    {"BitOr", "|"},
        {"BitAnd", "&"}, {"BitXor", "^"}, {"LShift", "<<"}, {"RShift", ">>"},
    };
    auto it = table.find(opkind);
    return it != table.end() ? it->second : "+";
}

// True when `s` is entirely one parenthesized group, e.g. "(a == b)" or
// "(!(a == b))", but not "(a) + (b)" (two separate groups) or "(a) == b"
// (the first group closes before the string ends). Every emit_* expression
// function that needs its own grouping parens already self-wraps its
// result this way, so this is the exact predicate needed to detect when a
// caller about to add its *own* syntactic parens (an `if (...)`/`while (...)`
// condition, or `assert`'s `!(...)`) would otherwise be doubling up on a
// wrap the operand already carries -- see strip_one_paren_if_full. Skips
// over string/char literal contents (an emitted string constant can itself
// contain literal '(' / ')' characters) so those never desync the depth
// count.
bool fully_parenthesized(const std::string& s) {
    if (s.size() < 2 || s.front() != '(' || s.back() != ')') return false;
    int depth = 0;
    bool in_str = false, in_chr = false;
    for (size_t i = 0; i < s.size(); ++i) {
        char c = s[i];
        if (in_str) {
            if (c == '\\') ++i;
            else if (c == '"') in_str = false;
            continue;
        }
        if (in_chr) {
            if (c == '\\') ++i;
            else if (c == '\'') in_chr = false;
            continue;
        }
        if (c == '"') { in_str = true; continue; }
        if (c == '\'') { in_chr = true; continue; }
        if (c == '(') {
            ++depth;
        } else if (c == ')') {
            --depth;
            if (depth == 0 && i != s.size() - 1) return false;
        }
    }
    return depth == 0;
}

// Peels exactly one redundant outer paren layer off `s` when `s` is already
// wholly one parenthesized group (fully_parenthesized), otherwise returns
// `s` unchanged. Used right before a statement adds its own mandatory
// grouping parens (`if (...)`, `while (...)`, the `!(...)` in a lowered
// `assert`) so that wrap doesn't stack a second, purely-cosmetic pair on
// top of a sub-expression's own self-wrap -- e.g. collapsing
// `if ((!(mid->area() == 12.0)))` down to `if (!(mid->area() == 12.0))`
// without disturbing the inner parens, which are still load-bearing for the
// `!`'s precedence over `==`.
std::string strip_one_paren_if_full(const std::string& s) {
    if (!fully_parenthesized(s) || s.starts_with("((void)")) return s;  // `(void)f(), true` is two expressions
    return s.substr(1, s.size() - 2);
}

// `params` as this call's type arguments make them.
std::vector<ResolvedParam> substitute_params(const std::vector<ResolvedParam>& params,
                                                                        const std::vector<ResolvedTypeParam>& type_params,
                                                                        const std::vector<TypeId>& concrete_args,
                                                                        const AnnotationContext& ctx) {
    std::vector<ResolvedParam> out = params;
    map_types(out, [&](const ResolvedType& t) { return substitute_type_params(t, type_params, concrete_args, ctx); });
    return out;
}

// C++-side "is this Call's callee a bare/explicit-generic
// list()/dict()/set()/frozenset() constructor" test -- used both by emit_call
// and by emit_assign (to pick `auto`
// for an unannotated local's declared type rather than the TypeId-based
// cpp_storage_type path, which loses nested nullability -- see
// classify_nested_type_id's comment).
bool is_container_ctor_call(const AstNode& call_ast) {
    const AstNode* func = call_ast.child("func");
    if (func == nullptr) return false;
    if (func->kind() == "Subscript") return true;
    if (func->kind() == "Name") {
        std::string id = func->string_field("id").value_or("");
        return id == "list" || id == "dict" || id == "set" || id == "frozenset";
    }
    return false;
}

// Rejects `definition`, the emitted text of `key`, when it is emitted `noexcept` yet may still throw. A
// generator's body raises into its coroutine promise, not out of the creating call.
void check_noexcept_definition(const std::string& module, const std::string& key, const ResolvedFunction* rf,
                               const std::string& definition) {
    if (rf == nullptr || !emits_noexcept(*rf) || rf->is_generator) return;
    if (std::optional<std::string> what = noexcept_definition_violation(definition)) {
        throw NoexceptViolation(module + "::" + key + " is emitted noexcept but its emitted body may throw (`" +
                                *what + "` outside any try statement; noexcept-inference.md §8)");
    }
}

}  // namespace

// ---------------------------------------------------------------------- //
// SourceEmitter
// ---------------------------------------------------------------------- //

class SourceEmitter {
public:
    SourceEmitter(const TypedModule& typed, const ResolvedInterface& own, const ModuleOutline& outline,
                  const std::map<std::string, ResolvedInterface>& all,
                  bool emit_line_directives = true, std::string type_descriptor_definitions = "",
                  bool forward_decl_imports = false)
        : typed_(typed),
          own_(own),
          outline_(outline),
          all_(all),
          ctx_{&outline, &own, &all, {}, nullptr, nullptr, emit_line_directives},
          type_descriptor_definitions_(std::move(type_descriptor_definitions)),
          forward_decl_imports_(forward_decl_imports) {
        ctx_.typed = &typed;
    }

    std::map<std::string, std::string> imported_aliases_by_symbol_;
    std::set<std::string> needed_import_aliases_;

    // (file, line) of the most recently emitted `#line` directive, so an
    // immediately-following statement on the same source line (or a
    // multi-node statement re-entering emit_stmt via a nested block) doesn't
    // re-emit an identical directive. Cleared to "no previous directive"
    // whenever a reset sentinel is placed (emit_body_end_reset), so the next
    // statement after a function boundary always gets a fresh directive even
    // if its line number happens to coincide with the last one emitted
    // before the boundary.
    std::string last_line_file_;
    std::optional<int> last_line_no_;

    // Emits `#line <n> "<file>.py"` immediately before a statement, unless
    // line-directive emission is disabled (ctx_.emit_line_directives,
    // cli.md's `--no-line-directives`) or `span` carries no usable position
    // (span.line unset or span.file empty -- e.g. a synthesized node with no
    // real source position).
    void emit_line_directive(std::ostream& out, const natpy::diagnostics::SourceSpan& span) {
        if (!ctx_.emit_line_directives || !span.line.has_value() || span.file.empty()) return;
        if (last_line_file_ == span.file && last_line_no_ == span.line) return;
        out << "#line " << *span.line << " \"" << escape_line_directive_path(span.file) << "\"\n";
        last_line_file_ = span.file;
        last_line_no_ = span.line;
    }

    // Marks the end of a whole function/method/constructor/property-accessor
    // body: placed once, right after its last statement, before its closing
    // `}`. See kLineDirectiveResetSentinel's own comment (type_mapping.h) for
    // why the reset itself is deferred to a post-process pass over the
    // fully-assembled text rather than computed here. On the ordinary `.cpp`
    // path, render() below is that pass; on the header-splice path
    // (render_generic_definition), the sentinel survives embedded in the
    // returned string and emit_header.cpp's own
    // final assembly is responsible for resolving it against the header's
    // filename -- see emit_header.cpp's matching resolve_line_directive_resets
    // call.
    void emit_body_end_reset(std::ostream& out) {
        if (!ctx_.emit_line_directives) return;
        out << kLineDirectiveResetSentinel;
        last_line_file_.clear();
        last_line_no_.reset();
    }

    // Nesting depth of `for`/`while` loop bodies currently being emitted.
    int loop_depth_ = 0;
    // > 0 while emitting a region whose suspended yields must run finally/bare-except code on generator close
    // (runtime generator.h ProtectedYield).
    int protected_yield_depth_ = 0;

    struct LoopDepthGuard {
        int& depth;
        explicit LoopDepthGuard(int& d) : depth(d) { ++depth; }
        ~LoopDepthGuard() { --depth; }
    };

    // `module`'s interface; an empty name is the builtins module's.
    const ResolvedInterface* find_module_interface(const std::string& module) const {
        auto it = all_.find(module.empty() ? "builtins" : module);
        return it != all_.end() ? &it->second : nullptr;
    }

    void populate_import_aliases() {
        for (const natpy::frontend::ImportDecl& imp : outline_.imports) {
            if (imp.kind != natpy::frontend::ImportKind::FromImport) continue;
            const ResolvedInterface* module_interface = find_module_interface(imp.module);
            if (module_interface == nullptr) continue;
            for (const auto& sym : imp.symbols) {
                std::string local = sym.alias.value_or(sym.name);
                if (natpy::frontend::is_module_reference_name(local)) continue;  // written `mod.X`: spelled `mod::X`
                // A module-level variable, function or class of the same name rebinds it (the implicit
                // `from builtins import list` included): the imported symbol is reached fully qualified, so the
                // bare spelling stays the module's own declaration.
                if (own_.variables.count(local) != 0 || own_.functions.count(local) != 0 ||
                    own_.classes.count(local) != 0) {
                    continue;
                }
                // Key by the canonical origin (modules.md §1a): a re-exported
                // symbol is rendered through its true `id.module` /
                // `symbol_table` entry, both of which name the origin, not
                // this `from`'s immediate target module.
                std::string key_module = imp.module;
                std::string key_name = sym.name;
                auto rx = module_interface->reexports.find(sym.name);
                if (rx != module_interface->reexports.end()) {
                    key_module = rx->second.module;
                    key_name = rx->second.name;
                }
                const ResolvedInterface* origin_interface =
                    key_module == imp.module ? module_interface : find_module_interface(key_module);
                if (origin_interface != nullptr && (origin_interface->type_aliases.count(key_name) != 0 ||
                                                    origin_interface->generic_type_aliases.count(key_name) != 0)) {
                    continue;
                }
                // Register every imported symbol -- classes (generic and
                // non-generic), functions, and module-level variables alike --
                // so type rendering and the walker below can resolve any of
                // them to its local `using` alias (and so the alias block
                // prunes to exactly what the .cpp actually references).
                imported_aliases_by_symbol_[key_module + "::" + key_name] = local;
            }
        }
        ctx_.import_aliases = &imported_aliases_by_symbol_;
        ctx_.used_import_aliases = &needed_import_aliases_;
    }

    // `definitions` with what each ordinary class defines (its TypeInfo, descriptor and key functions) as one
    // NATPY_RT_CLASS_DEFINE line (natpy_rt/object.h).
    std::string with_class_macro(std::string definitions) const {
        for (const auto& [_, ci] : own_.classes) {
            const std::string& c = ci.name;
            const std::string names = "\"" + c + "\", \"" + own_.dotted_name + "\"";
            const std::string own = "NATPY_RT_TYPE_INFO_DEFINE(" + c + ")\n";
            const std::string rest =
                "NATPY_RT_TYPE_INFO_DEFINE(" + c + "::type_npy7)\nvoid " + c + "::type_npy7::__natpy_key_function__() {}\n" + c +
                "::type_npy7::type_npy7() : NatPy::rt::type(" + names + ", NatPy::rt::natpy_type_info<" + c + ">()) {}\n" +
                "NatPy::rt::Ref<" + c + "::type_npy7> " + c +
                "::s__class__() { static auto i = NatPy::rt::natpy_make_ref<type_npy7>(); return i; }\nvoid " + c +
                "::__natpy_key_function__() {}\n";
            const size_t at = definitions.find(rest);
            const size_t info = definitions.find(own);
            if (at == std::string::npos || info == std::string::npos || info > at) continue;
            definitions.replace(at, rest.size(), "NATPY_RT_CLASS_DEFINE(" + c + ", " + names + ")\n");
            definitions.erase(info, own.size());
        }
        return definitions;
    }

    // `text` without the `using` lines of names it never writes unqualified: most calls and types are spelled in full.
    static std::string without_unused_aliases(const std::string& text) {
        const std::string code = blank_comments_and_literals(text);
        auto is_name_char = [](char c) { return std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '_'; };
        std::set<std::string_view> used;  // names written without a qualifier outside the `using` lines
        std::vector<std::pair<size_t, size_t>> aliases;
        for (size_t from = 0; from < code.size();) {
            const size_t end = std::min(code.find('\n', from), code.size());
            const std::string_view line(code.data() + from, end - from);
            const bool directive = line.starts_with("#line ") || line.starts_with("#include ");
            if (line.starts_with("using ") && !line.starts_with("using namespace ") && line.ends_with(";")) aliases.emplace_back(from, end);
            else if (!directive) {
                for (size_t i = 0; i < line.size();) {
                    if (!is_name_char(line[i])) {
                        ++i;
                        continue;
                    }
                    size_t e = i;
                    while (e < line.size() && is_name_char(line[e])) ++e;
                    if (i == 0 || line[i - 1] != ':') used.insert(line.substr(i, e - i));
                    i = e;
                }
            }
            from = end + 1;
        }
        std::string out;
        size_t at = 0;
        for (const auto& [from, end] : aliases) {
            std::string_view line(code.data() + from + 6, end - from - 7);  // without `using ` and `;`
            const size_t equals = line.find(" = ");
            const std::string_view name = equals != std::string_view::npos ? line.substr(0, equals)
                                                                           : line.substr(line.rfind(':') + 1);
            out.append(text, at, from - at);
            at = used.count(name) != 0 ? from : end + 1;
        }
        return out.append(text, at, text.size() - at);
    }

    // Records the `using` alias for `id`'s class, plus (recursively) each of
    // its generic-argument TypeIds -- a nested `list[Point]` needs both
    // `list` and `Point` aliases to render `Ref<list<Ref<Point>>>`.
    void record_id_alias(const TypeId& id) {
        if (!id.module.empty()) {
            auto it = imported_aliases_by_symbol_.find(id.module + "::" + id.name);
            if (it != imported_aliases_by_symbol_.end()) {
                needed_import_aliases_.insert(it->second);
            }
        }
        for (const TypeId& arg : id.args) {
            record_id_alias(arg);
        }
    }

    // Records the alias for an unqualified name that `own_.symbol_table`
    // resolves to an imported symbol -- the raw-AST complement of
    // record_id_alias's ResolvedType-based scan. A bare function call
    // (`sorted(...)`), a function-typed value (`f = sorted`), and the Name
    // leaf inside a type annotation (`s: str`, `items: list[int]`) are all
    // emitted as the bare local name in the .cpp, so each needs its `using`
    // declaration kept.
    void record_name_alias(const std::string& name) {
        if (name.empty()) return;
        auto sym_it = own_.symbol_table.find(name);
        if (sym_it == own_.symbol_table.end()) return;
        if (sym_it->second.module == own_.dotted_name) return;
        auto it = imported_aliases_by_symbol_.find(sym_it->second.module + "::" + sym_it->second.name);
        if (it != imported_aliases_by_symbol_.end()) {
            needed_import_aliases_.insert(it->second);
        }
    }

    void collect_ast_name_aliases(const AstNode* n) {
        if (n == nullptr) return;
        if (n->kind() == "Name") {
            record_name_alias(n->string_field("id").value_or(""));
            return;
        }
        for (const auto& [name, value] : n->fields()) {
            (void)name;
            if (value.is_node()) {
                collect_ast_name_aliases(&value.as_node());
            } else if (value.is_list()) {
                for (const AstValue& item : value.as_list()) {
                    if (item.is_node()) collect_ast_name_aliases(&item.as_node());
                }
            }
        }
    }

    // Scans every statement of a Block for Name references to imported
    // symbols. The Block TypedNode's own `ast` back-pointer is a synthetic
    // node (checker-built), so walk each statement's real AST subtree
    // instead -- that reaches every expression (call callees, function-valued
    // Names, type-annotation Name leaves, nested def bodies, ...).
    void collect_block_ast_name_aliases(const TypedNode& block) {
        for (const TypedNode& stmt : block.children) {
            collect_ast_name_aliases(stmt.ast);
        }
    }

    // Signature types live outside the walked TypedNode tree (the body's
    // Block), so scan them separately: return type, generator element type,
    // every parameter's type, and each *args/**kwargs element type.
    void collect_signature_import_aliases(const ResolvedFunction& rf) {
        record_id_alias(rf.return_type.id);
        if (rf.element_type.has_value()) record_id_alias(rf.element_type->id);
        for (const ResolvedParam& p : rf.params) {
            record_id_alias(p.type.id);
            if (p.variadic_element_type.has_value()) record_id_alias(p.variadic_element_type->id);
        }
    }

    // True iff `qname`'s definition is emitted out-of-line in this .cpp
    // (mirrors emit_function_def's dispatch): a generic class's/function's
    // whole definition is spliced into the header instead (generics.md §4),
    // so its signature's aliases belong to the header, not here.
    bool emitted_in_cpp(const std::string& qname, const ResolvedFunction& rf) {
        size_t dot = qname.find('.');
        if (dot == std::string::npos) return rf.type_params.empty() && !function_defined_in_header(rf);
        auto cit = own_.classes.find(qname.substr(0, dot));
        if (cit == own_.classes.end()) return false;
        const ClassInterface& ci = cit->second;
        if (!ci.type_params.empty() || !rf.type_params.empty() || member_defined_in_header(ci, rf)) return false;
        if (ci.is_interface || rf.is_abstract) return false;
        return true;
    }

    // The function/method a TypedModule::functions key names -- the specific
    // overload for an overload_body_key.
    const ResolvedFunction* find_resolved_function(const std::string& key) {
        auto [qname, overload_index] = split_overload_body_key(key);
        const ResolvedFunction* rf = nullptr;
        size_t dot = qname.find('.');
        if (dot == std::string::npos) {
            auto it = own_.functions.find(qname);
            if (it != own_.functions.end()) rf = &it->second;
        } else if (auto cit = own_.classes.find(qname.substr(0, dot)); cit != own_.classes.end()) {
            for (const ResolvedFunction& m : cit->second.methods) {
                if (m.name == qname.substr(dot + 1)) {
                    rf = &m;
                    break;
                }
            }
        }
        if (rf == nullptr || !overload_index.has_value()) return rf;
        return *overload_index < rf->overloads.size() ? &rf->overloads[*overload_index] : nullptr;
    }

    void collect_needed_import_aliases(const TypedNode& node) {
        if (node.type.has_value()) {
            record_id_alias(node.type->id);
        }
        // Collect exception types from catch handlers (Try nodes)
        if (node.kind == TypedNodeKind::Try && node.ast != nullptr) {
            const std::vector<AstValue>& handlers = node.ast->list("handlers");
            for (const AstValue& hv : handlers) {
                if (!hv.is_node()) continue;
                const AstNode& handler = hv.as_node();
                const AstNode* etype = handler.child("type");
                std::vector<const AstNode*> named;
                if (etype != nullptr && etype->kind() == "Tuple") {
                    for (const AstValue& ev : etype->list("elts")) {
                        if (ev.is_node()) named.push_back(&ev.as_node());
                    }
                } else if (etype != nullptr) {
                    named.push_back(etype);
                }
                for (const AstNode* name_node : named) {
                    if (name_node->kind() != "Name") continue;
                    std::string ename = name_node->string_field("id").value_or("");
                    if (!ename.empty()) {
                        TypeId cid = class_id_for_name(ename);
                        if (!cid.name.empty() && !cid.module.empty()) {
                            record_id_alias(cid);
                        }
                    }
                }
            }
        }
        for (const TypedNode& child : node.children) {
            collect_needed_import_aliases(child);
        }
    }

    void collect_needed_import_aliases(const TypedFunctionBody& body) {
        collect_needed_import_aliases(body.body);
    }

    std::string render_imported_name(const std::string& module, const std::string& name) {
        if (module.empty() || module == own_.dotted_name) return name;
        std::string key = module + "::" + name;
        auto it = imported_aliases_by_symbol_.find(key);
        if (it != imported_aliases_by_symbol_.end()) {
            needed_import_aliases_.insert(it->second);
            return it->second;
        }
        return module_namespace(module) + "::" + cpp_safe_identifier(name);
    }

    std::string render_class_name(const TypeId& id) {
        // Only the runtime's own exception classes have no module of their own.
        if (id.module.empty() && is_builtin_exception_name(id.name)) return cpp_exception_type(id.name);
        if (id.module.empty() || id.module == own_.dotted_name) return id.name;
        return render_imported_name(id.module, id.name);
    }

    std::string render() {
        std::ostringstream out;
        out << "// Generated by natpy. Do not edit by hand.\n\n";
        out << "#include \"" << module_own_header_include(own_.dotted_name) << "\"\n";
        const std::string source_includes_placeholder = "/*__natpy_source_includes__*/\n";
        out << source_includes_placeholder << "\n";
        out << "#include <array>\n#include <cmath>\n#include <new>\n#include <stdexcept>\n#include "
                "<string>\n#include <tuple>\n#include <utility>\n\n";

        // `cpp_only=True` (cpp-glue.md): a header only this module's own
        // `.cpp` needs, never its `.h` (emit_header.cpp skips it there).
        // Emitted once per unique header, in class-declaration order.
        // Module-level `__cpp_include__(...)` statements first, then each class's decorators.
        std::vector<const natpy::frontend::CppIncludeSpec*> own_cpp_includes;
        for (const natpy::frontend::CppIncludeSpec& spec : own_.cpp_includes) own_cpp_includes.push_back(&spec);
        for (const auto& [class_name, cls] : own_.classes) {
            for (const natpy::frontend::CppIncludeSpec& spec : cls.cpp_includes) own_cpp_includes.push_back(&spec);
        }
        {
            std::vector<std::string> seen;
            for (const natpy::frontend::CppIncludeSpec* spec : own_cpp_includes) {
                if (spec->header.empty() || !spec->cpp_only) continue;
                if (std::find(seen.begin(), seen.end(), spec->header) != seen.end()) continue;
                seen.push_back(spec->header);
                if (spec->header.front() == '<' && spec->header.back() == '>') {
                    out << "#include " << spec->header << "\n";
                } else {
                    out << "#include \"" << spec->header << "\"\n";
                }
            }
            if (!seen.empty()) out << "\n";
        }

        // Accessors for `cpp_only=True` specs' own `undef_capture` entries:
        // emit_header.cpp never sees these headers, so it never emits their
        // accessor functions either -- do it here, in this module's own
        // namespace, while the macro is still live (before the `#undef`
        // block right below undefines it, permanently, for this .cpp).
        {
            std::vector<std::string> emitted;
            std::ostringstream accessors;
            for (const natpy::frontend::CppIncludeSpec* spec : own_cpp_includes) {
                if (!spec->cpp_only) continue;
                for (const natpy::frontend::CppIncludeCapture& cap : spec->undef_capture) {
                    if (!cap.cpp_type.has_value()) continue;
                    if (std::find(emitted.begin(), emitted.end(), cap.symbol) != emitted.end()) continue;
                    emitted.push_back(cap.symbol);
                    std::string cpp_type = *cap.cpp_type == "int"     ? "int64_t"
                                            : *cap.cpp_type == "float" ? "double"
                                                                       : "bool";
                    accessors << "inline " << cpp_type << " natpy_captured_" << cap.symbol << "() { return "
                                 "static_cast<"
                              << cpp_type << ">(" << cap.symbol << "); }\n";
                }
            }
            if (!emitted.empty()) {
                out << namespace_open(own_.dotted_name) << "\n";
                out << accessors.str() << "\n";
                out << namespace_close(own_.dotted_name);
            }
        }

        // Mirror the header's own `undef_capture` protection (cpp-glue.md,
        // emit_header.cpp): this `.cpp` already `#include`d its own header
        // above, so every captured macro (`errno`, `SEEK_SET`, ...) was
        // already undefined-then-restored there. Standard headers included
        // just above may use the *real* macro internally (MSVC's headers
        // reference `errno`) and rely on that restoration. But this
        // module's own body, right below, needs those symbols undefined
        // again -- a plain, unscoped `#undef` (no push/pop) is enough here,
        // unlike in the header: nothing else ever `#include`s a `.cpp`
        // file, so there is no caller state to leave undisturbed once this
        // translation unit ends.
        //
        // This also covers every symbol captured by a directly `import`ed
        // module, not just this module's own: `from io import SEEK_SET`
        // re-exposes it here as a plain `using NatPy::io::SEEK_SET;`
        // (below, Pass 2) -- a bare occurrence of the identifier `SEEK_SET`
        // that the preprocessor would happily rewrite right back into `0`,
        // since `<cstdio>` is ambient in every generated TU regardless of
        // whether *this* module ever asked for it.
        {
            std::vector<std::string> captured_symbols;
            auto collect_spec = [&](const natpy::frontend::CppIncludeSpec& spec) {
                for (const natpy::frontend::CppIncludeCapture& cap : spec.undef_capture) {
                    if (std::find(captured_symbols.begin(), captured_symbols.end(), cap.symbol) !=
                        captured_symbols.end()) {
                        continue;
                    }
                    captured_symbols.push_back(cap.symbol);
                }
            };
            auto collect_from = [&](const ResolvedInterface& iface) {
                for (const natpy::frontend::CppIncludeSpec& spec : iface.cpp_includes) collect_spec(spec);
                for (const auto& [class_name, cls] : iface.classes) {
                    for (const natpy::frontend::CppIncludeSpec& spec : cls.cpp_includes) collect_spec(spec);
                }
            };
            collect_from(own_);
            for (const natpy::frontend::ImportDecl& imp : outline_.imports) {
                if (imp.kind != natpy::frontend::ImportKind::FromImport) continue;
                const ResolvedInterface* module_interface = find_module_interface(imp.module);
                if (module_interface != nullptr) collect_from(*module_interface);
            }
            if (!captured_symbols.empty()) {
                out << "// ensure the protection of preprocessor macros\n";
                for (const std::string& sym : captured_symbols) {
                    out << "#undef " << sym << "\n";
                }
                out << "\n";
            }
        }

        out << namespace_open(own_.dotted_name) << "\n";

        populate_import_aliases();
        // Pre-walk for the references the renderers can't record themselves:
        // bare-name uses (call callees, function-typed values) are emitted
        // directly from the AST, not through any ctx-based type rendering.
        collect_needed_import_aliases(typed_.top_level);
        collect_block_ast_name_aliases(typed_.top_level);
        for (const auto& [qname, body] : typed_.functions) {
            collect_needed_import_aliases(body);
            collect_block_ast_name_aliases(body.body);
            if (const ResolvedFunction* rf = find_resolved_function(qname)) {
                if (emitted_in_cpp(qname, *rf)) collect_signature_import_aliases(*rf);
            }
        }

        // Pass 1: render every definition and the top-level statements into
        // buffers first, recording the aliases they actually use -- including
        // types synthesized during codegen (e.g. the upcast cast-target a
        // `sorted()` call needs) that never appear in the source AST. Only
        // after the needed set is fully known is the alias block emitted
        // (Pass 2 below), so it can prune to exactly what the bodies
        // reference.
        std::ostringstream defs_text;
        for (const auto& [qname, body] : typed_.functions) {
            emit_function_def(defs_text, qname, body);
        }
        // Decorated public functions have no entry in `typed_.functions` (S5
        // stores only the hidden impl `<name>__natpy_impl_0`, function-
        // decorators.md §9) -- their whole body is synthesized here.
        for (const natpy::frontend::FunctionSig& fn : outline_.functions) {
            if (fn.decorator_apps.empty()) continue;
            auto fit = own_.functions.find(fn.name);
            if (fit == own_.functions.end()) continue;
            emit_decorated_function(defs_text, fn, fit->second);
        }
        // A module-level variable (e.g. `math.pi`, `sys.version`,
        // `items: list[int]`) is a namespace-scope C++ *reference*, bound to
        // a raw aligned byte buffer declared in the header, and constructed
        // lazily -- via placement new, in source order -- inside this
        // module's `__natpy_init_module__` rather than directly at its own
        // declaration (modules.md §6.4). This is what lets
        // `__natpy_init_module__` call every direct import's own init
        // function FIRST and so guarantee that a module-level initializer
        // reading another module's global always observes it fully
        // constructed, instead of relying on C++'s unspecified inter-TU
        // static-init order. Module top level is declarations-only (no
        // other statement kind can reach `typed_.top_level.children` -- S2
        // rejects everything else at module scope before S5 ever runs), so
        // every entry here is an `AnnAssign` naming a real module variable
        // with its own initializer expression. Deferring construction into
        // a function body needs no default constructor for the storage
        // type (a placement-new call works whether or not `T` is
        // default-constructible), so this applies uniformly to every
        // storage type (primitive, `str`, an ordinary class, a
        // `@value_type` dataclass, a non-default-constructible `Ref<T>`)
        // and to `Final` vars alike -- there is no default-constructible /
        // non-default-constructible split (the old `__module_init__`
        // design's pain point, before direct init replaced it -- this
        // reintroduces the init function but not that split).
        std::ostringstream module_var_decls_text;
        std::ostringstream module_var_init_stmts;
        // Everything `__natpy_init_module__` evaluates, keyed by source position: module variables and default cells.
        std::vector<std::tuple<int, int, std::string>> init_entries;
        // `Final[T]` constants with a compile-time-constant initializer are
        // lowered by emit_header.cpp straight to a header-defined `inline
        // constexpr` instead -- nothing for this module's own `.cpp` to
        // declare or placement-new (type_mapping.h's own comment on
        // constexpr_eligible_final_module_vars explains why; this set must,
        // and by construction does, agree with emit_header.cpp's).
        std::set<std::string> constexpr_final_vars =
            natpy::codegen::constexpr_eligible_final_module_vars(outline_, own_, &all_);
        {
            push_scope();
            for (const TypedNode& stmt : typed_.top_level.children) {
                const AstNode* target_ast = (stmt.kind == TypedNodeKind::AnnAssign && stmt.ast != nullptr)
                                                 ? stmt.ast->child("target")
                                                 : nullptr;
                std::string name = (target_ast != nullptr && target_ast->kind() == "Name")
                                        ? target_ast->string_field("id").value_or("")
                                        : std::string();
                auto var_it = name.empty() ? own_.variables.end() : own_.variables.find(name);
                if (var_it == own_.variables.end()) continue;
                mark_declared(name);
                if (constexpr_final_vars.count(name) != 0) continue;
                std::string t = cpp_storage_type(var_it->second, own_.dotted_name, &ctx_);
                std::string id = cpp_safe_identifier(name);
                // The reference declaration only computes an address (no
                // read/write of the not-yet-constructed object happens
                // here), so binding it ahead of the placement-new call
                // below -- which runs later, from __natpy_init_module__ --
                // is well-defined (basic.life): forming a reference/pointer
                // to storage is fine, only *using* it before the object's
                // lifetime begins is not.
                // Private to this .cpp: only the reference is the module variable's exported name.
                module_var_decls_text << "alignas(" << t << ") static unsigned char __natpy_storage_" << id
                                       << "[sizeof(" << t << ")];\n";
                module_var_decls_text << t << "& " << id << " = *reinterpret_cast<" << t << "*>(__natpy_storage_" << id
                                       << ");\n";
                const AstNode* raw_value_ast = stmt.ast->child("value");
                std::string value_text;
                std::ostringstream before;
                if (raw_value_ast == nullptr) {
                    value_text = t + "{}";
                } else {
                    if (is_none_literal(*raw_value_ast) && is_optional_storage(var_it->second)) {
                        value_text = "std::nullopt";
                    } else {
                        // Placement-new'd inside `__natpy_init_module__`, a block scope: the value's lambdas keep
                        // their capture-defaults (strip_capture_default is for values with no enclosing block).
                        const TypedNode& value = stmt.children[1];
                        value_text = lead(before, 1, value, Lifetime::Block, [&] {
                            return generator_into_slot(emit_stored_value_expr(value), value, var_it->second);
                        });
                    }
                }
                const natpy::diagnostics::SourceSpan& at = stmt.ast->span();
                const std::string init = "    new (__natpy_storage_" + id + ") " + t + "(" + value_text + ");\n";
                init_entries.push_back({at.line.value_or(0), at.column.value_or(0),
                                        before.str().empty() ? init : "    {\n" + before.str() + init + "    }\n"});
            }
            pop_scope();
        }
        // Once-evaluated default cells (functions-and-calls.md §6): an accessor over a function-local static,
        // evaluated by `__natpy_init_module__` where its `def` stands among the module variables -- CPython
        // evaluates a default when the `def` runs. A call ahead of that point (a module variable initializer
        // calling a function defined further down, a NameError in CPython) evaluates it then instead of reading
        // unconstructed storage.
        std::ostringstream default_cells_text;
        {
            std::set<std::string> defined;  // a method and its alias share theirs
            auto emit_cells = [&](const ResolvedFunction& fn) {
                for (const ResolvedParam* p : own_default_cells(fn, own_.dotted_name)) {
                    if (!defined.insert(p->default_cell).second) continue;
                    ResolvedParam raw = *p;
                    raw.default_cell.clear();
                    std::string t = cpp_storage_type(p->type, own_.dotted_name, &ctx_);
                    default_cells_text << t << "& " << p->default_cell << "() {\n    static " << t << " value = "
                                       << render_default_value_expr(raw, own_.dotted_name, &ctx_)
                                       << ";\n    return value;\n}\n";
                    init_entries.push_back({fn.span.line.value_or(0), fn.span.column.value_or(0),
                                            "    (void)" + p->default_cell + "();\n"});
                }
            };
            for (const auto& [name, fn] : own_.functions) emit_cells(fn);
            // A class variable's or class-body value's cell (ResolvedField::default_cell), evaluated where the
            // class body states it.
            auto emit_field_cell = [&](const ResolvedField& f) {
                if (f.default_cell.empty() || f.default_expr == nullptr) return;
                ResolvedParam raw;
                raw.name = f.name;
                raw.type = f.type;
                raw.passing = f.type.passing();
                raw.has_default = true;
                raw.default_expr = f.default_expr;
                std::string t = cpp_storage_type(f.type, own_.dotted_name, &ctx_);
                default_cells_text << t << "& " << f.default_cell << "() {\n    static " << t << " value = "
                                   << render_default_value_expr(raw, own_.dotted_name, &ctx_)
                                   << ";\n    return value;\n}\n";
                init_entries.push_back({f.span.line.value_or(0), f.span.column.value_or(0),
                                        "    (void)" + f.default_cell + "();\n"});
            };
            for (const auto& [cls_name, ci] : own_.classes) {
                for (const ResolvedFunction& m : ci.methods) emit_cells(m);
                for (const ResolvedField& f : ci.fields) emit_field_cell(f);
                for (const ResolvedField& f : ci.class_vars) emit_field_cell(f);
            }
        }
        std::stable_sort(init_entries.begin(), init_entries.end(), [](const auto& a, const auto& b) {
            return std::tie(std::get<0>(a), std::get<1>(a)) < std::tie(std::get<0>(b), std::get<1>(b));
        });
        for (const auto& entry : init_entries) module_var_init_stmts << std::get<2>(entry);
        if (!module_var_decls_text.str().empty()) module_var_decls_text << "\n";

        for (const natpy::frontend::ImportDecl& imp : outline_.imports) {
            if (imp.kind != natpy::frontend::ImportKind::FromImport) continue;
            const ResolvedInterface* module_interface = find_module_interface(imp.module);
            for (const auto& sym : imp.symbols) {
                std::string local = sym.alias.value_or(sym.name);
                // C++-emission spellings: a symbol whose Python name collides
                // with a C++ keyword or a CRT-reserved identifier (`environ`)
                // is renamed in generated code (cpp_safe_identifier), but
                // `local` itself stays the Python name for the
                // needed_import_aliases_ bookkeeping below.
                std::string safe_local = cpp_safe_identifier(local);
                // Follow a re-export hop (modules.md §1a): `module_interface`
                // is the module this `from` names; if it only re-exported
                // `sym.name`, the real declaration -- and the interface that
                // describes its kind -- is in the canonical origin module.
                std::string origin_module = imp.module;
                std::string origin_name = sym.name;
                const ResolvedInterface* origin_interface = module_interface;
                if (module_interface != nullptr) {
                    auto rx = module_interface->reexports.find(sym.name);
                    if (rx != module_interface->reexports.end()) {
                        origin_module = rx->second.module;
                        origin_name = rx->second.name;
                        origin_interface = find_module_interface(origin_module);
                    }
                }
                // `copy`/`dataclasses` intrinsic functions are lowered inline, so they need no alias (and their
                // header is never included by an importer of the re-exporting module).
                if (is_external_intrinsic_module(origin_module)) continue;
                std::string qualified = module_namespace(origin_module) + "::" + cpp_safe_identifier(origin_name);
                bool is_type_alias = origin_interface != nullptr && origin_interface->type_aliases.count(origin_name) != 0;
                bool is_generic_alias =
                    origin_interface != nullptr && origin_interface->generic_type_aliases.count(origin_name) != 0;
                if (is_type_alias || is_generic_alias) continue;
                // Only emit aliases for symbols this .cpp actually references
                // (by type, by name, or in a signature) -- the S2.5 implicit
                // `from builtins import ...` otherwise leaves ~30 mostly-unused
                // aliases in every module's .cpp.
                if (needed_import_aliases_.empty() || needed_import_aliases_.count(local) == 0) {
                    continue;
                }
                bool is_class = origin_interface != nullptr && origin_interface->classes.count(origin_name) != 0;
                // An erased IntEnum/StrEnum declares no C++ type at all
                // (value-vs-reference.md §7), so there is nothing for a
                // `using` alias to name -- its member reads inline as
                // literals and its helpers are reached fully qualified.
                if (is_class && natpy::sema::is_erased_enum_kind(
                                    origin_interface->classes.at(origin_name).enum_kind)) {
                    continue;
                }
                // A reference can bind neither a function template nor an overload set.
                bool is_generic_function = origin_interface != nullptr &&
                                           origin_interface->functions.count(origin_name) != 0 &&
                                           (!origin_interface->functions.at(origin_name).type_params.empty() ||
                                            !origin_interface->functions.at(origin_name).overloads.empty());
                if (is_class && !origin_interface->classes.at(origin_name).type_params.empty()) {
                    // Generic class: plain using-declaration (`using
                    // NatPy::builtins::list;`), referenced bare as `list<T>`; an `as`
                    // spelling needs an alias template, which forwards to the
                    // (possibly constrained) class template.
                    if (local != origin_name) {
                        out << "template <typename... __Args> using " << safe_local << " = " << qualified
                            << "<__Args...>;\n";
                    } else {
                        out << "using " << qualified << ";\n";
                    }
                } else if (is_class) {
                    // Non-generic class: alias (`using str = NatPy::builtins::str;`)
                    out << "using " << safe_local << " = " << qualified << ";\n";
                } else if (local == origin_name) {
                    // Function or other symbol under its own name: using declaration
                    out << "using " << qualified << ";\n";
                } else if (is_generic_function) {
                    out << "template <typename... __Args>\n";
                    out << "inline auto " << safe_local << "(__Args&&... __args) -> decltype(" << qualified
                        << "(std::forward<__Args>(__args)...)) { return " << qualified
                        << "(std::forward<__Args>(__args)...); }\n";
                } else {
                    // Function or other symbol with alias: inline auto& reference
                    out << "inline auto& " << safe_local << " = " << qualified << ";\n";
                }
            }
        }
        out << "\n";

        // Pass 3: emit the pre-rendered definitions and top-level body.
        // The per-class `type` descriptor definitions come first: they are
        // what emit_header.cpp left declared-but-undefined so that including
        // this module's header doesn't instantiate `natpy_make_ref<type>` (and
        // SGCL's allocator chain behind it) in every consumer TU. Emitting
        // them ahead of the module variables keeps any `s__class__()` a
        // variable initializer calls defined before that initializer runs.
        out << with_class_macro(type_descriptor_definitions_) << "\n";
        out << module_var_decls_text.str();
        out << default_cells_text.str();
        out << defs_text.str();

        // Property descriptors have no free module-scope accessor functions
        // -- see emit_header.cpp's matching comment. Every property-descriptor
        // read lowers to the nested `type` class's own `__prop_<name>()`
        // accessor.

        // `__natpy_init_module__` definition (declared in the header,
        // modules.md §6.4): a function-local static guard makes a repeated
        // or diamond-shaped call a no-op (also breaking infinite recursion
        // on an import cycle, matching CPython's own registration-before-
        // execution behavior for `sys.modules`), then every direct import's
        // own `__natpy_init_module__` runs to completion FIRST -- exactly
        // CPython's "every import finishes before the importer's own
        // top-level code runs" guarantee -- and only then this module's own
        // variables placement-new in source order (module_var_init_stmts,
        // built alongside module_var_decls_text above). A module never
        // reached (transitively) from `--main` therefore has its
        // `__natpy_init_module__` never called and its variables never
        // constructed, matching CPython's import semantics for an unreached
        // module (the other open question modules.md §6.4 used to flag).
        {
            std::vector<std::string> import_modules;
            for (const natpy::frontend::ImportDecl& imp : outline_.imports) {
                if (imp.module == own_.dotted_name) continue;
                if (std::find(import_modules.begin(), import_modules.end(), imp.module) != import_modules.end()) {
                    continue;
                }
                import_modules.push_back(imp.module);
            }
            out << "void __natpy_init_module__() {\n";
            out << "    static bool __natpy_module_initialized = false;\n";
            out << "    if (__natpy_module_initialized) return;\n";
            out << "    __natpy_module_initialized = true;\n";
            for (const std::string& mod : import_modules) {
                out << "    " << module_namespace(mod) << "::__natpy_init_module__();\n";
            }
            out << module_var_init_stmts.str();
            out << "}\n";
        }

        out << namespace_close(own_.dotted_name);
        if (own_.dotted_name == "builtins") {
            if (ctx_.emit_line_directives) out << kLineDirectiveResetSentinel;
            out << emit_runtime_owner();
        }
        std::string text = out.str();
        {
            // The module's own header forward-declares what it merely refers to; this .cpp needs those headers
            // for the types its code builds, destroys and calls through (header_deps.h).
            const size_t at = text.find(source_includes_placeholder);
            text.replace(at, source_includes_placeholder.size(),
                         render_source_includes(plan_source_includes(typed_, own_, outline_, all_, text,
                                                                     forward_decl_imports_)));
        }
        text = without_unused_aliases(with_short_module_names(std::move(text), own_, all_));
        if (!ctx_.emit_line_directives) return text;
        return resolve_line_directive_resets(text, module_source_relpath(own_.dotted_name));
    }

private:
    const TypedModule& typed_;
    const ResolvedInterface& own_;
    const ModuleOutline& outline_;
    const std::map<std::string, ResolvedInterface>& all_;
    AnnotationContext ctx_;
    // Verbatim text handed over by emit_header (its `out_cpp_definitions`
    // out-parameter): this module's out-of-line `type` descriptor
    // constructors and `s__class__()` bodies. Empty on the
    // render_generic_definition path, which emits no namespace of its own.
    std::string type_descriptor_definitions_;
    // `-fforward-decl-imports`: the imported headers this .cpp includes beyond its own are chosen by header_deps.h
    // (the module's own header may forward-declare what it uses), not inherited from the header.
    bool forward_decl_imports_ = false;
    // The enclosing function's/method's rendered C++ return-type spelling
    // (`render_return_type`'s result), set
    // for the body's duration and empty while inside a nested `def`. A
    // `return <expr>` whose value's static type is a strict subclass of a
    // `Base | None` return type needs an explicit `Ref<Base>(...)` upcast
    // (upcast_ref_into_nullable): C++ won't chain the two user-defined
    // conversions Ref<Derived> -> Ref<Base> -> NullableRef<Base> implicitly.
    std::string current_return_cpp_type_;

    // The same return type as a resolved type, for the decisions the
    // rendered spelling above cannot answer -- chiefly whether a bare
    // `return None` lands in an opaque type parameter's nullable storage
    // (`none_literal_for`). Empty while inside a nested `def`.
    std::optional<natpy::sema::ResolvedType> current_return_type_;

    // The receiver's source-spelled name for the function/method body
    // currently being emitted (TypedFunctionBody::receiver_name, set by
    // checker.cpp's walk_method) -- empty for a free function or a static
    // method, which have no receiver. self/cls are a naming convention, not
    // a reserved keyword (matching CPython), so `resolved_name` below
    // substitutes whatever name this actually is, not a literal "self"/"cls".
    std::string receiver_name_;
    // Non-null only while emitting a @classmethod's own body: the enclosing
    // class, so `emit_call`'s Name-callee branch can recognize `cls(...)`
    // (the receiver called as a constructor -- functions-and-calls.md's
    // self/cls note) even though `cls`'s raw identifier text is not the
    // class's own name and so wouldn't resolve through class_id_for_name.
    const ClassInterface* receiver_class_for_construction_ = nullptr;


    // Non-null for the duration of emit_method/emit_constructor's own body:
    // the class whose method is currently being emitted -- lets emit_call's
    // `super().<method>(...)` branch (any method, any position, not just the
    // leading `super().__init__()` statement is_super_init_call_stmt already
    // special-cases) find the *direct* base class to statically qualify the
    // call against, mirroring Python's own single-base `super()` semantics.
    const ClassInterface* current_method_owner_class_ = nullptr;

    // The lambdas and nested `def`s around the code being emitted, within the current function. Inside one,
    // `super()` spells the `this` it would leave implicit, which own_self_in_closure must see.
    int closure_depth_ = 0;
    // Enclosing lambdas with parameters: C++ sees those as `auto`, so what is reached through them is dependent.
    int auto_param_depth_ = 0;

    // Generator-body emission state (control-flow.md §3), set for the
    // duration of emit_free_function/emit_method's body: true while emitting a generator
    // function's own body (never set for a nested `def`'s own body -- that
    // has no generator-state lookup path here at all), so
    // emit_stmt's Return case can lower a bare `return` to `co_return;`
    // instead of an ordinary `return;`.
    bool current_function_is_generator_ = false;
    // Names of walrus targets whose NamedExpr occurrence renders as a real C++ assignment expression (`(name =
    // value)`) rather than a bare read -- flagged by hoist_statement_walrus_targets right before the statement
    // containing it is emitted, reset per function body (begin_function_body). A name stays flagged for the rest of
    // the body: every later `:=` on it is a fresh assignment too (the name is an ordinary function-scope local).
    std::set<std::string> walrus_assignment_names_;
    // The NamedExpr nodes whose statement also reads their target outside the walrus itself (the receiver of
    // `x.m(x := y)`, an earlier argument, the base of `x.a.m(...)`): they lower through natpy_walrus_rebind, which
    // keeps the old value alive until the full-expression ends (control-flow.md §5, "evaluation order"). Filled by
    // hoist_statement_walrus_targets; an ordinary walrus stays the plain `(name = value)`.
    std::set<const TypedNode*> walrus_hold_nodes_;
    // Walrus targets of a super().__init__() argument, already computed by the delegating constructor
    // (emit_delegating_walrus_ctor) and declared under their own name -- the one shape emit_named_expr reads back
    // rather than assigns.
    std::set<std::string> walrus_prebound_names_;
    // Generator-method-on-a-temporary-receiver lifetime fix (emit_for's
    // `is_generator_iter` branch): a lazy generator's coroutine frame only
    // actually dereferences its captured `this` on its first `.resume()`
    // (`initial_suspend()` is `suspend_always`), which happens *after* the
    // full-expression that called the generator method returns -- so
    // `for x in SomeClass(...).some_gen_method():` would otherwise capture
    // a `this` into the coroutine that dangles the moment the `SomeClass(...)`
    // temporary is destroyed at the end of that full-expression (masked
    // under the GC backend, where nothing frees the object promptly; a real
    // use-after-free/SIGSEGV under --no-gc, where dropping the refcount to
    // zero frees it immediately). emit_for hoists such a receiver into a
    // named local whose lifetime spans the whole loop, then sets this to
    // that local's name so emit_call's `receiver_text` uses it -- for
    // exactly the one enclosing Call node -- instead of re-emitting (and
    // re-evaluating) the original temporary-producing receiver expression.
    // Consumed (reset to nullopt) the first time emit_call reads it.
    std::optional<std::string> forced_call_receiver_text_;
    // The body is spliced into the module's header (an `@__inline__` one), so every image that includes it compiles it:
    // a function-local static would be one per image, hence emit_default_cell's registry cell.
    bool body_in_header_ = false;
    // See set_enclosing_class_is_generic's doc comment. Defaults false (an
    // ordinary, non-generic-class method), which is correct for every
    // SourceEmitter never routed through render_generic_definition.
    bool enclosing_class_is_generic_ = false;

    // The class whose method/constructor/destructor body is being emitted; a C++ member of the same
    // name as a module-level function hides it from an unqualified call.
    const ClassInterface* member_scope_class_ = nullptr;
    struct MemberScope {
        const ClassInterface*& slot;
        const ClassInterface* saved;
        MemberScope(const ClassInterface*& s, const ClassInterface* ci) : slot(s), saved(s) { slot = ci; }
        ~MemberScope() { slot = saved; }
    };
    // True while emitting the body of a generic function (C++ template): its calls to this module's
    // functions stay unqualified so a function declared later in the header is still found at instantiation.
    bool in_generic_function_ = false;
    struct GenericFunctionScope {
        bool& slot;
        bool saved;
        GenericFunctionScope(bool& s, bool generic) : slot(s), saved(s) { slot = saved || generic; }
        ~GenericFunctionScope() { slot = saved; }
    };
    // A call to one of this module's own functions is namespace-qualified unless it sits in a template
    // body. Every runtime helper reachable by argument-dependent lookup carries a `natpy_` prefix, so the
    // unqualified template-body calls can never be outranked by one.
    bool own_function_call_needs_qualification(const std::string& name) {
        if (member_hides_module_function(name)) return true;
        if (in_generic_function_) return false;
        return member_scope_class_ == nullptr || member_scope_class_->type_params.empty();
    }
    bool member_hides_module_function(const std::string& name) {
        if (member_scope_class_ == nullptr) return false;
        if (find_method_recursive(*member_scope_class_, name, ctx_) != nullptr) return true;
        for (const ResolvedField& f : member_scope_class_->fields) {
            if (f.name == name) return true;
        }
        return false;
    }
    // Unique-per-emission counter for forced_call_receiver_text_'s hoisted
    // local names, so nested/sibling hoisted loops in the same function
    // never collide.
    int generator_receiver_hoist_counter_ = 0;
    // Frozen regions (refcount-elision.md Phase 3c): the lists whose storage start / length the enclosing
    // region loops read once, by list name -> the C++ names of those two hoisted values. Only a subscript the
    // analysis marked (TypedAnnotations::list_index_hoisted) reads through them.
    std::vector<std::pair<std::string, std::pair<std::string, std::string>>> hoisted_lists_;
    // The hoisted storage names (`__lb_<l>`) read as a mutable `begin()`: their region also stores plain data
    // elements (TypedAnnotations::region_mutable_lists), which go through them too.
    std::unordered_set<std::string> mutable_hoists_;
    // The hoisted storages (`__lb_<L>`) whose region guard (TypedAnnotations::region_len_guards) holds in the
    // branch being emitted: a guarded index into one of them needs no check there (refcount-elision.md Phase 3d).
    std::unordered_set<std::string> guarded_hoists_;
    // Phase 3f: the kind of each hoisted storage that is not a list (`__lb_<k>` -> kind), the array element C++ type
    // (`double` / `int64_t`) and kind variable (`__tk_<k>`) of a hoisted array, and the C element type of the arrays
    // specialized in the typecode dispatch case being emitted.
    struct HoistShape {
        natpy::ir::HoistKind kind = natpy::ir::HoistKind::List;
        std::string elem;
        std::string tk;
        std::string base;  // the C++ text of the sequence (a handle), for its cold paths
    };
    std::unordered_map<std::string, HoistShape> hoist_shapes_;
    int chain_hoists_ = 0;
    std::unordered_map<std::string, std::string> array_ctype_;
    const HoistShape* hoist_shape(const std::string& lb) const {
        auto it = hoist_shapes_.find(lb);
        return it == hoist_shapes_.end() ? nullptr : &it->second;
    }
    // The hoist a subscript the analysis marked (list_index_hoisted) reads: its RegionHoist key, or its bare name.
    const std::pair<std::string, std::string>* subscript_hoist(const TypedNode& node) const {
        if (!node.annotations.list_index_hoisted || node.children.empty()) return nullptr;
        if (!node.annotations.hoist_key.empty()) return hoisted_list(node.annotations.hoist_key);
        if (node.children[0].kind != TypedNodeKind::Name || node.children[0].ast == nullptr) return nullptr;
        return hoisted_list(node.children[0].ast->string_field("id").value_or(""));
    }
    bool hoisted_index_unchecked(const TypedNode& node, const std::string& lb) const {
        return node.annotations.list_index_in_range ||
               (node.annotations.list_index_guarded && guarded_hoists_.count(lb) != 0);
    }
    const std::pair<std::string, std::string>* hoisted_list(const std::string& name) const {
        for (auto it = hoisted_lists_.rbegin(); it != hoisted_lists_.rend(); ++it) {
            if (it->first == name) return &it->second;
        }
        return nullptr;
    }
    // Sub-expressions already evaluated into a named local: emit_expr renders
    // such a node as that local instead of re-evaluating it. Set by
    // emit_aug_assign so `recv.x OP= v` / `recv[i] OP= v` evaluate `recv`
    // and `i` once for both the read and the write-back, as CPython does.
    std::map<const TypedNode*, std::string> hoisted_expr_text_;
    // C++ statements that run ahead of the expression they belong to: the operands Python evaluates first
    // (evaluation_order.h) and the loops of a comprehension. Whoever renders a statement writes them before it
    // (`led`); an expression evaluated only sometimes, or after something else that shows, keeps its own in a lambda.
    struct Prelude {
        std::vector<std::string> statements;  // each one or more lines, indented from column 0
        // One of them holds an object whose release at the end of the block, not of the expression, would show or
        // would keep a container alive.
        bool holds = false;
        // The local the statements leave the expression's own value in, when that is all the expression reads.
        std::string result;

        bool empty() const { return statements.empty(); }
        void add(std::string statement, bool holds_object = false) {
            statements.push_back(std::move(statement));
            holds = holds || holds_object;
        }
        void append(Prelude&& o) {
            for (std::string& s : o.statements) statements.push_back(std::move(s));
            holds = holds || o.holds;
        }
    };
    // One expression being rendered: its operands, and what each needs to have run.
    struct OperandGroup {
        std::vector<Operand> operands;
        std::vector<Prelude> preludes;
        std::vector<std::string> locals;  // a hoisted operand's local
        std::vector<std::string> values;  // ... and what it is initialized with
        std::vector<std::optional<std::string>> texts;
        std::vector<int> reads;  // how many times the expression asked for it
    };
    std::map<const TypedNode*, std::pair<OperandGroup*, size_t>> operand_slots_;
    std::map<const TypedNode*, Prelude*> led_;
    // Expressions written without hoists, and operands not given up, because their lowering cannot (render_with_operands).
    std::set<const TypedNode*> unordered_;
    std::set<const TypedNode*> read_twice_;
    // The statements of the expression being rendered itself, after its operands'.
    Prelude* own_prelude_ = nullptr;
    // Whether they end up in a lambda of that expression alone.
    bool own_prelude_in_lambda_ = false;
    // One entry per loop being emitted, innermost last: the flag a `break` sets for that loop's `else:` clause
    // (emit_loop_with_else), or empty for a loop without one.
    std::vector<std::string> loop_break_flags_;

    // One per `try ... finally` whose protected region is being emitted: a `return`/`break`/`continue` leaving
    // that region records itself here and jumps to the frame's label (emit_try / emit_leave).
    struct FinallyFrame {
        int id;
        int loop_depth;  // loop_depth_ where the try statement sits
        bool uses_return = false;
        bool uses_break = false;
        bool uses_continue = false;
    };
    std::vector<FinallyFrame> finally_stack_;
    int finally_counter_ = 0;
    bool has_return_slot_ = false;
    // What a bare `raise` re-raises, innermost last: a handler's exception (and, in a generator's bare `except:`,
    // the close signal it may be handling instead) or, in an inline finally, the exception it is running for, if any.
    struct RaiseContext {
        bool is_finally;
        std::string saved_exc;  // a handler's `NullableRef<Exception>`, a finally's `std::exception_ptr`
        std::string signal;     // a handler's close-signal `std::exception_ptr`, when it has one
    };
    std::vector<RaiseContext> raise_contexts_;
    int loop_else_counter_ = 0;
    int try_counter_ = 0;

    // ---- lexical scope tracking ------------------------------------------------
    //
    // Python's `if`/`for`/`while`/`try` never open a new *variable* scope
    // (assignment is function-scoped); C++'s `{ }` always does. This emitter
    // opens a matching C++ block per Python block, declares a local at the
    // first binding it emits when no declaration of it is in scope yet, and
    // relies on local_decl_plan.h (control-flow.md §5) to declare, ahead of
    // time and in the right enclosing block, every local whose first binding
    // doesn't lexically enclose all of its later uses (emit_planned_decls).
    // Narrowed reads (nullability.md §4) need no scope tracking of their own:
    // there is no shadow declaration to fall in or out of C++ block scope --
    // `TypedAnnotations::narrowing` converts storage inline at each read, driven by the
    // checker's own narrow_env_ facts recorded on the read as annotations.narrowed_from.
    // Per-name state (deferred storage, borrowed/catch-bound) is looked up
    // innermost-first and stops at the frame that declares the name, so a
    // fresh inner binding of the same spelling (a comprehension target, a
    // lambda/nested-def parameter) hides the enclosing local's.
    enum class DeferredStorage { NullableRef, Optional };
    struct Scope {
        std::set<std::string> declared;
        // The `global` names among `declared` (TypedFunctionBody::global_names): declared like a parameter so an
        // assignment writes the module variable, but a module variable for everything else.
        std::set<std::string> globals;
        std::map<std::string, std::string> substitutions;  // Python name -> C++ spelling (add_substitution)
        // Locals declared ahead of their first assignment
        // (declare_unassigned_local) whose C++ type has no usable default
        // state, mapped to the storage standing in for it: a `Ref<T>` (whose
        // default constructor is deleted, nullability.md) is held as
        // `NullableRef<T>`, any other such type as `std::optional<T>`. Every
        // write needs no special handling (both accept a plain value through
        // `operator=`); every read unwraps it (local_value_text) for the rest
        // of the name's lexical scope. Sound because checker.cpp's
        // definite-assignment tracking (mark_uninitialized/
        // check_name_initialized) rejects a read before the first write, so
        // the unwrap never observes the empty state in a well-typed program.
        std::map<std::string, DeferredStorage> deferred;
        // Refcount elision (S5.5, Phase 3): locals emitted as a bare `T*`
        // borrowed alias of a parameter rather than an owning
        // `NatPy::rt::Ref<T>`. Every read stays a `name->...` dereference
        // (the analysis proved the cursor is only ever used that way), so
        // resolved_name needs no special case -- this set exists only so a
        // later reassignment/declaration check knows the name is already a
        // pointer alias.
        std::set<std::string> borrowed;
    };
    std::vector<Scope> scopes_;
    // The loop variables of the enclosing `for i in range(...)` loops whose body provably never rebinds `i` and
    // whose values stay in `[0, bound)` (range_index_bound): name -> that bound. `T[i]` of a fixed tuple with at
    // least `bound` slots needs no index check (emit_subscript).
    std::map<std::string, int64_t> bounded_loop_index_;
    // The variables of the range loops being emitted that nothing else assigns.
    KnownInts known_ints_;
    // Makes `name` a variable of values `range` (nullopt: any) until the end of the scope.
    struct KnownIntScope {
        KnownInts& known;
        KnownInts outer;
        KnownIntScope(KnownInts& k, const std::string& name, const std::optional<IntRange>& range) : known(k), outer(k) {
            known.erase(name);
            if (range.has_value()) known.emplace(name, *range);
        }
        explicit KnownIntScope(KnownInts& k) : known(k), outer(std::exchange(k, {})) {}
        ~KnownIntScope() { known = std::move(outer); }
    };
    std::optional<std::set<std::string>> own_constexpr_final_vars_;
    // Where each function-scoped local is declared (local_decl_plan.h), filled per body as it is emitted.
    natpy::codegen::LocalDeclPlan local_decl_plan_;
    void push_scope() { scopes_.emplace_back(); }
    void pop_scope() { scopes_.pop_back(); }
    // A `Name` that denotes a class (`KeyError`, `MyClass`) rather than a variable holding one: emit_name renders its
    // class object, so it has no storage to read or borrow directly.
    bool names_class_value(const TypedNode& n) {
        if (n.annotations.builtin_class_value) return true;
        if (n.ast == nullptr || !n.type.has_value() || n.type->id.name != "type" ||
            !(n.type->id.module.empty() || n.type->id.module == "builtins")) {
            return false;
        }
        std::string id = n.ast->string_field("id").value_or("");
        return !is_declared(id) && !is_borrowed(id) && own_.variables.count(id) == 0;
    }

    bool is_declared(const std::string& name) const {
        for (const Scope& s : scopes_) {
            if (s.declared.count(name) != 0) return true;
        }
        return false;
    }
    void mark_declared(const std::string& name) {
        if (!scopes_.empty()) scopes_.back().declared.insert(name);
    }
    void mark_global(const std::string& name) {
        mark_declared(name);
        if (!scopes_.empty()) scopes_.back().globals.insert(name);
    }
    // Whether `name` is a variable of the function being emitted (or of an enclosing one, which a closure
    // captured by value): only its own frame can rebind it. A module variable, `global` ones included, is not.
    bool is_frame_local(const std::string& name) {
        for (auto it = scopes_.rbegin(); it != scopes_.rend(); ++it) {
            if (it->globals.count(name) != 0) return false;
            if (it->declared.count(name) != 0) return true;
        }
        return false;
    }
    static bool subtree_walrus_binds(const TypedNode& n, const std::string& name) {
        if (n.kind == TypedNodeKind::NamedExpr && n.ast != nullptr) {
            const AstNode* target = n.ast->child("target");
            if (target != nullptr && target->string_field("id").value_or("") == name) return true;
        }
        for (const TypedNode& c : n.children) {
            if (subtree_walrus_binds(c, name)) return true;
        }
        return false;
    }
    // Whether `arg` may be bound as is to a `const T&` aggregate parameter (value-vs-reference.md §4a): nothing
    // the call `call` runs can change the object it denotes. A prvalue lives until the full-expression ends and
    // nothing else names it; a variable of this frame only this frame can rebind -- unless a walrus among the
    // same call's arguments does. Everything else (a module variable, a field, a container element, a value a
    // native accessor returns by reference) is copied by the caller.
    bool const_ref_arg_is_stable(const TypedNode& arg, const TypedNode& call) {
        if (arg.annotations.pin_read) return true;  // already read as an owning copy (store-effects.md)
        switch (arg.kind) {
            case TypedNodeKind::Constant:
            case TypedNodeKind::TupleExpr:
            case TypedNodeKind::BinOp:
            case TypedNodeKind::UnaryOp:
                return true;
            case TypedNodeKind::Attribute:
                return arg.annotations.enum_member_access;
            case TypedNodeKind::Call: {
                // `v.front()` on a libcpp container is a reference into it; every NatPy function returns by value.
                const AstNode* func = arg.ast != nullptr ? arg.ast->child("func") : nullptr;
                const AstNode* receiver = func != nullptr && func->kind() == "Attribute" ? func->child("value") : nullptr;
                for (const TypedNode& c : arg.children) {
                    if (receiver == nullptr || c.ast != receiver || !c.type.has_value()) continue;
                    if (c.type->is_native_cpp || natpy::sema::is_native_cpp_module(c.type->id.module)) return false;
                }
                return true;
            }
            case TypedNodeKind::Name: {
                if (arg.ast == nullptr) return false;
                std::string id = arg.ast->string_field("id").value_or("");
                return is_frame_local(id) && !subtree_walrus_binds(call, id);
            }
            default:
                return false;
        }
    }
    // The same rule on an operator path (value-vs-reference.md §4a): `text`, an operand `arg` of the
    // operator `site` that a dunder binds to a parameter of type `param_type` passed as `passing`, is
    // passed as a copy when that parameter is a `const T&` aggregate and the dunder could change the
    // object `arg` names while it runs. A boxed operand is already a fresh object.
    std::string copy_unstable_aggregate_arg(const std::string& text, const TypedNode& arg, const TypedNode& site,
                                            const ResolvedType& param_type, ParamPassing passing) {
        if (passing != ParamPassing::ConstRef || !natpy::sema::is_aggregate_param_type(param_type)) return text;
        if (arg.annotations.conversions.has(ConversionKind::Box) || const_ref_arg_is_stable(arg, site)) return text;
        return "NatPy::rt::natpy_copy(" + text + ")";
    }
    // copy_unstable_aggregate_arg for the dunder `dunder` of `self_type`'s class (a forward or reflected
    // binary dunder, `__contains__`, `__getitem__`/`__setitem__`/`__delitem__`, a property setter):
    // `arg` is its parameter `index` (after `self`), in the signature or in any of its `@overload`s.
    std::string copy_unstable_dunder_arg(const std::string& text, const TypedNode& arg, const TypedNode& site,
                                         const std::optional<ResolvedType>& self_type, const std::string& dunder,
                                         size_t index) {
        if (text == "this") return emit_stored_value_expr(arg);  // a bare `self`: the parameter takes a handle
        if (!self_type.has_value() || !arg.type.has_value() || !natpy::sema::is_aggregate_param_type(*arg.type)) {
            return text;
        }
        const ClassInterface* ci = find_class_interface(self_type->id, ctx_);
        const ResolvedFunction* m = ci != nullptr ? find_method_recursive(*ci, dunder, ctx_) : nullptr;
        if (m == nullptr) return text;
        auto const_ref_at = [&](const ResolvedFunction& f) {
            return index < f.params.size() && f.params[index].passing == ParamPassing::ConstRef &&
                   natpy::sema::is_aggregate_param_type(f.params[index].type);
        };
        const ResolvedFunction* binding = m;
        for (const ResolvedFunction& ov : m->overloads) {
            if (const_ref_at(ov)) binding = &ov;
        }
        if (!const_ref_at(*binding)) return text;
        return copy_unstable_aggregate_arg(text, arg, site, binding->params[index].type, ParamPassing::ConstRef);
    }
    void mark_deferred(const std::string& name, DeferredStorage storage) {
        if (!scopes_.empty()) scopes_.back().deferred[name] = storage;
    }
    void mark_borrowed(const std::string& name) {
        if (!scopes_.empty()) scopes_.back().borrowed.insert(name);
    }
    // Whether some frame, searched innermost-first and stopping at the frame that declares `name` (see the
    // lexical-scope note above), carries the per-name state `has_state` tests for.
    template <typename Pred>
    bool frame_state(const std::string& name, Pred&& has_state) {
        for (auto it = scopes_.rbegin(); it != scopes_.rend(); ++it) {
            if (has_state(*it)) return true;
            if (it->declared.count(name) != 0) return false;
        }
        return false;
    }
    bool is_borrowed(const std::string& name) {
        return frame_state(name, [&](const Scope& s) { return s.borrowed.count(name) != 0; });
    }
    std::optional<DeferredStorage> deferred_storage(const std::string& name) const {
        for (auto it = scopes_.rbegin(); it != scopes_.rend(); ++it) {
            auto found = it->deferred.find(name);
            if (found != it->deferred.end()) return found->second;
            if (it->declared.count(name) != 0) return std::nullopt;
        }
        return std::nullopt;
    }
    // A read of local `name`'s current value: the variable itself, unwrapped when it is deferred
    // storage (Scope::deferred). Narrowed reads are converted separately, at the point of use, by
    // TypedAnnotations::narrowing -- this helper never needs to special-case them.
    std::string local_value_text(const std::string& name, bool moved = false) {
        std::string text = resolved_name(name);
        if (moved) text = "std::move(" + text + ")";
        std::optional<DeferredStorage> storage = deferred_storage(name);
        if (!storage.has_value()) return text;
        return text + (*storage == DeferredStorage::NullableRef ? ".unwrap()" : ".value()");
    }
    // Refcount elision Phase 5 (refcount-elision.md, "Nullable-local dereference"). A read whose consumer may use the
    // object through a raw pointer, for the same null check and without the retain and release of an `unwrap()`: a
    // `NullableRef` local or field the analyses lend (TypedAnnotations::deref_borrow_read), unwrapped once, and a
    // narrowed read of a borrowed parameter. `storage` is the read before any step.
    std::optional<std::string> lent_pointer(const TypedNode& n, const std::string& storage) {
        const TypedAnnotations& a = n.annotations;
        const bool narrowed = a.narrowed_from.has_value();
        if (is_borrowed_name(n)) return narrowed ? std::optional(storage) : std::nullopt;
        if (!a.deref_borrow_read || a.pin_read || a.gives_up()) return std::nullopt;
        const std::vector<Conversion>& steps = a.narrowing.steps();
        const bool unwraps = narrowed && steps.size() == 1 && steps[0].kind == ConversionKind::Unwrap &&
                             !a.narrowed_from->is_type_param && !is_optional_storage(*a.narrowed_from);
        if (n.kind == TypedNodeKind::Name) {
            const std::string name = name_of(n);
            if (current_function_is_generator_ || !is_declared(name) || is_substituted(name)) return std::nullopt;
            const bool deferred = deferred_storage(name) == DeferredStorage::NullableRef;
            if (narrowed ? !unwraps || deferred_storage(name).has_value() : !deferred) return std::nullopt;
        } else if (n.kind != TypedNodeKind::Attribute || !unwraps) {
            return std::nullopt;
        }
        return storage + ".natpy_deref()";
    }
    // The pointers of the lent reads written so far, by the node that reads.
    std::map<const TypedNode*, std::string> lent_;
    // The pointer of `n`, just written as a value of its own, if it is lent.
    const std::string* lent_to_consumer(const TypedNode& n) const {
        if (temporary_of(n) != Operand::Temporary::None || hoisted_expr_text_.count(&n) != 0 ||
            reaches_member_by_shape(n.type) || converts(n)) {
            return nullptr;
        }
        auto lent = lent_.find(&n);
        return lent != lent_.end() ? &lent->second : nullptr;
    }
    // What a consumer that only dereferences writes for `n`, whose value is `text`. Call it only where the result is
    // consumed as a pointer.
    std::string object_of(const TypedNode& n, const std::string& text) const {
        const std::string* pointer = lent_to_consumer(n);
        return pointer != nullptr ? *pointer : text;
    }
    bool is_substituted(const std::string& name) const {
        return std::any_of(scopes_.begin(), scopes_.end(), [&](const Scope& s) { return s.substitutions.count(name) != 0; });
    }
    // Makes every read or write of `name` in the current scope frame (and the frames it opens)
    // spell `text` instead -- the name's value lives somewhere other than a plain C++ local of
    // its own name here (a keyword-only parameter inside the `__kw` bundle, a walrus target's
    // tuple slot, a hoisted default, a mutable copy of a const-ref parameter).
    void add_substitution(const std::string& name, const std::string& text) {
        if (scopes_.empty()) return;
        scopes_.back().substitutions[name] = text;
    }
    // Installs a substitution (add_substitution) for each `(name, text)` pair, saving whatever
    // was previously substituted for that name (if anything) into `saved` so
    // restore_substitutions can put it back exactly. Deliberately re-fetches scopes_.back() on
    // every single mutation rather than caching a reference to its map across the call -- a
    // nested push_scope/pop_scope pair in between two installs (or between an install and its
    // matching restore_substitutions, e.g. around a recursive emit_expr call that itself emits a
    // lambda) reallocates `scopes_`'s backing storage on some paths, which would invalidate a
    // cached reference to an element that still logically belongs to us.
    void install_substitutions(const std::vector<std::pair<std::string, std::string>>& subs,
                               std::vector<std::pair<std::string, std::optional<std::string>>>& saved) {
        for (const auto& [name, text] : subs) {
            if (scopes_.empty()) continue;
            std::map<std::string, std::string>& substitutions = scopes_.back().substitutions;
            auto found = substitutions.find(name);
            saved.emplace_back(name,
                               found != substitutions.end() ? std::optional<std::string>(found->second) : std::nullopt);
            substitutions[name] = text;
        }
    }
    // Undoes install_substitutions: restores each saved name to its prior substitution (or
    // removes the entry entirely if it had none), in the same fresh-lookup style.
    void restore_substitutions(const std::vector<std::pair<std::string, std::optional<std::string>>>& saved) {
        if (scopes_.empty()) return;
        Scope& scope = scopes_.back();
        for (const auto& [name, old] : saved) {
            if (old.has_value()) {
                scope.substitutions[name] = *old;
            } else {
                scope.substitutions.erase(name);
            }
        }
    }
    // The value of the keyword-only parameter `p` read from the bundle, where the local of its name is not declared yet:
    // the member-initializer list and what is built before the constructor's body opens.
    std::string kwonly_value(const ResolvedParam& p) {
        const std::string field = kwonly_arg_name() + "." + cpp_safe_identifier(p.name);
        if (!p.has_default) return field;
        return "(" + field + " ? *" + field + " : " + render_default_value_expr(p, own_.dotted_name, &ctx_) + ")";
    }
    // The C++ spelling of a read or write of local/global `name` (never a narrowed read's
    // conversion -- see TypedAnnotations::narrowing).
    std::string resolved_name(const std::string& name) {
        for (auto it = scopes_.rbegin(); it != scopes_.rend(); ++it) {
            auto found = it->substitutions.find(name);
            if (found != it->substitutions.end()) return found->second;
        }
        // A narrowed `self` (e.g. inside `isinstance(self, Derived):`) is not handled here: it
        // reads as `natpy_unchecked_cast<Derived>(this)` at the point of use, via TypedAnnotations::narrowing.
        if (!receiver_name_.empty() && name == receiver_name_) return "this";
        // Header-spliced text has no `using` alias block, and `mod.f` never has an alias: spelled qualified.
        if (ctx_.import_aliases == nullptr || natpy::frontend::is_module_reference_name(name)) {
            auto sym = own_.symbol_table.find(name);
            if (sym != own_.symbol_table.end() && !sym->second.module.empty() &&
                sym->second.module != own_.dotted_name) {
                const ResolvedInterface* origin = find_module_interface(sym->second.module);
                if (origin != nullptr && (origin->variables.count(sym->second.name) != 0 ||
                                          origin->functions.count(sym->second.name) != 0)) {
                    return module_namespace(sym->second.module) + "::" + cpp_safe_identifier(sym->second.name);
                }
            }
        }
        // `name` itself, when it collides with a reserved C++ keyword or a
        // reserved object-like C macro (an ordinary Python identifier, not
        // a Python keyword -- e.g. `default`, or `sys.stdout`'s `stdout`),
        // was declared under its `_npy7` spelling wherever it was
        // introduced (module variable, keyword-only parameter local unpack,
        // from-import `using`) -- every read must resolve to that same
        // escaped identifier.
        return cpp_safe_identifier(name);
    }

    std::string ind(int indent) { return std::string(static_cast<size_t>(indent) * 4, ' '); }

    // ---- function/method/constructor definitions ---------------------------

    // `with_defaults`: out-of-line definitions (an ordinary non-generic
    // function/method/constructor's .cpp body) never repeat C++ default
    // arguments -- those live on the separate header declaration only, so
    // the default is `false` here. A *generic* class's/function's body has
    // no separate header declaration at all (generics.md §4: C++ templates
    // can't be split across `.h`/`.cpp`, the whole signature+body is
    // spliced inline into the header once, via render_generic_definition)
    // -- that one shape needs `with_defaults = true` or a Python default
    // parameter value is silently dropped from the emitted C++ signature
    // entirely (e.g. `list[T]`'s own `__init__(self, iterable:
    // Sequence[T] | None = None)`).
    // `kwonly_struct_type`: see emit_header.cpp's render_params -- when
    // non-empty, every keyword-only parameter is omitted from its own
    // position and replaced by one trailing parameter of this type.
    std::string render_params_defs(const std::vector<ResolvedParam>& params, bool with_defaults = false,
                                     const std::string& kwonly_struct_type = "", size_t first_default = 0) {
        std::string s;
        bool first = true;
        // The same default rules as emit_header.cpp's render_params: a required keyword-only parameter in the
        // trailing `__kw` bundle leaves the bundle without a default, so no earlier parameter may keep one either;
        // otherwise the bundle defaults to every keyword-only parameter's own default with no presence bit set.
        if (with_defaults && !kwonly_struct_type.empty()) {
            for (const ResolvedParam& p : params) {
                if (p.kind == natpy::frontend::ParamKind::KeywordOnly &&
                    (!p.has_default || static_cast<size_t>(&p - params.data()) < first_default)) {
                    with_defaults = false;
                }
            }
        }
        const size_t default_from =
            std::max(first_default, kwonly_struct_type.empty() ? first_cpp_default_param_index(params) : 0);
        for (size_t i = 0; i < params.size(); ++i) {
            if (!kwonly_struct_type.empty() && params[i].kind == natpy::frontend::ParamKind::KeywordOnly) continue;
            if (!first) s += ", ";
            first = false;
            // The parameter *type* must match the header declaration
            // exactly -- including a hoisted-default parameter's
            // NatPy::rt::NullableRef<T> ABI shape (param_signature_cpp_type, shared
            // with emit_header.cpp so both sides agree; functions-and-calls.md
            // §6) -- regardless of whether the default value itself is
            // repeated here.
            s += param_signature_cpp_type(params[i], own_.dotted_name, &ctx_) + " " +
             cpp_safe_identifier(params[i].name);
            if (with_defaults && i >= default_from) {
                if (params[i].has_default) {
                    s += " = " + (params[i].should_hoist_default ? std::string("nullptr")
                                                                    : render_default_value_expr(params[i], own_.dotted_name, &ctx_));
                } else if (params[i].kind == natpy::frontend::ParamKind::KwArg) {
                    std::string val_t = params[i].variadic_element_type.has_value()
                                            ? cpp_storage_type(*params[i].variadic_element_type, own_.dotted_name, &ctx_)
                                            : "NatPy::rt::Ref<NatPy::rt::object>";
                    s += " = NatPy::rt::natpy_make_ref<" + render_imported_name("builtins", "dict") + "<NatPy::rt::Ref<" + render_imported_name("builtins", "str") + ">, " + val_t + ">>()";
                } else if (params[i].kind == natpy::frontend::ParamKind::VarArg) {
                    const std::string item = params[i].variadic_element_type.has_value()
                                                 ? cpp_storage_type(*params[i].variadic_element_type, own_.dotted_name, &ctx_)
                                                 : kObjectRefCppType;
                    s += " = NatPy::rt::natpy_make_init<" + qualified_class_name(params[i].type.id, own_.dotted_name, &ctx_) + "<" + item + ">>()";
                }
            }
        }
        if (!kwonly_struct_type.empty()) {
            if (!first) s += ", ";
            s += kwonly_struct_type + " " + kwonly_arg_name();
            if (with_defaults) {
                s += " = " + kwonly_struct_type + "{}";
            }
        }
        return s;
    }

    // Once-per-def static-cell hoisting prologue for a function/method/
    // constructor's mutable/reference-typed defaults (functions-and-calls.md
    // §6): emitted right after the opening `{`, before the real body, for
    // every parameter S4 flagged `should_hoist_default`. `name_prefix` is a
    // dot-free, collision-free stem (qualified name with '.' replaced by
    // '_') used to build a static variable name unique across every
    // function/method in the module even when parameter names collide
    // (e.g. two unrelated `def f(..., items: list[int] = [])`-shaped
    // functions both named `items`).
    // `skip_keyword_only`: true when this function/method's keyword-only
    // parameters are being bundled into a struct (emit_kwonly_unpack_
    // prologue handles their own hoisting instead, since a bundled
    // keyword-only parameter is not an ordinary NullableRef<T>-ABI
    // function parameter this loop's own `if (!p.name)` null-check could
    // test) -- false when keyword-only parameters aren't bundled (a generic
    // function/method, functions-and-calls.md's own note on that edge case),
    // in which case they're still ordinary ABI parameters and this loop
    // must keep handling them.
    // A `const T&` parameter (ParamPassing::ConstRef: a fixed tuple or
    // @value_type, value-vs-reference.md §4a) that the body reassigns
    // (`context = context.replace(...)`), writes through (`p.x = v`,
    // `p, q = q, p`) or uses through a non-const native operation
    // (`v.push_back(x)`, `v.data()`: TypedFunctionBody::native_mutable_params,
    // which also covers a `cython.libcpp` container parameter): the parameter's own C++ type
    // stays exactly `const T&` regardless of whether this particular
    // function/method writes it -- the signature never depends on a body,
    // and a virtual method's parameter type
    // must stay byte-identical across its whole override family (a
    // subclass whose override reassigns its own copy while the base
    // doesn't reassign its own is a completely ordinary, unrelated fact
    // about each method's *body*; C++ requires their *signatures* to match
    // regardless, or the subclass's method silently stops being a real
    // `override` at all -- "marked 'override' but does not override any
    // member functions"). So instead of changing the parameter's type, give
    // it a shadow local, the same substitution mechanism
    // emit_default_hoist_prologue's own hoisted-default shadow already
    // uses: declare a fresh, mutable local copy and redirect every
    // later reference to the parameter's name (resolved_name) to that copy.
    // declare_or_assign_name's own is_declared+resolved_name check means the
    // reassignment itself writes into this shadow, not into the (unwritable)
    // const-ref parameter -- exactly matching Python's own "a parameter is
    // just a local variable" semantics, without touching the signature a
    // virtual dispatch family depends on. The copy is the callee's own, so
    // the caller never sees the write. A parameter never written in this
    // body gets no shadow and keeps referencing the const-ref parameter
    // directly (the no-copy optimization is untouched).
    void emit_reassigned_param_shadow_prologue(std::ostream& out, int indent, const std::vector<ResolvedParam>& params,
                                                const std::set<std::string>& native_mutable) {
        for (const ResolvedParam& p : params) {
            if (p.passing != natpy::sema::ParamPassing::ConstRef ||
                !(p.is_reassigned_in_body || p.is_mutated_in_body || native_mutable.count(p.name) > 0)) {
                continue;
            }
            std::string storage_type = cpp_storage_type(p.type, own_.dotted_name, &ctx_);
            std::string safe_name = cpp_safe_identifier(p.name);
            std::string shadow = safe_name + "__reassigned";
            out << ind(indent) << storage_type << " " << shadow << " = " << safe_name << ";\n";
            add_substitution(p.name, shadow);
        }
    }

    // A header-defined registry cell's key (process.h): the definition it sits in (registry_site_), the cell's index
    // within that definition -- both the same in every image that compiles the header -- and the ids of the type
    // parameters in scope.
    std::string registry_site_key() const {
        std::set<std::string> params(ctx_.active_type_params.begin(), ctx_.active_type_params.end());
        if (member_scope_class_ != nullptr) {
            for (const natpy::sema::ResolvedTypeParam& tp : member_scope_class_->type_params) params.insert(tp.name);
        }
        std::string key = "NatPy::rt::natpy_type_mix(NatPy::rt::natpy_type_hash(" +
                          render_string_literal((registry_site_.empty() ? own_.dotted_name : registry_site_) + "#cell" +
                                                std::to_string(registry_sites_++)) +
                          ")";
        for (const std::string& p : params) key += ", NatPy::rt::natpy_type_id_v<" + p + ">";
        return key + ")";
    }
    mutable size_t registry_sites_ = 0;
    std::string registry_site_;

public:
    // Names the header-spliced definition this emitter renders (`<module>:<qualified name>[#<overload>]`).
    void set_registry_site(std::string site) { registry_site_ = std::move(site); }
    // Adopts an enclosing generic scope wholesale (render_typed_default_value).
    void set_type_param_scope(const std::set<std::string>& names,
                              const std::map<std::string, natpy::sema::EnumKind>& enum_bounds) {
        ctx_.active_type_params = names;
        ctx_.active_type_param_enum_bounds = enum_bounds;
    }

private:

    // Declares `name`, the shared cell of a hoisted default (functions-and-calls.md §6). Only a default that depends on
    // a type parameter is hoisted, so the body is a template, compiled into every image that uses it: its cell lives in
    // the process registry, under a tag local to the enclosing function (shared-libraries.md I2).
    void emit_default_cell(std::ostream& out, const std::string& indent, const std::string& type, const std::string& name,
                           const std::string& value) const {
        out << indent << "struct " << name << "__natpy_tag { static constexpr uint64_t natpy_registry_key() { return "
            << registry_site_key() << "; } };\n";
        out << indent << "static " << type << "& " << name << " = NatPy::rt::natpy_process_static<" << name
            << "__natpy_tag, " << type << ">([] { return " << value << "; });\n";
    }

    // `cells`, when given, maps a parameter to an accessor call for a cell already emitted
    // outside the body (a constructor's, emit_constructor: its member-initializer list reads the
    // same cell before this prologue runs).
    void emit_default_hoist_prologue(std::ostream& out, int indent, const std::string& name_prefix,
                                      const std::vector<ResolvedParam>& params, bool skip_keyword_only = false,
                                      const std::map<std::string, std::string>* cells = nullptr) {
        for (const ResolvedParam& p : params) {
            if (skip_keyword_only && p.kind == natpy::frontend::ParamKind::KeywordOnly) continue;
            if (!p.should_hoist_default) continue;
            std::string storage_type = cpp_storage_type(p.type, own_.dotted_name, &ctx_);
            std::string static_name = name_prefix + "_" + p.name + "_default";
            auto cell = cells != nullptr ? cells->find(p.name) : std::map<std::string, std::string>::const_iterator{};
            if (cells != nullptr && cell != cells->end()) {
                static_name = cell->second;
            } else {
                emit_default_cell(out, ind(indent), storage_type, static_name,
                                  render_default_value_expr(p, own_.dotted_name, &ctx_));
            }
            out << ind(indent) << "if (!" << p.name << ") { " << p.name << " = " << static_name << "; }\n";
            // `p.name`'s C++ ABI type is NatPy::rt::NullableRef<T> (param_signature_cpp_type),
            // strictly wider than its NatPy-level type -- which, for the
            // ordinary non-nullable case (`items: list[int] = []`), the rest
            // of this function's body still expects to see as plain NatPy::rt::Ref<T>
            // (e.g. `return items` into a non-nullable `list[int]` return
            // type). Rather than threading the NullableRef ABI shape through
            // every downstream expression/statement emitter, unwrap once
            // here into a same-storage-type shadow and register it as a
            // substitution (add_substitution) -- every subsequent `Name` lookup
            // for `p.name` in this scope (resolved_name) transparently finds
            // the shadow instead. Guaranteed non-null by construction (the
            // `if (!p.name)` branch just above never leaves it null). Only
            // done when the parameter's own declared type is non-nullable;
            // a parameter that was *already* `T | None` keeps its
            // NatPy::rt::NullableRef<T> shape as-is (a caller may legitimately still
            // pass an explicit `None`, which this shadow must not hide).
            if (!p.type.nullable) {
                std::string shadow = p.name + "__hoisted";
                out << ind(indent) << storage_type << " " << shadow << " = " << p.name << ".unwrap();\n";
                add_substitution(p.name, shadow);
            }
        }
    }

    // Declares each keyword-only parameter as a local of its own name, from the `__kw` bundle (functions-and-calls.md §8):
    // the value the call gave, else its default, which one with an identity takes from its once-evaluated cell.
    // `name_prefix` is that cell's stem (emit_default_hoist_prologue).
    void emit_kwonly_unpack_prologue(std::ostream& out, int indent, const std::string& name_prefix,
                                      const std::vector<ResolvedParam>& params) {
        for (const ResolvedParam& p : params) {
            if (p.kind != natpy::frontend::ParamKind::KeywordOnly) continue;
            const std::string storage_type = cpp_storage_type(p.type, own_.dotted_name, &ctx_);
            const std::string id = cpp_safe_identifier(p.name);
            const std::string field = kwonly_arg_name() + "." + id;
            if (!p.has_default) {
                out << ind(indent) << storage_type << " " << id << " = " << field << ";\n";
                continue;
            }
            std::string absent_value;
            if (p.should_hoist_default) {
                std::string static_name = name_prefix + "_" + p.name + "_default";
                emit_default_cell(out, ind(indent), storage_type, static_name,
                                  render_default_value_expr(p, own_.dotted_name, &ctx_));
                absent_value = static_name;
            } else {
                absent_value = render_default_value_expr(p, own_.dotted_name, &ctx_);
            }
            out << ind(indent) << storage_type << " " << id << " = " << field << " ? *" << field << " : " << absent_value
                << ";\n";
        }
    }

    void emit_function_def(std::ostream& out, const std::string& key, const TypedFunctionBody& body) {
        std::ostringstream text;
        emit_function_def_unchecked(text, key, body);
        check_noexcept_definition(own_.dotted_name, key, find_resolved_function(key), text.str());
        out << text.str();
    }

    void emit_function_def_unchecked(std::ostream& out, const std::string& key, const TypedFunctionBody& body) {
        auto [qname, overload_index] = split_overload_body_key(key);
        size_t dot = qname.find('.');
        if (dot == std::string::npos) {
            const ResolvedFunction* rf = find_resolved_function(key);
            if (rf == nullptr) return;
            if (!rf->type_params.empty()) return;  // generic: header-only, see emit_header.cpp
            if (function_defined_in_header(*rf)) return;  // @__inline__: defined in the header
            emit_free_function(out, *rf, body);
            return;
        }
        std::string cls_name = qname.substr(0, dot);
        std::string method_name = qname.substr(dot + 1);
        auto cit = own_.classes.find(cls_name);
        if (cit == own_.classes.end()) return;
        const ClassInterface& ci = cit->second;
        // A generic class's every method (including its constructor, just
        // below) is emitted header-only, in-class (generics.md §4: C++
        // templates can't be split across .h/.cpp) -- see emit_header.cpp's
        // generic-class path, which reuses this same SourceEmitter via
        // render_generic_definition instead of duplicating an out-of-line
        // template definition here (which wouldn't work without explicit
        // instantiation).
        // Also skip if the method itself has type params (header-only).
        bool method_has_type_params = false;
        for (const ResolvedFunction& m : ci.methods) {
            if (m.name == method_name && !m.type_params.empty()) method_has_type_params = true;
        }
        if (!ci.type_params.empty() || method_has_type_params) return;
        if (const ResolvedFunction* inline_rf = find_resolved_function(key);
            inline_rf != nullptr && member_defined_in_header(ci, *inline_rf)) {
            return;  // @__inline__: defined in the header
        }
        if (method_name == "__init__") {
            // A reference class's `__init__` is an ordinary non-virtual
            // method (classes-inheritance.md §4a), emitted out-of-line like
            // any other. A value type's `__init__` is still a real C++
            // constructor -- a flat struct has no base chain to defer and no
            // two-phase construction (value-vs-reference.md §2a).
            if (ci.is_value_type) {
                if (const ResolvedFunction* init = find_resolved_function(key)) emit_constructor(out, ci, *init, body);
                return;
            }
            const ResolvedFunction* init_rf = find_resolved_function(key);
            if (init_rf != nullptr && !init_rf->is_abstract) emit_method(out, ci, *init_rf, body);
            return;
        }
        if (method_name == "__del__" && ci.is_value_type) {
            emit_destructor(out, ci, body);  // a value type's `__del__` is its destructor body (dunder-methods.md §1)
            return;
        }
        const ResolvedFunction* rf = find_resolved_function(key);
        if (rf == nullptr) return;
        if (rf->is_abstract) return;  // pure-virtual; no body to emit
        emit_method(out, ci, *rf, body);
    }

public:
    void set_body_in_header() { body_in_header_ = true; }

    // Scopes `ctx_.active_type_params` (type_mapping.h) around rendering one
    // generic class's/function's own body -- called by render_generic_
    // definition below, once per fresh SourceEmitter it constructs, before any emit_* call.
    void set_active_type_params(const std::vector<std::string>& type_params) {
        ctx_.active_type_params = std::set<std::string>(type_params.begin(), type_params.end());
        ctx_.active_type_param_enum_bounds.clear();
        ctx_.active_type_param_decls.clear();
    }

    // Whether the class *itself* (not just the method being rendered) is a
    // generic class template -- distinct from active_type_params, which also
    // includes a non-generic method's own type params. `this` inside a
    // generic class's method is always a dependent expression (its pointee
    // type depends on the enclosing class template's own parameter), even
    // when the particular method being emitted declares no type params of
    // its own; `this` inside a plain class's member-function *template* is
    // not dependent (the class itself is a complete, non-template type).
    // Read by emit_generic_call_with_type_args's `dependent_receiver` check,
    // which needs exactly this distinction to decide whether `this->foo<X>(
    // ...)` needs the `template` disambiguator.
    void set_enclosing_class_is_generic(bool is_generic) { enclosing_class_is_generic_ = is_generic; }

    // The enum-kind-bounded subset, for the emission sites that need the kind
    // rather than just the name (value-vs-reference.md §7). Call after
    // set_active_type_params, which clears the map.
    void set_active_type_param_enum_bounds(const std::vector<natpy::sema::ResolvedTypeParam>& type_params) {
        for (const natpy::sema::ResolvedTypeParam& tp : type_params) {
            if (std::optional<natpy::sema::EnumKind> ek = natpy::sema::enum_bound_of(tp)) {
                ctx_.active_type_param_enum_bounds[tp.name] = *ek;
            } else if (tp.bound.has_value() || !tp.constraints.empty()) {
                ctx_.active_type_param_decls[tp.name] = tp;
            }
        }
    }

    // `qualify` selects the ordinary out-of-line `.cpp` form (`Ret
    // name(params) { ... }` for a free function; always unqualified, no
    // class to qualify with) vs -- for emit_method/emit_constructor below --
    // the `ClassName::` qualified out-of-line form. `false` is used only for
    // a generic class's/function's header-only inline body (generics.md §4:
    // C++ templates can't be split across `.h`/`.cpp`, so the whole
    // definition -- signature plus body -- is spliced directly into the
    // class body / free-function position in the header instead, unqualified
    // since it's already lexically inside the class). Public (unlike the
    // rest of this class's internals) so emit_header.cpp's generic-body path
    // can call these directly instead of duplicating body-rendering logic --
    // see render_generic_definition below.
    // A memoized function's public definition (`@functools.lru_cache`): the argument tuple keys a per-function
    // `NatPy::rt::LruCache`, a miss runs the real body under `impl_name` and stores its result. `qualified_name` is
    // the public name as it is defined (`Cls::f` for a method, whose receiver joins the key).
    void emit_lru_wrapper(std::ostream& out, const ResolvedFunction& rf, const std::string& ret,
                           const std::string& qualified_name, const std::string& impl_name, bool is_method,
                           bool with_defaults, bool add_override) {
        const std::string handle = qualified_name + "__natpy_lru_cache";
        out << "NatPy::rt::LruCacheHandle& " << handle << "() {\n    static NatPy::rt::LruCacheHandle handle("
            << rf.lru_cache_maxsize << ");\n    return handle;\n}\n\n";
        out << ret << " " << qualified_name << "(" << render_params_defs(rf.params, with_defaults) << ")";
        if (emits_noexcept(rf)) out << " noexcept";
        if (add_override) out << " override";
        out << " {\n";
        std::vector<std::string> key_elements;
        std::vector<std::string> call_args;
        if (is_method) key_elements.push_back("NatPy::rt::natpy_self_ref(this)");
        for (const ResolvedParam& p : rf.params) {
            key_elements.push_back(cpp_safe_identifier(p.name));
            call_args.push_back(cpp_safe_identifier(p.name));
        }
        auto join = [](const std::vector<std::string>& parts) {
            std::string joined;
            for (size_t i = 0; i < parts.size(); ++i) joined += (i != 0 ? ", " : "") + parts[i];
            return joined;
        };
        std::string key_types;
        for (size_t i = 0; i < key_elements.size(); ++i) {
            key_types += (i != 0 ? ", " : "") + std::string("std::decay_t<decltype(") + key_elements[i] + ")>";
        }
        out << "    using __natpy_LruKey = std::tuple<" << key_types << ">;\n";
        out << "    static auto* __natpy_lru = new NatPy::rt::LruCache<__natpy_LruKey, " << ret << ">(" << handle
            << "());\n";
        out << "    __natpy_LruKey __natpy_key(" << join(key_elements) << ");\n";
        out << "    if (auto __natpy_hit = __natpy_lru->find(__natpy_key)) return *std::move(__natpy_hit);\n";
        out << "    " << ret << " __natpy_result = " << impl_name << "(" << join(call_args) << ");\n";
        out << "    __natpy_lru->put(std::move(__natpy_key), __natpy_result);\n";
        out << "    return __natpy_result;\n}\n\n";
    }

    // A stub body (`...`, `pass` or only a docstring: a Protocol or abstract-style method) of a
    // function that returns a value raises NotImplementedError, so no path falls off the end of a
    // non-void C++ function (which MSVC rejects, C4716).
    void emit_stub_body_raise(std::ostream& out, const ResolvedFunction& rf, const TypedNode& block, int indent) {
        if (rf.returns_none || rf.is_generator || current_return_cpp_type_ == "void") return;
        for (const TypedNode& stmt : block.children) {
            const AstNode* a = stmt.ast;
            if (a == nullptr) return;
            if (a->kind() == "Pass") continue;
            const AstNode* value = a->kind() == "Expr" ? a->child("value") : nullptr;
            if (value == nullptr || value->kind() != "Constant") return;
            const AstValue* v = value->get("value");
            if (v == nullptr || !v->is_string()) return;
        }
        out << ind(indent) << "NatPy::rt::natpy_raise(NatPy::rt::natpy_make_ref<NatPy::builtins::NotImplementedError>("
            << "NatPy::rt::natpy_exception_args()));\n";
    }

    void emit_free_function(std::ostream& out, const ResolvedFunction& rf, const TypedFunctionBody& body,
                             bool with_defaults = false, int body_indent = 1) {
        GenericFunctionScope generic_scope(in_generic_function_, !rf.type_params.empty());
        std::string ret = render_return_type(rf, own_.dotted_name, &ctx_);
        std::string function_name = cpp_safe_identifier(rf.name) + rf.cpp_suffix;  // functions-and-calls.md §11a
        if (rf.is_lru_cached) {
            emit_lru_wrapper(out, rf, ret, function_name, function_name + "__natpy_lru_impl", /*is_method=*/false,
                             with_defaults, /*add_override=*/false);
            function_name += "__natpy_lru_impl";
            with_defaults = false;
        }
        // kwonly_struct_usage_name only templates the bundle over whichever
        // of rf's own type params a keyword-only parameter's type actually
        // mentions (type_mapping.h) -- correctly bare for the common case
        // (a generic callee whose keyword-only parameters don't mention its
        // own type parameter) even when rf itself is generic.
        std::string kw_struct_type =
            has_keyword_only_params(rf.params) ? kwonly_struct_usage_name(rf.name, rf.type_params, rf.params) : "";
        if (rf.is_inline && body_in_header_) out << "inline ";
        out << ret << " " << function_name << "(" << render_params_defs(rf.params, with_defaults, kw_struct_type) << ")";
        if (emits_noexcept(rf)) out << " noexcept";
        out << " {\n";
        push_scope();
        for (const ResolvedParam& p : rf.params) {
            mark_declared(p.name);
            if (p.ownership == natpy::sema::ParamOwnership::Borrowed) mark_borrowed(p.name);
        }
        // `global name` (ir/typed_ir.h's TypedFunctionBody::global_names,
        // populated by checker.cpp's matching S5 fix): mark_declared exactly
        // like a parameter, so a later plain `name = value` assignment
        // (declare_or_assign_name) takes the "already declared" branch and
        // emits a bare `resolved_name(name) = value;` with no type prefix --
        // never introducing a competing C++ local declaration that would
        // shadow the real namespace-scope module variable for the rest of
        // this function.
        for (const std::string& gname : body.global_names) mark_global(gname);
        emit_default_hoist_prologue(out, body_indent, rf.name, rf.params, !kw_struct_type.empty());
        emit_reassigned_param_shadow_prologue(out, body_indent, rf.params, body.native_mutable_params);
        if (!kw_struct_type.empty()) emit_kwonly_unpack_prologue(out, body_indent, rf.name, rf.params);
        std::string saved_ret_cpp = current_return_cpp_type_;
        std::optional<ResolvedType> saved_ret_type = current_return_type_;
        bool saved_is_generator = current_function_is_generator_;
        std::string saved_receiver_name = receiver_name_;
        current_return_cpp_type_ = rf.returns_none ? std::string() : ret;
        current_return_type_ = rf.returns_none ? std::nullopt : std::optional<ResolvedType>(rf.return_type);
        current_function_is_generator_ = rf.is_generator;
        receiver_name_ = body.receiver_name;  // empty: a free function has no receiver
        begin_function_body(body.body);
        begin_return_slot(out, body_indent, body.body, current_return_cpp_type_);
        emit_block_stmts(out, body.body, body_indent);
        emit_stub_body_raise(out, rf, body.body, body_indent);
        emit_body_end_reset(out);
        current_return_cpp_type_ = saved_ret_cpp;
        current_return_type_ = saved_ret_type;
        receiver_name_ = saved_receiver_name;
        current_function_is_generator_ = saved_is_generator;
        pop_scope();
        out << ind(body_indent - 1) << "}\n\n";
    }

    // The fully-qualified storage types of the boxed `*args`/`**kwargs`
    // collections a decorator wrapper exchanges with its adapter
    // (function-decorators.md §5-§6) -- spelled exactly as the wrapper
    // template's own parameter types (synthesize_wrapper_template's
    // `list[object | None]` / `dict[str, object | None]`), so the public
    // function's construction and the adapter's decode agree with the
    // template's signature.
    static std::string boxed_list_type() {
        return "NatPy::builtins::list<NatPy::rt::NullableRef<NatPy::rt::object>>";
    }
    static std::string boxed_dict_type() {
        return "NatPy::builtins::dict<NatPy::rt::Ref<NatPy::builtins::str>, NatPy::rt::NullableRef<NatPy::rt::object>>";
    }

    // A dict-key expression for one keyword-only / `**kwargs` entry name: a
    // fresh `builtins::str` value, spelled exactly like the key literals
    // render_kwarg_collection emits, so it hashes/equates against the keys
    // the boxed collections actually carry.
    std::string key_literal(const std::string& name) {
        return render_shared_str_literal(name, render_imported_name("builtins", "str"));
    }

    // Decodes one `NullableRef<object>` boxed collection element back to the
    // storage type of `t` -- the adapter lambda's mirror of wrap_box's boxing
    // direction. `object`-typed targets pass the handle through unchanged
    // (unwrapped when non-nullable, so the impl sees a `Ref<object>`);a
    // nullable target keeps a null boxed element null (`std::nullopt` / a
    // default-constructed `NullableRef<T>`) rather than letting
    // natpy_cast_object's NullableRef overload throw NullPointerException on
    // it -- a `None` boxed element is a legitimate value for such a
    // parameter, and the impl's own nullability is what should interpret it.
    std::string decode_boxed_value(const std::string& boxed_expr, const ResolvedType& t) {
        if (t.category == TypeCategory::Reference && t.id.module.empty() && t.id.name == "object") {
            return t.nullable ? boxed_expr : "(" + boxed_expr + ").unwrap()";
        }
        std::string storage = cpp_storage_type(t, own_.dotted_name, &ctx_);
        if (t.nullable) {
            if (storage.rfind("std::optional<", 0) == 0) {
                std::string inner = storage.substr(std::string("std::optional<").size(),
                                                  storage.size() - std::string("std::optional<").size() - 1);
                return "(" + boxed_expr + " ? std::optional<" + inner + ">(NatPy::rt::natpy_cast_object<" + inner +
                       ">(" + boxed_expr + ")) : std::nullopt)";
            }
            std::string inner = bare_reference_inner_type(t, own_.dotted_name, &ctx_);
            return "(" + boxed_expr + " ? NatPy::rt::natpy_cast_object<NatPy::rt::Ref<" + inner + ">>(" + boxed_expr +
                   ") : NatPy::rt::NullableRef<" + inner + ">())";
        }
        return "NatPy::rt::natpy_cast_object<" + storage + ">(" + boxed_expr + ")";
    }

    // Renders a decorated public function's whole body (function-decorators.md
    // §5/§9): the original body lives under the hidden impl
    // `<name>__natpy_impl_0`; the public name's body is a chain of generic
    // wrapper invocations that (a) bind this function's concrete parameters
    // into the boxed `list[object | None]` / `dict[str, object | None]`
    // collections, (b) hand those to a generated adapter lambda that decodes
    // them back to the impl's concrete signature, and (c) thread the adapter
    // through the decorators' shared wrapper templates, innermost first
    // (CPython's bottom-up application order).
    //
    // The boxed collections are built from this function's own (already bound)
    // C++ parameter values: positional-or-keyword params (defaults applied at
    // the public signature by the ordinary C++ default machinery) fill the
    // list slots in declaration order, a declared `*args: T` param's
    // collected elements follow them, present keyword-only params (per the
    // `__kw` bundle) plus a declared `**kwargs: V` param's entries
    // fill the dict. The adapter re-derives the impl's concrete signature:
    // list slots (possibly shortened/reordered by a wrapper) decode by
    // position, with an omitted trailing default re-applied from the impl's
    // own default expression; dict keys decode by name, keyword-only values
    // (possibly dropped or modified by a wrapper) re-pack into a fresh
    // `__KwOnly` struct, and the leftover dict entries (never a declared
    // keyword-only name) cast back into the impl's `**kwargs` collector. A
    // wrapper that deletes a required positional or keyword-only argument, or
    // adds a positional / unexpected-keyword argument the signature cannot
    // absorb, gets the same TypeError CPython raises -- generated here, not a
    // C++ error.
    void emit_decorated_function(std::ostream& out, const natpy::frontend::FunctionSig& fn,
                                 const ResolvedFunction& rf) {
        // rf is the public function; the impl shares its exact signature under
        // the synthetic name (function-decorators.md §9).
        const ResolvedFunction* impl = &own_.functions.at(rf.name + "__natpy_impl_0");
        std::string ret = render_return_type(rf, own_.dotted_name, &ctx_);
        std::string impl_ret = render_return_type(*impl, own_.dotted_name, &ctx_);

        std::string lst = boxed_list_type();
        std::string dct = boxed_dict_type();
        // The public function's own keyword-only struct (named after the
        // public name, matching its header declaration);the impl's struct is
        // named after the impl function and is what the adapter reconstructs
        // for the impl call.
        std::string kw_struct_type =
            has_keyword_only_params(rf.params) ? kwonly_struct_usage_name(rf.name, rf.type_params, rf.params) : "";
        std::string impl_kw_struct_type =
            has_keyword_only_params(impl->params)
                ? kwonly_struct_usage_name(impl->name, impl->type_params, impl->params)
                : "";
        std::vector<const ResolvedParam*> kwonly = collect_keyword_only_params(impl->params);
        const std::string args_n = "__natpy_args";
        const std::string kw_n = "__natpy_kw";
        const int b = 1;
        // Untyped `*args`/`**kwargs` elements box as plain `object` (the same
        // fallback render_vararg_collection uses).
        ResolvedType object_elem;
        object_elem.id = TypeId{"", "object", {}};
        object_elem.category = TypeCategory::Reference;

        out << ret << " " << cpp_safe_identifier(rf.name) << "(" << render_params_defs(rf.params, false, kw_struct_type)
            << ")" << (emits_noexcept(rf) ? " noexcept" : "") << " {\n";
        push_scope();
        for (const ResolvedParam& p : rf.params) {
            mark_declared(p.name);
            if (p.ownership == natpy::sema::ParamOwnership::Borrowed) mark_borrowed(p.name);
        }

        // The adapter lambda: re-binds the boxed collections to the impl's
        // concrete signature. `-> void` for a `-> None` target.
        std::ostringstream adapter;
        adapter << "[](" << "const NatPy::rt::Ref<" << lst << ">& " << args_n << ", const NatPy::rt::Ref<" << dct
                << ">& " << kw_n << ") -> " << impl_ret << " {\n";
        std::string impl_call = cpp_safe_identifier(impl->name) + "(";
        std::vector<std::string> impl_args;
        // A borrowed parameter takes the raw pointer (refcount-elision.md).
        auto pass_to_impl = [&](const ResolvedParam& p, const std::string& local) {
            const bool borrowed = p.ownership == natpy::sema::ParamOwnership::Borrowed &&
                                  (p.passing == ParamPassing::Ref || p.passing == ParamPassing::NullableRef);
            impl_args.push_back(borrowed ? local + ".get()" : local);
        };
        std::string kwstruct_local;
        std::vector<std::string> kw_struct_fields;
        int pos = 0;
        bool has_vararg = false;
        bool has_kwarg = false;
        for (const ResolvedParam& p : impl->params) {
            switch (p.kind) {
                case natpy::frontend::ParamKind::PositionalOrKeyword: {
                    // Decode one list slot: the value when the slot exists
                    // (a wrapper may have dropped trailing elements), the
                    // impl's own default when the parameter has one, else the
                    // same TypeError CPython raises for a missing required
                    // positional. Built as an immediately-invoked lambda so a
                    // non-default-constructible `Ref<T>` parameter has a
                    // genuinely-typed value to return on every path.
                    std::string storage_type = cpp_storage_type(p.type, own_.dotted_name, &ctx_);
                    std::string local = fresh_temp_name("__natpy_p");
                    adapter << ind(b + 1) << storage_type << " " << local << " = [&]() -> " << storage_type << " {\n";
                    adapter << ind(b + 2) << "if (" << std::to_string(pos) << " < " << args_n << "->len()) return "
                            << decode_boxed_value(args_n + "->getitem(INT64_C(" + std::to_string(pos) + "))", p.type)
                            << ";\n";
                    if (p.has_default) {
                        adapter << ind(b + 2) << "return "
                                << render_default_value_expr(p, own_.dotted_name, &ctx_) << ";\n";
                    } else {
                        adapter << ind(b + 2) << "NatPy::rt::natpy_throw_type_error(\"missing required "
                                << "positional argument: '" << p.name << "'\");\n";
                    }
                    adapter << ind(b + 1) << "}();\n";
                    pass_to_impl(p, local);
                    ++pos;
                    break;
                }
                case natpy::frontend::ParamKind::VarArg: {
                    // Every list slot at or past the last fixed positional
                    // belongs to the impl's `*args` collector -- rebuild the
                    // typed `list[T]` (T boxes at the public side;the adapter
                    // casts each element back, the same direction it casts a
                    // fixed positional).
                    has_vararg = true;
                    std::string list_t = bare_reference_inner_type(p.type, own_.dotted_name, &ctx_);
                    const ResolvedType& elem =
                        p.variadic_element_type.has_value() ? *p.variadic_element_type : object_elem;
                    std::string local = fresh_temp_name("__natpy_va");
                    std::string i = fresh_temp_name("__natpy_i");
                    adapter << ind(b + 1) << "auto " << local << " = NatPy::rt::natpy_make_ref<" << list_t << ">();\n";
                    adapter << ind(b + 1) << "for (size_t " << i << " = " << std::to_string(pos) << "; " << i << " < "
                            << args_n << "->len(); ++" << i << ") {\n";
                    adapter << ind(b + 2) << local << "->append("
                            << decode_boxed_value(args_n + "->getitem(static_cast<int64_t>(" + i + "))", elem)
                            << ");\n";
                    adapter << ind(b + 2) << "}\n";
                    pass_to_impl(p, local);
                    break;
                }
                case natpy::frontend::ParamKind::KeywordOnly: {
                    // Reconstruct the impl's `__KwOnly` struct field: a dict
                    // key present (never dropped) decodes to the field value,
                    // an absent key falls back to the impl's own default
                    // expression, and a deleted *required* keyword-only param is
                    // the same TypeError CPython raises.
                    if (kwstruct_local.empty()) {
                        kwstruct_local = fresh_temp_name("__natpy_kwstruct");
                    }
                    std::string present = fresh_temp_name("__natpy_pres");
                    adapter << ind(b + 1) << "bool " << present << " = " << kw_n << "->contains_key("
                            << key_literal(p.name) << ");\n";
                    std::string field_t = cpp_storage_type(p.type, own_.dotted_name, &ctx_);
                    std::ostringstream lam;
                    lam << "[&]() -> " << field_t << " {\n";
                    lam << ind(b + 2) << "if (!" << present << ") {\n";
                    if (p.has_default) {
                        lam << ind(b + 3) << "return "
                            << render_default_value_expr(p, own_.dotted_name, &ctx_) << ";\n";
                    } else {
                        lam << ind(b + 3) << "NatPy::rt::natpy_throw_type_error(\"missing required "
                            << "keyword-only argument: '" << p.name << "'\");\n";
                    }
                    lam << ind(b + 2) << "}\n";
                    lam << ind(b + 2) << "return "
                        << decode_boxed_value(kw_n + "->getitem(" + key_literal(p.name) + ")", p.type) << ";\n";
                    lam << ind(b + 1) << "}()";
                    kw_struct_fields.push_back(lam.str());
                    break;
                }
                case natpy::frontend::ParamKind::KwArg: {
                    // Rebuild the impl's `**kwargs` dict from the boxed dict,
                    // casting each value back to V -- skipping the keyword-only
                    // names, which the struct fields above already consumed.
                    has_kwarg = true;
                    std::string dict_t = bare_reference_inner_type(p.type, own_.dotted_name, &ctx_);
                    const ResolvedType& elem =
                        p.variadic_element_type.has_value() ? *p.variadic_element_type : object_elem;
                    std::string local = fresh_temp_name("__natpy_kwv");
                    std::string it = fresh_temp_name("__natpy_it");
                    std::string skip_cond;
                    for (const ResolvedParam* kp : kwonly) {
                        if (!skip_cond.empty()) skip_cond += " || ";
                        skip_cond += "(" + it + "->first == " + key_literal(kp->name) + ")";
                    }
                    if (skip_cond.empty()) skip_cond = "false";
                    adapter << ind(b + 1) << "auto " << local << " = NatPy::rt::natpy_make_ref<" << dict_t << ">();\n";
                    adapter << ind(b + 1) << "for (auto " << it << " = " << kw_n << "->begin(); " << it << " != " << kw_n
                            << "->end(); ++" << it << ") {\n";
                    adapter << ind(b + 2) << "if (!(" << skip_cond << ")) " << local << "->setitem(" << it << "->first, "
                            << decode_boxed_value(it + "->second", elem) << ");\n";
                    adapter << ind(b + 2) << "}\n";
                    pass_to_impl(p, local);
                    break;
                }
                case natpy::frontend::ParamKind::PositionalOnly:
                    // v1: positional-only markers are unsupported in the
                    // language (functions-and-calls.md §8).
                    break;
            }
        }

        // A wrapper that adds positional arguments the signature cannot absorb
        // (no `*args`) or unexpected keyword names (no `**kwargs`, beyond the
        // declared keyword-only ones) is the same TypeError CPython raises.
        if (!has_vararg) {
            adapter << ind(b + 1) << "if (" << args_n << "->len() > " << std::to_string(pos)
                    << ") NatPy::rt::natpy_throw_type_error(\"too many positional arguments\");\n";
        }
        if (!has_kwarg) {
            std::string it = fresh_temp_name("__natpy_it");
            std::string skip_cond;
            for (const ResolvedParam* kp : kwonly) {
                if (!skip_cond.empty()) skip_cond += " || ";
                skip_cond += "(" + it + "->first == " + key_literal(kp->name) + ")";
            }
            if (skip_cond.empty()) skip_cond = "false";
            adapter << ind(b + 1) << "for (auto " << it << " = " << kw_n << "->begin(); " << it << " != " << kw_n
                    << "->end(); ++" << it << ") {\n";
            adapter << ind(b + 2) << "if (!(" << skip_cond
                    << ")) NatPy::rt::natpy_throw_type_error(\"got an unexpected keyword argument\");\n";
            adapter << ind(b + 2) << "}\n";
        }

        // The impl's trailing `__KwOnly` bundle, rebuilt from the (possibly wrapper-modified) dict and the impl's own
        // defaults.
        if (!kwonly.empty()) {
            std::string inits;
            for (const std::string& field : kw_struct_fields) inits += (inits.empty() ? "" : ", ") + field;
            adapter << ind(b + 1) << impl_kw_struct_type << " " << kwstruct_local << " = " << impl_kw_struct_type << "{" << inits
                    << "};\n";
            // The impl's C++ signature appends the keyword-only struct as its
            // *trailing* argument (emit_header.cpp's render_params), after the
            // `**kwargs` collector -- so it is the last impl argument.
            impl_args.push_back(kwstruct_local);
        }

        bool first_arg = true;
        for (const std::string& a : impl_args) {
            if (!first_arg) impl_call += ", ";
            first_arg = false;
            impl_call += a;
        }
        impl_call += ")";
        if (impl_ret == "void") {
            adapter << ind(b + 1) << impl_call << ";\n";
        } else {
            adapter << ind(b + 1) << "return " << impl_call << ";\n";
        }
        adapter << ind(b) << "}";
        out << ind(b) << "auto __natpy_adapter_0 = " << adapter.str() << ";\n";

        // The boxed collections built from this function's own (already bound)
        // parameters -- positional-or-keyword params (and any hoisted-default
        // shadow unwrapped above) into the list in ordinal order, a declared
        // `*args` param's collected elements after them, present keyword-only
        // params and a declared `**kwargs` param's entries into the dict.
        out << ind(b) << "auto " << args_n << " = NatPy::rt::natpy_make_ref<" << lst << ">();\n";
        out << ind(b) << "auto " << kw_n << " = NatPy::rt::natpy_make_ref<" << dct << ">();\n";
        for (const ResolvedParam& p : rf.params) {
            if (p.kind == natpy::frontend::ParamKind::KeywordOnly) continue;
            std::string id = cpp_safe_identifier(p.name);
            if (p.kind == natpy::frontend::ParamKind::PositionalOrKeyword) {
                out << ind(b) << args_n << "->append(" << wrap_box(id, p.type) << ");\n";
            } else if (p.kind == natpy::frontend::ParamKind::VarArg) {
                const ResolvedType& elem =
                    p.variadic_element_type.has_value() ? *p.variadic_element_type : object_elem;
                std::string e = fresh_temp_name("__natpy_va_e");
                out << ind(b) << "for (auto& " << e << " : *" << id << ") {\n";
                out << ind(b + 1) << args_n << "->append(" << wrap_box(e, elem) << ");\n";
                out << ind(b) << "}\n";
            }
        }
        for (const ResolvedParam& p : rf.params) {
            if (p.kind != natpy::frontend::ParamKind::KeywordOnly) continue;
            const std::string field = kwonly_arg_name() + "." + cpp_safe_identifier(p.name);
            out << ind(b) << (p.has_default ? "if (" + field + ") " : "") << kw_n << "->setitem(" << key_literal(p.name) << ", "
                << wrap_box((p.has_default ? "*" : "") + field, p.type) << ");\n";
        }
        for (const ResolvedParam& p : rf.params) {
            if (p.kind != natpy::frontend::ParamKind::KwArg) continue;
            const ResolvedType& elem =
                p.variadic_element_type.has_value() ? *p.variadic_element_type : object_elem;
            std::string id = cpp_safe_identifier(p.name);
            std::string it = fresh_temp_name("__natpy_kw_it");
            out << ind(b) << "for (auto " << it << " = " << id << "->begin(); " << it << " != " << id << "->end(); ++"
                    << it << ") {\n";
            out << ind(b + 1) << kw_n << "->setitem(" << it << "->first, " << wrap_box(it + "->second", elem) << ");\n";
            out << ind(b) << "}\n";
        }

        // Stacking: applications are outermost-first (outline.h). Layer 0 is
        // the impl's adapter; layer i>0 wraps layer i-1's adapter inside the
        // (from-the-innermost-end) decorator's wrapper template. The final
        // expression is the outermost decorator's wrapper over the innermost
        // assembled chain.
        std::string cur_adapter = "__natpy_adapter_0";
        size_t n = fn.decorator_apps.size();
        for (size_t k = 1; k < n; ++k) {
            const natpy::frontend::DecoratorApplication& app = fn.decorator_apps[n - k];
            std::string adapter_var = "__natpy_adapter_" + std::to_string(k);
            std::string inner_call = wrapper_call_text(app, rf, cur_adapter, args_n, kw_n, ret);
            out << ind(b) << "auto " << adapter_var << " = [&](" << "const NatPy::rt::Ref<" << lst << ">& " << args_n
                << ", const NatPy::rt::Ref<" << dct << ">& " << kw_n << ") -> " << ret << " {\n";
            if (ret == "void") {
                out << ind(b + 1) << inner_call << ";\n";
            } else {
                out << ind(b + 1) << "return " << inner_call << ";\n";
            }
            out << ind(b) << "};\n";
            cur_adapter = adapter_var;
        }

        std::string final_call = wrapper_call_text(fn.decorator_apps.front(), rf, cur_adapter, args_n, kw_n, ret);
        if (ret == "void") {
            out << ind(b) << final_call << ";\n";
        } else {
            out << ind(b) << "return " << final_call << ";\n";
        }

        pop_scope();
        out << "}\n\n";
    }

    // Renders `<decorator>__natpy_wrapper<ret>(adapter, <custom consts>,
    // <metadata consts>, args, kwargs)` for one application (function-
    // decorators.md §5). `adapter` is the C++ expression naming the callable
    // bound to the wrapper's func param; `args`/`kwargs` are the boxed
    // collection expressions.
    std::string wrapper_call_text(const natpy::frontend::DecoratorApplication& app, const ResolvedFunction& rf,
                                  const std::string& adapter, const std::string& args, const std::string& kwargs,
                                  const std::string& ret) {
        std::string decorator_key = app.module.has_value() ? *app.module + "::" + app.name : app.name;
        auto dit = own_.decorators.find(decorator_key);
        if (dit == own_.decorators.end()) return "/* unresolved decorator */0";
        const DecoratorSchema& schema = dit->second;
        std::string defining_module = schema.defining_module.empty() ? own_.dotted_name : schema.defining_module;
        std::string origin_name = schema.origin_name.empty() ? schema.name : schema.origin_name;
        const ResolvedInterface* decorator_iface = &own_;
        if (defining_module != own_.dotted_name) decorator_iface = find_module_interface(defining_module);
        const ResolvedFunction* wrapper = nullptr;
        if (decorator_iface != nullptr) {
            auto wit = decorator_iface->functions.find(origin_name + "__natpy_wrapper");
            if (wit != decorator_iface->functions.end()) wrapper = &wit->second;
        }
        if (wrapper == nullptr) return "/* unresolved decorator wrapper */0";
        std::string wrapper_name = origin_name + "__natpy_wrapper";
        std::string wrapper_qualified = defining_module == own_.dotted_name
                                            ? cpp_safe_identifier(wrapper_name)
                                            : module_namespace(defining_module) + "::" + cpp_safe_identifier(wrapper_name);
        std::string call = wrapper_qualified + "<" + ret + ">(";
        call += adapter;
        // Custom arguments, in schema order, bound to the application's own
        // constant (or the template's default when omitted). Reuse
        // render_default_value_expr on the synthesized wrapper's own param
        // (copying it and pointing default_expr at the effective constant) so
        // the literal is lowered to the exact C++ the template's parameter
        // type expects, with no second constant-rendering rule to drift.
        for (size_t i = 0; i < schema.custom_args.size(); ++i) {
            if (1 + i >= wrapper->params.size()) return "/* malformed decorator wrapper */0";
            ResolvedParam tmp = wrapper->params[1 + i];
            tmp.default_expr = effective_custom_arg_value(schema, schema.custom_args[i].name, app.args);
            call += ", " + render_default_value_expr(tmp, own_.dotted_name, &ctx_);
        }
        // Metadata constants, in the same sorted order S4 appends the hidden
        // params (function-decorators.md §10).
        std::vector<std::string> metadata_attrs(schema.read_metadata.begin(), schema.read_metadata.end());
        std::sort(metadata_attrs.begin(), metadata_attrs.end());
        for (const std::string& attr : metadata_attrs) {
            call += ", " + decorated_metadata_constant(attr, rf);
        }
        call += ", " + args;
        call += ", " + kwargs;
        call += ")";
        return call;
    }

    // The `__natpy_<attr>` constant bound at one application site
    // (function-decorators.md §10's table): __name__/__qualname__ are the
    // function's own name, __module__ the module dotted name, __doc__ the
    // docstring (or "").
    std::string decorated_metadata_constant(const std::string& attr, const ResolvedFunction& rf) {
        std::string value;
        if (attr == "__module__") {
            value = own_.dotted_name;
        } else if (attr == "__doc__") {
            value = free_function_docstring(rf.name);
        } else {  // __name__ / __qualname__
            value = rf.name;
        }
        return render_shared_str_literal(value, render_imported_name("builtins", "str"));
    }

    std::string free_function_docstring(const std::string& name) {
        for (const AstValue& v : outline_.ast.list("body")) {
            if (!v.is_node()) continue;
            const AstNode& n = v.as_node();
            if (n.kind() != "FunctionDef" || n.string_field("name").value_or("") != name) continue;
            const std::vector<AstValue>& body = n.list("body");
            if (!body.empty() && body[0].is_node()) {
                const AstNode& first = body[0].as_node();
                if (first.kind() == "Expr") {
                    const AstNode* value = first.child("value");
                    if (value != nullptr && value->kind() == "Constant") {
                        const AstValue* vv = value->get("value");
                        if (vv != nullptr && vv->is_string()) return vv->as_string();
                    }
                }
            }
        }
        return "";
    }

    void emit_method(std::ostream& out, const ClassInterface& ci, const ResolvedFunction& rf,
                      const TypedFunctionBody& body, bool qualify = true, int body_indent = 1,
                      bool add_override = false, bool declaration_only = false) {
        MemberScope member_scope(member_scope_class_, &ci);
        GenericFunctionScope generic_scope(in_generic_function_, !rf.type_params.empty());
        std::string cpp_name = cpp_method_name(rf.name, ci.is_value_type);
        // Must agree with emit_header.cpp's declaration-side renaming, or
        // the out-of-line definition below won't match any declared member.
        const CovariantSlot slot = covariant_slot(ci, rf, ctx_, own_.dotted_name);
        cpp_name = generator_hides_base_method(ci, rf, ctx_) ? generator_override_cpp_name(cpp_name)
                                                             : covariant_cpp_name(cpp_name, slot.depth);
        cpp_name = dispatched_body_cpp_name(ci, rf, cpp_name, ctx_);
        std::string ret = render_return_type(rf, own_.dotted_name, &ctx_);
        if (rf.is_lru_cached) {
            emit_lru_wrapper(out, rf, ret, (qualify ? ci.name + "::" : std::string()) + cpp_name,
                             cpp_name + "__natpy_lru_impl", /*is_method=*/true, /*with_defaults=*/!qualify,
                             add_override);
            cpp_name += "__natpy_lru_impl";
            add_override = false;
        }
        // kwonly_struct_usage_name only templates the bundle over whichever
        // of rf's OWN type params (never ci's -- the struct always reaches
        // those implicitly, being nested inside the class's own scope) a
        // keyword-only parameter's type actually mentions -- disqualified
        // entirely when that would double-nest a template struct inside an
        // already-generic ci (kwonly_struct_bundle_disqualified's own
        // comment).
        std::string kw_struct_type =
            has_keyword_only_params(rf.params)
                ? kwonly_struct_usage_name(rf.name, rf.type_params, rf.params, !ci.type_params.empty())
                : "";
        if (rf.is_inline && body_in_header_) out << "inline ";
        out << ret << " ";
        if (qualify) {
            // A class template's member defined out of class names the template's own parameters (`Box<T>::`).
            out << ci.name;
            if (!ci.type_params.empty()) {
                out << "<";
                for (size_t i = 0; i < ci.type_params.size(); ++i) out << (i != 0 ? ", " : "") << ci.type_params[i].name;
                out << ">";
            }
            out << "::";
        }
        out << cpp_name << "(" << render_params_defs(rf.params, /*with_defaults=*/!qualify, kw_struct_type, first_unshared_default(slot, rf))
            << ")";
        // Only a value type's instance methods are const-qualified (a frozen
        // struct, value-vs-reference.md §2). A reference class's methods --
        // `@property` getters included -- take a mutable `this`: a Python
        // getter is an ordinary method that may call other methods on `self`
        // or cache into its own fields (classes-inheritance.md §7).
        if (ci.is_value_type && !rf.is_static && !rf.is_classmethod && rf.name != "__post_init__") out << " const";
        if (emits_noexcept(rf)) out << " noexcept";
        if (add_override) out << " override";
        if (declaration_only) {
            out << ";\n";
            return;
        }
        out << " {\n";
        // A generator of a value type outlives the object it is called on, so it walks a copy the coroutine holds.
        const bool over_copy = rf.is_generator && ci.is_value_type && !rf.is_static && !rf.is_classmethod;
        std::ostringstream copied;
        std::ostream& method = out;
        if (over_copy) {
            const std::string params = render_params_defs(rf.params, /*with_defaults=*/false, kw_struct_type);
            method << ind(body_indent) << "return [](" << ci.name << " " << kCopiedSelf << (params.empty() ? "" : ", ") << params
                   << ") -> " << ret << " {\n";
        }
        const bool saved_over_copy = std::exchange(self_is_copied_, over_copy);
        emit_method_body(over_copy ? copied : method, ci, rf, body, ret, kw_struct_type, body_indent + (over_copy ? 1 : 0));
        self_is_copied_ = saved_over_copy;
        if (over_copy) {
            const std::string args = render_call_args(rf.params);
            method << natpy::codegen::with_this(copied.str(), kCopiedSelf) << ind(body_indent)
                   << "}(*this" << (args.empty() ? "" : ", ") << args << ");\n";
        }
        method << ind(body_indent - 1) << "}\n\n";
    }

    static constexpr const char* kCopiedSelf = "__self";
    bool self_is_copied_ = false;  // the body being emitted reads `self` from kCopiedSelf, which a closure copies like any local

    // What a method does, between its braces.
    void emit_method_body(std::ostream& out, const ClassInterface& ci, const ResolvedFunction& rf, const TypedFunctionBody& body,
                          const std::string& ret, const std::string& kw_struct_type, int body_indent) {
        push_scope();
        for (const ResolvedParam& p : rf.params) {
            mark_declared(p.name);
            if (p.ownership == natpy::sema::ParamOwnership::Borrowed) mark_borrowed(p.name);
        }
        // See emit_free_function's matching comment.
        for (const std::string& gname : body.global_names) mark_global(gname);
        emit_default_hoist_prologue(out, body_indent, ci.name + "_" + rf.name, rf.params, !kw_struct_type.empty());
        emit_reassigned_param_shadow_prologue(out, body_indent, rf.params, body.native_mutable_params);
        if (!kw_struct_type.empty()) emit_kwonly_unpack_prologue(out, body_indent, ci.name + "_" + rf.name, rf.params);
        std::string saved_ret_cpp = current_return_cpp_type_;
        std::optional<ResolvedType> saved_ret_type = current_return_type_;
        bool saved_is_generator = current_function_is_generator_;
        std::string saved_receiver_name = receiver_name_;
        const ClassInterface* saved_receiver_class = receiver_class_for_construction_;
        const ClassInterface* saved_method_owner = current_method_owner_class_;
        current_return_cpp_type_ = rf.returns_none ? std::string() : ret;
        current_return_type_ = rf.returns_none ? std::nullopt : std::optional<ResolvedType>(rf.return_type);
        current_function_is_generator_ = rf.is_generator;
        receiver_name_ = body.receiver_name;
        receiver_class_for_construction_ = rf.is_classmethod ? &ci : nullptr;
        current_method_owner_class_ = &ci;
        begin_function_body(body.body);
        begin_return_slot(out, body_indent, body.body, current_return_cpp_type_);
        emit_block_stmts(out, body.body, body_indent);
        emit_stub_body_raise(out, rf, body.body, body_indent);
        emit_body_end_reset(out);
        receiver_class_for_construction_ = saved_receiver_class;
        current_method_owner_class_ = saved_method_owner;
        current_return_cpp_type_ = saved_ret_cpp;
        current_return_type_ = saved_ret_type;
        receiver_name_ = saved_receiver_name;
        current_function_is_generator_ = saved_is_generator;
        pop_scope();
    }

private:
    // True iff `stmt` is a leading-position `super().__init__(...)` call
    // statement (Call(func=Attribute(value=Call(func=Name('super')),
    // attr='__init__'))) -- the only `super()` shape any fixture needs
    // (exceptions.md §5's worked example: a user Exception subclass's
    // `__init__` delegating to its base's). checker.cpp's type_of_call
    // leaves this call's own type unresolved (base->type_expr("super()")
    // has no ClassInterface to resolve against), but it still types the
    // call's own arguments into node.children[1:] (see type_of_call's
    // `Attribute` branch, `m == nullptr` fallback) -- exactly what's needed
    // to re-lower this into a base-class initializer instead of a body
    // statement.
    static bool is_super_init_call_stmt(const TypedNode& stmt) {
        if (stmt.kind != TypedNodeKind::ExprStmt || stmt.children.empty()) return false;
        const TypedNode& call = stmt.children[0];
        if (call.kind != TypedNodeKind::Call || call.ast == nullptr) return false;
        const AstNode* func = call.ast->child("func");
        if (func == nullptr || func->kind() != "Attribute") return false;
        if (func->string_field("attr").value_or("") != "__init__") return false;
        const AstNode* base = func->child("value");
        if (base == nullptr || base->kind() != "Call") return false;
        const AstNode* base_func = base->child("func");
        return base_func != nullptr && base_func->kind() == "Name" &&
               base_func->string_field("id").value_or("") == "super";
    }

    // True iff `expr` mentions the name `name` anywhere.
    static bool ast_references_name(const AstNode& expr, const std::string& name) {
        if (expr.kind() == "Name" && expr.string_field("id").value_or("") == name) return true;
        for (const auto& [field_name, value] : expr.fields()) {
            (void)field_name;
            if (value.is_node()) {
                if (ast_references_name(value.as_node(), name)) return true;
            } else if (value.is_list()) {
                for (const AstValue& item : value.as_list()) {
                    if (item.is_node() && ast_references_name(item.as_node(), name)) return true;
                }
            }
        }
        return false;
    }

    // True iff `expr` contains a walrus binding in the enclosing function's scope (one inside a lambda binds the
    // lambda's own).
    static bool ast_contains_walrus(const AstNode& expr) {
        if (expr.kind() == "NamedExpr") return true;
        if (expr.kind() == "Lambda") return false;
        for (const auto& [field_name, value] : expr.fields()) {
            (void)field_name;
            if (value.is_node()) {
                if (ast_contains_walrus(value.as_node())) return true;
            } else if (value.is_list()) {
                for (const AstValue& item : value.as_list()) {
                    if (item.is_node() && ast_contains_walrus(item.as_node())) return true;
                }
            }
        }
        return false;
    }

    // The attribute `self.<name>` that a plain `self.<name> = value` assigns.
    static std::optional<std::string> assigned_receiver_field(const TypedNode& stmt, const std::string& receiver_name) {
        if (stmt.kind != TypedNodeKind::Assign || stmt.children.size() != 2) return std::nullopt;
        const std::vector<AstValue>& targets = stmt.ast->list("targets");
        if (targets.size() != 1) return std::nullopt;
        const AstNode& target = targets[0].as_node();
        const AstNode* base = target.kind() == "Attribute" ? target.child("value") : nullptr;
        if (base == nullptr || base->kind() != "Name" || base->string_field("id") != receiver_name) return std::nullopt;
        return target.string_field("attr");
    }

    // True iff every mention of the receiver (`self`) inside `expr` is a read
    // of one of `hoisted` -- the fields emit_constructor has already placed
    // ahead of this one in the member-initializer list, and therefore the only
    // storage of `this` whose lifetime has begun where the expression runs.
    // A bare `self` (passed to a call, captured, stored) fails: the callee is
    // free to read any field, including ones this class hasn't initialized
    // yet. So does `self.<anything else>` -- another field, a `@property`, a
    // method -- for the same reason. Such an expression stays an ordinary body
    // statement over a late-initialized member instead.
    static bool reads_only_hoisted_self_fields(const AstNode& expr, const std::string& receiver_name,
                                                const std::set<std::string>& hoisted) {
        if (receiver_name.empty()) return true;
        if (expr.kind() == "Name") return expr.string_field("id").value_or("") != receiver_name;
        if (expr.kind() == "Attribute") {
            const AstNode* base = expr.child("value");
            if (base != nullptr && base->kind() == "Name" &&
                base->string_field("id").value_or("") == receiver_name) {
                return hoisted.count(expr.string_field("attr").value_or("")) != 0;
            }
        }
        for (const auto& [field_name, value] : expr.fields()) {
            (void)field_name;
            if (value.is_node()) {
                if (!reads_only_hoisted_self_fields(value.as_node(), receiver_name, hoisted)) return false;
            } else if (value.is_list()) {
                for (const AstValue& item : value.as_list()) {
                    if (item.is_node() && !reads_only_hoisted_self_fields(item.as_node(), receiver_name, hoisted)) {
                        return false;
                    }
                }
            }
        }
        return true;
    }


    // The nearest single-inheritance ancestor's `__init__`, its parameter types re-expressed in `ci`'s own scope through
    // every generic base edge walked on the way up.
    std::optional<ResolvedFunction> find_inherited_init(const ClassInterface& ci) {
        if (ci.bases.empty() || ci.bases[0].category == TypeCategory::Value) return std::nullopt;
        const ClassInterface* cur = find_class_interface(ci.bases[0].id, ctx_);
        std::vector<TypeId> edge_args = ci.bases[0].id.args;
        for (int guard = 0; guard < 32 && cur != nullptr; ++guard) {
            for (const ResolvedFunction& m : cur->methods) {
                if (m.name == "__init__") {
                    ResolvedFunction out = m;
                    map_types(out.params, [&](const ResolvedType& t) { return substitute_type_params(t, cur->type_params, edge_args, ctx_); });
                    return out;
                }
            }
            // A dataclass's synthesized `__init__` constructs it (inherited_dataclass_ctor_owner).
            if (cur->dataclass.present && cur->dataclass.init) return std::nullopt;
            if (cur->bases.empty() || cur->bases[0].category == TypeCategory::Value) return std::nullopt;
            edge_args = natpy::sema::substitute_type_params(cur->bases[0].id, cur->type_params, edge_args).args;
            cur = find_class_interface(cur->bases[0].id, ctx_);
        }
        return std::nullopt;
    }

    // `method`, declared by `ci` or a base of it, with its parameter and return types read through an instance whose type
    // arguments are `args`.
    ResolvedFunction through_receiver(const ClassInterface& ci, const std::vector<TypeId>& args, const ResolvedFunction& method,
                                      int depth = 0) {
        const bool own = std::any_of(ci.methods.begin(), ci.methods.end(), [&](const ResolvedFunction& m) { return m.name == method.name; });
        ResolvedFunction out = method;
        if (own || depth > 32) {
            map_types(out, [&](const ResolvedType& t) { return substitute_type_params(t, ci.type_params, args, ctx_); });
            return out;
        }
        for (const natpy::sema::ResolvedBase& base : ci.bases) {
            const ClassInterface* bci = find_class_interface(base.id, ctx_);
            if (bci == nullptr || find_method_recursive(*bci, method.name, ctx_) == nullptr) continue;
            return through_receiver(*bci, natpy::sema::substitute_type_params(base.id, ci.type_params, args).args, method, depth + 1);
        }
        return out;
    }

    // The parameters `call` binds against: `method`'s own, read through the receiver's type arguments `args` when the call
    // leaves one out, whose default is spelled with its type (omitted_argument).
    std::vector<ResolvedParam> params_at_call(const TypedNode& call, const ResolvedFunction& method, const ClassInterface& ci,
                                              const std::vector<TypeId>& args) {
        const std::optional<CallBindingPlan>& plan = call.annotations.call_binding;
        const size_t emitted = plan.has_value() ? std::min(plan->emitted_count, plan->args_in_param_order.size()) : 0;
        const auto first = plan.has_value() ? plan->args_in_param_order.begin() : std::vector<const AstNode*>::const_iterator{};
        const bool leaves_out = std::count(first, first + static_cast<std::ptrdiff_t>(emitted), nullptr) != 0;
        return leaves_out ? through_receiver(ci, args, method).params : method.params;
    }

    // The actual C++ call-argument list text for invoking a function taking `params`,
    // forwarding every argument verbatim from same-named/same-shaped local parameters --
    // every keyword-only param collapses into the single trailing bundle argument, exactly
    // like the constructor signature itself collapsed them (render_params/render_params_defs).
    std::string render_call_args(const std::vector<ResolvedParam>& params) {
        std::string args;
        bool kwonly_appended = false;
        for (const ResolvedParam& p : params) {
            if (p.kind == natpy::frontend::ParamKind::KeywordOnly) {
                if (kwonly_appended) continue;
                kwonly_appended = true;
                if (!args.empty()) args += ", ";
                args += kwonly_arg_name();
                continue;
            }
            if (!args.empty()) args += ", ";
            args += cpp_safe_identifier(p.name);
        }
        return args;
    }

    // The member-initializer text constructing `f` in its storage type's empty
    // state (runtime/include/natpy_rt/detail/late_init.h): what a field gets
    // when no member-initializer-list entry carries its real value -- because
    // its `__init__` assignment is a body statement, or because no statement
    // assigns it at all. Never leaves storage indeterminate.
    std::string late_init_expr(const ResolvedField& f) {
        return render_empty_state(cpp_storage_type(f.type, own_.dotted_name, &ctx_));
    }

public:

private:

public:
    std::string base_type_name(const TypeId& base) {
        return bare_reference_inner_type(ResolvedType{base}, own_.dotted_name, &ctx_);
    }

    // `Base(args)` for the `super().__init__(args)` call of a value type. `Base` is a dataclass, whose constructor takes
    // its fields: a value type cannot override an `__init__` its base declares (modules.md §5).
    std::string value_base_construction(const TypeId& base, const TypedNode& call) {
        const ClassInterface* base_ci = find_class_interface(base, ctx_);
        std::map<const AstNode*, const TypedNode*> by_ast;
        for (const TypedNode& c : call.children) by_ast[c.ast] = &c;
        std::vector<ResolvedParam> params = ctor_param_types(*base_ci);
        if (!base.args.empty()) {
            params = substitute_params(params, base_ci->type_params, base.args, ctx_);
        }
        const std::string type = base_type_name(base);
        return type + "(" + render_bound_args(call, by_ast, &params, {}, &type) + ")";
    }

    // A `@value_type`'s `__init__`: the struct's own C++ constructor (value-vs-reference.md §2a).
    void emit_constructor(std::ostream& out, const ClassInterface& ci, const ResolvedFunction& init,
                          const TypedFunctionBody& body, bool qualify = true, int body_indent = 1) {
        MemberScope member_scope(member_scope_class_, &ci);
        const std::vector<const ResolvedParam*> kwonly = collect_keyword_only_params(init.params);
        std::string kw_struct_type =
            kwonly.empty() ? "" : kwonly_struct_usage_name(init.name, init.type_params, init.params, !ci.type_params.empty());
        begin_function_body(body.body);
        // Each hoisted-default parameter's shared cell (functions-and-calls.md §6) lives in its
        // own accessor ahead of the constructor -- a static member when this definition is
        // spliced into the class, a file-local function otherwise -- so the member-initializer
        // list, which runs before the body's hoist prologue, reads the very same default.
        std::map<std::string, std::string> hoisted_cells;
        for (const ResolvedParam& p : init.params) {
            if (!p.should_hoist_default) continue;
            if (!kw_struct_type.empty() && p.kind == natpy::frontend::ParamKind::KeywordOnly) continue;
            std::string storage_type = cpp_storage_type(p.type, own_.dotted_name, &ctx_);
            std::string cell = "__natpy_hoisted_" + ci.name + "___init___" + p.name;
            out << "static " << storage_type << "& " << cell << "() {\n";
            emit_default_cell(out, "    ", storage_type, "value", render_default_value_expr(p, own_.dotted_name, &ctx_));
            out << "    return value;\n}\n";
            hoisted_cells[p.name] = cell + "()";
        }
        out << ci.name;
        if (qualify) out << "::" << ci.name;
        out << "(" << render_params_defs(init.params, /*with_defaults=*/!qualify, kw_struct_type) << ")";
        if (emits_noexcept(init)) out << " noexcept";
        push_scope();
        std::string saved_receiver_name = receiver_name_;
        receiver_name_ = body.receiver_name;
        const ClassInterface* saved_method_owner = current_method_owner_class_;
        current_method_owner_class_ = &ci;
        for (const ResolvedParam& p : init.params) mark_declared(p.name);

        // The member-initializer list runs before the body's prologues declare the locals of the keyword-only
        // parameters and of the hoisted defaults: until then their names read the bundle and the cell.
        std::vector<std::pair<std::string, std::optional<std::string>>> saved_substitutions;
        {
            std::vector<std::pair<std::string, std::string>> subs;
            if (!kw_struct_type.empty()) {
                for (const ResolvedParam* p : kwonly) subs.emplace_back(p->name, kwonly_value(*p));
            }
            for (const ResolvedParam& p : init.params) {
                auto cell = hoisted_cells.find(p.name);
                if (cell == hoisted_cells.end()) continue;
                std::string id = cpp_safe_identifier(p.name);
                std::string value = p.type.nullable ? id : id + ".unwrap()";
                subs.emplace_back(p.name, "(" + id + " ? " + value + " : " + cell->second + ")");
            }
            install_substitutions(subs, saved_substitutions);
        }

        const std::vector<TypedNode>& stmts = body.body.children;
        // Which of `__init__`'s field assignments become C++ member-
        // initializers, and which stay ordinary body statements over a
        // late-initialized member (classes-inheritance.md §4a).
        //
        // A C++ member-initializer list runs before the constructor body and
        // in *field declaration order*, so hoisting a `self.f = expr`
        // statement out of the body moves its right-hand side's evaluation
        // ahead of everything that precedes it in Python source order. Only a
        // leading run of assignments can therefore be hoisted, and only while
        // that run still maps onto declaration order one-for-one:
        //   - the scan starts at the body's first statement (a docstring is
        //     transparent, and a `super().__init__(...)` ahead of every field is
        //     the base's own initializer) and stops for good at the first
        //     statement that isn't a hoistable `self.f = expr`;
        //   - each hoisted field must be declared *after* the previously
        //     hoisted one, so init-list order (declaration order) and source
        //     order agree -- the first inversion, and a second assignment to
        //     an already-hoisted field, end the run;
        //   - the value expression may read `self` only as a read of a field
        //     already hoisted ahead of it; anything else (a bare `self`, a
        //     method call, a field the init list hasn't reached) would touch
        //     storage whose lifetime hasn't begun, so it ends the run;
        //   - a walrus in the value binds a local the rest of the body can read, so it ends the run too.
        // Everything after the run -- a conditional, a loop, a local, a guard
        // clause, a second assignment, a `self`-reading value -- stays a body
        // statement in its original order, and its field is constructed in
        // the empty state first (`natpy_late_init_value`, the `parts` loop below).
        std::string base_init;
        std::map<std::string, std::string> field_inits;
        std::set<std::string> hoisted_fields;
        std::set<size_t> kept;
        size_t next_field = 0;  // the first field of `ci.fields` the run may still hoist
        bool hoisting = true;
        for (size_t i = 0; i < stmts.size(); ++i) {
            const TypedNode& stmt = stmts[i];
            if (hoisting && !ci.bases.empty() && base_init.empty() && hoisted_fields.empty() && is_super_init_call_stmt(stmt) &&
                !ast_contains_walrus(*stmt.ast) && reads_only_hoisted_self_fields(*stmt.ast, body.receiver_name, {})) {
                base_init = value_base_construction(ci.bases[0].id, stmt.children[0]);
                continue;
            }
            // A docstring binds nothing and runs nothing, so it never ends the run.
            const bool docstring = stmt.kind == TypedNodeKind::ExprStmt && stmt.children.size() == 1 &&
                                   is_pure_literal_expression(stmt.children[0]);
            const std::optional<std::string> field =
                hoisting && !docstring ? assigned_receiver_field(stmt, body.receiver_name) : std::nullopt;
            size_t at = ci.fields.size();
            if (field.has_value() && !base_holds_field(ci, *field, ctx_)) {
                for (at = next_field; at < ci.fields.size() && ci.fields[at].name != *field;) ++at;
            }
            if (at < ci.fields.size() && !ast_contains_walrus(*stmt.children[1].ast) &&
                reads_only_hoisted_self_fields(*stmt.children[1].ast, body.receiver_name, hoisted_fields)) {
                field_inits[*field] = is_none_literal(*stmt.children[1].ast) ? none_literal_for(ci.fields[at].type)
                                                                              : emit_stored_value_expr(stmt.children[1]);
                hoisted_fields.insert(*field);
                next_field = at + 1;
                continue;
            }
            hoisting = hoisting && docstring;
            kept.insert(i);
        }

        // Every field the hoisted run didn't reach, and the base, is constructed in its
        // storage type's empty state (late_init.h) and assigned by its own
        // body statement -- the only way a `Ref<T>` (or any other non-default-
        // constructible storage) can be assigned from a guarded, branched or
        // otherwise late statement, and what keeps a field no statement ever
        // assigns a defined value rather than indeterminate storage.
        std::vector<std::string> parts;
        if (!ci.bases.empty()) {
            if (base_init.empty()) base_init = base_type_name(ci.bases[0].id) + "(NatPy::rt::LateInit{})";
            parts.push_back(base_init);
        }
        for (const ResolvedField& f : ci.fields) {
            if (base_holds_field(ci, f.name, ctx_)) continue;
            auto it = field_inits.find(f.name);
            parts.push_back(cpp_safe_identifier(f.name) + "(" +
                             (it != field_inits.end() ? it->second : late_init_expr(f)) + ")");
        }
        for (size_t i = 0; i < parts.size(); ++i) out << (i == 0 ? " : " : ", ") << parts[i];
        out << " {\n";
        restore_substitutions(saved_substitutions);
        if (!kw_struct_type.empty()) emit_kwonly_unpack_prologue(out, body_indent, ci.name + "___init__", init.params);
        emit_default_hoist_prologue(out, body_indent, ci.name + "___init__", init.params, !kw_struct_type.empty(),
                                    &hoisted_cells);
        emit_reassigned_param_shadow_prologue(out, body_indent, init.params, body.native_mutable_params);
        emit_nested_default_holders(out, body_indent, body.body);
        // A statement folded into the initializer list above still owns its index's planned declarations.
        for (size_t idx = 0; idx < stmts.size(); ++idx) {
            emit_planned_decls(out, body.body, idx, body_indent);
            if (kept.count(idx) != 0) emit_stmt(out, stmts[idx], body_indent);
        }
        emit_body_end_reset(out);
        receiver_name_ = saved_receiver_name;
        current_method_owner_class_ = saved_method_owner;
        pop_scope();
        out << ind(body_indent - 1) << "}\n\n";
    }

    // A `@value_type`'s `__del__(self)` lowers into its C++ destructor body (dunder-methods.md §1); a value type has
    // no base chain, no virtual dispatch and no GC, so C++'s own destructor timing is already exactly right. A
    // reference class's `__del__` is an ordinary virtual method reached through `natpy_finalize` (emit_header.cpp).
    void emit_destructor(std::ostream& out, const ClassInterface& ci, const TypedFunctionBody& body,
                          bool qualify = true, int body_indent = 1) {
        MemberScope member_scope(member_scope_class_, &ci);
        if (qualify) out << ci.name << "::";
        out << "~" << ci.name << "()";
        push_scope();
        std::string saved_receiver_name = receiver_name_;
        receiver_name_ = body.receiver_name;
        out << " {\n";
        begin_function_body(body.body);
        emit_nested_default_holders(out, body_indent, body.body);
        emit_block_stmts(out, body.body, body_indent);
        emit_body_end_reset(out);
        receiver_name_ = saved_receiver_name;
        pop_scope();
        out << ind(body_indent - 1) << "}\n\n";
    }

private:
    // ---- statements ----------------------------------------------------------

void emit_block_stmts(std::ostream& out, const TypedNode& block, int indent) {
        size_t n = block.children.size();
        // Function-frozen lists (refcount-elision.md Phase 3e) hoisted after a statement of this block stay hoisted
        // until the block ends.
        const size_t hoists_before = hoisted_lists_.size();
        for (size_t i = 0; i < n; ++i) {
            const TypedNode& stmt = block.children[i];
            emit_planned_decls(out, block, i, indent);
            // A decorator wrapper body's canonical store-then-return pattern
            // `x = func(*args, **kwargs); return x;` (function-decorators.md
            // §6). `R`'s C++ instantiation for a `-> None` decorated function
            // is `void`, which cannot hold the call result, so the store is
            // lowered only in the non-void `if constexpr` branch (the void
            // instantiation just makes the bare call and returns), with the
            // adjacent return folded into the same branch so `x` stays in
            // scope. A non-adjacent store falls through to the ordinary
            // declaration (`R x = func(...)`), which compiles for every non-
            // void R and fails with a clear C++ diagnostic for a void
            // instantiation only (the spec's own deferral of wrapper-body type
            // errors, §12).
            if (stmt.kind == TypedNodeKind::Assign && i + 1 < n) {
                std::string x;
                if (is_forward_store_to_fresh(stmt, x) &&
                    next_is_return_of(block.children[i + 1], x)) {
                    emit_planned_decls(out, block, i + 1, indent);
                    emit_forwarding_store_and_return(out, indent, x, stmt.children.back());
                    ++i;
                    continue;
                }
            }
            if (emit_stack_list(out, stmt, indent)) continue;
            emit_stmt(out, stmt, indent);
            emit_function_frozen_hoist(out, stmt, indent);
        }
        for (size_t k = hoists_before; k < hoisted_lists_.size(); ++k) mutable_hoists_.erase(hoisted_lists_[k].second.first);
        hoisted_lists_.resize(hoists_before);
    }

    // Phase 3e, stack lists: `l = [a, b, c]` of numbers only ever indexed is a `std::array` on the stack, read and
    // written through the same `__lb_<l>` / `__ln_<l>` names a hoisted list has; `l` is never declared.
    bool emit_stack_list(std::ostream& out, const TypedNode& stmt, int indent) {
        if (!stmt.annotations.function_frozen_list_stack || current_function_is_generator_ ||
            stmt.children.size() < 2 || stmt.children.back().kind != TypedNodeKind::ListExpr) {
            return false;
        }
        const std::string& l = stmt.annotations.function_frozen_list;
        const TypedNode& display = stmt.children.back();
        if (l.empty() || hoisted_list(l) != nullptr || !display.type.has_value() || display.type->id.args.size() != 1) {
            return false;
        }
        // The list's own element type: the target's, which a display flowing into an annotated slot adopts.
        const std::optional<ResolvedType>& lt = stmt.children[0].type.has_value() ? stmt.children[0].type : display.type;
        if (!lt.has_value() || lt->id.args.size() != 1) return false;
        const std::string& e = lt->id.args[0].name;
        const std::string elem = e == "float" ? "double" : e == "bool" ? "bool" : "int64_t";
        emit_line_directive(out, stmt.span);
        const std::string lb = "__lb_" + cpp_safe_identifier(l);
        const std::string ln = "__ln_" + cpp_safe_identifier(l);
        out << ind(indent) << "std::array<" << elem << ", " << display.children.size() << "> __st_"
            << cpp_safe_identifier(l) << " = {";
        for (size_t i = 0; i < display.children.size(); ++i) {
            out << (i == 0 ? "" : ", ") << "static_cast<" << elem << ">(" << emit_expr(display.children[i]) << ")";
        }
        out << "};\n";
        out << ind(indent) << elem << "* const " << lb << " = __st_" << cpp_safe_identifier(l) << ".data();\n";
        out << ind(indent) << "[[maybe_unused]] const size_t " << ln << " = " << display.children.size() << ";\n";
        mutable_hoists_.insert(lb);
        hoisted_lists_.push_back({l, {lb, ln}});
        return true;
    }

    // Phase 3e: right after the statement that binds a function-frozen list, its storage and length are read once.
    void emit_function_frozen_hoist(std::ostream& out, const TypedNode& stmt, int indent) {
        const std::string& l = stmt.annotations.function_frozen_list;
        if (l.empty() || current_function_is_generator_ || !is_declared(l) || hoisted_list(l) != nullptr ||
            deferred_storage(l).has_value()) {
            return;
        }
        const std::string text = local_value_text(l);
        const std::string lb = "__lb_" + cpp_safe_identifier(l);
        const std::string ln = "__ln_" + cpp_safe_identifier(l);
        const bool writes = stmt.annotations.function_frozen_list_mutable;
        if (writes) mutable_hoists_.insert(lb);
        out << ind(indent) << "const auto " << lb << " = " << text << (writes ? "->begin();\n" : "->natpy_cbegin();\n");
        out << ind(indent) << "[[maybe_unused]] const size_t " << ln << " = " << text << "->len();\n";
        hoisted_lists_.push_back({l, {lb, ln}});
    }

    void emit_stmt(std::ostream& out, const TypedNode& node, int indent) {
        emit_line_directive(out, node.span);
        hoist_statement_walrus_targets(out, indent, node);
        switch (node.kind) {
            case TypedNodeKind::Assign:
                emit_assign(out, node, indent);
                break;
            case TypedNodeKind::AnnAssign:
                emit_ann_assign(out, node, indent);
                break;
            case TypedNodeKind::AugAssign:
                emit_aug_assign(out, node, indent);
                break;
            case TypedNodeKind::Return: {
                if (!current_function_is_generator_ && node.children.size() == 1 &&
                    node.children[0].kind == TypedNodeKind::ForwardingCall) {
                    emit_forwarding_return(out, indent, node.children[0]);
                    break;
                }
                // A generator's `return` ends iteration (`co_return;`, no value: generator.h's promise has only
                // `return_void`); a value it carries was type-checked but is dropped (control-flow.md §3).
                std::optional<std::string> value;
                // `return f(x) if c else None` from a `-> None` function: whichever arm, as a statement.
                if (!current_function_is_generator_ && current_return_cpp_type_.empty() && node.children.size() == 1 &&
                    (emit_ternary_statement(out, node.children[0], indent) || emit_chain_statement(out, node.children[0], indent))) {
                    emit_leave(out, indent, LeaveKind::Return, std::nullopt);
                    break;
                }
                // `return None` from a `-> None` function (empty return type: C++ void) carries no value.
                bool none_from_void = !node.children.empty() && node.children[0].ast != nullptr &&
                                      is_none_literal(*node.children[0].ast) && current_return_cpp_type_.empty();
                if (!current_function_is_generator_ && !node.children.empty() && !none_from_void) {
                    const TypedNode& result = node.children[0];
                    if (current_return_cpp_type_.empty()) discarded_value_node_ = &result;
                    if (finally_stack_.empty() && current_return_cpp_type_ == "bool" && result.annotations.conversions.empty()) {
                        returned_ = &result;
                    }
                    value = lead(out, indent, result, Lifetime::Block, [&] { return render_return_value(result); });
                    returned_ = nullptr;
                    discarded_value_node_ = nullptr;
                }
                emit_leave(out, indent, LeaveKind::Return, value);
                break;
            }
            case TypedNodeKind::If:
                emit_if(out, node, indent);
                break;
            case TypedNodeKind::While:
                if (node.children.size() >= 2) {
                    emit_loop_with_else(out, indent, node.children.size() > 2 ? &node.children[2] : nullptr,
                                        [&] { emit_while(out, node, indent); });
                }
                break;
            case TypedNodeKind::For:
                emit_loop_with_else(out, indent, node.children.size() > 3 ? &node.children[3] : nullptr,
                                    [&] { emit_for(out, node, indent); });
                break;
            case TypedNodeKind::Assert:
                emit_assert(out, node, indent);
                break;
            case TypedNodeKind::Try:
                emit_try(out, node, indent);
                break;
            case TypedNodeKind::Raise:
                emit_raise(out, node, indent);
                break;
            case TypedNodeKind::ExprStmt:
                // A root class's `super().__init__()` reaches
                // `object.__init__`, which does nothing: drop the statement
                // (classes-inheritance.md §4a). validate.cpp already rejects
                // passing it any argument.
                if (current_method_owner_class_ != nullptr && current_method_owner_class_->bases.empty() &&
                    is_super_init_call_stmt(node)) {
                    break;
                }
                if (!node.children.empty() && !is_pure_literal_expression(node.children[0])) {
                    // A ternary used only for its side effect (`expr if cond
                    // else None`/`None if cond else expr`, the common
                    // "call-or-no-op" idiom this codebase's style guide
                    // spells as a one-liner) must NOT go through the
                    // ordinary value-producing `emit_ifexp` path: that always
                    // synthesizes one common C++ return type for both
                    // branches (a plain `?:`) -- which breaks as soon as one branch is a
                    // bare `None` literal and the other returns anything
                    // other than exactly that same type (e.g. a `void`-
                    // returning call): `Ref<None>` isn't even a constructible
                    // template instantiation, and mismatched `return`
                    // statements inside the lambda fail to unify. A
                    // statement-position ternary has no such constraint --
                    // nothing consumes its value -- so it lowers directly to
                    // `if (cond) { <true-branch>; } else { <false-branch>; }`,
                    // running only the taken side for effect, skipping a
                    // bare `None`/pure-literal side entirely (mirroring the
                    // literal-expression-statement elision just above this
                    // case for the non-ternary path). Found via
                    // NATPY_MIGRATION.md's (a real game) zip()/genexpr audit:
                    // `self.__children.extend(children) if children else
                    // None` as a bare statement failed to compile.
                    if (emit_ternary_statement(out, node.children[0], indent)) break;
                    if (emit_extend_display(out, node.children[0], indent)) break;
                    if (emit_chain_statement(out, node.children[0], indent)) break;
                    discarded_value_node_ = &node.children[0];
                    const Led e = led(node.children[0], Lifetime::Block, [&] { return emit_expr(node.children[0]); });
                    discarded_value_node_ = nullptr;
                    write_led(out, indent, e.prelude, [&](int at) {
                        if (!e.text.empty() && e.prelude.result.empty()) out << ind(at) << e.text << ";\n";
                    });
                }
                break;
            case TypedNodeKind::Yield: {
                // `yield <expr>` -> `co_yield <expr>;` (control-flow.md §3).
                // sema/checker.cpp only ever produces a Yield node with
                // exactly one child (a bare `yield` is diagnosed
                // there instead; `yield from` is desugared to a `for` loop) -- the empty-children guard here
                // is defensive, matching Return's own shape convention.
                if (!node.children.empty()) {
                    Led yielded = led(node.children[0], Lifetime::Block,
                                      [&] { return emit_stored_value_expr(node.children[0]); });
                    const std::optional<ResolvedType>& slot = node.children[0].annotations.slot;
                    yielded.text = generator_into_slot(yielded.text, node.children[0], slot);
                    if (yielded.text == "nullptr" && slot.has_value()) yielded.text = none_literal_for(*slot);
                    if (protected_yield_depth_ > 0) yielded.text = "NatPy::rt::natpy_protected_yield(" + yielded.text + ")";
                    write_led(out, indent, yielded.prelude,
                              [&](int at) { out << ind(at) << "co_yield " << yielded.text << ";\n"; });
                }
                break;
            }
            case TypedNodeKind::Break:
                emit_leave(out, indent, LeaveKind::Break, std::nullopt);
                break;
            case TypedNodeKind::Continue:
                emit_leave(out, indent, LeaveKind::Continue, std::nullopt);
                break;
            case TypedNodeKind::FunctionDef:
                emit_nested_functiondef(out, node, indent);
                break;
            case TypedNodeKind::Delete: {
                // `del <target>[, <target>...]` (plan-properties.md Phase E).
                // children = one typed target per `del` target, in source
                // order, each preserving its own kind. Attribute targets are
                // property-deleter calls `base->__natpy_del_<attr>();` (Phase C
                // already diagnosed a property with no deleter at type-check
                // time, so the accessor always exists); Name and other shapes
                // are no-ops (a Name's local was already removed by the
                // checker).
                for (const TypedNode& t : node.children) {
                    if (t.kind == TypedNodeKind::Attribute && t.ast != nullptr && !t.children.empty()) {
                        std::string attr = t.ast->string_field("attr").value_or("");
                        bool base_is_value = t.children[0].type.has_value() &&
                                             t.children[0].type->category == TypeCategory::Value;
                        const ClassInterface* ci = t.children[0].type.has_value() && !base_is_value
                                                       ? find_class_interface(t.children[0].type->id, ctx_)
                                                       : nullptr;
                        std::vector<std::string> visited;
                        if (ci != nullptr && find_property_in_class_or_bases(*ci, attr, visited)) {
                            std::string base = emit_receiver_expr(t.children[0]);
                            out << ind(indent) << base << "->__natpy_del_" << attr << "();\n";
                        }
                    } else if (t.kind == TypedNodeKind::Name && t.ast != nullptr && t.type.has_value() &&
                               t.type->is_generator) {
                        // A raw generator local (control-flow.md §3a): `del g` drops the last reference, so the
                        // generator closes here, as in CPython, not at the end of the C++ scope. Move-assigning an
                        // empty handle closes the current one (a moved-from handle is already empty: a no-op).
                        std::string name = resolved_name(t.ast->string_field("id").value_or(""));
                        out << ind(indent) << name << " = std::remove_reference_t<decltype(" << name << ")>{};\n";
                    } else if (t.kind == TypedNodeKind::Name && t.ast != nullptr) {
                        // The local lets go of its object now, not at the end of the C++ block.
                        const std::string name = t.ast->string_field("id").value_or("");
                        if (is_declared(name) && !is_borrowed(name) && !released_quietly(t.type)) {
                            out << ind(indent) << "NatPy::rt::natpy_release(" << resolved_name(name) << ");\n";
                        }
                    } else if (t.kind == TypedNodeKind::Subscript && t.ast != nullptr &&
                               t.annotations.resolved_dunder.has_value() &&
                               *t.annotations.resolved_dunder == "__delitem__" && t.children.size() >= 2 &&
                               t.children[0].type.has_value() &&
                               is_builtin_list_type(t.children[0].type->id)) {
                        // `del base[i]` / `del base[a:b]` on a `list[T]`: the native `delitem(int64_t)` /
                        // `delitem(Slice)` overloads, mirroring emit_subscript_assign's native
                        // `setitem` fast path -- list's own `__delitem__` dunder is itself
                        // implemented in terms of this statement.
                        std::string base = emit_receiver_expr(t.children[0]);
                        std::string key = t.children[1].kind == TypedNodeKind::SliceExpr
                                              ? emit_slice_literal(t.children[1])
                                              : emit_native_index_key(t.children[1]);
                        out << ind(indent) << base << "->delitem(" << key << ");\n";
                    } else if (t.kind == TypedNodeKind::Subscript && t.annotations.resolved_dunder.has_value() &&
                               *t.annotations.resolved_dunder == "__delitem__" && t.children.size() >= 2) {
                        // `del base[key]` -> `base->__delitem__(key)`
                        // (dunder-methods.md §7). checker.cpp only sets
                        // this annotation when the base's class actually
                        // declares `__delitem__` -- a user class, or a
                        // builtin container that has one (`list`/`dict`).
                        // A builtin container without one (`set`/`str`/
                        // `range`/...) leaves the annotation unset and
                        // `del` on it stays the no-op default below.
                        bool base_is_value = t.children[0].type.has_value() &&
                                             t.children[0].type->category == TypeCategory::Value;
                        std::string base = emit_receiver_expr(t.children[0]);
                        std::string key = copy_unstable_dunder_arg(emit_dict_key(t.children[1]), t.children[1], t,
                                                                   t.children[0].type, "__delitem__", 0);
                        out << ind(indent) << base << (base_is_value ? "." : "->") << "__delitem__(" << key << ");\n";
                    }
                }
                break;
            }
            case TypedNodeKind::EmitCpp: {
                // __emit_cpp__("raw text") (docs/04-compiler-internals/
                // cpp-glue.md): emit the string constant verbatim, bypassing
                // normal expression codegen entirely. sema/checker.cpp
                // already validated the shape (Expr(Call(Name('__emit_cpp__'),
                // [Constant(str)]))) -- node.ast points at the Expr node.
                std::string raw;
                if (node.ast != nullptr) {
                    const AstNode* call = node.ast->child("value");
                    if (call != nullptr) {
                        const std::vector<AstValue>& args = call->list("args");
                        if (!args.empty() && args[0].is_node()) {
                            raw = args[0].as_node().string_field("value").value_or("");
                        }
                    }
                }
                out << ind(indent) << marked_glue(raw) << "\n";
                break;
            }
            case TypedNodeKind::Pass:
            default:
                break;
        }
    }

    // Declares (or, for an already-known local, plain-assigns) a Name
    // target. `container_ctor_hint` is non-null when the value is a bare/
    // explicit-generic list()/dict() call, in which case the declared type
    // is `auto` (see is_container_ctor_call's comment: sidesteps the
    // TypeId-based path's nested-nullability blind spot entirely, since the
    // constructed value's own type is exactly right).
    void declare_or_assign_name(std::ostream& out, int indent, const std::string& name,
                                 const std::optional<ResolvedType>& target_type,
                                 const std::optional<ResolvedType>& value_type, bool is_container_ctor,
                                 const std::string& value_text) {
        if (is_declared(name)) {
            const std::string text = is_python_float_or_int(target_type) ? into_number("double", value_text) : value_text;
            out << ind(indent) << resolved_name(name) << " = " << text << ";\n";
            return;
        }
        mark_declared(name);
        std::string cpp_type;
        if (is_container_ctor) {
            cpp_type = "auto";
        } else if (target_type.has_value()) {
            cpp_type = cpp_storage_type(*target_type, own_.dotted_name, &ctx_);
        } else if (value_type.has_value()) {
            cpp_type = cpp_storage_type(*value_type, own_.dotted_name, &ctx_);
        } else {
            cpp_type = "auto";
        }
        emit_local_declaration(out, indent, cpp_type, cpp_safe_identifier(name), value_text);
    }

    void emit_local_declaration(std::ostream& out, int indent, const std::string& cpp_type, const std::string& id,
                                const std::string& value_text) {
        out << ind(indent) << (spells_type(value_text, cpp_type) ? "auto" : cpp_type) << " " << id << " = "
            << into_number(cpp_type, value_text) << ";\n";
    }

    // Whether `value_text` is a construction that names the type it gives, `cpp_type`: `natpy_make_init<C>(...)` a `Ref<C>`.
    static bool spells_type(const std::string& value_text, const std::string& cpp_type) {
        static const std::string kHandle = "NatPy::rt::Ref";
        if (!cpp_type.starts_with(kHandle + "<") || !value_text.ends_with(")")) return false;
        const std::string made = cpp_type.substr(kHandle.size()) + "(";
        for (const char* maker : {"NatPy::rt::natpy_make_init", "NatPy::rt::natpy_make_ref", "NatPy::rt::natpy_display"}) {
            const std::string open = maker + made;
            if (!value_text.starts_with(open)) continue;
            const std::string code = natpy::codegen::blank_comments_and_literals(value_text);
            int depth = 0;
            for (size_t i = open.size() - 1; i < code.size(); ++i) {
                if (code[i] == '(') ++depth;
                if (code[i] == ')' && --depth == 0) return i + 1 == code.size();
            }
        }
        return false;
    }

    // `value_text`, stored where the C++ type is `cpp_type`: a literal needs no width of its own in a number.
    static std::string into_number(const std::string& cpp_type, const std::string& value_text) {
        return cpp_type == "int64_t" || cpp_type == "double" || cpp_type == "bool"
                   ? strip_one_paren_if_full(plain_int_literal(value_text))
                   : value_text;
    }

    // Declares `name` with no initializer, ahead of its first assignment (a planned declaration, a walrus target, a
    // bare `x: T` the plan doesn't track). A C++ type with no usable default state is held as deferred storage
    // instead (Scope::deferred): `Ref<T>` as `NullableRef<T>`, any type not known to be default-constructible as
    // `std::optional<T>` -- a tuple of references, a `@value_type` class, a type parameter.
    void declare_unassigned_local(std::ostream& out, int indent, const std::string& name, const std::string& cpp_type) {
        mark_declared(name);
        std::string id = cpp_safe_identifier(name);
        if (cpp_type.rfind("NatPy::rt::Ref<", 0) == 0 && cpp_type.back() == '>') {
            out << ind(indent) << "NatPy::rt::NullableRef<" << cpp_type.substr(15, cpp_type.size() - 16) << "> " << id
                << ";\n";
            mark_deferred(name, DeferredStorage::NullableRef);
            return;
        }
        static const std::set<std::string> kScalars = {"int64_t", "double", "bool", "uint8_t"};
        bool default_constructible = kScalars.count(cpp_type) != 0;
        for (const char* prefix : {"NatPy::rt::NullableRef<", "NatPy::rt::Nullable<", "std::optional<", "NatPy::rt::Function<"}) {
            if (cpp_type.rfind(prefix, 0) == 0) default_constructible = true;
        }
        if (default_constructible) {
            out << ind(indent) << cpp_type << " " << id << "{};\n";
            return;
        }
        out << ind(indent) << "std::optional<" << cpp_type << "> " << id << ";\n";
        mark_deferred(name, DeferredStorage::Optional);
    }

    // Starts emitting one function/method/constructor body: plans its locals' declarations (local_decl_plan.h, its
    // nested defs included) and resets the per-body walrus bookkeeping.
    void begin_function_body(const TypedNode& body_block) {
        natpy::codegen::plan_local_declarations(body_block, local_decl_plan_);
        walrus_assignment_names_.clear();
        walrus_prebound_names_.clear();
        walrus_hold_nodes_.clear();
    }

    // Declares the slot a `return` crossing a `finally` parks its value in (emit_leave); `ret_cpp` empty = void.
    void begin_return_slot(std::ostream& out, int indent, const TypedNode& body_block, const std::string& ret_cpp) {
        emit_nested_default_holders(out, indent, body_block);
        finally_stack_.clear();
        raise_contexts_.clear();
        has_return_slot_ = false;
        if (current_function_is_generator_ || ret_cpp.empty() || ret_cpp == "void" || ret_cpp == "auto") return;
        if (!return_crosses_finally(body_block, false)) return;
        has_return_slot_ = true;
        out << ind(indent) << "NatPy::rt::ReturnSlot<" << ret_cpp << "> __natpy_ret;\n";
    }

    // Whether any `return` of this function body (nested scopes excluded) leaves through a `try ... finally`.
    static bool return_crosses_finally(const TypedNode& n, bool in_protected) {
        switch (n.kind) {
            case TypedNodeKind::FunctionDef:
            case TypedNodeKind::ClassDef:
                return false;
            case TypedNodeKind::Return:
                return in_protected;
            case TypedNodeKind::Try: {
                bool has_finally = n.ast != nullptr && !n.ast->list("finalbody").empty();
                for (size_t i = 0; i < n.children.size(); ++i) {
                    bool is_finally_block = has_finally && i + 1 == n.children.size();
                    if (return_crosses_finally(n.children[i], in_protected || (has_finally && !is_finally_block))) return true;
                }
                return false;
            }
            default:
                for (const TypedNode& c : n.children) {
                    if (return_crosses_finally(c, in_protected)) return true;
                }
                return false;
        }
    }

    // Emits local_decl_plan.h's declarations planned right before statement `index` of `block` -- skipping a local
    // some enclosing declaration already covers (an earlier, independent use of the same name, or a parameter).
    void emit_planned_decls(std::ostream& out, const TypedNode& block, size_t index, int indent) {
        auto bit = local_decl_plan_.before_stmt.find(&block);
        if (bit == local_decl_plan_.before_stmt.end()) return;
        auto sit = bit->second.find(index);
        if (sit == bit->second.end()) return;
        for (const natpy::codegen::PlannedLocalDecl& d : sit->second) {
            if (is_declared(d.name)) continue;
            std::string cpp_type;
            if (d.type.has_value() && !mentions_inactive_type_param(d.type->id) && !d.type->is_generator) {
                cpp_type = cpp_storage_type(*d.type, own_.dotted_name, &ctx_);
            }
            if (cpp_type.empty() || cpp_type == "auto") continue;
            declare_unassigned_local(out, indent, d.name, cpp_type);
        }
    }

    // Whether `id` names (anywhere inside it) a type parameter that isn't one of the definition being emitted --
    // a generic callee's own unsubstituted `T`, which has no spelling here (emit_for's `auto` fallback).
    bool mentions_inactive_type_param(const TypeId& id) {
        if (id.is_type_param && ctx_.active_type_params.count(id.name) == 0) return true;
        for (const TypeId& a : id.args) {
            if (mentions_inactive_type_param(a)) return true;
        }
        return false;
    }

    void emit_ann_assign(std::ostream& out, const TypedNode& node, int indent) {
        const AstNode* target_ast = node.ast != nullptr ? node.ast->child("target") : nullptr;
        const AstNode* written_annotation = node.ast != nullptr ? node.ast->child("annotation") : nullptr;
        if (target_ast == nullptr || node.children.empty()) return;
        const natpy::frontend::FinalAnnotation final_kind = natpy::frontend::final_annotation_kind(written_annotation);
        const std::optional<ResolvedType>& declared = node.annotations.declared_type;
        const std::string cpp_type =
            declared.has_value() ? cpp_storage_type(*declared, own_.dotted_name, &ctx_) : std::string("auto");

        // children[0] is always the target; children[1] (if present) is the value.
        const bool has_value = node.children.size() > 1;
        std::string value_text;
        if (has_value) {
            // A `None` literal assigned into a nullable *value*-typed slot
            // (`x: int | None = None`, including through a `type` alias of
            // one) needs `std::nullopt`, not `nullptr` -- emit_constant's
            // default None spelling assumes a reference-type NatPy::rt::Ref<T> target.
            // (Call-site None binding goes through a separate path, see
            // render_bound_args.)
            if (is_none_literal(*node.children[1].ast) && declared.has_value() &&
                (declared->is_type_param || is_optional_storage(*declared))) {
                value_text = none_literal_for(*declared);
            } else {
                const TypedNode& value = node.children[1];
                const bool declares = declares_a_local(*target_ast);
                if (declares && declared.has_value() && final_kind == natpy::frontend::FinalAnnotation::None) {
                    build_as(value, target_ast->string_field("id").value_or(""), cpp_type);
                }
                value_text = lead(out, indent, value, Lifetime::Quiet, [&] { return emit_stored_value_expr(value); });
                if (built_into_target(value)) {
                    mark_declared(target_ast->string_field("id").value_or(""));
                    return;
                }
                // An Attribute target converts in emit_assign_to_attribute.
                if (target_ast->kind() == "Name") {
                    value_text = generator_into_slot(value_text, node.children[1], node.children[0].type);
                }
            }
        }

        if (target_ast->kind() == "Name") {
            std::string name = target_ast->string_field("id").value_or("");
            if (!has_value) {
                // A bare `x: T` binds nothing at runtime: where the local's C++ declaration goes is
                // local_decl_plan.h's decision (its first binding, or a planned declaration), not this
                // statement's. Declared here only for a local the plan doesn't track.
                if (local_decl_plan_.subsumed_bare_annotations.count(node.ast) == 0 && !is_declared(name)) {
                    declare_unassigned_local(out, indent, name, cpp_type);
                }
                return;
            }
            if (is_declared(name)) {
                out << ind(indent) << resolved_name(name) << " = " << value_text << ";\n";
            } else {
                mark_declared(name);
                const char* const_prefix = final_kind != natpy::frontend::FinalAnnotation::None ? "const " : "";
                // A fresh `x: Base | None = Derived()` copy-initializes the
                // new NullableRef<Base> local; the strict-subclass value needs
                // an explicit Ref<Base>(...) upcast (the already-declared
                // branch above goes through operator=, a single conversion, so
                // it is left untouched).
                std::string init_text = upcast_ref_into_nullable(value_text, node.children[1].type, cpp_type,
                                                                 already_at_slot_type(node.children[1]));
                if (*const_prefix == '\0') {
                    emit_local_declaration(out, indent, cpp_type, cpp_safe_identifier(name), init_text);
                } else {
                    out << ind(indent) << const_prefix << cpp_type << " " << cpp_safe_identifier(name) << " = " << init_text
                        << ";\n";
                }
            }
            return;
        }
        if (!has_value) return;
        if (target_ast->kind() == "Attribute") {
            emit_assign_to_attribute(out, *target_ast, node.children[0], value_text, indent, &node.children[1]);
        } else if (target_ast->kind() == "Subscript") {
            emit_subscript_assign(out, *target_ast, node.children[0], value_text, indent, &node.children[1]);
        }
    }

    // The raw `T*` shadow a deferred-ownership local holds while its loop runs.
    static std::string deferred_shadow_name(const std::string& x) { return cpp_safe_identifier(x) + "__natpy_borrow"; }

    // The stdlib's own `array.array` (a project's `array.py` is any other class): from the stdlib bundle, or in the
    // stdlib's own build, whose classes carry trusted glue.
    bool stdlib_array_type(const TypeId& id) const {
        if (id.module != "array" || id.name != "array") return false;
        auto mit = all_.find("array");
        if (mit == all_.end()) return false;
        if (mit->second.from_stdlib) return true;
        auto cit = mit->second.classes.find("array");
        return cit != mit->second.classes.end() && cit->second.trusted_glue;
    }

    // A display of numbers (`[a, b, c]`, no unpacking) whose element type is `int`, `float` or `bool`.
    static bool number_display(const TypedNode& n) {
        if (n.kind != TypedNodeKind::ListExpr || n.ast == nullptr || !n.type.has_value() || n.type->id.args.size() != 1 ||
            !(n.type->id.args[0].module.empty() || n.type->id.args[0].module == "builtins")) {
            return false;
        }
        const std::string& e = n.type->id.args[0].name;
        if (e != "int" && e != "float" && e != "bool") return false;
        for (const AstValue& v : n.ast->list("elts")) {
            if (!v.is_node() || v.as_node().kind() == "Starred") return false;
        }
        return n.children.size() == n.ast->list("elts").size();
    }

    // `xs.extend([a, b, c])` (a statement) on a `list` or stdlib `array` of numbers: the elements are evaluated in
    // order, then appended one by one -- what `extend` does with the list it would have been given, without the
    // list (refcount-elision.md, "Allocations").
    bool emit_extend_display(std::ostream& out, const TypedNode& call, int indent) {
        const natpy::ir::TypedAnnotations& a = call.annotations;
        if (call.kind != TypedNodeKind::Call || !a.callee.has_value() || !a.call_binding.has_value() ||
            !a.call_binding->has_receiver || call.children.size() != 2 || !number_display(call.children[1]) ||
            !call.children[0].type.has_value() || call.children[0].type->nullable) {
            return false;
        }
        const TypeId& rt = call.children[0].type->id;
        const std::string& key = a.callee->key;
        const bool list = is_builtin_list_type(rt) && key.size() > 13 &&
                          key.compare(key.size() - 13, 13, "::list.extend") == 0;
        const bool arr = stdlib_array_type(rt) && a.callee->key == "array::array.extend";
        if (!list && !arr) return false;
        const TypedNode& display = call.children[1];
        // A walrus among the elements could rebind the receiver, which Python evaluated before them.
        std::set<std::string> walrus;
        add_walrus_targets(display, walrus);
        if (!walrus.empty()) return false;
        out << ind(indent) << "{\n";
        const std::string r = fresh_temp_name("__natpy_xr");
        out << ind(indent + 1) << "auto&& " << r << " = " << emit_expr(call.children[0]) << ";\n";
        std::vector<std::string> names;
        for (const TypedNode& e : display.children) {
            names.push_back(fresh_temp_name("__natpy_xe"));
            out << ind(indent + 1) << "const auto " << names.back() << " = " << emit_literal_element(e, "") << ";\n";
        }
        for (const std::string& n : names) out << ind(indent + 1) << r << "->append(" << n << ");\n";
        out << ind(indent) << "}\n";
        return true;
    }

    // `dst[a:b] = src[c:d]` between two lists of numbers or value types, two arrays of one element type, or a
    // bytearray and a byte sequence, every operand a read: when both slices are unstepped and of one length the
    // elements move in place (natpy_copy_slice, no slice object); otherwise the ordinary store runs.
    bool emit_slice_copy(std::ostream& out, const TypedNode& node, int indent) {
        if (node.children.size() != 2 || node.ast == nullptr || node.ast->list("targets").size() != 1) return false;
        const TypedNode& dst = node.children[0];
        const TypedNode& src = node.children[1];
        if (dst.kind != TypedNodeKind::Subscript || src.kind != TypedNodeKind::Subscript || dst.children.size() != 2 ||
            src.children.size() != 2 || dst.children[1].kind != TypedNodeKind::SliceExpr ||
            src.children[1].kind != TypedNodeKind::SliceExpr || !dst.children[0].type.has_value() ||
            !src.children[0].type.has_value() || dst.children[0].type->nullable || src.children[0].type->nullable) {
            return false;
        }
        const TypeId& dt = dst.children[0].type->id;
        const TypeId& st = src.children[0].type->id;
        auto value_elem = [&](const TypeId& e) {
            // Not `bool`: `list[bool]` storage is a `std::vector<bool>` under --no-gc, with no contiguous elements.
            if ((e.module.empty() || e.module == "builtins") && (e.name == "int" || e.name == "float")) return true;
            const ClassInterface* ci = find_class_interface(e, ctx_);
            return ci != nullptr && ci->is_value_type && ci->enum_kind == natpy::sema::EnumKind::None;
        };
        const bool lists = is_builtin_list_type(dt) && is_builtin_list_type(st) && dt.args.size() == 1 &&
                           st.args.size() == 1 && dt.args[0] == st.args[0] && value_elem(dt.args[0]);
        const bool arrays = stdlib_array_type(dt) && stdlib_array_type(st) && dt.args == st.args;
        const bool bytes = is_builtins_module(dt.module) && dt.name == "bytearray" && is_builtins_module(st.module) &&
                           (st.name == "bytes" || st.name == "bytearray");
        if (!lists && !arrays && !bytes) return false;
        const std::set<std::string> none;
        for (const TypedNode* part : {&dst.children[0], &src.children[0], &dst.children[1], &src.children[1]}) {
            if (evaluation_order().effect(*part, none) == EvalEffect::Effectful) return false;
        }
        out << ind(indent) << "if (!(" << emit_expr(dst.children[0]) << ")->natpy_copy_slice("
            << emit_slice_literal(dst.children[1]) << ", std::addressof(*(" << emit_expr(src.children[0]) << ")), "
            << emit_slice_literal(src.children[1]) << ")) {\n";
        push_scope();
        emit_assign_general(out, node, indent + 1);
        pop_scope();
        out << ind(indent) << "}\n";
        return true;
    }

    void emit_assign(std::ostream& out, const TypedNode& node, int indent) {
        if (emit_slice_copy(out, node, indent) || emit_parallel_declarations(out, node, indent)) return;
        emit_assign_general(out, node, indent);
    }

    // `a, b = x, y` that declares every name on the left: one declaration each.
    bool emit_parallel_declarations(std::ostream& out, const TypedNode& node, int indent) {
        if (node.ast == nullptr || node.children.size() != 2 || node.ast->list("targets").size() != 1 ||
            node.annotations.deferred_borrow_store || node.annotations.assign_value_first) {
            return false;
        }
        const TypedNode& target = node.children[0];
        const TypedNode& value = node.children[1];
        if (target.kind != TypedNodeKind::TupleExpr || value.kind != TypedNodeKind::TupleExpr || display_has_unpack(value) ||
            target.children.size() != value.children.size() || !value.annotations.conversions.empty()) {
            return false;
        }
        std::set<std::string> names;
        for (size_t i = 0; i < target.children.size(); ++i) {
            const TypedNode& t = target.children[i];
            const TypedNode& v = value.children[i];
            const std::string name = t.kind == TypedNodeKind::Name && t.ast != nullptr ? t.ast->string_field("id").value_or("") : "";
            const bool plain = v.type.has_value() && t.type.has_value() && v.type->id == t.type->id && !v.type->nullable &&
                               !t.type->nullable && !v.type->is_generator && !v.type->is_none_marker &&
                               v.kind != TypedNodeKind::Lambda && v.annotations.conversions.empty();
            if (name.empty() || !plain || is_declared(name) || own_.variables.count(name) != 0 || !names.insert(name).second ||
                t.annotations.discarded_target || t.annotations.storage == TypedAnnotations::Storage::Borrow) {
                return false;
            }
        }
        for (size_t i = 0; i < target.children.size(); ++i) {
            const TypedNode& v = value.children[i];
            const std::string text = lead(out, indent, v, Lifetime::Block, [&] { return emit_stored_value_expr(v); });
            declare_or_assign_name(out, indent, target.children[i].ast->string_field("id").value_or(""), target.children[i].type,
                                   v.type, /*is_container_ctor=*/false, text);
        }
        return true;
    }

    void emit_assign_general(std::ostream& out, const TypedNode& node, int indent) {
        if (node.children.empty() || node.ast == nullptr) return;
        // `X = <loop cursor>` with X's ownership deferred to the loop's end: write the raw shadow.
        if (node.annotations.deferred_borrow_store) {
            const AstNode* tgt = &node.ast->list("targets")[0].as_node();
            out << ind(indent) << deferred_shadow_name(tgt->string_field("id").value_or("")) << " = "
                << cpp_safe_identifier(node.ast->child("value")->string_field("id").value_or("")) << ";\n";
            return;
        }
        const std::vector<AstValue>& targets_ast = node.ast->list("targets");
        size_t n_targets = targets_ast.size();
        bool has_value = node.ast->child("value") != nullptr;
        const TypedNode* value_node = has_value && node.children.size() > n_targets ? &node.children.back() : nullptr;
        std::string value_text;
        bool value_in_local = false;  // the value is in a local that only this statement reads
        bool value_block = false;  // the statement is in a block of its own, for the locals its value needs
        if (value_node != nullptr) {
            const bool one_name = n_targets == 1 && targets_ast[0].is_node() && targets_ast[0].as_node().kind() == "Name";
            const std::string name = one_name ? targets_ast[0].as_node().string_field("id").value_or("") : "";
            const bool declares = std::any_of(targets_ast.begin(), targets_ast.end(), [&](const AstValue& t) {
                return t.is_node() && declares_a_local(t.as_node());
            });
            if (one_name && declares && node.children[0].type.has_value()) {
                build_as(*value_node, name, cpp_storage_type(*node.children[0].type, own_.dotted_name, &ctx_));
            }
            Led value = led(*value_node, declares ? Lifetime::Quiet : Lifetime::Block,
                            [&] { return emit_stored_value_expr(*value_node); });
            value_block = value.prelude.holds;
            if (value_block) out << ind(indent++) << "{\n";
            write_prelude(out, value.prelude, indent);
            restate_line(out, value.prelude);
            value_text = std::move(value.text);
            if (built_into_target(*value_node)) {
                mark_declared(name);
                return;
            }
            value_in_local = !value.prelude.result.empty();
            if (value_block && value_in_local) value_text = "std::move(" + value_text + ")";
            if (one_name) value_text = generator_into_slot(value_text, *value_node, node.children[0].type);
        }
        bool container_ctor = value_node != nullptr && value_node->ast != nullptr && value_node->ast->kind() == "Call" &&
                               is_container_ctor_call(*value_node->ast);

        // A `None` literal assigned into a nullable *optional-storage* slot
        // (`self.gauss_next = None` where `gauss_next: float | None`, a bare
        // `x = None` where `x: T | None` was declared earlier, or
        // `d[key] = None` where dict[K, V]'s V is `Callable[...] | None`)
        // needs `std::nullopt`, not `nullptr` -- mirrors emit_ann_assign's and
        // the `return`-statement case's identical special-case; emit_constant
        // itself is context-blind and always renders a bare `None` literal as
        // `nullptr`, which does not compile against `std::optional<T>`
        // storage. `is_optional_storage` (not a bare `category ==
        // TypeCategory::Value` check) so this agrees with `Callable`/`tuple`'s
        // own std::optional-despite-Reference-category carve-out (see that
        // function's doc comment) -- without it, `d[key] = None` for a
        // `dict[K, Callable[...] | None]` silently stored an ENGAGED
        // `std::optional<std::function<...>>` wrapping an empty function
        // (`std::function`'s own `nullptr` constructor), not a disengaged
        // `std::nullopt`, so the stored "None" read back as a present,
        // non-None-looking callable instead of comparing/printing as None.
        // Decided per-target (not once for the whole `value_text` above)
        // since a chained assignment (`a = b = None`) could in principle mix
        // an optional-storage and a reference-typed target.
        bool value_is_none_literal = value_node != nullptr && value_node->ast != nullptr && is_none_literal(*value_node->ast);
        // `a = b = value` evaluates `value` once and binds the same object to every target, left to right. The
        // value text is not repeatable (a constructor call would build two objects, a `std::move(x)` at the last
        // use would leave the second target empty), so it is evaluated into a local the targets copy, the last
        // one taking it by move. A constant needs no local.
        // `x[k] = v` / `x.prop = v` whose value may store into `x`'s chain (S5.8, store-effects.md): Python evaluates
        // `v` before the target, while the call the target lowers to would evaluate `x` first -- the same local.
        std::string chain_value;
        const bool chained = n_targets > 1 && value_node != nullptr && value_node->kind != TypedNodeKind::Constant;
        // The local ends with the statement, which is then the value's last owner no longer than Python's is.
        const bool chain_block = chained && std::none_of(node.children.begin(), node.children.begin() + n_targets,
                                                        [&](const TypedNode& t) { return declares_name(t); });
        if (chain_block) out << ind(indent++) << "{\n";
        if (chained) {
            chain_value = fresh_temp_name("__chain_value");
            out << ind(indent) << "auto " << chain_value << " = " << value_text << ";\n";
            value_text = chain_value;
            value_in_local = true;
        }
        // `obj[key] = value` / `obj.attr = value` evaluates `value` first, then `obj` and `key` (control-flow.md §5,
        // "Evaluation order"); a setter or `setitem` call would evaluate them first. When that is observable, the
        // value is evaluated into a local ahead of the store, in a block of its own.
        bool value_first_block = false;
        if (n_targets == 1 && chain_value.empty() && value_node != nullptr && targets_ast[0].is_node() &&
            (targets_ast[0].as_node().kind() == "Subscript" || targets_ast[0].as_node().kind() == "Attribute") &&
            !node.children.empty()) {
            std::set<std::string> rebound;
            add_walrus_targets(*value_node, rebound);
            bool target_reads = false;
            for (const TypedNode& c : node.children[0].children) {
                add_walrus_targets(c, rebound);
            }
            for (const TypedNode& c : node.children[0].children) {
                if (evaluation_order().effect(c, rebound) != EvalEffect::Inert) target_reads = true;
            }
            const bool value_first = node.annotations.assign_value_first && value_node->kind != TypedNodeKind::Constant;
            if (value_first || (target_reads && evaluation_order().effect(*value_node, rebound) == EvalEffect::Effectful)) {
                std::string local = fresh_temp_name("__store_value");
                out << ind(indent) << "{\n";
                ++indent;
                // By value: a reference could bind to a member of a temporary (`make().field`) and dangle.
                out << ind(indent) << "auto " << local << " = " << value_text << ";\n";
                value_text = "std::move(" + local + ")";
                value_first_block = true;
                value_in_local = true;
            }
        }
        for (size_t i = 0; i < n_targets && i < node.children.size(); ++i) {
            if (!targets_ast[i].is_node()) continue;
            const AstNode& target_ast = targets_ast[i].as_node();
            const TypedNode& target_typed = node.children[i];
            std::string target_value_text =
                (value_is_none_literal && target_typed.type.has_value() &&
                 (target_typed.type->is_type_param || is_optional_storage(*target_typed.type)))
                    ? none_literal_for(*target_typed.type)
                    : value_text;
            const bool takes_chain = !chain_value.empty() && i + 1 == n_targets &&
                                     target_typed.annotations.storage != TypedAnnotations::Storage::Borrow;
            if (takes_chain) {
                target_value_text = "std::move(" + chain_value + ")";
            }
            if (!target_typed.annotations.chained.empty() && value_node != nullptr) {
                target_value_text = apply_steps(target_typed.annotations.chained, value_node, value_node->type, target_value_text,
                                                /*place=*/!chain_value.empty() && !takes_chain);
            }
            if (target_ast.kind() == "Name") {
                std::string name = target_ast.string_field("id").value_or("");
                // Refcount elision (S5.5, Phase 3): a cursor -- a fresh local
                // that only borrows a parameter through `->`. Emit a bare
                // `T*` alias; no handle, no retain, no release.
                if (target_typed.annotations.storage == TypedAnnotations::Storage::Borrow && is_borrowed(name)) {
                    out << ind(indent) << resolved_name(name) << " = " << target_value_text << ".get();\n";
                    continue;
                }
                const std::optional<ResolvedType>& borrow_type =
                    target_typed.type.has_value() ? target_typed.type
                    : (value_node != nullptr ? value_node->type : std::nullopt);
                if (target_typed.annotations.storage == TypedAnnotations::Storage::Borrow &&
                    !is_declared(name) && borrow_type.has_value()) {
                    mark_declared(name);
                    mark_borrowed(name);
                    std::string pointee =
                        bare_reference_inner_type(*borrow_type, own_.dotted_name, &ctx_);
                    // The source is a bare parameter; `this` is already a
                    // `T*`, every other Ref<T> parameter yields one via
                    // operator->.
                    std::string ptr = (value_node != nullptr && is_bare_self_or_cls_name(*value_node))
                                          ? "this"
                                          : target_value_text + ".get()";
                    out << ind(indent) << pointee << "* " << cpp_safe_identifier(name) << " = " << ptr
                        << ";\n";
                    continue;
                }
                declare_or_assign_name(out, indent, name, target_typed.type,
                                        value_node != nullptr ? value_node->type : std::nullopt, container_ctor,
                                        target_value_text);
            } else if (target_ast.kind() == "Attribute") {
                emit_assign_to_attribute(out, target_ast, target_typed, target_value_text, indent, value_node);
            } else if (target_ast.kind() == "Subscript") {
                emit_subscript_assign(out, target_ast, target_typed, target_value_text, indent, value_node, value_in_local);
            } else if (target_ast.kind() == "Tuple" || target_ast.kind() == "List") {
                emit_unpack(out, indent, target_ast, target_typed, target_value_text, /*fresh_names=*/false,
                            value_node != nullptr && !value_in_local && is_variable(*value_node) ? BoundFrom::Variable
                                                                                                : BoundFrom::Value);
            }
        }
        if (value_first_block || chain_block) out << ind(--indent) << "}\n";
        if (value_block) out << ind(--indent) << "}\n";
    }

    // Whether binding `target` (a name, or a tuple/list of targets) declares a C++ local.
    bool declares_a_local(const AstNode& target) {
        if (target.kind() == "Name") return !is_declared(target.string_field("id").value_or(""));
        if (target.kind() == "Starred") return target.child("value") != nullptr && declares_a_local(*target.child("value"));
        if (target.kind() != "Tuple" && target.kind() != "List") return false;
        const std::vector<AstValue>& elts = target.list("elts");
        return std::any_of(elts.begin(), elts.end(),
                           [&](const AstValue& e) { return e.is_node() && declares_a_local(e.as_node()); });
    }

    // Lets a container built in statements that is all of a declaration's value be the declared local itself, unless it
    // reads another variable of that name.
    void build_as(const TypedNode& value, const std::string& name, const std::string& cpp_type) {
        static const std::set<TypedNodeKind> kFilled = {
            TypedNodeKind::ListComp, TypedNodeKind::SetComp, TypedNodeKind::DictComp, TypedNodeKind::ListExpr,
            TypedNodeKind::SetExpr,  TypedNodeKind::DictExpr, TypedNodeKind::Call};
        if (kFilled.count(value.kind) == 0 || !value.annotations.conversions.empty() || value.annotations.pin_read || value.ast == nullptr ||
            ast_references_name(*value.ast, name)) {
            return;
        }
        built_as_[&value] = BuiltAs{cpp_safe_identifier(name), cpp_type};
    }
    // Whether `value`, just rendered, was built in the local `build_as` named, which its prelude declared; forgets it
    // either way.
    bool built_into_target(const TypedNode& value) {
        auto it = built_as_.find(&value);
        if (it == built_as_.end()) return false;
        const bool used = it->second.used;
        built_as_.erase(it);
        return used;
    }

    // `x = func(*args, **kwargs); return x;` -- the canonical decorator
    // wrapper store-then-return pair (function-decorators.md §6), coalesced
    // by emit_block_stmts when adjacent (so `x` stays in scope in the non-void
    // branch). `R` (the wrapper template's type parameter) instantiates to
    // C++ `void` for a `-> None` decorated function,and void cannot hold the
    // forwarding call's result, so the pair is split on `if constexpr`:
    // the void instantiation just makes the bare call and returns; the non-void
    // instantiation binds the result to the local normally and returns it. (A
    // non-adjacent store is emitted ordinarily, compiling for every non-void
    // R; a void instantiation then fails with a clear C++ diagnostic --
    // matching the spec's deferral of wrapper-body type errors to
    // instantiation, §12.)
    void emit_forwarding_store_and_return(std::ostream& out, int indent, const std::string& name,
                                          const TypedNode& value) {
        ForwardCallNames n = forwarding_call_names(value.ast);
        std::string tp = value.type.has_value() ? cpp_storage_type(*value.type, own_.dotted_name, &ctx_) : "auto";
        std::string call = n.callee + "(" + n.args + ", " + n.kwargs + ")";
        out << ind(indent) << "if constexpr (std::is_void_v<" << tp << ">) {\n";
        out << ind(indent + 1) << call << ";\n";
        emit_leave(out, indent + 1, LeaveKind::Return, std::nullopt);
        out << ind(indent) << "} else {\n";
        out << ind(indent + 1) << tp << " " << cpp_safe_identifier(name) << " = " << call << ";\n";
        emit_leave(out, indent + 1, LeaveKind::Return, cpp_safe_identifier(name));
        out << ind(indent) << "}\n";
        mark_declared(name);
    }

    // A direct `return func(*args, **kwargs)` is valid for every concrete R,
    // including R=void. Keep the forwarding call in the same if-constexpr
    // shape as the store-then-return lowering above.
    void emit_forwarding_return(std::ostream& out, int indent, const TypedNode& value) {
        ForwardCallNames n = forwarding_call_names(value.ast);
        std::string tp = value.type.has_value() ? cpp_storage_type(*value.type, own_.dotted_name, &ctx_) : "auto";
        std::string call = n.callee + "(" + n.args + ", " + n.kwargs + ")";
        out << ind(indent) << "if constexpr (std::is_void_v<" << tp << ">) {\n";
        out << ind(indent + 1) << call << ";\n";
        emit_leave(out, indent + 1, LeaveKind::Return, std::nullopt);
        out << ind(indent) << "} else {\n";
        emit_leave(out, indent + 1, LeaveKind::Return, call);
        out << ind(indent) << "}\n";
    }

    // True iff `stmt` is an Assign of a ForwardingCall to a fresh (not yet
    // declared) single Name target. Used by emit_block_stmts's canonical
    // store-then-return coalescing above.

    bool is_forward_store_to_fresh(const TypedNode& stmt, std::string& x) {
        if (stmt.kind != TypedNodeKind::Assign || stmt.ast == nullptr || stmt.children.size() < 2) return false;
        const std::vector<AstValue>& targets = stmt.ast->list("targets");
        if (targets.size() != 1 || !targets[0].is_node() || targets[0].as_node().kind() != "Name") return false;
        const TypedNode& value = stmt.children.back();
        if (value.kind != TypedNodeKind::ForwardingCall) return false;
        x = targets[0].as_node().string_field("id").value_or("");
        return !x.empty() && !is_declared(x);
    }

    // True iff `stmt` is a `return <Name x>;`.
    bool next_is_return_of(const TypedNode& stmt, const std::string& x) {
        if (stmt.kind != TypedNodeKind::Return || stmt.children.empty()) return false;
        const TypedNode& retval = stmt.children[0];
        if (retval.kind != TypedNodeKind::Name || retval.ast == nullptr) return false;
        return retval.ast->string_field("id").value_or("") == x;
    }


    // Where the value a target is bound to comes from: an expression, a local of the program, the local a loop holds its
    // item in, or a slot of that item.
    enum class BoundFrom : uint8_t { Value, Variable, Item, ItemSlot };

    // Binds `value_text` to an assignment, `for` or comprehension target (control-flow.md §1b,
    // tuple.md §4a), recursing through `Tuple`/`List` targets exactly as checker.cpp's
    // bind_target typed them. A name is declared at its checker-bound type the first time and
    // assigned after that -- Python's `for` and `=` both rebind the enclosing function's own
    // variable -- except a comprehension's names (`fresh_names`), which live in the
    // comprehension's own scope and are always a fresh declaration there, never a write to a
    // same-named outer variable. A name whose type still mentions an unsubstituted type
    // parameter (a slot of a bare generic call's result, e.g. `zip(a, b)`'s `T`) is declared
    // `auto`, deducing the real type from the value instead of naming an undeclared `T`.
    void emit_target_bind(std::ostream& out, int indent, const AstNode& target_ast, const TypedNode& target_typed,
                          const std::string& element_text, bool fresh_names,
                          BoundFrom from = BoundFrom::Value) {
        const std::string& k = target_ast.kind();
        std::string value_text = element_text;
        if (target_typed.annotations.unpacked_from.has_value()) {
            TypedNode element;
            element.type = target_typed.annotations.unpacked_from;
            element.annotations.conversions = target_typed.annotations.conversions;
            value_text = apply_expr_conversions(element, element_text);
        }
        if (target_typed.annotations.unpacked_from.has_value() && target_typed.annotations.unpacked_from->is_none_marker &&
            target_typed.type.has_value() && is_optional_storage(*target_typed.type)) {
            value_text = none_literal_for(*target_typed.type);
        }
        if (k == "Name") {
            if (target_typed.annotations.discarded_target) return;
            std::string name = target_ast.string_field("id").value_or("");
            std::optional<ResolvedType> t = target_typed.type;
            if (t.has_value() && mentions_inactive_type_param(t->id)) t.reset();
            if (!fresh_names) {
                declare_or_assign_name(out, indent, name, t, t, false, value_text);
                return;
            }
            std::string cpp_type = t.has_value() ? cpp_storage_type(*t, own_.dotted_name, &ctx_) : "auto";
            // Nothing assigns a comprehension's own names: a slot of its item is referred to where it is.
            const bool slot = from == BoundFrom::ItemSlot && t.has_value() && cheaper_by_reference(*t);
            out << ind(indent) << (slot ? "const " : "") << cpp_type << (slot ? "& " : " ") << cpp_safe_identifier(name)
                << " = " << value_text << ";\n";
            mark_declared(name);
            return;
        }
        if (k == "Attribute") {
            emit_assign_to_attribute(out, target_ast, target_typed, value_text, indent);
        } else if (k == "Subscript") {
            emit_subscript_assign(out, target_ast, target_typed, value_text, indent);
        } else if (k == "Tuple" || k == "List") {
            emit_unpack(out, indent, target_ast, target_typed, value_text, fresh_names, from);
        }
    }

    // One `Tuple`/`List` unpacking target (tuple.md §4a, checker.cpp's plan_unpack). The value is
    // evaluated exactly once into a named temporary before any element is written -- the swap
    // idiom `a[i], a[j] = a[j], a[i]` must read both old values first, and a side-effecting
    // right-hand side must not run once per element -- then each element target reads its own
    // slot: `std::get<I>` for a fixed tuple, `getitem`/`__getitem__` after CPython's runtime
    // length check for a sequence. A starred element collects the slots the others leave into
    // a fresh list. The temporary is a copy (`auto`, not `auto&&`): an element target may
    // rebind the very variable the value was read from (`xs, n = xs`); where none can, there is none.
    void emit_unpack(std::ostream& out, int indent, const AstNode& target_ast, const TypedNode& target_typed,
                     const std::string& value_text, bool fresh_names, BoundFrom from) {
        if (!target_typed.annotations.unpack.has_value()) return;
        const UnpackPlan& plan = *target_typed.annotations.unpack;
        const std::vector<AstValue>& elts = target_ast.list("elts");
        const size_t n = elts.size();
        const size_t before = plan.star_index.has_value() ? *plan.star_index : n;
        const size_t after = plan.star_index.has_value() ? n - *plan.star_index - 1 : 0;
        // A fixed tuple in a local no target rebinds is read where it is.
        auto binds_another_name = [&](const AstValue& e) {
            return e.is_node() && e.as_node().kind() == "Name" &&
                   cpp_safe_identifier(e.as_node().string_field("id").value_or("")) != value_text;
        };
        const bool in_place = plan.fixed && (from == BoundFrom::Item || from == BoundFrom::Variable) &&
                              std::all_of(elts.begin(), elts.end(), binds_another_name);
        const BoundFrom slots = in_place && from == BoundFrom::Item ? BoundFrom::ItemSlot : BoundFrom::Value;
        const std::string tmp = in_place ? value_text : fresh_temp_name("__unpack");
        if (!in_place) out << ind(indent) << "auto " << tmp << " = " << value_text << ";\n";
        // `list`/`tuple[T, ...]` read their storage directly; any other `Sequence[T]` goes
        // through its own `__len__`/`__getitem__`.
        bool native_seq = !plan.fixed && target_typed.type.has_value() &&
                          (is_builtin_list_type(target_typed.type->id) ||
                           (is_builtins_module(target_typed.type->id.module) &&
                            target_typed.type->id.name == "_VarTuple"));
        std::string len_text = "static_cast<int64_t>(" + tmp + (native_seq ? "->len()" : "->__len__()") + ")";
        std::string get_prefix = tmp + (native_seq ? "->getitem(" : "->__getitem__(");
        if (!plan.fixed) {
            out << ind(indent)
                << (plan.star_index.has_value() ? "NatPy::rt::natpy_check_unpack_min_count("
                                                : "NatPy::rt::natpy_check_unpack_count(")
                << tmp << (native_seq ? "->len()" : "->__len__()") << ", " << (plan.star_index.has_value() ? n - 1 : n)
                << ");\n";
        }
        for (size_t i = 0; i < n && i < target_typed.children.size(); ++i) {
            if (!elts[i].is_node()) continue;
            const AstNode& elt_ast = elts[i].as_node();
            const TypedNode& elt_typed = target_typed.children[i];
            if (plan.star_index.has_value() && i == *plan.star_index) {
                const AstNode* inner = elt_ast.child("value");
                if (inner == nullptr || elt_typed.children.empty() || !plan.star_elem.has_value()) continue;
                std::string elem_t = cpp_storage_type(*plan.star_elem, own_.dotted_name, &ctx_);
                std::string list_t = qualified_generic_class_name("list", ctx_) + "<" + elem_t + ">";
                std::string slot;
                if (plan.fixed) {
                    slot = "NatPy::rt::natpy_tuple_slice_list<" + list_t + ", " + elem_t + ", " + std::to_string(before) +
                           ", " + std::to_string(plan.value_arity - after) + ">(" + tmp + ")";
                } else {
                    slot = "NatPy::rt::natpy_sequence_slice_list<" + list_t + ">(" + std::to_string(before) + ", " +
                           len_text + " - " + std::to_string(after) + ", [&](int64_t __si) { return " + get_prefix +
                           "__si); })";
                }
                emit_target_bind(out, indent, *inner, elt_typed.children[0], slot, fresh_names);
                continue;
            }
            std::string slot;
            if (plan.fixed) {
                size_t idx = i < before ? i : plan.value_arity - (n - i);
                slot = "std::get<" + std::to_string(idx) + ">(" + tmp + ")";
            } else if (i < before) {
                slot = get_prefix + std::to_string(i) + ")";
            } else {
                slot = get_prefix + len_text + " - " + std::to_string(n - i) + ")";
            }
            emit_target_bind(out, indent, elt_ast, elt_typed, slot, fresh_names, slots);
        }
    }

    // `value_text` rendered for a typed slot of type `slot` (an attribute store's setter parameter, a
    // subscript store's element): the `Ref<Derived>` -> `Ref<Base>` upcast an argument gets
    // (maybe_upcast_arg), so a `Base | None` slot needs only C++'s one implicit conversion from there.
    // `value` is the typed value expression, when the store has one.
    // A generator call's value is its raw coroutine handle (control-flow.md §3); stored into a slot that is not
    // itself that handle -- an `Iterator[T]`/`Iterable[T]` local, field, element -- it becomes the `_Generator[T]`
    // wrapper, held as `Ref<_Iterator[T]>` so a single implicit conversion reaches any interface or nullable slot.
    // An `object` slot boxes it in wrap_box instead.
    std::string generator_into_slot(const std::string& value_text, const TypedNode& value,
                                    const std::optional<ResolvedType>& slot) const {
        if (!value.type.has_value() || !value.type->is_generator || value.annotations.conversions.boxes()) {
            return value_text;
        }
        if (slot.has_value() && slot->is_generator) return value_text;
        return generator_as("_Iterator", value_text, is_place(value));
    }

    // A generator call's raw coroutine handle in the `_Generator[T]` that owns it, as a handle to its class `as`.
    std::string generator_as(const char* as, const std::string& text, bool place) const {
        const std::string handle = place ? "std::move(" + text + ")" : text;
        return "NatPy::rt::natpy_generator_as<" + qualified_generic_class_name(as, ctx_) + ", " +
               qualified_generic_class_name("_Generator", ctx_) + ">(" + handle + ")";
    }

    std::string convert_into_slot(const std::string& value_text, const TypedNode* value,
                                  const std::optional<ResolvedType>& slot) const {
        if (value == nullptr || !value->type.has_value() || !slot.has_value()) return value_text;
        if (value->type->is_generator && !value->annotations.conversions.has(ConversionKind::Variance)) {
            return generator_into_slot(value_text, *value, slot);
        }
        if (value->annotations.conversions.has(ConversionKind::Tuple) || value->annotations.conversions.boxes()) {
            return value_text;
        }
        if (value->annotations.conversions.has(ConversionKind::NullableUpcast)) return upcast_into_marked_slot(value_text, *value);
        return maybe_upcast_arg(value_text, *value->type, *slot, already_at_slot_type(*value));
    }

    void emit_assign_to_attribute(std::ostream& out, const AstNode& target_ast, const TypedNode& target_typed,
                                   const std::string& value_text, int indent, const TypedNode* value = nullptr) {
        std::string attr = target_ast.string_field("attr").value_or("");
        // A class variable (classes-inheritance.md §4c): its cell is the lvalue.
        if (!target_typed.annotations.class_attr_cell.empty()) {
            out << ind(indent) << emit_attribute(target_typed) << " = " << value_text << ";\n";
            return;
        }
        std::string base_text = !target_typed.children.empty() ? emit_place(target_typed.children[0]) : std::string();
        // Property setter (`c.age = v`, `self.age = v`, plan-properties.md
        // Phase E): when the base's resolved class declares a property named
        // `attr`, lower the assignment to the setter call
        // `base->__natpy_set_<attr>(<value>)`. `value_text` is rendered exactly
        // as it would be for the plain-field path below, so the setter's `V`
        // parameter (int -> int64_t, str -> NatPy::rt::Ref<str>, ...) receives
        // the matching argument shape.
        if (!target_typed.children.empty() && target_typed.children[0].type.has_value() &&
            target_typed.children[0].type->category != TypeCategory::Value) {
            const TypeId& bid = target_typed.children[0].type->id;
            if (const ClassInterface* ci = find_class_interface(bid, ctx_)) {
                std::vector<std::string> visited;
                if (find_property_in_class_or_bases(*ci, attr, visited)) {
                    std::string arg = convert_into_slot(value_text, value, target_typed.type);
                    if (value != nullptr) {
                        arg = copy_unstable_dunder_arg(arg, *value, *value, target_typed.children[0].type,
                                                       "__natpy_set_" + attr, 0);
                    }
                    const std::string setter = "__natpy_set_" + attr;
                    out << ind(indent) << object_of(target_typed.children[0], base_text) << "->"
                        << covariant_call_name(*ci, setter, setter, ctx_, own_.dotted_name) << "(" << arg << ");\n";
                    return;
                }
            }
        }
        if (const ParamMember member = target_typed.children.empty() ? ParamMember::Field
                                                                     : param_member(target_typed.children[0].type, attr);
            member != ParamMember::Field) {
            const std::string setter = "__natpy_set_" + attr + "(";
            const std::string arg = convert_into_slot(value_text, value, target_typed.type);
            if (member == ParamMember::Property) {
                out << ind(indent) << object_of(target_typed.children[0], base_text) << "->" << setter << arg << ");\n";
            } else {
                out << ind(indent) << "[](const auto& __o, const auto& __v) { if constexpr (requires { __o->" << setter
                    << "__v); }) __o->" << setter << "__v); else __o->" << cpp_safe_identifier(attr) << " = __v; }("
                    << base_text << ", " << arg << ");\n";
            }
            return;
        }
        bool base_is_value = !target_typed.children.empty() && target_typed.children[0].type.has_value() &&
                              target_typed.children[0].type->category == TypeCategory::Value;
        std::string op = (base_text == "this") ? "->" : (base_is_value ? "." : "->");
        // Exception chaining fields (exceptions.md §6): stored in the runtime's `cause`/`context` (emit_attribute).
        if ((attr == "__cause__" || attr == "__context__") && target_typed.type.has_value() &&
            target_typed.type->id.module.empty() && target_typed.type->id.name == "Exception" &&
            target_typed.type->nullable) {
            const std::optional<ResolvedType>& exc_type = target_typed.children[0].type;
            out << ind(indent) << base_text << op << exception_member(exc_type, attr == "__cause__" ? "cause" : "context")
                << " = " << convert_into_slot(value_text, value, target_typed.type) << ";\n";
            // Setting `__cause__` also sets CPython's `__suppress_context__`.
            if (attr == "__cause__") {
                out << ind(indent) << base_text << op << exception_member(exc_type, "suppress_context") << " = true;\n";
            }
            return;
        }
        if (attr == "__suppress_context__") {
            out << ind(indent) << base_text << op << "suppress_context = " << value_text << ";\n";
            return;
        }
        // The emitted C++ field spelling goes through the shared reserved-
        // identifier mangler (a field named `default`/`type`/`errno`/...),
        // symmetrically with the declaration site (emit_header.cpp) and the
        // read site (emit_attribute).
        out << ind(indent) << (op == "->" ? object_of(target_typed.children[0], base_text) : base_text) << op
            << cpp_safe_identifier(attr) << " = "
            << (is_python_float_or_int(target_typed.type) ? into_number("double", value_text)
                : value != nullptr                         ? generator_into_slot(value_text, *value, target_typed.type)
                                                           : value_text)
            << ";\n";
    }

    // `target[key] = value`: CPython evaluates the value first, then the target and the key. The store is one C++
    // call (`base->setitem(key, value)`), whose receiver C++17 sequences first but whose arguments it leaves in
    // the compiler's order (key first with clang, value first with MSVC) -- so a value with side effects is
    // evaluated into a block-scoped temporary ahead of a receiver or key that is not a plain name or literal. `in_local`:
    // the caller already evaluated it into one.
    void emit_subscript_assign(std::ostream& out, const AstNode& target_ast, const TypedNode& target_typed,
                                const std::string& raw_value_text, int indent, const TypedNode* value = nullptr,
                               bool in_local = false) {
        const bool value_has_effects = value != nullptr && !in_local && !is_side_effect_free_leaf(*value);
        bool target_has_effects = false;
        for (const TypedNode& part : target_typed.children) {
            if (!is_side_effect_free_leaf(part)) target_has_effects = true;
        }
        if (!value_has_effects || !target_has_effects) {
            emit_subscript_store(out, target_ast, target_typed, convert_into_slot(raw_value_text, value, target_typed.type),
                                 indent, value);
            return;
        }
        const std::string temp = fresh_temp_name("__stored_value");
        out << ind(indent) << "{\n";
        out << ind(indent + 1) << "auto " << temp << " = " << convert_into_slot(raw_value_text, value, target_typed.type)
            << ";\n";
        emit_subscript_store(out, target_ast, target_typed, "std::move(" + temp + ")", indent + 1);
        out << ind(indent) << "}\n";
    }

    // `value`: the stored value's typed node when `value_text` renders it directly (not a temporary).
    void emit_subscript_store(std::ostream& out, const AstNode& target_ast, const TypedNode& target_typed,
                              const std::string& value_text, int indent, const TypedNode* value = nullptr) {
        const AstNode* slice_ast = target_ast.child("slice");
        if (target_typed.children.empty()) {
            out << ind(indent) << "/* unsupported subscript assignment */\n";
            return;
        }
        std::string base_text = emit_receiver_expr(target_typed.children[0]);
        std::optional<ResolvedType> base_type = target_typed.children[0].type;
        // `list`/`dict` are final builtins: a receiver of that static type is exactly the container,
        // so its subscript store is the native `setitem`.
        bool is_list = base_type.has_value() && is_builtin_list_type(base_type->id);
        bool is_dict = base_type.has_value() && is_builtins_module(base_type->id.module) && base_type->id.name == "dict";
        bool is_slice_node = slice_ast != nullptr && slice_ast->kind() == "Slice";
        bool is_tuple_slice = slice_ast != nullptr && slice_ast->kind() == "Tuple";

        // Phase 3f: an element store into a field-chain list, a bytearray or an array its region hoisted. The value
        // is evaluated first, then (for a bytearray) its byte range, then the index, as the native setitem does.
        if (!is_slice_node && !target_typed.annotations.hoist_key.empty() && target_typed.children.size() > 1) {
            const auto* h = subscript_hoist(target_typed);
            const HoistShape* shape = h != nullptr ? hoist_shape(h->first) : nullptr;
            const natpy::ir::HoistKind kind = shape != nullptr ? shape->kind : natpy::ir::HoistKind::List;
            const bool writable = h != nullptr && mutable_hoists_.count(h->first) != 0;
            const bool array_raw = kind != natpy::ir::HoistKind::Array || array_ctype_.count(h->first) != 0;
            if (writable && array_raw) {
                std::string idx = emit_native_index_key(target_typed.children[1]);
                const bool unchecked = hoisted_index_unchecked(target_typed, h->first);
                const char* what = kind == natpy::ir::HoistKind::List        ? "list assignment index out of range"
                                   : kind == natpy::ir::HoistKind::ByteArray ? "bytearray index out of range"
                                                                              : "array assignment index out of range";
                const std::string at = unchecked ? idx
                                                 : "NatPy::rt::natpy_normalize_and_check_index(" + idx + ", " +
                                                       h->second + ", \"" + what + "\")";
                if (kind == natpy::ir::HoistKind::List) {
                    out << ind(indent) << h->first << "[" << at << "] = " << value_text << ";\n";
                    return;
                }
                const std::string v = fresh_temp_name("__natpy_sv");
                out << ind(indent) << "{\n";
                if (kind == natpy::ir::HoistKind::ByteArray) {
                    out << ind(indent + 1) << "const int64_t " << v << " = " << value_text << ";\n";
                    out << ind(indent + 1) << "if (NATPY_BUILTIN_EXPECT(static_cast<uint64_t>(" << v
                        << ") > 255, 0)) NatPy::rt::natpy_throw_value_error(\"byte must be in range(0, 256)\");\n";
                    out << ind(indent + 1) << h->first << "[" << at << "] = static_cast<uint8_t>(" << v << ");\n";
                } else {
                    const std::string& c = array_ctype_.at(h->first);
                    const std::string i = fresh_temp_name("__natpy_si");
                    const std::string st = fresh_temp_name("__natpy_ss");
                    out << ind(indent + 1) << "const " << shape->elem << " " << v << " = " << value_text << ";\n";
                    out << ind(indent + 1) << "const int64_t " << i << " = " << at << ";\n";
                    out << ind(indent + 1) << "const int " << st << " = " << shape->base
                        << "->template natpy_range_status_for<" << c << ">(" << v << ");\n";
                    out << ind(indent + 1) << "if (NATPY_BUILTIN_EXPECT(" << st << " != 0, 0)) " << shape->base
                        << "->_range_error(" << st << ");\n";
                    out << ind(indent + 1) << "NatPy::rt::natpy_raw_store<" << c << ">(" << h->first << ", " << i
                        << ", static_cast<" << c << ">(" << v << "));\n";
                }
                out << ind(indent) << "}\n";
                return;
            }
        }

        if (is_list) {
            if (is_slice_node) {
                out << ind(indent) << base_text << "->setitem(" << emit_slice_literal(target_typed.children[1])
                    << ", " << value_text << ");\n";
            } else {
                std::string idx = target_typed.children.size() > 1 ? emit_native_index_key(target_typed.children[1]) : "0";
                // A plain data element store inside a frozen region (refcount-elision.md Phase 3c) writes the
                // storage read before the loop -- unchecked when the index is proven in range, else checked against
                // the length read with it, with setitem's own normalization and IndexError. C++17 sequences the
                // right operand of `=` first: the value is evaluated before the index, as in CPython.
                if (target_typed.annotations.list_index_hoisted && target_typed.children[0].kind == TypedNodeKind::Name &&
                    target_typed.children[0].ast != nullptr) {
                    const auto* h = hoisted_list(target_typed.children[0].ast->string_field("id").value_or(""));
                    if (h != nullptr && mutable_hoists_.count(h->first) != 0) {
                        if (target_typed.annotations.list_index_in_range ||
                            (target_typed.annotations.list_index_guarded && guarded_hoists_.count(h->first) != 0)) {
                            out << ind(indent) << h->first << "[" << idx << "] = " << value_text << ";\n";
                        } else {
                            out << ind(indent) << h->first << "[NatPy::rt::natpy_normalize_and_check_index(" << idx
                                << ", " << h->second << ", \"list assignment index out of range\")] = " << value_text
                                << ";\n";
                        }
                        return;
                    }
                }
                out << ind(indent) << base_text << "->setitem(" << idx << ", " << value_text << ");\n";
            }
            return;
        }
        if (is_dict) {
            const std::string key = target_typed.children.size() > 1 ? emit_dict_key(target_typed.children[1]) : "";
            out << ind(indent) << base_text << "->setitem(" << key << ", " << value_text << ");\n";
            return;
        }
        // Native C++ subscript write (cython.libcpp.vector/unordered_map):
        // mirrors emit_subscript_get's identical is_native_cpp check --
        // `__setitem__` routes through the same cpp_libcpp_method_expression
        // table a real `.method(...)` call uses, since checker.cpp's
        // type_of_subscript resolves an assignment target the same way it
        // resolves a read (both share __getitem__'s value type).
        if (base_type.has_value() &&
            (base_type->is_native_cpp || sema::is_native_cpp_module(base_type->id.module))) {
            std::string idx0 = target_typed.children.size() > 1 ? emit_expr(target_typed.children[1]) : "0";
            // `cython.pointer[T]` write-through (`p[i] = v`): plain raw
            // pointer indexed assignment, mirrors emit_subscript_get's
            // identical special case above.
            if (base_type->id.module == "cython" && base_type->id.name == "pointer") {
                out << ind(indent) << base_text << "[" << idx0 << "] = " << value_text << ";\n";
                return;
            }
            std::string libcpp_type = base_type->id.module == "cython.libcpp" ? base_type->id.name : std::string();
            if (std::optional<std::string> expr = sema::cpp_libcpp_method_expression(
                    libcpp_type, "__setitem__", base_text, {idx0, value_text})) {
                out << ind(indent) << *expr << ";\n";
                return;
            }
        }
        // `bytearray`/`array.array` are final: an element store through a receiver of that static type
        // is the native, non-virtual `setitem(int64_t, element)` (checker.cpp marks the key like a
        // read's). A slice key (slice syntax or a `slice`-typed value) keeps `__setitem__`.
        if (base_type.has_value() && target_typed.children.size() > 1 && !is_slice_node && !is_tuple_slice) {
            const TypedNode& key = target_typed.children[1];
            bool key_is_slice = key.type.has_value() && key.type->id.module == "builtins" && key.type->id.name == "slice";
            bool is_store_seq = (is_builtins_module(base_type->id.module) && base_type->id.name == "bytearray") ||
                                (base_type->id.module == "array" && base_type->id.name == "array");
            if (is_store_seq && !key_is_slice) {
                out << ind(indent) << base_text << "->setitem(" << emit_native_index_key(key) << ", " << value_text
                    << ");\n";
                return;
            }
        }
        const ClassInterface* ci = base_type.has_value() ? find_class_interface(base_type->id, ctx_) : nullptr;
        std::string idx;
        if (is_tuple_slice && target_typed.children.size() > 1) {
            idx = tuple_slice_arg(target_typed.children[1]);
        } else {
            idx = target_typed.children.size() > 1 ? emit_expr(target_typed.children[1]) : "0";
        }
        std::string stored = value_text;
        if (ci != nullptr && target_typed.children.size() > 1) {
            idx = copy_unstable_dunder_arg(idx, target_typed.children[1], target_typed, base_type, "__setitem__", 0);
            if (value != nullptr) stored = copy_unstable_dunder_arg(stored, *value, *value, base_type, "__setitem__", 1);
        }
        if (ci != nullptr && ci->is_value_type) {
            out << ind(indent) << base_text << "[" << idx << "] = " << stored << ";\n";
        } else {
            out << ind(indent) << base_text << "->__setitem__(" << idx << ", " << stored << ");\n";
        }
    }

    // True iff `n` (a receiver or index sub-expression of an augmented
    // assignment target) must be evaluated once into a local: anything but a
    // bare name/constant may have side effects (a call, a property getter).
    // A class/module reference (`C.x`, `mod.x`) and `super()` are not values.
    bool aug_target_part_needs_hoist(const TypedNode& n) {
        if (n.kind == TypedNodeKind::Name || n.kind == TypedNodeKind::Constant) return false;
        if (!n.type.has_value() || n.type->is_none_marker) return false;
        if (is_builtins_module(n.type->id.module) && n.type->id.name == "type") return false;
        if (n.kind == TypedNodeKind::Call && n.ast != nullptr) {
            const AstNode* func = n.ast->child("func");
            if (func != nullptr && func->kind() == "Name" && func->string_field("id").value_or("") == "super") {
                return false;
            }
        }
        return true;
    }

    // `x.f` (a plain, non-nullable handle field read rooted at a name) that S5.8 did not pin.
    static bool borrowable_aug_receiver(const TypedNode& part) {
        if (part.kind != TypedNodeKind::Attribute || !part.annotations.field_access || part.annotations.pin_read ||
            part.annotations.narrowed_from.has_value() || !part.type.has_value() || part.type->nullable ||
            part.type->is_type_param || part.type->is_native_cpp || part.children.empty() ||
            (part.type->category != TypeCategory::Reference && part.type->category != TypeCategory::Interface)) {
            return false;
        }
        const TypedNode* root = &part.children[0];
        while (root->kind == TypedNodeKind::Attribute && root->annotations.field_access && !root->children.empty()) {
            root = &root->children[0];
        }
        return root->kind == TypedNodeKind::Name;
    }

    void emit_aug_assign(std::ostream& out, const TypedNode& node, int indent) {
        if (node.children.size() < 2 || node.ast == nullptr) return;
        const AstNode* target_ast = node.ast->child("target");
        if (target_ast == nullptr) return;
        // `x[k] op= v` reads `x[k]` through `__getitem__` and writes it back through
        // `__setitem__` -- checker.cpp's check_aug_assign independently type-checks the
        // Subscript target twice (`node.children[0]`, Store-context, for the write;
        // `node.children[2]` when present, a `type_subscript_as_read` node, for the read),
        // since an overload set's two dunders may accept genuinely different key types
        // (functions-and-calls.md §11). `read_target` is that second node, or `target_node`
        // itself when there's nothing to distinguish (Name/Attribute targets, or a Subscript
        // whose dunder dispatch doesn't depend on which of the two was checked).
        const TypedNode& target_node = node.children[0];
        const TypedNode* read_target =
            (target_ast->kind() == "Subscript" && node.children.size() > 2) ? &node.children[2] : &target_node;
        // `a.x OP= v` / `a[i] OP= v` read and then write the same target:
        // `a` (and `i`) are evaluated once, up front, into block-scoped
        // locals the read and the write-back below both reuse. A handle
        // receiver is copied (the local keeps the object alive); a value
        // receiver is bound by reference so the write-back reaches the
        // original (e.g. a native container field); an index is only read.
        std::vector<const TypedNode*> hoisted;
        auto open_hoist_block = [&] {
            if (hoisted.empty()) out << ind(indent) << "{\n";
        };
        // A name the right-hand side rebinds with a walrus (`x.n += (x := y).n`, `n += (n := 5)`): Python has
        // already read the target's receiver / key / current value when the walrus runs, so a bare name that
        // the hoist would otherwise leave inline is copied first (control-flow.md §5, "evaluation order").
        std::set<std::string> rhs_walrus_targets;
        add_walrus_targets(node.children[1], rhs_walrus_targets);
        // A module variable the right-hand side may rebind through a call is copied first too (S5.8, pin_read).
        auto rebound_by_rhs = [&](const TypedNode& part) {
            return part.kind == TypedNodeKind::Name && part.ast != nullptr && part.type.has_value() &&
                   (rhs_walrus_targets.count(part.ast->string_field("id").value_or("")) != 0 ||
                    part.annotations.pin_read);
        };
        // Receiver hoist (`a`/`self.container`/...): evaluated once via its own
        // (Store-context) conversions, exactly as before this function started
        // distinguishing a read node from the write node.
        std::function<void(const TypedNode&, const TypedNode*)> hoist_key;
        const std::function<void(const TypedNode&)> hoist_receiver = [&](const TypedNode& part) {
            const bool rebound = rebound_by_rhs(part);
            // The right-hand side may move the elements of the container a value lives in: the container and the key are
            // evaluated once, and the value is found again.
            const bool value = part.type.has_value() && !part.type->is_type_param && part.type->category == TypeCategory::Value;
            const bool in_container = part.kind == TypedNodeKind::Subscript && part.children.size() == 2;
            if (value && !part.children.empty() && (in_container || part.kind == TypedNodeKind::Attribute) &&
                evaluation_order().effect(node.children[1], rhs_walrus_targets) == EvalEffect::Effectful) {
                hoist_receiver(part.children[0]);
                if (in_container) hoist_key(part.children[1], nullptr);
                return;
            }
            if (!aug_target_part_needs_hoist(part) && !rebound) return;
            open_hoist_block();
            bool by_reference =
                !rebound && (part.type->is_type_param || part.type->category == TypeCategory::Value);
            std::string local = fresh_temp_name("__aug_part");
            // A field read the statement cannot replace (S5.8 left it unpinned): the field keeps the object alive
            // until the store, so the receiver is its raw pointer.
            if (!rebound && borrowable_aug_receiver(part)) {
                out << ind(indent + 1) << "auto* " << local << " = (" << emit_expr(part) << ").get();\n";
            } else {
                out << ind(indent + 1) << (by_reference ? "auto&& " : "auto ") << local << " = "
                    << (by_reference ? emit_place(part) : emit_expr(part))
                    << ";\n";
            }
            hoisted_expr_text_[&part] = local;
            hoisted.push_back(&part);
        };
        // Index/key hoist: evaluated once into a local of its own RAW static type (no
        // per-dunder argument conversion baked in), since the same key may feed both
        // `__getitem__` (the read) and `__setitem__` (the write) with genuinely different
        // selected-overload conversions (functions-and-calls.md §11) -- `write_part` and
        // `read_part` (when the two differ) each then get their OWN cast/box applied around
        // that one shared raw local.
        hoist_key = [&](const TypedNode& write_part, const TypedNode* read_part) {
            if (!aug_target_part_needs_hoist(write_part) && !rebound_by_rhs(write_part)) return;
            open_hoist_block();
            std::string local = fresh_temp_name("__aug_part");
            out << ind(indent + 1) << "auto " << local << " = "
                << with_prelude(write_part, [&] { return emit_expr_inner(write_part); }) << ";\n";
            hoisted_expr_text_[&write_part] = apply_expr_conversions(write_part, local);
            hoisted.push_back(&write_part);
            if (read_part != nullptr && read_part != &write_part) {
                hoisted_expr_text_[read_part] = apply_expr_conversions(*read_part, local);
                hoisted.push_back(read_part);
            }
        };
        if (target_ast->kind() == "Attribute" && !target_node.annotations.super_property_access &&
            !target_node.children.empty()) {
            hoist_receiver(target_node.children[0]);
        } else if (target_ast->kind() == "Subscript" && !target_node.children.empty()) {
            hoist_receiver(target_node.children[0]);
            // The receiver conversion (box/move/variance -- never a per-dunder overload
            // cast, which only ever applies to a *key*/argument slot) is the same
            // expression re-type-checked, so it is deterministically identical between
            // `target_node`'s and `read_target`'s own receiver child; alias the second
            // straight to the first's hoisted text instead of re-hoisting (which would
            // evaluate a property-getter receiver a second time).
            if (read_target != &target_node && !read_target->children.empty()) {
                if (auto it = hoisted_expr_text_.find(&target_node.children[0]); it != hoisted_expr_text_.end()) {
                    hoisted_expr_text_[&read_target->children[0]] = it->second;
                }
            }
            if (target_node.children.size() > 1) {
                const TypedNode& index = target_node.children[1];
                const TypedNode* read_index =
                    (read_target != &target_node && read_target->children.size() > 1) ? &read_target->children[1]
                                                                                        : nullptr;
                if (index.kind == TypedNodeKind::SliceExpr || index.kind == TypedNodeKind::TupleExpr) {
                    bool read_shape_matches = read_index != nullptr &&
                                              (read_index->kind == TypedNodeKind::SliceExpr ||
                                               read_index->kind == TypedNodeKind::TupleExpr) &&
                                              read_index->children.size() == index.children.size();
                    for (size_t i = 0; i < index.children.size(); ++i) {
                        hoist_key(index.children[i], read_shape_matches ? &read_index->children[i] : nullptr);
                    }
                } else {
                    hoist_key(index, read_index);
                }
            }
        } else if (target_ast->kind() == "Name" && rebound_by_rhs(*read_target)) {
            // `n += (n := 5)` is `n = 3 + 5` in Python; inline, C++ would read `n` unsequenced with its write.
            open_hoist_block();
            std::string local = fresh_temp_name("__aug_part");
            out << ind(indent + 1) << "auto " << local << " = " << emit_expr(*read_target) << ";\n";
            hoisted_expr_text_[read_target] = local;
            hoisted.push_back(read_target);
        }
        // `x[k] OP= v` / `x.a OP= v` reads the current value before evaluating `v` (control-flow.md §5, "Evaluation
        // order"): when `v` has effects, into a local, which also keeps the object an in-place dunder runs on.
        if (hoisted_expr_text_.count(read_target) == 0 &&
            evaluation_order().effect(node.children[1], rhs_walrus_targets) == EvalEffect::Effectful &&
            evaluation_order().effect(*read_target, rhs_walrus_targets) != EvalEffect::Inert) {
            open_hoist_block();
            std::string local = fresh_temp_name("__aug_part");
            out << ind(indent + 1) << "auto " << local << " = " << emit_expr(*read_target) << ";\n";
            hoisted_expr_text_[read_target] = local;
            hoisted.push_back(read_target);
        }
        // What the right-hand side needs first may run ahead of the statement when the target was read before it, or
        // cannot tell.
        const TypedNode& operand = node.children[1];
        const bool in_place = node.annotations.augmented_has_inplace_dunder && node.annotations.resolved_dunder.has_value();
        const EvalFacts target_facts = evaluation_order().facts(*read_target, rhs_walrus_targets);
        const EvalFacts operand_facts = evaluation_order().facts(operand, rhs_walrus_targets);
        const bool leads = hoisted_expr_text_.count(read_target) != 0 || target_facts.inert() ||
                           (!in_place && target_facts.raises.empty() && operand_facts.raises.empty() &&
                            target_facts.effect == EvalEffect::Observing && operand_facts.effect != EvalEffect::Effectful);
        if (!hoisted.empty()) indent += 1;
        auto render_operand = [&](const std::function<std::string()>& render) {
            return leads ? led(operand, hoisted.empty() ? Lifetime::Quiet : Lifetime::Block, render) : Led{render(), {}};
        };
        Led rhs;
        std::string& rhs_expr = rhs.text;
        if (node.annotations.augmented_has_inplace_dunder && node.annotations.resolved_dunder.has_value()) {
            // In-place dunder (`__iadd__` etc., checker.cpp's
            // check_aug_assign/inplace_dunder_for): no C++ compound-
            // assignment operator token to lower to -- exactly like
            // __abs__/__int__/__float__ elsewhere in this file, a plain
            // by-name method call, unrenamed. CPython's own `x += y`
            // desugars to `x = x.__iadd__(y)`, always rebinding the target
            // (a class's __iadd__ is free to mutate self and return it, or
            // return an unrelated object -- either way the caller must
            // still assign the result back), so this only supplies the RHS
            // expression; the existing Name/Attribute/Subscript target
            // dispatch below does the rebind exactly as it already does
            // for the operator-fallback RHS.
            const std::optional<ResolvedType>& target_type = read_target->type;
            bool target_is_value = target_type.has_value() && target_type->category == TypeCategory::Value;
            const std::string target_text = emit_expr(*read_target);
            rhs = render_operand([&] { return emit_expr(operand); });
            std::string value_text = rhs.text;
            if (value_text == "this") {
                const std::optional<ResolvedType>& self_type = node.children[1].type;
                const bool self_is_value = self_type.has_value() && self_type->category == TypeCategory::Value;
                value_text = self_is_value ? "(*this)" : "NatPy::rt::natpy_self_ref(this)";
            }
            value_text = copy_unstable_dunder_arg(value_text, node.children[1], node, target_type,
                                                  *node.annotations.resolved_dunder, 0);
            rhs_expr = target_text + (target_is_value ? "." : "->") + *node.annotations.resolved_dunder + "(" +
                       value_text + ")";
        } else {
            // No in-place dunder (or the target isn't a class at all) --
            // CPython falls back to `x = x OP y`'s exact semantics
            // (dunder-methods.md §4), so this reuses emit_binop verbatim
            // rather than splicing the raw Python operator symbol into a
            // C++ expression: `//`/`**` aren't valid C++ operator tokens,
            // and plain `/`/`%` need the same float-cast/floor-division/
            // sign-corrected-modulo handling emit_binop already does for a
            // real `n = n / 2`.
            // `node`'s own `.ast` ("op"/AugAssign) and `.children`
            // (target/value) are already shaped identically to a BinOp's
            // ("op"/left+right), and checker.cpp's check_aug_assign
            // populates the same division_marked/is_float_div/
            // resolved_dunder/dunder_reflected annotations a real BinOp
            // would for this same underlying op -- so no separate codegen
            // path is needed here. `read_target` (not necessarily
            // `node.children[0]`) supplies the left operand, see above.
            rhs = render_operand([&] { return emit_binop(node, read_target == &target_node ? nullptr : read_target); });
        }
        write_prelude(out, rhs.prelude, indent);
        restate_line(out, rhs.prelude);
        const std::optional<ResolvedType>& held = target_node.annotations.narrowed_from;
        if (held.has_value() && held->id == TypeId{"", "object", {}} && node.type.has_value()) rhs_expr = wrap_box(rhs_expr, node.type);

        if (target_ast->kind() == "Name") {
            // The variable itself (or its narrowing shadow), never a deferred local's unwrapped read.
            out << ind(indent) << resolved_name(target_ast->string_field("id").value_or("")) << " = "
                << (is_python_float_or_int(target_node.type) ? into_number("double", rhs_expr) : rhs_expr) << ";\n";
        } else if (target_ast->kind() == "Attribute") {
            emit_assign_to_attribute(out, *target_ast, node.children[0], rhs_expr, indent);
        } else if (target_ast->kind() == "Subscript") {
            emit_subscript_assign(out, *target_ast, node.children[0], rhs_expr, indent);
        }
        if (!hoisted.empty()) {
            for (const TypedNode* part : hoisted) hoisted_expr_text_.erase(part);
            if (read_target != &target_node && !read_target->children.empty()) {
                hoisted_expr_text_.erase(&read_target->children[0]);
            }
            out << ind(indent - 1) << "}\n";
        }
    }

    // True iff `id` names a flat value type (`int`/`float`/`bool` or a
    // `@value_type` class, value-vs-reference.md §1) -- i.e. a type that can
    // only inhabit an `object`-typed slot wrapped in a `Boxed<T>`
    // (value-vs-reference.md §6), never as an `object`-derived instance.
    // Keyed off a TypeId rather than a ResolvedType (whose own `category`
    // already answers this) because the isinstance/narrowing paths only ever
    // resolve their *target* class down to a TypeId, never to a full type.
    bool is_value_type_id(const TypeId& id) {
        if (id.module.empty() && (id.name == "int" || id.name == "float" || id.name == "bool")) return true;
        const ClassInterface* ci = find_class_interface(id, ctx_);
        return ci != nullptr && (ci->is_value_type || ci->category == TypeCategory::Value);
    }

    void emit_while(std::ostream& out, const TypedNode& node, int indent) {
        emit_region(out, node, indent, [&](int at) { emit_while_loop(out, node, at); });
    }

    void emit_while_loop(std::ostream& out, const TypedNode& node, int indent) {
        // A walrus in the condition is an assignment expression (hoist_statement_walrus_targets), so it re-runs
        // its side effect on every iteration, like Python's `while (x := f()) is not None:`. Narrowed reads inside
        // the condition and body convert inline at each use (TypedAnnotations::narrowing) -- no shadow to (re-)declare here.
        out << ind(indent) << "while (" << emit_condition(node.children[0]) << ") {\n";
        LoopDepthGuard __while_loop_guard(loop_depth_);
        push_scope();
        emit_block_stmts(out, node.children[1], indent + 1);
        pop_scope();
        out << ind(indent) << "}\n";
    }

    // A `for`/`while` loop (`emit_loop`) whose `else:` clause runs only when the loop ends without `break`: every
    // `break` of this loop sets a flag (loop_break_flags_) the clause is guarded by.
    void emit_loop_with_else(std::ostream& out, int indent, const TypedNode* orelse,
                             const std::function<void()>& emit_loop) {
        std::string flag;
        if (orelse != nullptr && !orelse->children.empty()) {
            flag = "__natpy_loop_broke" + std::to_string(loop_else_counter_++);
            out << ind(indent) << "bool " << flag << " = false;\n";
        }
        loop_break_flags_.push_back(flag);
        emit_loop();
        loop_break_flags_.pop_back();
        if (flag.empty()) return;
        out << ind(indent) << "if (!" << flag << ") {\n";
        push_scope();
        emit_block_stmts(out, *orelse, indent + 1);
        pop_scope();
        out << ind(indent) << "}\n";
    }

    // The `if` an `else` holds alone, which may continue the chain as `else if`: one with a test of its own, whose test
    // binds no name.
    static const TypedNode* chained_if(const TypedNode& orelse) {
        if (orelse.children.size() != 1 || orelse.children[0].kind != TypedNodeKind::If) return nullptr;
        const TypedNode& next = orelse.children[0];
        if (next.children.empty() || (next.annotations.dead_branch.has_value() && next.annotations.constant_bool.has_value()) ||
            (next.ast != nullptr && next.ast->bool_field("__natpy_with_exit_test").value_or(false))) {
            return nullptr;
        }
        std::set<std::string> bound;
        add_walrus_targets(next.children[0], bound);
        return bound.empty() ? &next : nullptr;
    }

    void emit_if(std::ostream& out, const TypedNode& node, int indent) {
        if (node.children.empty()) return;
        if (node.annotations.dead_branch.has_value() && node.annotations.constant_bool.has_value()) {
            // A side-effect-free, statically decided test (checker.cpp's check_static_if): just the
            // live branch's statements, in the enclosing scope, as if written there.
            size_t live = *node.annotations.constant_bool ? 1 : 2;
            if (live < node.children.size()) emit_block_stmts(out, node.children[live], indent);
            return;
        }
        // A walrus in the condition is hoisted generically by hoist_statement_walrus_targets before
        // this statement runs (PR #83), not predeclared here. The condition's own truth value --
        // including any and/or chain -- is computed by emit_condition, which reads narrowed
        // operands through TypedAnnotations::narrowing at each use; no separate and-chain bookkeeping needed.
        // A desugared `with`'s `if not __exit__(...): raise` (desugar_with.cpp): an `__exit__ -> None`
        // cannot swallow, so it is called for its effect and the exception always propagates.
        if (node.ast != nullptr && node.ast->bool_field("__natpy_with_exit_test").value_or(false) &&
            !with_exit_void_.empty() && with_exit_void_.back() && !node.children[0].children.empty()) {
            out << ind(indent) << emit_expr(node.children[0].children[0]) << ";\n";
            if (node.children.size() > 1) emit_block_stmts(out, node.children[1], indent);
            return;
        }
        // Each test's prelude goes before its `if`, so only one without any continues the chain.
        const TypedNode* part = &node;
        Led test = led_test(*part);
        write_prelude(out, test.prelude, indent);
        restate_line(out, test.prelude);
        out << ind(indent);
        for (;;) {
            out << "if " << test.text << "{\n";
            push_scope();
            if (part->children.size() > 1) emit_block_stmts(out, part->children[1], indent + 1);
            pop_scope();
            out << ind(indent) << "}";
            if (part->children.size() <= 2) break;
            const TypedNode& orelse = part->children[2];
            out << " else ";
            push_scope();
            const TypedNode* next = local_decl_plan_.before_stmt.count(&orelse) == 0 ? chained_if(orelse) : nullptr;
            if (next != nullptr) {
                test = led_test(*next);
                if (test.prelude.empty()) {
                    pop_scope();
                    part = next;
                    continue;
                }
            }
            out << "{\n";
            emit_block_stmts(out, orelse, indent + 1);
            pop_scope();
            out << ind(indent) << "}";
            break;
        }
        out << "\n";
    }

    void emit_assert(std::ostream& out, const TypedNode& node, int indent) {
        if (node.children.empty()) return;
        // `assert a and b` is `assert a; assert b`: what `b` needs first then runs only once `a` held.
        const TypedNode& test = node.children[0];
        const AstNode* op = test.kind == TypedNodeKind::BoolOp && test.ast != nullptr ? test.ast->child("op") : nullptr;
        if (op != nullptr && op->kind() == "And" && node.children.size() == 1) {
            for (const TypedNode& conjunct : test.children) emit_assertion(out, node, conjunct, indent);
            return;
        }
        emit_assertion(out, node, test, indent);
    }

    // Raises the `assert` statement `node`'s AssertionError unless `test` holds.
    void emit_assertion(std::ostream& out, const TypedNode& node, const TypedNode& test, int indent) {
        if (node.children.size() == 1) {
            const Led held = led(test, Lifetime::Block, [&] { return emit_condition(test); });
            const bool sequence = held.text.starts_with("(void)");  // `(void)(x), true`: one argument, not two
            write_led(out, indent, held.prelude, [&](int at) {
                out << ind(at) << "NatPy::rt::natpy_assert(" << (sequence ? "(" + held.text + ")" : held.text) << ");\n";
            });
            return;
        }
        // `assert x, msg` evaluates `msg` only to raise AssertionError(msg).
        const Led cond = led(test, Lifetime::Block, [&] { return emit_negated_condition(test); });
        BuiltinExceptionConstruction ctor{"NatPy::rt::AssertionError"};
        const std::string raise = builtin_exception_raise_text(ctor, node.children, 1);
        write_led(out, indent, cond.prelude, [&](int at) { out << ind(at) << "if (" << cond.text << ") { " << raise << "; }\n"; });
    }

    // LHS text for the per-iteration binding of a for-loop's target.
    // Python leaks the loop variable into the enclosing scope, so a target
    // already declared there (a pre-declared `x: T`, or an earlier
    // assignment) is *assigned* each iteration instead of being shadowed by
    // a fresh C++ declaration: shadowing leaves the outer variable at its
    // default value after the loop, and for a reference-typed pre-declared
    // name -- stored as a `NullableRef<T>` and read back through
    // `.unwrap()` (the deferred-optional path) -- the shadow's concrete
    // `NatPy::rt::Ref<T>` type disagrees with those reads outright and
    // fails to compile.
    std::string loop_var_binding(const std::string& tname, const std::string& tname_cpp,
                                 const std::string& elem_cpp_type) {
        if (is_declared(tname)) return resolved_name(tname);
        return elem_cpp_type + " " + tname_cpp;
    }

    // `for i in range(...):` (Path B decision -- direct compiler-native
    // counting loop, no Generator<T>/coroutine and no `range` value
    // construction at all): recognized off the same `is_range_ctor_call`
    // annotation checker.cpp's check_for sets to mark the loop variable's
    // type as `int` (set only for a bare `Call` to the unshadowed,
    // not-locally-overridden `range` name -- see typed_ir.h's comment on
    // that field). Chosen over routing through range's own
    // `__iter__`/Generator<T> machinery (control-flow.md §3, abc.h's scope
    // note on implicit `for x in instance:` dispatch) because `range(n)` is
    // almost certainly the single most common loop shape in real Python
    // code, and this compiler already strongly prefers a direct,
    // non-virtual, non-coroutine fast path over generic dispatch wherever
    // one is available for the hot common case (List<T>'s own begin()/
    // end() over Sequence<T>'s virtual getitem/len dispatch is the existing
    // precedent -- see abc.h's header comment on that tradeoff). Paying a
    // coroutine-frame allocation plus a suspend/resume pair per iteration
    // for the most common loop shape in Python would be a real, avoidable
    // cost, not a neutral generalization. This bypasses constructing a
    // `range` value entirely for the "immediately consumed by a for loop"
    // case; `range`
    // stored in a variable/passed around/indexed still goes through the
    // ordinary value type (natpy_stdlib/builtins.py); `for i in stored_range:`
    // iterates the `_RangeSequence` view check_for converts it to (the generic
    // Iterable path below).
    //
    // Loop-variable-reassignment safety: Python's `for i in range(...): i =
    // 100` does not affect iteration (the loop variable is rebound fresh
    // each iteration, it never doubles as the loop's own control variable)
    // -- exactly like every other `for` shape here (a plain `for (T x :
    // container)` gives a fresh copy per iteration too). The internal
    // control variable (`__i` below) is therefore kept separate from the
    // user-visible loop variable, which is declared and copied from it once
    // per iteration, inside the loop body.
    //
    // Step direction is a *runtime* check (`__step > 0 ? ... : ...`), not a
    // compile-time branch, because `step` need not be a literal (e.g.
    // `range(0, n, k)` with a variable `k`) -- correct for both directions
    // with one emitted loop shape, at the cost of one extra runtime
    // comparison per iteration versus a hypothetical constant-step-only
    // fast path (not worth a second lowering; not exercised by any fixture
    // that would need it). A zero step (CPython: ValueError at
    // construction) is not validated here -- out of this task's scope,
    // matches this compiler's general "no runtime domain-error checks
    // beyond what's already documented" posture for arithmetic.
    // Shared by emit_for_range and emit_comprehension_loops's own range() fast path: renders the
    // start/stop/step expression text for a `range(...)` call already confirmed via
    // `is_range_ctor_call` (CPython argc dispatch, checker.cpp's matching comment on that flag).
    void range_ctor_bounds(const TypedNode& range_call, std::string& start_text, std::string& stop_text,
                            std::string& step_text) {
        start_text = "0";
        step_text = "1";
        if (range_call.children.size() == 1) {
            stop_text = emit_expr(range_call.children[0]);
        } else if (range_call.children.size() == 2) {
            start_text = emit_expr(range_call.children[0]);
            stop_text = emit_expr(range_call.children[1]);
        } else {
            start_text = emit_expr(range_call.children[0]);
            stop_text = emit_expr(range_call.children[1]);
            step_text = emit_expr(range_call.children[2]);
        }
    }

    // The step of a `range(...)` call when it is a non-zero integer literal (an omitted step is 1,
    // `-1` a negated literal): the loop's direction is then known here, so the emitted comparison is
    // one plain `<`/`>` instead of the runtime-direction ternary. A zero, variable or other step is
    // nullopt and keeps the general form, where a zero step runs no iteration (CPython raises ValueError).
    static std::optional<int64_t> literal_range_step(const TypedNode& range_call) {
        if (range_call.children.size() < 3) return 1;
        const AstNode* step = range_call.children[2].ast;
        bool negate = false;
        if (step != nullptr && step->kind() == "UnaryOp") {
            const AstNode* op = step->child("op");
            if (op == nullptr || (op->kind() != "USub" && op->kind() != "UAdd")) return std::nullopt;
            negate = op->kind() == "USub";
            step = step->child("operand");
        }
        if (step == nullptr || step->kind() != "Constant") return std::nullopt;
        const AstValue* v = step->get("value");
        if (v == nullptr || v->is_null() || v->is_bool() || !v->is_int()) return std::nullopt;
        int64_t k = v->as_int();
        if (k == 0 || k == std::numeric_limits<int64_t>::min()) return std::nullopt;
        return negate ? -k : k;
    }

    // The `for (...) {` header of a range loop over control variable `var`. With a literal step the bounds are the
    // loop's own declarations; without one, `__rstart`/`__rend`/`__rstep` are declared ahead of it (range_bounds_decl).
    // `stop_is_fixed`: `stop` names a local the loop never assigns, read again by every test.
    static std::string range_loop_header(const std::string& var, const std::string& start, const std::string& stop,
                                         const std::optional<int64_t>& literal_step, bool stop_is_fixed = false) {
        if (literal_step.has_value()) {
            const int64_t k = *literal_step;
            const std::string bound = plain_int_literal(stop);
            const bool constant = stop_is_fixed || bound != stop;
            std::string next = k == 1 ? "++" + var : k == -1 ? "--" + var : var + " += " + std::to_string(k);
            return "for (int64_t " + var + " = " + plain_int_literal(start) + (constant ? "" : ", __rstop = " + stop) + "; " +
                   var + (k > 0 ? " < " : " > ") + (constant ? bound : "__rstop") + "; " + next + ") {\n";
        }
        // A zero step (a literal 0 lands here too) is an empty range, never an infinite loop (control-flow.md).
        return "for (int64_t " + var + " = __rstart; __rstep > 0 ? " + var + " < __rend : (__rstep < 0 && " + var +
               " > __rend); " + var + " += __rstep) {\n";
    }

    // Whether the stop of `range_call`, the source of `loop`, is a local nothing in the loop assigns.
    bool stop_is_fixed(const TypedNode& range_call, const AstNode& loop) {
        const TypedNode& stop = range_call.children.size() == 1 ? range_call.children[0] : range_call.children[1];
        if (stop.kind != TypedNodeKind::Name || !is_python_int_operand(stop.type) || !is_plain_leaf(stop)) return false;
        const std::string name = stop.ast->string_field("id").value_or("");
        return is_declared(name) && !deferred_storage(name).has_value() && !ast_may_rebind_name(loop, name);
    }

    std::string range_bounds_decl(int indent, const std::string& start, const std::string& stop,
                                         const std::string& step) {
        return ind(indent) + "const int64_t __rstart = " + start + ";\n" + ind(indent) + "const int64_t __rend = " + stop +
               ";\n" + (step.empty() ? "" : ind(indent) + "const int64_t __rstep = " + step + ";\n");
    }

    // Whether a bound of `range_call` reads `name`: a loop's own variable is already in scope in its header.
    static bool bounds_mention(const TypedNode& range_call, const std::string& name) {
        return std::any_of(range_call.children.begin(), range_call.children.end(),
                           [&](const TypedNode& bound) { return bound.ast != nullptr && ast_references_name(*bound.ast, name); });
    }

    // For `for NAME in range(...)`: an exclusive upper bound B with `0 <= NAME < B` on every iteration and
    // after the loop, when the range is `range(B)` / `range(<literal >= 0>, B)` / the same with a positive
    // literal step, B is an int literal or `len(X)` of a fixed tuple (its arity), and neither the body nor the
    // `else` can rebind NAME (ast_may_rebind_name). Nullopt otherwise.
    std::optional<int64_t> range_index_bound(const TypedNode& range_call, const AstNode& for_ast,
                                             const std::string& name) {
        const size_t argc = range_call.children.size();
        if (argc < 1 || argc > 3) return std::nullopt;
        std::optional<int64_t> step = literal_range_step(range_call);
        if (!step.has_value() || *step < 1) return std::nullopt;
        if (argc >= 2) {
            const AstNode* start = range_call.children[0].ast;
            std::optional<int64_t> start_lit = start != nullptr ? literal_int_index(*start) : std::nullopt;
            if (!start_lit.has_value() || *start_lit < 0) return std::nullopt;
        }
        const TypedNode& stop = range_call.children[argc == 1 ? 0 : 1];
        if (stop.ast == nullptr) return std::nullopt;
        std::optional<int64_t> bound;
        if (std::optional<int64_t> lit = literal_int_index(*stop.ast)) {
            bound = *lit;
        } else if (stop.ast->kind() == "Call" && stop.children.size() == 1) {
            const AstNode* func = stop.ast->child("func");
            const TypedNode& arg = stop.children[0];
            bool len_is_builtin = func != nullptr && func->kind() == "Name" &&
                                  func->string_field("id").value_or("") == "len" &&
                                  !stop.annotations.callee_name_rebound;
            if (len_is_builtin && arg.type.has_value() && arg.type->id.module.empty() &&
                arg.type->id.name == "tuple" && !arg.type->nullable && !arg.type->is_generator &&
                !arg.type->id.args.empty()) {
                bound = static_cast<int64_t>(arg.type->id.args.size());
            }
        }
        if (!bound.has_value() || *bound < 1) return std::nullopt;
        for (const char* field : {"body", "orelse"}) {
            for (const AstValue& st : for_ast.list(field)) {
                if (st.is_node() && ast_may_rebind_name(st.as_node(), name)) return std::nullopt;
            }
        }
        return bound;
    }

    // The array companion of a homogeneous constexpr `Final` tuple (emit_header.cpp): its spelling from this
    // translation unit, slot count and element type. `base` is a bare name of the module's own tuple, a name
    // imported with `from m import T` (spelled through the declaring module's namespace) or `m.T`; a local that
    // shadows it, a substituted name or any other expression has none.
    struct ConstexprTupleArray {
        std::string name;
        std::string element_text;
        size_t count = 0;
    };
    std::optional<ConstexprTupleArray> constexpr_tuple_array(const TypedNode& base) {
        if (base.ast == nullptr) return std::nullopt;
        std::string module, var;
        if (base.ast->kind() == "Name") {
            var = base.ast->string_field("id").value_or("");
            if (var.empty() || is_declared(var) || is_borrowed(var) || var == receiver_name_) return std::nullopt;
            for (const Scope& sc : scopes_) {
                if (sc.substitutions.count(var) != 0 || sc.deferred.count(var) != 0) return std::nullopt;
            }
            if (!own_constexpr_final_vars_.has_value()) {
                own_constexpr_final_vars_ = natpy::codegen::constexpr_eligible_final_module_vars(outline_, own_, &all_);
            }
            if (own_constexpr_final_vars_->count(var) != 0) {
                module = own_.dotted_name;
            } else {
                auto sym = own_.symbol_table.find(var);
                if (sym == own_.symbol_table.end() || sym->second.module.empty() || sym->second.module == own_.dotted_name) {
                    return std::nullopt;
                }
                module = sym->second.module;
                var = sym->second.name;
            }
        } else if (base.ast->kind() == "Attribute" && base.ast->child("value") != nullptr &&
                   base.ast->child("value")->kind() == "Name") {
            std::string alias = base.ast->child("value")->string_field("id").value_or("");
            if (is_declared(alias)) return std::nullopt;
            for (const natpy::frontend::ImportDecl& imp : outline_.imports) {
                if (imp.kind == natpy::frontend::ImportKind::Import && imp.module_alias.value_or(imp.module) == alias) {
                    module = imp.module;
                    var = base.ast->string_field("attr").value_or("");
                    break;
                }
            }
            if (module.empty() || var.empty()) return std::nullopt;
        } else {
            return std::nullopt;
        }
        const ResolvedInterface* decl = module == own_.dotted_name ? &own_ : find_module_interface(module);
        if (decl == nullptr) return std::nullopt;
        if (module != own_.dotted_name && decl->constexpr_final_var_text.count(var) == 0) return std::nullopt;
        auto var_it = decl->variables.find(var);
        if (var_it == decl->variables.end()) return std::nullopt;
        std::optional<natpy::codegen::HomogeneousTupleShape> shape =
            natpy::codegen::constexpr_homogeneous_tuple_shape(var_it->second);
        if (!shape.has_value()) return std::nullopt;
        std::string ident = cpp_safe_identifier(var) + "__natpy_arr";
        return ConstexprTupleArray{module == own_.dotted_name ? ident : module_namespace(module) + "::" + ident,
                                   shape->element_text, shape->count};
    }

    static bool for_body_may_rebind(const AstNode& for_ast, const std::string& name) {
        for (const char* part : {"body", "orelse"}) {
            for (const AstValue& st : for_ast.list(part)) {
                if (st.is_node() && ast_may_rebind_name(st.as_node(), name)) return true;
            }
        }
        return false;
    }

    bool emit_for_range(std::ostream& out, const TypedNode& node, int indent) {
        if (node.children.empty() || !node.children[0].annotations.is_range_ctor_call) return false;
        const TypedNode& iter_node = node.children[0];
        const TypedNode& body_block = node.children[2];
        if (iter_node.children.empty() || iter_node.children.size() > 3) return false;
        std::string start_text, stop_text, step_text;
        range_ctor_bounds(iter_node, start_text, stop_text, step_text);
        const AstNode* target_ast = node.ast != nullptr ? node.ast->child("target") : nullptr;
        // A target that is not a bare name (`for a[i] in range(n)`, `for self.i in range(n)`) has the counter bound
        // to a fresh internal name, then stored through the target like the assignment `target = item`.
        std::string tname = target_ast != nullptr && target_ast->kind() == "Name"
                                 ? target_ast->string_field("id").value_or("__it")
                                 : fresh_temp_name("__item");
        bool fresh_target = !is_declared(tname);
        std::optional<int64_t> index_bound;
        if (target_ast != nullptr && target_ast->kind() == "Name" && node.ast != nullptr) {
            index_bound = range_index_bound(iter_node, *node.ast, tname);
        }
        const std::string tname_cpp = cpp_safe_identifier(tname);
        std::optional<int64_t> literal_step = literal_range_step(iter_node);
        // The target itself counts, unless something else may assign it: rebinding it in the body leaves Python's
        // iteration alone.
        const bool target_counts = fresh_target && target_ast != nullptr && target_ast->kind() == "Name" &&
                                   node.ast != nullptr && !for_body_may_rebind(*node.ast, tname) &&
                                   !bounds_mention(iter_node, tname);
        const std::string counter = target_counts ? tname_cpp : "__i";
        const bool block = !literal_step.has_value();
        if (block) {
            out << ind(indent++) << "{\n" << range_bounds_decl(indent, start_text, stop_text, step_text);
        }
        // A small constant trip count in a frozen region (refcount-elision.md Phase 3d): unrolled entirely, so a
        // nested `range(i + 1, N)` gets constant bounds too and the pairs can be scheduled together.
        if (node.annotations.unroll_full) out << ind(indent) << "NATPY_UNROLL_FULL\n";
        out << ind(indent) << range_loop_header(counter, start_text, stop_text, literal_step, stop_is_fixed(iter_node, *node.ast));
        if (!target_counts) out << ind(indent + 1) << loop_var_binding(tname, tname_cpp, "int64_t") << " = __i;\n";
        push_scope();
        if (fresh_target) mark_declared(tname);
        emit_for_target_bind(out, indent + 1, node, target_ast, tname);
        std::map<std::string, int64_t> outer_bounds = bounded_loop_index_;
        if (index_bound.has_value()) {
            bounded_loop_index_[tname] = *index_bound;
        } else {
            bounded_loop_index_.erase(tname);
        }
        {
            const KnownIntScope counted(known_ints_, tname, target_counts && literal_step.has_value()
                                                                ? std::optional(range_variable(iter_node, *literal_step, known_ints_))
                                                                : std::nullopt);
            emit_block_stmts(out, body_block, indent + 1);
        }
        bounded_loop_index_ = std::move(outer_bounds);
        pop_scope();
        out << ind(indent) << "}\n";
        if (block) out << ind(indent - 1) << "}\n";
        return true;
    }

    // `enumerate(xs)` or `zip(xs, ys)` over lists, taken apart by the loop's own targets, or `reversed(xs)`: the lists are
    // read by index, with neither a generator nor a tuple per item.
    struct IndexedLists {
        std::vector<const TypedNode*> lists;
        bool backwards = false;          // `reversed`: the target takes the whole item
        bool counts = false;             // `enumerate`: the first target is the index
        const TypedNode* start = nullptr;  // ... from here, when not from 0
    };
    // Whether assigning to `target` declares a local.
    bool declares_name(const TypedNode& target) {
        if (target.kind == TypedNodeKind::Name) return !is_declared(target.ast->string_field("id").value_or(""));
        return (target.kind == TypedNodeKind::TupleExpr || target.kind == TypedNodeKind::ListExpr) &&
               std::any_of(target.children.begin(), target.children.end(),
                           [this](const TypedNode& t) { return declares_name(t); });
    }

    static bool binds_names_only(const TypedNode& target) {
        if (target.kind == TypedNodeKind::Name) return true;
        return (target.kind == TypedNodeKind::TupleExpr || target.kind == TypedNodeKind::ListExpr) &&
               std::all_of(target.children.begin(), target.children.end(), binds_names_only);
    }

    std::optional<IndexedLists> indexed_lists(const TypedNode& iterable, const TypedNode& target) const {
        const TypedAnnotations& a = iterable.annotations;
        if (iterable.kind != TypedNodeKind::Call || !a.callee.has_value() || !a.call_binding.has_value()) return std::nullopt;
        if (a.callee->key == "builtins::reversed") {
            const TypedNode* list = iterable.children.size() == 1 ? &iterable.children[0] : nullptr;
            if (list == nullptr || !list->type.has_value() || list->type->nullable || list->type->is_generator ||
                !is_builtin_list_type(list->type->id) || list->type->id.args.size() != 1 || list->type->id.args[0].is_type_param ||
                (!list->annotations.conversions.empty() && !list->annotations.conversions.has(ConversionKind::Upcast)) ||
                target.kind != TypedNodeKind::Name || !target.type.has_value() || !(target.type->id == list->type->id.args[0])) {
                return std::nullopt;
            }
            IndexedLists out;
            out.backwards = true;
            out.lists.push_back(list);
            return out;
        }
        if (!target.annotations.unpack.has_value() || !target.annotations.unpack->fixed ||
            target.annotations.unpack->star_index.has_value() || target.children.size() != 2) {
            return std::nullopt;
        }
        IndexedLists out;
        out.counts = a.callee->key == "builtins::enumerate";
        if (!out.counts && a.callee->key != "builtins::zip") return std::nullopt;
        std::vector<const TypedNode*> args;
        for (const AstNode* arg : a.call_binding->args_in_param_order) {
            auto it = std::find_if(iterable.children.begin(), iterable.children.end(),
                                   [&](const TypedNode& c) { return arg != nullptr && c.ast == arg; });
            args.push_back(it == iterable.children.end() ? nullptr : &*it);
        }
        const size_t lists = out.counts ? 1 : 2;
        if (args.size() < lists || iterable.children.size() != (out.counts && args.size() > 1 && args[1] != nullptr ? 2 : lists)) {
            return std::nullopt;
        }
        for (size_t i = 0; i < lists; ++i) {
            const TypedNode* list = args[i];
            const TypedNode& slot = target.children[out.counts ? 1 : i];
            // A target that reads something would read it between two items.
            if (!binds_names_only(target.children[0]) || !binds_names_only(target.children[1])) return std::nullopt;
            if (list == nullptr || !list->type.has_value() || list->type->nullable || list->type->is_generator ||
                !is_builtin_list_type(list->type->id) || list->type->id.args.size() != 1 ||
                !list->annotations.conversions.empty()) {
                return std::nullopt;
            }
            const TypeId& item = list->type->id.args[0];
            const std::optional<ResolvedType>& read =
                slot.annotations.unpacked_from.has_value() ? slot.annotations.unpacked_from : slot.type;
            if (item.is_type_param || (!slot.annotations.discarded_target && (!read.has_value() || !(read->id == item)))) {
                return std::nullopt;
            }
            out.lists.push_back(list);
        }
        if (out.counts && args.size() > 1) out.start = args[1];
        return out;
    }

    // The loop over `source`: its header, then `body(indent)`, which `bind` lets take the items apart.
    void write_indexed_loop(std::ostream& out, int indent, const IndexedLists& source, const AstNode& loop,
                            const std::function<void(int, const std::vector<std::string>&)>& body) {
        std::vector<std::string> names;
        std::ostringstream held;
        for (const TypedNode* list : source.lists) {
            const std::string text = emit_expr(*list);
            if (is_variable(*list) && !ast_may_rebind_name(loop, name_of(*list))) {
                names.push_back(text);
                continue;
            }
            names.push_back(fresh_temp_name("__list_src"));
            held << ind(indent + 1) << "auto " << names.back() << " = " << text << ";\n";
        }
        std::string start;
        if (source.start != nullptr) {
            start = plain_int_literal(emit_expr(*source.start));
            if (source.start->kind != TypedNodeKind::Constant) {
                held << ind(indent + 1) << "const int64_t __start = " << start << ";\n";
                start = "__start";
            }
        }
        const bool block = !held.str().empty();
        if (block) out << ind(indent++) << "{\n" << held.str();
        std::string test;
        std::vector<std::string> items;
        const std::string at = "__li";
        if (source.counts) items.push_back(start.empty() || start == "0" ? at : "(" + start + " + " + at + ")");
        for (const std::string& name : names) {
            test += (test.empty() ? "" : " && ") + std::string("__li < NatPy::rt::natpy_len(") + name + ")";
            items.push_back(name + "->getitem(" + at + ")");
        }
        if (source.backwards) {
            const std::string size = "NatPy::rt::natpy_len(" + names[0] + ")";
            out << ind(indent) << "for (int64_t __li = " << size << " - 1; __li >= 0 && __li < " << size << "; --__li) {\n";
            items = {names[0] + "->getitem(__li)"};
        } else {
            out << ind(indent) << "for (int64_t __li = 0; " << test << "; ++__li) {\n";
        }
        body(indent + 1, items);
        out << ind(indent) << "}\n";
        if (block) out << ind(indent - 1) << "}\n";
    }

    bool emit_for_indexed(std::ostream& out, const TypedNode& node, int indent) {
        const AstNode* target_ast = node.ast != nullptr ? node.ast->child("target") : nullptr;
        if (target_ast == nullptr || node.children.size() < 3) return false;
        const std::optional<IndexedLists> source = indexed_lists(node.children[0], node.children[1]);
        if (!source.has_value()) return false;
        write_indexed_loop(out, indent, *source, *node.ast, [&](int at, const std::vector<std::string>& items) {
            push_scope();
            bind_items(out, at, *target_ast, node.children[1], items, /*fresh_names=*/false);
            emit_block_stmts(out, node.children[2], at);
            pop_scope();
        });
        return true;
    }

    void bind_items(std::ostream& out, int indent, const AstNode& target_ast, const TypedNode& target,
                    const std::vector<std::string>& items, bool fresh_names) {
        if (items.size() == 1) return emit_target_bind(out, indent, target_ast, target, items[0], fresh_names);
        const std::vector<AstValue>& elts = target_ast.list("elts");
        for (size_t i = 0; i < items.size() && i < elts.size(); ++i) {
            if (elts[i].is_node()) emit_target_bind(out, indent, elts[i].as_node(), target.children[i], items[i], fresh_names);
        }
    }

    // `for item in SomeEnum:` (SomeEnum the CLASS itself, a `type[SomeEnum]`-
    // typed iterable, not an instance): value-vs-reference.md §7's enum
    // lowering has no real `__iter__`/`begin()`/`end()` on the `type_npy7`
    // descriptor (enum classes are a compiler-native, statically-lowered
    // construct, not real EnumMeta/metaclass machinery -- scope-triage.md's
    // metaclass exclusion doesn't apply here), so this materializes the
    // fixed, compile-time-known member list directly from
    // ClassInterface::enum_members (declaration order -- the same list
    // codegen already walks to build the `type_npy7::__members__` dict in
    // emit_header.cpp) rather than synthesizing a runtime iterator.
    // checker.cpp's matching element_type_of_iterable branch already typed
    // the loop variable as the enum class itself (a value type).
    bool emit_for_enum_class(std::ostream& out, const TypedNode& node, int indent) {
        if (node.children.size() < 3) return false;
        const TypedNode& iter_node = node.children[0];
        if (!iter_node.type.has_value() || iter_node.type->id.name != "type" || iter_node.type->id.args.size() != 1) {
            return false;
        }
        const ClassInterface* eci = find_class_interface(iter_node.type->id.args[0], ctx_);
        if (eci == nullptr || eci->enum_kind == natpy::sema::EnumKind::None) return false;
        const TypedNode& target_node = node.children[1];
        const TypedNode& body_block = node.children[2];
        const AstNode* target_ast = node.ast != nullptr ? node.ast->child("target") : nullptr;
        std::string tname = target_ast != nullptr && target_ast->kind() == "Name"
                                 ? target_ast->string_field("id").value_or("__it")
                                 : "__it";
        std::string tname_cpp = cpp_safe_identifier(tname);
        bool fresh_target = !is_declared(tname);
        std::string elem_cpp_type = target_node.type.has_value()
                                         ? cpp_storage_type(*target_node.type, own_.dotted_name, &ctx_)
                                         : "auto";
        const std::string members = enum_members_list(*eci, elem_cpp_type);
        if (is_declared(tname)) {
            out << ind(indent) << "for (const auto& __e : " << members << ") {\n";
            out << ind(indent + 1) << resolved_name(tname) << " = __e;\n";
        } else {
            out << ind(indent) << "for (const " << elem_cpp_type << "& " << tname_cpp << " : " << members << ") {\n";
        }
        push_scope();
        if (fresh_target) mark_declared(tname);
        emit_block_stmts(out, body_block, indent + 1);
        pop_scope();
        out << ind(indent) << "}\n";
        return true;
    }

    // Member `i` of an enum, as a value: an erased one's is its literal (value-vs-reference.md §7).
    std::string enum_member_text(const ClassInterface& eci, size_t i) {
        const std::string& name = eci.enum_members[i].name;
        if (natpy::sema::is_erased_enum_kind(eci.enum_kind)) return render_erased_enum_member_literal(eci, name);
        return render_enum_member(qualified_class_name(eci.id, own_.dotted_name, &ctx_), name);
    }

    // The members iteration yields, in declaration order.
    std::string enum_members_text(const ClassInterface& eci) {
        std::string out;
        for (size_t i : natpy::sema::iterated_enum_members(eci)) out += (out.empty() ? "" : ", ") + enum_member_text(eci, i);
        return out;
    }

    std::string enum_members_list(const ClassInterface& eci, const std::string& elem_cpp_type) {
        return "std::initializer_list<" + elem_cpp_type + ">{" + enum_members_text(eci) + "}";
    }

    // A `for` target other than a bare name -- a `Tuple`/`List` (nested or starred at any
    // depth), an attribute or a subscript (control-flow.md §1b): every loop lowering below binds
    // its per-item value to a fresh internal `item_name`, then binds that to the target at the
    // top of the body exactly like the assignment `target = item` (emit_target_bind).
    void emit_for_target_bind(std::ostream& out, int indent, const TypedNode& node, const AstNode* target_ast,
                              const std::string& item_name) {
        if (target_ast == nullptr || target_ast->kind() == "Name" || node.children.size() < 3) return;
        emit_target_bind(out, indent, *target_ast, node.children[1], item_name, /*fresh_names=*/false, BoundFrom::Item);
    }

    // True iff `id` is (re)bound or deleted anywhere under `stmt` (a `for` target, a Store/Del
    // Name, or a `global`/`nonlocal` declaration of it).
    static bool name_rebound_in(const AstNode& stmt, const std::string& id) {
        const std::string& k = stmt.kind();
        if (k == "Name" && stmt.string_field("id").value_or("") == id) {
            const AstNode* ctx = stmt.child("ctx");
            return ctx != nullptr && ctx->kind() != "Load";
        }
        if (k == "Global" || k == "Nonlocal") {
            for (const AstValue& v : stmt.list("names")) {
                if (v.is_string() && v.as_string() == id) return true;
            }
        }
        for (const auto& field : stmt.fields()) {
            const AstValue& value = field.second;
            if (value.is_node() && name_rebound_in(value.as_node(), id)) return true;
            if (value.is_list()) {
                for (const AstValue& v : value.as_list()) {
                    if (v.is_node() && name_rebound_in(v.as_node(), id)) return true;
                }
            }
        }
        return false;
    }

    static bool name_bound_in(const std::vector<AstValue>& stmts, const std::string& id) {
        return std::any_of(stmts.begin(), stmts.end(),
                           [&](const AstValue& v) { return v.is_node() && name_rebound_in(v.as_node(), id); });
    }

    // A handle, or a tuple of handles and numbers: a loop refers to one where it is, `const`, instead of copying it. Never
    // a `@value_type`, whose fields the loop may store to and whose methods are not `const`.
    bool cheaper_by_reference(const ResolvedType& t) const {
        if (t.is_type_param || t.is_generator || t.is_native_cpp) return false;
        const std::string cpp = cpp_storage_type(t, own_.dotted_name, &ctx_);
        if (cpp.starts_with("NatPy::rt::Ref<") || cpp.starts_with("NatPy::rt::NullableRef<")) return true;
        return cpp.starts_with("std::tuple<") && std::all_of(t.id.args.begin(), t.id.args.end(), [&](const TypeId& a) {
                   if (a.is_type_param) return false;
                   const ResolvedType slot = classify_nested_type_id(a, ctx_);
                   const std::string text = cpp_storage_type(slot, own_.dotted_name, &ctx_);
                   return text == "int64_t" || text == "double" || text == "bool" || cheaper_by_reference(slot);
               });
    }

    bool in_place_element(const std::optional<ResolvedType>& list) const {
        return list.has_value() && list->id.args.size() == 1 && !list->id.args[0].is_type_param &&
               cheaper_by_reference(classify_nested_type_id(list->id.args[0], ctx_));
    }

    // The declaration prefix that holds an iterated expression for the whole loop. A local the loop
    // never rebinds is referenced in place; anything else (`f()[0]`, `obj.items`, a call) is owned by
    // the loop (`auto` is the prvalue itself, or a copy of the handle): an `auto&&` bound to an xvalue
    // (`std::get<N>(<temporary tuple>)`) or to a member of a temporary dangles once the temporary dies,
    // and one bound to a field would not pin the iterated object against a rebinding in the body.
    // `loop` is the statement or comprehension that must not rebind the name.
    std::string loop_source_decl(const TypedNode& iter_node, const AstNode* loop, const char* var) {
        bool in_place = false;
        if (iter_node.kind == TypedNodeKind::Name && iter_node.ast != nullptr) {
            const std::string id = iter_node.ast->string_field("id").value_or("");
            in_place = is_declared(id) && !name_rebound_in(*loop, id);
        }
        return std::string(in_place ? "auto&& " : "auto ") + var + " = ";
    }

    // The `dict` a loop over `iter_node` reads the entries of: the iterated expression itself, or the receiver of
    // its `keys()`, `values()` or `items()`.
    static const TypedNode& dict_loop_source(const TypedNode& iter_node) {
        return iter_node.kind == TypedNodeKind::Call && !iter_node.children.empty() ? iter_node.children[0] : iter_node;
    }

    static bool is_plain_dict(const std::optional<ResolvedType>& t) {
        return t.has_value() && !t->nullable && !t->is_generator && !t->is_type_param && is_builtins_module(t->id.module) &&
               t->id.name == "dict" && t->id.args.size() == 2;
    }

    // Binds the target of a loop that reads a dict's entries in place: `entry` is the current one, in the dict's own
    // storage, which nothing the loop runs can change. A name nothing else binds refers to the key or value there.
    void emit_dict_entry_bind(std::ostream& out, int indent, const TypedNode& iter_node, const AstNode& target_ast,
                              const TypedNode& target_typed, const std::string& entry,
                              const std::vector<AstValue>* body) {
        const bool fresh_names = body == nullptr;  // a comprehension's
        const ResolvedType& d = *dict_loop_source(iter_node).type;
        const std::string key_t = cpp_storage_type(classify_nested_type_id(d.id.args[0], ctx_), own_.dotted_name, &ctx_);
        const std::string value_t = cpp_storage_type(classify_nested_type_id(d.id.args[1], ctx_), own_.dotted_name, &ctx_);
        auto bind = [&](const AstNode& t, const TypedNode& typed, const std::string& text, const std::string& cpp_type) {
            const std::string name = t.kind() == "Name" ? t.string_field("id").value_or("") : "";
            const bool same_type = typed.type.has_value() && !typed.annotations.unpacked_from.has_value() &&
                                   cpp_storage_type(*typed.type, own_.dotted_name, &ctx_) == cpp_type &&
                                   cheaper_by_reference(*typed.type);
            if (name.empty() || typed.annotations.discarded_target || !same_type ||
                (!fresh_names && (is_declared(name) || name_bound_in(*body, name)))) {
                emit_target_bind(out, indent, t, typed, text, fresh_names);
                return;
            }
            out << ind(indent) << "const " << cpp_type << "& " << cpp_safe_identifier(name) << " = " << text << ";\n";
            mark_declared(name);
        };
        const AstNode* func = iter_node.kind == TypedNodeKind::Call && iter_node.ast != nullptr ? iter_node.ast->child("func")
                                                                                                : nullptr;
        const std::string view = func != nullptr ? func->string_field("attr").value_or("") : "keys";
        if (view != "items") {
            const bool keys = view == "keys";
            bind(target_ast, target_typed, entry + (keys ? ".first" : ".second"), keys ? key_t : value_t);
            return;
        }
        const std::vector<AstValue>& elts = target_ast.list("elts");
        const bool pair = target_ast.kind() == "Tuple" && elts.size() == 2 && target_typed.children.size() == 2 &&
                          !target_typed.annotations.unpacked_from.has_value() && elts[0].is_node() && elts[1].is_node() &&
                          elts[0].as_node().kind() != "Starred" && elts[1].as_node().kind() != "Starred";
        if (!pair) {
            emit_target_bind(out, indent, target_ast, target_typed,
                             "std::tuple<" + key_t + ", " + value_t + ">(" + entry + ".first, " + entry + ".second)",
                             fresh_names);
            return;
        }
        bind(elts[0].as_node(), target_typed.children[0], entry + ".first", key_t);
        bind(elts[1].as_node(), target_typed.children[1], entry + ".second", value_t);
    }

    void emit_for(std::ostream& out, const TypedNode& node, int indent) {
        if (node.children.size() < 3 || node.ast == nullptr) return;
        emit_region(out, node, indent, [&](int at) { emit_for_loop(out, node, at); });
    }

    // A frozen region (refcount-elision.md Phases 3c-3f): the body cannot change any list, so each sequence it
    // indexes has its storage start and length (and an array its element kind) read once, here, in a block around
    // the loop. Its guards are tested once after them: the loop is emitted with its guarded indexes unchecked when
    // they all hold and checked otherwise. Inside, an array the region reads or writes is dispatched on its kind
    // once, each case a copy of the loop reading it as its own C type.
    void emit_region(std::ostream& out, const TypedNode& node, int indent, const std::function<void(int)>& loop) {
        std::vector<std::string> hoists;
        std::vector<const natpy::ir::RegionHoist*> seqs;
        if (!current_function_is_generator_) {
            for (const std::string& l : node.annotations.region_hoisted_lists) {
                // A local held in deferred storage (declared ahead of its first binding) may still be unbound
                // when the loop starts; its reads keep the ordinary checked `getitem` instead.
                if (!is_declared(l) || hoisted_list(l) != nullptr || deferred_storage(l).has_value()) continue;
                hoists.push_back(l);
            }
            for (const natpy::ir::RegionHoist& h : node.annotations.region_hoists) {
                if (h.base == nullptr || hoisted_list(h.key) != nullptr) continue;
                const std::string root = h.key.substr(0, h.key.find('.'));
                const bool self_root = root == receiver_name_;
                if (!self_root && (!is_declared(root) || deferred_storage(root).has_value())) continue;
                seqs.push_back(&h);
            }
        }
        bool guard_on_earlier_hoist = false;
        for (const auto& g : node.annotations.region_len_guards) {
            if (hoisted_list(g.first) != nullptr) guard_on_earlier_hoist = true;
        }
        for (const auto& g : node.annotations.region_box_guards) {
            if (hoisted_list(g.hoist) != nullptr) guard_on_earlier_hoist = true;
        }
        if (hoists.empty() && seqs.empty() && !guard_on_earlier_hoist) {
            loop(indent);
            return;
        }
        out << ind(indent) << "{\n";
        const size_t before = hoisted_lists_.size();
        for (const std::string& l : hoists) {
            const std::string text = local_value_text(l);
            const std::string lb = "__lb_" + cpp_safe_identifier(l);
            const std::string ln = "__ln_" + cpp_safe_identifier(l);
            const std::vector<std::string>& mut = node.annotations.region_mutable_lists;
            const bool writes = std::find(mut.begin(), mut.end(), l) != mut.end();
            if (writes) mutable_hoists_.insert(lb);
            out << ind(indent + 1) << "const auto " << lb << " = " << text
                << (writes ? "->begin();\n" : "->natpy_cbegin();\n");
            out << ind(indent + 1) << "[[maybe_unused]] const size_t " << ln << " = " << text << "->len();\n";
            hoisted_lists_.push_back({l, {lb, ln}});
        }
        std::vector<std::string> arrays;  // the `__lb_` of each array hoisted here
        for (const natpy::ir::RegionHoist* h : seqs) {
            std::string id = h->key;
            std::replace(id.begin(), id.end(), '.', '_');
            // A chain's name carries a counter: `a.b_c` and `a_b.c` would spell the same identifier.
            const std::string lb = "__lb_" + cpp_safe_identifier(id) +
                                   (h->key.find('.') != std::string::npos ? "_f" + std::to_string(chain_hoists_++) : "");
            const std::string ln = "__ln_" + lb.substr(5);
            const std::string text = emit_expr(*h->base);
            const std::string recv = "(" + text + ")";
            HoistShape shape;
            shape.kind = h->kind;
            shape.base = recv;
            if (h->writes) mutable_hoists_.insert(lb);
            switch (h->kind) {
            case natpy::ir::HoistKind::List:
                out << ind(indent + 1) << "const auto " << lb << " = " << recv
                    << (h->writes ? "->begin();\n" : "->natpy_cbegin();\n");
                out << ind(indent + 1) << "[[maybe_unused]] const size_t " << ln << " = " << recv << "->len();\n";
                break;
            case natpy::ir::HoistKind::Bytes:
            case natpy::ir::HoistKind::ByteArray:
                out << ind(indent + 1) << (h->writes ? "uint8_t* const " : "const uint8_t* const ") << lb << " = "
                    << recv << (h->writes ? "->natpy_data();\n" : "->natpy_cdata();\n");
                out << ind(indent + 1) << "[[maybe_unused]] const size_t " << ln << " = " << recv << "->len();\n";
                break;
            case natpy::ir::HoistKind::Array: {
                const std::optional<ResolvedType>& bt = h->base->type;
                const bool floating = bt.has_value() && bt->id.args.size() == 1 && bt->id.args[0].name == "float";
                shape.elem = floating ? "double" : "int64_t";
                shape.tk = "__tk_" + lb.substr(5);
                out << ind(indent + 1) << (h->writes ? "uint8_t* const " : "const uint8_t* const ") << lb << " = "
                    << recv << (h->writes ? "->natpy_data();\n" : "->natpy_cdata();\n");
                out << ind(indent + 1) << "[[maybe_unused]] const size_t " << ln << " = static_cast<size_t>(" << recv
                    << "->natpy_len());\n";
                out << ind(indent + 1) << "[[maybe_unused]] const int64_t " << shape.tk << " = " << recv
                    << "->natpy_kind();\n";
                arrays.push_back(lb);
                break;
            }
            }
            hoist_shapes_[lb] = shape;
            hoisted_lists_.push_back({h->key, {lb, ln}});
        }
        // The guards: constant stops (Phase 3d) and box guards (Phase 3f).
        std::string guard_test;
        std::vector<std::string> guarded;
        for (const auto& [l, c] : node.annotations.region_len_guards) {
            // Hoisted here, or earlier for the whole block (a function-frozen list, Phase 3e).
            const auto* h = hoisted_list(l);
            if (h == nullptr) continue;
            if (!guard_test.empty()) guard_test += " && ";
            guard_test += "INT64_C(" + std::to_string(c) + ") <= static_cast<int64_t>(" + h->second + ")";
            guarded.push_back(h->first);
        }
        // A hoist one of whose box guards cannot be rendered here keeps every index checked: the guarded indexes
        // are marked per hoist, not per guard.
        std::unordered_set<std::string> unguardable;
        std::vector<std::pair<std::string, std::string>> box_tests;
        for (const natpy::ir::IndexBoxGuard& g : node.annotations.region_box_guards) {
            const auto* h = hoisted_list(g.hoist);
            if (h == nullptr) continue;
            std::optional<std::string> test = box_guard_text(g, "static_cast<int64_t>(" + h->second + ")");
            if (!test.has_value()) {
                unguardable.insert(h->first);
                continue;
            }
            box_tests.emplace_back(h->first, *test);
        }
        for (const auto& [lb, test] : box_tests) {
            if (unguardable.count(lb) != 0) continue;
            if (!guard_test.empty()) guard_test += " && ";
            guard_test += test;
            guarded.push_back(lb);
        }
        guarded.erase(std::remove_if(guarded.begin(), guarded.end(),
                                     [&](const std::string& lb) { return unguardable.count(lb) != 0; }),
                      guarded.end());
        // The arrays dispatched on their element kind: as many as keep the copies at 8 or fewer.
        std::vector<std::string> dispatched;
        size_t copies = 1;
        for (const std::string& lb : arrays) {
            const size_t k = dispatch_kinds(hoist_shapes_[lb].elem).size();
            if (copies * k > 8) continue;
            copies *= k;
            dispatched.push_back(lb);
        }
        if (guard_test.empty()) {
            emit_kind_dispatch(out, dispatched, 0, indent + 1, loop);
        } else {
            out << ind(indent + 1) << "if (NATPY_BUILTIN_EXPECT(" << guard_test << ", 1)) {\n";
            const std::unordered_set<std::string> outer_guarded = guarded_hoists_;
            guarded_hoists_.insert(guarded.begin(), guarded.end());
            emit_kind_dispatch(out, dispatched, 0, indent + 2, loop);
            guarded_hoists_ = outer_guarded;
            out << ind(indent + 1) << "} else {\n";
            loop(indent + 2);
            out << ind(indent + 1) << "}\n";
        }
        for (size_t k = before; k < hoisted_lists_.size(); ++k) {
            hoist_shapes_.erase(hoisted_lists_[k].second.first);
            mutable_hoists_.erase(hoisted_lists_[k].second.first);
        }
        hoisted_lists_.resize(before);
        out << ind(indent) << "}\n";
    }

    // The element kinds (array.py's natpy_kind) a region specializes an array for: both floating ones, and the
    // integer ones of the typecodes programs use for indices, ids and pixels ('B', 'i', 'I', 'q'); any other kind
    // takes the generic copy.
    static std::vector<int> dispatch_kinds(const std::string& elem) {
        if (elem == "double") return {8, 9};
        return {1, 4, 5, 6};
    }

    // One copy of a region per combination of the element kinds of the arrays `lbs[i..]`, the C type of each in
    // array_ctype_; an unexpected kind falls to a copy reading the rest through getitem / setitem.
    void emit_kind_dispatch(std::ostream& out, const std::vector<std::string>& lbs, size_t i, int indent,
                            const std::function<void(int)>& loop) {
        if (i == lbs.size()) {
            loop(indent);
            return;
        }
        static const char* const kTypes[] = {"int8_t",  "uint8_t",  "int16_t", "uint16_t", "int32_t",
                                             "uint32_t", "int64_t", "uint64_t", "float",    "double"};
        const HoistShape& shape = hoist_shapes_[lbs[i]];
        out << ind(indent) << "switch (" << shape.tk << ") {\n";
        for (int k : dispatch_kinds(shape.elem)) {
            out << ind(indent) << "case " << k << ": {\n";
            array_ctype_[lbs[i]] = kTypes[k];
            emit_kind_dispatch(out, lbs, i + 1, indent + 1, loop);
            array_ctype_.erase(lbs[i]);
            out << ind(indent + 1) << "break;\n";
            out << ind(indent) << "}\n";
        }
        out << ind(indent) << "default: {\n";
        loop(indent + 1);
        out << ind(indent + 1) << "break;\n";
        out << ind(indent) << "}\n";
        out << ind(indent) << "}\n";
    }

    // A box guard (Phase 3f) as one C++ test: the affine index evaluated with overflow detection at the corners of
    // its loops' box (natpy_index_box_ok), each loop bound read once.
    std::optional<std::string> box_guard_text(const natpy::ir::IndexBoxGuard& g, const std::string& len) {
        std::function<std::optional<std::string>(const natpy::ir::AffineIndex&)> render =
            [&](const natpy::ir::AffineIndex& a) -> std::optional<std::string> {
            using Op = natpy::ir::AffineIndex::Op;
            switch (a.op) {
            case Op::Const:
                return "NatPy::rt::natpy_ck(INT64_C(" + std::to_string(a.value) + "))";
            case Op::Var:
                return "__v[" + std::to_string(a.var) + "]";
            case Op::Inv:
                if (a.inv == nullptr || !invariant_readable(*a.inv)) return std::nullopt;
                return "NatPy::rt::natpy_ck(static_cast<int64_t>(" + emit_expr(*a.inv) + "))";
            case Op::Neg: {
                auto l = a.lhs ? render(*a.lhs) : std::nullopt;
                if (!l) return std::nullopt;
                return "(-" + *l + ")";
            }
            default: {
                auto l = a.lhs ? render(*a.lhs) : std::nullopt;
                auto r = a.rhs ? render(*a.rhs) : std::nullopt;
                if (!l || !r) return std::nullopt;
                const char* op = a.op == Op::Add ? " + " : a.op == Op::Sub ? " - " : " * ";
                return "(" + *l + op + *r + ")";
            }
            }
        };
        if (!g.index) return std::nullopt;
        std::optional<std::string> body = render(*g.index);
        if (!body) return std::nullopt;
        if (g.vars.empty()) {
            // `__v` is unused; the index is evaluated once.
            std::string b = *body;
            return "NatPy::rt::natpy_index_ok(" + len + ", " + b + ")";
        }
        std::string lo = "{";
        std::string stop = "{";
        for (size_t k = 0; k < g.vars.size(); ++k) {
            const natpy::ir::BoxVar& v = g.vars[k];
            if (v.stop == nullptr || !invariant_readable(*v.stop) || (v.start != nullptr && !invariant_readable(*v.start))) {
                return std::nullopt;
            }
            if (k > 0) {
                lo += ", ";
                stop += ", ";
            }
            lo += v.start == nullptr ? "INT64_C(0)" : "static_cast<int64_t>(" + emit_expr(*v.start) + ")";
            stop += "static_cast<int64_t>(" + emit_expr(*v.stop) + ")";
        }
        lo += "}";
        stop += "}";
        return "NatPy::rt::natpy_index_box_ok<" + std::to_string(g.vars.size()) + ">(" + len + ", " + lo + ", " + stop +
               ", [&](const NatPy::rt::natpy_ck* __v) { return " + *body + "; })";
    }

    // Every name `n` reads is bound when the region starts: a parameter, `self`, a declared local not held in
    // deferred storage, or a module variable.
    bool invariant_readable(const TypedNode& n) {
        if (n.kind == TypedNodeKind::Name && n.ast != nullptr) {
            const std::string id = n.ast->string_field("id").value_or("");
            if (is_declared(id) && deferred_storage(id).has_value()) return false;
        }
        for (const TypedNode& c : n.children) {
            if (!invariant_readable(c)) return false;
        }
        return true;
    }

    void emit_for_loop(std::ostream& out, const TypedNode& node, int indent) {
        LoopDepthGuard __for_loop_guard(loop_depth_);
        const TypedNode& iter_node = node.children[0];
        const TypedNode& body_block = node.children[2];
        if (emit_for_range(out, node, indent)) return;
        if (emit_for_indexed(out, node, indent)) return;
        if (emit_for_enum_class(out, node, indent)) return;
        if (node.annotations.dict_loop_frozen && is_plain_dict(dict_loop_source(iter_node).type)) {
            const TypedNode& source = dict_loop_source(iter_node);
            const std::string entry = fresh_temp_name("__entry");
            out << ind(indent) << "{\n";
            out << ind(indent + 1) << loop_source_decl(source, node.ast, "__dict_src") << emit_expr(source) << ";\n";
            out << ind(indent + 1) << "for (const auto& " << entry << " : *__dict_src) {\n";
            push_scope();
            if (const AstNode* target = node.ast->child("target")) {
                emit_dict_entry_bind(out, indent + 2, iter_node, *target, node.children[1], entry, &node.ast->list("body"));
            }
            emit_block_stmts(out, body_block, indent + 2);
            pop_scope();
            out << ind(indent + 1) << "}\n";
            out << ind(indent) << "}\n";
            return;
        }
        // Generator-method-on-a-temporary-receiver lifetime fix (see
        // forced_call_receiver_text_'s declaration comment): a `for x in
        // <receiver-expr>.some_generator_method():` whose receiver is
        // itself a temporary (e.g. `Path(root).iterdir()`) needs that
        // receiver hoisted into a named local spanning the whole loop
        // before the generator method is ever called on it, or the
        // coroutine's captured `this` dangles by the time it first
        // resumes. Must happen (and `forced_call_receiver_text_` must be
        // set) strictly *before* the single `emit_expr(iter_node)` call
        // below -- that call is what actually consumes the override, and
        // emit_expr must never run twice over the same Call node.
        bool iter_is_generator = iter_node.type.has_value() && iter_node.type->is_generator;
        bool hoisted_generator_receiver = false;
        int for_indent = indent;
        if (iter_is_generator && iter_node.ast != nullptr && iter_node.ast->kind() == "Call" &&
            iter_node.annotations.call_binding.has_value() && iter_node.annotations.call_binding->has_receiver &&
            !iter_node.children.empty() && !is_super_zero_arg_call_ast(iter_node.children[0].ast)) {
            std::string recv_text = emit_expr(iter_node.children[0]);
            std::string recv_var = "__natpy_gen_recv" + std::to_string(generator_receiver_hoist_counter_++);
            out << ind(indent) << "{\n";
            out << ind(indent + 1) << "auto " << recv_var << " = " << recv_text << ";\n";
            forced_call_receiver_text_ = recv_var;
            hoisted_generator_receiver = true;
            for_indent = indent + 1;
        }
        std::string iter_text = emit_expr(iter_node);
        // Defensive: only the hoisted Call node above should ever set this,
        // and emit_call always consumes it on read -- but if this loop's
        // iter_node wasn't actually the shape that reads it (e.g. a
        // surprising future codegen path), never let a stale override leak
        // into some unrelated later call's receiver.
        forced_call_receiver_text_.reset();
        std::string elem_cpp_type = "auto";
        if (iter_node.type.has_value() && !iter_node.type->is_generator && is_builtin_list_type(iter_node.type->id) &&
            iter_node.type->id.args.size() == 1 && !mentions_inactive_type_param(iter_node.type->id)) {
            elem_cpp_type = cpp_storage_type(classify_nested_type_id(iter_node.type->id.args[0], ctx_), own_.dotted_name, &ctx_);
        }
        // `list` is a real stdlib class (module "builtins") with its own
        // direct member `begin()`/`end()` (natpy_stdlib/builtins.py's
        // `list[T]` class-body `__emit_cpp__` block) -- so the loop needs
        // to dereference the `NatPy::rt::Ref<list<T>>` to reach those
        // members via ordinary C++ member lookup, exactly as any
        // hand-written range-for over a class value would.
        // Guarded by `!iter_node.type->is_generator` on every one of these
        // three checks: a generator-typed iterated expression's
        // `ResolvedType` deliberately reuses the ordinary `id`/`category`
        // fields to carry its *element* type T, with `is_generator` set as
        // the actual discriminator (type_of_bound_call's generator-call
        // handling, control-flow.md §3) -- NOT to say "this expression's
        // own runtime value is a real `list`/`str`/`bytes`/`bytearray`
        // object". Without this guard, a generator whose element type
        // happens to be exactly one of those four names (e.g. `Iterator[str]`,
        // as `itertools.chain[str](...)` resolves to) is misidentified as
        // one of those concrete member-`begin()`/`end()` fast paths and the
        // raw `GeneratorImpl<T>` coroutine handle gets dereferenced as if it
        // were that container/string -- a miscompile. The correct lowering is
        // the plain ADL range-for `is_generator_iter` branch below, which
        // drives the raw handle directly.
        bool is_list_iter = iter_node.type.has_value() && !iter_node.type->is_generator &&
                             is_builtins_module(iter_node.type->id.module) && iter_node.type->id.name == "list";
        bool is_str_iter = iter_node.type.has_value() && !iter_node.type->is_generator &&
                           is_builtins_module(iter_node.type->id.module) && iter_node.type->id.name == "str";
        // `list` itself is NOT in this set anymore: it gets its own
        // index-based branch just below (CPython live-list semantics).
        bool is_member_iter = is_str_iter;
        const AstNode* target_ast = node.ast->child("target");
        // A target that isn't a bare name has no single user-visible name to
        // bind the yielded item to, so the item gets a fresh compiler-internal
        // one (fresh_temp_name, never `__it` -- which is the general path's own
        // iterator variable and would otherwise be self-referentially
        // initialized from itself), bound to the target inside the body via
        // emit_for_target_bind.
        std::string tname = target_ast != nullptr && target_ast->kind() == "Name"
                                ? target_ast->string_field("id").value_or("__it")
                                : fresh_temp_name("__item");
        // Emitted C++ loop-variable spelling: a user target named after a
        // reserved C++ keyword / C macro is mangled (body reads resolve
        // through resolved_name -> cpp_safe_identifier symmetrically). A
        // fresh_temp_name is already collision-free, so this is a no-op there.
        std::string tname_cpp = cpp_safe_identifier(tname);
        // Computed BEFORE any of the branches below push their own scope: a pre-declared name
        // (bare `x: T` or an earlier assignment) may use deferred/optional storage in the
        // enclosing frame (mark_deferred at its original declaration) -- re-declaring it via
        // mark_declared in THIS loop's own pushed scope would shadow that outer entry in
        // deferred_storage's innermost-first walk (its own comment), making every body read
        // wrongly emit the raw (non-unwrapped) storage. Only a genuinely fresh target gets
        // marked declared in the loop's own scope.
        bool fresh_target = !is_declared(tname);
        // `for x in some_tuple:` over a fixed `tuple[T0, ..., Tn]` (tuple.md §4): the slots,
        // each converted to the one element type the checker bound the target to (their join,
        // or a pre-declared target's own type), materialized as a `std::array` and iterated by
        // an ordinary range-based `for` -- so `break`/`continue`/`return` in the body behave
        // exactly as in any other loop. Must NOT fire for a generator whose *element* type is a
        // tuple (`for x, y in zip(a, b):`): that yields one tuple per iteration rather than
        // being one (ResolvedType::is_generator is the discriminator).
        if (iter_node.type.has_value() && !iter_node.type->is_generator && !iter_node.type->nullable &&
            iter_node.type->id.module.empty() && iter_node.type->id.name == "tuple") {
            const TypedNode& target_typed = node.children[1];
            std::string elem_t = target_typed.type.has_value()
                                     ? cpp_storage_type(*target_typed.type, own_.dotted_name, &ctx_)
                                     : std::string("NatPy::rt::Ref<NatPy::rt::object>");
            std::string items = "NatPy::rt::natpy_tuple_items<" + elem_t + ">(" + iter_text + ")";
            if (is_declared(tname)) {
                out << ind(indent) << "for (const auto& __e : " << items << ") {\n";
                out << ind(indent + 1) << resolved_name(tname) << " = __e;\n";
            } else {
                out << ind(indent) << "for (" << elem_t << " " << tname_cpp << " : " << items << ") {\n";
            }
            push_scope();
            if (fresh_target) mark_declared(tname);
            emit_for_target_bind(out, indent + 1, node, target_ast, tname);
            emit_block_stmts(out, body_block, indent + 1);
            pop_scope();
            out << ind(indent) << "}\n";
            return;
        }
        if (is_list_iter) {
            // CPython's list iterator is index-based against the *live* list
            // (items appended/extended inside the body ARE visited; shrinking
            // ends iteration early) -- match it; a range-for's cached
            // begin()/end() goes stale the moment growth reallocates. Same
            // len()/getitem() shape builtins.py's own _list_iterator uses.
            // The `auto` Ref copy (not `auto&&`) also pins the original list
            // object, so rebinding the source name mid-loop doesn't retarget
            // iteration -- again matching CPython.
            // A local the loop never rebinds already pins the list for the whole loop: bind to it.
            bool pinned_by_local = iter_node.kind == TypedNodeKind::Name && iter_node.ast != nullptr &&
                                   is_declared(iter_node.ast->string_field("id").value_or("")) &&
                                   !name_rebound_in(*node.ast, iter_node.ast->string_field("id").value_or(""));
            // A loop cursor (refcount-elision.md): the element's raw pointee, read in place.
            const TypedNode& target_typed = node.children[1];
            bool loop_cursor = fresh_target && target_typed.annotations.storage == TypedAnnotations::Storage::Borrow &&
                               target_typed.type.has_value();
            std::string cursor_pointee =
                loop_cursor ? bare_reference_inner_type(*target_typed.type, own_.dotted_name, &ctx_) : std::string();
            const bool frozen = node.annotations.list_loop_frozen;
            // Then the local itself is what the loop reads.
            const bool block = !pinned_by_local || !is_variable(iter_node) ||
                               !node.annotations.deferred_owned_locals.empty();
            const std::string source = block ? "__list_src" : iter_text;
            if (block) {
                out << ind(indent++) << "{\n";
                out << ind(indent) << (pinned_by_local ? "auto&& __list_src = " : "auto __list_src = ") << iter_text
                    << ";\n";
            }
            // Deferred ownership: each local written from the cursor holds a raw shadow while the
            // loop runs and is re-owned once after it.
            if (loop_cursor) {
                for (const std::string& x : node.annotations.deferred_owned_locals) {
                    out << ind(indent) << cursor_pointee << "* " << deferred_shadow_name(x) << " = nullptr;\n";
                }
            }
            // A frozen loop (refcount-elision.md): the body cannot change the list, so its storage and length are read
            // once -- through a GC cell they are atomic loads the C++ compiler would otherwise repeat on every
            // iteration.
            const bool in_place = frozen && fresh_target && in_place_element(iter_node.type) &&
                                  !name_bound_in(node.ast->list("body"), tname);
            if (loop_cursor) {
                // Only a frozen loop has a cursor (insert_loop_cursors).
                out << ind(indent) << "for (const auto& __e : *" << source << ") {\n"
                    << ind(indent + 1) << cursor_pointee << "* " << tname_cpp << " = __e.get();\n";
            } else if (frozen && fresh_target) {
                out << ind(indent) << "for (" << (in_place ? "const auto& " : elem_cpp_type + " ") << tname_cpp << " : *"
                    << source << ") {\n";
            } else if (frozen) {
                out << ind(indent) << "for (const auto& __e : *" << source << ") {\n"
                    << ind(indent + 1) << resolved_name(tname) << " = __e;\n";
            } else {
                out << ind(indent) << "for (int64_t __li = 0; __li < NatPy::rt::natpy_len(" << source << "); ++__li) {\n"
                    << ind(indent + 1) << loop_var_binding(tname, tname_cpp, elem_cpp_type) << " = " << source
                    << "->getitem(__li);\n";
            }
            push_scope();
            if (fresh_target) mark_declared(tname);
            if (loop_cursor) mark_borrowed(tname);
            emit_for_target_bind(out, indent + 1, node, target_ast, tname);
            emit_block_stmts(out, body_block, indent + 1);
            pop_scope();
            out << ind(indent) << "}\n";
            if (loop_cursor) {
                // Storing one releases what it held, whose `__del__` may empty the list: all are owned before the first store.
                const std::vector<std::string>& owned = node.annotations.deferred_owned_locals;
                if (owned.size() > 1) {
                    for (const std::string& x : owned) {
                        out << ind(indent) << "auto " << deferred_shadow_name(x) << "_own = NatPy::rt::natpy_borrow_to_nullable("
                            << deferred_shadow_name(x) << ");\n";
                    }
                }
                for (const std::string& x : owned) {
                    const std::string shadow = deferred_shadow_name(x);
                    out << ind(indent) << "if (" << shadow << " != nullptr) " << resolved_name(x) << " = "
                        << (owned.size() > 1 ? "std::move(" + shadow + "_own).unwrap()"
                                             : "NatPy::rt::natpy_borrow_to_owned(" + shadow + ")")
                        << ";\n";
                }
            }
            if (block) out << ind(indent - 1) << "}\n";
            return;
        }
        if (is_member_iter) {
            // (`str` only -- `list` has its own index-based branch just above.)
            // Bind the `NatPy::rt::Ref<...>` iterable to a named `auto&&` in its
            // own scope BEFORE dereferencing it, rather than writing
            // `*(iter_text)` directly as the range-init expression: when
            // `iter_text` is a prvalue (a list literal, or a call returning
            // a freshly-constructed list -- not a plain already-bound local
            // variable), dereferencing it inline discards the `Ref`
            // wrapper as part of the range-init statement itself, and under
            // `--no-gc` intrusive refcounting that immediately frees the
            // pointee (refcount hits zero) before the loop body ever runs
            // -- a real use-after-free, not just a style preference.
            // Binding to `auto&&` first lifetime-extends the temporary
            // `Ref` for this whole block, exactly like an ordinary
            // already-named local would behave.
            out << ind(indent) << "{\n";
            out << ind(indent + 1) << loop_source_decl(iter_node, node.ast, "__list_src") << iter_text << ";\n";
            if (is_declared(tname)) {
                out << ind(indent + 1) << "for (" << elem_cpp_type << " __e : *__list_src) {\n";
                out << ind(indent + 2) << resolved_name(tname) << " = __e;\n";
            } else {
                out << ind(indent + 1) << "for (" << elem_cpp_type << " " << tname_cpp << " : *__list_src) {\n";
            }
            push_scope();
            if (fresh_target) mark_declared(tname);
            emit_for_target_bind(out, indent + 2, node, target_ast, tname);
            emit_block_stmts(out, body_block, indent + 2);
            pop_scope();
            out << ind(indent + 1) << "}\n";
            out << ind(indent) << "}\n";
            return;
        }
        // `str` stays hardcoded, a hand-written RT C++ type (string.h) --
        // NOT migrated to the pure-Python `Iterable[T]`/`Iterator[T]`
        // protocol (out of scope, see AGENTS.md's DEVIATION comments). It
        // already has its own free-function ADL `begin()`/`end()` pair, so
        // a plain C++ range-based `for` still works for it and stays the
        // fast path -- no `__iter__()` call to make at all.
        // `list`/`str` keep their own separate concrete-type fast paths just above;
        // every other iterable (`bytes`, `dict`, `set`, ...) falls through to the
        // general/abstract protocol-dispatch case below.
        static const std::set<std::string> kHardcodedRtIterableNames = {};
        bool is_hardcoded_rt_iter = false;
        // `Generator<T>` (control-flow.md §3's C++20 coroutine lowering for
        // `yield`) is a completely separate mechanism from this
        // `Iterable[T]`/`Iterator[T]` protocol change -- it has its own
        // `begin()`/`end()`-shaped C++ iterator adapter (generator.h) and
        // no `__iter__()`/`__next__()`/`__value__()` methods at all (it
        // isn't, and can't be, a subtype of the compiled `Iterator[T]`
        // interface -- see builtins.py's `Iterable[T].__iter__` comment on
        // exactly this). A generator-typed iterated expression must keep
        // using the plain ADL range-for form.
        bool is_generator_iter = iter_is_generator;
        if (is_hardcoded_rt_iter || is_generator_iter) {
            if (is_declared(tname)) {
                out << ind(for_indent) << "for (" << elem_cpp_type << " __e : " << iter_text << ") {\n";
                out << ind(for_indent + 1) << resolved_name(tname) << " = __e;\n";
            } else {
                out << ind(for_indent) << "for (" << elem_cpp_type << " " << tname_cpp << " : " << iter_text << ") {\n";
            }
            push_scope();
            if (fresh_target) mark_declared(tname);
            emit_for_target_bind(out, for_indent + 1, node, target_ast, tname);
            emit_block_stmts(out, body_block, for_indent + 1);
            pop_scope();
            out << ind(for_indent) << "}\n";
            if (hoisted_generator_receiver) out << ind(indent) << "}\n";
            return;
        }
        // The receiver hoist above only ever wraps the generator-iter branch
        // just taken (return'd from above) -- every other branch below
        // reaches here with hoisted_generator_receiver always false, so no
        // dangling open brace is possible.
        // General/abstract case (docs/03-semantics/control-flow.md's
        // for-loop lowering, docs/04-compiler-internals/cpp-glue.md's
        // `Iterable[T]`/`Iterator[T]` protocol docstrings): the iterated
        // expression's static type is not one of the concrete, compiler-
        // recognized fast paths above (`list[T]`/`range`/`tuple`/the
        // hardcoded RT types) -- could be `Iterable[T]`/`Sequence[T]`/
        // `Mapping[K, V]`/`Iterator[T]` itself, or a user-defined class
        // implementing one of them, always via dynamic dispatch. Lowered
        // to the explicit protocol-call form, NOT a C++20 range-based
        // `for`/ADL `begin()`/`end()` dispatch: Python's Iterable/Iterator
        // protocol does not structurally match C++'s begin()/end()
        // sentinel-comparison concept for the general/dynamic case.
        // `elem_cpp_type`'s `args[0]` convention holds uniformly across
        // `Iterable[T]`/
        // `Sequence[T]`/`Iterator[T]` (single element type) and
        // `Mapping[K, V]` (iterates keys, so `T = K = args[0]`).
        if (!iter_node.type.has_value()) {
            elem_cpp_type = "auto";
        } else if (iter_node.annotations.iteration_element_type.has_value()) {
            elem_cpp_type = cpp_storage_type(*iter_node.annotations.iteration_element_type, own_.dotted_name, &ctx_);
        } else if (!iter_node.type->id.args.empty() && !iter_node.type->id.args[0].is_type_param) {
            elem_cpp_type = cpp_storage_type(classify_nested_type_id(iter_node.type->id.args[0], ctx_), own_.dotted_name,
                                             &ctx_);
        }
        if (iter_node.annotations.iter_dunder_is_generator) {
            // A class whose `__iter__` is a raw generator method: that call is itself a C++
            // coroutine range, driven by a range-based `for` while the receiver stays alive.
            out << ind(indent) << "{\n";
            out << ind(indent + 1) << loop_source_decl(iter_node, node.ast, "__iter_src") << iter_text << ";\n";
            out << ind(indent + 1) << "for (" << elem_cpp_type << " __e : __iter_src" << member_operator(iter_node) << "__iter__()) {\n";
            out << ind(indent + 2) << loop_var_binding(tname, tname_cpp, elem_cpp_type) << " = __e;\n";
            push_scope();
            if (fresh_target) mark_declared(tname);
            emit_for_target_bind(out, indent + 2, node, target_ast, tname);
            emit_block_stmts(out, body_block, indent + 2);
            pop_scope();
            out << ind(indent + 1) << "}\n";
            out << ind(indent) << "}\n";
            return;
        }
        // `iter_node.type->id.args[0].is_type_param` (falls through to the
        // `auto` default above): a call to a *free* generic function
        // (`reversed[T](...)`, `iter[T](...)`) never gets its own `T`
        // substituted against the call's argument types by the checker --
        // generics.md's "real C++ templates" design leaves that to the C++
        // compiler's own template argument deduction (see emit_call's
        // matching comment on `maybe_upcast_arg`) -- so `iter_node.type`
        // can still literally spell the callee's unsubstituted `T`, which
        // would render as the bare, undeclared identifier `T` here. `auto`
        // deduces the real element type from `__it->__value__()`'s actual
        // return type instead, exactly like the untyped-iterable fallback
        // just above.
        out << ind(indent) << "{\n";
        // Skip the `.__iter__()` call entirely when the iterated
        // expression is already statically an `Iterator[T]` (e.g. `for x
        // in cd.__iter__():` -- `cd.__iter__()` already returns a real
        // `NatPy::rt::Ref<Iterator[T]>`, see emit_header.cpp's
        // emit_generator_adapter). `Iterator[T]` does override
        // `__iter__` to `return self` (builtins.py, compiled via
        // NatPy::rt::natpy_self_ref(this)/object.h), so calling `.__iter__()` on it
        // would work correctly too -- this is purely a performance
        // optimization (skips one redundant virtual call), not a
        // workaround, see type_mapping.cpp's is_builtin_iterator_type.
        bool already_iterator = iter_node.type.has_value() && is_builtin_iterator_type(iter_node.type->id, ctx_);
        out << ind(indent + 1) << loop_source_decl(iter_node, node.ast, already_iterator ? "__it" : "__iter_src")
            << iter_text << ";\n";
        if (!already_iterator) {
            out << ind(indent + 1) << "auto __it = __iter_src" << member_operator(iter_node) << "__iter__();\n";
        }
        out << ind(indent + 1) << "while (__it->__next__()) {\n";
        out << ind(indent + 2) << loop_var_binding(tname, tname_cpp, elem_cpp_type) << " = __it->__value__();\n";
        push_scope();
        if (fresh_target) mark_declared(tname);
        emit_for_target_bind(out, indent + 2, node, target_ast, tname);
        emit_block_stmts(out, body_block, indent + 2);
        pop_scope();
        out << ind(indent + 1) << "}\n";
        out << ind(indent) << "}\n";
    }

    // The C++ expression a `return <retval>` yields, spelled for this function's return type.
    std::string render_return_value(const TypedNode& retval) {
        // The None of the function's own nullable storage; a nested `def` has no resolved type of its own.
        if (retval.ast != nullptr && is_none_literal(*retval.ast)) {
            return current_return_type_.has_value() ? none_literal_for(*current_return_type_) : "NatPy::rt::natpy_none";
        } else if (retval.type.has_value() && retval.type->is_generator &&
                   current_return_cpp_type_.find("NatPy::rt::Ref<") == 0) {
            // `return some_generator()` from a function declared
            // `-> Iterable[T]`/`-> Iterator[T]` (and not itself a
            // generator): the expression's own C++ type is the
            // raw `GeneratorImpl<T>` coroutine handle, which has
            // no conversion to a `Ref<...>` interface handle.
            // Box it in builtins.py's `_Generator[T]` first --
            // the same wrapping a generator argument bound to an
            // `Iterable[T]` parameter already gets in
            // render_bound_args, minus that path's explicit
            // `Ref<_Iterable<T>>` cast, so the single remaining
            // implicit upcast lands on whichever interface the
            // return type actually names.
            return generator_as("_Generator", emit_stored_value_expr(retval), is_place(retval));
        } else {
            const std::string text = into_number(current_return_cpp_type_, emit_stored_value_expr(retval));
            return upcast_ref_into_nullable(text, retval.type,
                                            current_return_cpp_type_,
                                            already_at_slot_type(retval));
        }
    }

    // `try` lowering (exceptions.md §2): the try/except/else core, wrapped -- when there is a `finally` -- in a
    // catch-all that saves the in-flight exception, the finally block inline, then the rethrow and the dispatch of
    // any `return`/`break`/`continue` that jumped here (an if-chain: a `goto` never crosses an initialization).
    // One entry per enclosing desugared `with`: whether its `__exit__` returns None.
    std::vector<bool> with_exit_void_;

    void emit_try(std::ostream& out, const TypedNode& node, int indent) {
        if (node.ast == nullptr) return;
        if (node.ast->bool_field("__natpy_with_marker").value_or(false)) {
            with_exit_void_.push_back(node.annotations.with_exit_returns_none);
            emit_try_with_finally(out, node, indent);
            with_exit_void_.pop_back();
            return;
        }
        emit_try_with_finally(out, node, indent);
    }

    void emit_try_with_finally(std::ostream& out, const TypedNode& node, int indent) {
        const std::vector<AstValue>& handlers = node.ast->list("handlers");
        const std::vector<AstValue>& orelse = node.ast->list("orelse");
        const std::vector<AstValue>& finalbody = node.ast->list("finalbody");
        if (finalbody.empty() || node.children.empty()) {
            emit_try_except_core(out, node, indent);
            return;
        }
        size_t finally_idx = 1 + handlers.size() + (orelse.empty() ? 0 : 1);
        if (finally_idx >= node.children.size()) finally_idx = node.children.size() - 1;
        const int id = finally_counter_++;
        const std::string exc = "__natpy_fin_exc" + std::to_string(id);
        const std::string jump = "__natpy_fin_jump" + std::to_string(id);
        const std::string label = "__natpy_fin_label" + std::to_string(id);

        finally_stack_.push_back({id, loop_depth_});
        std::ostringstream region;
        region << ind(indent + 1) << "try {\n";
        ++protected_yield_depth_;
        emit_try_except_core(region, node, indent + 2);
        --protected_yield_depth_;
        region << ind(indent + 1) << "} catch (...) { " << exc << " = std::current_exception(); }\n";
        FinallyFrame frame = finally_stack_.back();
        finally_stack_.pop_back();
        const bool jumps = frame.uses_return || frame.uses_break || frame.uses_continue;

        out << ind(indent) << "{\n";
        out << ind(indent + 1) << "std::exception_ptr " << exc << ";\n";
        if (jumps) out << ind(indent + 1) << "int " << jump << " = 0;\n";
        out << region.str();
        if (jumps) out << ind(indent + 1) << label << ":;\n";
        out << ind(indent + 1) << "{\n";
        push_scope();
        raise_contexts_.push_back({true, exc, {}});
        emit_block_stmts(out, node.children[finally_idx], indent + 2);
        raise_contexts_.pop_back();
        pop_scope();
        out << ind(indent + 1) << "}\n";
        out << ind(indent + 1) << "if (" << exc << ") std::rethrow_exception(" << exc << ");\n";
        auto dispatch = [&](bool used, int code, LeaveKind kind) {
            if (!used) return;
            out << ind(indent + 1) << "if (" << jump << " == " << code << ") {\n";
            emit_leave(out, indent + 2, kind, std::nullopt, /*from_slot=*/true);
            out << ind(indent + 1) << "}\n";
        };
        dispatch(frame.uses_return, 1, LeaveKind::Return);
        dispatch(frame.uses_break, 2, LeaveKind::Break);
        dispatch(frame.uses_continue, 3, LeaveKind::Continue);
        out << ind(indent) << "}\n";
    }

    // Bare `raise` against the context stack from `idx` outward.
    void emit_bare_reraise(std::ostream& out, int indent, int idx) {
        if (idx < 0) {
            // Outside every handler of this function: the exception a caller is handling, as in CPython.
            TypeId cid = class_id_for_name("RuntimeError");
            std::string cls = cid.name.empty() ? std::string("NatPy::rt::Exception") : render_class_name(cid);
            out << ind(indent) << "if (NatPy::rt::Exception* __natpy_handled = NatPy::rt::natpy_handled_exception()) {\n";
            out << ind(indent + 1) << "NatPy::rt::natpy_reraise(NatPy::rt::natpy_self_ref(__natpy_handled));\n";
            out << ind(indent) << "}\n";
            out << ind(indent) << "NatPy::rt::natpy_raise(NatPy::rt::natpy_make_ref<" << cls
                << ">(NatPy::rt::NatpyExceptionArgs{1, \"No active exception to reraise\", "
                   "\"'No active exception to reraise'\", {}}));\n";
            return;
        }
        const RaiseContext& c = raise_contexts_[static_cast<size_t>(idx)];
        if (!c.is_finally) {
            out << ind(indent) << "NatPy::rt::natpy_reraise(" << c.saved_exc << (c.signal.empty() ? "" : ", " + c.signal)
                << ");\n";
            return;
        }
        out << ind(indent) << "if (" << c.saved_exc << ") std::rethrow_exception(" << c.saved_exc << ");\n";
        out << ind(indent) << "else {\n";
        emit_bare_reraise(out, indent + 1, idx - 1);
        out << ind(indent) << "}\n";
    }

    enum class LeaveKind { Return, Break, Continue };

    // A `return`/`break`/`continue`. Leaving a protected `finally` region it jumps to that frame's label (a
    // return's value is evaluated and copied into the slot first); the frame's dispatch re-enters here with the
    // frame popped, so nested finallys chain outward until the real statement.
    void emit_leave(std::ostream& out, int indent, LeaveKind kind, const std::optional<std::string>& value,
                    bool from_slot = false) {
        const bool is_return = kind == LeaveKind::Return;
        FinallyFrame* frame = nullptr;
        if (!finally_stack_.empty() && (is_return || finally_stack_.back().loop_depth == loop_depth_)) {
            frame = &finally_stack_.back();
        }
        if (frame != nullptr) {
            int code = is_return ? 1 : (kind == LeaveKind::Break ? 2 : 3);
            bool& used = is_return ? frame->uses_return : (kind == LeaveKind::Break ? frame->uses_break : frame->uses_continue);
            used = true;
            out << ind(indent) << "{ ";
            if (is_return && !from_slot && value.has_value() && has_return_slot_) {
                out << "__natpy_ret.emplace(" << *value << "); ";
            }
            out << "__natpy_fin_jump" << frame->id << " = " << code << "; goto __natpy_fin_label" << frame->id
                << "; }\n";
            return;
        }
        switch (kind) {
            case LeaveKind::Return:
                if (current_function_is_generator_) {
                    out << ind(indent) << "co_return;\n";
                } else if (from_slot && has_return_slot_) {
                    out << ind(indent) << "return __natpy_ret.take();\n";
                } else if (from_slot || !value.has_value()) {
                    out << ind(indent) << "return;\n";
                } else {
                    out << ind(indent) << "return " << *value << ";\n";
                }
                break;
            case LeaveKind::Break:
                if (!loop_break_flags_.empty() && !loop_break_flags_.back().empty()) {
                    out << ind(indent) << loop_break_flags_.back() << " = true;\n";
                }
                out << ind(indent) << "break;\n";
                break;
            case LeaveKind::Continue:
                out << ind(indent) << "continue;\n";
                break;
        }
    }

    // The C++ type an `except` type expression (a whole clause, or one member of a tuple) names.
    std::string except_name_cpp_type(const AstNode& etype) {
        // A user-defined exception class is not in cpp_exception_type's builtin table: an ordinary class comes first.
        const std::string ename = etype.string_field("id").value_or("");
        const TypeId cid = class_id_for_name(ename);
        const ClassInterface* ci = cid.name.empty() ? nullptr : find_class_interface(cid, ctx_);
        if (ci != nullptr && !ci->type_params.empty()) return exception_family_cpp_type(ci->id);
        std::string cpp = !cid.name.empty() ? render_class_name(cid) : cpp_exception_type(ename);
        // The checker accepts only exception classes here (exceptions.md §2).
        if (cpp.empty()) throw std::logic_error("an 'except' clause names no exception class");
        return cpp;
    }

    // The C++ classes an `except` clause tests the handled exception against: one for `except T`, the distinct
    // members of `except (A, B)` in order, none for a bare `except:`.
    std::vector<std::string> handler_cpp_types(const AstNode& handler) {
        const AstNode* etype = handler.child("type");
        if (etype == nullptr) return {};
        if (etype->kind() != "Tuple") return {except_name_cpp_type(*etype)};
        std::vector<std::string> types;
        for (const AstValue& ev : etype->list("elts")) {
            if (!ev.is_node()) continue;
            std::string t = except_name_cpp_type(ev.as_node());
            if (std::find(types.begin(), types.end(), t) == types.end()) types.push_back(std::move(t));
        }
        return types;
    }

    // True when an `except` type expression names `name` -- itself, or as a member of a tuple.
    static bool except_type_names(const AstNode& etype, const std::string& name) {
        if (etype.kind() == "Name") return etype.string_field("id").value_or("") == name;
        if (etype.kind() == "Attribute") return etype.string_field("attr").value_or("") == name;
        if (etype.kind() != "Tuple") return false;
        for (const AstValue& ev : etype.list("elts")) {
            if (ev.is_node() && except_type_names(ev.as_node(), name)) return true;
        }
        return false;
    }

    // A handler that sees a generator being closed (control-flow.md §3a): a bare `except:`, and one naming
    // `BaseException` or `GeneratorExit` -- CPython's GeneratorExit is a BaseException, never an Exception.
    static bool handler_catches_close(const AstNode& handler) {
        const AstNode* etype = handler.child("type");
        return etype == nullptr || except_type_names(*etype, "BaseException") ||
               except_type_names(*etype, "GeneratorExit");
    }

    // Such a handler also catches the close signal, so yields in its try body must be closable.
    static bool has_bare_handler(const std::vector<AstValue>& handlers) {
        for (const AstValue& hv : handlers) {
            if (hv.is_node() && handler_catches_close(hv.as_node())) return true;
        }
        return false;
    }

    // The try/except/else core (exceptions.md §2). Every NatPy exception is thrown as the NatpyThrown carrier, so the
    // C++ handlers only collect the exception -- the carrier's, or a foreign one translated -- and the Python handlers
    // run after them as NTI tests in source order. One that matches binds the raised object itself; none matching
    // raises it again.
    void emit_try_except_core(std::ostream& out, const TypedNode& node, int indent) {
        if (node.ast == nullptr) return;
        const std::vector<AstValue>& handlers = node.ast->list("handlers");
        const std::vector<AstValue>& orelse = node.ast->list("orelse");
        size_t idx = 0;
        if (handlers.empty() && orelse.empty()) {
            push_scope();
            if (!node.children.empty()) emit_block_stmts(out, node.children[0], indent);
            pop_scope();
            return;
        }
        const std::string id = std::to_string(try_counter_++);
        const std::string exc = "__natpy_exc" + id;
        // A bare `except:` in a generator also handles the close signal, which is no NatPy exception.
        const bool bare = has_bare_handler(handlers);
        const std::string signal = bare && current_function_is_generator_ ? "__natpy_signal" + id : std::string();
        // Its own block, so the handled exception is released when the statement ends.
        out << ind(indent) << "{\n";
        ++indent;
        out << ind(indent) << "NatPy::rt::NullableRef<NatPy::rt::Exception> " << exc << ";\n";
        if (!signal.empty()) out << ind(indent) << "std::exception_ptr " << signal << ";\n";
        // `else:` runs only when the try body completes normally -- no exception, no return/break/continue --
        // and outside the handlers' reach, so it is guarded by a flag the body's last statement sets.
        std::string completed_flag;
        if (!orelse.empty()) {
            completed_flag = "__natpy_try_completed" + id;
            out << ind(indent) << "bool " << completed_flag << " = false;\n";
        }

        out << ind(indent) << "try {\n";
        push_scope();
        if (bare) ++protected_yield_depth_;
        if (idx < node.children.size()) emit_block_stmts(out, node.children[idx], indent + 1);
        if (bare) --protected_yield_depth_;
        pop_scope();
        if (!completed_flag.empty()) out << ind(indent + 1) << completed_flag << " = true;\n";
        ++idx;
        out << ind(indent) << "} catch (NatPy::rt::NatpyThrown& __natpy_thrown) {\n";
        out << ind(indent + 1) << exc << " = std::move(__natpy_thrown.exc);\n";
        if (!signal.empty()) {
            out << ind(indent) << "} catch (const NatPy::rt::GeneratorExitSignal&) {\n";
            out << ind(indent + 1) << signal << " = std::current_exception();\n";
        }
        out << ind(indent) << "} catch (...) {\n";
        out << ind(indent + 1) << exc << " = NatPy::rt::natpy_translate_foreign();\n";
        out << ind(indent) << "}\n";

        out << ind(indent) << "if (" << exc << (signal.empty() ? "" : " || " + signal) << ") {\n";
        out << ind(indent + 1) << "NatPy::rt::NatpyHandlingScope __natpy_handling" << id << "(" << exc << ");\n";
        bool first = true;
        bool exhaustive = false;
        for (size_t h = 0; h < handlers.size() && idx < node.children.size() && !exhaustive; ++h, ++idx) {
            if (!handlers[h].is_node()) continue;
            const AstNode& handler = handlers[h].as_node();
            const TypedNode& body = node.children[idx];
            const std::vector<std::string> types = handler_cpp_types(handler);
            // A bare `except:` matches everything handled; `except Exception`/`except BaseException` every NatPy
            // exception, which is everything but the close signal. The handlers after them are unreachable, as in
            // Python.
            const bool names_root = std::find(types.begin(), types.end(), "NatPy::rt::Exception") != types.end();
            // `except BaseException` / `except GeneratorExit` see the close signal too (a bare `except:` already
            // matches everything).
            const bool sees_signal = !signal.empty() && handler_catches_close(handler);
            exhaustive = types.empty() || (names_root && (signal.empty() || sees_signal));
            out << (first ? ind(indent + 1) : " else ");
            if (!exhaustive) {
                out << "if (";
                if (sees_signal) out << signal << " || ";
                if (names_root) {
                    out << exc;
                } else {
                    for (size_t t = 0; t < types.size(); ++t) {
                        out << (t == 0 ? "" : " || ") << "NatPy::rt::natpy_isa<" << types[t] << ">(" << exc
                            << ".get())";
                    }
                }
                out << ") ";
            }
            out << "{\n";
            first = false;
            push_scope();
            const std::string bound_name = handler.string_field("name").value_or("");
            if (!bound_name.empty()) {
                // `e` is the handled object as the clause's class: its one member's, or a tuple's nearest common
                // class (the checker's binding type).
                std::string cls = body.type.has_value() ? bare_reference_inner_type(*body.type, own_.dotted_name, &ctx_)
                                                        : types.front();
                std::string bound_value = "NatPy::rt::natpy_caught<" + cls + ">(" + exc + ")";
                if (sees_signal) {
                    // Closing: the clause binds a fresh `GeneratorExit()`, as in CPython. A bare `raise` still
                    // rethrows the signal itself, and raising this object ends the close normally (generator.h).
                    TypeId gid = class_id_for_name("GeneratorExit");
                    std::string gcls = gid.name.empty() ? std::string("NatPy::rt::Exception") : render_class_name(gid);
                    bound_value = "(" + signal + " ? NatPy::rt::Ref<" + cls + ">(NatPy::rt::natpy_make_ref<" + gcls +
                                  ">()) : NatPy::rt::Ref<" + cls + ">(" + bound_value + "))";
                }
                out << ind(indent + 2) << "auto " << cpp_safe_identifier(bound_name) << " = " << bound_value << ";\n";
                mark_declared(bound_name);
            }
            raise_contexts_.push_back({false, exc, signal});
            emit_block_stmts(out, body, indent + 2);
            raise_contexts_.pop_back();
            pop_scope();
            out << ind(indent + 1) << "}";
        }
        if (!exhaustive) {
            out << " else {\n";
            out << ind(indent + 2) << "NatPy::rt::natpy_reraise(" << exc << ");\n";
            out << ind(indent + 1) << "}";
        }
        out << "\n";
        out << ind(indent) << "}\n";
        // Unreachable handlers after an exhaustive one are skipped.
        idx = 1 + handlers.size();

        if (!orelse.empty() && idx < node.children.size()) {
            out << ind(indent) << "if (" << completed_flag << ") {\n";
            push_scope();
            emit_block_stmts(out, node.children[idx], indent + 1);
            pop_scope();
            out << ind(indent) << "}\n";
            ++idx;
        }
        --indent;
        out << ind(indent) << "}\n";
    }

    // Raise-statement lowering (exceptions.md §5-6): `raise X` is natpy_raise, which throws the carrier and, inside
    // a handler, chains the handled exception as `X.__context__`; `raise X from Y` sets `X.__cause__` first, and
    // CPython's `__suppress_context__`.
    void emit_raise(std::ostream& out, const TypedNode& node, int indent) {
        if (node.children.empty()) {
            emit_bare_reraise(out, indent, static_cast<int>(raise_contexts_.size()) - 1);
            return;
        }
        const TypedNode& exc = node.children[0];
        // `raise Builtin(args...)` [`from cause`]: lowered out of line from the call's own arguments, decided on the
        // typed node (builtin_exception_construction), never on the text the expression would have rendered.
        if (const BuiltinExceptionConstruction* ctor = builtin_exception_construction(exc)) {
            if (node.children.size() == 1) {
                out << ind(indent) << builtin_exception_raise_text(*ctor, exc.children, 0) << ";\n";
            } else {
                out << ind(indent) << "NatPy::rt::natpy_raise_from<" << ctor->cls << ">("
                    << exception_args_lambda(exc.children, 0) << ", [&]() { return " << emit_expr(node.children[1])
                    << "; });\n";
            }
            return;
        }
        const std::string exc_text = lead(out, indent, exc, Lifetime::Block, [&] { return emit_expr(exc); });
        if (node.children.size() == 1) {
            out << ind(indent) << "NatPy::rt::natpy_raise(" << exc_text << ");\n";
            return;
        }
        // Wrapped in its own compound statement, so repeated raises in one function never collide on the name.
        out << ind(indent) << "{ auto __exc = " << exc_text << "; __exc->" << exception_member(exc.type, "cause") << " = "
            << emit_expr(node.children[1]) << "; __exc->" << exception_member(exc.type, "suppress_context")
            << " = true; NatPy::rt::natpy_raise(std::move(__exc)); }\n";
    }

    // `slice_node` is the Slice AST's own already-typed TypedNode
    // (checker.cpp's type_expr Slice case) -- its children are up to 3 typed
    // sub-expressions in fixed lower/upper/step order, present only for the
    // bounds the source actually wrote; `slice_node.ast` (the real Slice AST
    // node) says which of the (up to 3) children is which. Each present bound
    // is emitted through the ordinary, fully general `emit_expr` -- any
    // int-typed expression works (an attribute access, a call, arithmetic,
    // ...).
    // Slice syntax as a first-class `slice` value (the key passed to a user item dunder, or boxed
    // into an `object` slot) -- the native container fast paths take emit_slice_literal instead.
    std::string emit_slice_value(const TypedNode& slice_node) {
        std::string lit = emit_slice_literal(slice_node);
        return render_class_name(class_id_for_name("slice")) + lit.substr(lit.find('('));
    }

    // One slice bound (slice syntax or a `slice(...)` argument): `None` is an absent bound.
    std::string emit_slice_bound(const TypedNode& bound) {
        if (bound.ast != nullptr && is_none_literal(*bound.ast)) return "std::nullopt";
        return emit_expr(bound);
    }

    // `Slice(lower, upper, step)` is a constructor call: its bounds are evaluated in Python's order when that is
    // observable (control-flow.md §5).
    std::string emit_slice_literal(const TypedNode& slice_node) {
        return with_prelude(slice_node, [&] { return slice_literal_text(slice_node); });
    }

    std::string slice_literal_text(const TypedNode& slice_node) {
        const AstNode* slice_ast = slice_node.ast;
        size_t child_idx = 0;
        auto part = [&](const char* field) -> std::string {
            if (slice_ast == nullptr || slice_ast->child(field) == nullptr) return "std::nullopt";
            if (child_idx >= slice_node.children.size()) return "std::nullopt";
            return emit_slice_bound(slice_node.children[child_idx++]);
        };
        std::string lower = part("lower");
        std::string upper = part("upper");
        std::string step = part("step");
        return "NatPy::rt::Slice(" + lower + ", " + upper + ", " + step + ")";
    }

    // ---- expressions -----------------------------------------------------------

    // A fixed-shape tuple converted into a `tuple[T, ...]` (tuple.md §6).
    std::string var_tuple_from_fixed(const std::string& text, const ResolvedType& target) {
        std::string inner = bare_reference_inner_type(target, own_.dotted_name, &ctx_);
        if (target.id.name == "_RangeSequence") return "NatPy::rt::natpy_make_init<" + inner + ">(" + text + ")";
        return inner + "::natpy_from_fixed(" + text + ")";
    }

    // The declaration naming the value of `text` for a lambda that reads it piece by piece, and how to read it back out.
    struct HeldValue {
        std::string name;
        std::string decl;
        std::string read;
        bool place = false;  // `read` names the value where it is
    };

    // A reference only to a place, which outlives the lambda: anything with a call in it (`make()->n`) may
    // point into a temporary that dies with the declaration, so it is held by value and its pieces are moved out.
    HeldValue hold_value(const std::string& text, bool place, const std::string& hint) {
        const std::string local = fresh_temp_name(hint);
        if (place) return {local, "auto&& " + local + " = " + text + "; ", local, true};
        return {local, "auto " + local + " = " + text + "; ", "std::move(" + local + ")", false};
    }

    // `text`, a fixed tuple of static type `from`, as the tuple type `to` (tuple.md §6): a `tuple[T, ...]` or a class
    // it derives from, or a fixed tuple, element by element where C++'s own tuple conversion does not reach. A
    // nullable `from` (into a nullable `to`) keeps its None.
    std::string convert_tuple(const std::string& text, bool place, const ResolvedType& from, const ResolvedType& to) {
        const std::string to_cpp = cpp_storage_type(to, own_.dotted_name, &ctx_);
        if (cpp_storage_type(from, own_.dotted_name, &ctx_) == to_cpp) return text;
        ResolvedType held = from;
        held.set_nullable(false);
        if (from.nullable) {
            const HeldValue value = hold_value(text, place, "__held");
            return "[&]() -> " + to_cpp + " { " + value.decl + "if (!" + value.name + ".has_value()) return " + to_cpp +
                   "(); return " + to_cpp + "(" + convert_tuple_element(value.read + ".value()", value.place, held, to) + "); }()";
        }
        if (!is_fixed_tuple(to)) {
            if (to.id.args.size() != 1) return text;
            const TypeId& elem = to.id.args[0];
            ResolvedType uniform = from;
            uniform.id.args.assign(from.id.args.size(), elem);
            // `natpy_from_fixed` converts plain elements itself.
            const bool nested = std::any_of(from.id.args.begin(), from.id.args.end(), [&](const TypeId& a) {
                return a.module.empty() && a.name == "tuple" && !(elem.module.empty() && elem.name == "object");
            });
            return var_tuple_from_fixed(nested ? convert_tuple(text, place, held, uniform) : text,
                                        ResolvedType{TypeId{"builtins", "_VarTuple", {elem}}, TypeCategory::Reference});
        }
        ResolvedType bare = to;
        bare.set_nullable(false);
        const std::string bare_cpp = cpp_storage_type(bare, own_.dotted_name, &ctx_);
        if (from.id.args.size() != to.id.args.size()) return text;
        const HeldValue value = hold_value(text, place, "__tuple");
        std::string elements;
        for (size_t i = 0; i < from.id.args.size(); ++i) {
            elements += (i == 0 ? "" : ", ") +
                        convert_tuple_element("std::get<" + std::to_string(i) + ">(" + value.read + ")", value.place,
                                              classify_nested_type_id(from.id.args[i], ctx_),
                                              classify_nested_type_id(to.id.args[i], ctx_));
        }
        return "[&] { " + value.decl + "return " + bare_cpp + "{" + elements + "}; }()";
    }

    std::string convert_tuple_element(const std::string& text, bool place, const ResolvedType& from, const ResolvedType& to) {
        const std::string to_cpp = cpp_storage_type(to, own_.dotted_name, &ctx_);
        if (cpp_storage_type(from, own_.dotted_name, &ctx_) == to_cpp || from.is_none_marker) return text;
        if (is_fixed_tuple(from) && !(to.id.module.empty() && to.id.name == "object")) {
            return convert_tuple(text, place, from, to);
        }
        ResolvedType result = to;
        if (!from.nullable) result.set_nullable(false);
        return apply_steps(natpy::sema::conversion_steps(from, result), nullptr, from, text, place);
    }

    // Whether `node`, a call or getter read lowered to a C++ `void` expression, is read for its value -- `y = g()`,
    // `print(a.p)` -- rather than run as a statement, returned from a `void` function or converted by its slot.
    bool reads_void_result(const TypedNode& node) const {
        return node.type.has_value() && node.type->is_none_marker && &node != discarded_value_node_ &&
               !node.annotations.conversions.has(ConversionKind::NoneToSlot);
    }

    // That value: None, once the expression ran, in the storage of a None-typed value (cpp_storage_type).
    static std::string void_result_value(const std::string& text) {
        return "(" + text + ", NatPy::rt::NullableRef<NatPy::rt::object>())";
    }

    // The conversions `emit_expr` applies around an already-computed base expression text for
    // `node` -- `std::move`, then its conversion chain in order (NullableUpcast applies only where a
    // parameter or closure result spells it, upcast_into_marked_slot). Factored out so a caller that must supply
    // its OWN base text (`emit_aug_assign`'s index hoisting: one raw hoisted local, two
    // independently-cast consumers -- the `__getitem__` read and the `__setitem__` write,
    // whose key parameters may genuinely differ, functions-and-calls.md §11) can apply a
    // specific node's conversions without re-running `emit_expr_inner` (which would
    // re-evaluate the underlying expression, defeating the hoist).
    static std::optional<ResolvedType> tuple_step(const TypedNode& node) {
        const ResolvedType* to = node.annotations.conversions.target(ConversionKind::Tuple);
        return to != nullptr ? std::optional<ResolvedType>(*to) : std::nullopt;
    }
    static std::optional<ResolvedType> type_after_tuple_step(const TypedNode& node) {
        std::optional<ResolvedType> to = tuple_step(node);
        return to.has_value() ? to : node.type;
    }

    std::string converted_tuple(const TypedNode& node, const std::string& text) {
        return converted_tuple(text, read_in_storage(node), node.type, *node.annotations.conversions.target(ConversionKind::Tuple));
    }

    std::string converted_tuple(const std::string& text, bool place, const std::optional<ResolvedType>& from,
                                const ResolvedType& to) {
        if (!from.has_value() || !is_fixed_tuple(*from)) return var_tuple_from_fixed(text, to);
        if (is_fixed_tuple(to) && !tuple_reaches_only_by_element(from->id, to.id)) {
            return to.nullable ? text : cpp_storage_type(to, own_.dotted_name, &ctx_) + "(" + text + ")";
        }
        return convert_tuple(text, place, *from, to);
    }

    std::string apply_expr_conversions(const TypedNode& node, std::string text) {
        // Refcount elision (S5.5): the ownership/borrow analysis proved this
        // read is a true last use of an owned handle flowing into an
        // ownership sink (docs/04-compiler-internals/refcount-elision.md). Steal instead of
        // retain -- rides Ref<T>'s move constructor / move-assignment. Applied
        // to the value itself, inside any conversion below: `std::move` around
        // a conversion's result would turn that prvalue into an xvalue, which
        // an `auto&&` binding no longer lifetime-extends.
        if (node.annotations.gives_up()) {
            // emit_expr_inner already moved the storage of a local it unwraps; a read checked by a cast copies.
            const bool whole = !node.annotations.narrowed_from.has_value() && !moved_in_storage(node);
            // C++ moves a returned local by itself, except on the way through a `finally`, which stores it first.
            const bool returned = node.annotations.consume == TypedAnnotations::Consume::Return && finally_stack_.empty();
            if (whole && !returned) text = "std::move(" + text + ")";
        }
        return apply_steps(node.annotations.conversions, &node, node.type, std::move(text), read_in_storage(node));
    }

    // `text`, of static type `have`, through the steps of `chain` in order; `value` is the expression it is the value
    // of, if it has one. NullableUpcast is left to where a parameter or closure result spells it
    // (upcast_into_marked_slot). `place`: whether `text` names storage (is_place).
    std::string apply_steps(const ConversionChain& chain, const TypedNode* value, std::optional<ResolvedType> have,
                            std::string text, bool place) {
        for (const Conversion& step : chain.steps()) {
            switch (step.kind) {
                case ConversionKind::Unbox:
                case ConversionKind::NullableUpcast:  // its slot spells it (upcast_ref_into_nullable)
                    continue;
                case ConversionKind::Unwrap:
                    place = place && is_optional_storage(*have) && !have->is_type_param;
                    text = narrowed_unwrap_expr(text, *have);
                    if (step.to.has_value()) have = step.to;
                    continue;
                case ConversionKind::FromObject:
                    text = value_from_object(*step.to, text);
                    break;
                case ConversionKind::Downcast:
                    text = downcast(text, have->nullable, *step.to);
                    break;
                case ConversionKind::Tuple:
                    text = converted_tuple(text, place, have, *step.to);
                    // Into `Base | None`: C++ chains no two conversions of its own.
                    if (value != nullptr && value->annotations.slot.has_value() && value->annotations.slot->nullable &&
                        !is_fixed_tuple(*step.to) && value->annotations.slot->id.name != step.to->id.name &&
                        value->annotations.slot->id.name != "object" && !value->annotations.slot->is_type_param) {
                        ResolvedType base = *value->annotations.slot;
                        base.set_nullable(false);
                        text = "static_cast<" + cpp_storage_type(base, own_.dotted_name, &ctx_) + ">(" + text + ")";
                    }
                    break;
                case ConversionKind::Variance:
                    if (value != nullptr) text = generator_into_slot(text, *value, std::nullopt);
                    text = wrap_variance_view(text, step);
                    break;
                case ConversionKind::Number:
                case ConversionKind::Upcast:
                    if (erased_enum_as(have, *step.to)) break;
                    [[fallthrough]];
                case ConversionKind::ExactCast:
                    // A bare `self` is the raw `this`; a cast to a handle needs one.
                    if (text == "this") text = "NatPy::rt::natpy_self_ref(this)";
                    text = "static_cast<" + cpp_storage_type(*step.to, own_.dotted_name, &ctx_) + ">(" + text + ")";
                    break;
                case ConversionKind::Box:
                    if (text == "this") {
                        text = have->category == TypeCategory::Value ? "(*this)" : "NatPy::rt::natpy_self_ref(this)";
                    }
                    // A closure is boxed as the `Callable` it is: its own C++ type has no name to be boxed under.
                    if (value != nullptr && value->kind == TypedNodeKind::Lambda && have.has_value() && have->id.name == "Callable") {
                        text = cpp_storage_type(*have, own_.dotted_name, &ctx_) + "(" + text + ")";
                    }
                    text = wrap_box(text, have, place);
                    break;
                case ConversionKind::NoneResult:
                    text = wrap_none_result(*value, text);
                    break;
                case ConversionKind::NoneToSlot:
                    // It runs, then is the slot's None.
                    text = "((void)(" + text + "), NatPy::rt::natpy_none)";
                    break;
            }
            place = false;
            if (step.to.has_value()) have = step.to;
        }
        return text;
    }

    std::string emit_expr(const TypedNode& node) {
        // A temporary that holds the pointer of an object, where its handle is asked for.
        if (temporary_of(node) == Operand::Temporary::Borrowed) {
            return "NatPy::rt::natpy_borrow_to_owned(" + emit_operand(node) + ")";
        }
        return emit_operand(node);
    }

    // Whether a conversion of `n` is written where it is read; its slot spells a NullableUpcast.
    static bool converts(const TypedNode& n) {
        const std::vector<Conversion>& steps = n.annotations.conversions.steps();
        return std::any_of(steps.begin(), steps.end(),
                           [](const Conversion& step) { return step.kind != ConversionKind::NullableUpcast; });
    }

    // `node`'s value, or the pointer a borrowed temporary holds.
    std::string emit_operand(const TypedNode& node) {
        if (auto hoisted = hoisted_expr_text_.find(&node); hoisted != hoisted_expr_text_.end()) return hoisted->second;
        return with_prelude(node, [&] {
            std::string text = emit_expr_inner(node);
            if (node.annotations.iterates_genexpr) text += "->__iter__()";
            // A field or module-variable read the rest of its expression may release (S5.8, store-effects.md): an
            // owning prvalue that lives until the full-expression ends.
            if (node.annotations.pin_read) text = "NatPy::rt::natpy_copy(" + text + ")";
            if (node.annotations.iterates_genexpr || node.annotations.pin_read || converts(node)) own_prelude_->result.clear();
            return apply_expr_conversions(node, std::move(text));
        });
    }

    // ---- statements an expression needs first (control-flow.md §5) ---------------------------------------------

    // The hoist `n` (a subscript load) reads with no check and no call, or null.
    const std::pair<std::string, std::string>* node_hoist_unchecked(const TypedNode& n) const {
        if (n.ast == nullptr || (n.ast->child("ctx") != nullptr && n.ast->child("ctx")->kind() != "Load")) {
            return nullptr;
        }
        const auto* h = subscript_hoist(n);
        if (h == nullptr || !hoisted_index_unchecked(n, h->first)) return nullptr;
        const HoistShape* shape = hoist_shape(h->first);
        if (shape != nullptr && shape->kind == natpy::ir::HoistKind::Array && array_ctype_.count(h->first) == 0) {
            return nullptr;
        }
        return h;
    }

    // `node`'s expression, rendered by `render`. The statements it needs first go to whoever leads it -- the statement
    // it belongs to (`led`), or the expression it is a leading operand of -- and otherwise into a lambda around it.
    template <typename Render>
    std::string with_prelude(const TypedNode& node, Render render) {
        if (auto slot = operand_slots_.find(&node); slot != operand_slots_.end()) {
            auto [group, i] = slot->second;
            ++group->reads[i];
            if (group->texts[i].has_value()) return *group->texts[i];
            operand_slots_.erase(slot);
            const bool hoist = group->operands[i].hoist();
            std::string text = render_with_operands(node, group->operands[i].leads ? &group->preludes[i] : nullptr, render);
            if (hoist && !group->preludes[i].result.empty()) {
                group->locals[i] = text;  // its own statements already left it in a local
            } else if (hoist) {
                group->locals[i] = "__v" + std::to_string(value_local_counter_++);
                group->values[i] = std::move(text);
                text = group->locals[i];
            }
            if (group->operands[i].temporary == Operand::Temporary::Given) text = "std::move(" + text + ")";
            group->texts[i] = text;
            operand_slots_[&node] = {group, i};
            return text;
        }
        Prelude* into = nullptr;
        if (auto lead = led_.find(&node); lead != led_.end()) {
            into = lead->second;
            led_.erase(lead);
        }
        return render_with_operands(node, into, render);
    }

    // Whether the operand `node`, just rendered, is a local that statements ahead of the expression built.
    bool built_ahead(const TypedNode& node) const {
        auto slot = operand_slots_.find(&node);
        return slot != operand_slots_.end() && !slot->second.first->preludes[slot->second.second].result.empty();
    }

    // The local `node`, an operand of the expression being rendered, is evaluated into ahead of it.
    Operand::Temporary temporary_of(const TypedNode& node) const {
        auto slot = operand_slots_.find(&node);
        return slot != operand_slots_.end() ? slot->second.first->operands[slot->second.second].temporary
                                            : Operand::Temporary::None;
    }

    template <typename Render>
    std::string render_with_operands(const TypedNode& node, Prelude* into, Render render) {
        OperandGroup group;
        if (unordered_.count(&node) == 0 && !forced_call_receiver_text_.has_value()) {
            group.operands = evaluation_order().operands(node);
        }
        for (Operand& o : group.operands) {
            if (o.temporary == Operand::Temporary::Given && read_twice_.count(o.node) != 0) o.temporary = Operand::Temporary::Held;
        }
        const size_t n = group.operands.size();
        group.preludes.resize(n);
        group.locals.resize(n);
        group.values.resize(n);
        group.texts.resize(n);
        group.reads.resize(n);
        for (size_t i = 0; i < n; ++i) operand_slots_[group.operands[i].node] = {&group, i};
        Prelude own;
        Prelude* const outer = std::exchange(own_prelude_, &own);
        const bool outer_in_lambda = std::exchange(own_prelude_in_lambda_, into == nullptr);
        std::string text = render();
        own_prelude_in_lambda_ = outer_in_lambda;
        own_prelude_ = outer;
        for (size_t i = 0; i < n; ++i) operand_slots_.erase(group.operands[i].node);
        // The lowering must write a hoisted operand, and a given one once (ownership-ir.md §4).
        for (size_t i = 0; i < n; ++i) {
            const Operand& o = group.operands[i];
            const bool dropped = o.hoist() && group.reads[i] == 0;
            const bool twice = o.temporary == Operand::Temporary::Given && !o.node->type->is_generator && group.reads[i] > 1;
            if (!dropped && !twice) continue;
            if (natpy::ir::verify_requested()) {
                throw std::logic_error("internal error: operand " + std::to_string(i + 1) + " of the expression on line " +
                                       std::to_string(node.span.line.value_or(0)) + ", evaluated ahead of it, is " +
                                       (dropped ? "never read" : "given up and read twice"));
            }
            std::set<const TypedNode*>& avoided = dropped ? unordered_ : read_twice_;
            const TypedNode* const cause = dropped ? &node : o.node;
            avoided.insert(cause);
            text = render_with_operands(node, into, render);
            avoided.erase(cause);
            return text;
        }
        Prelude all;
        for (size_t i = 0; i < n; ++i) {
            all.append(std::move(group.preludes[i]));
            if (!group.values[i].empty()) add_value_local(all, group, i);
        }
        all.append(std::move(own));
        if (into != nullptr) {
            into->result = own.result;
            into->append(std::move(all));
            return text;
        }
        return all.empty() ? text : in_lambda(all, text);
    }

    // Declares the local of hoisted operand `i`. One held by value is initialized in place by a value-producing operand and
    // copied from a read, so a later operand rebinding what it read cannot change it; a reference is never kept, since a
    // member of a temporary (`f().field`) would dangle once the declaration ends. A given one is empty afterwards.
    void add_value_local(Prelude& to, const OperandGroup& group, size_t i) {
        using Temporary = Operand::Temporary;
        const Operand& operand = group.operands[i];
        const std::string& local = group.locals[i];
        if (operand.temporary == Temporary::Borrowed) return to.add("auto " + local + " = (" + group.values[i] + ").get();");
        const bool given = operand.temporary == Temporary::Given && !operand.node->type->is_generator;
        to.add("auto " + local + " = " + group.values[i] + ";", !given && !released_quietly(operand.node->type));
    }

    // Whether nobody can tell that a local of this type lives to the end of its block: a number, a string, None.
    bool released_quietly(const std::optional<ResolvedType>& t) const {
        if (!t.has_value() || t->is_generator || t->is_type_param) return false;
        if (t->is_none_marker || t->is_native_cpp) return true;
        if (!is_builtins_module(t->id.module)) {
            const ClassInterface* ci = find_class_interface(t->id, ctx_);
            if (ci == nullptr) return false;
            if (ci->enum_kind != natpy::sema::EnumKind::None) return true;
            return ci->is_value_type && ci->type_params.empty() &&
                   std::none_of(ci->methods.begin(), ci->methods.end(), [](const ResolvedFunction& m) { return m.name == "__del__"; }) &&
                   std::all_of(ci->fields.begin(), ci->fields.end(), [&](const ResolvedField& f) { return released_quietly(f.type); });
        }
        const std::string& name = t->id.name;
        if (name == "tuple") {
            return std::all_of(t->id.args.begin(), t->id.args.end(),
                               [&](const TypeId& a) { return released_quietly(classify_nested_type_id(a, ctx_)); });
        }
        return name == "int" || name == "float" || name == "bool" || name == "str" || name == "bytes";
    }

    std::string in_lambda(const Prelude& prelude, const std::string& value) {
        const bool lines = prelude.statements.size() > 3 ||
                           std::any_of(prelude.statements.begin(), prelude.statements.end(),
                                       [](const std::string& s) { return s.find('\n') != std::string::npos; });
        if (!lines) {
            std::string out = "[&] { ";
            for (const std::string& s : prelude.statements) out += s + " ";
            return out + "return " + value + "; }()";
        }
        std::ostringstream oss;
        oss << "[&] {\n";
        write_prelude(oss, prelude, 1);
        oss << ind(1) << "return " << value << ";\n}()";
        return oss.str();
    }

    // `block`'s lines, each ended, one level deeper than written; a `#line` stays at the margin.
    std::vector<std::string> indented_lines(const std::string& block, int indent = 1) {
        std::vector<std::string> out;
        for (size_t from = 0; from < block.size();) {
            const size_t end = std::min(block.find('\n', from), block.size());
            const bool indents = end > from && block[from] != '#';
            out.push_back((indents ? ind(indent) : "") + block.substr(from, end - from) + "\n");
            from = end + 1;
        }
        return out;
    }

    // After a prelude, the statement it belongs to is still on its own Python line.
    void restate_line(std::ostream& out, const Prelude& prelude) {
        if (prelude.empty() || !ctx_.emit_line_directives || !last_line_no_.has_value() || last_line_file_.empty()) return;
        out << "#line " << *last_line_no_ << " \"" << escape_line_directive_path(last_line_file_) << "\"\n";
    }

    void write_prelude(std::ostream& out, const Prelude& prelude, int indent) {
        for (const std::string& s : prelude.statements) {
            for (const std::string& line : indented_lines(s, indent)) out << line;
        }
    }

    // How long a statement lets the locals of its value's prelude live.
    enum class Lifetime {
        Block,  // to the end of the C++ block: nothing follows the statement there, or the caller braces it
        Quiet,  // likewise, so only locals whose release nobody can tell: any other prelude goes into a lambda
    };
    struct Led {
        std::string text;
        Prelude prelude;
    };
    // `value`, the first thing a statement evaluates, as `render` renders it (through emit_expr), and what must run before
    // the statement.
    template <typename Render>
    Led led(const TypedNode& value, Lifetime lifetime, Render render) {
        Led out;
        led_[&value] = &out.prelude;
        out.text = render();
        led_.erase(&value);
        if (lifetime == Lifetime::Quiet && out.prelude.holds) {
            out.text = in_lambda(out.prelude, out.text);
            out.prelude = {};
        }
        return out;
    }
    // The same, writing the prelude to `out`.
    template <typename Render>
    std::string lead(std::ostream& out, int indent, const TypedNode& value, Lifetime lifetime, Render render) {
        Led l = led(value, lifetime, render);
        write_prelude(out, l.prelude, indent);
        restate_line(out, l.prelude);
        if (l.text.find('\n') == std::string::npos) return l.text;
        // A closure's lines stand under the statement they belong to.
        std::string text;
        for (const std::string& line : indented_lines(l.text, indent)) text += line;
        text.erase(0, std::min(ind(indent).size(), text.find_first_not_of(' ')));
        if (text.ends_with('\n')) text.pop_back();
        return text;
    }
    // The test of the `if` statement `node`, in its parentheses. One that is a branch hint (`if unlikely(x < 0):`,
    // cpp-glue.md) puts the standard C++20 attribute on the branch, which every backend honors -- MSVC has no
    // expression-position `__builtin_expect`.
    Led led_test(const TypedNode& node) {
        const TypedNode& test = node.children[0];
        const std::optional<std::string>& hint = test.annotations.cython_native_call;
        const bool hinted = (hint == "likely" || hint == "unlikely") && test.children.size() == 1;
        const TypedNode& tested = hinted ? test.children[0] : test;
        Led out = led(tested, Lifetime::Quiet, [&] { return emit_condition(tested); });
        out.text = "(" + out.text + ") " + (hinted ? "[[" + *hint + "]] " : "");
        return out;
    }

    // Writes a statement that ends before the next one starts: `statement(indent)` in a block of its own when its
    // prelude holds an object.
    template <typename Statement>
    void write_led(std::ostream& out, int indent, const Prelude& prelude, Statement statement) {
        if (prelude.holds) out << ind(indent++) << "{\n";
        write_prelude(out, prelude, indent);
        restate_line(out, prelude);
        statement(indent);
        if (prelude.holds) out << ind(indent - 1) << "}\n";
    }

    const EvaluationOrder& evaluation_order() {
        if (!evaluation_order_.has_value()) {
            evaluation_order_.emplace(own_, ctx_, [this](const TypedNode& n) { return names_class_value(n); },
                                      [this](const TypedNode& n) { return node_hoist_unchecked(n) != nullptr; },
                                      [this](const TypedNode& n) { return hoisted_expr_text_.count(&n) != 0; });
        }
        return *evaluation_order_;
    }
    std::optional<EvaluationOrder> evaluation_order_;
    // The local a declaration is about to give a container built in statements to: they fill it themselves.
    struct BuiltAs {
        std::string name;
        std::string cpp_type;
        bool used = false;
    };
    std::map<const TypedNode*, BuiltAs> built_as_;
    // The value of the `return` being emitted, when nothing has to happen between it and leaving the function.
    const TypedNode* returned_ = nullptr;
    int value_local_counter_ = 0;

    // emit_expr for the one context where an extra, pre-existing self-wrap
    // is always safe to drop: the sole condition of a construct with its
    // own mandatory single pair of C++ syntax parens (`if (...)`,
    // `while (...)`, the negated form inside a lowered `assert`). Every
    // other emit_expr call site (operator operands, call arguments, ...)
    // must NOT do this -- the "right" amount of wrapping there depends on
    // surrounding precedence/syntax that this shortcut doesn't reason
    // about, so don't reuse it outside a bare `if`/`while`/`assert`-style
    // condition slot.
    // True iff `t` is a compiled NatPy class -- reference or @value_type,
    // never a numeric/bool primitive or a compiler-builtin type
    // (list/dict/set/str/range/tuple/object/... -- all `is_builtins_module`,
    // since a user-authored class always carries its own defining module's
    // dotted name, types.h's own TypeId comment) -- i.e. exactly the set of
    // types that can declare their own `__bool__` and so need
    // emit_condition's natpy_truthy dispatch below (dunder-methods.md §3).
    // Every builtin/primitive condition is deliberately left off this path:
    // rule 3 (builtin fast paths sacrosanct) plus the fact that they are
    // already truthiness-correct today for the cases that matter (a numeric
    // primitive's own C++ truthiness; a reference's `Ref<T>`/`NullableRef<T>`
    // `explicit operator bool()` non-null check) -- routing them through an
    // extra function call here would add overhead to the overwhelmingly
    // common `if x > 0:` / `if flag:` case for zero behavior change.
    bool condition_type_is_user_class(const std::optional<ResolvedType>& t) {
        if (!t.has_value()) return false;
        // An interface (an ABC/Protocol-typed variable) holds a class that may declare `__bool__`/`__len__` too.
        if (t->category != TypeCategory::Value && t->category != TypeCategory::Reference &&
            t->category != TypeCategory::Interface)
            return false;
        if (is_builtins_module(t->id.module)) return false;
        return find_class_interface(t->id, ctx_) != nullptr;
    }

    // emit_expr for the one context where an extra, pre-existing self-wrap
    // is always safe to drop: the sole condition of a construct with its
    // own mandatory single pair of C++ syntax parens (`if (...)`,
    // `while (...)`, the negated form inside a lowered `assert`). Every
    // other emit_expr call site (operator operands, call arguments, ...)
    // must NOT do this -- the "right" amount of wrapping there depends on
    // surrounding precedence/syntax that this shortcut doesn't reason
    // about, so don't reuse it outside a bare `if`/`while`/`assert`-style
    // condition slot.
    //
    // dunder-methods.md §3: when the condition's static type is a
    // compiled class (reference or @value_type), route it through
    // natpy_truthy (dunder_concepts.h) so a declared `__bool__` is honored
    // and a class without one still defaults to `true` for a non-null
    // reference -- exactly `bool(obj)`'s own emit_call branch above, reused
    // rather than duplicated. Every other condition (numeric, already-
    // `bool`, comparisons, ...) keeps its exact prior direct-emission path,
    // untouched.
    // A builtin `str`/`list`/`dict`/`set`/`frozenset` condition
    // (`if some_str:`, `while some_list:`, ...) must route through
    // natpy_truthy so that type's own length-based `__bool__` (builtins.py)
    // is honored: a bare `Ref<T>` in a C++ `if`/`while` only tests
    // non-null, which for these container types is always true (the handle
    // stays a valid, non-null reference to an empty container) -- so an
    // empty container's condition/loop would silently read as truthy
    // forever, e.g. `while stack:` after `stack.pop()`-ing it empty.
    // A fixed-shape tuple (a `std::tuple`, which has no `operator bool`, or a nullable one's
    // `std::optional`) takes natpy_truthy too: truthy iff it has slots (and isn't None).
    // So does any other builtins class declaring (or inheriting) a `__bool__` (`bytes`, ...).
    bool condition_type_is_truthy_builtin_str(const std::optional<ResolvedType>& t) {
        if (!t.has_value() || !is_builtins_module(t->id.module)) return false;
        if (t->id.module.empty() && t->id.name == "tuple") return !t->is_generator;
        if (t->is_generator || t->category == TypeCategory::Value) return false;
        const ClassInterface* ci = find_class_interface(t->id, ctx_);
        // A `__len__` alone decides too (truth-test fallback): `Sequence[T]`/`Sized`/`Mapping[K, V]` variables.
        return ci != nullptr && (find_method_recursive(*ci, "__bool__", ctx_) != nullptr ||
                                 find_method_recursive(*ci, "__len__", ctx_) != nullptr);
    }

    std::string emit_condition(const TypedNode& node) {
        return truthy_expr(strip_one_paren_if_full(emit_expr(node)), node.type);
    }

    // Like emit_condition, but for the one spot that needs the *negation*
    // of a node's value as its mandatory-single-wrap condition (`assert`,
    // lowered to `if (!expr) throw`). When `expr` is itself already a bare
    // top-level negation (`x is not None` -> `!x.is_none()`, `y not in s`
    // -> `!s.contains(y)` -- a leading `!` applied, via `.`/`->`'s
    // tighter-than-unary-`!` precedence, to the whole remainder as one
    // postfix chain), negating it again would double-negate down to
    // `!(!x.is_none())`. Double negation cancels, so drop the leading `!`
    // and use the un-negated form directly instead of re-wrapping it.
    std::string emit_negated_condition(const TypedNode& node) {
        // Same truthiness routing as emit_condition (`if not some_str:` must consult
        // `builtins::str::__bool__`, not just the handle's non-null state).
        std::string text = emit_expr(node);
        std::string truthy = truthy_expr(strip_one_paren_if_full(text), node.type);
        if (truthy != strip_one_paren_if_full(text)) return "!" + truthy;
        if (text.size() >= 2 && text[0] == '!') return strip_one_paren_if_full(text.substr(1));
        return "!(" + strip_one_paren_if_full(text) + ")";
    }

    // `expr_text`, of static type `t`, as an `object` handle. A nullable `t` gives a `NullableRef<object>` whose
    // null is `None`: a `std::optional` is never itself the boxed value (natpy_box refuses one).
    std::string wrap_box(const std::string& expr_text, const std::optional<ResolvedType>& t, bool place = false) {
        // A nullable value (`int | None`, a nullable tuple) is None or the box of what it holds.
        if (t.has_value() && t->nullable && !t->is_generator && !t->is_none_marker) {
            if (t->is_type_param) return "NatPy::rt::natpy_to_nullable_object(" + expr_text + ")";
            if (is_optional_storage(*t)) {
                ResolvedType held = *t;
                held.set_nullable(false);
                if (!is_fixed_tuple(held) && held.id.name != "range") {
                    return "NatPy::rt::natpy_to_nullable_object(" + expr_text + ")";
                }
                const HeldValue value = hold_value(expr_text, place, "__held");
                const std::string object_t(kNullableObjectRefCppType);
                return "[&]() -> " + object_t + " { " + value.decl + "if (!" + value.name + ".has_value()) return " +
                       object_t + "(); return " + object_t + "(" + wrap_box(value.read + ".value()", held, value.place) + "); }()";
            }
        }
        // A generator's raw coroutine handle becomes an object as its `_Generator[T]` wrapper (the
        // same one an `Iterable[T]` slot gets), never boxed as its element type.
        if (t.has_value() && t->is_generator) {
            return "NatPy::rt::natpy_to_object(" + generator_as("_Generator", expr_text, place) + ")";
        }
        // A fixed tuple / a `range` held as `object` is the reference sequence it converts to in any
        // Iterable slot -- `tuple[J, ...]` (J: the slots' common type, else `object`) / the
        // `_RangeSequence` view -- so it answers `isinstance(o, Iterable[J])` (tuple.md §6,
        // builtins.md §3a); both report `tuple`/`range` as their class name.
        if (t.has_value() && !t->nullable && t->id.module.empty() && t->id.name == "tuple") {
            TypeId elem{"", "object", {}};
            bool uniform = !t->id.args.empty();
            for (const TypeId& a : t->id.args) uniform = uniform && a == t->id.args[0];
            if (uniform) elem = t->id.args[0];
            for (const TypeId& a : t->id.args) {
                if (a.nullable && !uniform) elem.nullable = true;
            }
            ResolvedType vt{TypeId{"builtins", "_VarTuple", {elem}}, TypeCategory::Reference};
            return "NatPy::rt::natpy_to_object(" + bare_reference_inner_type(vt, own_.dotted_name, &ctx_) +
                   "::natpy_from_fixed(" + expr_text + "))";
        }
        if (t.has_value() && !t->nullable && t->category == TypeCategory::Value &&
            (t->id.module.empty() || t->id.module == "builtins") && t->id.name == "range" && t->id.args.empty()) {
            ResolvedType view{TypeId{"builtins", "_RangeSequence", {}}, TypeCategory::Reference};
            return "NatPy::rt::natpy_to_object(NatPy::rt::natpy_make_init<" +
                   bare_reference_inner_type(view, own_.dotted_name, &ctx_) + ">(" + expr_text + "))";
        }
        if (t.has_value() && t->category == TypeCategory::Value) {
            if (t->id.module.empty() && t->id.name == "int") return "NatPy::rt::natpy_box<int64_t>(" + expr_text + ")";
            if (t->id.module.empty() && t->id.name == "float") return "NatPy::rt::natpy_box<double>(" + expr_text + ")";
            // Other value types (bool, @value_type dataclasses): box as-is.
            return "NatPy::rt::natpy_box(" + expr_text + ")";
        }
        // Reference/interface (Ref<U> or NullableRef<U>): a uniform
        // upcast-to-object cast -- NOT natpy_box (which would wrap a handle as a
        // value). Keeps nullness intact for the `object | None` case.
        if (t.has_value() && t->is_type_param) return "NatPy::rt::natpy_param_to_object(" + expr_text + ")";
        return "NatPy::rt::natpy_to_object(" + expr_text + ")";
    }

    // Realizes ConversionKind::Variance (generic-variance.md §6):
    // `NatPy::rt::natpy_variance_convert<TTo>(expr_text)` (runtime/include/natpy_rt/
    // detail/variance.h), with `TTo = cpp_storage_type(conv.to_type)` -- the
    // caller's own declared target, `TFrom` deduced from `expr_text`'s actual
    // C++ type. That recursive dispatcher is the single source of truth for
    // *how* to realize a checker-licensed conversion (identity, an upcast, a
    // nullable lift, a value boxed to `object`, or -- for a differing generic-
    // class slot -- routing through the target class's own synthesized
    // `G__variance_view` via `natpy_variance_traits<G<...>>::wrap<...>`,
    // emit_header.cpp's emit_variance_view); this function only ever supplies
    // the target type, never names a specific adapter class -- there is no
    // hand-written `<Name>CovariantView` lookup anymore, for ANY plan_
    // conversion-licensed shape (single-slot, multi-slot, nested, or
    // contravariant), only a checker-side structural-eligibility gate
    // (variance.h's view_ineligibility_reason, consulted by maybe_mark_
    // variance_conversion before this step is ever set).
    std::string wrap_variance_view(const std::string& expr_text, const Conversion& conv) {
        if (!conv.from.has_value()) {
            return "NatPy::rt::natpy_variance_convert<" + cpp_storage_type(*conv.to, own_.dotted_name, &ctx_) + ">(" +
                   expr_text + ")";
        }
        return wrap_variance_view(expr_text, *conv.from, *conv.to);
    }
    std::string wrap_variance_view(const std::string& expr_text, const ResolvedType& from, const ResolvedType& to) {
        std::string cpp_from = cpp_storage_type(from, own_.dotted_name, &ctx_);
        std::string cpp_to = cpp_storage_type(to, own_.dotted_name, &ctx_);
        // The same callable, at most held as `Callable | None`.
        if (from.id.name == "Callable" && !from.nullable && cpp_to == "std::optional<" + cpp_from + ">") {
            return cpp_to + "(" + expr_text + ")";
        }
        return "NatPy::rt::natpy_variance_convert<" + cpp_to + ">(static_cast<" + cpp_from + ">(" + expr_text + "))";
    }

    // Whether the read `node`, a last use, only unwraps its local: the move takes the reference out of the local itself.
    bool moved_in_storage(const TypedNode& node) {
        if (!node.annotations.gives_up() || node.kind != TypedNodeKind::Name || is_borrowed_name(node)) return false;
        const TypedAnnotations& a = node.annotations;
        if (!a.narrowed_from.has_value()) return deferred_storage(name_of(node)).has_value();
        const std::vector<Conversion>& steps = a.narrowing.steps();
        return steps.size() == 1 && steps[0].kind == ConversionKind::Unwrap && !a.narrowed_from->is_type_param;
    }

    // Whether `n` names storage that outlives the statement -- a variable, or plain fields and tuple slots of one -- so
    // that a reference to it cannot dangle (ownership-ir.md §5): before its narrowing, after it, and after its conversions.
    bool stored_in_place(const TypedNode& n) const {
        if (n.kind == TypedNodeKind::Name) {
            const std::string name = name_of(n);
            if (n.type.has_value() && n.type->id.name == "type") return is_declared(name);
            if (is_bare_self_or_cls_name(n)) return n.type.has_value() && n.type->category != TypeCategory::Value;
            return is_declared(name) ? deferred_storage(name) != DeferredStorage::NullableRef : !n.annotations.builtin_class_value;
        }
        if (n.children.empty()) return false;
        if (n.kind == TypedNodeKind::Attribute) {
            return n.annotations.field_access && n.annotations.class_attr_cell.empty() &&
                   (is_bare_self_or_cls_name(n.children[0]) || is_place(n.children[0]));
        }
        return n.kind == TypedNodeKind::Subscript && n.children.size() == 2 && n.children[0].type.has_value() &&
               is_fixed_tuple(*n.children[0].type) && !n.children[0].type->nullable && is_int_literal(n.children[1]) &&
               is_place(n.children[0]);
    }
    bool read_in_storage(const TypedNode& n) const {
        const TypedAnnotations& a = n.annotations;
        if (a.pin_read || a.gives_up() || a.iterates_genexpr || !stored_in_place(n)) return false;
        const std::vector<Conversion>& steps = a.narrowing.steps();
        return !a.narrowed_from.has_value() || steps.empty() ||
               (steps.size() == 1 && steps[0].kind == ConversionKind::Unwrap && is_optional_storage(*a.narrowed_from) &&
                !a.narrowed_from->is_type_param);
    }
    bool is_place(const TypedNode& n) const {
        if (converts(n)) return false;
        if (hoisted_expr_text_.count(&n) != 0) return true;
        const Operand::Temporary held = temporary_of(n);
        if (held != Operand::Temporary::None) return held != Operand::Temporary::Given;
        return read_in_storage(n);
    }
    // A local variable read as it is: its name is all there is to write.
    bool is_variable(const TypedNode& n) const {
        return n.kind == TypedNodeKind::Name && !n.annotations.narrowed_from.has_value() && is_declared(name_of(n)) &&
               !deferred_storage(name_of(n)).has_value() && is_place(n);
    }
    static bool is_int_literal(const TypedNode& n) {
        const TypedNode& leaf = n.kind == TypedNodeKind::UnaryOp && n.children.size() == 1 ? n.children[0] : n;
        return leaf.kind == TypedNodeKind::Constant && is_python_int_operand(leaf.type);
    }

    // A `Name`/`Attribute` read as its declared storage, with no narrowing conversion applied --
    // what the storage itself holds (nullability.md §4).
    std::string emit_storage_read(const TypedNode& node) {
        if (node.kind == TypedNodeKind::Attribute) return emit_attribute(node);
        return emit_name(node);
    }

    // A value of type `to` read back out of an `object`-typed `text`: natpy_cast_object<T> unboxes
    // (and rebuilds a fixed tuple from the `tuple[T, ...]` it may be boxed as); a `range` also
    // accepts its `_RangeSequence` view (builtins.md §3a).
    std::string value_from_object(const ResolvedType& to, const std::string& text) {
        std::string storage = cpp_storage_type(to, own_.dotted_name, &ctx_);
        if ((to.id.module.empty() || to.id.module == "builtins") && to.id.name == "range" && to.id.args.empty()) {
            return "NatPy::rt::natpy_cast_object_or_view<" + storage + ", " +
                   render_class_name(TypeId{"builtins", "_RangeSequence", {}}) + ">(" + text + ")";
        }
        return "NatPy::rt::natpy_cast_object<" + storage + ">(" + text + ")";
    }

    // Checked: the class the handle was proved to be is tested again.
    std::string downcast(const std::string& text, bool nullable, const ResolvedType& to) {
        const std::string target = render_class_name(to.id) + render_generic_args(to.id, own_.dotted_name, &ctx_);
        // `self`/`cls` is a borrowed raw pointer, not a handle.
        if (text == "this") return "NatPy::rt::natpy_unchecked_cast<" + target + ">(this)";
        return std::string("NatPy::rt::natpy_downcast_") + (nullable ? "nullable_ref<" : "ref<") + target + ">(" + text + ")";
    }

    std::string emit_expr_inner(const TypedNode& node) {
        switch (node.kind) {
            case TypedNodeKind::Constant:
                return emit_constant(node);
            case TypedNodeKind::Name:
            case TypedNodeKind::Attribute: {
                std::string text = node.kind == TypedNodeKind::Attribute ? emit_attribute(node)
                                                                        : emit_name(node);
                // A walrus target prebound via the delegating-constructor tuple mechanism
                // (walrus_prebound_names_, emit_constructor's own comment on it) already reads
                // back its fully-computed, already-narrowed value straight out of the shared
                // tuple slot -- narrowed_from still records the ORIGINAL declared type of the
                // name it shadows (e.g. a nullable `Color | None` parameter), which no longer
                // describes what this substituted expression actually holds, so applying
                // narrowing it here would double-unwrap an already-unwrapped value (e.g.
                // `std::get<0>(tuple).value()` on a tuple slot that is plain `Color`, not
                // `std::optional<Color>`) instead of reading it back as-is.
                bool is_prebound_walrus = node.kind == TypedNodeKind::Name && node.ast != nullptr &&
                    walrus_prebound_names_.count(node.ast->string_field("id").value_or("")) != 0;
                lent_.erase(&node);
                if (!is_prebound_walrus) {
                    const std::string storage = node.kind == TypedNodeKind::Name ? resolved_name(name_of(node)) : text;
                    if (std::optional<std::string> pointer = lent_pointer(node, storage)) lent_[&node] = *pointer;
                }
                if (is_borrowed_name(node) && node.annotations.narrowed_from.has_value()) return borrowed_as_handle(node);
                if (!is_prebound_walrus && node.annotations.narrowed_from.has_value() && node.type.has_value()) {
                    text = apply_steps(node.annotations.narrowing, nullptr, node.annotations.narrowed_from, text, stored_in_place(node));
                }
                return text;
            }
            case TypedNodeKind::BinOp:
                return emit_binop(node);
            case TypedNodeKind::BoolOp:
                return emit_boolop(node);
            case TypedNodeKind::UnaryOp:
                return emit_unaryop(node);
            case TypedNodeKind::Compare:
                return emit_compare(node);
            case TypedNodeKind::Call: {
                std::string call_text = emit_call(node);
                // A `-> None` call (C++ `void`) whose value is read -- `y = g()`, `print(g())`, `[g()]` -- is
                // None after it runs: the always-null storage of a None-typed value (cpp_storage_type).
                if (reads_void_result(node)) return void_result_value(call_text);
                // dict.get/.pop's narrowed result (TypedAnnotations::
                // is_narrowed_dict_get_pop_call, typed_ir.h): a provably-non-null
                // `default` argument makes the checked type non-nullable, while the
                // method itself still returns `Nullable<V>` -- `NatPy::rt::unwrap`
                // takes the value out of whichever storage that resolved to. The
                // *nullable* results need no bridging at all: `Nullable<V>` already is
                // the storage the checked `V | None` type renders as, for every V
                // (generics.md §7).
                if (node.annotations.is_narrowed_dict_get_pop_call) {
                    call_text = "NatPy::rt::natpy_unwrap(" + call_text + ")";
                }
                return call_text;
            }
            case TypedNodeKind::EmitCppExpr: {
                // __emit_cpp__[T]("raw C++ expr") (docs/04-compiler-
                // internals/cpp-glue.md part B): splice the string constant
                // verbatim as a C++ expression, wrapped in parens so it
                // composes safely as a sub-expression regardless of
                // surrounding precedence. sema/checker.cpp already
                // validated the shape (Call(func=Subscript(Name(
                // '__emit_cpp__'), T), args=[Constant(str)])).
                std::string raw;
                if (node.ast != nullptr) {
                    const std::vector<AstValue>& args = node.ast->list("args");
                    if (!args.empty() && args[0].is_node()) {
                        raw = args[0].as_node().string_field("value").value_or("");
                    }
                }
                return "(" + marked_glue(raw) + ")";
            }
            case TypedNodeKind::Subscript:
                return emit_subscript_get(node);
            case TypedNodeKind::SliceExpr:
                return emit_slice_value(node);
            case TypedNodeKind::ForwardingCall: {
                // The wrapper body's forwarding call `func(*args, **kwargs)`
                // (function-decorators.md §6): the boxed collections *are*
                // the adapter's two arguments, so the call lowers to a plain
                // two-argument call `func(args, kwargs)` through the adapter
                // parameter. The callee/args/kwargs names are the wrapper
                // template's own parameter names (see forwarding_call_names).
                ForwardCallNames n = forwarding_call_names(node.ast);
                return n.callee + "(" + n.args + ", " + n.kwargs + ")";
            }
            case TypedNodeKind::TupleExpr:
                // A `tuple[T0, ..., Tn]` literal (tuple.md §2) backs onto a
                // plain `std::tuple<...>` value, built the same way the
                // multi-dimensional-subscript index argument already is
                // (tuple_slice_arg, operators-dunders.md §6).
                return tuple_display(node);
            case TypedNodeKind::Unpack:
                // Only ever a direct child of a display, which emits it
                // itself (write_unpack_into); an undeclared identifier makes
                // any other position a C++ compile error, never wrong code.
                return "__natpy_unpack_outside_display";
            case TypedNodeKind::ListExpr:
                return emit_list_literal(node);
            case TypedNodeKind::DictExpr:
                return emit_dict_literal(node);
            case TypedNodeKind::SetExpr:
                return emit_set_literal(node);
            case TypedNodeKind::ListComp:
                return emit_list_comp(node);
            case TypedNodeKind::DictComp:
                return emit_dict_comp(node);
            case TypedNodeKind::SetComp:
                return emit_set_comp(node);
            case TypedNodeKind::Lambda:
                return emit_lambda(node);
            case TypedNodeKind::IfExp:
                return emit_ifexp(node);
            case TypedNodeKind::JoinedStr:
                return emit_joined_str(node);
            case TypedNodeKind::StrFormat:
                return emit_str_format(node);
            case TypedNodeKind::NamedExpr:
                return emit_named_expr(node);
            default:
                return "0";
        }
    }


    // Pre-pass over one statement's own top-level expression subtree (emit_stmt's
    // hoist_statement_walrus_targets) -- never a nested Block, so never a sibling statement's or a nested
    // `def`'s. Flags every walrus target found (one nested inside another's value too, so
    // `(a := (b := f()) + 1)` finds both) in walrus_assignment_names_, so emit_named_expr renders it as a real C++
    // assignment expression, `(name = value)`, evaluating to the assigned value exactly where Python evaluates the
    // walrus (C++'s own evaluation order of the nested assignments matches Python's). The target is an ordinary
    // function-scoped local, declared ahead of the statement by local_decl_plan.h; it is declared right here only
    // when the plan couldn't type it. A lambda body is skipped: a walrus there binds the lambda's own scope.
    // `skip` is unused by any caller today (the emit_walrus_test_predecl special-casing it existed for was
    // dropped in favor of the generic hoist above) but stays as a no-op default param rather than threading a
    // signature change through every recursive call site for no behavioral gain.
    void hoist_walrus_targets(std::ostream& out, int indent, const TypedNode& node, const TypedNode* skip = nullptr) {
        if (node.kind == TypedNodeKind::Lambda) {
            // What `partial(f, (x := 1))` binds is evaluated here, unlike its body.
            for (size_t i = 1; i < node.children.size(); ++i) hoist_walrus_targets(out, indent, node.children[i], skip);
            return;
        }
        if (node.kind == TypedNodeKind::NamedExpr && &node != skip) {
            std::string target;
            if (node.ast != nullptr) {
                if (const AstNode* t = node.ast->child("target"); t != nullptr) {
                    target = t->string_field("id").value_or("");
                }
            }
            if (!target.empty()) {
                walrus_assignment_names_.insert(target);
                if (!is_declared(target) && node.type.has_value()) {
                    declare_unassigned_local(out, indent, target,
                                             cpp_storage_type(*node.type, own_.dotted_name, &ctx_));
                }
            }
        }
        for (const TypedNode& c : node.children) hoist_walrus_targets(out, indent, c, skip);
    }

    // The expressions a statement evaluates itself, ahead of any nested block: a compound statement's test or
    // iterable, every other statement's children.
    void hoist_statement_walrus_targets(std::ostream& out, int indent, const TypedNode& stmt) {
        std::vector<const TypedNode*> parts;
        switch (stmt.kind) {
            case TypedNodeKind::If:
            case TypedNodeKind::While:
            case TypedNodeKind::For:
                if (!stmt.children.empty()) parts.push_back(&stmt.children[0]);
                break;
            case TypedNodeKind::Try:
            case TypedNodeKind::FunctionDef:
            case TypedNodeKind::ClassDef:
            case TypedNodeKind::Block:
                return;
            default:
                for (const TypedNode& c : stmt.children) parts.push_back(&c);
        }
        for (const TypedNode* p : parts) hoist_walrus_targets(out, indent, *p);
        flag_walrus_holds(parts);
    }

    // Python evaluates `x.m(x := y)` receiver first: the bound method keeps the old `x` alive while `m` runs. The
    // C++ `x->m((x = y))` holds only a raw `this`, so the assignment would free the old object mid-call (and the
    // same goes for a borrowed `T*` argument read before the walrus, or the base of `x.a.m(...)`). A walrus whose
    // reference-typed target the same statement reads anywhere outside the walrus itself is flagged in
    // walrus_hold_nodes_, and emit_named_expr lowers it through natpy_walrus_rebind, which releases the old value
    // only when the full-expression ends. Reads inside the walrus's own value run before the assignment and do
    // not count, so `while (n := n.next) is not None` keeps its plain assignment.
    void flag_walrus_holds(const std::vector<const TypedNode*>& parts) {
        std::vector<const TypedNode*> walruses;
        std::map<std::string, int> reads;
        for (const TypedNode* p : parts) collect_walrus_holds_scan(*p, walruses, reads);
        for (const TypedNode* w : walruses) {
            if (!w->type.has_value() || w->type->category == TypeCategory::Value || w->ast == nullptr) continue;
            const AstNode* t = w->ast->child("target");
            std::string target = t != nullptr ? t->string_field("id").value_or("") : "";
            auto total = reads.find(target);
            if (target.empty() || total == reads.end()) continue;
            std::vector<const TypedNode*> inner_walruses;
            std::map<std::string, int> inner;
            for (const TypedNode& c : w->children) collect_walrus_holds_scan(c, inner_walruses, inner);
            if (total->second > inner[target]) walrus_hold_nodes_.insert(w);
        }
    }
    // `v.m(v := w)` where the parked old value (flag_walrus_holds) cannot keep the receiver right: a `@value_type`
    // receiver is the variable's own storage, so `m` would run on the new value, and a walrus inside a
    // comprehension parks the old value only inside the comprehension's own lowered lambda. The receiver is then
    // a prvalue copy, which C++17 evaluates before the arguments.
    bool receiver_copy_needed(const TypedNode& call) {
        const TypedNode& recv = call.children[0];
        if (recv.kind != TypedNodeKind::Name || recv.ast == nullptr || !recv.type.has_value()) return false;
        std::string name = recv.ast->string_field("id").value_or("");
        // walrus_assignment_names_ holds every walrus target hoisted so far in this body: no walk for other names.
        if (name.empty() || name == receiver_name_ || walrus_assignment_names_.count(name) == 0) return false;
        const bool value_receiver = recv.type->category == TypeCategory::Value;
        for (size_t i = 1; i < call.children.size(); ++i) {
            if (walrus_rebinds(call.children[i], name, value_receiver)) return true;
        }
        return false;
    }
    // A walrus on `name` in `node`, counted anywhere when `anywhere`, else only inside a comprehension.
    bool walrus_rebinds(const TypedNode& node, const std::string& name, bool anywhere) {
        if (node.kind == TypedNodeKind::Lambda) return false;
        if (node.kind == TypedNodeKind::NamedExpr && anywhere && node.ast != nullptr) {
            if (const AstNode* t = node.ast->child("target"); t != nullptr && t->string_field("id") == name) {
                return true;
            }
        }
        const bool comp = node.kind == TypedNodeKind::ListComp || node.kind == TypedNodeKind::SetComp ||
                          node.kind == TypedNodeKind::DictComp;
        for (const TypedNode& c : node.children) {
            if (walrus_rebinds(c, name, anywhere || comp)) return true;
        }
        return false;
    }
    void collect_walrus_holds_scan(const TypedNode& node, std::vector<const TypedNode*>& walruses,
                                   std::map<std::string, int>& reads) {
        if (node.kind == TypedNodeKind::Lambda) return;  // a closure copies what it captures
        if (node.kind == TypedNodeKind::NamedExpr) walruses.push_back(&node);
        if (node.kind == TypedNodeKind::Name && node.ast != nullptr) {
            ++reads[node.ast->string_field("id").value_or("")];
        }
        for (const TypedNode& c : node.children) collect_walrus_holds_scan(c, walruses, reads);
    }

    // `(name := value)`. Two shapes are lowered:
    //   - an ordinary statement's walrus (flagged by hoist_statement_walrus_targets right before the statement is
    //     emitted): a genuine C++ assignment expression, `(name = value)` -- unwrapped when `name` is deferred
    //     storage (Scope::deferred) -- so this node both performs the side effect and evaluates to the assigned
    //     value at its own textual position, exactly like Python's walrus and composable the same way (inside a
    //     Compare, a BoolOp operand, a nested NamedExpr's own value, ...).
    //   - a walrus inside a super().__init__() argument (walrus_prebound_names_): the delegating-constructor
    //     mechanism already computed its value exactly once and declared it under the target's own name, so this
    //     just reads it back.
    //   - Anywhere else (a walrus reachable only through a codegen path that never flags it): fail loudly at
    //     compile time rather than silently read a stale value.
    std::string emit_named_expr(const TypedNode& node) {
        std::string target;
        if (node.ast != nullptr) {
            if (const AstNode* t = node.ast->child("target"); t != nullptr) {
                target = t->string_field("id").value_or("");
            }
        }
        if (!target.empty() && is_declared(target)) {
            if (walrus_assignment_names_.count(target) != 0) {
                std::string value_text = node.children.empty() ? "0" : emit_stored_value_expr(node.children[0]);
                std::string assigned =
                    walrus_hold_nodes_.count(&node) != 0
                        ? "NatPy::rt::natpy_walrus_rebind(" + resolved_name(target) + ", " + value_text + ")"
                        : "(" + resolved_name(target) + " = " + value_text + ")";
                std::optional<DeferredStorage> storage = deferred_storage(target);
                if (!storage.has_value()) {
                    // A `T | None` target assigned a plain `T`: the expression has the value's type.
                    return node.annotations.walrus_unwrap ? "NatPy::rt::natpy_unwrap(" + assigned + ")" : assigned;
                }
                return assigned + (*storage == DeferredStorage::NullableRef ? ".unwrap()" : ".value()");
            }
            if (walrus_prebound_names_.count(target) != 0) {
                // Mirrors the walrus_assignment_names_ branch just above:
                // the target's own DECLARED storage may be a deferred
                // NullableRef/optional (whenever its C++ type can't
                // default-construct), which every OTHER reader of this
                // NamedExpr node already expects unwrapped/valued the same
                // way a fresh `(target = value)` would render it -- a
                // prebound read must apply the identical accessor, not a
                // bare name, or a caller expecting `Ref<T>`/`T` sees
                // `NullableRef<T>`/`std::optional<T>` instead.
                std::string bare = resolved_name(target);
                std::optional<DeferredStorage> storage = deferred_storage(target);
                if (!storage.has_value()) return bare;
                return bare + (*storage == DeferredStorage::NullableRef ? ".unwrap()" : ".value()");
            }
        }
        return "\n#error \"NatPy codegen: walrus assignment (':=') is not supported in this expression position -- '" +
               target + "' is not statically declared here\"\n";
    }

    std::string emit_constant(const TypedNode& node) {
        if (node.ast == nullptr) return "0";
        const AstValue* v = node.ast->get("value");
        if (v == nullptr || v->is_null()) return "nullptr";
        if (v->is_bool()) return v->as_bool() ? "true" : "false";
        if ((v->is_int() || v->is_double()) && node.annotations.literal_native_type.has_value()) {
            return render_native_numeric_literal(*v, native_scalar_cpp_type(node.annotations.literal_native_type));
        }
        if (v->is_int()) return render_int_literal(v->as_int());
        if (v->is_double()) return render_double_literal(v->as_double());
        if (v->is_string()) return render_str_literal(v->as_string());
        if (v->is_bytes()) return render_bytes_literal(v->as_bytes());
        return "0";
    }

    std::string render_str_literal(const std::string& value) {
        return render_shared_str_literal(value, render_imported_name("builtins", "str"));
    }

    // `b"..."` literal (collections.md §8): the raw bytes come through as a latin-1 round-tripped
    // std::string (natpy_ast_dump.py's `__bytes__` marker) where each char is exactly one original
    // byte value (0-255). The payload is a function-static array copied once into the new object.
    std::string render_bytes_literal(const std::string& raw) {
        return render_bytes_literal_expr(raw, qualified_generic_class_name("bytes", ctx_));
    }

    // A bare `self`/`cls` is the raw `this`; emit_stored_value_expr makes a handle or a value of it.
    std::string emit_name(const TypedNode& node) {
        if (node.ast == nullptr) return "0";
        std::string id = node.ast->string_field("id").value_or("");
        if (auto sub = str_format_arg_text_.find(id); sub != str_format_arg_text_.end()) return sub->second;
        // A Callable-captured `@overload`-declared free function/`@staticmethod`
        // (unions.md's Callable-capture rule, checker.cpp's select_value_overload): the checker
        // already recorded the exact matching overload and set this Name's own type to the
        // target Callable slot, so `static_cast<R(*)(P...)>(&f)` disambiguates which C++ overload
        // is meant, then the ordinary std::function/std::optional wrapping applies exactly as a
        // plain (non-overloaded) function reference's adapter path does.
        if (node.annotations.selected_overload_value.has_value() && node.type.has_value()) {
            std::string call_prefix;
            const ResolvedFunction* owner = find_free_function_for_value(id, call_prefix);
            if (owner != nullptr && *node.annotations.selected_overload_value < owner->overloads.size()) {
                const ResolvedFunction& sig = owner->overloads[*node.annotations.selected_overload_value];
                std::string casted = overload_pointer(sig, call_prefix);
                return free_function_needs_callable_adapter(sig, node.type->nullable)
                           ? emit_function_value_adapter(sig, casted, node.type->nullable)
                           : casted;
            }
        }
        // A bare class name used as a value (`x = MyClass`, `MyClass ==
        // MyClass`): checker.cpp typed it as the builtin `type`, so emit the
        // class's `MyClass::s__class__()` singleton. Guarded by
        // `class_id_for_name` -- `id` must actually name a class, not a
        // variable that merely happens to hold a `type` value (which would
        // have the same static type). Generics are named through their
        // instantiated args (`Box<int>::s__class__()`).
        if (node.type.has_value() && node.type->category == TypeCategory::Reference &&
            node.type->id.name == "type") {
            TypeId cid = class_id_for_name(id);
            // `class_id_for_name` also matches module-level *variables* (which
            // are in the symbol table too) and cross-module/builtin names, so
            // require `id` to actually resolve to a class before treating it
            // as a class-name-as-value (a variable holding a `type` value has
            // the same static type but must lower to the variable itself).
            if (!cid.name.empty() && find_class_interface(cid, ctx_) != nullptr) {
                std::string mod = cid.module.empty() ? own_.dotted_name : cid.module;
                return module_namespace(mod) + "::" + cid.name +
                       render_generic_args(cid, own_.dotted_name, &ctx_) + "::s__class__()";
            }
        }
        // The builtin classes without a compiled descriptor: the runtime's singletons (object.h).
        if (node.annotations.builtin_class_value) {
            if (id == "int" || id == "float" || id == "bool") return "NatPy::rt::natpy_" + id + "_class()";
            return "NatPy::rt::" + id + "::s__class__()";
        }
        if (!is_declared(id) && node.annotations.function_value_arity.has_value()) {
            std::string call_prefix;
            if (const ResolvedFunction* fn = find_free_function_for_value(id, call_prefix)) {
                return emit_function_value_adapter(*fn, call_prefix, false, node.annotations.function_value_arity);
            }
        }
        if ((node.type.has_value() && node.type->id.name == "Callable") ||
            node.annotations.conversions.has(ConversionKind::Variance) ||
            node.annotations.conversions.has(ConversionKind::NoneResult)) {
            if (std::optional<std::string> function = stored_function(node)) return *function;
        }
        // A local held as deferred storage (Scope::deferred) reads through its unwrap.
        std::string text = local_value_text(id, moved_in_storage(node));
        // A value type's `self` is the object itself; emit_receiver_expr takes the pointer.
        if (text == "this" && node.type.has_value() && node.type->category == TypeCategory::Value) return "(*this)";
        return text;
    }

    // Resolves `id` to a real free function's ResolvedFunction, either
    // declared in this module (`own_.functions`) or reached through a
    // cross-module import (mirrors emit_call's identical own_.functions-then-
    // symbol_table+all_interfaces fallback for calling a free function).
    // `call_prefix` is set to the qualified name the function must be called
    // through (empty for same-module).
    const ResolvedFunction* find_free_function_for_value(const std::string& id, std::string& call_prefix) {
        auto fit = own_.functions.find(id);
        if (fit != own_.functions.end()) {
            call_prefix = cpp_safe_identifier(id);
            return &fit->second;
        }
        auto sym_it = own_.symbol_table.find(id);
        if (sym_it != own_.symbol_table.end() && sym_it->second.module != own_.dotted_name &&
            ctx_.all_interfaces != nullptr) {
            auto imp_it = ctx_.all_interfaces->find(sym_it->second.module);
            if (imp_it != ctx_.all_interfaces->end()) {
                auto ffit = imp_it->second.functions.find(sym_it->second.name);
                if (ffit != imp_it->second.functions.end()) {
                    call_prefix = module_namespace(sym_it->second.module) + "::" + cpp_safe_identifier(sym_it->second.name);
                    return &ffit->second;
                }
            }
        }
        return nullptr;
    }

    // True when a bare free-function reference passed as this Callable value
    // needs wrapping in an explicit std::function<...> adapter before it can
    // reach its destination, for either of two independent reasons:
    //
    //   1. `target_nullable`: the destination's own static type is
    //      `Callable[...] | None` (Optional[Callable]), so its real C++
    //      storage is `std::optional<std::function<Ret(Params...)>>`. A raw
    //      function pointer needs TWO chained implicit conversions to reach
    //      that -- pointer -> std::function, then std::function ->
    //      std::optional<std::function<...>> -- and C++ only ever applies
    //      one implicit user-defined conversion at a call site, so overload
    //      resolution/template deduction rejects it outright ("no matching
    //      function" / "could not match ... against ..."), even for a
    //      primitive-only signature. Confirmed via a real build: a generic
    //      method's `key: Callable[[T], U] | None = None` keyword-only
    //      parameter (`list.sort`) is exactly this shape.
    //   2. At least one of `fn`'s own parameters is a refcount-elided
    //      (Borrowed) reference parameter whose REAL C++ type
    //      (param_signature_cpp_type) is a bare pointer, diverging from the
    //      Callable's own uniform owning-storage type (cpp_storage_type)
    //      std::function would otherwise require the callee to accept
    //      directly.
    //
    // Every other shape (a non-nullable Callable target with primitive-only
    // params, or one that already takes its owning Ref<T>/NullableRef<T>
    // type verbatim) needs no wrapping at all -- and must NOT be wrapped:
    // `list.count`/`.remove`/`.__contains__` compare Callable values for
    // equality by the plain function pointer's own identity
    // (list_of_callables.py), which natpy_stdlib's callable equality
    // deliberately rejects for anything lambda/closure-shaped
    // (functions-and-calls.md) -- an unconditional wrap would turn every
    // such plain-function comparison into a runtime ValueError. Those
    // targets are never nullable Callables, so `target_nullable` alone keeps
    // them correctly unwrapped.
    bool free_function_needs_callable_adapter(const ResolvedFunction& fn, bool target_nullable) {
        if (target_nullable) return true;
        for (const ResolvedParam& p : fn.params) {
            std::string outer_type = cpp_storage_type(p.type, own_.dotted_name, &ctx_);
            std::string callee_type = param_signature_cpp_type(p, own_.dotted_name, &ctx_);
            if (outer_type != callee_type) return true;
        }
        return false;
    }

    // Builds the `std::function<...>([](...){ ... })` adapter for a bare
    // free-function reference used as a Callable value (emit_name above).
    // Unlike emit_bound_method's lambda (whose params mirror the callee's
    // OWN param_signature_cpp_type shape, since a bound method is always
    // invoked with the receiver already resolved), this lambda's parameters
    // must be the Callable's own uniform owning-storage type
    // (cpp_storage_type) -- what the surrounding std::function<...>
    // signature (and its caller) actually presents -- then convert each one
    // down to whatever the real free function's own parameter expects
    // (param_signature_cpp_type -- possibly a raw pointer, for a
    // refcount-elided Borrowed reference parameter) before forwarding the
    // call. `.get()` (which Ref<T> and
    // NullableRef<T> exposes on either GC backend) performs that Ref<T>/
    // NullableRef<T> -> T* conversion explicitly.
    // `wrap_optional`: also wrap the result in `std::optional<...>{...}` of
    // the exact same std::function<...> type, for a target whose real C++
    // storage is `std::optional<std::function<Ret(Params...)>>` (a nullable
    // Callable, e.g. a generic method's `key: Callable[[T], U] | None`
    // keyword-only parameter). Plain `std::function<...>(...)` alone is not
    // enough there: `std::optional<std::function<U(T)>>` is only matched by
    // template argument deduction when the ARGUMENT's own static type is
    // structurally `optional<function<...>>` already -- deduction does not
    // look through `std::optional`'s converting constructor to find U,
    // confirmed by a real build (list.sort(key=a_plain_function) still
    // failed with "could not match 'optional' against 'std::function'"
    // after wrapping in `std::function<...>` alone).
    // `&name` cast to the one overload `sig` of an overload set, so a C++ overload set names one function.
    std::string overload_pointer(const ResolvedFunction& sig, const std::string& name) {
        std::string ret_type = sig.returns_none ? "void" : cpp_storage_type(sig.return_type, own_.dotted_name, &ctx_);
        std::string type_list;
        for (size_t i = 0; i < sig.params.size(); ++i) {
            if (i != 0) type_list += ", ";
            type_list += cpp_storage_type(sig.params[i].type, own_.dotted_name, &ctx_);
        }
        // An overload emitted under its own C++ name (functions-and-calls.md §11a) is named by it.
        return "static_cast<" + ret_type + " (*)(" + type_list + ")>(&" + name + sig.cpp_suffix + ")";
    }

    bool function_value_arg_needs_adapter(const TypedNode& arg, const ResolvedFunction& fn, const ResolvedType& param) {
        return free_function_needs_callable_adapter(fn, param.nullable) || arg.annotations.function_value_arity ||
               arg.annotations.conversions.has(ConversionKind::Variance) ||
               arg.annotations.conversions.has(ConversionKind::NoneResult);
    }

    // A bare function reference `arg` passed for the Callable parameter `param`: a std::function over its own
    // signature (or the slot's arity), converted as the checker marked it, in the parameter's storage.
    std::string emit_function_value_arg(const TypedNode& arg, const ResolvedFunction& named, const std::string& name,
                                        const ResolvedType& param) {
        // A captured `@overload` set passes the one overload the checker selected.
        const ResolvedFunction* selected = &named;
        std::string call_prefix = name;
        if (arg.annotations.selected_overload_value.has_value() &&
            *arg.annotations.selected_overload_value < named.overloads.size()) {
            selected = &named.overloads[*arg.annotations.selected_overload_value];
            call_prefix = overload_pointer(*selected, name);
        }
        const ResolvedFunction& fn = *selected;
        std::string text;
        if (arg.annotations.conversions.has(ConversionKind::NoneResult)) {
            text = wrap_none_result(arg, call_prefix);
        } else {
            text = emit_function_value_adapter(fn, call_prefix, false, arg.annotations.function_value_arity);
            if (arg.annotations.conversions.has(ConversionKind::Variance)) {
                text = wrap_variance_view(text, *arg.annotations.conversions.find(ConversionKind::Variance));
            }
        }
        // A conversion to the nullable slot's own type already produced its `std::optional`.
        bool already_optional = arg.annotations.conversions.has(ConversionKind::Variance) &&
                                arg.annotations.conversions.target(ConversionKind::Variance)->nullable;
        return param.nullable && !already_optional ? "NatPy::rt::natpy_some(" + text + ")" : text;
    }

    // `text`, a `-> None` callable, adapted to return the value `node`'s slot expects after running (checker.cpp's
    // adapt_none_callable): `_NoneType()` or a nullable result's None.
    std::string wrap_none_result(const TypedNode& node, const std::string& text) {
        const ResolvedType& result = *node.annotations.conversions.target(ConversionKind::NoneResult);
        return "NatPy::rt::natpy_returning<" +
               (result.is_none_marker ? std::string("NatPy::rt::natpy_none_t")
                                      : cpp_storage_type(result, own_.dotted_name, &ctx_)) +
               ">(" + text + ")";
    }

    std::string emit_function_value_adapter(const ResolvedFunction& fn, const std::string& call_prefix,
                                             bool wrap_optional = false, std::optional<size_t> arity = std::nullopt) {
        std::string ret_type = fn.returns_none ? "void" : cpp_storage_type(fn.return_type, own_.dotted_name, &ctx_);

        std::string param_list;
        std::string type_list;
        std::vector<std::string> call_args;
        // With `arity`, the trailing parameters are left to the function's C++ default arguments.
        const size_t passed = arity.has_value() ? std::min(*arity, fn.params.size()) : fn.params.size();
        for (size_t i = 0; i < passed; ++i) {
            if (i != 0) {
                param_list += ", ";
                type_list += ", ";
            }
            std::string outer_type = cpp_storage_type(fn.params[i].type, own_.dotted_name, &ctx_);
            std::string pname = fn.params[i].name.empty() ? ("p" + std::to_string(i)) : fn.params[i].name;
            param_list += outer_type + " " + pname;
            type_list += outer_type;
            call_args.push_back(is_borrowed_param(fn.params[i]) ? pname + ".get()" : pname);
        }

        std::string joined_args;
        for (size_t i = 0; i < call_args.size(); ++i) {
            if (i != 0) joined_args += ", ";
            joined_args += call_args[i];
        }

        std::string body = call_prefix + "(" + joined_args + ")";
        body = fn.returns_none ? (body + ";") : ("return " + body + ";");
        std::string fn_type = "NatPy::rt::Function<" + ret_type + "(" + type_list + ")>";
        std::string value = fn_type + "([](" + param_list + ") -> " + ret_type + " { " + body + " })";
        return wrap_optional ? ("std::optional<" + fn_type + ">(" + value + ")") : value;
    }

    // The concrete `Ref<C::type>` value of a receiver expression whose own
    // resolved static type is `bid` (C = `bid`) -- used by `__class__` /
    // `__name__` / `__module__` lowering below and by `type(x)` call
    // lowering. `base` is the already-rendered receiver:
    //   - an already-`type`-typed receiver is its own type value (`base`),
    //   - a reference-class instance queries its virtual `__class__()`, then
    //     downcasts the result from the erased `Ref<rt::type>` to the
    //     concrete `Ref<bid::type>` via `natpy_cast_object` -- sound (never
    //     throws) because `base`'s runtime object is guaranteed to be
    //     `bid`-or-a-subclass, so its `.type` object is guaranteed to be
    //     `bid::type`-or-a-subclass too. This is what lets `.__class__`/
    //     `type(x)` carry the concrete C++ type (checker.cpp's
    //     type_value_type_for) without needing `__class__()`'s own return
    //     type to be covariant -- the cast happens after the virtual call
    //     returns, not as part of its signature.
    //   - a value type (a standard-layout struct with no virtual `__class__()`)
    //     queries its static singleton (`MyClass::s__class__()`) directly --
    //     already concrete, no cast needed (a value-type-typed receiver can
    //     never hold a different runtime class).
    //   - unknown/abstract receivers fall back to the shared builtin singleton
    //     `NatPy::rt::__type()`.
    std::string emit_type_value(const std::string& base, const TypeId& bid) {
        if (bid.name == "type") return base;
        if (bid.name.empty()) return "NatPy::rt::__type()";
        if (bid.module.empty() && bid.name == "None") return "(static_cast<void>(" + base + "), NatPy::rt::natpy_none_class())";
        if (bid.module.empty() && bid.name == "tuple") {
            return "(static_cast<void>(" + base + "), NatPy::rt::natpy_tuple_class())";
        }
        // An `object` holds any class: ask the value (a boxed value reports its own class).
        if (bid.module.empty() && bid.name == "object") return "NatPy::rt::natpy_dynamic_class(" + base + ")";
        if (bid.module.empty() && (bid.name == "int" || bid.name == "float" || bid.name == "bool")) {
            return "(static_cast<void>(" + base + "), NatPy::rt::natpy_" + bid.name + "_class())";
        }
        if (const ClassInterface* ci = find_class_interface(bid, ctx_)) {
            // An interface-typed value's class is the flat `type` (checker.cpp's instance_class_value_for).
            if (ci->is_interface) return "NatPy::rt::natpy_dynamic_class(" + base + ")";
            if (!ci->is_value_type) {
                std::string target =
                    cpp_storage_type(ResolvedType{TypeId{"builtins", "type", {bid}}, TypeCategory::Reference},
                                      own_.dotted_name, &ctx_);
                return "NatPy::rt::natpy_cast_object<" + target + ">(NatPy::rt::natpy_dynamic_class(" + base + "))";
            }
            std::string mod = bid.module.empty() ? own_.dotted_name : bid.module;
            return module_namespace(mod) + "::" + bid.name +
                   render_generic_args(bid, own_.dotted_name, &ctx_) + "::s__class__()";
        }
        // A runtime-library class (the exception primitives): its own virtual `__class__()`.
        if (bid.module.empty() && (bid.name == "BaseException" || is_builtin_exception_name(bid.name))) {
            return "NatPy::rt::natpy_dynamic_class(" + base + ")";
        }
        return "NatPy::rt::__type()";
    }

    std::string emit_attribute(const TypedNode& node) {
        // `func.__name__` / `.__qualname__` / `.__module__` / `.__doc__` --
        // the decorator wrapper's metadata reads (function-decorators.md
        // §10): `wraps` is a compile-time marker, so the checker lowered
        // these to hidden `__natpy_<attr>` parameters of the wrapper
        // template (the template's own params, named to match -- see S4's
        // synthesize_wrapper_template). Emit the parameter reference
        // directly; `__natpy_<attr>` is a parameter of the emitted template,
        // so it is already in scope, never needing a local resolution. This
        // must precede the `children.empty()` guard below: the checker
        // produced no child for a recognized metadata read.
        if (node.annotations.decorator_metadata_attr.has_value()) {
            return "__natpy_" + *node.annotations.decorator_metadata_attr;
        }
        if (node.children.empty() || node.ast == nullptr) return "0";
        if (node.annotations.callable_object) {
            return emit_bound_method(node, emit_receiver_expr(node.children[0]), "__call__");
        }
        std::string attr = node.ast->string_field("attr").value_or("");

        // A class variable or class-body value (classes-inheritance.md §4c): its cell, an lvalue. The receiver
        // runs only for its side effects -- a name has none (and a classmethod's `cls` has no C++ value at all).
        if (!node.annotations.class_attr_cell.empty()) {
            std::string cell = module_namespace(node.annotations.class_attr_cell_module) +
                               "::" + node.annotations.class_attr_cell + "()";
            const TypedNode& recv = node.children[0];
            const bool plain = recv.ast == nullptr || recv.ast->kind() == "Name" ||
                               (recv.type.has_value() && recv.type->id.name == "type" && recv.ast->kind() != "Call");
            if (plain) return cell;
            return "((void)(" + emit_expr(recv) + "), " + cell + ")";
        }

        // `super().<property>` (checker.cpp's type_of_attribute,
        // super_property_access): analogous to emit_call's dedicated
        // `super().<method>(...)` lowering just below in this file --
        // `super()` never resolves to a real receiver expression, so
        // `emit_expr(node.children[0])` (the `base` computed just below,
        // for every other shape this function handles) would render the
        // literal, invalid C++ `super()` text. Lowered the same way a
        // super-method call is: a statically base-class-qualified getter
        // call (`Base::__natpy_get_<attr>()`, implicit `this`), never
        // `this->__natpy_get_<attr>()` (which would just re-enter this very
        // override through virtual dispatch instead of reaching the base's
        // own implementation).
        if (node.annotations.super_property_access && current_method_owner_class_ != nullptr &&
            !current_method_owner_class_->bases.empty()) {
            natpy::sema::ClassLookup super_lookup = [&](const TypeId& id) { return find_class_interface(id, ctx_); };
            const ResolvedBase& super_base = current_method_owner_class_->bases[natpy::sema::super_base_index(
                *current_method_owner_class_, attr, super_lookup)];
            std::string base_type_text = bare_reference_inner_type(ResolvedType{super_base.id}, own_.dotted_name, &ctx_);
            const std::string getter = "__natpy_get_" + attr;
            const ClassInterface* super_ci = find_class_interface(super_base.id, ctx_);
            const std::string read =
                (closure_depth_ > 0 ? "this->" : "") + base_type_text + "::" +
                (super_ci != nullptr ? covariant_call_name(*super_ci, getter, getter, ctx_, own_.dotted_name) : getter) +
                "()";
            return reads_void_result(node) ? void_result_value(read) : read;
        }

        std::string base = emit_receiver_expr(node.children[0]);
        if (node.annotations.exception_args_access && node.type.has_value()) {
            return bare_reference_inner_type(*node.type, own_.dotted_name, &ctx_) +
                   "::natpy_from_vector(NatPy::rt::natpy_exception_arg_values<" +
                   render_imported_name("builtins", "str") + ">(" + base + "))";
        }
        // Exception chaining fields (exceptions.md §6) are exposed to NatPy
        // source under Python's real dunder attribute names, but the
        // runtime-library storage is spelled bare `cause`/`context`
        // (checker.cpp's type_of_attribute resolves the Python-facing
        // name; this is the matching codegen-side translation).
        const std::string python_attr = attr;
        if (attr == "__cause__") attr = "cause";
        else if (attr == "__context__") attr = "context";
        else if (attr == "__suppress_context__") attr = "suppress_context";
        if (attr != python_attr) {
            const std::string member = exception_member(node.children[0].type, attr);
            if (member != attr) return base + "->" + member;
        }

        // Class-level enum-member read (`Color.RED`) and `Color.__members__`
        // (value-vs-reference.md §7): both are plain, non-static fields of
        // the enum's `type` singleton -- unlike a general `@property`, whose
        // class-level read gives back the `_Property<I, V, S>` descriptor object
        // itself, these give back the value directly, so an ordinary
        // `base->attr` field read (no `__prop_` wrapper) is exactly right.
        // `base` is whatever the receiver expression already evaluated to:
        // a literal class name (`Color`) was already lowered to
        // `Color::s__class__()` by emit_name above, and a `type[Color]`-typed
        // variable lowers to itself -- so this naturally makes `Color.RED`
        // and `typ.RED` (for `typ = Color`) reach the identical singleton
        // instance, by construction, with no special-casing of the receiver.
        if (node.annotations.enum_member_access || node.annotations.enum_members_dict_access) {
            // An erased IntEnum/StrEnum has no singleton to read through: a
            // member IS its underlying literal (value-vs-reference.md §7), so
            // the read folds away entirely, and `__members__` calls the
            // header's emitted view helper. `base` is discarded -- it was
            // rendered as a `s__class__()` call that no longer exists.
            // The class is read off the receiver, a `type[C]`: a member whose method is called is typed as the
            // int/str it is.
            const TypeId* enum_cid = nullptr;
            if (!node.children.empty() && node.children[0].type.has_value() &&
                node.children[0].type->id.args.size() == 1) {
                enum_cid = &node.children[0].type->id.args[0];
            } else if (node.annotations.enum_member_access && node.type.has_value()) {
                enum_cid = &node.type->id;
            }
            if (enum_cid != nullptr) {
                if (const ClassInterface* eci = find_class_interface(*enum_cid, ctx_)) {
                    if (natpy::sema::is_erased_enum_kind(eci->enum_kind)) {
                        if (node.annotations.enum_members_dict_access) {
                            return render_erased_enum_helper(*eci, "members") + "()";
                        }
                        return render_erased_enum_member_literal(*eci, attr);
                    }
                    if (node.annotations.enum_member_access && !node.children.empty() &&
                        node.children[0].kind == TypedNodeKind::Name) {
                        return render_enum_member(qualified_class_name(*enum_cid, own_.dotted_name, &ctx_), attr);
                    }
                }
            }
            return base + "->" + cpp_safe_identifier(attr);
        }

        // Class-body `Final[T]` constant read (`Colors.gray`,
        // TypedAnnotations::class_constant_access): a real `static inline
        // const` member of the class ITSELF, not of its `type` singleton --
        // so, unlike the enum-member case just above, `base` (already
        // rendered as `Colors::s__class__()` by emit_name) is discarded and
        // the constant is named through its own class's qualified C++ name.
        // Reading a member off the result then follows the ordinary
        // value-category rules (`.` for a @value_type, never `->`), because
        // the node's own type is the constant's declared type -- the
        // cross-module `->`-instead-of-`.` hazard a module-level
        // Final[value_type] read once had (tests/multi/
        // cross_module_final_value_type) cannot recur here.
        if (node.annotations.class_constant_access) {
            TypeId owner;
            if (node.children[0].type.has_value() && node.children[0].type->id.name == "type" &&
                !node.children[0].type->id.args.empty()) {
                owner = node.children[0].type->id.args[0];
            }
            if (!owner.name.empty()) {
                std::string mod = owner.module.empty() ? own_.dotted_name : owner.module;
                return module_namespace(mod) + "::" + owner.name + render_generic_args(owner, own_.dotted_name, &ctx_) +
                       "::" + attr;
            }
        }

        // Class-body PEP-695 `type X = <value>` alias read (`cls.AP`,
        // `GridBase.AP` -- TypedAnnotations::class_type_alias_access, see
        // ClassInterface::type_aliases): like class_constant_access just
        // above, `base` (whatever the receiver rendered to -- `this` for
        // `cls`/`self`, or `GridBase::s__class__()` for a bare class name)
        // is discarded entirely and the aliased class's own `type[C]` value
        // is re-derived directly by name, exactly as a bare reference to
        // that class name would render (emit_name's own class-name-as-value
        // branch) -- this is what lets a further `.member` off this read
        // (`cls.AP.row`) reach the ordinary enum-member/property/class-
        // constant codegen unchanged, since it now sees the identical
        // `<TargetClass>::s__class__()` receiver a direct `TargetClass.row`
        // read would have produced.
        if (node.annotations.class_type_alias_access.has_value()) {
            const TypeId& target = *node.annotations.class_type_alias_access;
            std::string mod = target.module.empty() ? own_.dotted_name : target.module;
            return module_namespace(mod) + "::" + target.name + render_generic_args(target, own_.dotted_name, &ctx_) +
                   "::s__class__()";
        }

        // `fn.__name__` for a directly-named function (classes-
        // inheritance.md §7): the checker stashed the literal name on the
        // node instead of computing a receiver type, since a bare function
        // reference has no runtime name metadata to read -- emit it as a
        // plain compile-time string constant, skipping `emit_type_value`
        // (and `base`) entirely.
        if (node.annotations.direct_function_name.has_value()) {
            return "NatPy::rt::natpy_make_ref<NatPy::builtins::str>(std::string(\"" +
                   *node.annotations.direct_function_name + "\"))";
        }

        // `__class__` / `__name__` / `__module__` (classes-inheritance.md §7,
        // object.h's `NatPy::rt::type`).
        //
        // `x.__class__` lowers to the class's type value (the same value
        // `type(x)` produces): a reference-class instance via its virtual
        // `__class__()`, a value type via `MyClass::s__class__()`, and a
        // `type`-typed receiver via itself. `x.__name__` / `x.__module__`
        // lower to the identically-named field of that same type value --
        // `NatPy::rt::type::__name__`/`__module__` keep the unmangled
        // dunder spelling directly (object.h), unlike an ordinary Python
        // class body field, so no name translation is needed here. Checker.cpp
        // types `.__name__`/`.__module__` as ordinary `str` (CPython's own
        // type), but the field itself is a bare `std::string_view` (object.h
        // -- `type` cannot depend on the stdlib-compiled `str`), so the read
        // wraps it into a fresh `Ref<str>` to match its checked type.
        if (attr == "__class__" || attr == "__name__" || attr == "__module__") {
            TypeId bid;
            if (node.children[0].type.has_value()) bid = node.children[0].type->id;
            // A bare generic class name (`Iterable.__name__`) is no class value of its own: its name is static.
            if (bid.name.empty() && attr != "__class__" && node.children[0].kind == TypedNodeKind::Name &&
                node.children[0].ast != nullptr) {
                std::string id = node.children[0].ast->string_field("id").value_or("");
                TypeId cid = is_declared(id) ? TypeId{} : class_id_for_name(id);
                if (!cid.name.empty() && find_class_interface(cid, ctx_) != nullptr) {
                    auto [pub_name, pub_module] =
                        class_public_name(cid.module.empty() ? own_.dotted_name : cid.module, cid.name);
                    return "NatPy::rt::natpy_make_ref<NatPy::builtins::str>(std::string(\"" +
                           (attr == "__name__" ? pub_name : pub_module) + "\"))";
                }
            }
            std::string tv = emit_type_value(base, bid);
            if (attr == "__class__") return tv;
            return "NatPy::rt::natpy_make_ref<NatPy::builtins::str>(std::string(" + tv + "->" + attr + "))";
        }

        // `<module>.variable` (`math.pi`, `sys.version`) -- a plain `import
        // module` module-level-variable read. `base` is a bare Name bound to
        // an `import module` (not a from-import alias, already resolved
        // through own_.symbol_table elsewhere) that owns a module-level
        // variable named `attr`. Every module-level variable is a plain
        // namespace-scope C++ variable, initialized directly at its
        // declaration (see render()'s module-var emission loop) -- always a
        // direct qualified reference, never a call. A module has no type: a typed base is a local of its name.
        if (!node.children[0].type.has_value() && node.children[0].ast != nullptr &&
            node.children[0].ast->kind() == "Name") {
            std::string base_name = node.children[0].ast->string_field("id").value_or("");
            for (const natpy::frontend::ImportDecl& imp : outline_.imports) {
                if (imp.kind != natpy::frontend::ImportKind::Import) continue;
                if (imp.module_alias.value_or(imp.module) != base_name) continue;
                const ResolvedInterface* module_interface = find_module_interface(imp.module);
                if (module_interface == nullptr) break;
                auto vit = module_interface->variables.find(attr);
                if (vit == module_interface->variables.end()) break;
                return module_namespace(imp.module) + "::" + cpp_safe_identifier(attr);
            }
        }

        // Bound-method-as-value (`c.method`, `MyClass.age.__get__` -- an
        // attribute read the checker typed as a bound-method `Callable` and
        // marked with bound_method_value): lower it to a `std::function<...>`
        // wrapping the bound method rather than the plain `base->attr`
        // field-access fallback below. Must run BEFORE the property/field
        // handling (a bound-method read is neither a field access nor a
        // property getter).
        if (node.annotations.static_method_value) {
            return emit_static_method_value(node, attr);
        }
        if (node.annotations.bound_method_value) {
            return emit_bound_method(node, base, attr);
        }

        // Class-attribute descriptor read (`MyClass.age`, `A[int].age`,
        // `type(c).age`, or a `type[C]`-typed variable's `.age`): the checker
        // types every one of these shapes uniformly as
        // `Property[<instance>, <value>]` (concrete, whether or not the class
        // is generic -- a non-generic class's instance id just carries no
        // args). `base`'s own C++ type is the concrete nested `<Class>::type`
        // -- either directly (a bare class name, a fully-subscripted generic
        // class name, or any other `type[C]`-typed expression) or via a
        // `natpy_cast_object` downcast after a virtual `__class__()` call
        // (`type(x)`/`x.__class__` -- emit_type_value above), since
        // checker.cpp's type_of_attribute only ever produces this
        // `Property[...]` shape once `base`'s static type has already
        // resolved to `type[C]`. So this is always a call of the nested `type`
        // class's own `__prop_<attr>()` accessor template
        // (emit_header.cpp's emit_type_descriptor) -- `__prop_<attr>`, not
        // bare `<attr>`, to avoid colliding with `NatPy::rt::type`'s own
        // inherited `__name__`/`__module__` identity fields (a Python
        // property literally named `__name__` or `__module__` would
        // otherwise shadow them).
        if (node.type.has_value() && node.type->id.module == "builtins" && node.type->id.name == "_Property" &&
            node.type->id.args.size() == 3) {
            return base + "->template __prop_" + attr + "<>()";
        }

        // An enum value's `value`/`name` (value-vs-reference.md §7): synthetic
        // property getters emit_header.cpp's emit_enum_struct hand-emits, so
        // no PropertyInfo backs them and the general instance-property branch
        // below (which also excludes Value-category receivers outright) cannot
        // find them. An enum is a value type held directly, never through a
        // `Ref<T>`, so the getter is reached with `.` -- except on `self`,
        // which is the enclosing method's own `this`.
        // A bare `IntEnum`/`StrEnum` receiver: the value IS the receiver once
        // erased (value-vs-reference.md §7). Checked ahead of the Value-category
        // guard below -- a bare `StrEnum` carries `str`'s Reference category.
        if (attr == "value" && node.children[0].type.has_value() &&
            node.children[0].type->id.module.empty() &&
            (node.children[0].type->id.name == "IntEnum" || node.children[0].type->id.name == "StrEnum")) {
            return base;
        }
        if ((attr == "value" || attr == "name") && node.children[0].type.has_value()) {
            if (const ClassInterface* eci = find_class_interface(node.children[0].type->id, ctx_)) {
                if (natpy::sema::is_erased_enum_kind(eci->enum_kind)) {
                    if (attr == "value") return base;
                    return render_erased_enum_helper(*eci, "name") + "_of(" + base + ")";
                }
            }
        }
        if ((attr == "value" || attr == "name") && node.children[0].type.has_value() &&
            node.children[0].type->category == TypeCategory::Value) {
            // A plain `Enum` keeps its flat struct and its two hand-emitted
            // getters (the erased kinds were already handled above).
            const ClassInterface* peci = find_class_interface(node.children[0].type->id, ctx_);
            if (peci != nullptr && peci->enum_kind != natpy::sema::EnumKind::None) {
                return base + (base == "this" ? "->" : ".") + "__natpy_get_" + attr + "()";
            }
            // The same two getters on an enum-kind-bounded type parameter,
            // which names a whole enum family and so has no ClassInterface of
            // its own. Every admissible class emits both, so the spelling is
            // identical -- C++ resolves it at instantiation.
            if (node.children[0].type->is_type_param &&
                ctx_.active_type_param_enum_bounds.count(node.children[0].type->id.name) != 0) {
                return base + (base == "this" ? "->" : ".") + "__natpy_get_" + attr + "()";
            }
        }

        // Instance-property read (`c.age`, `self.age`, plan-properties.md
        // Phase E): when the base's resolved class declares a property named
        // `attr` (and a field of that name didn't already win above -- a field
        // lookup happens in the checker, so reaching here means no field
        // matched), the read is the getter: `base->__natpy_get_<attr>()`.
        // A `@value_type` receiver
        // (classes-inheritance.md §7): the struct is held by value, so the getter is reached with
        // `.` (or `this->` on `self`); value types only ever carry
        // getter-only properties (a setter/deleter is a compile error,
        // validate.cpp), so no write path needs a value-type branch.
        if (node.children[0].type.has_value()) {
            const TypeId& bid = node.children[0].type->id;
            if (const ClassInterface* ci = find_class_interface(bid, ctx_)) {
                std::vector<std::string> visited;
                if (find_property_in_class_or_bases(*ci, attr, visited)) {
                    std::string getter_op;
                    if (node.children[0].type->category == TypeCategory::Value) {
                        getter_op = (base == "this") ? "->" : ".";
                    } else {
                        getter_op = "->";
                    }
                    const std::string getter = "__natpy_get_" + attr;
                    const std::string read = (getter_op == "->" ? object_of(node.children[0], base) : base) +
                                             getter_op +
                                             covariant_call_name(*ci, getter, getter, ctx_, own_.dotted_name) + "()";
                    return reads_void_result(node) ? void_result_value(read) : read;
                }
            }
        }

        if (const ParamMember member = param_member(node.children[0].type, attr); member != ParamMember::Field) {
            const std::string getter = "__natpy_get_" + attr + "()";
            if (member == ParamMember::Property) return object_of(node.children[0], base) + "->" + getter;
            if (const natpy::sema::ResolvedTypeParam& tp = *type_param_decl(node.children[0].type); tp.bound.has_value()) {
                return bare_reference_inner_type(*tp.bound, own_.dotted_name, &ctx_) + "::natpy_read_" + attr + "(" + base + ")";
            }
            return "[](const auto& __o) { if constexpr (requires { __o->" + getter + "; }) return __o->" + getter +
                   "; else return __o->" + cpp_safe_identifier(attr) + "; }(" + base + ")";
        }
        bool base_is_value = node.children[0].type.has_value() && node.children[0].type->category == TypeCategory::Value;
        std::string op = (base == "this") ? "->" : (base_is_value ? "." : "->");
        // Reserved-identifier mangler on the emitted field spelling, in
        // lockstep with the declaration site (emit_header.cpp) and the
        // write site (emit_assign_to_attribute).
        return (op == "->" ? object_of(node.children[0], base) : base) + op + cpp_safe_identifier(attr);
    }

    // `<Module>::<Enum>__natpy_<what>` -- the header-emitted free helpers an
    // erased enum gets in place of a struct (emit_header.cpp's
    // emit_erased_enum_helpers).
    std::string render_erased_enum_helper(const ClassInterface& eci, const char* what) {
        return erased_enum_helper(eci, what, own_.dotted_name);
    }

    // Whether `have` is an IntEnum/StrEnum and `to` the `int`/`str` its members are in C++.
    bool erased_enum_as(const std::optional<ResolvedType>& have, const ResolvedType& to) const {
        if (!have.has_value() || have->nullable || to.nullable) return false;
        const ClassInterface* ci = find_class_interface(have->id, ctx_);
        if (ci == nullptr || !natpy::sema::is_erased_enum_kind(ci->enum_kind)) return false;
        return to.id.args.empty() && (to.id.module.empty() || is_builtins_module(to.id.module)) &&
               to.id.name == (ci->enum_kind == EnumKind::IntEnum ? "int" : "str");
    }

    // `text`, the value of `n`, for something that writes its `repr()`: a member of an erased enum brings its own.
    std::string with_enum_repr(const TypedNode& n, const std::string& text) {
        const ClassInterface* eci = n.type.has_value() ? find_class_interface(n.type->id, ctx_) : nullptr;
        if (eci == nullptr || !natpy::sema::is_erased_enum_kind(eci->enum_kind)) return text;
        return "NatPy::rt::NatpyEnumMember(" + text + ", " + render_erased_enum_helper(*eci, "repr") + "_of)";
    }

    // The underlying literal a named member of an erased enum carries.
    std::string render_erased_enum_member_literal(const ClassInterface& eci, const std::string& member) {
        for (const natpy::sema::ResolvedEnumMember& em : eci.enum_members) {
            if (em.name != member) continue;
            if (eci.enum_kind == natpy::sema::EnumKind::IntEnum) {
                return render_int_literal(em.int_value.value_or(0));
            }
            return render_shared_str_literal(em.str_value.value_or(""), render_imported_name("builtins", "str"));
        }
        return "0";
    }

    // `C.m` as a value (a `@staticmethod`/`@classmethod` read through the class): a plain static-member
    // address, disambiguated by cast when overloaded, and wrapped exactly like a free function's value
    // when its signature diverges from the Callable's storage types or the target is nullable.
    std::string emit_static_method_value(const TypedNode& node, const std::string& attr) {
        if (node.children.empty() || !node.children[0].type.has_value() || !node.type.has_value()) return "0";
        const TypeId& tv = node.children[0].type->id;
        if (tv.args.empty()) return "0";
        const TypeId& cid = tv.args[0];
        const ClassInterface* ci = find_class_interface(cid, ctx_);
        if (ci == nullptr) return "0";
        const ResolvedFunction* m = find_method_recursive(*ci, attr, ctx_);
        if (m == nullptr) return "0";
        const ResolvedFunction& sig = node.annotations.selected_overload_value.has_value()
                                          ? m->overloads[*node.annotations.selected_overload_value]
                                          : *m;
        std::string qualified = qualified_class_name(cid, own_.dotted_name, &ctx_) +
                                render_generic_args(cid, own_.dotted_name, &ctx_) + "::" +
                                cpp_method_name(attr, ci->is_value_type);
        std::string target = "&" + qualified;
        if (node.annotations.selected_overload_value.has_value()) {
            std::string ret_type = sig.returns_none ? "void" : cpp_storage_type(sig.return_type, own_.dotted_name, &ctx_);
            std::string type_list;
            for (size_t i = 0; i < sig.params.size(); ++i) {
                if (i != 0) type_list += ", ";
                type_list += param_signature_cpp_type(sig.params[i], own_.dotted_name, &ctx_);
            }
            target = "static_cast<" + ret_type + " (*)(" + type_list + ")>(" + target + ")";
        }
        bool nullable = node.type->nullable;
        if (!free_function_needs_callable_adapter(sig, nullable)) return target;
        std::string callee = node.annotations.selected_overload_value.has_value() ? target : qualified;
        return emit_function_value_adapter(sig, callee, nullable);
    }

    // The class whose declaration of `name` a lookup from `ci` finds (find_method_recursive).
    const ClassInterface* declaring_class_of_method(const ClassInterface& ci, const std::string& name) const {
        for (const ResolvedFunction& m : ci.methods) {
            if (m.name == name) return &ci;
        }
        for (const ResolvedBase& b : ci.bases) {
            const ClassInterface* bci = find_class_interface(b.id, ctx_);
            if (bci == nullptr) continue;
            if (const ClassInterface* found = declaring_class_of_method(*bci, name)) return found;
        }
        return nullptr;
    }

    std::string emit_bound_method(const TypedNode& node, const std::string& recv, const std::string& attr) {
        if (node.children.empty() || !node.children[0].type.has_value()) return "0";
        const ClassInterface* ci = find_class_interface(node.children[0].type->id, ctx_);
        if (ci == nullptr) return "0";
        const ResolvedFunction* m = find_method_recursive(*ci, attr, ctx_);
        if (m == nullptr) return "0";
        // A Callable-captured `@overload`-declared method (unions.md's Callable-capture rule,
        // checker.cpp's select_value_overload): the checker recorded which of `m->overloads`
        // exactly matches the target slot -- render THAT signature (never `m`'s own, which is
        // only ever the first expansion's, interface.cpp's expand_union_param_overloads) and cast
        // the member-pointer literal below to it, so C++ overload resolution picks the identical
        // one signature.
        const ResolvedFunction& declared =
            node.annotations.selected_overload_value.has_value() ? m->overloads[*node.annotations.selected_overload_value] : *m;

        // Return types are rendered from the resolved method's own signature:
        // a `-> None` method emits `void`; anything else its ordinary storage
        // type (mirrors how emit_nested_functiondef / emit_header render a
        // function signature's return).
        // In a generic class's own terms, the types are the receiver's.
        const ResolvedFunction sig = through_receiver(*ci, node.children[0].type->id.args,
                                                      node.annotations.static_slot ? static_slot_signature(declared) : declared);
        std::string ret_type =
            sig.returns_none ? "void" : cpp_storage_type(sig.return_type, own_.dotted_name, &ctx_);

        std::string type_list;  // "CPP_TYPE, ..." -- the trampoline's explicit Args... template arguments
        for (size_t i = 0; i < sig.params.size(); ++i) {
            if (i != 0) type_list += ", ";
            type_list += param_signature_cpp_type(sig.params[i], own_.dotted_name, &ctx_);
        }

        std::string cpp_name = node.annotations.static_slot
                                   ? static_slot_cpp_name(*declaring_class_of_method(*ci, attr), *m)
                                   : covariant_call_name(*ci, attr, cpp_method_name(attr, ci->is_value_type), ctx_, own_.dotted_name);
        // The receiver as the callable holds it: a `Ref<Class>` or a `@value_type` copy, owned, since the callable
        // may outlive the read; `self` in a callable proven to stay within the frame is its raw `Class*`.
        // Generic-class args (e.g. a property descriptor's `_Property<Ref<MyClass>, int64_t>`,
        // or a bound method on a generic class's own instance) come from the receiver's *concrete*
        // resolved type (`node.children[0].type->id`), not `ci->id` (the class's bare declaration,
        // still carrying unsubstituted type params) -- same distinction kwonly_call_struct_type
        // draws between its own `ci->id` and `recv_id` parameters, for the same reason: naming a
        // generic class's member (here, via pointer-to-member) needs it fully instantiated
        // (`_Property<...>::`), not the bare template name alone.
        std::string generic_args = render_generic_args(node.children[0].type->id, own_.dotted_name, &ctx_);
        const bool raw_self = recv == "this" && node.annotations.closure_within_frame && !ci->is_value_type;
        std::string recv_type = raw_self
                                     ? (qualified_class_name(ci->id, own_.dotted_name, &ctx_) + generic_args + "*")
                                     : cpp_storage_type(*node.children[0].type, own_.dotted_name, &ctx_);
        // `natpy_make_bound_method<hash of the name, &Class::method, Recv, R, Args...>` (collections.h), never a
        // lambda: the name is half of the callable's identity, so `c.method` written at two places compares equal.
        std::string qualified_class = qualified_class_name(ci->id, own_.dotted_name, &ctx_) + generic_args;
        std::string member_ptr = "&" + qualified_class + "::" + cpp_name;
        if (node.annotations.selected_overload_value.has_value()) {
            // Disambiguates which C++ overload's address `&Class::method` names -- required the
            // moment the method has more than one (unions.md's Callable-capture rule). A
            // `@staticmethod`/`@classmethod` compiles to a plain (non-member) C++ function, so its
            // own address is disambiguated the same way a free function's is (a bare `R(*)(P...)`
            // cast); an ordinary instance method needs the member-pointer spelling instead.
            member_ptr = m->is_static || m->is_classmethod
                             ? "static_cast<" + ret_type + " (*)(" + type_list + ")>(" + member_ptr + ")"
                             : "static_cast<" + ret_type + " (" + qualified_class + "::*)(" + type_list + ")>(" +
                                   member_ptr + ")";
        }
        // A refcount-elided (Borrowed) receiver is a bare `Class*`; the callable outlives the borrow, so it
        // holds an owning handle, the type `recv_type` names.
        std::string owned_recv = recv;
        if (recv == "this" && !raw_self) {
            owned_recv = ci->is_value_type ? "(*this)" : "NatPy::rt::natpy_self_ref(this)";
        }
        const TypedNode& recv_node = node.children[0];
        if (recv != "this" && recv_node.kind == TypedNodeKind::Name && recv_node.ast != nullptr &&
            is_borrowed(recv_node.ast->string_field("id").value_or(""))) {
            owned_recv = "NatPy::rt::natpy_borrow_to_owned(" + recv + ")";
        }
        return "NatPy::rt::natpy_make_bound_method<NatPy::rt::natpy_type_hash(\"" + attr + "\"), " + member_ptr + ", " + recv_type + ", " + ret_type +
               (type_list.empty() ? "" : ", " + type_list) + ">(" + owned_recv + ")";
    }

    // `bytes % args`: the format's raw bytes go through the shared engine in bytes mode and the
    // result is built as the left operand's own kind.
    std::string emit_bytes_percent_format(const TypedNode& fmt_node, const TypedNode& args_node) {
        std::string inner = bare_reference_inner_type(*fmt_node.type, own_.dotted_name, &ctx_);
        const std::string fmt = "NatPy::rt::natpy_bytes_view(" + emit_expr(fmt_node) + ")";
        std::string call;
        if (args_node.kind == TypedNodeKind::TupleExpr && !display_has_unpack(args_node)) {
            call = "NatPy::rt::natpy_percent_format_bytes_tuple(" + fmt;
            for (const TypedNode& e : args_node.children) call += ", " + emit_expr(e);
            call += ")";
        } else {
            call = "NatPy::rt::natpy_percent_format_bytes(" + fmt + ", " + emit_expr(args_node) + ")";
        }
        return "NatPy::rt::natpy_bytes_of<" + inner + ">(" + call + ")";
    }

    // `fmt % args` (strings.md §8): a tuple display's elements are the arguments, a
    // tuple value is unpacked, a `dict` is a mapping, anything else is one argument.
    std::string emit_percent_format(const TypedNode& fmt_node, const TypedNode& args_node, bool bytes_mode = false) {
        if (bytes_mode) return emit_bytes_percent_format(fmt_node, args_node);
        std::string str_type = render_imported_name("builtins", "str");
        std::string fmt = "(" + emit_expr(fmt_node) + ")->bytes()";
        // Only `%r` and `%a` read an argument's repr.
        const AstValue* literal = fmt_node.kind == TypedNodeKind::Constant && fmt_node.ast != nullptr ? fmt_node.ast->get("value") : nullptr;
        const bool reads_repr = literal == nullptr || !literal->is_string() ||
                                literal->as_string().find_first_of("ra") != std::string::npos;
        auto argument = [&](const TypedNode& n) { return reads_repr ? with_enum_repr(n, emit_expr(n)) : emit_expr(n); };
        const std::optional<ResolvedType>& at = args_node.type;
        std::string call;
        if (args_node.kind == TypedNodeKind::TupleExpr && !display_has_unpack(args_node)) {
            call = "NatPy::rt::natpy_percent_format_tuple(" + fmt;
            for (const TypedNode& e : args_node.children) call += ", " + argument(e);
            call += ")";
        } else if (at.has_value() && !at->nullable && is_builtins_module(at->id.module) && at->id.name == "dict") {
            call = "NatPy::rt::natpy_percent_format_mapping(" + fmt + ", " + emit_expr(args_node) + ")";
        } else {
            call = "NatPy::rt::natpy_percent_format(" + fmt + ", " + argument(args_node) + ")";
        }
        return "NatPy::rt::natpy_make_ref<" + str_type + ">(" + call + ")";
    }

    // The signature a Call node was bound against: for an `@overload`-declared
    // callee, the overload the checker selected (functions-and-calls.md §11) --
    // its parameter types, not the never-emitted implementation's, drive the
    // argument rendering.
    const ResolvedFunction* bound_signature(const ResolvedFunction* fn, const TypedNode& node) const {
        if (fn == nullptr || !node.annotations.selected_overload.has_value()) return fn;
        size_t i = *node.annotations.selected_overload;
        if (i >= fn->overloads.size()) return fn;
        if (typed_.native_numbers) i = native_numbers_arm(*fn, i, node);
        return &fn->overloads[i];
    }

    // `-fnative-numbers` (primitives.md §5): a call of a stdlib `math` function whose selected arm takes Python
    // `float`s calls its `cython.double` arm instead, when one with the same parameters (a `float` one a
    // `cython.double`) returns the same C++ type: IEEE results, no ValueError / OverflowError.
    size_t native_numbers_arm(const ResolvedFunction& fn, size_t i, const TypedNode& node) const {
        if (!node.annotations.callee.has_value() || node.annotations.callee->key.rfind("math::", 0) != 0) return i;
        auto mit = all_.find("math");
        if (mit == all_.end() || !mit->second.from_stdlib) return i;
        auto is_double = [](const TypeId& t) { return t.module == "cython" && t.name == "double"; };
        auto is_float = [](const TypeId& t) { return (t.module.empty() || t.module == "builtins") && t.name == "float"; };
        const ResolvedFunction& arm = fn.overloads[i];
        bool any_float = false;
        for (const ResolvedParam& p : arm.params) any_float = any_float || is_float(p.type.id);
        if (!any_float) return i;
        for (size_t j = 0; j < fn.overloads.size(); ++j) {
            const ResolvedFunction& other = fn.overloads[j];
            if (j == i || other.params.size() != arm.params.size()) continue;
            bool same = arm.returns_none == other.returns_none &&
                        (arm.returns_none || (is_float(arm.return_type.id) ? is_double(other.return_type.id)
                                                                             : arm.return_type.id == other.return_type.id));
            bool widened = false;
            for (size_t k = 0; same && k < arm.params.size(); ++k) {
                const TypeId& a = arm.params[k].type.id;
                const TypeId& b = other.params[k].type.id;
                const bool to_double = is_float(a) && is_double(b);
                widened = widened || to_double;
                same = to_double || a == b;
            }
            if (same && widened) return j;
        }
        return i;
    }

    // A class-dispatched binary dunder with no C++ operator token of its own
    // (`/`, `//`, `%`, `**`, `@`, `divmod`): a plain by-name call on whichever
    // operand owns the resolved dunder, forward or reflected.
    std::string emit_dunder_call(const TypedNode& left, const TypedNode& right, const std::string& lhs,
                                 const std::string& rhs, const TypedAnnotations& ann) {
        bool reflected = ann.dunder_reflected;
        const TypedNode& self_node = reflected ? right : left;
        const std::string& self_text = reflected ? rhs : lhs;
        const std::string& other_text = reflected ? lhs : rhs;
        const std::string other = other_text == "this" ? emit_stored_value_expr(reflected ? left : right) : other_text;
        bool self_is_value = self_node.type.has_value() && self_node.type->category == TypeCategory::Value;
        std::string type_args;
        if (ann.explicit_call_type_args.has_value()) {
            for (const ResolvedType& t : *ann.explicit_call_type_args) {
                type_args += (type_args.empty() ? "<" : ", ") + cpp_storage_type(t, own_.dotted_name, &ctx_);
            }
            type_args += ">";
        }
        const ClassInterface* self_ci = self_node.type.has_value() ? find_class_interface(self_node.type->id, ctx_) : nullptr;
        const ResolvedFunction* declared = self_ci != nullptr ? find_method_recursive(*self_ci, *ann.resolved_dunder, ctx_) : nullptr;
        const bool entry = !reflected && declared != nullptr && declared->has_reflected_slot;
        const bool dependent = !type_args.empty() && (auto_param_depth_ > 0 || (self_node.type.has_value() &&
                                                                               mentions_type_param(self_node.type->id)));
        return self_text + (self_text != "this" && self_is_value ? "." : "->") + (dependent ? "template " : "") +
               (entry ? operator_entry_cpp_name(*ann.resolved_dunder) : *ann.resolved_dunder) + type_args + "(" + other + ")";
    }

    // Whether the class of `self` has `dunder` from a generic class above it, or from one of several that declare it: C++
    // does not prefer the nearer class's free operator.
    bool called_by_name(const std::optional<ResolvedType>& self, const std::string& dunder) {
        const ClassInterface* ci = self.has_value() ? find_class_interface(self->id, ctx_) : nullptr;
        if (ci == nullptr || ci->is_value_type || has_own_method(*ci, dunder)) return false;
        size_t declaring = 0;
        for (const TypeId& id : natpy::sema::class_mro(ci->id, [this](const TypeId& c) { return find_class_interface(c, ctx_); })) {
            const ClassInterface* base = find_class_interface(id, ctx_);
            if (base == nullptr || !has_own_method(*base, dunder)) continue;
            if (++declaring > 1 || !base->type_params.empty()) return true;
        }
        return false;
    }

    // Whether the C++ expression of an `int` is an `int64_t`: a literal's, and what is computed from only literals and
    // bools, is an `int`.
    static bool is_int64_in_cpp(const TypedNode& n) {
        if (n.kind == TypedNodeKind::Constant || !n.type.has_value() || n.type->id.name != "int") return false;
        if (n.kind != TypedNodeKind::UnaryOp && n.kind != TypedNodeKind::BinOp && n.kind != TypedNodeKind::IfExp) return true;
        return std::any_of(n.children.begin(), n.children.end(), is_int64_in_cpp);
    }

    // `text`, an operand of a runtime function whose parameter is an `int64_t`: a literal that is an `int` in C++
    // needs no width of its own there.
    static std::string plain_int_literal(const std::string& text) {
        static const std::string kOpen = "INT64_C(";
        if (text.rfind(kOpen, 0) != 0 || text.size() > kOpen.size() + 10 ||
            text.find_first_not_of("-0123456789", kOpen.size()) != text.size() - 1) {
            return text;
        }
        return text.substr(kOpen.size(), text.size() - kOpen.size() - 1);
    }

    // `text`, the value of `n`, as a double.
    static std::string as_double(const TypedNode& n, const std::string& text) {
        const std::optional<ResolvedType>& t = n.type;
        if (t.has_value() && t->category == TypeCategory::Value && !t->nullable && t->id.module.empty() &&
            t->id.name == "float") {
            return text;
        }
        const std::string plain = plain_int_literal(text);
        return plain != text ? plain + ".0" : "static_cast<double>(" + text + ")";
    }

    // `lhs_override`: the AugAssign path's own independently-checked *read* node for a
    // Subscript target (checker.cpp's type_subscript_as_read) -- `x[k] op= v` computes its
    // left operand through this node instead of `node.children[0]` (the Store-context node,
    // correct for the eventual write but not for this read, whose `__getitem__` key
    // parameter may differ from `__setitem__`'s, functions-and-calls.md §11).
    // How tightly the C++ operator of `n` binds when it is `+`, `-` or `*` between Python numbers, whose text is then
    // that operation in parentheses or a call; 0 for anything else.
    static int number_precedence(const TypedNode& n) {
        const AstNode* op = n.kind == TypedNodeKind::BinOp && n.ast != nullptr ? n.ast->child("op") : nullptr;
        if (op == nullptr || n.annotations.resolved_dunder.has_value() || !n.annotations.conversions.empty() ||
            !is_python_float_or_int(n.type) || n.children.size() != 2 || !is_python_float_or_int(n.children[0].type) ||
            !is_python_float_or_int(n.children[1].type)) {
            return 0;
        }
        return op->kind() == "Mult" ? 2 : op->kind() == "Add" || op->kind() == "Sub" ? 1 : 0;
    }

    // Drops the parentheses of an operand that binds as `node` reads it without them: `a * b + c`, `a - b + c`.
    static void drop_operand_parens(const TypedNode& node, const TypedNode& lhs_node, std::string& lhs,
                                    const TypedNode& rhs_node, std::string& rhs) {
        const AstNode* op = node.ast != nullptr ? node.ast->child("op") : nullptr;
        const int own = op == nullptr || node.annotations.resolved_dunder.has_value() ? 0
                        : op->kind() == "Mult"                                       ? 2
                        : op->kind() == "Add" || op->kind() == "Sub"                 ? 1
                                                                                     : 0;
        if (own == 0 || !is_python_float_or_int(lhs_node.type) || !is_python_float_or_int(rhs_node.type)) return;
        if (number_precedence(lhs_node) >= own) lhs = strip_one_paren_if_full(lhs);
        if (number_precedence(rhs_node) > own) rhs = strip_one_paren_if_full(rhs);
    }

    std::string emit_binop(const TypedNode& node, const TypedNode* lhs_override = nullptr) {
        if (node.children.size() < 2 || node.ast == nullptr) return "0";
        const TypedNode& lhs_node = lhs_override != nullptr ? *lhs_override : node.children[0];
        const TypedNode& rhs_node = node.children[1];
        if (node.annotations.percent_format) return emit_percent_format(lhs_node, rhs_node, node.annotations.percent_bytes);
        if (lhs_override == nullptr && repeats_list_literal(node)) {
            return emit_list_literal(lhs_node, &rhs_node);
        }
        if (lhs_override == nullptr) {
            // One buffer of the right size, however many leaves (strings.md §4). Each is a view of an object that lives to
            // the end of the expression.
            const std::vector<const TypedNode*> leaves = str_sum_leaves(node);
            if (leaves.size() >= 3) {
                std::string views;
                for (const TypedNode* leaf : leaves) {
                    const std::optional<std::string> literal = str_literal_view_text(*leaf);
                    views += (views.empty() ? "" : ", ") + (literal.has_value() ? *literal : emit_expr(*leaf) + "->bytes()");
                }
                return "NatPy::rt::natpy_concat({" + views + "})";
            }
        }
        std::string lhs = emit_expr(lhs_node);
        std::string rhs = emit_expr(rhs_node);
        drop_operand_parens(node, lhs_node, lhs, rhs_node, rhs);
        if (node.annotations.resolved_dunder.has_value()) {
            const bool reflected = node.annotations.dunder_reflected;
            std::string& other = reflected ? lhs : rhs;
            other = copy_unstable_dunder_arg(other, reflected ? lhs_node : rhs_node, node,
                                             (reflected ? rhs_node : lhs_node).type, *node.annotations.resolved_dunder, 0);
        }

        const AstNode* op_ast = node.ast->child("op");
        std::string opkind = op_ast != nullptr ? op_ast->kind() : "";

        // `(a, b) + (c,)` / `(0,) * 3` (Checker::fixed_tuple_sum).
        if (node.type.has_value() && is_fixed_tuple(*node.type) && !node.annotations.resolved_dunder.has_value()) {
            if (opkind == "Add") return "std::tuple_cat(" + lhs + ", " + rhs + ")";
            const bool tuple_first = lhs_node.type.has_value() && is_fixed_tuple(*lhs_node.type);
            return "NatPy::rt::natpy_tuple_repeat<" + plain_int_literal(tuple_first ? rhs : lhs) + ">(" +
                   (tuple_first ? lhs : rhs) + ")";
        }

        // `&`/`|`/`^` of two bools is a bool; C++ computes it as an int.
        if ((opkind == "BitAnd" || opkind == "BitOr" || opkind == "BitXor") && node.type.has_value() &&
            node.type->id.module.empty() && node.type->id.name == "bool" && !node.annotations.resolved_dunder.has_value()) {
            return "static_cast<bool>(" + lhs + " " + (opkind == "BitAnd" ? "&" : opkind == "BitOr" ? "|" : "^") + " " +
                   rhs + ")";
        }

        // Class-dispatched Div/FloorDiv/Mod/Pow/MatMult (operators-
        // dunders.md §1/§5, checker.cpp's dunder_names_for_binop): checked
        // first, ahead of every primitive/native-cpp special case below --
        // `division_marked`/the Mod/Pow branches are set/checked purely by
        // opkind, independent of whether a class dunder actually matched
        // (checker.cpp's type_of_binop sets division_marked for any Div/
        // FloorDiv unconditionally), so a resolved class dunder must win
        // here or it would never be reached. None of these four have a
        // native C++ operator token this project emits a glue-operator
        // overload for the way Add/Sub/Mult do -- simpler and uniform with
        // how abs()/round()/int()/float()/the in-place family already
        // dispatch instead: a plain by-name method call, unrenamed.
        if (node.annotations.resolved_dunder.has_value() &&
            (opkind == "Div" || opkind == "FloorDiv" || opkind == "Mod" || opkind == "Pow" || opkind == "MatMult" ||
             node.annotations.explicit_call_type_args.has_value())) {
            return emit_dunder_call(lhs_node, rhs_node, lhs, rhs, node.annotations);
        }
        // The free operator of a generic class deduces the class's type arguments from its operand, which a subclass
        // (`class Ints(Bag[int])`) does not give.
        if (node.annotations.resolved_dunder.has_value() &&
            called_by_name((node.annotations.dunder_reflected ? rhs_node : lhs_node).type,
                                  *node.annotations.resolved_dunder)) {
            return emit_dunder_call(lhs_node, rhs_node, lhs, rhs, node.annotations);
        }
        if (node.annotations.resolved_dunder.has_value()) {
            // A reference class's operator-token dunder resolves through its free glue operator
            // (emit_header.cpp's emit_glue_pair), which takes a `Ref<T>`, not a bare `this`.
            for (size_t i = 0; i < 2; ++i) {
                const TypedNode& operand = i == 0 ? lhs_node : rhs_node;
                if (is_bare_self_or_cls_name(operand) && operand.type.has_value() &&
                    operand.type->category != TypeCategory::Value && operand.annotations.conversions.empty()) {
                    (i == 0 ? lhs : rhs) = "NatPy::rt::natpy_self_ref(this)";
                }
            }
        }

        // A native (`cython.*`) result computes in its own C++ type, as C++ arithmetic does
        // (primitives.md §2.1): IEEE `/`, Python-signed `//`/`%` on floating types.
        const std::optional<ResolvedType>& native_type = node.type;
        const std::string native_cpp = native_scalar_cpp_type(native_type);
        // A signed native integer wraps on overflow and a shift never shifts past its width
        // (primitives.md §2.6); unsigned `+`/`-`/`*` already wrap in C++.
        // The helpers deduce the C++ type from the operands (natpy_arith_t), which the checker's type
        // only approximates for a platform-width `long`.
        static const std::map<std::string, std::string> kArith = {
            {"Add", "natpy_arith_add"}, {"Sub", "natpy_arith_sub"}, {"Mult", "natpy_arith_mul"},
            {"LShift", "natpy_arith_shl"}, {"RShift", "natpy_arith_shr"}};
        if (integer_signedness(native_type).has_value() && !native_cpp.empty()) {
            if (auto it = kArith.find(opkind); it != kArith.end()) {
                return "NatPy::rt::" + it->second + "(" + lhs + ", " + rhs + ")";
            }
        }
        // A Python `int` is int64_t (primitives.md §4.1): `+`/`-`/`*`/`<<` wrap modulo 2**64 like a native
        // integer instead of C++'s undefined signed overflow -- so `(x << k) & mask` keeps CPython's low bits --
        // a shift by 64 or more gives 0 (or -1 for `>>` of a negative), and a negative count raises ValueError.
        if (native_cpp.empty() && is_python_int_operand(lhs_node.type) && is_python_int_operand(rhs_node.type) &&
            !node.annotations.resolved_dunder.has_value()) {
            static const std::map<std::string, std::string> kWrapOp = {
                {"Add", "natpy_iadd"}, {"Sub", "natpy_isub"}, {"Mult", "natpy_imul"}};
            const IntRange l = int_range(lhs_node, known_ints_);
            const IntRange r = int_range(rhs_node, known_ints_);
            // One operand at least is an `int64_t` in C++: a `bool` or a plain literal computes as `int`.
            if (int_range_of(opkind, l, r).has_value() && (is_int64_in_cpp(lhs_node) || is_int64_in_cpp(rhs_node))) {
                return "(" + plain_int_literal(lhs) + " " + binop_symbol(opkind) + " " + plain_int_literal(rhs) + ")";
            }
            if (auto it = kWrapOp.find(opkind); it != kWrapOp.end()) {
                return "NatPy::rt::" + it->second + "(" + plain_int_literal(lhs) + ", " + plain_int_literal(rhs) + ")";
            }
            if (opkind == "LShift" || opkind == "RShift") {
                return "(NatPy::rt::natpy_py_int_shift{static_cast<int64_t>(" + lhs + ")} " +
                       (opkind == "LShift" ? "<<" : ">>") + " " + rhs + ")";
            }
        }
        // A generic body's `+`/`-`/`*` on a type parameter wraps when it is instantiated with integers.
        if ((opkind == "Add" || opkind == "Sub" || opkind == "Mult") && !node.annotations.resolved_dunder.has_value() &&
            ((lhs_node.type.has_value() && lhs_node.type->is_type_param) ||
             (rhs_node.type.has_value() && rhs_node.type->is_type_param))) {
            return "NatPy::rt::" + kArith.at(opkind) + "(" + lhs + ", " + rhs + ")";
        }
        if (typed_.native_numbers && native_cpp.empty() && !node.annotations.resolved_dunder.has_value()) {
            if (std::optional<std::string> t = native_numbers_binop(opkind, node, lhs_node, rhs_node, lhs, rhs)) {
                return *t;
            }
        }
        if (!native_cpp.empty() && opkind != "Add" && opkind != "Sub" && opkind != "Mult") {
            const bool native_float = native_cpp == "float" || native_cpp == "double";
            if (opkind == "Div") return "(static_cast<" + native_cpp + ">(" + lhs + ") / " + rhs + ")";
            if (native_float && opkind == "FloorDiv") {
                return "NatPy::rt::natpy_native_ffloordiv<" + native_cpp + ">(" + lhs + ", " + rhs + ")";
            }
            if (native_float && opkind == "Mod") {
                return "NatPy::rt::natpy_native_fmod<" + native_cpp + ">(" + lhs + ", " + rhs + ")";
            }
            if (opkind == "Pow") {
                if (native_float) {
                    return "std::pow(static_cast<" + native_cpp + ">(" + lhs + "), static_cast<" + native_cpp + ">(" +
                           rhs + "))";
                }
                return "NatPy::rt::natpy_arith_pow(" + lhs + ", " + rhs + ")";
            }
            if (opkind == "FloorDiv") return "NatPy::rt::natpy_arith_floordiv(" + lhs + ", " + rhs + ")";
            if (opkind == "Mod") return "NatPy::rt::natpy_arith_mod(" + lhs + ", " + rhs + ")";
        }

        // Every division form raises ZeroDivisionError on a zero divisor (numeric.h).
        const bool float_result = node.type.has_value() && node.type->category == TypeCategory::Value &&
                                  node.type->id.module.empty() && node.type->id.name == "float";
        if (node.annotations.division_marked) {
            if (node.annotations.is_float_div) {
                const auto python_int = [](const TypedNode& n) {
                    return n.type.has_value() && n.type->id == TypeId{"", "int", {}} && !n.type->is_native_cpp;
                };
                if (python_int(lhs_node) && python_int(rhs_node) &&
                    (lhs_node.kind != TypedNodeKind::Constant || rhs_node.kind != TypedNodeKind::Constant)) {
                    return "NatPy::rt::natpy_truediv(" + lhs + ", " + rhs + ")";
                }
                return "NatPy::rt::natpy_truediv(" + as_double(lhs_node, lhs) + ", " + as_double(rhs_node, rhs) + ")";
            }
            if (float_result) {
                return "NatPy::rt::natpy_ffloordiv(" + as_double(lhs_node, lhs) + ", " + as_double(rhs_node, rhs) + ")";
            }
            return "NatPy::rt::natpy_ifloordiv(" + plain_int_literal(lhs) + ", " + plain_int_literal(rhs) + ")";
        }

        if (opkind == "Pow") return python_number_pow(node, lhs, rhs, &lhs_node, &rhs_node);

        if (opkind == "Mod") {
            // Python's floor-based `%` (the divisor's sign), keeping `a == (a // b) * b + (a % b)`.
            if (float_result) {
                return "NatPy::rt::natpy_fmod(" + as_double(lhs_node, lhs) + ", " + as_double(rhs_node, rhs) + ")";
            }
            return "NatPy::rt::natpy_imod(" + plain_int_literal(lhs) + ", " + plain_int_literal(rhs) + ")";
        }

        const auto is_bool = [](const TypedNode& n) { return is_python_int_operand(n.type) && n.type->id.name == "bool"; };
        if (is_bool(lhs_node) && is_bool(rhs_node) && (opkind == "BitAnd" || opkind == "BitOr" || opkind == "BitXor")) {
            // `bool & bool` is a `bool` in Python and an `int` in C++.
            if (opkind == "BitXor") return "(" + lhs + " != " + rhs + ")";
            return "static_cast<bool>(" + lhs + " " + binop_symbol(opkind) + " " + rhs + ")";
        }

        return "(" + lhs + " " + binop_symbol(opkind) + " " + rhs + ")";
    }

    // `-fnative-numbers` (primitives.md §5): `/`, `//`, `%` and `**` on Python numbers compute as they would on
    // `cython.double` / `cython.longlong` operands -- what `from cython import double as float` gives, while every
    // type stays `float` / `int`. A `float` operand (or result) computes in `double` with IEEE results on a zero
    // divisor or a domain error; two `int` operands keep their `/` (true division, ZeroDivisionError), floor `//`
    // and `%` (ZeroDivisionError), and `**` wraps like `*`. None when the operation is not one of those.
    std::optional<std::string> native_numbers_binop(const std::string& opkind, const TypedNode& node,
                                                    const TypedNode& l, const TypedNode& r, const std::string& lhs,
                                                    const std::string& rhs) const {
        if (opkind != "Div" && opkind != "FloorDiv" && opkind != "Mod" && opkind != "Pow") return std::nullopt;
        const bool lf = is_python_float_operand(l.type);
        const bool rf = is_python_float_operand(r.type);
        const bool li = is_python_int_operand(l.type);
        const bool ri = is_python_int_operand(r.type);
        if (!(lf || li) || !(rf || ri)) return std::nullopt;
        const std::optional<ResolvedType>& result = node.type.has_value() ? node.type : l.type;
        if (lf || rf || is_python_float_operand(result)) {
            if (!(lf || rf) && opkind == "Div") return std::nullopt;  // int / int: true division of two longlongs
            const std::string a = "static_cast<double>(" + lhs + ")";
            const std::string b = "static_cast<double>(" + rhs + ")";
            if (opkind == "Div") return "(" + a + " / " + b + ")";
            if (opkind == "FloorDiv") return "NatPy::rt::natpy_native_ffloordiv<double>(" + a + ", " + b + ")";
            if (opkind == "Mod") return "NatPy::rt::natpy_native_fmod<double>(" + a + ", " + b + ")";
            return "std::pow(" + a + ", " + b + ")";
        }
        if (!is_python_int_operand(result)) return std::nullopt;
        if (opkind == "FloorDiv") return "NatPy::rt::natpy_arith_floordiv(" + lhs + ", " + rhs + ")";
        if (opkind == "Mod") return "NatPy::rt::natpy_arith_mod(" + lhs + ", " + rhs + ")";
        if (opkind == "Pow") return "NatPy::rt::natpy_arith_pow(" + lhs + ", " + rhs + ")";
        return std::nullopt;
    }

    // `lhs ** rhs` on Python numbers (operators-dunders.md §5): an `int`-typed result is exact or raises
    // (numeric.h's natpy_int_pow), a `float` one follows math.pow's error rules (natpy_float_pow).
    std::string python_number_pow(const TypedNode& node, const std::string& lhs, const std::string& rhs,
                                  const TypedNode* lhs_node = nullptr, const TypedNode* rhs_node = nullptr) {
        auto is_plain_int = [](const std::optional<ResolvedType>& t) {
            return t.has_value() && t->category == TypeCategory::Value && !t->nullable && t->id.module.empty() &&
                   t->id.name == "int";
        };
        if (is_plain_int(node.type)) {
            return "NatPy::rt::natpy_int_pow(static_cast<int64_t>(" + lhs + "), static_cast<int64_t>(" + rhs + "))";
        }
        auto operand = [](const TypedNode* n, const std::string& text) {
            return n != nullptr ? as_double(*n, text) : "static_cast<double>(" + text + ")";
        };
        return "NatPy::rt::natpy_float_pow(" + operand(lhs_node, lhs) + ", " + operand(rhs_node, rhs) + ")";
    }

    // True iff `t` is the plain, non-nullable builtin `bool` -- exactly the type
    // checker.cpp's boolop_value_result_type leaves on the old bool-typed codegen path
    // below (see that function's own comment): every other BoolOp result type (a real
    // class/value type, or a nullable bool/int/float) takes emit_boolop_value instead.
    bool boolop_type_is_plain_bool(const std::optional<ResolvedType>& t) {
        return t.has_value() && t->category == TypeCategory::Value && t->id.module.empty() &&
               t->id.name == "bool" && !t->nullable;
    }

    // `x or fail()`, with `fail` a function that never returns.
    static bool is_or_never(const TypedNode& node) {
        const AstNode* op = node.ast != nullptr ? node.ast->child("op") : nullptr;
        return op != nullptr && op->kind() == "Or" && node.children.size() == 2 &&
               node.children[1].annotations.never_returns && node.children[0].type.has_value();
    }

    std::string emit_boolop(const TypedNode& node) {
        if (node.ast == nullptr || node.children.empty()) return "true";
        if (is_or_never(node)) {
            const std::string value = fresh_temp_name("__or");
            own_prelude_->add("auto " + value + " = " + emit_stored_value_expr(node.children[0]) + ";",
                              !released_quietly(node.children[0].type));
            own_prelude_->add("if (!" + truthy_expr(value, node.children[0].type) + ") " + emit_expr(node.children[1]) + ";");
            return node.children[0].type->nullable ? "NatPy::rt::natpy_unwrap(" + value + ")" : value;
        }
        if (node.children.size() >= 2 && node.type.has_value() && !boolop_type_is_plain_bool(node.type)) {
            return emit_boolop_value(node);
        }
        const AstNode* op = node.ast->child("op");
        bool is_or = op != nullptr && op->kind() == "Or";
        std::string sym = is_or ? " || " : " && ";

        std::string out = "(";
        for (size_t i = 0; i < node.children.size(); ++i) {
            if (i != 0) out += sym;
            // Reached only when checker.cpp's boolop_value_result_type left this chain on
            // plain `bool` (a genuinely heterogeneous chain, or one already made only of
            // non-nullable-`bool` operands -- see that function's comment): the value-
            // preserving codegen above (emit_boolop_value) handles every other BoolOp
            // result type. Each operand must still be routed through the same truthy check
            // emit_condition uses -- plain emit_expr on a str/list/dict/set/frozenset/user-
            // class operand would silently fall back to a bare non-null Ref test instead of
            // that type's own length/`__bool__`-based truthiness.
            // NOT emit_condition itself: its strip_one_paren_if_full is only
            // safe for a construct's sole, mandatory single pair of syntax
            // parens (`if (...)`/`while (...)`) -- here the operand sits
            // inside a larger `&&`/`||`-joined expression, where peeling its
            // self-wrap could unmask a lower-precedence op (e.g. a ternary)
            // and change what the surrounding `&&`/`||` actually binds to.
            const TypedNode& operand = node.children[i];
            const bool none = operand.type.has_value() && operand.type->is_none_marker;
            if (none) discarded_value_node_ = &operand;
            out += truthy_expr(emit_expr(operand), operand.type);
            if (none) discarded_value_node_ = nullptr;
        }
        out += ")";
        return out;
    }

    // Real Python `bool()`/`if`-style truthiness of one already-bound BoolOp operand
    // (`local`, an `auto&&` temporary emit_boolop_value bound it to), used only to decide
    // *which* operand's value a short-circuiting `or`/`and` selects -- unlike
    // condition_type_is_user_class/condition_type_is_truthy_builtin_str (reused below for
    // the Reference-category case), this must also get a *nullable Value-category* operand
    // right: `int | None`/`float | None`/`bool | None` are `std::optional<...>`, whose own
    // `explicit operator bool()` tests presence, not the wrapped value's own truthiness (a
    // present-but-zero `std::optional<int64_t>` would otherwise read as truthy), and a
    // nullable `@value_type` dataclass needs its `None`-ness checked before natpy_truthy can
    // even be called on the unwrapped value (natpy_truthy has no `std::optional<T>` overload
    // at all -- dunder_concepts.h only overloads `Ref<T>`/`NullableRef<T>`/by-value `T`).
    std::string boolop_operand_truthy(const std::string& local, const TypedNode& operand) {
        return truthy_expr(local, operand.type);
    }

    // Python truthiness of `text`, an already-rendered expression of static type `type`, as a C++
    // bool -- `bool(x)`'s own rule (dunder-methods.md §3), not C++'s: a nullable value type is
    // falsy both when it is None and when the value it holds is falsy (a present-but-zero
    // `std::optional<int64_t>` would otherwise read as truthy through optional's own
    // `explicit operator bool()`), a compiled class dispatches to its `__bool__`, and a builtin
    // container/str consults its own length. Returns `text` unchanged when C++'s own contextual
    // conversion already matches Python's answer (a plain numeric/bool, a non-nullable handle).
    // `value` once `text`, a None-typed expression, ran, where it is a call rather than the literal or a name.
    static std::string after_running(std::string text, const std::string& value) {
        static const std::string kNone = void_result_value("").substr(1);
        if (text.find('(') == std::string::npos) return value;
        if (text.starts_with("(") && text.ends_with(kNone)) text = text.substr(1, text.size() - 1 - kNone.size());
        return "((void)" + text + ", " + value + ")";
    }

    // `text;`, the expression `node` run for its effects.
    void emit_discarded(std::ostream& out, const TypedNode& node, int indent) {
        if (is_pure_literal_expression(node) || emit_ternary_statement(out, node, indent) || emit_chain_statement(out, node, indent)) return;
        discarded_value_node_ = &node;
        const std::string text = emit_expr(node);
        discarded_value_node_ = nullptr;
        if (!text.empty()) out << ind(indent) << text << ";\n";
    }

    // `f(x) if c else None` as a statement.
    bool emit_ternary_statement(std::ostream& out, const TypedNode& node, int indent) {
        if (node.kind != TypedNodeKind::IfExp || node.children.size() < 3) return false;
        out << ind(indent) << "if (" << emit_condition(node.children[0]) << ") {\n";
        push_scope();
        emit_discarded(out, node.children[1], indent + 1);
        pop_scope();
        if (!is_pure_literal_expression(node.children[2])) {
            out << ind(indent) << "} else {\n";
            push_scope();
            emit_discarded(out, node.children[2], indent + 1);
            pop_scope();
        }
        out << ind(indent) << "}\n";
        return true;
    }

    // `verbose and log(x)` as a statement: the last operand runs where the others let it.
    bool emit_chain_statement(std::ostream& out, const TypedNode& chain, int indent) {
        if (chain.kind != TypedNodeKind::BoolOp || chain.children.size() < 2 || is_or_never(chain)) return false;
        const AstNode* op = chain.ast->child("op");
        const bool is_or = op != nullptr && op->kind() == "Or";
        std::string test;
        for (size_t i = 0; i + 1 < chain.children.size(); ++i) {
            const std::string truthy = truthy_expr(emit_expr(chain.children[i]), chain.children[i].type);
            test += (i == 0 ? "" : " && ") + (is_or ? "!(" + truthy + ")" : chain.children.size() == 2 ? truthy : "(" + truthy + ")");
        }
        const TypedNode& last = chain.children.back();
        out << ind(indent) << "if (" << test << ") {\n";
        emit_discarded(out, last, indent + 1);
        out << ind(indent) << "}\n";
        return true;
    }

    // Whether every object of class `id` is true, so that a truth test is the handle's own non-null test.
    bool always_true_class(const TypeId& id) const {
        const ClassInterface* ci = find_class_interface(id, ctx_);
        if (ci == nullptr || !ci->emit_cpp.empty() || find_method_recursive(*ci, "__bool__", ctx_) != nullptr ||
            find_method_recursive(*ci, "__len__", ctx_) != nullptr) {
            return false;
        }
        return !natpy::sema::truth_is_dynamic(*ci, [this](const TypeId& c) { return find_class_interface(c, ctx_); });
    }

    std::string truthy_expr(const std::string& text, const std::optional<ResolvedType>& type) {
        if (!type.has_value()) return text;
        // A bare `self` is the raw `this` of a reference class.
        const std::string local = text == "this" ? "NatPy::rt::natpy_self_ref(this)" : text;
        const ResolvedType& t = *type;
        // A type parameter may stand for a primitive, a value struct or a handle: Python truthiness
        // for each is natpy_truthy's overload set, never the handle's non-null test.
        if (t.is_type_param) return "NatPy::rt::natpy_truthy(" + local + ")";
        if (t.is_none_marker) return after_running(text, "false");
        // A cython.* native C++ scalar/pointer (bint, int8_t, size_t, a raw pointer, ...) has no
        // __bool__ and isn't std::optional-wrapped -- it's a plain C++ primitive whose own
        // contextual bool conversion already matches Python's answer (mirrors is_native_cpp's use
        // elsewhere in this file); routing it through natpy_truthy (whose overload set only knows
        // Ref<T>/NullableRef<T>/NatpyValueStruct) doesn't even compile for e.g. a bare `bool`.
        if (is_native_cpp(t)) return local;
        if (t.category == TypeCategory::Value) {
            bool numeric = t.id.module.empty() && (t.id.name == "int" || t.id.name == "float" || t.id.name == "bool");
            return numeric && !t.nullable ? local : ("NatPy::rt::natpy_truthy(" + local + ")");
        }
        const bool is_object = t.id.module.empty() && t.id.name == "object" && !t.is_generator;
        if (t.category == TypeCategory::Reference && !is_object && always_true_class(t.id)) return local;
        if (is_object || condition_type_is_user_class(type) || condition_type_is_truthy_builtin_str(type)) {
            return "NatPy::rt::natpy_truthy(" + local + ")";
        }
        return local;
    }

    // `local`, a bound and tested operand of an `and`/`or`, as the chain's own type (its TypedAnnotations::join).
    std::string boolop_coerce_operand(const std::string& local, const TypedNode& operand,
                                       const ResolvedType& result_type) {
        // A `None` operand is the result storage's own empty value (std::optional has no constructor from nullptr).
        if (operand.type.has_value() && operand.type->is_none_marker) {
            const std::string none = cpp_storage_type(result_type, own_.dotted_name, &ctx_) + "()";
            return after_running(local, none);
        }
        return joined(operand, local);
    }

    // `text`, the emitted branch or operand `value`, as the type of the conditional it belongs to.
    std::string joined(const TypedNode& value, std::string text) {
        if (!value.annotations.join.has_value() || !value.type.has_value()) return text;
        return apply_steps(value.annotations.join->conversions, &value,
                           natpy::sema::type_after(value.annotations.conversions, *value.type), std::move(text), is_place(value));
    }

    // Whether the C++ type `operand` is emitted with is exactly `type`'s, so that it can be an arm of a conditional
    // expression as it is.
    bool stands_as(const TypedNode& operand, const ResolvedType& type) {
        if (!operand.type.has_value() || operand.type->is_none_marker || operand.type->is_type_param ||
            is_native_cpp(*operand.type) || operand.type->nullable || type.nullable || operand.type->id != type.id ||
            !operand.annotations.conversions.empty() ||
            (operand.annotations.join.has_value() && !operand.annotations.join->conversions.empty())) {
            return false;
        }
        if (operand.kind != TypedNodeKind::Name) {
            return operand.kind == TypedNodeKind::Constant || type.category == TypeCategory::Value;
        }
        const std::string name = operand.ast != nullptr ? operand.ast->string_field("id").value_or("") : "";
        return is_plain_leaf(operand) && !is_bare_self_or_cls_name(operand) && !is_borrowed(name) &&
               !deferred_storage(name).has_value();
    }

    // Value-preserving `or`/`and`: real Python `a or b` / `a and b` return whichever
    // *operand* decided the result (checker.cpp's boolop_value_result_type), not a
    // synthetic `bool` -- reached whenever that function found a real common result type.
    // `or` returns the first operand that tests truthy, `and` the first that tests falsy, and either the last one when no
    // earlier one decided: nested conditional expressions, over a local for each operand read twice.
    std::string emit_boolop_value(const TypedNode& node) {
        if (node.ast == nullptr || node.children.size() < 2 || !node.type.has_value()) return emit_boolop(node);
        const AstNode* op = node.ast->child("op");
        bool is_or = op != nullptr && op->kind() == "Or";
        const ResolvedType& result_type = *node.type;
        const TypedNode& first = node.children[0];
        const TypedNode& last = node.children.back();
        if (node.children.size() == 2 && first.kind == TypedNodeKind::Name && is_plain_leaf(first) &&
            stands_as(first, result_type) && stands_as(last, result_type)) {
            // A name costs nothing to read twice: a conditional over the operands themselves.
            const std::string name = emit_expr(first);
            const std::string rest = emit_expr(last);
            const std::string truthy = boolop_operand_truthy(name, first);
            return "(" + truthy + " ? " + (is_or ? name + " : " + rest : rest + " : " + name) + ")";
        }
        const std::string storage_type = cpp_storage_type(result_type, own_.dotted_name, &ctx_);
        // An operand as the chain's own type, which both arms of a conditional must have.
        auto arm = [&](const std::string& text, const TypedNode& operand) {
            const std::string coerced = boolop_coerce_operand(text, operand, result_type);
            return stands_as(operand, result_type) || coerced.starts_with(storage_type + "(") ? coerced
                                                                                              : storage_type + "(" + coerced + ")";
        };
        // The first operand is always evaluated; the others only while no earlier one decided, each inside the arm that
        // reaches it.
        std::string open;
        std::string close;
        for (size_t i = 0; i + 1 < node.children.size(); ++i) {
            const TypedNode& operand = node.children[i];
            const std::string text = emit_stored_value_expr(operand);
            std::string local = text;
            if (!(operand.kind == TypedNodeKind::Name && is_plain_leaf(operand))) {
                local = fresh_temp_name("__operand");
                const std::string decl = hoist_decl(operand) + local + " = " + text + ";";
                if (i == 0) {
                    own_prelude_->add(decl, !released_quietly(operand.type));
                } else {
                    open += "[&]() -> " + storage_type + " { " + decl + " return ";
                    close = "; }()" + close;
                }
            }
            const std::string truthy = boolop_operand_truthy(local, operand);
            open += "(" + truthy + " ? ";
            if (is_or) {
                open += arm(local, operand) + " : ";
                close = ")" + close;
            } else {
                close = " : " + arm(local, operand) + ")" + close;
            }
        }
        return open + arm(emit_stored_value_expr(last), last) + close;
    }

    // A `cython` native function call (TypedAnnotations::cython_native_call): node.children are
    // its typed value arguments only.
    std::string emit_cython_native_call(const TypedNode& node) {
        const std::string& fn = *node.annotations.cython_native_call;
        auto render_args = [&]() {
            std::string out;
            for (size_t i = 0; i < node.children.size(); ++i) {
                if (i != 0) out += ", ";
                out += emit_expr(node.children[i]);
            }
            return out;
        };
        if (fn == "cast") {
            // cython.cast(T, x) -> static_cast<T>(x); an integer <-> `cython.pointer[T]` or a pointer <->
            // pointer cast goes through reinterpret_cast, the only C++ cast that converts them
            // (primitives.md §4.1).
            std::string target_t = node.type.has_value() ? cpp_storage_type(*node.type, own_.dotted_name, &ctx_) : "int";
            auto is_pointer = [](const std::optional<ResolvedType>& t) {
                return t.has_value() && t->id.module == "cython" && t->id.name == "pointer";
            };
            const std::optional<ResolvedType> source = node.children.empty() ? std::nullopt : node.children[0].type;
            const bool to_pointer = is_pointer(node.type);
            const bool from_pointer = is_pointer(source);
            if (to_pointer && from_pointer) return "reinterpret_cast<" + target_t + ">(" + render_args() + ")";
            if (to_pointer && integer_signedness(source).has_value()) {
                return "reinterpret_cast<" + target_t + ">(static_cast<std::uintptr_t>(" + render_args() + "))";
            }
            if (from_pointer && integer_signedness(node.type).has_value()) {
                return "static_cast<" + target_t + ">(reinterpret_cast<std::uintptr_t>(" + render_args() + "))";
            }
            return "static_cast<" + target_t + ">(" + render_args() + ")";
        }
        if (fn == "sizeof" || fn == "offsetof") {
            // cython.sizeof(t) -> sizeof(<t's type>), not the call's own `cython.size_t` result type.
            std::string target_t = "int";
            if (node.annotations.cython_type_arg.has_value()) {
                target_t = cpp_storage_type(*node.annotations.cython_type_arg, own_.dotted_name, &ctx_);
            } else if (!node.children.empty() && node.children[0].type.has_value()) {
                target_t = cpp_storage_type(*node.children[0].type, own_.dotted_name, &ctx_);
            }
            if (fn == "sizeof") return "sizeof(" + target_t + ")";
            // Through an alias: a template-id's `,` would split the macro's arguments.
            std::string field = node.annotations.cython_offsetof_field.value_or("");
            return "[]() { using __natpy_offsetof_t = " + target_t +
                   "; return static_cast<size_t>(offsetof(__natpy_offsetof_t, " + cpp_safe_identifier(field) +
                   ")); }()";
        }
        // NATPY_BUILTIN_EXPECT (natpy_rt/natpy.h): a portable macro wrapping __builtin_expect -- MSVC's
        // cl.exe has no such builtin, so the compiler-specific choice lives once in the runtime header.
        // `__builtin_expect` yields a `long`; the hint's own type is `bool`.
        if (fn == "likely") return "static_cast<bool>(NATPY_BUILTIN_EXPECT(" + render_args() + ", 1))";
        if (fn == "unlikely") return "static_cast<bool>(NATPY_BUILTIN_EXPECT(" + render_args() + ", 0))";
        // cython.address(v) -> &v
        return "(&(" + render_args() + "))";
    }

    std::string emit_unaryop(const TypedNode& node) {
        if (node.children.empty() || node.ast == nullptr) return "0";
        // A negated numeric literal adopted by a native scalar (primitives.md §2.1): cast as one value,
        // so a signed minimum such as `-128` never passes through an out-of-range magnitude.
        if (node.annotations.literal_native_type.has_value() && node.children[0].ast != nullptr) {
            const AstValue* v = node.children[0].ast->get("value");
            const AstNode* op = node.ast->child("op");
            const std::string cpp = native_scalar_cpp_type(node.annotations.literal_native_type);
            if (v != nullptr && (v->is_int() || v->is_double()) && op != nullptr && !cpp.empty()) {
                const bool neg = op->kind() == "USub";
                if (!v->big_int_digits().empty() && neg && cpp != "float" && cpp != "double") {
                    return "static_cast<" + cpp + ">(INT64_MIN)";
                }
                if (v->is_int() && cpp != "float" && cpp != "double") {
                    return "static_cast<" + cpp + ">(" + (neg ? "-" : "") + render_int_literal(v->as_int()) + ")";
                }
                return std::string(neg ? "(-" : "(") + render_native_numeric_literal(*v, cpp) + ")";
            }
        }
        std::string operand = emit_stored_value_expr(node.children[0]);
        const AstNode* op = node.ast->child("op");
        std::string opkind = op != nullptr ? op->kind() : "";
        if (opkind == "Not") {
            // Python truthiness of the operand (truthy_expr), never the C++ handle's or
            // optional's bare presence test: `not ""`, `not Optional(0)` and a falsy `__bool__`
            // all negate to `true`.
            return "(!" + truthy_expr(operand, node.children[0].type) + ")";
        }
        if (opkind == "USub" && ((integer_signedness(node.type) == std::optional<bool>(true) &&
                                  !native_scalar_cpp_type(node.type).empty()) ||
                                 (node.children[0].type.has_value() && node.children[0].type->is_type_param))) {
            return "NatPy::rt::natpy_arith_neg(" + operand + ")";
        }
        // `-x` of the one int64_t without a negation, -2**63, wraps to itself rather than being undefined.
        if (opkind == "USub" && is_python_int_operand(node.children[0].type) &&
            !(node.children[0].type.has_value() && node.children[0].type->id.name == "bool")) {
            const AstNode* literal = node.children[0].ast;
            const AstValue* v = literal != nullptr && literal->kind() == "Constant" ? literal->get("value") : nullptr;
            if (v != nullptr && v->big_int_digits() == "9223372036854775808") {
                return "(-INT64_C(9223372036854775807) - 1)";  // the literal alone does not fit
            }
            const std::string plain = plain_int_literal(operand);
            if (plain != operand && plain[0] != '-') return render_int_literal(-std::stoll(plain));
            if (int_range(node.children[0], known_ints_).lo != std::numeric_limits<int64_t>::min()) return "(-" + operand + ")";
            return "NatPy::rt::natpy_ineg(" + operand + ")";
        }
        if (opkind == "USub") return "(-" + operand + ")";
        if (opkind == "UAdd") return "(+" + operand + ")";
        if (opkind == "Invert") return "(~" + operand + ")";
        return operand;
    }

    // Emits ONE pairwise comparison (`lhs_node OP rhs_node`, already-rendered
    // text `lhs`/`rhs`, converted for this pair) by the operands' own types
    // (ComparePair::Rule::Operands): Is/IsNot's nullability special-casing,
    // In/NotIn's per-container dispatch, the string-literal-view optimization.
    // `c in ("+", "-")`, with a needle and literals of one type (`int`, `str`): the equality tests it stands for, with
    // no tuple and no `str` built. The literals have no order to keep.
    std::optional<std::string> emit_literal_membership(const std::string& opkind, const std::string& needle,
                                                       const TypedNode& lhs_node, const TypedNode& rhs_node) {
        if ((rhs_node.kind != TypedNodeKind::TupleExpr && rhs_node.kind != TypedNodeKind::ListExpr &&
             rhs_node.kind != TypedNodeKind::SetExpr) ||
            rhs_node.children.empty() || !lhs_node.type.has_value() || lhs_node.type->nullable || needle == "this") {
            return std::nullopt;
        }
        const ResolvedType& t = *lhs_node.type;
        const bool text = is_builtins_module(t.id.module) && t.id.name == "str";
        const bool number = t.category == TypeCategory::Value && t.id.module.empty() && t.id.name == "int";
        if (!text && !number) return std::nullopt;
        const bool read_again = is_plain_leaf(lhs_node);
        std::string tests;
        for (const TypedNode& c : rhs_node.children) {
            const AstValue* v = c.kind == TypedNodeKind::Constant && c.ast != nullptr ? c.ast->get("value") : nullptr;
            if (v == nullptr || v->is_bool() || c.annotations.literal_native_type.has_value()) return std::nullopt;
            std::optional<std::string> literal;
            if (text) {
                literal = str_literal_view_text(c);
            } else if (v->is_int() && v->big_int_digits().empty()) {
                literal = render_int_literal(v->as_int());
            }
            if (!literal.has_value() || !c.type.has_value() || c.type->id.name != t.id.name) return std::nullopt;
            tests += read_again ? (tests.empty() ? "" : " || ") + needle + " == " + *literal : ", " + *literal;
        }
        const std::string test = read_again ? "(" + tests + ")" : "NatPy::rt::natpy_is_one_of(" + needle + tests + ")";
        return opkind == "In" ? test : "!" + test;
    }

    // emit_compare_pair is re-entered for a membership test whose needle it hoisted.
    std::string emit_compare_pair(const TypedNode& node, const std::string& opkind, const std::string& lhs,
                                    const TypedNode& lhs_node, const std::string& rhs, const TypedNode& rhs_node) {
        if (opkind == "Is" || opkind == "IsNot") {
            bool left_none = lhs_node.ast != nullptr && is_none_literal(*lhs_node.ast);
            bool right_none = rhs_node.ast != nullptr && is_none_literal(*rhs_node.ast);
            if (left_none || right_none) {
                const TypedNode& operand_node = left_none ? rhs_node : lhs_node;
                // A narrowed operand (nullability.md §4) is tested on the storage it reads, not
                // through its narrowing conversion: the test must still observe None there.
                const bool operand_narrowed = operand_node.annotations.narrowed_from.has_value();
                std::string operand_text = operand_narrowed ? emit_storage_read(operand_node) : (left_none ? rhs : lhs);
                const std::optional<ResolvedType>& operand_type =
                    operand_narrowed ? operand_node.annotations.narrowed_from : operand_node.type;
                // If the operand is non-nullable, `Is None` is always false and
                // `Is Not None` is always true (the narrowed shadow's type has
                // no .is_none()/.has_value() member). Check nullable before
                // emitting the runtime test.
                // An opaque type parameter's storage (`T` or `Nullable<T>`)
                // only resolves at instantiation, and even a *non*-nullable
                // `T` can substitute to a nullable type (`Box[int | None]`),
                // so neither the constant fold below nor a fixed
                // `.has_value()`/`.is_none()` spelling is available: route
                // through `NatPy::rt::is_none`, whose non-nullable overload
                // folds to `false` for the instantiations where it should.
                if (operand_type.has_value() && operand_type->is_type_param) {
                    std::string check = "NatPy::rt::natpy_is_none(" + operand_text + ")";
                    return opkind == "IsNot" ? ("!" + check) : check;
                }
                bool operand_is_nullable = false;
                if (operand_type.has_value()) {
                    operand_is_nullable = operand_type->nullable;
                    if (!operand_is_nullable) {
                        // Only the outermost storage says whether the value itself may be None: `list[str | None]`
                        // is a `Ref` whose type argument is nullable.
                        std::string cpp_stor = cpp_storage_type(*operand_type, own_.dotted_name, &ctx_);
                        operand_is_nullable = cpp_stor.rfind("NatPy::rt::NullableRef<", 0) == 0 ||
                                              cpp_stor.rfind("std::optional<", 0) == 0;
                    }
                }
                // A `-> None` call's value is None. The operand is still evaluated for its side effects
                // unless it is a plain name/constant.
                // `builtins._NoneType` is `None` as a type argument's value (generics.md §7a).
                const bool operand_is_none_value =
                    operand_type.has_value() &&
                    (operand_type->is_none_marker ||
                     (operand_type->id.module == "builtins" && operand_type->id.name == "_NoneType"));
                if (operand_is_none_value || !operand_is_nullable) {
                    bool answer = (opkind == "IsNot") != operand_is_none_value;
                    std::string folded = answer ? "true" : "false";
                    bool pure = operand_node.kind == TypedNodeKind::Name || operand_node.kind == TypedNodeKind::Constant;
                    return pure ? folded : operand_is_none_value ? after_running(operand_text, folded) : "((void)(" + operand_text + "), " + folded + ")";
                }
                bool is_optional_value = is_optional_storage(*operand_type);
                // `.` binds tighter than unary `!` in C++, so `!x.is_none()`
                // already parses as `!(x.is_none())` with no parens needed --
                // build the check each opkind actually wants directly
                // instead of always computing "not none" and negating it
                // again for the plain `is None` case.
                if (is_optional_value) {
                    std::string has_value_check = operand_text + ".has_value()";
                    return opkind == "IsNot" ? has_value_check : ("!" + has_value_check);
                }
                if (is_borrowed_name(operand_node)) {
                    return "(" + operand_text + (opkind == "IsNot" ? " != " : " == ") + "nullptr)";
                }
                std::string is_none_check = operand_text + ".is_none()";
                return opkind == "IsNot" ? ("!" + is_none_check) : is_none_check;
            }
            // `b is True` / `flag is other_flag`: `True`/`False` are
            // singletons in CPython, so identity and equality coincide for a
            // bool -- and a flat `bool` has no pointer to compare anyway.
            // (checker.cpp rejects `is` on int/float, where CPython's own
            // answer is an interning artifact.)
            auto is_bool_operand = [](const TypedNode& n) {
                return n.type.has_value() && n.type->category == TypeCategory::Value && !n.type->nullable &&
                       n.type->id.module.empty() && n.type->id.name == "bool";
            };
            const auto holds_object = [](const TypedNode& n) {
                return n.type.has_value() && n.type->id.module.empty() && n.type->id.name == "object" && !n.type->is_generator;
            };
            if (holds_object(lhs_node) && is_bool_operand(rhs_node)) {
                return (opkind == "Is" ? "" : "!") + ("NatPy::rt::natpy_is_bool(" + lhs) + ", " + rhs + ")";
            }
            if (is_bool_operand(lhs_node) && holds_object(rhs_node)) {
                return (opkind == "Is" ? "" : "!") + ("NatPy::rt::natpy_is_bool(" + rhs) + ", " + lhs + ")";
            }
            if (is_bool_operand(lhs_node) || is_bool_operand(rhs_node)) {
                return "(" + lhs + " " + (opkind == "Is" ? "==" : "!=") + " " + rhs + ")";
            }
            // An enum member is a singleton in CPython, so `kind is Color.RED` is member equality; an `Enum`
            // value is a value-type struct here (value-vs-reference.md §7) with no handle to compare -- and a
            // nullable one is a `std::optional`, whose `==` also answers `None is None` and `None is Color.RED`.
            auto is_enum_operand = [&](const TypedNode& n) {
                if (!n.type.has_value() || n.type->category != TypeCategory::Value) return false;
                const ClassInterface* ci = find_class_interface(n.type->id, ctx_);
                return ci != nullptr && ci->enum_kind != EnumKind::None;
            };
            if (is_enum_operand(lhs_node) || is_enum_operand(rhs_node)) {
                return "(" + lhs + " " + (opkind == "Is" ? "==" : "!=") + " " + rhs + ")";
            }
            // A bare `self`/`cls` operand is already the raw `this` pointer
            // (emit_name's fallback via resolved_name), not a `NatPy::rt::Ref<T>`
            // handle -- it has no `.operator->()` member, so comparing pointer
            // identity against it must use the bare pointer directly instead
            // of unconditionally unwrapping both sides.
            std::string lhs_ptr = identity_pointer(lhs_node, lhs);
            std::string rhs_ptr = identity_pointer(rhs_node, rhs);
            // Unwrap through the variance-view transparency hook (generic-variance.md §6,
            // "Transparency"): a synthesized `G__variance_view` is a distinct heap allocation
            // from the object it wraps, so a bare pointer compare would see two views over the
            // same underlying object as non-identical. `natpy_view_target_or_null` (object.h)
            // recovers the real object on either side; null-safe, since a nullable operand with
            // no literal `None` on the other side to catch it above (`x is y` for two `T | None`
            // locals) can genuinely reach here with a null raw pointer.
            return "(NatPy::rt::natpy_view_target_or_null(" + lhs_ptr + ") " + (opkind == "Is" ? "==" : "!=") +
                   " NatPy::rt::natpy_view_target_or_null(" + rhs_ptr + "))";
        }
        if ((opkind == "In" || opkind == "NotIn") && rhs_node.type.has_value() && rhs_node.type->id.name == "type" &&
            rhs_node.type->id.args.size() == 1) {  // an enum's own member (checker.cpp)
            const std::string answer = opkind == "In" ? "true" : "false";
            return is_side_effect_free_leaf(lhs_node) ? answer : "((void)(" + lhs + "), " + answer + ")";
        }
        if (opkind == "In" || opkind == "NotIn") {
            if (std::optional<std::string> test = emit_literal_membership(opkind, lhs, lhs_node, rhs_node)) return *test;
        }
        if (opkind == "In" || opkind == "NotIn") {
            // Membership testing lowers differently per container kind
            // (operators-dunders.md §5b), and the left operand may be of any
            // static type (CPython's `__contains__(self, key: object)`): the
            // runtime helpers (collections.h's natpy_lookup_key/natpy_py_eq)
            // match by Python `==`, never by a value-changing C++ conversion.
            //   set/frozenset/dict -> hashed `natpy_contains`
            //   list/tuple[T, ...] -> linear scan (natpy_seq_contains)
            //   str                -> substring search
            //   range              -> O(1) arithmetic on an integral key
            //   tuple[...] literal -> unrolled `==` chain
            // `x not in s` is the boolean negation of the corresponding
            // `x in s` lowering in every case.
            const std::optional<ResolvedType>& container_t = rhs_node.type;
            auto negate = [&](const std::string& check) { return opkind == "In" ? check : ("!(" + check + ")"); };
            // A bare `self`/`cls` operand (emit_name's raw `this` fallback, same rationale as
            // Is/IsNot above) has no `Ref<object>`-shaped handle of its own -- the generic
            // `__contains__` dispatch below calls a real (non-template) method whose declared
            // parameter is a `Ref<...>`, which has no implicit conversion from a bare pointer
            // (its constructor is `explicit`), so that call needs the adopted-pointer form.
            // The templated runtime helpers (natpy_contains/natpy_seq_contains/natpy_py_eq)
            // accept a bare pointer directly (natpy_is_handle_v/natpy_as_object already handle
            // it), but using the same adopted form everywhere keeps this block uniform.
            std::string lhs_ref = lhs == "this" ? "NatPy::rt::natpy_self_ref(this)" : lhs;
            // `range` is checked ahead of (and outside) the builtins-name chain below: it lives
            // in the (implicitly imported) `builtins` module, not the calling module, so its
            // TypeId::module is never empty the way every other case in this if-chain's is (all
            // compiler-native container types with no module of their own). It is a @value_type
            // struct (category Value), so its `contains` is called with `.`, not `->`. Its own
            // `.contains(lhs)` takes a primitive int by value, never `self`, so it keeps `lhs`
            // rather than `lhs_ref`.
            if (container_t.has_value() && container_t->category == TypeCategory::Value &&
                container_t->id.name == "range") {
                return negate("NatPy::rt::natpy_int_container_contains(" + rhs + ", " + lhs + ")");
            }
            // A fixed `tuple[...]` (checker.cpp's check_compare_pair allows it explicitly, without
            // requiring a __contains__): natpy_tuple_contains compares the needle against every
            // slot with `==` -- a slot whose own type has no direct comparison with the needle's
            // compares through `object`, where differently-typed values are simply unequal, like
            // CPython's `2 in (1, "a")`, and it already handles a `None` slot/needle correctly
            // (tuple.h's natpy_tuple_slot_equals). A literal `(a, b)` is built and tested like any
            // other tuple value: CPython evaluates every element before comparing any of them.
            // `lhs_ref` (not `lhs`) for the same reason as the `dict`/`set`/generic branches below:
            // a bare `self`/`cls` needle has no `Ref<...>`-shaped handle of its own.
            if (container_t.has_value() && container_t->id.module.empty() && container_t->id.name == "tuple" &&
                !container_t->is_generator) {
                const std::string check = "NatPy::rt::natpy_tuple_contains(" + rhs + ", " + lhs_ref + ")";
                return opkind == "In" ? check : ("!" + check);
            }
            // `list`/`tuple[T, ...]` are real stdlib classes (module
            // "builtins") exposing public `begin()`/`end()` members (their
            // class-body `__emit_cpp__` blocks) -- scanned by the runtime
            // helper, which evaluates the container once.
            if (container_t.has_value() && is_builtins_module(container_t->id.module) &&
                (container_t->id.name == "list" || container_t->id.name == "_VarTuple")) {
                return negate("NatPy::rt::natpy_seq_contains(" + rhs + ", " + lhs_ref + ")");
            }
            // `dict`/`OrderedDict`/`set`/`frozenset`/`str` are real stdlib
            // classes (module "builtins") -- `->natpy_contains(...)` (a public
            // class-body `__emit_cpp__` method template, natpy_stdlib/builtins.py).
            if (container_t.has_value() && is_builtins_module(container_t->id.module) &&
                (container_t->id.name == "dict" || container_t->id.name == "_OrderedDict" ||
                 container_t->id.name == "set" || container_t->id.name == "frozenset" ||
                 container_t->id.name == "_BaseSet" || container_t->id.name == "str")) {
                return negate(rhs + "->natpy_contains(" + lhs_ref + ")");
            }
            // Generic fallback (dunder-methods.md §7): anything else --
            // an Iterable[T]/Container[T]-typed reference, or a
            // user-defined class implementing one of those -- has no raw
            // fast-path method; only its real (dunder-mapped, but kept
            // unrenamed, same as __len__ above) `__contains__` exists.
            // checker.cpp's type_of_compare has already required the RHS
            // class to declare __contains__ for this to type-check at all
            // (and marked the left operand for boxing against its
            // parameter), so this is a direct, unconditional dispatch. Unlike the templated
            // helpers above, `__contains__` is a real method whose declared parameter is a
            // `Ref<...>` with no implicit conversion from a bare pointer, so this needs
            // `lhs_ref` rather than `lhs`.
            if (container_t.has_value()) {
                bool container_is_value = container_t->category == TypeCategory::Value;
                std::string needle = copy_unstable_dunder_arg(lhs_ref, lhs_node, node, container_t, "__contains__", 0);
                return negate(rhs + (container_is_value ? "." : "->") + "__contains__(" + needle + ")");
            }
            return opkind == "In" ? "false" : "true";
        }
        // Slots compare by identity first, as a list's elements do; std::tuple's own `==` is that where no slot can tell.
        if ((opkind == "Eq" || opkind == "NotEq") && lhs_node.type.has_value() && rhs_node.type.has_value() &&
            is_fixed_tuple(*lhs_node.type) && lhs_node.type->id == rhs_node.type->id &&
            !lhs_node.type->nullable && !lhs_node.type->is_generator && !rhs_node.type->is_generator &&
            lhs_node.annotations.conversions.empty() && rhs_node.annotations.conversions.empty()) {
            const auto tells = [](const TypeId& slot) {
                return slot.is_type_param || !(slot.module.empty() && slot.args.empty() && slot.name != "object") &&
                                                 !(slot.module == "builtins" && slot.name == "str");
            };
            const std::vector<TypeId>& slots = lhs_node.type->id.args;
            if (std::any_of(slots.begin(), slots.end(), tells)) {
                return std::string(opkind == "Eq" ? "" : "!") + "NatPy::rt::PythonEquator{}(" + lhs + ", " + rhs + ")";
            }
        }
        // Integers of different signedness compare by value, as Python's do (primitives.md §2.6):
        // C++'s usual conversions would turn `-1 < 1u` into a comparison of two unsigned values.
        {
            std::optional<bool> ls = integer_signedness(lhs_node.type);
            std::optional<bool> rs = integer_signedness(rhs_node.type);
            if (ls.has_value() && rs.has_value() && *ls != *rs) {
                static const std::map<std::string, std::string> safe = {
                    {"Eq", "natpy_int_eq"}, {"NotEq", "natpy_int_ne"}, {"Lt", "natpy_int_lt"},
                    {"LtE", "natpy_int_le"}, {"Gt", "natpy_int_gt"}, {"GtE", "natpy_int_ge"},
                };
                if (auto it = safe.find(opkind); it != safe.end()) {
                    return "NatPy::rt::" + it->second + "(" + lhs + ", " + rhs + ")";
                }
            }
        }
        // `Callable[...]` values (lowered to `std::function`, type_mapping.cpp): `std::function`
        // has no `operator==` of its own (by design -- it can't compare arbitrary closures), so a
        // bare `lhs == rhs` here is a hard C++ compile error. Route through `PythonEquator`
        // instead (collections.h's Callable overload), which recognizes a plain function's or a
        // bound method's own identity (natpy_make_bound_method, emit_bound_method) and raises at
        // runtime only for a genuinely opaque lambda/closure on either side -- the same "identity,
        // not full closure equality" contract `list[Callable[...]].remove`/`.index`/`.count`
        // already rely on for their own element comparisons. Only Eq/NotEq: Callable has no
        // ordering in Python either, so `<`/`<=`/`>`/`>=` fall through unchanged (checker.cpp
        // never validated those against Callable operands, so this preserves prior behavior there).
        // Not gated on `category`: a `Callable`-typed annotation resolves through checker.cpp's
        // `type_from_id` general fallback (no `Callable` class interface exists to look up), which
        // stamps `TypeCategory::Reference` on it -- checker.cpp/type_mapping.cpp both already key
        // off `id.module.empty() && id.name == "Callable"` alone for this same reason (e.g.
        // checker.cpp's kwonly_struct_bundle_disqualified, type_mapping.cpp's Callable routing).
        auto is_callable_type = [](const std::optional<ResolvedType>& t) {
            return t.has_value() && t->id.module.empty() && t->id.name == "Callable";
        };
        if ((opkind == "Eq" || opkind == "NotEq") && is_callable_type(lhs_node.type) && is_callable_type(rhs_node.type)) {
            // `T | None` next to `T`: two C++ types.
            const bool one_type = lhs_node.type.has_value() && rhs_node.type.has_value() && lhs_node.type->id == rhs_node.type->id;
            std::string check = std::string(one_type ? "NatPy::rt::PythonEquator{}(" : "NatPy::rt::natpy_py_eq(") + lhs + ", " + rhs + ")";
            return opkind == "Eq" ? check : ("!" + check);
        }
        // `==`/`!=` on an opaque type parameter: a raw C++ `==` would mean
        // whatever the substitution happens to provide (pointer identity for
        // a `Ref<T>` whose class declares `__eq__`, none at all for a value
        // struct without one). `PythonEquator` is the same structural
        // dispatch `list[T].index`/`in` already route through (collections.h),
        // and folds to the primitive `==` for an int/float/str substitution.
        auto is_opaque_operand = [](const std::optional<ResolvedType>& t) {
            return t.has_value() && t->is_type_param;
        };
        if ((opkind == "Eq" || opkind == "NotEq") &&
            (is_opaque_operand(lhs_node.type) || is_opaque_operand(rhs_node.type))) {
            // `T | None` next to `T`: two C++ types.
            const bool one_type = lhs_node.type.has_value() && rhs_node.type.has_value() && lhs_node.type->id == rhs_node.type->id;
            std::string check = std::string(one_type ? "NatPy::rt::PythonEquator{}(" : "NatPy::rt::natpy_py_eq(") + lhs + ", " + rhs + ")";
            return opkind == "Eq" ? check : ("!" + check);
        }
        const std::string sym = comparison_symbol(opkind);
        // Zero-allocation literal comparison: when both operands are `str`
        // and exactly one side is a literal string Constant, compare
        // against a `std::string_view` instead of materializing an
        // ephemeral `str` object for the literal (builtins::str's friend
        // `operator==`/`operator<=>` overloads accept `std::string_view`
        // directly -- natpy_stdlib/builtins.py). Both-literal comparisons
        // are left as-is (each literal is a compile-time constant either
        // way, and any repeat-use deduplication is handled by literal
        // hoisting, not here).
        // Nullable operands (`str | None`) go through object.h's generic
        // `NullableRef<T> == Ref<T>` template, which has no matching
        // `std::string_view` overload -- skip the optimization there and
        // let it fall through to the ordinary `natpy_make_ref<str>(...)` lowering.
        auto is_non_nullable_str = [&](const TypedNode& child) {
            if (!child.type.has_value() || !is_builtins_module(child.type->id.module) || child.type->id.name != "str") return false;
            if (child.type->nullable) return false;
            std::string storage = cpp_storage_type(*child.type, own_.dotted_name, &ctx_);
            return storage.find("NullableRef") == std::string::npos && storage.find("optional") == std::string::npos;
        };
        bool lhs_is_str = is_non_nullable_str(lhs_node);
        bool rhs_is_str = is_non_nullable_str(rhs_node);
        if (lhs_is_str && rhs_is_str) {
            std::optional<std::string> lhs_view = str_literal_view_text(lhs_node);
            std::optional<std::string> rhs_view = str_literal_view_text(rhs_node);
            if (lhs_view.has_value() && !rhs_view.has_value()) return "(" + *lhs_view + " " + sym + " " + rhs + ")";
            if (rhs_view.has_value() && !lhs_view.has_value()) return "(" + lhs + " " + sym + " " + *rhs_view + ")";
        }
        // A number beside a literal gives the comparison its type.
        const bool numbers = is_python_float_or_int(lhs_node.type) && is_python_float_or_int(rhs_node.type) &&
                             (lhs_node.kind != TypedNodeKind::Constant || rhs_node.kind != TypedNodeKind::Constant ||
                              is_python_int_operand(lhs_node.type) != is_python_int_operand(rhs_node.type));
        auto operand = [](const TypedNode& n, const std::string& text) {
            return number_precedence(n) > 0 ? strip_one_paren_if_full(text) : plain_int_literal(text);
        };
        if (numbers && is_python_int_operand(lhs_node.type) != is_python_int_operand(rhs_node.type) && !typed_.native_numbers) {
            const bool int_left = is_python_int_operand(lhs_node.type);
            const TypedNode& i_node = int_left ? lhs_node : rhs_node;
            const TypedNode& f_node = int_left ? rhs_node : lhs_node;
            if (!converts_exactly(i_node, f_node)) {
                const std::string order = "NatPy::rt::natpy_int_float_order(" + operand(i_node, int_left ? lhs : rhs) +
                                          ", " + operand(f_node, int_left ? rhs : lhs) + ")";
                return int_left ? "(" + order + " " + sym + " 0)" : "(0 " + sym + " " + order + ")";
            }
        }
        if (numbers) return "(" + operand(lhs_node, lhs) + " " + sym + " " + operand(rhs_node, rhs) + ")";
        return "(" + lhs + " " + sym + " " + rhs + ")";
    }

    // Whether comparing the `int` `i` with the `float` `f` as doubles decides as Python does: a double holds every
    // integer up to 2**53, and past that `i` cannot round down to a smaller `f`.
    bool converts_exactly(const TypedNode& i, const TypedNode& f) {
        constexpr int64_t kExact = int64_t{1} << 53;
        const IntRange range = int_range(i, known_ints_);
        if (range.lo >= -kExact && range.hi <= kExact) return true;
        const AstValue* v = f.kind == TypedNodeKind::Constant && f.ast != nullptr ? f.ast->get("value") : nullptr;
        return v != nullptr && v->is_double() && std::fabs(v->as_double()) < static_cast<double>(kExact);
    }

    // A pair of containers compared by value (ComparePair::Rule::ByValue).
    static std::string emit_by_value(TypedAnnotations::ComparePair::Container container, const std::string& opkind,
                                     const std::string& lhs, const std::string& rhs) {
        using Container = TypedAnnotations::ComparePair::Container;
        auto call = [&](const std::string& fn) { return "NatPy::rt::" + fn + "(" + lhs + ", " + rhs + ")"; };
        if (opkind == "Eq" || opkind == "NotEq") {
            const std::string equal = container == Container::Tuple         ? "natpy_value_equal"
                                      : container == Container::Set         ? "natpy_set_equal"
                                      : container == Container::Dict        ? "natpy_dict_equal"
                                      : container == Container::OrderedDict ? "natpy_ordered_dict_equal"
                                                                            : "natpy_seq_equal";
            return (opkind == "NotEq" ? "!" : "") + call(equal);
        }
        if (container == Container::Set) {
            const bool strict = opkind == "Lt" || opkind == "Gt";
            const bool subset = opkind == "Lt" || opkind == "LtE";
            return call(std::string("natpy_set_order<") + (subset ? "true" : "false") + ", " + (strict ? "true" : "false") + ">");
        }
        // -1, 0, 1, or 2 when a NaN decides and every ordering is False.
        const std::string order = call(container == Container::Tuple ? "natpy_value_compare" : "natpy_seq_compare");
        if (opkind == "Lt" || opkind == "Gt") return "(" + order + (opkind == "Lt" ? " == -1)" : " == 1)");
        return opkind == "LtE" ? "(" + order + " <= 0)" : "NatPy::rt::natpy_is_one_of(" + order + ", 0, 1)";
    }

    static std::string comparison_symbol(const std::string& opkind) {
        static const std::map<std::string, std::string> table = {
            {"Eq", "=="}, {"NotEq", "!="}, {"Lt", "<"}, {"LtE", "<="}, {"Gt", ">"}, {"GtE", ">="},
        };
        auto it = table.find(opkind);
        return it != table.end() ? it->second : "==";
    }

    // An operand of a pair compared at a common class (ComparePair::Rule::CommonClass), as that class: the `Ref<T>`
    // operators of dunder_concepts.h then call the class's own `__eq__`/`__lt__`, or compare identity.
    std::string at_common_class(const std::string& text, const TypedNode& operand, const Flow& flow) {
        // A bare `self`/`cls` is the raw `this` pointer, not a handle.
        if (is_bare_self_or_cls_name(operand)) {
            return cpp_storage_type(*flow.slot, own_.dotted_name, &ctx_) + "(NatPy::rt::natpy_self_ref(" + text + "))";
        }
        // A subclass's handle converts to the base's by itself.
        if (!flow.conversions.empty() && flow.slot->id.args.empty() && !flow.slot->nullable && operand.type.has_value() &&
            !operand.type->nullable && operand.type->id.args.empty()) {
            return cpp_storage_type(*flow.slot, own_.dotted_name, &ctx_) + "(" + text + ")";
        }
        return apply_steps(flow.conversions, &operand, operand.type, text, is_place(operand));
    }

    // Emits a (possibly chained) `Compare` node: `a OP0 b OP1 c ...`.
    // Python's chained-comparison semantics are `a OP0 b and b OP1 c`, but
    // with each operand evaluated exactly once and left-to-right
    // short-circuit evaluation (a later operand is never evaluated once an
    // earlier pairwise comparison is false). The single (overwhelmingly
    // common) two-operand case is emitted directly, with zero
    // extra overhead, and so is a chain whose shared operands are plain
    // leaves; any other (3+ operands) is lowered to an
    // immediately-invoked lambda that binds each operand to `auto&&` in
    // evaluation order, checking (and short-circuiting on) each pairwise
    // comparison as soon as its right operand is bound.
    // An ordering pair decided by a class's own comparison dunder (ComparePair::Rule::Dunder): a call
    // by name on the operand that declares it, the right one when reflected.
    std::string emit_compare_dunder(const TypedNode& site, const TypedAnnotations::ComparePair& d,
                                    const std::string& lhs, const TypedNode& lhs_node, const std::string& rhs,
                                    const TypedNode& rhs_node) {
        const TypedNode& self_node = d.reflected ? rhs_node : lhs_node;
        const TypedNode& other_node = d.reflected ? lhs_node : rhs_node;
        const bool self_is_value = self_node.type.has_value() && self_node.type->category == TypeCategory::Value;
        if (self_node.type.has_value() && self_node.type->nullable) {
            // Only `==` against None takes a nullable receiver: None equals it.
            const std::string self = fresh_temp_name("__cmp_self");
            return "[&] { " + hoist_decl(self_node) + self + " = " + (d.reflected ? rhs : lhs) +
                   "; return NatPy::rt::natpy_is_none(" + self + ") || " + self + "->" +
                   cpp_method_name(d.dunder, self_is_value) + "(NatPy::rt::natpy_none); }()";
        }
        auto call = [&](const std::string& self_text, std::string other_text) {
            // A bare `self` operand is the raw `this`: a handle parameter adopts it, a value one reads `*this`.
            if (other_text == "this" && is_bare_self_or_cls_name(other_node)) {
                const bool other_is_value =
                    other_node.type.has_value() && other_node.type->category == TypeCategory::Value;
                other_text = other_is_value ? "(*this)" : "NatPy::rt::natpy_self_ref(this)";
            }
            if (other_node.ast != nullptr && is_none_literal(*other_node.ast)) other_text = "NatPy::rt::natpy_none";
            std::string arg = copy_unstable_aggregate_arg(other_text, other_node, site, d.param_type, d.param_passing);
            std::string recv = self_text == "this" ? "this->" : self_text + (self_is_value ? "." : "->");
            return recv + cpp_method_name(d.dunder, self_is_value) + "(" + arg + ")";
        };
        if (!d.reflected) return call(lhs, rhs);
        return call(rhs, lhs);
    }

    std::string emit_compare(const TypedNode& node) {
        if (node.ast == nullptr || node.children.size() < 2) return "true";
        const std::vector<AstValue>& ops = node.ast->list("ops");
        size_t n_pairs = std::min(ops.size(), node.children.size() - 1);
        if (n_pairs == 0 || !ops[0].is_node()) return "true";

        std::vector<std::string> opkinds(n_pairs);
        for (size_t i = 0; i < n_pairs; ++i) {
            opkinds[i] = ops[i].is_node() ? ops[i].as_node().kind() : std::string("Eq");
        }
        using Rule = TypedAnnotations::ComparePair::Rule;
        const std::vector<TypedAnnotations::ComparePair>& pairs = node.annotations.compare_pairs;
        auto pair_text = [&](size_t i, std::string lhs, std::string rhs) {
            const TypedNode& l = node.children[i];
            const TypedNode& r = node.children[i + 1];
            if (i >= pairs.size()) return emit_compare_pair(node, opkinds[i], lhs, l, rhs, r);
            const TypedAnnotations::ComparePair& pair = pairs[i];
            if (pair.rule == Rule::ByValue) return emit_by_value(pair.container, opkinds[i], lhs, rhs);
            if (pair.rule == Rule::CommonClass) {
                return "(" + at_common_class(lhs, l, pair.left) + " " + comparison_symbol(opkinds[i]) + " " +
                       at_common_class(rhs, r, pair.right) + ")";
            }
            if (pair.rule == Rule::IsNone) {
                return emit_compare_pair(node, opkinds[i] == "Eq" ? "Is" : "IsNot", lhs, l, rhs, r);
            }
            auto operand = [&](const natpy::ir::Flow& flow, const TypedNode& n, std::string text) {
                if (text == "this" && flow.slot.has_value() && pair.rule == Rule::Operands) {
                    text = "NatPy::rt::natpy_self_ref(this)";
                }
                text = apply_steps(flow.conversions, &n, n.type, std::move(text), is_place(n));
                const bool implicit = flow.conversions.empty() || flow.conversions.has(ConversionKind::NullableUpcast);
                if (!flow.slot.has_value() || !implicit) return text;
                return upcast_ref_into_nullable(text, n.type, cpp_storage_type(*flow.slot, own_.dotted_name, &ctx_), false);
            };
            lhs = operand(pair.left, l, std::move(lhs));
            rhs = operand(pair.right, r, std::move(rhs));
            if (pair.rule == Rule::Dunder) {
                std::string text = emit_compare_dunder(node, pair, lhs, l, rhs, r);
                const bool negated = opkinds[i] == "NotEq" && pair.dunder == "__eq__";
                // Another type than bool is the comparison's value where it stands alone, and its truth in a chain.
                if (pair.result.has_value() && (negated || n_pairs > 1)) text = truthy_expr(text, pair.result);
                return negated ? "!" + text : text;
            }
            if (pair.rule == Rule::DynamicEq) {
                std::string eq = "NatPy::rt::natpy_py_eq(" + lhs + ", " + rhs + ")";
                return opkinds[i] == "NotEq" ? "!" + eq : eq;
            }
            return emit_compare_pair(node, opkinds[i], lhs, l, rhs, r);
        };

        if (n_pairs == 1) {
            std::string lhs = emit_expr(node.children[0]);
            std::string rhs = emit_expr(node.children[1]);
            return pair_text(0, lhs, rhs);
        }

        std::vector<std::string> operand_text(n_pairs + 1);
        for (size_t i = 0; i <= n_pairs; ++i) operand_text[i] = emit_expr(node.children[i]);

        // `0 <= i < n`: an operand two pairs share is read twice when that costs and shows nothing.
        if (std::all_of(node.children.begin() + 1, node.children.begin() + static_cast<std::ptrdiff_t>(n_pairs),
                        [&](const TypedNode& c) { return is_plain_leaf(c); })) {
            std::string all;
            for (size_t i = 0; i < n_pairs; ++i) {
                all += (i == 0 ? "" : " && ") + pair_text(i, operand_text[i], operand_text[i + 1]);
            }
            return "(" + all + ")";
        }

        // Every operand but the last is read by two pairs. `a < f() < c` evaluates `f()` whatever `a` is.
        if (n_pairs == 2) {
            const std::string middle = fresh_temp_name("__middle");
            const std::set<std::string> assigned = walrus_targets_of(node.children);
            own_prelude_->add(hoist_decl_among(node.children[1], assigned) + middle + " = " + operand_text[1] + ";",
                              !released_quietly(node.children[1].type));
            return "(" + pair_text(0, operand_text[0], middle) + " && " + pair_text(1, middle, operand_text[2]) + ")";
        }

        std::ostringstream oss;
        oss << "[&]() -> bool {\n";
        std::string local0 = "__natpy_cmp" + std::to_string(temp_name_counter_++);
        const std::set<std::string> rebound = walrus_targets_of(node.children);
        oss << "        " << hoist_decl_among(node.children[0], rebound) << local0 << " = " << operand_text[0] << ";\n";
        std::string prev_local = local0;
        for (size_t i = 0; i < n_pairs; ++i) {
            std::string cur_local = "__natpy_cmp" + std::to_string(temp_name_counter_++);
            oss << "        " << hoist_decl_among(node.children[i + 1], rebound) << cur_local << " = " << operand_text[i + 1] << ";\n";
            std::string text = pair_text(i, prev_local, cur_local);
            if (i + 1 < n_pairs) {
                oss << "        if (!(" << text << ")) return false;\n";
            } else {
                oss << "        return (" << text << ");\n";
            }
            prev_local = cur_local;
        }
        oss << "    }()";
        return oss.str();
    }

    // Renders the bare `NatPy::rt::StaticStr{...}` text for `child` when it
    // is a literal string `Constant` node, else `std::nullopt`. Used by
    // emit_compare() to avoid materializing a `str` object for a literal
    // comparison operand: builtins::str's friend `operator==`/
    // `operator<=>` overloads take `std::string_view` by value, and
    // `StaticStr` converts to that implicitly (string.h), so the aggregate
    // binds at the call site with no `str`/`StringStorage` ever
    // constructed -- not even the bare-`const char*` decay the pre-
    // `StaticStr` version of this function relied on.
    std::optional<std::string> str_literal_view_text(const TypedNode& child) {
        if (child.ast == nullptr || child.ast->kind() != "Constant") return std::nullopt;
        const AstValue* v = child.ast->get("value");
        if (v == nullptr || !v->is_string()) return std::nullopt;
        return render_static_str_literal(v->as_string());
    }

    // True for a leaf whose emitted text is a bare read with no side effect of its own (a `Name`
    // or a literal `Constant`, a sign on a numeric literal, a tuple display of such leaves) -- safe
    // to leave inside a braced `std::tuple{...}` without hoisting, since its evaluation can't
    // observably interleave with a sibling's.
    // The declaration a hoisted subexpression is bound with. A plain name binds by reference (its storage
    // outlives the statement, and a generator local is not copyable); anything else is held by value: an
    // `auto&&` bound to `std::get<i>(f())`, `.value()` of a temporary or a field read through a temporary handle
    // referred into a temporary destroyed at the end of its declaration (a use-after-free under --no-gc, a stale
    // read with the GC).
    static std::string hoist_decl(const TypedNode& n) {
        return n.kind == TypedNodeKind::Name ? "auto&& " : "auto ";
    }

    // The same for an operand still read after its siblings, which rebind `rebound`, ran: a name one of them may
    // assign is copied.
    std::string hoist_decl_among(const TypedNode& n, const std::set<std::string>& rebound) {
        const bool copied = n.kind == TypedNodeKind::Name && evaluation_order().facts(n, rebound).effect != EvalEffect::Inert &&
                            !(n.type.has_value() && n.type->is_generator);
        return copied ? "auto " : hoist_decl(n);
    }

    std::set<std::string> walrus_targets_of(const std::vector<TypedNode>& nodes) {
        std::set<std::string> out;
        for (const TypedNode& n : nodes) add_walrus_targets(n, out);
        return out;
    }

    // Whether the elements of a tuple display must be evaluated one by one before it is built, whatever their effects: a
    // conversion moves out of a local at its last use (S5.5) that another element may still have to read.
    bool elements_need_sequencing(const std::vector<TypedNode>& elements) {
        // The tuple's own constructor moves a plain element, once all of them are evaluated.
        return std::any_of(elements.begin(), elements.end(), [](const TypedNode& e) {
            return (e.kind != TypedNodeKind::Name || !e.annotations.conversions.empty()) && moves_a_local(e);
        });
    }

    static bool moves_a_local(const TypedNode& n) {
        return n.annotations.gives_up() ||
               std::any_of(n.children.begin(), n.children.end(), [](const TypedNode& c) { return moves_a_local(c); });
    }

    // A name or a literal, read any number of times for the price of one: nothing converts it or moves it out.
    bool is_plain_leaf(const TypedNode& n) {
        const TypedAnnotations& a = n.annotations;
        return is_side_effect_free_leaf(n) && n.kind != TypedNodeKind::TupleExpr && a.conversions.empty() &&
               !a.narrowed_from.has_value() && !a.gives_up() && !a.pin_read &&
               evaluation_order().effect(n, {}) == EvalEffect::Inert;
    }

    // A tuple display's value (tuple.md §2) -- also the single tuple argument
    // a multi-dimensional subscript (`matrix[x, y]`, operators-dunders.md §6)
    // passes, whose bare-comma slice types as the same TupleExpr. Two or more
    // elements are built braced (`std::tuple{x, y}`, CTAD) per [dcl.init.list]'s
    // left-to-right list-initialization order, unlike a `std::make_tuple(x, y)`
    // call's unspecified argument-evaluation order. MSVC, however, is
    // nonconformant here: `std::tuple`'s constructor is selected by ordinary
    // overload resolution (it is not an aggregate and the braced list isn't an
    // `initializer_list` constructor), and MSVC evaluates *that* shape's
    // constructor arguments right-to-left -- confirmed as the root cause of the
    // MSVC-only `cases_aggregate` failures this function used to produce. Where
    // the order shows (elements_need_sequencing), each element is hoisted into
    // its own sequenced temporary first, so construction order is moot. A lone element keeps `std::make_tuple` (a
    // braced `std::tuple{t}` over a tuple `t` would copy `t` rather than wrap
    // it) -- there is no sibling to sequence against either way. A display with
    // a callable element spells its full `std::tuple<...>` type, and when the
    // display has no element types (an unannotated lambda among them) a function
    // name decays to `&f`: deducing from a function name tries libstdc++'s
    // `tuple(const Elements&...)` guide with a function type, a hard error there.
    std::string tuple_slice_arg(const TypedNode& tuple_node) {
        return with_prelude(tuple_node, [&] { return tuple_display(tuple_node); });
    }

    std::string tuple_display(const TypedNode& tuple_node) {
        if (display_has_unpack(tuple_node)) return emit_unpacking_tuple(tuple_node);
        const bool at_slot = tuple_node.annotations.tuple_built_at_slot && tuple_node.type.has_value();
        if (tuple_node.children.size() < 2 && !at_slot) {
            std::string joined =
                tuple_node.children.empty()
                    ? ""
                    : generator_into_slot(emit_stored_value_expr(tuple_node.children[0]), tuple_node.children[0], std::nullopt);
            return "std::make_tuple(" + joined + ")";
        }
        const bool needs_sequencing = elements_need_sequencing(tuple_node.children);
        bool has_callable = false;
        if (tuple_node.type) {
            for (const TypeId& arg : tuple_node.type->id.args) {
                if (arg.module.empty() && arg.name == "Callable") has_callable = true;
            }
        }
        const std::string tuple_type = (has_callable || at_slot) && tuple_node.type
                                           ? cpp_storage_type(*tuple_node.type, own_.dotted_name, &ctx_)
                                           : "std::tuple";
        auto element = [&](const TypedNode& elt) -> std::string {
            const std::optional<ResolvedType>& slot = elt.annotations.slot;
            const bool none_literal = elt.ast != nullptr && is_none_literal(*elt.ast);
            const bool none_value = elt.type.has_value() && elt.type->is_none_marker &&
                                    !elt.annotations.conversions.has(ConversionKind::NoneToSlot);
            if ((none_literal || none_value) && slot.has_value() && slot->nullable && !slot->is_none_marker) {
                const std::string none = none_literal_for(*slot);
                // A `-> None` call runs, then is the slot's None (nullability.md §1).
                return none_literal ? none : "((void)(" + emit_expr(elt) + "), " + none + ")";
            }
            std::string text = emit_stored_value_expr(elt);
            if (elt.type.has_value() && elt.type->is_generator) return generator_into_slot(text, elt, std::nullopt);
            if (at_slot && slot.has_value() && elt.type.has_value() && !elt.annotations.conversions.boxes()) {
                const ResolvedType have = *type_after_tuple_step(elt);
                return upcast_ref_into_nullable(
                    text, have, cpp_storage_type(*slot, own_.dotted_name, &ctx_),
                    already_at_slot_type(elt) || elt.annotations.conversions.has(ConversionKind::NoneToSlot));
            }
            if (has_callable || elt.kind != TypedNodeKind::Name || elt.type || elt.ast == nullptr) return text;
            std::string prefix;
            if (find_free_function_for_value(elt.ast->string_field("id").value_or(""), prefix) == nullptr) return text;
            return "&" + text;
        };
        if (!needs_sequencing) {
            std::string joined;
            bool first = true;
            for (const TypedNode& elt : tuple_node.children) {
                if (!first) joined += ", ";
                first = false;
                joined += element(elt);
            }
            return tuple_type + "{" + joined + "}";
        }
        std::string names;
        const std::set<std::string> rebound = walrus_targets_of(tuple_node.children);
        for (const TypedNode& elt : tuple_node.children) {
            const std::string t = fresh_temp_name("__elt");
            own_prelude_->add(hoist_decl_among(elt, rebound) + t + " = " + element(elt) + ";", !released_quietly(elt.type));
            names += (names.empty() ? "" : ", ") + t;
        }
        return tuple_type + "{" + names + "}";
    }

    // A tuple display with a `*src` entry (collections.md §10). When every
    // unpacked source is a fixed-shape tuple the result is one too
    // (checker.cpp's infer_unpacking_tuple_type): each piece is evaluated in
    // source order into its own local, then concatenated. Otherwise the
    // result is a `tuple[T, ...]`, built up like a list display.
    std::string emit_unpacking_tuple(const TypedNode& node) {
        bool all_fixed = true;
        for (const TypedNode& c : node.children) {
            if (c.kind != TypedNodeKind::Unpack) continue;
            const std::optional<ResolvedType>& st = c.children.empty() ? std::nullopt : c.children[0].type;
            if (!st.has_value() || !st->id.module.empty() || st->id.name != "tuple") all_fixed = false;
        }
        if (!all_fixed) {
            if (!node.type.has_value() || node.type->id.name != "_VarTuple" || node.type->id.args.size() != 1) {
                return "__natpy_untyped_unpacking_tuple_display";
            }
            std::string elem =
                cpp_storage_type(classify_nested_type_id(node.type->id.args[0], ctx_), own_.dotted_name, &ctx_);
            return emit_unpacking_display(node, bare_reference_inner_type(*node.type, own_.dotted_name, &ctx_),
                                          "natpy_push", elem);
        }
        std::string pieces;
        const std::set<std::string> rebound = walrus_targets_of(node.children);
        for (const TypedNode& c : node.children) {
            const std::string piece = fresh_temp_name("__piece");
            if (c.kind == TypedNodeKind::Unpack) {
                own_prelude_->add(hoist_decl_among(c.children[0], rebound) + piece + " = " + emit_expr(c.children[0]) + ";",
                                  !released_quietly(c.children[0].type));
            } else {
                own_prelude_->add("auto " + piece + " = std::make_tuple(" + emit_stored_value_expr(c) + ");",
                                  !released_quietly(c.type));
            }
            pieces += (pieces.empty() ? "" : ", ") + piece;
        }
        return "std::tuple_cat(" + pieces + ")";
    }

    // `d[key]`: a bare `self` is the raw `this` pointer, and a None literal has no type to convert from.
    std::string emit_dict_key(const TypedNode& key) {
        if (is_bare_self_or_cls_name(key)) return render_raw_arg(key);
        if (key.ast != nullptr && is_none_literal(*key.ast)) return "NatPy::rt::natpy_none";
        return emit_expr(key);
    }

    // A native `list[T]`/`_VarTuple[T]`/`str` subscript key (checker.cpp's
    // check_native_index_key): the underlying storage's `getitem`/`setitem`/`delitem`
    // overloads take a plain `int64_t`, so a key marked `native_index_via_dunder` (a
    // `SupportsIndex`-implementing value, neither `int`/`bool` nor `slice`) has its own
    // `__index__()` called here rather than being passed as the `Ref<T>` handle it is.
    std::string emit_native_index_key(const TypedNode& key) {
        std::string text = emit_expr(key);
        if (key.annotations.native_index_via_dunder) text = "(" + text + ")->__index__()";
        if (key.annotations.native_integer_index) text = "NatPy::rt::natpy_native_index(" + text + ")";
        return text;
    }

    std::string emit_subscript_get(const TypedNode& node) {
        if (node.children.empty() || node.ast == nullptr) return "0";
        // A fully-subscripted generic class name used as a *value*
        // (`Box[int]`, not immediately followed by `.attr`): checker.cpp's
        // type_of_subscript typed the whole node as the concrete `type[Box[int]]`
        // value (the base `Box` alone has no type of its own -- a bare
        // generic class name isn't a meaningful value -- so `node.children[0].type`
        // is nullopt here, unlike every other branch below). Lower exactly
        // like emit_name's bare-class-name-as-value case:
        // `<mod>::Box<int>::s__class__()`.
        if (node.type.has_value() && node.type->id.module == "builtins" && node.type->id.name == "type" &&
            node.type->id.args.size() == 1 && !node.children[0].type.has_value()) {
            const TypeId& cid = node.type->id.args[0];
            std::string mod = cid.module.empty() ? own_.dotted_name : cid.module;
            return module_namespace(mod) + "::" + cid.name + render_generic_args(cid, own_.dotted_name, &ctx_) +
                   "::s__class__()";
        }
        std::string base_text = emit_receiver_expr(node.children[0]);
        std::optional<ResolvedType> base_type = node.children[0].type;
        // Only the `->` spellings below take the dereferencing form; a value / tuple / native base keeps `base_text`.
        const std::string dbase_text = object_of(node.children[0], base_text);
        const AstNode* slice_ast = node.ast->child("slice");
        bool is_slice_node = slice_ast != nullptr && slice_ast->kind() == "Slice";
        bool is_tuple_slice = slice_ast != nullptr && slice_ast->kind() == "Tuple";
        // `list`/`_VarTuple`/`dict` are final builtins: a receiver of that static type is exactly
        // the container, so its subscript read is the native `getitem`.
        bool is_list = base_type.has_value() && (is_builtin_list_type(base_type->id) ||
                                                  (base_type->id.module == "builtins" && base_type->id.name == "_VarTuple"));
        bool is_dict = base_type.has_value() && is_builtins_module(base_type->id.module) && base_type->id.name == "dict";

        // Phase 3f: a byte sequence, an array or a field-chain list hoisted by its region.
        if (!is_slice_node && !node.annotations.hoist_key.empty()) {
            if (const auto* h = subscript_hoist(node)) {
                const HoistShape* shape = hoist_shape(h->first);
                const natpy::ir::HoistKind kind = shape != nullptr ? shape->kind : natpy::ir::HoistKind::List;
                std::string idx = node.children.size() > 1 ? emit_native_index_key(node.children[1]) : "0";
                const bool unchecked = hoisted_index_unchecked(node, h->first);
                const char* what = kind == natpy::ir::HoistKind::List        ? "list index out of range"
                                   : kind == natpy::ir::HoistKind::Bytes     ? "index out of range"
                                   : kind == natpy::ir::HoistKind::ByteArray ? "bytearray index out of range"
                                                                              : "array index out of range";
                const std::string at = unchecked ? idx
                                                 : "NatPy::rt::natpy_normalize_and_check_index(" + idx + ", " +
                                                       h->second + ", \"" + what + "\")";
                if (kind == natpy::ir::HoistKind::List) return h->first + "[" + at + "]";
                if (kind != natpy::ir::HoistKind::Array) return "static_cast<int64_t>(" + h->first + "[" + at + "])";
                auto ct = array_ctype_.find(h->first);
                if (ct != array_ctype_.end()) {
                    return "static_cast<" + shape->elem + ">(NatPy::rt::natpy_raw_load<" + ct->second + ">(" + h->first +
                           ", " + at + "))";
                }
                // Outside the typecode dispatch the array is read through its own (checked) getitem.
            }
        }

        if (is_list) {
            if (is_slice_node) return dbase_text + "->getitem(" + emit_slice_literal(node.children[1]) + ")";
            std::string idx = node.children.size() > 1 ? emit_native_index_key(node.children[1]) : "0";
            // Inside a frozen region (refcount-elision.md Phase 3c) the element comes out of the storage read
            // before the loop -- unchecked when the analysis proved the index in range, else checked against the
            // length read with it, with getitem's own normalization and IndexError.
            if (node.annotations.list_index_hoisted && node.children[0].kind == TypedNodeKind::Name &&
                node.children[0].ast != nullptr) {
                if (const auto* h = hoisted_list(node.children[0].ast->string_field("id").value_or(""))) {
                    if (node.annotations.list_index_in_range ||
                        (node.annotations.list_index_guarded && guarded_hoists_.count(h->first) != 0)) {
                        return h->first + "[" + idx + "]";
                    }
                    return h->first + "[NatPy::rt::natpy_normalize_and_check_index(" + idx + ", " + h->second +
                           ", \"list index out of range\")]";
                }
            }
            return dbase_text + "->getitem(" + plain_int_literal(idx) + ")";
        }
        if (is_dict) {
            const std::string key = node.children.size() > 1 ? emit_dict_key(node.children[1]) : "";
            return dbase_text + "->getitem(" + key + ")";
        }
        // A byte sequence's read is its native `getitem`: an `int64_t` element, or -- for a
        // slice -- a new sequence of the receiver's own class.
        bool is_bytes_like = base_type.has_value() &&
                              ((is_builtins_module(base_type->id.module) &&
                                (base_type->id.name == "bytes" || base_type->id.name == "bytearray")) ||
                               (base_type->id.module == "array" && base_type->id.name == "array"));
        if (is_bytes_like) {
            if (is_slice_node) return dbase_text + "->getitem(" + emit_slice_literal(node.children[1]) + ")";
            std::string idx = node.children.size() > 1 ? emit_native_index_key(node.children[1]) : "0";
            return dbase_text + "->getitem(" + plain_int_literal(idx) + ")";
        }
        bool is_str = base_type.has_value() && is_builtins_module(base_type->id.module) && base_type->id.name == "str";
        if (is_str) {
            // Codepoint-aware indexing/slicing (strings.md §5) -- both
            // overloads are builtins::str's getitem (dispatched to the
            // StringStorage getitem_storage, see natpy_stdlib/builtins.py),
            // routed by C++ overload
            // resolution on the emitted Slice(...) vs. int64_t argument,
            // mirroring the `is_list` branch above.
            if (is_slice_node) return dbase_text + "->getitem(" + emit_slice_literal(node.children[1]) + ")";
            std::string idx = node.children.size() > 1 ? emit_native_index_key(node.children[1]) : "0";
            return dbase_text + "->getitem(" + plain_int_literal(idx) + ")";
        }
        bool is_tuple = base_type.has_value() && base_type->id.module.empty() && base_type->id.name == "tuple" &&
                        !base_type->is_generator;
        if (is_tuple && !is_slice_node && !is_tuple_slice && slice_ast != nullptr) {
            // A fixed tuple (tuple.md §4, checker.cpp's type_of_subscript): a literal index --
            // negative counting from the end -- is `std::get<N>`; any other index is only known
            // at runtime and reads the slots as their join (this node's own type), with
            // CPython's normalization and IndexError.
            const int64_t arity = static_cast<int64_t>(base_type->id.args.size());
            if (std::optional<int64_t> lit = literal_int_index(*slice_ast)) {
                int64_t idx = *lit < 0 ? *lit + arity : *lit;
                return "std::get<" + std::to_string(idx) + ">(" + base_text + ")";
            }
            // An index the analysis proved in `[0, arity)` (refcount-elision.md Phase 3d, `tuple_index_in_range`): a
            // homogeneous tuple's slot is read in place, by reference -- no normalization, no check, no copy; any
            // other tuple still selects and converts the slot, without the check.
            if (node.annotations.tuple_index_in_range && node.type.has_value() && node.children.size() > 1 &&
                !constexpr_tuple_array(node.children[0]).has_value()) {
                const std::string elem = cpp_storage_type(*node.type, own_.dotted_name, &ctx_);
                bool homogeneous = true;
                for (const TypeId& a : base_type->id.args) {
                    if (!(a == base_type->id.args.front())) homogeneous = false;
                }
                const std::string idx = "static_cast<size_t>(" + emit_expr(node.children[1]) + ")";
                if (homogeneous && base_type->id.args.front() == node.type->id && !node.type->nullable) {
                    return "NatPy::rt::natpy_tuple_slot<" + elem + ">(" + base_text + ", " + idx + ")";
                }
                return "NatPy::rt::natpy_tuple_getitem_unchecked<" + elem + ">(" + base_text + ", " + idx + ")";
            }
            if (node.type.has_value() && node.children.size() > 1) {
                // A homogeneous constexpr `Final` tuple is read through its `<name>__natpy_arr` companion
                // (emit_header.cpp): one indexed load, which the optimizer can fold or vectorize.
                if (std::optional<ConstexprTupleArray> arr = constexpr_tuple_array(node.children[0])) {
                    if (cpp_storage_type(*node.type, own_.dotted_name, &ctx_) == arr->element_text) {
                        std::string idx = emit_expr(node.children[1]);
                        const AstNode* idx_ast = node.children[1].ast;
                        bool in_range = false;
                        if (idx_ast != nullptr && idx_ast->kind() == "Name") {
                            auto bound_it = bounded_loop_index_.find(idx_ast->string_field("id").value_or(""));
                            in_range = bound_it != bounded_loop_index_.end() &&
                                       bound_it->second <= static_cast<int64_t>(arr->count);
                        }
                        if (in_range) return arr->name + "[static_cast<size_t>(" + idx + ")]";
                        return arr->name + "[NatPy::rt::natpy_normalize_and_check_index(" + idx + ", " +
                               std::to_string(arr->count) + ", \"tuple index out of range\")]";
                    }
                }
                return "NatPy::rt::natpy_tuple_getitem<" + cpp_storage_type(*node.type, own_.dotted_name, &ctx_) +
                       ">(" + base_text + ", " + emit_expr(node.children[1]) + ")";
            }
        }
        if (is_tuple && is_slice_node && node.children.size() > 1) {
            // A slice with literal bounds is the fixed tuple of the slots it takes; with a runtime
            // bound it slices the `tuple[T, ...]` of the join (this node's own type).
            if (node.annotations.fixed_tuple_slice.has_value()) {
                std::string slots;
                for (size_t i : *node.annotations.fixed_tuple_slice) {
                    slots += (slots.empty() ? "" : ", ") + std::string("std::get<") + std::to_string(i) + ">(__t)";
                }
                return "[&](const auto& __t) { return std::make_tuple(" + slots + "); }(" + base_text + ")";
            }
            if (node.type.has_value()) {
                return var_tuple_from_fixed(base_text, *node.type) + "->getitem(" +
                       emit_slice_literal(node.children[1]) + ")";
            }
        }
        const ClassInterface* ci = base_type.has_value() ? find_class_interface(base_type->id, ctx_) : nullptr;
        std::string idx;
        if (is_tuple_slice && node.children.size() > 1) {
            idx = tuple_slice_arg(node.children[1]);
        } else {
            idx = node.children.size() > 1 ? emit_expr(node.children[1]) : "0";
        }
        // Native C++ subscript read (cython.libcpp.vector/unordered_map):
        // mirrors the Attribute-call branch's identical is_native_cpp check
        // (emit_call) -- `__getitem__` routes through the same
        // cpp_libcpp_method_expression table a real `.method(...)` call
        // uses, since checker.cpp's type_of_subscript resolves it via the
        // identical type_of_native_call("__getitem__", ...) path.
        if (base_type.has_value() &&
            (base_type->is_native_cpp || sema::is_native_cpp_module(base_type->id.module))) {
            // `cython.pointer[T]` subscript (`p[i]`) is plain raw C++
            // pointer indexing -- not a libcpp container method, so it
            // doesn't go through cpp_libcpp_method_expression's table.
            if (base_type->id.module == "cython" && base_type->id.name == "pointer") {
                return base_text + "[" + idx + "]";
            }
            std::string libcpp_type = base_type->id.module == "cython.libcpp" ? base_type->id.name : std::string();
            if (std::optional<std::string> expr =
                    sema::cpp_libcpp_method_expression(libcpp_type, "__getitem__", base_text, {idx})) {
                return *expr;
            }
        }
        if (ci != nullptr) idx = copy_unstable_dunder_arg(idx, node.children[1], node, base_type, "__getitem__", 0);
        if (ci != nullptr) {
            if (ci->is_value_type) {
                // `self[i]` inside a value-type class's own method: `self`
                // emits as the raw `this` pointer (see the `self`/`cls` ->
                // "this" mapping above), not a by-value receiver expression
                // -- `this[idx]` would be raw pointer-arithmetic subscript
                // (`*(this + idx)`), not a call to `operator[]`, and fails
                // to compile against operator[]'s actual argument type.
                // Dereference first so `operator[]` is
                // invoked on `*this`, same discipline the method/call-
                // dispatch branches elsewhere in this file already apply
                // when the receiver text is exactly "this" (see the
                // `receiver_text == "this"` special case near __call__ and
                // the "Regular instance method call" branch below).
                if (base_text == "this") return "(*this)[" + idx + "]";
                return base_text + "[" + idx + "]";
            }
            return dbase_text + "->__getitem__(" + idx + ")";
        }
        return dbase_text + "->getitem(" + idx + ") /* unresolved subscript target */";
    }

    // Boxing a value flowing into an `object`-typed slot, for a call site that
    // has to box by hand rather than going through the general call-argument
    // codegen's own boxing -- an explicit `cast(value, object)`, whose target
    // type is spelled in the source rather than taken from a parameter.
    std::string maybe_box_for_target(const TypedNode& value_node, const ResolvedType& target_type) {
        std::string text = emit_expr(value_node);
        bool target_is_object = target_type.id.module.empty() && target_type.id.name == "object";
        if (!target_is_object || !value_node.type.has_value()) return text;
        bool already_object = value_node.type->id.module.empty() && value_node.type->id.name == "object";
        if (already_object) return text;
        return wrap_box(text, value_node.type);
    }

    TypeId class_id_for_name(const std::string& name) {
        auto it = own_.symbol_table.find(name);
        if (it != own_.symbol_table.end()) return TypeId{it->second.module, it->second.name, {}};
        // Fallback: if name is a known builtins class, resolve it through
        // ctx_.all_interfaces (the whole-build map). The checker resolves
        // builtins names through its own look-up path that may not populate
        // own_.symbol_table for names that originate from the implicit
        // builtins import.
        if (ctx_.all_interfaces != nullptr) {
            for (const auto& [mod, iface] : *ctx_.all_interfaces) {
                if (is_builtins_module(mod) && iface.classes.count(name) != 0) {
                    return TypeId{mod, name, {}};
                }
            }
        }
        return TypeId{"", "", {}};
    }

    // The kind of enum a value of type `t` is known to be a member of.
    EnumKind enum_kind_of(const ResolvedType& t) {
        if (t.is_type_param) {
            auto bound = ctx_.active_type_param_enum_bounds.find(t.id.name);
            return bound != ctx_.active_type_param_enum_bounds.end() ? bound->second : EnumKind::None;
        }
        if (t.id.module.empty() && t.id.name == "IntEnum") return EnumKind::IntEnum;
        if (t.id.module.empty() && t.id.name == "StrEnum") return EnumKind::StrEnum;
        const ClassInterface* ci = find_class_interface(t.id, ctx_);
        return ci != nullptr ? ci->enum_kind : EnumKind::None;
    }

    // Whether `operand`, of type `have` and with the raw pointer `ptr`, is an instance of `target`
    // (TypedAnnotations::isinstance_targets): "true"/"false" where its static type decides, an NTI test
    // (runtime-type-info.md §5) otherwise.
    std::string isinstance_test(const TypeId& target, const ResolvedType& have, const std::string& operand,
                                const std::string& ptr) {
        auto answer = [](bool b) { return std::string(b ? "true" : "false"); };
        auto isa = [&](const std::string& cls) { return "NatPy::rt::natpy_isa<" + cls + ">(" + ptr + ")"; };
        const bool object = have.id.module.empty() && have.id.name == "object";
        const bool is_int = target.module.empty() && target.name == "int";
        const bool is_str = is_builtins_module(target.module) && target.name == "str";
        const bool fixed = target.module.empty() && target.name == "tuple";
        const bool homogeneous = target.module == "builtins" && target.name == "_VarTuple";
        // An `object` holds a boxed fixed tuple or the `tuple[T, ...]` it was boxed as (tuple.md); a `Sequence[T]` may be one.
        const ClassInterface* have_ci = find_class_interface(have.id, ctx_);
        if (fixed && target.args.empty()) {
            if ((have.id.module.empty() && have.id.name == "tuple") || (have.id.module == "builtins" && have.id.name == "_VarTuple")) {
                return "true";
            }
            if (!object && (have_ci == nullptr || !have_ci->is_interface)) return "false";
            return "(" + ptr + " != nullptr && " + ptr + "->natpy_is_tuple())";
        }
        if (fixed || (homogeneous && (object || have_ci == nullptr))) {
            const std::string storage = cpp_storage_type(classify_nested_type_id(target, ctx_), own_.dotted_name, &ctx_);
            return object ? "NatPy::rt::natpy_object_holds<" + storage + ">(" + operand + ")"
                          : "std::is_same_v<std::remove_cvref_t<decltype(" + operand + ")>, " + storage + ">";
        }
        // An IntEnum/StrEnum member is an int/str, and no other enum's is (value-vs-reference.md §7).
        if (const EnumKind kind = enum_kind_of(have); kind != EnumKind::None && (is_int || is_str)) {
            return answer(kind == (is_int ? EnumKind::IntEnum : EnumKind::StrEnum));
        }
        // A value held as itself, and not boxed in an `object`, is exactly of its static type.
        if (have.category == TypeCategory::Value && !have.is_type_param) {
            return answer((target.module == have.id.module && target.name == have.id.name) ||
                          (is_int && have.id.module.empty() && have.id.name == "bool"));
        }
        if (is_int || is_str) {
            const std::string test = is_int ? "NatPy::rt::natpy_is_int(" + ptr + ")" : isa(render_class_name(target));
            if (!object) return test;
            // A boxed enum member's kind is on its class descriptor, which None has not.
            const std::string marker = std::string("NatPy::rt::natpy_isa<NatPy::rt::") + (is_int ? "IntEnumType" : "StrEnumType") +
                                       ">(" + operand + "->__class__().get())";
            return "(" + test + " || (" + (have.nullable ? ptr + " != nullptr && " : "") + marker + "))";
        }
        if (target.module.empty()) {
            if (target.name == "float") return isa("NatPy::rt::Boxed<double>");
            if (target.name == "bool") return isa("NatPy::rt::Boxed<bool>");
            return isa("NatPy::rt::" + target.name);  // the runtime's own classes: `type`, its exceptions
        }
        if (is_value_type_id(target)) {
            // Only a boxed one reaches an `object`; a `range` is held there as its sequence view (builtins.md §3a).
            const std::string boxed = isa("NatPy::rt::Boxed<" + render_class_name(target) + ">");
            if (target.module != "builtins" || target.name != "range") return boxed;
            return "(" + boxed + " || " + isa(render_class_name(TypeId{"builtins", "_RangeSequence", {}})) + ")";
        }
        ResolvedType cls{target};
        // A bare `list`/`dict`/`set`/`frozenset` has the operand's type arguments (checker.cpp's
        // check_bare_container_isinstance); an operand of another container is none.
        const ClassInterface* ci = find_class_interface(target, ctx_);
        if (target.args.empty() && ci != nullptr && !ci->type_params.empty()) {
            const bool sets = target.name != "list" && target.name != "dict";
            if (have.id.name != target.name && !(sets && (have.id.name == "set" || have.id.name == "frozenset" || have.id.name == "_BaseSet"))) {
                return "false";
            }
            cls.id.args = have.id.args;
        }
        return isa(bare_reference_inner_type(cls, own_.dotted_name, &ctx_));
    }

    // The constructor-argument-order parameter list a call to `ci`'s
    // constructor binds against (mirrors checker.cpp's type_of_constructor_call,
    // whose own `find_method_in_class_or_bases` already walks the chain for
    // S5's type-check of the call: the real `__init__` if present -- own or
    // inherited, same find_inherited_init walk emit_header.cpp/this file use
    // to synthesize the delegating constructor itself -- else the synthesized
    // per-field dataclass signature) -- needed here (not just by S5) so a
    // `None` literal argument can be rendered against the *target*
    // parameter's actual type (nullptr vs std::nullopt; see render_bound_args).
    // A class with no own __init__ must resolve to its inherited one here
    // too, not just at its own ctor's declaration site: S5 already type-
    // checks a call site like `Block(12, ...)` against the inherited
    // signature (it accepts the call), but without this walk, argument
    // binding at the call site itself had no params to bind against,
    // rendering broken/empty arguments despite S5 having accepted the call.
    // `selected_overload` (checker.cpp's choice among an overloaded/union-parameter `__init__`) picks
    // that overload's own parameter list.
    std::vector<ResolvedParam> ctor_param_types(const ClassInterface& ci,
                                                std::optional<size_t> selected_overload = std::nullopt) {
        auto pick = [&](const ResolvedFunction& init) -> const std::vector<ResolvedParam>& {
            return selected_overload.has_value() && *selected_overload < init.overloads.size()
                       ? init.overloads[*selected_overload].params
                       : init.params;
        };
        for (const ResolvedFunction& m : ci.methods) {
            if (m.name == "__init__") return pick(m);
        }
        // A dataclass's own synthesized `__init__` shadows any inherited one, as in CPython, and
        // a subclass inherits it like any other `__init__`.
        const ClassInterface* dataclass_owner = ci.dataclass.present ? &ci : nullptr;
        if (!ci.is_value_type && !(ci.dataclass.present && ci.dataclass.init)) {
            dataclass_owner = inherited_dataclass_ctor_owner(ci, ctx_);
            if (dataclass_owner == nullptr) {
                if (std::optional<ResolvedFunction> inherited = find_inherited_init(ci)) {
                    return pick(*inherited);
                }
            }
        }
        if (dataclass_owner == nullptr) return {};
        return natpy::sema::dataclass_init_params(collect_value_type_fields(*dataclass_owner, ctx_), ci.id);
    }

    // The runtime exception's member `name`, qualified where a field of the exception's class hides it.
    std::string exception_member(const std::optional<ResolvedType>& exc, const std::string& name) {
        const ClassInterface* ci = exc.has_value() ? find_class_interface(exc->id, ctx_) : nullptr;
        if (ci == nullptr) return name;
        const bool hidden = base_holds_field(*ci, name, ctx_) ||
                            std::any_of(ci->fields.begin(), ci->fields.end(),
                                        [&](const ResolvedField& f) { return f.name == name; });
        return hidden ? "NatPy::rt::Exception::" + name : name;
    }

    // `natpy_exception_args(a, b, ...)`: a builtin exception's Python-level `*args`.
    std::string exception_args_expr(const std::vector<TypedNode>& args, size_t first) {
        bool any_spread = false;
        for (size_t i = first; i < args.size(); ++i) any_spread = any_spread || args[i].annotations.is_spread_arg;
        // Two or more arguments go through the chained builder as well: the arguments of one function call have no
        // defined evaluation order (MSVC evaluates them right to left), a chain of `.add(...)` calls does.
        if (any_spread || args.size() - first >= 2) {
            std::string out = "NatPy::rt::NatpyExceptionArgsBuilder{}";
            for (size_t i = first; i < args.size(); ++i) {
                out += (args[i].annotations.is_spread_arg ? ".add_all(" : ".add(") + emit_expr(args[i]) + ")";
            }
            return out + ".finish()";
        }
        std::string out = "NatPy::rt::natpy_exception_args(";
        for (size_t i = first; i < args.size(); ++i) {
            if (i != first) out += ", ";
            out += emit_expr(args[i]);
        }
        return out + ")";
    }

    // A builtin exception's constructor call, as `raise` lowers it: the rendered C++ class (`E`).
    struct BuiltinExceptionConstruction {
        std::string cls;
    };

    // Structural recognition of `raise E(args...)`: `exc` is a `Call` typed as a non-generic exception class whose
    // constructor is a builtin one (exception_ctor_is_builtin: `E` or a subclass declaring no `__init__`), whose
    // callee names that very class (`ValueError(...)`, not a function returning one, a callable local or a
    // `cls(...)`), and which no conversion wraps (the implicit upcast to `BaseException`, the `Exception` runtime
    // root, is the type the raise itself requires, so it carries no annotation here). Everything else keeps
    // the generic `natpy_raise(<expr>)`, which stays correct for any exception-typed expression. Independent of
    // emit_expr, so a hoisted, converted or copied node decides the same way.
    const BuiltinExceptionConstruction* builtin_exception_construction(const TypedNode& exc) {
        raise_ctor_scratch_.reset();
        if (exc.kind != TypedNodeKind::Call || exc.ast == nullptr || !exc.type.has_value() || exc.type->nullable)
            return nullptr;
        if (exc.annotations.stdlib_intrinsic_call.has_value() || exc.annotations.explicit_call_type_args.has_value() ||
            exc.annotations.attr_dunder_call || exc.annotations.conversions.boxes() ||
            exc.annotations.conversions.has(ConversionKind::Variance) || exc.annotations.conversions.has(ConversionKind::ExactCast) ||
            exc.annotations.conversions.has(ConversionKind::Tuple) || exc.annotations.conversions.has(ConversionKind::NoneResult) ||
            exc.annotations.fixed_tuple_method.has_value())
            return nullptr;
        if (exc.annotations.call_binding.has_value() && exc.annotations.call_binding->has_receiver) return nullptr;
        const AstNode* func = exc.ast->child("func");
        if (func == nullptr || func->kind() != "Name") return nullptr;
        const std::string fname = func->string_field("id").value_or("");
        if (receiver_class_for_construction_ != nullptr && fname == receiver_name_) return nullptr;
        TypeId cid = class_id_for_name(fname);
        if (cid.name.empty() && is_builtin_exception_name(fname) && exc.type->id.name == fname &&
            exc.type->id.args.empty()) {
            // One of the runtime-native exceptions (`ValueError`, `IndexError`, ...): no class interface, and emit_call
            // constructs them in a branch of its own (never emit_constructor_call).
            raise_ctor_scratch_ = BuiltinExceptionConstruction{"NatPy::rt::" + fname};
            return &*raise_ctor_scratch_;
        }
        if (cid.name.empty() || cid.module != exc.type->id.module || cid.name != exc.type->id.name ||
            !exc.type->id.args.empty())
            return nullptr;
        const ClassInterface* ci = find_class_interface(cid, ctx_);
        if (ci == nullptr || !ci->type_params.empty() || !exception_ctor_is_builtin(*ci, ctx_)) return nullptr;
        raise_ctor_scratch_ = BuiltinExceptionConstruction{render_class_name(cid)};
        return &*raise_ctor_scratch_;
    }
    std::optional<BuiltinExceptionConstruction> raise_ctor_scratch_;

    // True when evaluating `n` is a plain read the raise site may spell inline (a name, a literal): everything else
    // -- concatenation, formatting, calls -- is built inside the out-of-line helper (natpy_raise_built).
    static bool is_trivial_exception_arg(const TypedNode& n) {
        return n.kind == TypedNodeKind::Name || n.kind == TypedNodeKind::Constant;
    }

    // The arguments of a builtin exception as a lambda returning the `NatpyExceptionArgs` record, so the argument
    // evaluation (left to right, as before) runs inside the out-of-line instantiation.
    std::string exception_args_lambda(const std::vector<TypedNode>& args, size_t first) {
        return "[&]() { return " + exception_args_expr(args, first) + "; }";
    }

    // The out-of-line raise of a builtin exception `E` built from `args[first..]`, as one call at the raise site:
    // `natpy_raise_new<E>(a, b)` when every argument is a plain read; otherwise (concatenation, formatting, calls, a `*spread`)
    // `natpy_raise_built<E>([&] { return natpy_exception_args(...); })`, which builds the arguments inside the
    // cold function. `cls` is the exception's rendered C++ class.
    std::string builtin_exception_raise_text(const BuiltinExceptionConstruction& ctor,
                                             const std::vector<TypedNode>& args, size_t first) {
        const std::string& cls = ctor.cls;
        bool trivial = true;
        for (size_t i = first; i < args.size(); ++i) {
            if (args[i].annotations.is_spread_arg || !is_trivial_exception_arg(args[i])) trivial = false;
        }
        if (!trivial) return "NatPy::rt::natpy_raise_built<" + cls + ">(" + exception_args_lambda(args, first) + ")";
        std::string out = "NatPy::rt::natpy_raise_new<" + cls + ">(";
        for (size_t i = first; i < args.size(); ++i) {
            if (i != first) out += ", ";
            out += emit_expr(args[i]);
        }
        return out + ")";
    }

    std::string emit_constructor_call(const ClassInterface& ci, const TypedNode& node,
                                       const std::map<const AstNode*, const TypedNode*>& by_ast, const TypeId& tid) {
        // The type arguments are the ones the checker gave the call: bound from its arguments against `__init__`'s
        // parameters, or taken from the slot it flows into.
        std::string qname;
        const bool checker_instantiated = !ci.type_params.empty() && node.type.has_value() &&
                                          node.type->id.args.size() == ci.type_params.size();
        if (checker_instantiated) {
            ResolvedType inst = ResolvedType{tid, ci.category};
            inst.id.args = node.type->id.args;
            qname = bare_reference_inner_type(inst, own_.dotted_name, &ctx_);
        } else {
            qname = render_class_name(tid);
        }
        if (exception_ctor_is_builtin(ci, ctx_)) {
            return "NatPy::rt::natpy_make_ref<" + qname + ">(" + exception_args_expr(node.children, 0) + ")";
        }
        std::vector<ResolvedParam> params = ctor_param_types(ci, node.annotations.selected_overload);
        // ctor_param_types's synthesized-dataclass branch (collect_value_type_fields)
        // returns each field's type as declared on the class body, un-substituted
        // (e.g. still the literal type-param `T` in `a: list[T]`/`a: Sequence[T]`) --
        // a PEP-695-generic class's own type params must be substituted through this
        // call's concrete instantiation (an explicit `Pair[int](...)` subscript, or the one the checker inferred) the
        // same way an explicit-call-site-generic ordinary function's params already
        // are (substitute_params), or a bare `[]` argument
        // bound to a `Sequence[T]`/nested-generic field renders the literal,
        // undeclared `T` in its upcast static_cast below.
        const std::vector<TypeId>& class_args = checker_instantiated ? node.type->id.args : tid.args;
        if (!ci.type_params.empty() && !class_args.empty()) {
            params = substitute_params(params, ci.type_params, class_args, ctx_);
        }
        // `qname` already carries this specific instantiation's own generic
        // args (`Box<int64_t>`, computed above) -- reuse it verbatim to
        // qualify the nested `__init____KwOnly` bundle type, rather than
        // re-deriving them the way kwonly_call_struct_type does for an
        // ordinary method call (`__init__`'s own type params are always
        // empty in practice, so kwonly_struct_usage_name never needs to
        // append anything here).
        std::string kw_struct_type =
            has_keyword_only_params(params)
                ? (checker_instantiated && mentions_type_param(node.type->id) ? "typename " : "") + qname +
                      "::" + kwonly_struct_name("__init__")
                : "";
        // A synthesized dataclass constructor's omitted fields take this very instantiation's
        // `__natpy_default_<field>()` helpers (`qname` carries its generic arguments).
        std::string args =
            render_bound_args(node, by_ast, &params, kw_struct_type, &qname);
        if (args.empty() && node.annotations.call_binding.has_value() == false && !node.children.empty()) {
            // No binding plan at all (ci found but no __init__/dataclass
            // recognized -- see checker.cpp's type_of_constructor_call
            // fallback): use raw children in source order, best-effort.
            std::string raw;
            bool first = true;
            for (const TypedNode& c : node.children) {
                if (!first) raw += ", ";
                first = false;
                raw += emit_expr(c);
            }
            args = raw;
        }
        if (ci.is_value_type) return qname + "(" + args + ")";
        // `OSError(errno, strerror, ...)` is the subclass the errno names, as in CPython (exceptions.md §5).
        if (ci.id.module == "builtins" && ci.name == "OSError" && own_.dotted_name != "builtins" && params.size() > 1 &&
            params[0].type.id.name == "int" && node.annotations.call_binding.has_value() &&
            node.annotations.call_binding->emitted_count > 1) {
            return module_namespace("builtins") + "::_new_os_error(" + args + ")";
        }
        // A callable argument has no `object` form for `e.args` to hold: such a class records none.
        const bool records_args = std::none_of(params.begin(), params.end(), [](const ResolvedParam& p) {
            return p.type.id.module.empty() && p.type.id.name == "Callable";
        });
        if (records_args && is_exception_derived_class(ci, ctx_)) {
            // `e.args` holds the positional arguments, the ones a `*args` parameter collects included.
            size_t given = positional_args(node).size();
            const std::optional<size_t> pack = node.annotations.call_binding.has_value()
                                                   ? node.annotations.call_binding->vararg_param_index
                                                   : std::nullopt;
            const bool packed = pack.has_value() && given > *pack;
            if (packed) given = *pack + 1;
            return "NatPy::rt::natpy_make_exception<" + qname + ", " + std::to_string(given) + (packed ? ", true" : "") +
                   ">(" + args + ")";
        }
        // Two-phase Python construction (classes-inheritance.md §4a):
        // `natpy_make_init` allocates the object in its empty state and runs the
        // translated `__init__` on it, as one expression. A class whose
        // construction is a synthesized dataclass field constructor has no
        // `__init__` method to run and stays a one-step `natpy_make_ref`.
        if (constructs_through_init(ci, ctx_)) {
            return "NatPy::rt::natpy_make_init<" + qname + ">(" + args + ")";
        }
        return "NatPy::rt::natpy_make_ref<" + qname + ">(" + args + ")";
    }

    // `tuple(xs)` of a `list` with the tuple's own element type: the list's storage, taken when nothing else holds the
    // list and copied whole otherwise (tuple.md §6). Any other argument goes through `__init__`.
    std::optional<std::string> tuple_from_list(const TypedNode& call) {
        if (call.children.size() != 1 || call.ast == nullptr || call.ast->list("args").size() != 1 ||
            call.type->id.args.size() != 1) {
            return std::nullopt;
        }
        const TypedNode& arg = call.children[0];
        if (!arg.type.has_value() || arg.type->nullable || arg.type->is_generator || arg.type->id.module != "builtins" ||
            arg.type->id.name != "list" || arg.type->id.args != call.type->id.args ||
            call.ast->list("args")[0].as_node().kind() == "Starred") {
            return std::nullopt;
        }
        // The upcast to `__init__`'s nullable parameter is that slot's to spell, and there is none here.
        for (const Conversion& step : arg.annotations.conversions.steps()) {
            if (step.kind != ConversionKind::NullableUpcast) return std::nullopt;
        }
        std::string items = emit_expr(arg);
        // A comprehension's value is a local that only this expression reads.
        if (arg.kind == TypedNodeKind::ListComp && built_ahead(arg)) items = "std::move(" + items + ")";
        return bare_reference_inner_type(*call.type, own_.dotted_name, &ctx_) + "::natpy_from_list(" + items + ")";
    }

    // `params`, when supplied, is the callee's resolved parameter list --
    // used only to fix up a bare `None` literal argument bound to a nullable
    // *value*-type parameter (`x: int | None = ...`), which must render as
    // `std::nullopt`, not `nullptr` (nullability.md §3's OptionalValue
    // routing). Without it (e.g. a constructor call, where the exact
    // ResolvedFunction isn't readily at hand), a None argument always
    // renders as `nullptr` -- correct for every NullableRef-passed
    // parameter, and not observed to matter for the constructor-call sites
    // that omit `params` in this battery.
    // Packs the arguments a `*args` parameter collects into the single
    // `list[T]` value its lowered C++ parameter takes (functions-and-calls.md
    // §8): `NatPy::rt::natpy_make_ref<list<T>>({e1, e2, ...})`, `T` taken from the
    // parameter's own (already list[T]-wrapped) type. `collected` is in
    // call-site order, each entry paired with whether it is a call-site
    // `*expr` spread; a null TypedNode renders as `{}` (the caller had no
    // typed node for that argument). Falls back to `Ref<object>` elements
    // when `param` is null, i.e. the declaring ResolvedParam wasn't available
    // to the caller.
    //
    // `concrete_element_type`, when set, overrides the parameter's own
    // declared per-element type: a generic callee's `*args: T` /
    // `*iterables: Iterable[T]` is shared verbatim by every instantiation and
    // names a bare type parameter that isn't a spellable C++ type at a
    // non-template call site, so checker.cpp's type_and_bind_args infers this
    // call's concrete substitution from the first collected argument instead.
    std::string render_vararg_pack(const ResolvedParam* param,
                                    const std::optional<ResolvedType>& concrete_element_type,
                                    const std::vector<std::pair<const TypedNode*, bool>>& collected) {
        std::string inner = "NatPy::builtins::list<NatPy::rt::Ref<NatPy::rt::object>>";
        std::string elem_type = "NatPy::rt::Ref<NatPy::rt::object>";
        if (param != nullptr) {
            if (param->variadic_element_type.has_value()) {
                const ResolvedType& elem_source =
                    concrete_element_type.has_value() ? *concrete_element_type : *param->variadic_element_type;
                elem_type = cpp_storage_type(elem_source, own_.dotted_name, &ctx_);
                inner = render_class_name(param->type.id) + "<" + elem_type + ">";
            } else {
                inner = bare_reference_inner_type(param->type, own_.dotted_name, &ctx_);
            }
        }
        // Same `self`/`cls` → natpy_self_ref(this) treatment as
        // render_bound_args's positional-arg loop -- a bare `this` cannot
        // initialize a NullableRef<T>/Ref<T>. `None` into a nullable element
        // renders `{}`, which is both `std::nullopt` and an empty NullableRef.
        auto element_text = [&](const TypedNode* n) -> std::string {
            if (n == nullptr) return "{}";
            if (is_bare_self_or_cls_name(*n)) return render_raw_arg(*n);
            if (n->ast != nullptr && is_none_literal(*n->ast)) return elem_type + "{}";
            return upcast_into_marked_slot(generator_into_slot(emit_expr(*n), *n, std::nullopt), *n);
        };
        // A plain element's value is known at this call site, but a spread's
        // isn't -- its element *count* is only known at runtime (it's an
        // arbitrary `Sequence[T]`/`list[T]` value), so it can't join a single
        // `std::initializer_list<...>` literal the way plain elements do.
        bool any_spread = false;
        for (const std::pair<const TypedNode*, bool>& entry : collected) {
            if (entry.second) {
                any_spread = true;
                break;
            }
        }
        if (!any_spread) {
            std::string elems;
            bool first = true;
            for (const std::pair<const TypedNode*, bool>& entry : collected) {
                if (!first) elems += ", ";
                first = false;
                elems += element_text(entry.first);
            }
            return "NatPy::rt::natpy_display<" + inner + ">({" + elems + "})";
        }
        // At least one spread: build the list imperatively instead, appending
        // each collected entry in call-site order -- a plain entry appends
        // its single value, a spread entry appends every element of its
        // sequence value at runtime, as a `*src` of a display does (write_unpack_into).
        std::ostringstream oss;
        oss << "[&] {\n" << ind(1) << "auto __va = NatPy::rt::natpy_make_ref<" << inner << ">();\n";
        for (const std::pair<const TypedNode*, bool>& entry : collected) {
            if (entry.second) {
                if (entry.first != nullptr) {
                    write_unpack_into(oss, *entry.first, entry.first->annotations.spread_item, std::nullopt, "__va->append",
                                      elem_type);
                }
                continue;
            }
            oss << ind(1) << "__va->append(" << element_text(entry.first) << ");\n";
        }
        oss << ind(1) << "return __va;\n}()";
        return oss.str();
    }

    // Renders the `*args` collection argument at parameter index `i` of a
    // bound call, resolving each collected argument's typed node through
    // `by_ast` and handing the result to render_vararg_pack.
    std::string render_vararg_collection(const CallBindingPlan& plan, const std::vector<ResolvedParam>* params,
                                          size_t i, const std::map<const AstNode*, const TypedNode*>& by_ast) {
        const ResolvedParam* param = (params != nullptr && i < params->size()) ? &(*params)[i] : nullptr;
        std::vector<std::pair<const TypedNode*, bool>> collected;
        collected.reserve(plan.vararg_args.size());
        for (size_t idx = 0; idx < plan.vararg_args.size(); ++idx) {
            auto it = by_ast.find(plan.vararg_args[idx]);
            collected.emplace_back(it != by_ast.end() ? it->second : nullptr,
                                    idx < plan.vararg_is_spread.size() && plan.vararg_is_spread[idx]);
        }
        return render_vararg_pack(param, plan.vararg_concrete_element_type, collected);
    }

    // Renders the `**kwargs` collection argument at index `i`:
    std::string render_kwarg_collection(const CallBindingPlan& plan, const std::vector<ResolvedParam>* params,
                                         size_t i, const std::map<const AstNode*, const TypedNode*>& by_ast) {
        std::string inner = "NatPy::builtins::dict<NatPy::rt::Ref<NatPy::builtins::str>, NatPy::rt::Ref<NatPy::rt::object>>";
        std::string val_type = "NatPy::rt::Ref<NatPy::rt::object>";
        if (params != nullptr && i < params->size()) {
            inner = bare_reference_inner_type((*params)[i].type, own_.dotted_name, &ctx_);
            if ((*params)[i].variadic_element_type.has_value()) {
                // See render_vararg_collection: the checker's call-site substitution of
                // a generic callee's/receiver's `**kwargs: V` wins over the declared V.
                const ResolvedType& val_source = plan.kwarg_concrete_value_type.has_value()
                                                     ? *plan.kwarg_concrete_value_type
                                                     : *(*params)[i].variadic_element_type;
                val_type = cpp_storage_type(val_source, own_.dotted_name, &ctx_);
                inner = render_class_name((*params)[i].type.id) + "<NatPy::rt::Ref<NatPy::builtins::str>, " + val_type +
                        ">";
            }
        }
        std::string elems;
        bool first = true;
        for (const auto& [kw_name, a] : plan.kwarg_args) {
            if (!first) elems += ", ";
            first = false;
            auto it = by_ast.find(a);
            std::string value_expr = "{}";
            if (it != by_ast.end()) {
                value_expr = it->second->ast != nullptr && is_none_literal(*it->second->ast) ? val_type + "{}"
                                                                                               : upcast_into_marked_slot(emit_expr(*it->second), *it->second);
            }
            elems += "{" + render_str_literal(kw_name) + ", " + value_expr + "}";
        }
        std::string collected = "NatPy::rt::natpy_display<" + inner + ">({" + elems + "})";
        if (plan.kwarg_spreads.empty()) return collected;
        // `**expr` spreads: each mapping's entries are stored after the named keywords, in call-site order.
        std::string merged = "[&]() { auto __natpy_kw = " + collected + "; ";
        for (const AstNode* spread : plan.kwarg_spreads) {
            auto it = by_ast.find(spread);
            if (it == by_ast.end()) continue;
            merged += "NatPy::rt::natpy_for_each_update_pair<NatPy::rt::Ref<NatPy::builtins::str>, " + val_type + ">(" +
                      emit_expr(*it->second) + ", [&](const NatPy::rt::Ref<NatPy::builtins::str>& __k, const " +
                      val_type + "& __v) { __natpy_kw->__setitem__(__k, __v); }); ";
        }
        return merged + "return __natpy_kw; }()";
    }

    // Renders `n` for use as a hand-written `for (const auto& x : <here>)`
    // range-for source expression (used by the `bytes(iterable)`/
    // `bytearray(iterable)`/`set(iterable)`/`frozenset(iterable)`
    // constructor-call build-up loops below) -- dereferences first when `n`
    // is a real `list[T]`-typed value, exactly like emit_for/
    // emit_comprehension_loops's own matching handling (`list` has its own
    // direct member `begin()`/`end()`, reached through
    // `NatPy::rt::Ref<list<T>>::operator*`).
    // Returns {prologue, range_expr}: when `n` is a real `list[T]`-typed
    // value, `prologue` binds it to a named `auto&&` first (`range_expr`
    // then dereferences that name) -- NOT `*(emit_expr(n))` inline, which
    // would be unsafe when `n` is a prvalue (a list literal, or a call
    // producing a freshly-constructed list): dereferencing a temporary
    // `Ref` directly in a range-init expression discards the `Ref` wrapper
    // as part of that one statement, and under `--no-gc` intrusive
    // refcounting that frees the pointee (refcount hits zero) before the
    // loop body runs -- a real use-after-free (see emit_for's matching,
    // fuller comment). `prologue` is empty (a no-op statement) when no
    // binding is needed. Callers splice `prologue` immediately before the
    // `for (...)` statement that uses `range_expr`, inside the same block.
    // True when `n` is exactly the abstract/interface-typed argument shape
    // write_iterable_loop has to lower through the iterator protocol.
    bool needs_iter_protocol_ctor(const TypedNode& n) {
        if (!n.type.has_value()) return false;
        if (n.type->is_generator) return false;
        if (n.type->category == TypeCategory::Value) return false;
        if (is_builtins_module(n.type->id.module) &&
            (n.type->id.name == "list" || n.type->id.name == "set" || n.type->id.name == "frozenset" ||
             n.type->id.name == "str"))
            return false;
        return true;
    }

    // A loop over the iterable `n` that runs `body` for each element, named `__e`. A builtin container or str is walked
    // through its own `begin()`/`end()`, a generator through its ADL pair; any other reference -- `Iterable[T]`, `dict`, a
    // user class -- through `__iter__()`/`__next__()`/`__value__()`, as emit_for does.
    void write_iterable_loop(std::ostream& out, int indent, const TypedNode& n, const std::string& body) {
        const std::string text = emit_expr(n);
        if (!needs_iter_protocol_ctor(n)) {
            // A generator's type is its element's: never the container it may look like.
            const bool container = n.type.has_value() && !n.type->is_generator && is_builtins_module(n.type->id.module) &&
                                   (n.type->id.name == "list" || n.type->id.name == "set" ||
                                    n.type->id.name == "frozenset" || n.type->id.name == "str");
            std::string range = container ? "*" + text : text;
            if (container && (n.kind != TypedNodeKind::Name || !is_place(n))) {
                const std::string source = fresh_temp_name("__list_src");
                out << ind(indent) << hoist_decl(n) << source << " = " << text << ";\n";
                range = "*" + source;
            }
            out << ind(indent) << "for (const auto& __e : " << range << ") {\n"
                << ind(indent + 1) << body << "\n" << ind(indent) << "}\n";
            return;
        }
        const std::string iterator = fresh_temp_name("__it");
        std::string source = text;
        if (!is_builtin_iterator_type(n.type->id, ctx_)) {
            source = fresh_temp_name("__iter_src");
            out << ind(indent) << hoist_decl(n) << source << " = " << text << ";\n";
            source += "->__iter__()";
        }
        out << ind(indent) << (source == text ? hoist_decl(n) : "auto ") << iterator << " = " << source << ";\n"
            << ind(indent) << "while (" << iterator << "->__next__()) {\n"
            << ind(indent + 1) << "auto __e = " << iterator << "->__value__();\n"
            << ind(indent + 1) << body << "\n" << ind(indent) << "}\n";
    }

    // Monotonically increasing per-emitter counter so nested/sibling
    // IIFE-lambda build-up loops (bytes/bytearray/set/frozenset(iterable))
    // never collide on the same `__list_src` name within one expression.
    std::string fresh_temp_name(const std::string& stem) {
        return stem + std::to_string(temp_name_counter_++);
    }
    int temp_name_counter_ = 0;
    // The one expression whose value nothing reads -- an expression statement, a `-> None` function's
    // `return <call>`, a `-> None` lambda body: a call of a `-> None` function there stays the bare `void`
    // call. Anywhere else its value is None (emit_expr_inner's Call case).
    const TypedNode* discarded_value_node_ = nullptr;

    // True iff `node` is exactly a bare `self`/`cls` Name expression -- used
    // to decide whether an argument position needs the NatPy::rt::natpy_self_ref(this)
    // adoption path (see emit_name's doc comment for the full rationale;
    // this is the argument-passing counterpart).
    bool is_bare_self_or_cls_name(const TypedNode& node) const {
        if (node.kind != TypedNodeKind::Name || node.ast == nullptr) return false;
        if (receiver_name_.empty()) return false;
        std::string id = node.ast->string_field("id").value_or("");
        return id == receiver_name_;
    }

    // An argument of `print`, whose `*src` prints its items.
    std::string emit_printed_arg(const TypedNode& n) {
        return n.annotations.is_spread_arg ? "NatPy::rt::natpy_spread(" + emit_expr(n) + ")" : emit_expr(n);
    }

    // `n` and the `.` or `->` a member of it is reached through.
    std::string emit_member_prefix(const TypedNode& n) {
        const std::string text = emit_receiver_expr(n);
        return text + (text == "this" ? "->" : member_operator(n));
    }

    static const char* member_operator(const TypedNode& n) {
        return n.type.has_value() && n.type->category == TypeCategory::Value ? "." : "->";
    }

    // `n`, the value whose field a statement stores into, where it lives: an element of a list or dict is reached in
    // its container, which `getitem` would copy out of.
    std::string emit_place(const TypedNode& n) {
        const bool value = n.type.has_value() && n.type->category == TypeCategory::Value && !n.type->nullable;
        if (!value || n.children.empty() || !n.children[0].type.has_value() || hoisted_expr_text_.count(&n) != 0) {
            return emit_receiver_expr(n);
        }
        const TypeId& base = n.children[0].type->id;
        if (n.kind == TypedNodeKind::Subscript && n.children.size() == 2 && is_builtins_module(base.module) &&
            (base.name == "list" || base.name == "dict")) {
            const std::string key = base.name == "list" ? emit_native_index_key(n.children[1]) : render_raw_arg(n.children[1]);
            return emit_receiver_expr(n.children[0]) + "->natpy_slot(" + key + ")";
        }
        if (n.kind == TypedNodeKind::Attribute && n.annotations.field_access && n.ast != nullptr &&
            n.children[0].type->category == TypeCategory::Value && !is_bare_self_or_cls_name(n.children[0])) {
            return emit_place(n.children[0]) + "." + cpp_safe_identifier(n.ast->string_field("attr").value_or(""));
        }
        return emit_receiver_expr(n);
    }

    // `n` as what `.`/`->` follows: a bare `self`/`cls` is the raw `this`, of a value type too.
    // `self`, read where `isinstance(self, C)` may have narrowed it, as a raw pointer and as a handle.
    std::string self_pointer(const TypedNode& self) {
        return self.annotations.narrowed_from.has_value() ? emit_expr_inner(self) : "this";
    }
    std::string self_handle(const TypedNode& self) { return "NatPy::rt::natpy_self_ref(" + self_pointer(self) + ")"; }

    std::string emit_receiver_expr(const TypedNode& n) {
        std::string text = emit_operand(n);
        if (reaches_member_by_shape(n.type)) return "NatPy::rt::natpy_member_access(" + text + ")";
        return text == "(*this)" && is_bare_self_or_cls_name(n) ? "this" : text;
    }

    const natpy::sema::ResolvedTypeParam* type_param_decl(const std::optional<ResolvedType>& t) const {
        if (!t.has_value() || !t->is_type_param) return nullptr;
        auto it = ctx_.active_type_param_decls.find(t->id.name);
        return it != ctx_.active_type_param_decls.end() ? &it->second : nullptr;
    }

    // Whether `t` is a type parameter that also admits value types, whose members `.` reaches where a handle takes `->`: a
    // Protocol or value-type bound, a constraint set naming a value type.
    bool reaches_member_by_shape(const std::optional<ResolvedType>& t) const {
        const natpy::sema::ResolvedTypeParam* tp = type_param_decl(t);
        if (tp == nullptr) return false;
        if (tp->bound.has_value()) {
            const ClassInterface* bound = find_class_interface(tp->bound->id, ctx_);
            return bound != nullptr && (bound->is_protocol || bound->is_value_type);
        }
        return std::any_of(tp->constraints.begin(), tp->constraints.end(),
                           [](const ResolvedType& c) { return c.category == TypeCategory::Value; });
    }

    // How a type parameter's declaration says its attribute `attr` is stored: a property of every admissible class, a
    // field of every one, or either.
    enum class ParamMember { Field, Property, Either };
    ParamMember param_member(const std::optional<ResolvedType>& t, const std::string& attr) const {
        const natpy::sema::ResolvedTypeParam* tp = type_param_decl(t);
        if (tp == nullptr) return ParamMember::Field;
        std::vector<ResolvedType> declared = tp->constraints;
        if (tp->bound.has_value()) declared.push_back(*tp->bound);
        size_t properties = 0;
        for (const ResolvedType& d : declared) {
            const ClassInterface* ci = find_class_interface(d.id, ctx_);
            std::vector<std::string> visited;
            if (ci == nullptr || !find_property_in_class_or_bases(*ci, attr, visited)) continue;
            // A class satisfies a Protocol's property with a plain field too.
            if (ci->is_protocol) return ParamMember::Either;
            ++properties;
        }
        return properties == 0 ? ParamMember::Field : properties == declared.size() ? ParamMember::Property : ParamMember::Either;
    }

    // Renders `n` as a value STORED into a slot of its own -- a container
    // display element/key/value, a tuple slot, a comprehension element, a
    // ternary/`and`/`or` arm, a lambda's result, a plain assignment's RHS.
    // Bare `self`/`cls` lowers to the raw receiver pointer (emit_name), which
    // only serves as a `->` receiver: a reference-class one is adopted into a
    // real `Ref<T>` handle (natpy_self_ref, object.h -- see emit_name's doc
    // comment) and a `@value_type` one dereferenced, then
    // boxed when the checker marked the slot `object`. Everything else is
    // plain emit_expr.
public:
    // One default value (`typed.default_values`) as a single C++ expression converted into `target`'s storage,
    // spelled like a `return` of that value.
    std::string render_default_value(const TypedDefault& def, const ResolvedType& target) {
        const TypedNode& value = def.value;
        std::string cpp_type = cpp_storage_type(target, own_.dotted_name, &ctx_);
        if (value.type.has_value() && value.type->is_generator) {
            return generator_into_slot(emit_stored_value_expr(value), value, target);
        }
        // A default is not inside any function, so a lambda in it may not have a capture-default (and has nothing
        // to capture).
        return strip_capture_default(upcast_ref_into_nullable(emit_stored_value_expr(value), value.type, cpp_type,
                                                              already_at_slot_type(value)));
    }

private:
    // A module function's name in a `Callable` slot, when its C++ signature is not the slot's (a borrowed parameter).
    std::optional<std::string> stored_function(const TypedNode& n) {
        if (n.kind != TypedNodeKind::Name || n.ast == nullptr || n.annotations.selected_overload_value.has_value()) {
            return std::nullopt;
        }
        const std::string id = n.ast->string_field("id").value_or("");
        std::string call_prefix;
        const ResolvedFunction* fn = is_declared(id) ? nullptr : find_free_function_for_value(id, call_prefix);
        if (fn == nullptr || n.annotations.function_value_arity.has_value() ||
            !free_function_needs_callable_adapter(*fn, /*target_nullable=*/false)) {
            return std::nullopt;
        }
        return emit_function_value_adapter(*fn, call_prefix, false, std::nullopt);
    }

    std::string emit_stored_value_expr(const TypedNode& n) {
        // One the checker converts (`f` returning a `str` into a `Callable[..., object | None]`) goes through emit_expr.
        if (n.annotations.conversions.empty()) {
            if (std::optional<std::string> function = stored_function(n)) return *function;
        }
        if (!is_bare_self_or_cls_name(n) || !n.type.has_value()) return emit_expr(n);
        std::string text = n.type->category == TypeCategory::Value ? "(*this)" : self_handle(n);
        if (n.annotations.conversions.has(ConversionKind::Box)) text = wrap_box(text, n.type);
        return text;
    }

    // The slot type `value` was viewed at where it is built: by its own variance conversion, or by those of a
    // conditional value's branches, which are converted one by one.
    static const ResolvedType* converted_slot_type(const TypedNode& value) {
        if (value.annotations.conversions.has(ConversionKind::Variance)) {
            return value.annotations.conversions.target(ConversionKind::Variance);
        }
        if (value.kind != TypedNodeKind::IfExp && value.kind != TypedNodeKind::BoolOp) return nullptr;
        for (size_t i = value.kind == TypedNodeKind::IfExp ? 1 : 0; i < value.children.size(); ++i) {
            if (const ResolvedType* t = converted_slot_type(value.children[i])) return t;
        }
        return nullptr;
    }
    // `text`, the emitted `value`, brought to the class of the nullable slot the checker found it flows into.
    std::string upcast_into_marked_slot(const std::string& text, const TypedNode& value) const {
        const ResolvedType* slot = value.annotations.conversions.target(ConversionKind::NullableUpcast);
        if (slot == nullptr) return text;
        return upcast_ref_into_nullable(text, value.type, cpp_storage_type(*slot, own_.dotted_name, &ctx_));
    }

    static bool already_at_slot_type(const TypedNode& value) { return converted_slot_type(value) != nullptr; }

    // When both types are Ref<...> and arg_type derives from param_type,
    // wraps expr_text in a static_cast so C++ template argument deduction
    // succeeds (the langage does not consider implicit conversions).
    // Returns expr_text unchanged otherwise.
    //
    // `already_converted` is true when `expr_text` is wrap_variance_view's
    // own output (ConversionKind::Variance, generic-variance.md):
    // that already IS the real, upcast-legal `Ref<param_type-shaped-view>`
    // this function would otherwise try to derive on its own -- this
    // function's own `find_concrete_base` has no notion of variance and
    // would derive the *argument's* own base instantiation
    // (`_Iterable<Cat>`), not the differently-parameterized target the view
    // was built for (`_Iterable<Animal>`), so applying it on top would
    // static_cast to the wrong, unrelated type.
    std::string maybe_upcast_arg(const std::string& expr_text, const ResolvedType& arg_type,
                                  const ResolvedType& param_type, bool already_converted = false) const {
        // A generator is already the `Iterable`/`Iterator` handle of its elements (generator_into_slot).
        if (already_converted || arg_type.is_generator) return expr_text;
        // Only applicable for Ref<T> → Ref<Base> upcasts where both sides
        // are reference-category types (Reference or Interface).
        auto is_ref_category = [](TypeCategory c) { return c == TypeCategory::Reference || c == TypeCategory::Interface; };
        if (!is_ref_category(arg_type.category) || !is_ref_category(param_type.category)) {
            return expr_text;
        }
        // A nullable source is a NullableRef<U>, not a Ref<U>: wrapping it in
        // `static_cast<Ref<Base>>(...)` would not compile. NullableRef<U> ->
        // NullableRef<Base> is already a single implicit conversion, and a
        // nullable value can never be bound to a non-nullable Ref<Base>
        // parameter (sema rejects that earlier), so leave it untouched.
        if (arg_type.nullable) {
            return expr_text;
        }
        if (arg_type.id.module == param_type.id.module && arg_type.id.name == param_type.id.name) {
            return expr_text;
        }

        // The hierarchy of the runtime's own exception classes is by name: they have no interface, and what derives from
        // one reaches its bases through it.
        if (!arg_type.is_none_marker && param_type.id.module.empty() && is_builtin_exception_name(param_type.id.name)) {
            return "static_cast<NatPy::rt::Ref<" + bare_reference_inner_type(param_type, own_.dotted_name, &ctx_) + ">>(" +
                   expr_text + ")";
        }
        const ClassInterface* arg_ci = find_class_interface(arg_type.id, ctx_);
        if (!arg_ci) return expr_text;

        // A still-uninstantiated container argument (an empty `[]`/`{}`
        // literal's own `node.type->id.args` stays empty -- retarget_empty_
        // container_literal (checker.cpp) only retargets it against a
        // same-named list/set/dict target, not an abstract base like
        // `Sequence[T]`) has no element-type args of its own to derive a
        // concrete base from: find_concrete_base below would substitute
        // `arg_ci`'s own type param from an empty `arg_type.id.args`, which
        // leaves it unresolved and renders as the literal, undeclared `T`.
        // The parameter's own (already call-site-substituted) type is both
        // safe to cast straight to -- an empty container has no elements
        // that could disagree with it -- and the only concrete type
        // available here, so use it directly instead of deriving a base
        // through the argument.
        if (arg_type.id.args.empty() && !param_type.is_type_param && !mentions_type_param(param_type.id)) {
            std::string inner = bare_reference_inner_type(param_type, own_.dotted_name, &ctx_);
            return "static_cast<NatPy::rt::Ref<" + inner + ">>(" + expr_text + ")";
        }

        std::set<std::string> visited;
        auto concrete_base = find_concrete_base(*arg_ci, param_type.id.name, arg_type.id.args, visited);
        if (!concrete_base) return expr_text;

        ResolvedType cast_resolved{*concrete_base, TypeCategory::Reference};
        std::string inner = bare_reference_inner_type(cast_resolved, own_.dotted_name, &ctx_);
        // Already converted by the expression's own lowering.
        if (expr_text.starts_with("NatPy::rt::Ref<" + inner + ">(")) return expr_text;
        return "static_cast<NatPy::rt::Ref<" + inner + ">>(" + expr_text + ")";
    }

    // C++ applies at most one user-defined conversion per implicit sequence,
    // so a `Ref<Derived>` value (a non-nullable strict-subclass reference)
    // cannot reach a `Base | None` slot (`NullableRef<Base>`) on its own: it
    // would need Ref<Derived> -> Ref<Base> -> NullableRef<Base>. When the
    // rendered target type `cpp_target_type` is a `NullableRef<...>` and the
    // source is such a value, wrap `expr_text` in an explicit
    // `NatPy::rt::Ref<Base>( ... )` so only the final Ref<Base> ->
    // NullableRef<Base> step stays implicit. Used by the copy-initializer
    // (`b: Base | None = Derived()`) and `return` paths; call-argument
    // passing already gets the equivalent through maybe_upcast_arg.
    //
    // No-op unless the target is nullable-reference-shaped and the source is
    // a non-nullable reference/interface value of a *different* class: a
    // nullable source (NullableRef<U> -> NullableRef<Base>) already converts
    // in one step, a bare `None` (`nullptr`) must not be fed to Ref<Base>'s
    // deleted nullptr constructor, and an unrelated class still fails to
    // compile inside `Ref<Base>{...}` (preserving operators-dunders.md §8's
    // "no common ancestor" rejection).
    // `already_converted` is true when `expr_text` is wrap_variance_view's own output
    // (ConversionKind::Variance): that call already produced the exact, correctly-
    // nullable target handle (variance.h's own `is_nullable_lift_case_v`/`is_nullable_to_
    // nullable_case_v` realize the lift together with the view/box/promotion in one step) --
    // `src`'s own (pre-conversion, still non-nullable) class identity has nothing further to
    // contribute here, and re-deriving `base_inner`/`src_inner` from it would wrap the
    // already-nullable, already-correctly-classed result in a second, bogus `Ref<...>(...)`
    // built from the SOURCE's own (now-stale) class -- the same "no double conversion" carve-out
    // `maybe_upcast_arg`'s own `already_converted` parameter exists for.
    std::string upcast_ref_into_nullable(const std::string& expr_text,
                                          const std::optional<ResolvedType>& src,
                                          const std::string& cpp_target_type,
                                          bool already_converted = false) const {
        static constexpr std::string_view kPrefix = "NatPy::rt::NullableRef<";
        if (already_converted) return expr_text;
        // A None-typed value is already the null `object | None` storage (cpp_storage_type).
        if (!src.has_value() || src->nullable || src->is_none_marker) return expr_text;
        // A type-param placeholder's `category` is a harmless default, never
        // consulted for its real shape (types.h's ResolvedType::is_type_param
        // comment) -- the concrete instantiation may in fact be nullable
        // (e.g. `V = str | None`), in which case wrap_box/natpy_to_object already
        // produced the correctly-nullable handle and this class-hierarchy
        // upcast (meant for a genuine non-nullable Derived -> Base step)
        // must not re-wrap it in a hardcoded non-nullable Ref<Base>(...).
        if (src->is_type_param) return expr_text;
        if (src->category != TypeCategory::Reference && src->category != TypeCategory::Interface) return expr_text;
        if (expr_text == "nullptr") return expr_text;
        if (cpp_target_type.size() <= kPrefix.size() + 1) return expr_text;
        if (cpp_target_type.compare(0, kPrefix.size(), kPrefix.data()) != 0) return expr_text;
        if (cpp_target_type.back() != '>') return expr_text;
        std::string base_inner =
            cpp_target_type.substr(kPrefix.size(), cpp_target_type.size() - kPrefix.size() - 1);
        std::string src_inner =
            bare_reference_inner_type(*src, own_.dotted_name, &ctx_);
        if (src_inner == base_inner) return expr_text;  // same class: Ref<Base> -> NullableRef<Base> is one step
        return "NatPy::rt::Ref<" + base_inner + ">(" + expr_text + ")";
    }

    // Recursively walks ci.bases looking for a class named target_name.
    // Returns the concrete TypeId with type params substituted.
    std::optional<TypeId> find_concrete_base(const ClassInterface& ci, const std::string& target_name,
                                              const std::vector<TypeId>& concrete_args,
                                              std::set<std::string>& visited) const {
        std::string key = canonical_type_id(ci.id);
        if (visited.count(key)) return std::nullopt;
        visited.insert(key);

        for (const ResolvedBase& base : ci.bases) {
            if (base.id.name == target_name) {
                TypeId result = base.id;
                for (auto& arg : result.args) {
                    arg = concrete_type_for_param(arg, ci.type_params, concrete_args);
                }
                return result;
            }
            if (const ClassInterface* base_ci = find_class_interface(base.id, ctx_)) {
                std::vector<TypeId> base_concrete;
                for (const auto& arg : base.id.args) {
                    base_concrete.push_back(concrete_type_for_param(arg, ci.type_params, concrete_args));
                }
                auto sub = find_concrete_base(*base_ci, target_name, base_concrete, visited);
                if (sub) return sub;
            }
        }
        return std::nullopt;
    }

    // If `type` is a type-param placeholder, substitutes the concrete arg.
    static TypeId concrete_type_for_param(const TypeId& type,
                                           const std::vector<ResolvedTypeParam>& type_params,
                                           const std::vector<TypeId>& concrete_args) {        if (type.is_type_param) {
            for (size_t i = 0; i < type_params.size() && i < concrete_args.size(); ++i) {
                if (type.name == type_params[i].name) {
                    return concrete_args[i];
                }
            }
        }
        return type;
    }

    // Finds whether `attr` is a property on `ci` or any of its bases
    // (recursively), matching how the type system resolves an inherited
    // property (bases provide methods the same way, and a property's
    // accessor -- __natpy_get_*/__natpy_set_*/__natpy_del_* -- is a normal
    // inherited C++ member). `visited` guards against cycles in the base
    // graph. Used by the instance-property get/set/delete codegen paths.
    const natpy::sema::PropertyInfo* find_property_in_class_or_bases(const ClassInterface& ci,
                                                                     const std::string& attr,
                                                                     std::vector<std::string>& visited) const {
        for (const auto& p : ci.properties) {
            if (p.name == attr) return &p;
        }
        std::string self_key = canonical_type_id(ci.id);
        for (const auto& b : ci.bases) {
            if (std::find(visited.begin(), visited.end(), self_key) != visited.end()) continue;
            if (const ClassInterface* bci = find_class_interface(b.id, ctx_)) {
                visited.push_back(self_key);
                if (const auto* p = find_property_in_class_or_bases(*bci, attr, visited)) return p;
                visited.pop_back();
            }
        }
        return nullptr;
    }

    // The type of the bundle a call passes; `implied` when the callee is one function whose template arguments,
    // if any, the call spells: its parameter gives the braces their type.
    struct KwBundle {
        std::string type;
        bool implied = false;
        KwBundle(std::string t = "", bool i = false) : type(std::move(t)), implied(i) {}
        bool empty() const { return type.empty(); }
    };

    // Whether a call to `fn` (a method of `ci`, or a free function when
    // `ci == nullptr`) should render its keyword-only arguments bundled into
    // the synthesized struct (functions-and-calls.md's keyword-only-
    // parameter section) rather than individually -- must agree with the
    // declaration-side decision (emit_header.cpp's render_params /
    // emit_source.cpp's render_params_defs call sites) whenever it says a
    // bundle exists at all (i.e. `has_keyword_only_params`); this call site
    // itself never needs to know whether `fn` (or a method's own extra type
    // params) is generic, unlike the declaration side. When `fn`'s own type
    // parameters are actually referenced by a keyword-only parameter's type
    // (kwonly_struct_relevant_type_params), the bundle struct is itself a
    // template -- this call site can't spell its arguments explicitly (an
    // ordinary/explicit-generic call site has no in-scope name for the
    // callee's own type parameter to write here), so the struct type is
    // spelled bare here regardless, relying on C++20 aggregate CTAD to
    // deduce the struct's own template arguments from the literal's actual
    // field values (render_kwonly_struct_literal) -- a self-contained
    // deduction, independent of and prior to `fn`'s own template argument
    // deduction for this whole call.
    // `qualifier`, when `ci == nullptr` (a free function): the namespace
    // qualifier to prefix the struct type name with, e.g.
    // `module_namespace(imp.module) + "::"` for a free function imported
    // from another module -- the struct type is a plain namespace-scope
    // declaration alongside the function itself, not something a same-name
    // `using` import for the *function* also pulls in, so a cross-module
    // call needs it spelled out explicitly. Leave empty for a same-module
    // free function (no qualifier needed). Ignored when `ci != nullptr` --
    // a method's struct is nested inside its own class (`ci->name + "::"`)
    // regardless of which module the call site lives in, since the class
    // itself is already reachable there via its own `#include`.
    // `recv_id`: for a method call (`ci != nullptr`), the receiver's own
    // concrete resolved TypeId (carrying real generic arguments, e.g.
    // `Box[int]`) -- `ci->id` itself is the bare declaration id (no args),
    // so a generic class's own instantiation args must come from here
    // instead, appended via render_generic_args to spell `Box<int64_t>::`
    // rather than an incomplete bare `Box::`. Left null for a non-generic
    // class (render_generic_args then contributes nothing).
    KwBundle kwonly_call_struct_type(const ResolvedFunction* fn, const ClassInterface* ci,
                                     const std::string& qualifier = "", const TypeId* recv_id = nullptr,
                                     bool type_args_spelled = false) {
        if (fn == nullptr) return {};
        if (!has_keyword_only_params(fn->params)) return {};
        bool nested_in_generic_class = ci != nullptr && !ci->type_params.empty();
        if (kwonly_struct_bundle_disqualified(fn->type_params, fn->params, nested_in_generic_class)) return {};
        // qualified_class_name (not the bare `ci->name`) so a cross-module
        // method call qualifies with the owning module's namespace too
        // (`NatPy::<module>::ClassName::method__KwOnly`), matching however
        // the receiver/class itself is already spelled at this call site.
        std::string q;
        bool dependent = false;
        if (ci != nullptr) {
            q = qualified_class_name(ci->id, own_.dotted_name, &ctx_);
            if (recv_id != nullptr) {
                q += render_generic_args(*recv_id, own_.dotted_name, &ctx_);
                dependent = mentions_type_param(*recv_id);
            }
            q += "::";
        } else {
            q = qualifier;
        }
        // A qualifier that depends on the enclosing generic function's/
        // method's own template parameter (e.g. `list<T>::` inside
        // `sorted[T]`'s own body) needs a leading `typename` to parse as a
        // type rather than a value in this expression context -- but only
        // then: an unconditional `typename` is rejected on a manifestly
        // non-dependent qualifier (a concrete `list<int64_t>::` reached
        // from inside some unrelated generic body, say).
        const ClassLookup lookup = [this](const TypeId& id) { return find_class_interface(id, ctx_); };
        // Two bases' methods of the name each take a bundle of their own.
        bool two_bundles = false;
        if (ci != nullptr) {
            for (const TypeId& id : natpy::sema::class_mro(ci->id, lookup)) {
                const ClassInterface* c = lookup(id);
                if (c == nullptr || c->bases.size() < 2) continue;
                for (const natpy::sema::InheritedChoice& choice : natpy::sema::inherited_choices(*c, lookup)) {
                    two_bundles = two_bundles || choice.name == fn->name;
                }
            }
        }
        const bool implied =
            !two_bundles && (fn->type_params.empty() || type_args_spelled) && fn->overloads.empty() && !fn->is_overload;
        return {(dependent ? "typename " : "") + q + kwonly_struct_name(fn->name), implied};
    }

    // What a call passes for the defaulted parameter `p` it leaves out ahead of one it gives, since C++ has no way to skip
    // an argument. `dataclass_qualifier`: the constructed dataclass, whose field `p` is.
    std::string omitted_argument(const TypedNode& call, const ResolvedParam& p, const std::string* dataclass_qualifier) {
        if (p.dataclass_default_owner.has_value() && dataclass_qualifier != nullptr) {
            return *dataclass_qualifier + "::" + dataclass_default_helper_name(p.name) + "()";
        }
        if (p.dataclass_default_owner.has_value() || p.default_expr == nullptr) {
            return render_default_value_expr(p, own_.dotted_name, &ctx_, /*at_call=*/true);
        }
        const bool none = is_none_literal(*p.default_expr);
        if ((none || p.should_hoist_default) && (p.type.is_type_param || mentions_type_param(p.type.id))) {
            // `{}`, the null of any handle, leaves the callee's template arguments to the other arguments, where a
            // `nullptr` would not match a `std::optional<...<T>>`; a constructor's class already names its own.
            if (!call.annotations.constructs_class) return "{}";
            if (none) return "NatPy::rt::natpy_none";
        }
        return p.should_hoist_default ? std::string("nullptr") : render_default_value_expr(p, own_.dotted_name, &ctx_, /*at_call=*/true);
    }

    // `kwonly_struct_type`: non-empty when the callee bundles its keyword-only parameters (kwonly_call_struct_type, above),
    // which then leave their own positions for one trailing bundle.
    std::string render_bound_args(const TypedNode& node, const std::map<const AstNode*, const TypedNode*>& by_ast,
                                   const std::vector<ResolvedParam>* params = nullptr,
                                   const KwBundle& kwonly_struct_type = {},
                                   const std::string* dataclass_default_qualifier = nullptr) {
        std::string args;
        if (!node.annotations.call_binding.has_value()) return args;
        const CallBindingPlan& plan = *node.annotations.call_binding;
        // When a trailing keyword-only bundle struct will be appended below,
        // every positional-or-keyword parameter ahead of the keyword-only
        // block must still be emitted -- filled with its own C++ default
        // when this call site omitted it -- so the struct always lands in
        // the final argument position. `plan.emitted_count` trims the
        // trailing run of omitted defaulted params (binding.h), which for a
        // `def f(a, b="", *, kw=...)` call that passes neither `b` nor any
        // keyword-only argument would otherwise leave the struct sitting in
        // `b`'s positional slot and fail to convert.
        size_t effective_count = plan.emitted_count;
        const bool gives_bundle =
            !kwonly_struct_type.empty() && params != nullptr && needs_kwonly_bundle(plan, *params);
        if (gives_bundle) {
            for (size_t i = 0; i < params->size(); ++i) {
                if ((*params)[i].kind == natpy::frontend::ParamKind::KeywordOnly) {
                    if (i > effective_count) effective_count = i;
                    break;
                }
            }
        }
        bool first = true;
        for (size_t i = 0; i < effective_count && i < plan.args_in_param_order.size(); ++i) {
            if (!kwonly_struct_type.empty() && params != nullptr && i < params->size() &&
                (*params)[i].kind == natpy::frontend::ParamKind::KeywordOnly) {
                continue;  // bundled into the trailing struct argument, below
            }
            if (!first) args += ", ";
            first = false;

            if (plan.vararg_param_index.has_value() && i == *plan.vararg_param_index) {
                args += render_vararg_collection(plan, params, i, by_ast);
                continue;
            }
            if (plan.kwarg_param_index.has_value() && i == *plan.kwarg_param_index) {
                args += render_kwarg_collection(plan, params, i, by_ast);
                continue;
            }

            const AstNode* a = plan.args_in_param_order[i];
            if (a == nullptr) {
                args += omitted_argument(node, (*params)[i], dataclass_default_qualifier);
                continue;
            }
            // An explicit `None` argument takes the spelling the parameter's
            // own storage wants (`none_literal_for`): a type parameter -- bare
            // (`list[int | None].append(None)`) or nullable (`T | None`) --
            // takes `natpy_none`, which converts to whichever nullable storage
            // `T` substitutes to; an `OptionalValue` parameter takes
            // `std::nullopt`. Without this the literal would fall through to
            // the generic argument path below, which renders the *argument's*
            // own (nonsensical, `None`-typed) `cpp_storage_type`.
            if (params != nullptr && i < params->size() && is_none_literal(*a) &&
                ((*params)[i].passing == ParamPassing::OptionalValue || (*params)[i].type.is_type_param ||
                 (is_optional_storage((*params)[i].type) && (*params)[i].type.id.name != "_NoneType"))) {
                args += none_literal_for((*params)[i].type);
                continue;
            }
            auto it = by_ast.find(a);
            if (it == by_ast.end()) throw std::logic_error("an argument on line " + std::to_string(a->span().line.value_or(0)) + " has no typed node");
            const TypedNode& arg_node = *it->second;
            // Passing bare `self`/`cls` into a NatPy::rt::Ref<T>/NatPy::rt::NullableRef<T>-typed
            // parameter (functions-and-calls.md's argument-passing rules,
            // value-vs-reference.md §4's ParamPassing table) needs the same
            // this-to-NatPy::rt::Ref<T> adoption `return self` needs -- see
            // natpy_self_ref's doc comment (object.h). `passing ==
            // ConstRef`/`ByValue`/`OptionalValue` are value-typed targets
            // where a bare `self`/`cls` could never type-check in the first
            // place, so they are deliberately excluded here.
            // A *borrowed* slot (refcount elision, S5.5 Phase 4) takes a
            // non-owning `T*`, which bare `this` already is -- adopting it
            // into a Ref<T> here would not even convert. That case falls
            // through to the borrowed_slot branch below.
            if (params != nullptr && i < params->size() && is_bare_self_or_cls_name(arg_node) &&
                !(arg_node.type.has_value() && arg_node.type->category == TypeCategory::Value) &&
                (*params)[i].ownership != natpy::sema::ParamOwnership::Borrowed &&
                ((*params)[i].passing == ParamPassing::Ref || (*params)[i].passing == ParamPassing::NullableRef)) {
                // A `NullableRef<Base>` slot takes a `Ref<Base>`, not the `Ref<Derived>` self adopts as.
                args += upcast_ref_into_nullable(self_handle(arg_node), arg_node.type,
                                                 cpp_storage_type((*params)[i].type, own_.dotted_name, &ctx_));
                continue;
            }
            // Refcount elision (S5.5 Phase 4): a borrowed parameter slot
            // takes a non-owning T*. An owning Ref<T> (lvalue local/param, or
            // a prvalue whose temp outlives the full call expression) yields
            // one via operator->; `self` and a borrowed T* local/param are
            // already one; None becomes nullptr. No `std::move` here -- a
            // borrowed slot never takes ownership, so the caller's handle
            // stays live.
            bool borrowed_slot = params != nullptr && i < params->size() &&
                                 (*params)[i].ownership == natpy::sema::ParamOwnership::Borrowed &&
                                 ((*params)[i].passing == ParamPassing::Ref ||
                                  (*params)[i].passing == ParamPassing::NullableRef);
            if (borrowed_slot) {
                std::string arg_text;
                if (arg_node.annotations.conversions.has(ConversionKind::Tuple) ||
                    arg_node.annotations.conversions.has(ConversionKind::Variance) || arg_node.annotations.iterates_genexpr) {
                    // The converted object (a sequence, a view) is owned by its temporary until the call returns.
                    arg_text = "(" + emit_expr(arg_node) + ").get()";
                } else if (is_bare_self_or_cls_name(arg_node)) {
                    arg_text = self_pointer(arg_node);
                } else if (arg_node.ast != nullptr && is_none_literal(*arg_node.ast)) {
                    arg_text = "nullptr";
                } else if (arg_node.annotations.conversions.has(ConversionKind::NoneToSlot)) {
                    arg_text = with_prelude(
                        arg_node, [&] { return "((void)(" + emit_expr_inner(arg_node) + "), nullptr)"; });
                } else if (const Operand::Temporary held = temporary_of(arg_node); held != Operand::Temporary::None) {
                    arg_text = with_prelude(arg_node, [&] { return emit_expr_inner(arg_node); }) +
                               (held == Operand::Temporary::Borrowed ? "" : ".get()");
                } else if (arg_node.kind == TypedNodeKind::Name && arg_node.ast != nullptr &&
                           !arg_node.annotations.narrowed_from.has_value() && !names_class_value(arg_node)) {
                    std::string id = arg_node.ast->string_field("id").value_or("");
                    if (arg_node.annotations.pin_read) {
                        // A module variable the call may rebind (S5.8): the pointer comes from an owning copy.
                        arg_text = "NatPy::rt::natpy_copy(" + resolved_name(id) + ").get()";
                    } else {
                        arg_text = is_borrowed(id) ? resolved_name(id) : (resolved_name(id) + ".get()");
                    }
                } else if (arg_node.annotations.pin_read) {
                    // A field the call may store into (S5.8): the pointer comes from an owning copy that lives until
                    // the full-expression ends.
                    const std::string read = with_prelude(arg_node, [&] { return emit_expr_inner(arg_node); });
                    arg_text = "NatPy::rt::natpy_copy(" + read + ").get()";
                } else {
                    std::string inner_text = with_prelude(arg_node, [&] { return emit_expr_inner(arg_node); });
                    // A narrowed/deferred NullableRef local is passed on as its raw pointer, null-checked, without
                    // the retaining `unwrap()` temporary.
                    auto lent = lent_.find(&arg_node);
                    arg_text = lent != lent_.end() ? lent->second : "(" + inner_text + ").get()";
                }
                args += arg_text;  // the next iteration prepends ", "
                continue;
            }

            std::string arg_text;
            arg_text = emit_expr(arg_node);
            // A bare free-function reference passed directly as an argument
            // into a Callable-typed parameter (`apply_to_elem(describe,
            // ...)`): `emit_expr` above has no expected-annotation AST
            // to consult here (unlike emit_ann_assign's LHS annotation), so
            // it fell straight through emit_name's plain resolved_name(id)
            // fallback -- the exact same raw-function-pointer-into-
            // std::function mismatch emit_name's own Callable-annotation
            // branch fixes, just reached from a different call site. The
            // callee's own ResolvedParam (available here, unlike an AST
            // annotation) is enough to detect the same shape directly.
            if (params != nullptr && i < params->size() && (*params)[i].type.id.module.empty() &&
                (*params)[i].type.id.name == "Callable" && arg_node.kind == TypedNodeKind::Name &&
                arg_node.ast != nullptr) {
                std::string fname = arg_node.ast->string_field("id").value_or("");
                if (!fname.empty() && !is_declared(fname)) {
                    std::string call_prefix;
                    if (const ResolvedFunction* fn = find_free_function_for_value(fname, call_prefix);
                        fn != nullptr && function_value_arg_needs_adapter(arg_node, *fn, (*params)[i].type)) {
                        arg_text = emit_function_value_arg(arg_node, *fn, call_prefix, (*params)[i].type);
                    }
                }
            }
            // A generator call passed directly as an argument (`list(
            // enumerate(xs))`, control-flow.md §3): `arg_node.type` is the
            // element type T with `is_generator` set (type_of_bound_call),
            // and the raw expression's own C++ type is the bare coroutine
            // handle (`NatPy::rt::GeneratorImpl<T>`), which has no
            // conversion to a `Ref<Iterable<T>>`/`Ref<Iterator<T>>`-typed
            // parameter -- unlike a `for x in enumerate(xs):` loop
            // (emit_for's own is_generator_iter branch), which drives the
            // raw handle directly and never needs it boxed up as a real
            // Iterator[T]. Wrap it here in `natpy_stdlib/builtins.py`'s
            // `Generator[T]` first, mirroring emit_header.cpp's identical
            // generator-adapter wrapping for a generator *method*'s
            // covariant override.
            if (arg_node.type.has_value() && arg_node.type->is_generator &&
                !arg_node.annotations.conversions.has(ConversionKind::Variance) &&
                !arg_node.annotations.conversions.has(ConversionKind::Box)) {
                // checker.cpp never substitutes a FREE generic function's
                // (e.g. `enumerate[T]`) own type parameters against a given
                // call's argument types -- generics.md's "real C++
                // templates" design leaves that entirely to the C++
                // compiler's own template argument deduction, so
                // `arg_node.type` (the element type T, `is_generator` set)
                // can still literally spell the callee's own unsubstituted
                // `T`/`U`, meaningless outside that function's own body.
                // Naming the wrapper's template argument via `decltype`
                // instead of spelling it from `arg_node.type` sidesteps
                // needing that substitution at all: `GeneratorImpl<T>::
                // value_type` (generator.h) recovers the concrete T the C++
                // compiler already deduced for the raw coroutine handle
                // this very expression evaluates to.
                // Upcasts to `Ref<Iterable<T>>` inside the same lambda,
                // rather than leaving it to `maybe_upcast_arg` below: C++
                // only ever applies one implicit user-defined conversion in
                // a row, and binding a `Ref<Generator<T>>` into a parameter
                // ultimately typed `NullableRef<Iterable<T>>` (`list[T]`'s
                // own `iterable: Iterable[T] | None = None`) needs two in
                // sequence (`Ref<Generator<T>>` -> `Ref<Iterable<T>>` ->
                // `NullableRef<Iterable<T>>`) -- the same reasoning
                // `maybe_upcast_arg`'s own `static_cast` exists for, just
                // done explicitly here since that helper's own `arg_type`
                // (the pre-wrap element type) can't drive it correctly for
                // this shape.
                // An `Iterator[T]` parameter (or `Iterator[T] | None`) takes the wrapper as
                // `Ref<_Iterator<T>>` -- `_Iterator` derives from `_Iterable`, never the reverse, so the
                // `Ref<_Iterable<T>>` every other slot gets has no conversion down to it.
                const auto is_iterator = [](const TypeId& t) { return t.module == "builtins" && t.name == "_Iterator"; };
                const std::optional<ResolvedType>& slot = arg_node.annotations.slot;
                const bool into_iterator = (params != nullptr && i < params->size() && is_iterator((*params)[i].type.id)) ||
                                           (slot.has_value() && is_iterator(slot->id));
                arg_text = generator_as(into_iterator ? "_Iterator" : "_Iterable", arg_text, is_place(arg_node));
            }
            // Upcast derived-to-base when param is a base class/interface
            // (C++ template deduction doesn't consider implicit conversions).
            // A fixed tuple already converted above (ConversionKind::Tuple, tuple.md §6) has
            // `arg_text` rendering as `_VarTuple<T>::natpy_from_fixed(...)`, not the original
            // fixed-tuple shape -- same "helper's own arg_type can't drive it correctly for this
            // shape" mismatch the generator-upcast case above documents, so the var-tuple type
            // (not the pre-conversion fixed-tuple one, which has no ClassInterface of its own to
            // upcast through) is what maybe_upcast_arg needs to find a concrete base with, e.g.
            // `max(t)`/`sorted(t)` against `_Iterable[T]`.
            if (params != nullptr && i < params->size() && arg_node.type.has_value()) {
                const ResolvedType effective_arg_type = *type_after_tuple_step(arg_node);
                arg_text = upcast_into_marked_slot(arg_text, arg_node);
                if (needs_spelled_upcast(node, (*params)[i])) {
                    arg_text = maybe_upcast_arg(arg_text, effective_arg_type, (*params)[i].type,
                                                 already_at_slot_type(arg_node));
                }
                if (!cpp_deduces_from(node, (*params)[i].type)) arg_text = without_optional(arg_node, std::move(arg_text));
            }
            // A non-`None` value bound to a generic `std::optional<T>` parameter
            // (a locally-nullable bracketed type parameter, e.g. `first_or`'s
            // `fallback: T | None = None`) is wrapped in an explicit
            // `std::optional<...>` built from the *argument's* own concrete
            // element type -- never the parameter's type, which still spells
            // `std::optional<T>` with `T` undefined at this call site. The
            // explicit `std::optional<int64_t>(INT64_C(5))` lets C++
            // template argument deduction match `std::optional<T>` against a
            // concrete argument, whereas a bare `INT64_C(5)` fails ("could
            // not match 'std::optional<T>' against 'long long'"). The `None`
            // literal never reaches here -- the `std::nullopt` branch above
            // already rendered it.
            //
            // Scoped to a *nullable type parameter* (`is_type_param &&
            // nullable`) only: a *non-generic* nullable value parameter
            // (e.g. `times: tuple[float, float] | None = None` in
            // `os.utime`) has a concrete type, so C++ builds the
            // `std::optional<...>` from the bare argument through an ordinary
            // implicit conversion -- no wrapper needed, and wrapping would
            // even be harmful (`cpp_storage_type` of a tuple-literal argument
            // yields the empty `std::tuple<>`, not the concrete element
            // shape). Only a generic parameter, whose `std::optional<T>`
            // cannot be matched against a bare argument by template argument
            // deduction, needs the explicit wrapper.
            //
            // Gate the wrap on the argument not being *already*
            // nullable-stored (a `Name` of type `int | None`): such an
            // argument passes through unwrapped, since it already has the
            // shape the slot wants. That is exactly a
            // *nullable* argument of an optional-storage type
            // (`is_optional_storage` alone would also flag a plain
            // non-nullable value like `int`, whose bare rendered form is
            // `int64_t` and *does* need wrapping, so nullability must be
            // part of the test).
            if (params != nullptr && i < params->size() && arg_node.type.has_value() &&
                (*params)[i].type.nullable && (*params)[i].type.is_type_param &&
                !(arg_node.type->nullable && is_optional_storage(*arg_node.type))) {
                // `arg_node.type` is the argument's own PRE-boxing static type (e.g. `int`), but
                // when checker.cpp marked the argument ConversionKind::Box (the type param resolved to `object`
                // and the argument's own type doesn't already match it, e.g. `dict[str,
                // object]().get("k", 0)`), `emit_expr` above already rewrote `arg_text` into a
                // `NatPy::rt::natpy_box(...)` call, whose real C++ type is `Ref<object>`, not
                // `arg_node.type`'s bare storage type -- wrapping in `std::optional<int64_t>(...)`
                // around a `Ref<object>` value fails to compile (no such conversion). Build the
                // wrapper's element type from what `arg_text` actually IS after boxing, or after its
                // conversion to a `tuple[T, ...]` (tuple.md §6).
                ResolvedType have = *type_after_tuple_step(arg_node);
                if (const ResolvedType* upcast = arg_node.annotations.conversions.target(ConversionKind::NullableUpcast)) {
                    have = *upcast;
                    have.set_nullable(false);
                }
                std::string elem = arg_node.annotations.conversions.has(ConversionKind::Box)
                                        ? kObjectRefCppType
                                        : cpp_storage_type(have, own_.dotted_name, &ctx_);
                arg_text = "NatPy::rt::Nullable<" + elem + ">(" + arg_text + ")";
            }
            // A `const T&` aggregate slot (value-vs-reference.md §4a) binds the caller's own object: one the
            // call could change while it runs -- a module variable, a field, a container element -- is copied
            // first, so the callee sees the value it was called with, as with Python's immutable tuples and
            // value semantics.
            if (params != nullptr && i < params->size() &&
                (*params)[i].passing == ParamPassing::ConstRef &&
                natpy::sema::is_aggregate_param_type((*params)[i].type) &&
                !const_ref_arg_is_stable(arg_node, node)) {
                arg_text = "NatPy::rt::natpy_copy(" + arg_text + ")";
            }
            // The parameter's own type makes it an int64_t, where neither overloading nor deduction reads the argument's.
            if (params != nullptr && i < params->size() && is_python_int_operand((*params)[i].type) &&
                (*params)[i].type.id.name == "int" && !node.annotations.selected_overload.has_value() &&
                !cpp_deduces_from(node, (*params)[i].type)) {
                arg_text = plain_int_literal(arg_text);
            }
            args += arg_text;
        }
        if (gives_bundle) {
            if (!first) args += ", ";
            first = false;
            args += render_kwonly_struct_literal(plan, *params, by_ast, kwonly_struct_type);
        }
        return args;
    }

    // Whether an argument of a subclass has to be spelled as `slot`'s class: where C++ deduces a type argument from it,
    // picks an overload by it, or would need a second conversion to make it nullable. Elsewhere the handle converts itself.
    static bool needs_spelled_upcast(const TypedNode& call, const ResolvedParam& slot) {
        return slot.type.nullable || slot.should_hoist_default || cpp_deduces_from(call, slot.type);
    }

    // Whether the C++ type of `call`'s argument for `slot` decides what is called.
    static bool cpp_deduces_from(const TypedNode& call, const ResolvedType& slot) {
        if (call.annotations.selected_overload.has_value()) return true;
        return !call.annotations.explicit_call_type_args.has_value() &&
               (slot.is_type_param || mentions_type_param(slot.id));
    }

    // `text`, the value `arg` for a `Callable | None` slot, without the `std::optional` the slot makes of it by itself.
    std::string without_optional(const TypedNode& arg, std::string text) const {
        const ResolvedType* to = arg.annotations.conversions.target(ConversionKind::Variance);
        if (to == nullptr || !to->nullable || to->id.name != "Callable") return text;
        const std::string open = cpp_storage_type(*to, own_.dotted_name, &ctx_) + "(";
        if (!text.starts_with(open) || !text.ends_with(")")) return text;
        const std::string code = natpy::codegen::blank_comments_and_literals(text);
        int depth = 0;
        for (size_t i = open.size() - 1; i < code.size(); ++i) {
            if (code[i] == '(') ++depth;
            if (code[i] == ')' && --depth == 0) return i + 1 == code.size() ? text.substr(open.size(), i - open.size()) : text;
        }
        return text;
    }

    // Whether a call spells the bundle: it gives a keyword-only argument, or one is required. Otherwise the bundle's own
    // default, the empty one, does.
    static bool needs_kwonly_bundle(const CallBindingPlan& plan, const std::vector<ResolvedParam>& params) {
        for (size_t i = 0; i < params.size(); ++i) {
            if (params[i].kind != natpy::frontend::ParamKind::KeywordOnly) continue;
            if (!params[i].has_default || (i < plan.args_in_param_order.size() && plan.args_in_param_order[i] != nullptr)) return true;
        }
        return false;
    }

    // The bundle a call passes for its keyword-only arguments (functions-and-calls.md §8), `f__KwOnly{.a = 1, .c = x}`, in
    // declaration order: one it omits stays empty.
    std::string render_kwonly_struct_literal(const CallBindingPlan& plan, const std::vector<ResolvedParam>& params,
                                              const std::map<const AstNode*, const TypedNode*>& by_ast,
                                              const KwBundle& kwonly_struct_type) {
        std::string field_inits;
        for (size_t i = 0; i < params.size(); ++i) {
            if (params[i].kind != natpy::frontend::ParamKind::KeywordOnly) continue;
            const AstNode* a = i < plan.args_in_param_order.size() ? plan.args_in_param_order[i] : nullptr;
            if (a != nullptr) {
                field_inits += (field_inits.empty() ? "." : ", .") + cpp_safe_identifier(params[i].name) + " = ";
                auto it = by_ast.find(a);
                if (it != by_ast.end()) {
                    std::string kw_text;
                    // A bare free-function reference passed as this
                    // keyword-only argument into a Callable-typed parameter
                    // (`c.sort(key=key_fn)`, list.sort's `key: Callable[[T],
                    // U] | None = None`): unlike the positional-argument
                    // loop above, this keyword-only-bundle path had no
                    // Callable-adapter detection at all, so a bare function
                    // reference reached the generic `emit_expr` fallback
                    // unwrapped -- for a nullable-Callable target specifically,
                    // that is never just a stylistic gap: the callee's real
                    // C++ storage is `std::optional<std::function<Ret(Params
                    // ...)>>`, which needs two chained implicit conversions
                    // (pointer -> std::function -> std::optional<...>) that
                    // C++ never applies for you, so this failed to compile
                    // outright ("no matching function") for a generic method
                    // like `list.sort`, confirmed via a real build. See
                    // free_function_needs_callable_adapter's own comment for
                    // the full reasoning; this mirrors render_bound_args's
                    // identical positional-argument check.
                    if (params[i].type.id.module.empty() && params[i].type.id.name == "Callable" &&
                        it->second->kind == TypedNodeKind::Name && it->second->ast != nullptr) {
                        std::string fname = it->second->ast->string_field("id").value_or("");
                        std::string call_prefix;
                        const ResolvedFunction* fn =
                            fname.empty() || is_declared(fname) ? nullptr : find_free_function_for_value(fname, call_prefix);
                        if (fn != nullptr && function_value_arg_needs_adapter(*it->second, *fn, params[i].type)) {
                            kw_text = emit_function_value_arg(*it->second, *fn, call_prefix, params[i].type);
                        }
                    }
                    if (kw_text.empty()) {
                        kw_text = render_raw_arg(*it->second);
                        // Same derived-to-base upcast the positional path
                        // applies (see the maybe_upcast_arg call in
                        // emit_call): a struct field typed `NullableRef<Base>`
                        // is copy-initialized here, so a `Ref<Derived>`
                        // argument needs the explicit Ref<Base> step spelled
                        // out.
                        if (it->second->type.has_value()) {
                            kw_text = maybe_upcast_arg(kw_text, *it->second->type, params[i].type,
                                                        already_at_slot_type(*it->second));
                        }
                    }
                    field_inits += without_optional(*it->second, std::move(kw_text));
                } else {
                    field_inits += "{}";
                }
            }
        }
        return (kwonly_struct_type.implied ? "" : kwonly_struct_type.type) + "{" + field_inits + "}";
    }

    std::string require_exact(const ResolvedType& type, const std::string& instance, const char* fn) {
        return "NatPy::rt::natpy_require_exact<" + render_class_name(type.id) +
               render_generic_args(type.id, own_.dotted_name, &ctx_) + ">(" + instance + ", \"" + fn + "\")";
    }

    // Whether a value of `type` is its own deep copy.
    bool deepcopy_shares(const ResolvedType& type) const {
        const TypeId& id = type.id;
        if (type.is_none_marker) return true;
        if (id.module.empty() || id.module == "builtins") {
            const size_t args = id.args.size();
            if ((id.name == "list" || id.name == "set" || id.name == "frozenset") && args == 1) return false;
            if (id.name == "dict" && args == 2) return false;
            if (id.module.empty() && id.name == "tuple" && args != 0) return false;
        }
        const ClassInterface* ci = find_class_interface(id, ctx_);
        return ci == nullptr || !ci->dataclass.present;
    }

    // copy.deepcopy(x) -> T codegen (docs/05-stdlib/modules.md's `copy`
    // row): recursively rebuilds an expression that deep-copies
    // `expr_text` (an already-emitted C++ expression of static type
    // `type`), re-deriving the same recursive shape checker.cpp's
    // deepcopy_supported already validated, structurally, at emission time
    // -- the same "checker validates broadly, codegen re-derives" split
    // asdict/astuple/replace above establish. `depth` only exists to keep
    // nested nesting levels' loop/temp variable names textually distinct
    // (list-of-list-of-... would otherwise redeclare `__e` inside its own
    // captured scope -- legal C++ shadowing, but avoided here for
    // readability of the generated source).
    // - Primitives (int/float/bool/None) and `str` (immutable,
    //   02-runtime-library/strings.md) are returned as-is -- no aliasing
    //   hazard, nothing to copy.
    // - list[T]/dict[K,V]/set[T]/frozenset[T] build a genuinely new
    //   container (not a reference-copy) by iterating the source and
    //   recursively deep-copying every element/key/value.
    // - tuple[...] rebuilds via std::make_tuple, recursively deep-copying
    //   each std::get<I> component.
    // - A @dataclass instance (value or reference category) reconstructs
    //   via the same collect_value_type_fields field-order primitive
    //   asdict/astuple/replace already use, recursively deep-copying each
    //   field.
    // - A class that holds itself, through any of these, is copied by a lambda that calls itself.
    std::string emit_deepcopy_value(const std::string& expr_text, bool place, const ResolvedType& type, int depth = 0) {
        const TypeId& id = type.id;
        const bool is_builtin = id.module.empty() || id.module == "builtins";
        if (deepcopy_shares(type)) return expr_text;
        std::string suffix = std::to_string(depth);
        if (is_builtin && id.name == "list" && id.args.size() == 1) {
            ResolvedType elem_type = classify_nested_type_id(id.args[0], ctx_);
            std::string elem_cpp = cpp_storage_type(elem_type, own_.dotted_name, &ctx_);
            std::string list_t = qualified_generic_class_name("list", ctx_) + "<" + elem_cpp + ">";
            std::string elem_var = "__dc_e" + suffix;
            std::string inner = emit_deepcopy_value(elem_var, true, elem_type, depth + 1);
            return "[&] { auto __dc_src" + suffix + " = " + expr_text + "; " + deepcopy_seen("__dc_src" + suffix) + "auto __dc_dst" + suffix +
                   " = NatPy::rt::natpy_make_ref<" + list_t + ">(); __dc_memo.add(__dc_src" + suffix + ", __dc_dst" + suffix + "); for (auto& " + elem_var + " : *__dc_src" + suffix +
                   ") { __dc_dst" + suffix + "->append(" + inner + "); } return __dc_dst" + suffix + "; }()";
        }
        if (is_builtin && (id.name == "set" || id.name == "frozenset") && id.args.size() == 1) {
            ResolvedType elem_type = classify_nested_type_id(id.args[0], ctx_);
            std::string elem_cpp = cpp_storage_type(elem_type, own_.dotted_name, &ctx_);
            std::string set_t = qualified_generic_class_name(id.name, ctx_) + "<" + elem_cpp + ">";
            std::string elem_var = "__dc_e" + suffix;
            std::string inner = emit_deepcopy_value(elem_var, true, elem_type, depth + 1);
            return "[&] { auto __dc_src" + suffix + " = " + expr_text + "; " + deepcopy_seen("__dc_src" + suffix) + "auto __dc_dst" + suffix +
                   " = NatPy::rt::natpy_make_ref<" + set_t + ">(); __dc_memo.add(__dc_src" + suffix + ", __dc_dst" + suffix + "); for (auto& " + elem_var + " : *__dc_src" + suffix +
                   ") { __dc_dst" + suffix + "->insert_item(" + inner + "); } return __dc_dst" + suffix + "; }()";
        }
        if (is_builtin && id.name == "dict" && id.args.size() == 2) {
            ResolvedType key_type = classify_nested_type_id(id.args[0], ctx_);
            ResolvedType val_type = classify_nested_type_id(id.args[1], ctx_);
            std::string key_cpp = cpp_storage_type(key_type, own_.dotted_name, &ctx_);
            std::string val_cpp = cpp_storage_type(val_type, own_.dotted_name, &ctx_);
            std::string dict_t = qualified_generic_class_name("dict", ctx_) + "<" + key_cpp + ", " + val_cpp + ">";
            std::string kv_var = "__dc_kv" + suffix;
            std::string key_inner = emit_deepcopy_value(kv_var + ".first", true, key_type, depth + 1);
            std::string val_inner = emit_deepcopy_value(kv_var + ".second", true, val_type, depth + 1);
            return "[&] { auto __dc_src" + suffix + " = " + expr_text + "; " + deepcopy_seen("__dc_src" + suffix) + "auto __dc_dst" + suffix +
                   " = NatPy::rt::natpy_make_ref<" + dict_t + ">(); __dc_memo.add(__dc_src" + suffix + ", __dc_dst" + suffix + "); for (auto& " + kv_var + " : *__dc_src" + suffix +
                   ") { __dc_dst" + suffix + "->setitem(" + key_inner + ", " + val_inner + "); } return __dc_dst" +
                   suffix + "; }()";
        }
        if (id.module.empty() && id.name == "tuple" && !id.args.empty()) {
            std::string src_var = "__dc_t" + suffix;
            std::string joined;
            for (size_t i = 0; i < id.args.size(); ++i) {
                ResolvedType comp_type = classify_nested_type_id(id.args[i], ctx_);
                std::string comp_expr = "std::get<" + std::to_string(i) + ">(" + src_var + ")";
                if (!joined.empty()) joined += ", ";
                joined += emit_deepcopy_value(comp_expr, true, comp_type, depth + 1);
            }
            return "[&] { auto& " + src_var + " = " + expr_text + "; return std::make_tuple(" + joined + "); }()";
        }
        if (const ClassInterface* ci = find_class_interface(id, ctx_); ci != nullptr && ci->dataclass.present) {
            bool arg_is_value = type.category == TypeCategory::Value;
            std::string accessor = arg_is_value ? "." : "->";
            std::string class_name = render_class_name(id) + render_generic_args(id, own_.dotted_name, &ctx_);
            const std::string key = natpy::sema::canonical_type_id(id);
            // Inside the copy of its own class: the lambda below, passed to itself.
            if (auto open = deepcopy_open_.find(key); open != deepcopy_open_.end()) {
                return open->second + "(" + open->second + ", " + expr_text + ")";
            }
            const bool recursive = holds_class(type, key);
            // `__init__` and `__post_init__` do not run for a copy: a class that has one is built empty, or copied, and
            // its fields assigned.
            const std::vector<ResolvedField> fields = collect_value_type_fields(*ci, ctx_);
            const bool assigned = arg_is_value ? find_method_recursive(*ci, "__init__", ctx_) != nullptr ||
                                                     dataclass_init_is_method(*ci, ctx_)
                                               : constructs_through_init(*ci, ctx_);
            const bool in_place = arg_is_value && !recursive && !assigned && place;
            const std::string source = in_place ? expr_text : "__dc_x" + suffix;
            const std::string built = "__dc_y" + suffix;
            if (recursive) deepcopy_open_[key] = "__dc_self" + suffix;
            // A reference instance is built over the fields as they are, then given their copies: one that holds itself
            // finds its copy in the memo.
            std::string current;
            std::string copies;
            std::string assigns;
            for (const ResolvedField& f : fields) {
                const std::string field = source + accessor + cpp_safe_identifier(f.name);
                const std::string copy = emit_deepcopy_value(field, true, f.type, depth + 1);
                current += (current.empty() ? "" : ", ") + field;
                copies += (copies.empty() ? "" : ", ") + copy;
                if (assigned || !deepcopy_shares(f.type)) assigns += built + accessor + cpp_safe_identifier(f.name) + " = " + copy + "; ";
            }
            deepcopy_open_.erase(key);
            if (arg_is_value && !assigned) {
                const std::string value = class_name + "(" + copies + ")";
                return in_place ? value : "[&] { auto&& " + source + " = " + expr_text + "; return " + value + "; }()";
            }
            const std::string body =
                arg_is_value ? "auto " + built + " = " + source + "; " + assigns + "return " + built + ";"
                             : "NatPy::rt::natpy_require_exact<" + class_name + ">(" + source + ", \"deepcopy\"); " +
                                   deepcopy_seen(source) + "auto " + built + " = NatPy::rt::natpy_make_ref<" + class_name + ">(" +
                                   (assigned ? "" : current) + "); __dc_memo.add(" + source + ", " + built + "); " + assigns +
                                   "return " + built + ";";
            const std::string from = expr_text == "this" ? "NatPy::rt::natpy_self_ref(this)" : expr_text;
            if (!recursive) return "[&] { auto " + source + " = " + from + "; " + body + " }()";
            const std::string storage = cpp_storage_type(type, own_.dotted_name, &ctx_);
            const std::string copy = "__dc_copy" + suffix;
            return "[&] { auto " + copy + " = [&](const auto& __dc_self" + suffix + ", const " + storage + "& " + source +
                   ") -> " + storage + " { " + body + " }; return " + copy + "(" + copy + ", " + from + "); }()";
        }
        // Unsupported shape -- checker.cpp's deepcopy_supported already
        // rejected this at compile time, so this is unreachable in
        // practice; fall back to a bare copy defensively rather than
        // emitting malformed C++.
        return expr_text;
    }

    // The copy `source` already has, returned from the lambda that would make another.
    std::string deepcopy_seen(const std::string& source) {
        deepcopy_memo_ = true;
        return "if (auto __dc_seen = __dc_memo.find(" + source + "); !__dc_seen.is_none()) return __dc_seen.unwrap(); ";
    }

    // `deepcopy(<expr_text>)`, with the memo its copies share where it makes any that could be reached twice.
    std::string emit_deepcopy(const std::string& expr_text, bool place, const ResolvedType& type) {
        const bool outer = std::exchange(deepcopy_memo_, false);
        const std::string copy = emit_deepcopy_value(expr_text, place, type);
        if (!std::exchange(deepcopy_memo_, outer)) return copy;
        return "[&] { NatPy::rt::NatpyDeepcopyMemo __dc_memo; return " + copy + "; }()";
    }

    bool deepcopy_memo_ = false;  // the copy being written looks something up in the memo
    // The recursive dataclasses whose copy is being written (canonical id), and the name of its lambda inside itself.
    std::map<std::string, std::string> deepcopy_open_;

    // Whether a value of the dataclass `type` holds, at any depth, one of the class `key`.
    bool holds_class(const ResolvedType& type, const std::string& key) const {
        std::set<std::string> seen;
        std::function<bool(const TypeId&)> reaches = [&](const TypeId& id) -> bool {
            for (const TypeId& arg : id.args) {
                if (reaches(arg)) return true;
            }
            const std::string own = natpy::sema::canonical_type_id(id);
            if (own == key) return true;
            const ClassInterface* ci = seen.insert(own).second ? find_class_interface(id, ctx_) : nullptr;
            if (ci == nullptr || !ci->dataclass.present) return false;
            const std::vector<ResolvedField> fields = collect_value_type_fields(*ci, ctx_);
            return std::any_of(fields.begin(), fields.end(), [&](const ResolvedField& f) { return reaches(f.type.id); });
        };
        const ClassInterface* ci = find_class_interface(type.id, ctx_);
        if (ci == nullptr) return false;
        const std::vector<ResolvedField> fields = collect_value_type_fields(*ci, ctx_);
        return std::any_of(fields.begin(), fields.end(), [&](const ResolvedField& f) { return reaches(f.type.id); });
    }

    // `list(SomeEnum)`/`tuple(SomeEnum)`/`sorted(SomeEnum, ...)`/`reversed(SomeEnum)` (SomeEnum the
    // CLASS itself, known-gaps.md #9): checker.cpp's type_of_call sets `enum_class_builtin_call`
    // (plus `enum_class_builtin_type`, the enum's own TypeId) on exactly these four call shapes --
    // none of them can reach their ordinary codegen path (`list.__init__`'s Sequence[T] build-up
    // further down this file, `sorted`'s/`reversed`'s declared `_Iterable[T]` stdlib function,
    // `tuple`'s complete lack of any iterable-constructor form) since the enum's `type_npy7`
    // descriptor has no real `__iter__`/`begin()`/`end()`. Materializes `ClassInterface::
    // enum_members` (declaration order) directly, the same member list emit_for_enum_class already
    // builds for `for`/comprehension -- see that function's own comment for the full rationale.
    std::string emit_enum_class_builtin_call(const TypedNode& node) {
        const TypeId& enum_tid = *node.annotations.enum_class_builtin_type;
        const ClassInterface* eci = find_class_interface(enum_tid, ctx_);
        // checker.cpp only ever sets this annotation once peek_enum_class_argument has already
        // confirmed `eci` exists and is a real enum -- unreachable in practice.
        if (eci == nullptr) return "nullptr";
        ResolvedType elem_type;
        elem_type.id = enum_tid;
        elem_type.category = TypeCategory::Value;
        std::string elem_cpp = cpp_storage_type(elem_type, own_.dotted_name, &ctx_);
        const std::vector<size_t> members = natpy::sema::iterated_enum_members(*eci);
        if (node.annotations.enum_class_builtin_call == TypedAnnotations::EnumClassBuiltinCall::Tuple) {
            return "std::make_tuple(" + enum_members_text(*eci) + ")";
        }
        std::string list_t = qualified_generic_class_name("list", ctx_) + "<" + elem_cpp + ">";
        if (node.annotations.enum_class_builtin_call == TypedAnnotations::EnumClassBuiltinCall::Sorted) {
            // Deliberately NOT built as materialize-into-`list[T]`-then-`->sort(...)`, unlike
            // List/Reversed just below: `list[T].sort`'s compiled body (natpy_stdlib/builtins.py)
            // is a runtime `if (key) {...} else {std::stable_sort(..., PythonLess{})}` -- BOTH
            // branches get instantiated (and so must compile) regardless of which one actually
            // runs, so it requires `T` to support the *default* comparator even when a key is
            // always given and makes that branch dead code. Every enum's compiled struct EXCEPT
            // IntEnum's own has no such default `<` (confirmed with a real build: even
            // `enum_class_iteration__Shade`, a StrEnum, fails to compile through `list[T].sort()`
            // this way) -- so this call shape sorts directly instead, via `std::stable_sort` +
            // `NatPy::rt::PythonLessWithKey` (the exact comparator `list[T].sort`'s own `if (key)`
            // branch already uses), which only ever needs the KEY's result type to be comparable,
            // never `T` itself.
            size_t next_child = 1;
            std::string key_lambda;
            std::string key_ret_cpp;
            if (node.annotations.enum_class_sorted_has_key) {
                const TypedNode& key_node = node.children[next_child++];
                key_lambda = emit_expr(key_node);
                // emit_lambda/a named-function reference render an unwrapped, `auto`-parameter
                // closure (no target type to convert against, the way an ordinary call's
                // type_and_bind_args-driven argument boxing would give it) -- deduce `U` from the
                // key argument's own checked type instead, matching the fixed enum element type
                // `T` this whole call already knows. A `Lambda` TypedNode's own `.type` is always
                // nullopt (type_of_lambda never sets it -- the checker has no need to, since an
                // ordinary call's own parameter-slot context drives codegen everywhere else); its
                // *body*'s already-typed last child carries the real inferred return type instead.
                // A named function/variable reference (not a literal lambda) has its own `.type`
                // set normally, as `Callable[[T], U]` -- take `U` off that directly.
                std::optional<ResolvedType> ret =
                    key_node.kind == TypedNodeKind::Lambda
                        ? (key_node.children.empty() ? std::nullopt : key_node.children.back().type)
                        : (key_node.type.has_value() && !key_node.type->id.args.empty()
                               ? std::make_optional(classify_nested_type_id(key_node.type->id.args.back(), ctx_))
                               : std::nullopt);
                key_ret_cpp = cpp_storage_type(ret.value_or(elem_type), own_.dotted_name, &ctx_);
            } else {
                // No explicit key: synthesize one from `.value` (the same `__natpy_get_value()`
                // accessor `item.value` itself lowers to) -- matches IntEnum's/StrEnum's real
                // ordering exactly (a plain, non-int/str Enum has no real CPython bare-sorted()
                // ordering to match in the first place, so this is a don't-care for that case).
                key_lambda = natpy::sema::is_erased_enum_kind(eci->enum_kind) ? "[](const " + elem_cpp + "& __e) { return __e; }"
                                          : "[](const " + elem_cpp + "& __e) { return __e.__natpy_get_value(); }";
                ResolvedType value_type;
                if (eci->enum_value_shape == natpy::sema::EnumValueShape::AllInt) {
                    value_type.id = TypeId{"", "int", {}};
                    value_type.category = TypeCategory::Value;
                } else if (eci->enum_value_shape == natpy::sema::EnumValueShape::AllStr) {
                    value_type.id = TypeId{"builtins", "str", {}};
                    value_type.category = TypeCategory::Reference;
                } else {
                    value_type.id = TypeId{"builtins", "object", {}};
                    value_type.category = TypeCategory::Reference;
                }
                key_ret_cpp = cpp_storage_type(value_type, own_.dotted_name, &ctx_);
            }
            std::string fn_t = "NatPy::rt::Function<" + key_ret_cpp + "(" + elem_cpp + ")>";
            std::string reverse_text =
                node.annotations.enum_class_sorted_has_reverse ? emit_expr(node.children[next_child++]) : "";
            std::ostringstream out;
            out << "[&] { " << "std::array<" << elem_cpp << ", "
                << members.size() << "> __natpy_enum_members = {" << enum_members_text(*eci);
            out << "}; std::stable_sort(__natpy_enum_members.begin(), __natpy_enum_members.end(), "
                << "NatPy::rt::PythonLessWithKey<" << fn_t << ">(" << fn_t << "(" << key_lambda << ")));";
            if (node.annotations.enum_class_sorted_has_reverse) {
                out << " if (" << reverse_text << ") { std::reverse(__natpy_enum_members.begin(), "
                    << "__natpy_enum_members.end()); }";
            }
            out << " auto __natpy_enum_list = NatPy::rt::natpy_make_ref<" << list_t << ">(); "
                << "for (const auto& __e : __natpy_enum_members) { __natpy_enum_list->append(__e); } "
                << "return __natpy_enum_list; }()";
            return out.str();
        }
        bool reverse_order = node.annotations.enum_class_builtin_call == TypedAnnotations::EnumClassBuiltinCall::Reversed;
        std::ostringstream out;
        out << "[&] { " << "auto __natpy_enum_list = NatPy::rt::natpy_make_ref<"
            << list_t << ">();";
        for (size_t k = 0; k < members.size(); ++k) {
            out << " __natpy_enum_list->append(" << enum_member_text(*eci, members[reverse_order ? members.size() - 1 - k : k])
                << ");";
        }
        out << " return __natpy_enum_list; }()";
        return out.str();
    }

    // A call whose callee carries its own type parameters, with the concrete
    // type arguments spelled out (`first<int64_t>(seq)`): either written that
    // way in source (`f[int](x)`, generics.md §5) or inferred by the checker
    // and recorded on the same annotation. Spelling them is what makes an
    // argument whose parameter type is a non-deduced context -- `T | None`
    // lowers to the alias `Nullable<T>`, and a nested `list[Iterable[T]]`
    // cannot be deduced from a literal -- resolve at all, and it keeps the
    // instantiation the checker type-checked the one C++ actually builds.
    // std::nullopt when this call is not one of those, so the caller falls
    // through to its ordinary emission.
    std::optional<std::string> emit_generic_call_with_type_args(const TypedNode& node,
                                                                 std::map<const AstNode*, const TypedNode*>& by_ast,
                                                                 const AstNode* sub_base,
                                                                 const std::string& receiver_text) {
            if (node.annotations.explicit_call_type_args.has_value()) {
                std::vector<TypeId> concrete_ids;
                for (const ResolvedType& t : *node.annotations.explicit_call_type_args) concrete_ids.push_back(t.id);
                // With every type argument written, the bundle's type is known and its name can be left out.
                auto spelled = [&](const ResolvedFunction& fn) { return fn.type_params.size() == concrete_ids.size(); };
                // The callee's own parameters decide the spelling of each
                // argument: a `type[T]` descriptor slot spells two template
                // arguments (the descriptor handle, then the instance storage
                // type), everything else the ordinary storage type -- so this
                // is rendered per callee, once each branch below has found one.
                auto render_tmpl_args = [&](const std::vector<ResolvedParam>* params,
                                             const std::vector<ResolvedTypeParam>& tps) {
                    std::string out;
                    const std::vector<ResolvedType>& types = *node.annotations.explicit_call_type_args;
                    for (size_t i = 0; i < types.size(); ++i) {
                        if (!out.empty()) out += ", ";
                        if (i < tps.size() && type_param_used_as_type_descriptor(tps[i].name, params)) {
                            // The slot is `Ref<T__desc>`; an enclosing `type[U]` parameter's U has its `U__desc`.
                            out += (types[i].is_type_param || types[i].id.is_type_param)
                                       ? types[i].id.name + "__desc, "
                                       : bare_reference_inner_type(types[i], own_.dotted_name, &ctx_) + "::type_npy7, ";
                        }
                        out += cpp_storage_type(types[i], own_.dotted_name, &ctx_);
                    }
                    return out;
                };
                if (sub_base != nullptr && sub_base->kind() == "Attribute") {
                    std::string attr = sub_base->string_field("attr").value_or("");
                    // `<module>.f(...)`: an Attribute callee with no receiver
                    // names a free function in another module, not a method.
                    const AstNode* attr_base = sub_base->child("value");
                    bool has_recv = node.annotations.call_binding.has_value() &&
                                    node.annotations.call_binding->has_receiver;
                    if (!has_recv && attr_base != nullptr && attr_base->kind() == "Name") {
                        std::string mod_local = attr_base->string_field("id").value_or("");
                        for (const natpy::frontend::ImportDecl& imp : outline_.imports) {
                            if (imp.kind != natpy::frontend::ImportKind::Import) continue;
                            if (imp.module_alias.value_or(imp.module) != mod_local) continue;
                            const ResolvedInterface* mod_iface = find_module_interface(imp.module);
                            if (mod_iface == nullptr) break;
                            auto mfit = mod_iface->functions.find(attr);
                            if (mfit == mod_iface->functions.end()) break;
                            std::vector<ResolvedParam> subst_params = substitute_params(
                                mfit->second.params, mfit->second.type_params, concrete_ids, ctx_);
                            std::string tmpl_args = render_tmpl_args(&mfit->second.params, mfit->second.type_params);
                            return module_namespace(imp.module) + "::" + cpp_safe_identifier(attr) + "<" + tmpl_args +
                                   ">(" +
                                   render_bound_args(node, by_ast, &subst_params,
                                                      kwonly_call_struct_type(&mfit->second, nullptr,
                                                                              module_namespace(imp.module) + "::", nullptr,
                                                                              spelled(mfit->second))) +
                                   ")";
                        }
                    }
                    if (!has_recv && attr_base != nullptr) {
                        // `Class.m(...)` of a static or class method with type parameters of its own.
                        const TypeId cid = node.annotations.static_call_class.has_value() ? *node.annotations.static_call_class
                                                                                          : class_id_for_name(attr_base->string_field("id").value_or(""));
                        const ClassInterface* owner = cid.name.empty() ? nullptr : find_class_interface(cid, ctx_);
                        const ResolvedFunction* method = owner != nullptr ? find_method_recursive(*owner, attr, ctx_) : nullptr;
                        if (method == nullptr || !(method->is_static || method->is_classmethod) ||
                            method->type_params.size() != concrete_ids.size()) {
                            return std::nullopt;
                        }
                        const std::vector<ResolvedParam> subst_params =
                            substitute_params(method->params, method->type_params, concrete_ids, ctx_);
                        return render_class_name(cid) + render_generic_args(cid, own_.dotted_name, &ctx_) + "::" +
                               (mentions_type_param(cid) ? "template " : "") + cpp_method_name(attr, owner->is_value_type) + "<" +
                               render_tmpl_args(&method->params, method->type_params) + ">(" +
                               render_bound_args(node, by_ast, &subst_params, kwonly_call_struct_type(method, owner, "", &cid, true)) +
                               ")";
                    }
                    std::optional<ResolvedType> recv_type =
                        !node.children.empty() ? node.children[0].type : std::nullopt;
                    // `super().m(...)` / `Base.m(obj, ...)`: exactly that class's method, whatever the object is.
                    std::optional<TypeId> exact_class = node.annotations.unbound_method_class;
                    if (attr_base != nullptr && is_super_zero_arg_call_ast(attr_base) && current_method_owner_class_ != nullptr &&
                        !current_method_owner_class_->bases.empty()) {
                        exact_class = current_method_owner_class_
                                          ->bases[natpy::sema::super_base_index(
                                              *current_method_owner_class_, attr,
                                              [&](const TypeId& id) { return find_class_interface(id, ctx_); })]
                                          .id;
                    }
                    if (exact_class.has_value()) recv_type = ResolvedType{*exact_class};
                    const ClassInterface* ci = recv_type.has_value() ? find_class_interface(recv_type->id, ctx_) : nullptr;
                    const ResolvedFunction* m = ci != nullptr ? find_method_recursive(*ci, attr, ctx_) : nullptr;
                    if (exact_class.has_value() && ci != nullptr && m != nullptr && !ci->is_value_type) {
                        const bool dependent = mentions_type_param(*exact_class);
                        const std::string object = node.annotations.unbound_method_class.has_value() ? receiver_text : "this";
                        const std::vector<ResolvedParam> params =
                            substitute_params(m->params, m->type_params, concrete_ids, ctx_);
                        return object + "->" + bare_reference_inner_type(*recv_type, own_.dotted_name, &ctx_) + "::" +
                               (dependent ? "template " : "") +
                               dispatched_body_cpp_name(*ci, *m, cpp_method_name(attr, false), ctx_) + "<" +
                               render_tmpl_args(&m->params, m->type_params) + ">(" +
                               render_bound_args(node, by_ast, &params,
                                                 kwonly_call_struct_type(m, ci, "", &recv_type->id, spelled(*m))) +
                               ")";
                    }
                    std::string cpp_name = ci != nullptr ? cpp_method_name(attr, ci->is_value_type) : attr;
                    std::string dot_or_arrow =
                        (receiver_text == "this") ? "->" : ((ci != nullptr && ci->is_value_type) ? "." : "->");
                    std::vector<ResolvedParam> subst_params =
                        m != nullptr ? substitute_params(m->params, m->type_params,
                                                                                    concrete_ids, ctx_)
                                     : std::vector<ResolvedParam>();
                    // Same bundling as an ordinary inferred call to this
                    // method (kwonly_call_struct_type's own doc comment) --
                    // explicit call-site instantiation changes nothing about
                    // how the trailing kwonly-bundle argument is spelled.
                    KwBundle kw_struct_type = kwonly_call_struct_type(
                        m, ci, "", recv_type.has_value() ? &recv_type->id : nullptr, m != nullptr && spelled(*m));
                    std::string tmpl_args =
                        render_tmpl_args(m != nullptr ? &m->params : nullptr,
                                          m != nullptr ? m->type_params : std::vector<ResolvedTypeParam>());
                    // A receiver whose own type still mentions a type
                    // parameter is a dependent expression, so C++ needs the
                    // `template` disambiguator before an explicitly
                    // instantiated member -- without it `xs->sort<U>(...)`
                    // parses `<` as less-than. A bare `self`/`this` receiver
                    // is the same dependent-expression case whenever the
                    // enclosing class itself is generic (its pointee type
                    // depends on the class template's own parameter, e.g.
                    // `self.index(item)` reaching a base `list[T]` method
                    // from inside `class ObservableList[T](list[T])`), even
                    // though `recv_type`'s own TypeId is the concrete
                    // `ObservableList<T>` instantiation and carries no bare
                    // type-param id of its own to detect here.
                    bool dependent_receiver =
                        (receiver_text == "this" ? enclosing_class_is_generic_ : auto_param_depth_ > 0) ||
                        (recv_type.has_value() &&
                         (recv_type->is_type_param || mentions_type_param(recv_type->id)));
                    return receiver_text + dot_or_arrow + (dependent_receiver ? "template " : "") + cpp_name + "<" +
                           tmpl_args + ">(" +
                           render_bound_args(node, by_ast, m != nullptr ? &subst_params : nullptr, kw_struct_type) +
                           ")";
                }
                if (sub_base != nullptr && sub_base->kind() == "Name") {
                    std::string fname = sub_base->string_field("id").value_or("");
                    if (node.annotations.builtin_variant.has_value()) fname = *node.annotations.builtin_variant;
                    auto fit = own_.functions.find(fname);
                    if (fit != own_.functions.end()) {
                        std::vector<ResolvedParam> subst_params = substitute_params(
                            fit->second.params, fit->second.type_params, concrete_ids, ctx_);
                        KwBundle kw_struct_type = kwonly_call_struct_type(&fit->second, nullptr, "", nullptr, spelled(fit->second));
                        std::string tmpl_args = render_tmpl_args(&fit->second.params, fit->second.type_params);
                        return cpp_safe_identifier(fname) + "<" + tmpl_args + ">(" +
                               render_bound_args(node, by_ast, &subst_params, kw_struct_type) + ")";
                    }
                    auto sym_it = own_.symbol_table.find(fname);
                    if (sym_it != own_.symbol_table.end() && sym_it->second.module != own_.dotted_name &&
                        ctx_.all_interfaces != nullptr) {
                        auto imp_it = ctx_.all_interfaces->find(sym_it->second.module);
                        if (imp_it != ctx_.all_interfaces->end()) {
                            auto ffit = imp_it->second.functions.find(sym_it->second.name);
                            if (ffit != imp_it->second.functions.end()) {
                                std::vector<ResolvedParam> subst_params = substitute_params(
                                    ffit->second.params, ffit->second.type_params, concrete_ids, ctx_);
                                KwBundle kw_struct_type = kwonly_call_struct_type(
                                    &ffit->second, nullptr, module_namespace(sym_it->second.module) + "::", nullptr,
                                    spelled(ffit->second));
                                std::string tmpl_args =
                                    render_tmpl_args(&ffit->second.params, ffit->second.type_params);
                                // Namespace-qualified for the same reason as the non-generic
                                // branch above -- see its comment.
                                return module_namespace(sym_it->second.module) + "::" +
                                       cpp_safe_identifier(sym_it->second.name) + "<" + tmpl_args + ">(" +
                                       render_bound_args(node, by_ast, &subst_params, kw_struct_type) +
                                       ")";
                            }
                        }
                    }
                }
            }
        return std::nullopt;
    }

    std::string emit_dunder_call(const TypedNode& node, std::map<const AstNode*, const TypedNode*>& by_ast,
                                 const std::string& receiver_text) {

                const std::optional<ResolvedType>& recv_type = node.children[0].type;
                const ClassInterface* ci = recv_type.has_value() ? find_class_interface(recv_type->id, ctx_) : nullptr;
                const ResolvedFunction* m =
                    bound_signature(ci != nullptr ? find_method_recursive(*ci, "__call__", ctx_) : nullptr, node);
                std::string cpp_name = ci != nullptr ? cpp_method_name("__call__", ci->is_value_type) : "operator()";
                // `this` is always a real C++ pointer, even inside a
                // @value_type class's own methods (a value type's `self`
                // is never spelled `NatPy::rt::Ref<T>`/`.` inside its own body the way
                // an external receiver of the same type is) -- mirrors
                // emit_attribute's identical `base == "this"` exception for
                // plain field access.
                std::string dot_or_arrow = (receiver_text == "this") ? "->" : ((ci != nullptr && ci->is_value_type) ? "." : "->");
                return receiver_text + dot_or_arrow + cpp_name + "(" +
                       render_bound_args(node, by_ast, m != nullptr ? &m->params : nullptr,
                                         kwonly_call_struct_type(m, ci, "", recv_type.has_value() ? &recv_type->id : nullptr)) +
                       ")";
    }

    // A call to a compiler-intrinsic stdlib function (TypedAnnotations::stdlib_intrinsic_call, set by
    // checker.cpp's identity-based resolution): `fname` is the canonical stdlib name, never the
    // call-site spelling.
    std::string emit_stdlib_intrinsic_call(const TypedNode& node,
                                            const std::map<const AstNode*, const TypedNode*>& by_ast) {
        const std::string& fname = *node.annotations.stdlib_intrinsic_call;
        if (fname == "is_dataclass") {
            // The result is a compile-time constant (checker.cpp), but the argument expression must
            // still be evaluated for its side effects -- a comma-expression evaluates and discards it.
            std::string bool_text = node.annotations.constant_bool.value_or(false) ? "true" : "false";
            if (node.children.empty()) return bool_text;
            return "((void)(" + emit_expr(node.children[0]) + "), " + bool_text + ")";
        }
        if (node.children.empty()) return "0";
        if (fname == "astuple") {
            // astuple(x) -> tuple[T0, ..., Tn] (dataclasses.md): a plain
            // `std::make_tuple(x->f0, x->f1, ...)` -- x's own field list,
            // re-derived structurally here (not carried from checker.cpp)
            // via the same collect_value_type_fields constructor-order
            // walk emit_header.cpp's own constructor synthesis uses.
            const std::optional<ResolvedType>& arg_type = node.children[0].type;
            const ClassInterface* ci = arg_type.has_value() ? find_class_interface(arg_type->id, ctx_) : nullptr;
            bool arg_is_value = arg_type.has_value() && arg_type->category == TypeCategory::Value;
            std::string accessor = arg_is_value ? "." : "->";
            const std::string text = emit_expr(node.children[0]);
            const bool path = is_place(node.children[0]) || is_bare_self_or_cls_name(node.children[0]);
            const std::string instance_text = path ? text : fresh_temp_name("__instance");
            if (!path) own_prelude_->add("auto " + instance_text + " = " + text + ";", !released_quietly(arg_type));
            std::string joined;
            if (ci != nullptr) {
                bool first = true;
                for (const ResolvedField& f : collect_value_type_fields(*ci, ctx_)) {
                    if (!first) joined += ", ";
                    first = false;
                    joined += instance_text + accessor + cpp_safe_identifier(f.name);
                }
            }
            const std::string built = "std::make_tuple(" + joined + ")";
            return arg_is_value || ci == nullptr ? built : "(" + require_exact(*arg_type, instance_text, "astuple") + ", " + built + ")";
        }

        if (fname == "asdict") {
            // asdict(x) -> dict[str, object] (dataclasses.md): shallow --
            // each field is boxed to `object` (wrap_box, the same helper
            // every implicit value-into-object conversion uses) and
            // inserted under its own field name; a nested dataclass
            // field is boxed as an opaque `object`, not recursed into.
            const std::optional<ResolvedType>& arg_type = node.children[0].type;
            const ClassInterface* ci = arg_type.has_value() ? find_class_interface(arg_type->id, ctx_) : nullptr;
            bool arg_is_value = arg_type.has_value() && arg_type->category == TypeCategory::Value;
            std::string accessor = arg_is_value ? "." : "->";
            const std::string instance_text = emit_expr(node.children[0]);
            const HeldValue instance = hold_value(instance_text, is_place(node.children[0]), "__instance");
            const bool nullable = node.type.has_value() && node.type->id.args.size() == 2 && node.type->id.args[1].nullable;
            std::string dict_t = render_imported_name("builtins", "dict") + "<NatPy::rt::Ref<" +
                                  render_imported_name("builtins", "str") + ">, " +
                                  (nullable ? kNullableObjectRefCppType : kObjectRefCppType) + ">";
            std::ostringstream oss;
            oss << "[&] { " << instance.decl;
            if (ci != nullptr && !arg_is_value) oss << require_exact(*arg_type, instance.name, "asdict") << "; ";
            oss << "auto __d = NatPy::rt::natpy_make_ref<" << dict_t << ">(); ";
            if (ci != nullptr) {
                for (const ResolvedField& f : collect_value_type_fields(*ci, ctx_)) {
                    std::string field_text = instance.name + accessor + cpp_safe_identifier(f.name);
                    std::optional<ResolvedType> field_type = f.type;
                    oss << "__d->setitem(" << render_str_literal(f.name) << ", "
                        << wrap_box(field_text, field_type, /*place=*/true) << "); ";
                }
            }
            oss << "return __d; }()";
            return oss.str();
        }

        if (fname == "replace") {
            // replace(x, **changes) -> SameType (dataclasses.md):
            // synthesizes `ClassName(f0, f1, ...)` over x's own field
            // list, substituting each field replace_kwarg_names records
            // an override for (checker.cpp) with that child's already-
            // type-checked expression, and reading the rest straight off
            // `x`. `x` is evaluated once, then the overrides in source order (CPython's order; C++
            // leaves constructor-argument order unspecified), so both bind to locals of an IIFE unless
            // `x` is a plain name, at most one override exists and no override can rebind it.
            const std::optional<ResolvedType>& arg_type = node.children[0].type;
            const ClassInterface* ci = arg_type.has_value() ? find_class_interface(arg_type->id, ctx_) : nullptr;
            bool arg_is_value = arg_type.has_value() && arg_type->category == TypeCategory::Value;
            std::string accessor = arg_is_value ? "." : "->";
            const std::vector<std::string>& names =
                node.annotations.replace_kwarg_names.has_value() ? *node.annotations.replace_kwarg_names
                                                                   : std::vector<std::string>{};
            std::string class_name = arg_type.has_value() ? render_class_name(arg_type->id) +
                                                                render_generic_args(arg_type->id, own_.dotted_name, &ctx_)
                                                          : "NatPy::rt::object";
            bool inline_form = node.children[0].ast != nullptr && node.children[0].ast->kind() == "Name" &&
                               node.children.size() <= 2 && !node.annotations.replace_override_rebinds;
            std::string instance_text = inline_form ? emit_expr(node.children[0]) : "__natpy_replaced";
            std::string prologue;
            if (!inline_form) prologue = "auto __natpy_replaced = " + emit_expr(node.children[0]) + "; ";
            std::vector<ResolvedField> fields;
            if (ci != nullptr) fields = collect_value_type_fields(*ci, ctx_);
            std::vector<std::string> override_texts;
            for (size_t i = 0; i < names.size() && i + 1 < node.children.size(); ++i) {
                const TypedNode& value = node.children[i + 1];
                std::string text = emit_expr(value);
                // A subclass into a `Base | None` field: C++ won't chain the two conversions.
                for (const ResolvedField& f : fields) {
                    if (f.name != names[i] || !f.type.nullable || f.type.is_type_param) continue;
                    text = upcast_ref_into_nullable(text, value.type, cpp_storage_type(f.type, own_.dotted_name, &ctx_),
                                                    already_at_slot_type(value));
                }
                if (inline_form) {
                    override_texts.push_back(std::move(text));
                    continue;
                }
                std::string local = "__natpy_override" + std::to_string(i);
                prologue += "std::remove_cv_t<decltype(" + instance_text + accessor + cpp_safe_identifier(names[i]) +
                            ")> " + local + " = " + text + "; ";
                override_texts.push_back("std::move(" + local + ")");
            }
            std::string joined;
            if (ci != nullptr) {
                bool first = true;
                for (const ResolvedField& f : fields) {
                    if (!f.init) continue;
                    if (!first) joined += ", ";
                    first = false;
                    bool overridden = false;
                    for (size_t i = 0; i < override_texts.size(); ++i) {
                        if (names[i] == f.name) {
                            joined += override_texts[i];
                            overridden = true;
                            break;
                        }
                    }
                    if (!overridden) joined += instance_text + accessor + cpp_safe_identifier(f.name);
                }
            }
            const bool init = ci != nullptr && constructs_through_init(*ci, ctx_);
            std::string construct = arg_is_value ? class_name + "(" + joined + ")"
                                                 : std::string("NatPy::rt::") + (init ? "natpy_make_init<" : "natpy_make_ref<") +
                                                       class_name + ">(" + joined + ")";
            const std::string check =
                arg_is_value || ci == nullptr ? std::string() : require_exact(*arg_type, instance_text, "replace");
            if (inline_form) return check.empty() ? construct : "(" + check + ", " + construct + ")";
            return "[&]() { " + prologue + (check.empty() ? "" : check + "; ") + "return " + construct + "; }()";
        }


        if (fname == "array") {
            // A plain constructor call of the checker-resolved `array[T]`.
            const ClassInterface* ci = node.type.has_value() ? find_class_interface(node.type->id, ctx_) : nullptr;
            if (ci == nullptr) return "0";
            // `array(tc, [a, b, c])`: the elements go straight into the new array, without the list.
            if (node.children.size() == 2 && number_display(node.children[1]) && node.type->id.args.size() == 1) {
                const std::string elem = node.type->id.args[0].name == "float" ? "double" : "int64_t";
                std::string values;
                for (const TypedNode& e : node.children[1].children) {
                    const std::string value = emit_expr(e);
                    const bool converted = e.annotations.conversions.has(ConversionKind::Number);
                    values += (values.empty() ? "" : ", ") +
                              (converted ? value : "static_cast<" + elem + ">(" + value + ")");
                }
                return render_class_name(node.type->id) + render_generic_args(node.type->id, own_.dotted_name, &ctx_) +
                       "::natpy_from_values(" + emit_expr(node.children[0]) + ", {" +
                       values + "})";
            }
            return emit_constructor_call(*ci, node, by_ast, node.type->id);
        }

        if (fname == "deepcopy") {
            // copy.deepcopy(x) -> T (05-stdlib/modules.md's `copy` row):
            // dispatch into emit_deepcopy_value, which re-derives the
            // recursive-copy shape structurally from `x`'s own static
            // type, exactly the same "codegen re-derives the field
            // list" split astuple/asdict/replace above establish.
            const std::optional<ResolvedType>& arg_type = node.children[0].type;
            std::string instance_text = emit_expr(node.children[0]);
            if (!arg_type.has_value()) return instance_text;
            return emit_deepcopy(instance_text, is_place(node.children[0]), *arg_type);
        }
        return "0";
    }

    std::string emit_call(const TypedNode& node) {
        if (node.ast == nullptr) return "0";
        if (node.annotations.fixed_tuple_method.has_value() && !node.children.empty()) {
            std::string out = "NatPy::rt::natpy_tuple_" + *node.annotations.fixed_tuple_method + "(";
            for (size_t i = 0; i < node.children.size(); ++i) {
                if (i != 0) out += ", ";
                out += i >= 2 ? "static_cast<int64_t>(" + emit_expr(node.children[i]) + ")" : emit_expr(node.children[i]);
            }
            return out + ")";
        }
        const AstNode& call_ast = *node.ast;
        const AstNode* func = call_ast.child("func");
        if (func == nullptr) return "0";

        std::map<const AstNode*, const TypedNode*> by_ast;
        for (const TypedNode& c : node.children) by_ast[c.ast] = &c;

        if (node.annotations.stdlib_intrinsic_call.has_value()) {
            return emit_stdlib_intrinsic_call(node, by_ast);
        }
        if (std::optional<std::string> fused = emit_fused_comprehension(node, by_ast)) return *fused;

        bool has_receiver = node.annotations.call_binding.has_value() && node.annotations.call_binding->has_receiver;
        std::string receiver_text;
        if (forced_call_receiver_text_.has_value()) {
            // emit_for's generator-receiver-lifetime hoist (see
            // forced_call_receiver_text_'s own comment): use the already-
            // materialized local instead of re-evaluating (and re-emitting)
            // node.children[0], which would just reconstruct the very
            // temporary this override exists to avoid depending on. Single-
            // shot: only the one Call node emit_for is currently hoisting
            // for should ever see this set.
            receiver_text = *forced_call_receiver_text_;
            forced_call_receiver_text_.reset();
        } else if (has_receiver && !node.children.empty() && !is_super_zero_arg_call_ast(node.children[0].ast)) {
            // A `super()` receiver has no C++ expression form at all -- the
            // dedicated `super().<method>(...)` branch below lowers the call
            // to a statically base-qualified one on the implicit `this`, so
            // emitting children[0] here would only produce the invalid,
            // unused text `super()`.
            receiver_text = emit_receiver_expr(node.children[0]);
            if (receiver_text != "this" && receiver_copy_needed(node)) {
                receiver_text = "NatPy::rt::natpy_copy(" + receiver_text + ")";
            }
        }

        // An *inferred* call to a generic callee carries the same annotation an
        // explicitly-instantiated one does (checker.cpp's
        // infer_generic_return_type), so both go through one emission path and
        // the C++ never has to re-deduce what the checker already decided.
        if ((func->kind() == "Name" || func->kind() == "Attribute") &&
            node.annotations.explicit_call_type_args.has_value()) {
            if (std::optional<std::string> generic_call =
                    emit_generic_call_with_type_args(node, by_ast, func, receiver_text)) {
                return *generic_call;
            }
        }

        if (node.annotations.calls_value) {
            const std::string callee = emit_expr(node.children[0]);
            return callee + "(" + render_raw_args(node, by_ast) + ")";
        }

        if (has_receiver && node.annotations.attr_dunder_call) {
            return emit_dunder_call(node, by_ast, receiver_text);
        }

        if (func->kind() == "Name") {
            std::string fname = node.annotations.builtin_variant.value_or(func->string_field("id").value_or(""));

            // `list(SomeEnum)`/`tuple(SomeEnum)`/`sorted(SomeEnum, ...)`/`reversed(SomeEnum)`
            // (SomeEnum the CLASS itself, known-gaps.md #9): checker.cpp's type_of_call sets
            // `enum_class_builtin_call` on exactly these four call shapes -- see typed_ir.h's own
            // comment on that annotation for why none of these builtins' ordinary codegen paths
            // (all built below, further down in this very function) can accept a `type[C]`
            // argument. Read here, ahead of every other branch, the same "checker sets a narrow
            // annotation, emit_call reads it first" precedent as is_list_from_range_call just below.
            if (node.annotations.enum_class_builtin_call != TypedAnnotations::EnumClassBuiltinCall::None) {
                return emit_enum_class_builtin_call(node);
            }

            // `cls(...)` inside a @classmethod (see checker.cpp's matching
            // type_of_call branch): the receiver names the enclosing class
            // itself, so this constructs a new instance, exactly like a
            // bare `ClassName(...)` call -- but `fname` is the receiver's
            // own spelling (`cls`, or whatever it was named), not the
            // class's name, so it can't be found via class_id_for_name
            // below. receiver_class_for_construction_ is only non-null
            // while emitting a @classmethod's own body (emit_method).
            if (receiver_class_for_construction_ != nullptr && !receiver_name_.empty() && fname == receiver_name_) {
                return emit_constructor_call(*receiver_class_for_construction_, node, by_ast,
                                              receiver_class_for_construction_->id);
            }

            // `__call__` dispatch (functions-and-calls.md §7): checker.cpp's
            // type_of_call pushes the callee expression itself as the
            // receiver child (node.children[0]) and sets has_receiver when
            // `fname` names a local/param/field bound to a class instance
            // whose class defines __call__. Route it the same way an
            // Attribute-callee instance method call is routed below.
            if (has_receiver) return emit_dunder_call(node, by_ast, receiver_text);

            if (node.annotations.is_next_call && !node.children.empty()) {
                // `next(it)` / `next(it, default)`: natpy_next advances the iterator, or the raw handle of a generator,
                // once (generator.h).
                const std::string item = node.type.has_value() ? cpp_storage_type(*node.type, own_.dotted_name, &ctx_)
                                                               : std::string(kObjectRefCppType);
                if (std::optional<std::string> found = emit_next_of_genexpr(node, item)) return *found;
                const std::string source = emit_expr(node.children[0]);
                if (!node.annotations.next_call_has_default || node.children.size() < 2) {
                    return "NatPy::rt::natpy_next<" + item + ", " + qualified_generic_class_name("StopIteration", ctx_) + ">(" +
                           source + ")";
                }
                const bool none = node.children[1].type.has_value() && node.children[1].type->is_none_marker;
                return "NatPy::rt::natpy_next_or<" + item + ">(" + source + ", " +
                       (none && node.type.has_value() ? none_literal_for(*node.type)
                                                      : upcast_into_marked_slot(emit_stored_value_expr(node.children[1]), node.children[1])) + ")";
            }

            // The builtin-name lowerings below apply only when the name still denotes the builtin (checker.cpp
            // records a local or module-level rebinding as `callee_name_rebound`).
            static const std::string kNoBuiltinName;
            const std::string& bname = node.annotations.callee_name_rebound ? kNoBuiltinName : fname;
            if (bname == "isinstance" && node.annotations.constant_bool.has_value()) {
                // Decided by the operand's static type (checker.cpp's static_isinstance_outcome).
                return *node.annotations.constant_bool ? "true" : "false";
            }
            if (bname == "isinstance" && !node.children.empty()) {
                // `isinstance(Name, ClassRef)` (memory-model.md's downcasting
                // resolution): lowers directly to an NTI test
                // (`natpy_isa<T>`). The class reference (args[1]) is a type
                // name, not a value expression -- checker.cpp deliberately
                // never types it into a child, so its C++ spelling is
                // re-derived here straight from the raw AST.
                const std::vector<AstValue>& raw_args = call_ast.list("args");
                const std::optional<ResolvedType>& operand_type = node.children[0].type;
                std::string operand_text = emit_expr(node.children[0]);
                // One test may read the operand several times.
                if (operand_type.has_value() && operand_type->category != TypeCategory::Value &&
                    !operand_type->is_generator && raw_args.size() == 2 && raw_args[1].is_node() &&
                    (raw_args[1].as_node().kind() == "Tuple" || operand_type->id.name == "object") &&
                    evaluation_order().effect(node.children[0], {}) == EvalEffect::Effectful) {
                    const std::string local = fresh_temp_name("__operand");
                    own_prelude_->add("auto " + local + " = " + operand_text + ";", !released_quietly(operand_type));
                    operand_text = local;
                }
                // The answer the operand's static type gives, behind the operand's own effects.
                auto decided = [&](bool answer) -> std::string {
                    const TypedNode& operand = node.children[0];
                    const bool inert = is_side_effect_free_leaf(operand) || operand.kind == TypedNodeKind::Name;
                    if (answer && operand_type->nullable) return "(" + operand_text + ").has_value()";
                    const std::string text = answer ? "true" : "false";
                    return inert ? text : "((void)(" + operand_text + "), " + text + ")";
                };
                // `isinstance(self, Derived)`/`isinstance(cls, Derived)`:
                // the operand is the implicit receiver, which resolves to
                // the bare C++ `this` pointer (resolved_name's own
                // `receiver_name_` special case) rather than a
                // `NatPy::rt::Ref<T>`/`NullableRef<T>` handle -- `this` is
                // already the raw pointer the NTI test takes, and has no
                // `.operator->()` of its own to call.
                std::string operand_raw_ptr_text =
                    operand_text == "this" ? operand_text
                    // A `T` may be a number, a tuple or a `@value_type`, tested as the object it boxes to.
                    : operand_type.has_value() && operand_type->is_type_param
                        ? "NatPy::rt::natpy_to_nullable_object(" + operand_text + ").get()"
                        : operand_text + ".get()";
                // NTI tests (runtime-type-info.md §5) are null-safe and look through a variance view to the object
                // it shows (generic-variance.md §6), so the raw pointer goes in as is.
                std::string operand_ptr_text = operand_raw_ptr_text;

                // `isinstance(x, item_type)` where `item_type` is a value (a parameter/local typed `type`/`type[T]`,
                // checker.cpp's isinstance_dynamic_target): an NTI test against the TypeInfo the target descriptor
                // describes (runtime-type-info.md §5). A value-typed operand's class is exactly its own type.
                if (node.annotations.isinstance_dynamic_target && node.children.size() > 1) {
                    std::string target_text = emit_expr(node.children[1]);
                    // A generator's raw coroutine handle is tested as the `_Generator[T]` object it would become.
                    if (operand_type.has_value() && operand_type->is_generator) {
                        return "NatPy::rt::natpy_isinstance_type(" + target_text + ".get(), (" +
                               generator_into_slot(emit_expr(node.children[0]), node.children[0], std::nullopt) +
                               ").get())";
                    }
                    if (operand_type.has_value() && operand_type->category == TypeCategory::Value) {
                        return "NatPy::rt::natpy_isinstance_type_value<" +
                               cpp_storage_type(*operand_type, own_.dotted_name, &ctx_) + ">(" + target_text +
                               ".get())";
                    }
                    return "NatPy::rt::natpy_isinstance_type(" + target_text + ".get(), " +
                           operand_raw_ptr_text + ")";
                }

                const std::vector<TypeId>& targets = node.annotations.isinstance_targets;
                std::vector<std::string> checks;
                for (const TypeId& target : targets) {
                    std::string check = isinstance_test(target, *operand_type, operand_text, operand_ptr_text);
                    // One that cannot hold drops out of the chain of a tuple.
                    if (targets.size() == 1 || check != "false") checks.push_back(std::move(check));
                }
                const bool is_value = operand_type->category == TypeCategory::Value;
                if (checks.empty()) return is_value ? decided(false) : "false";
                if (is_value && std::find(checks.begin(), checks.end(), "true") != checks.end()) return decided(true);
                if (checks.size() == 1 && checks[0] == "false") return is_value ? decided(false) : "false";
                std::string joined = checks[0];
                for (size_t i = 1; i < checks.size(); ++i) joined += " || " + checks[i];
                return call_ast.list("args")[1].as_node().kind() == "Tuple" ? "(" + joined + ")" : joined;
            }

            if ((bname == "print" || bname == "str" || bname == "repr")) {
                // print/str/repr (checker.cpp's matching type_of_call cases)
                // dispatch through the runtime library's variadic
                // natpy_print/natpy_str/natpy_repr templates (repr.h) --
                // C++ overload resolution + partial ordering handles the
                // per-type stringification, so no per-type branching is
                // needed at the call site.
                // `repr()` of an erased IntEnum/StrEnum cannot go through the
                // generic template: once erased, the value is an ordinary
                // int/str and would repr as one, losing CPython's
                // `<MyInt.A0: 1>`. The enum's own header-emitted reverse
                // lookup supplies it. `str()` needs no such redirect -- since
                // CPython 3.11 IntEnum/StrEnum inherit `int.__str__`/
                // `str.__str__`, so the erased spelling is already correct.
                if (bname == "repr" && node.children.size() == 1 && node.children[0].type.has_value()) {
                    if (const ClassInterface* eci = find_class_interface(node.children[0].type->id, ctx_)) {
                        if (natpy::sema::is_erased_enum_kind(eci->enum_kind) && !node.children[0].type->nullable) {
                            return render_erased_enum_helper(*eci, "repr") + "_of(" + emit_expr(node.children[0]) + ")";
                        }
                    }
                }
                if (bname == "print" && !node.annotations.print_keywords.empty()) {
                    const size_t npos = node.children.size() - node.annotations.print_keywords.size();
                    std::string sep = "nullptr", end = "nullptr", flush = "false";
                    for (size_t k = 0; k < node.annotations.print_keywords.size(); ++k) {
                        const TypedNode& kv = node.children[npos + k];
                        bool none = kv.type.has_value() && kv.type->is_none_marker;
                        std::string text = none ? "nullptr" : emit_expr(kv);
                        const std::string& kname = node.annotations.print_keywords[k];
                        (kname == "sep" ? sep : kname == "end" ? end : flush) = text;
                    }
                    std::string call = "NatPy::rt::natpy_print_ex(" + sep + ", " + end + ", " + flush;
                    for (size_t i = 0; i < npos; ++i) call += ", " + emit_printed_arg(node.children[i]);
                    return call + ")";
                }
                if (bname == "str" && node.children.empty()) return render_str_literal("");
                std::string prefix = bname == "print" ? "NatPy::rt::natpy_print" : (bname == "str" ? "NatPy::rt::natpy_str" : "NatPy::rt::natpy_repr");
                std::string args;
                for (size_t i = 0; i < node.children.size(); ++i) {
                    if (i != 0) args += ", ";
                    const std::string arg = emit_printed_arg(node.children[i]);
                    args += bname == "repr" ? with_enum_repr(node.children[i], arg) : arg;
                }
                // natpy_str/natpy_repr already return `Ref<builtins::str>`
                // directly (repr.h) -- no extra `natpy_make_ref<str>(...)` wrap
                // needed at the call site.
                return prefix + "(" + args + ")";
            }

            if (bname == "hash" && !node.children.empty()) {
                return "NatPy::rt::natpy_hash(" + emit_expr(node.children[0]) + ")";
            }

            if (bname == "id" && !node.children.empty() && !node.annotations.call_binding.has_value()) {
                return "NatPy::rt::natpy_id(" + emit_expr(node.children[0]) + ")";
            }

            if (bname == "ord" && !node.children.empty()) {
                return "NatPy::rt::natpy_ord(" + emit_expr(node.children[0]) + ")";
            }

            if (bname == "chr" && !node.children.empty()) {
                return "NatPy::rt::natpy_chr(" + emit_expr(node.children[0]) + ")";
            }

            if (bname == "issubclass" && node.annotations.constant_bool.has_value()) {
                return *node.annotations.constant_bool ? "true" : "false";
            }
            if (bname == "issubclass" && node.children.size() == 2) {
                // Two `type` values (checker.cpp): an NTI ancestry test (runtime-type-info.md §5a).
                return "NatPy::rt::natpy_issubclass(" + emit_expr(node.children[0]) + ".get(), " +
                       emit_expr(node.children[1]) + ".get())";
            }

            if (bname == "callable" && node.annotations.constant_bool.has_value()) {
                // The result is a compile-time constant (checker.cpp), but
                // the argument expression must still be evaluated for its
                // side effects (Python semantics) -- a comma-expression
                // evaluates it and discards the value.
                std::string bool_text = *node.annotations.constant_bool ? "true" : "false";
                if (node.children.empty()) return bool_text;
                return "((void)(" + emit_expr(node.children[0]) + "), " + bool_text + ")";
            }


            if (bname == "abs" && !node.children.empty()) {
                if (node.annotations.resolved_dunder.has_value() &&
                    *node.annotations.resolved_dunder == "__abs__") {
                    // __abs__ has no C++ operator token (operators-dunders.md
                    // §1) -- unlike __neg__/__invert__/__pos__, which lower
                    // to real unary operators, abs() on a user-defined type
                    // must dispatch via a plain named method call. __abs__
                    // is deliberately left unrenamed by cpp_method_name (like
                    // __hash__/__repr__/__str__/__len__/__contains__), so
                    // this is literally `arg->__abs__()` (or `arg.__abs__()`
                    // for a @value_type argument, mirroring the __call__
                    // dot-or-arrow precedent above).
                    return emit_member_prefix(node.children[0]) + "__abs__()";
                }
                if (!native_scalar_cpp_type(node.children[0].type).empty() && !native_scalar_cpp_type(node.type).empty()) {
                    return std::string("NatPy::rt::natpy_native_abs(") +
                           emit_expr(node.children[0]) + ")";
                }
                if (!native_scalar_cpp_type(node.children[0].type).empty()) {
                    return "static_cast<int64_t>(" + emit_expr(node.children[0]) + ")";
                }
                const std::string operand = emit_expr(node.children[0]);
                const bool flag = node.children[0].type.has_value() && node.children[0].type->id.name == "bool";
                return flag ? "static_cast<int64_t>(" + operand + ")" : "NatPy::rt::natpy_abs(" + operand + ")";
            }

            if (node.children.empty() && bname == "int") return "INT64_C(0)";
            if (node.children.empty() && bname == "float") return "0.0";
            if (node.children.empty() && bname == "bool") return "false";
            if (bname == "int" && node.children.size() == 2) {
                return "NatPy::rt::natpy_parse_int_base(" + emit_expr(node.children[0]) + "->bytes(), " +
                       emit_expr(node.children[1]) + ")";
            }

            if ((bname == "int" || bname == "float") && node.children.size() == 1) {
                if (node.annotations.resolved_dunder.has_value() &&
                    (*node.annotations.resolved_dunder == "__from_str_int__" ||
                     *node.annotations.resolved_dunder == "__from_str_float__" ||
                     *node.annotations.resolved_dunder == "__from_object__")) {
                    // int(s)/float(s) on a non-nullable str argument
                    // (dunder-methods.md §3): leaf runtime intrinsic, not a
                    // dunder dispatch -- `natpy_rt/numeric.h`'s
                    // natpy_parse_int/natpy_parse_float, fed the str's raw
                    // UTF-8 bytes.
                    std::string helper = bname == "int" ? "natpy_parse_int" : "natpy_parse_float";
                    if (*node.annotations.resolved_dunder == "__from_object__") {  // `int(s or 0)`
                        return "NatPy::rt::" + helper + "(" + emit_expr(node.children[0]) + ")";
                    }
                    return "NatPy::rt::" + helper + "(" + emit_expr(node.children[0]) + "->bytes())";
                }
                if (node.annotations.resolved_dunder.has_value()) {
                    // int(obj)/float(obj) via a user-defined __int__/
                    // __float__ (dunder-methods.md §3): no C++ operator
                    // token, so -- exactly like __abs__ -- this is a plain
                    // by-name method call, unrenamed.
                    return emit_member_prefix(node.children[0]) +
                           *node.annotations.resolved_dunder + "()";
                }
                // Primitive-to-primitive cast (dunder-methods.md §3:
                // int(3.5), float(2)) -- a direct static_cast, no dunder
                // dispatch involved.
                std::string target_t = bname == "int" ? "int64_t" : "double";
                const std::optional<ResolvedType>& arg_type = node.children[0].type;
                if (bname == "int" && arg_type.has_value() && natpy::sema::is_native_cpp(*arg_type)) {
                    return "NatPy::rt::natpy_int_from_native(" + emit_expr(node.children[0]) + ")";
                }
                if (bname == "int" && arg_type.has_value() && arg_type->id.module.empty() &&
                    arg_type->id.name == "float") {
                    return "NatPy::rt::natpy_float_to_int(" + emit_expr(node.children[0]) + ")";
                }
                return "static_cast<" + target_t + ">(" + emit_expr(node.children[0]) + ")";
            }

            if (bname == "bool" && !node.children.empty()) {
                if (node.children[0].type.has_value() && node.children[0].type->is_none_marker) {
                    return after_running(emit_expr(node.children[0]), "false");
                }
                // bool(x) (dunder-methods.md §3): a numeric primitive
                // (int/float/bool) converts the ordinary C++ way -- no
                // helper call, zero overhead, matching every other already-
                // bool-or-numeric condition's direct path. Anything else
                // (a compiled reference or @value_type class, dunder-
                // resolved or not -- checker.cpp's matching type_of_call
                // branch only records *whether* a `__bool__` was found, it
                // doesn't need to, since natpy_truthy's own `if constexpr`
                // reaches the identical answer at zero runtime cost) routes
                // through natpy_truthy, whose three overloads (Ref<T>/
                // NullableRef<T>/value struct, dunder_concepts.h) also
                // subsume the null-is-`false` check for a nullable/Optional
                // argument -- no need to duplicate that here.
                const std::optional<ResolvedType>& arg_type = node.children[0].type;
                bool arg_is_primitive = arg_type.has_value() && arg_type->category == TypeCategory::Value &&
                                         !arg_type->nullable && arg_type->id.module.empty() &&
                                         (arg_type->id.name == "int" || arg_type->id.name == "float" ||
                                          arg_type->id.name == "bool");
                if (arg_is_primitive) {
                    return "static_cast<bool>(" + emit_expr(node.children[0]) + ")";
                }
                return "NatPy::rt::natpy_truthy(" + emit_expr(node.children[0]) + ")";
            }

            if (bname == "round" && !node.children.empty()) {
                if (node.annotations.resolved_dunder.has_value() &&
                    *node.annotations.resolved_dunder == "__round__") {
                    // round(obj) via a user-defined __round__ (dunder-
                    // methods.md §3): plain by-name method call, unrenamed,
                    // mirroring __abs__'s dispatch shape exactly.
                    std::string nd = node.annotations.round_ndigits ? emit_expr(node.children[1]) : "";
                    return emit_member_prefix(node.children[0]) + "__round__(" + nd + ")";
                }
                const std::string round_native = native_scalar_cpp_type(node.children[0].type);
                if (!round_native.empty()) {
                    const bool native_float = round_native == "float" || round_native == "double";
                    std::string x = "static_cast<" + std::string(native_float ? "double" : "int64_t") + ">(" +
                                    emit_expr(node.children[0]) + ")";
                    if (!node.annotations.round_ndigits) return "NatPy::rt::natpy_round_half_even(" + x + ")";
                    std::string rounded = "NatPy::rt::natpy_round_ndigits(" + x + ", static_cast<int64_t>(" +
                                          emit_expr(node.children[1]) + "))";
                    return native_float ? "static_cast<" + round_native + ">(" + rounded + ")" : rounded;
                }
                if (node.annotations.round_ndigits) {
                    const std::optional<ResolvedType>& xt = node.children[0].type;
                    bool is_float = xt.has_value() && xt->id.module.empty() && xt->id.name == "float";
                    return std::string("NatPy::rt::natpy_round_ndigits(static_cast<") +
                           (is_float ? "double" : "int64_t") + ">(" + emit_expr(node.children[0]) +
                           "), static_cast<int64_t>(" + emit_expr(node.children[1]) + "))";
                }
                return "NatPy::rt::natpy_round_half_even(" + emit_expr(node.children[0]) + ")";
            }

            if (bname == "pow" && node.children.size() == 2) {
                // Mirrors emit_binop's Pow branch exactly (operators-
                // dunders.md §5/§5a) -- same int-vs-float rounding rule.
                std::string p_lhs = emit_expr(node.children[0]);
                std::string p_rhs = emit_expr(node.children[1]);
                const std::string pow_native = native_scalar_cpp_type(node.type);
                if (pow_native == "float" || pow_native == "double") {
                    return "std::pow(static_cast<" + pow_native + ">(" + p_lhs + "), static_cast<" + pow_native + ">(" +
                           p_rhs + "))";
                }
                if (!pow_native.empty()) return "NatPy::rt::natpy_arith_pow(" + p_lhs + ", " + p_rhs + ")";
                if (typed_.native_numbers) {
                    if (std::optional<std::string> t =
                            native_numbers_binop("Pow", node, node.children[0], node.children[1], p_lhs, p_rhs)) {
                        return *t;
                    }
                }
                return python_number_pow(node, p_lhs, p_rhs);
            }

            if (bname == "pow" && node.children.size() == 3) {
                return "NatPy::rt::natpy_int_pow_mod(" + emit_expr(node.children[0]) + ", " +
                       emit_expr(node.children[1]) + ", " + emit_expr(node.children[2]) + ")";
            }

            if (bname == "divmod" && node.children.size() == 2) {
                // divmod(a, b) -> (a // b, a % b) (operators-dunders.md §5).
                // Two lowerings, chosen by checker.cpp's type_of_call "divmod" case:
                //  - both operands numeric primitives: built directly as a std::make_tuple(...)
                //    literal, reusing the floor-division identity FloorDiv's branch above already
                //    relies on, plus the sign-corrected modulo lowering just above, rather than a
                //    separate runtime function. Int-vs-float promotion mirrors pow()'s
                //    either-operand-is-float rule just above.
                //  - otherwise the resolved `__divmod__`/`__rdivmod__`, called by name exactly
                //    like emit_binop's own class-dunder branch calls `__floordiv__`.
                std::string d_lhs = emit_expr(node.children[0]);
                std::string d_rhs = emit_expr(node.children[1]);
                if (node.annotations.resolved_dunder.has_value()) {
                    return emit_dunder_call(node.children[0], node.children[1], d_lhs, d_rhs, node.annotations);
                }
                if (node.type.has_value() && !node.type->id.args.empty()) {
                    ResolvedType elem_type;
                    elem_type.id = node.type->id.args[0];
                    const std::string elem = native_scalar_cpp_type(elem_type);
                    if (!elem.empty()) {
                        const bool floating = elem == "float" || elem == "double";
                        return "NatPy::rt::" + (floating ? "natpy_native_divmod<" + elem + ">" : std::string("natpy_arith_divmod")) +
                               "(" + d_lhs + ", " + d_rhs + ")";
                    }
                }
                auto is_float_operand = [](const std::optional<ResolvedType>& t) {
                    return t.has_value() && t->category == TypeCategory::Value && t->id.module.empty() &&
                           t->id.name == "float";
                };
                bool float_result = is_float_operand(node.children[0].type) || is_float_operand(node.children[1].type);
                if (typed_.native_numbers && float_result && is_python_float_or_int(node.children[0].type) &&
                    is_python_float_or_int(node.children[1].type)) {
                    // -fnative-numbers: as on two `cython.double`s.
                    return "NatPy::rt::natpy_native_divmod<double>(" + d_lhs + ", " + d_rhs + ")";
                }
                return std::string("NatPy::rt::") + (float_result ? "natpy_fdivmod(" : "natpy_idivmod(") + d_lhs + ", " +
                       d_rhs + ")";
            }

            if ((bname == "max" || bname == "min") && node.annotations.is_multi_arg_max_min_call) {
                // checker.cpp's type_of_call has already confirmed every
                // argument shares one comparable type (mirroring pow()'s
                // int/float promotion, or else requiring an exact type
                // match), so a plain `<`-chasing chain works directly here
                // -- no common-ancestor unification needed (unlike Compare's
                // reference-class path just above), since every operand is
                // already the same C++ storage type. Mirrors the existing
                // single-iterable min/max (natpy_stdlib/builtins.py) exactly:
                // `if (best < candidate) best = candidate` for max, `if
                // (candidate < best) best = candidate` for min.
                bool float_result = node.type.has_value() && node.type->category == TypeCategory::Value &&
                                     node.type->id.module.empty() && node.type->id.name == "float";
                auto is_int_operand = [](const std::optional<ResolvedType>& t) {
                    return t.has_value() && t->category == TypeCategory::Value && t->id.module.empty() &&
                           t->id.name == "int";
                };
                const std::string minmax_native = native_scalar_cpp_type(node.type);
                const bool minmax_mixed = std::any_of(node.children.begin(), node.children.end(), [&](const TypedNode& c) {
                    return native_scalar_cpp_type(c.type) != native_scalar_cpp_type(node.type);
                });
                auto render_operand = [&](size_t i) {
                    std::string text = emit_expr(node.children[i]);
                    if (minmax_mixed && (!minmax_native.empty() || float_result || is_int_operand(node.type))) {
                        std::string cpp = !minmax_native.empty() ? minmax_native : float_result ? "double" : "int64_t";
                        return "static_cast<" + cpp + ">(" + text + ")";
                    }
                    if (float_result && is_int_operand(node.children[i].type)) {
                        return "static_cast<double>(" + text + ")";
                    }
                    return text;
                };
                // Nested calls compare the first operands before the last ones are evaluated: only for numbers, whose
                // comparison nobody sees.
                const bool compares_unseen =
                    node.children.size() == 2 || !minmax_native.empty() || float_result || is_int_operand(node.type);
                if (node.type.has_value() && node.type->category == TypeCategory::Value && compares_unseen) {
                    const std::string open =
                        "NatPy::rt::natpy_" + bname + "<" + cpp_storage_type(*node.type, own_.dotted_name, &ctx_) + ">(";
                    std::string best = render_operand(0);
                    for (size_t i = 1; i < node.children.size(); ++i) best = open + best + ", " + render_operand(i) + ")";
                    return best;
                }
                const std::string best = fresh_temp_name(bname == "max" ? "__max" : "__min");
                std::vector<std::string> args;
                for (size_t i = 0; i < node.children.size(); ++i) {
                    args.push_back(i == 0 ? best : fresh_temp_name("__arg"));
                    own_prelude_->add("auto " + args.back() + " = " + render_operand(i) + ";", !released_quietly(node.type));
                }
                for (size_t i = 1; i < args.size(); ++i) {
                    const std::string test = bname == "max" ? best + " < " + args[i] : args[i] + " < " + best;
                    own_prelude_->add("if (" + test + ") " + best + " = " + args[i] + ";");
                }
                own_prelude_->result = best;
                return best;
            }

            if (bname == "len" && node.children.size() == 1 && node.children[0].type.has_value() &&
                node.children[0].type->id.name == "type" && node.children[0].type->id.args.size() == 1) {
                const ClassInterface* eci = find_class_interface(node.children[0].type->id.args[0], ctx_);
                if (eci != nullptr) return render_int_literal(static_cast<int64_t>(natpy::sema::iterated_enum_members(*eci).size()));
            }
            if (bname == "len" && !node.children.empty()) {
                // builtins::str's underlying StringStorage spells its
                // codepoint-count accessor `length()`
                // (strings.md §5), not `len()` like the collection types --
                // it predates the collections' `len()` naming and keeping it
                // distinct also matches std::string_view/std::string's own
                // `length()` convention it wraps.
                const std::optional<ResolvedType>& arg_type = node.children[0].type;
                bool arg_is_str = arg_type.has_value() && is_builtins_module(arg_type->id.module) && arg_type->id.name == "str";
                // `range` is a @value_type struct (natpy_stdlib/builtins.py,
                // category Value), not a NatPy::rt::Ref<T>-wrapped runtime-library
                // collection like list/dict/set/str -- its own `len()`
                // method (an ordinary NatPy-stdlib method, not a C++
                // dunder-mapped one; see that file's comment on why it
                // isn't spelled `__len__`) is called with `.`, not `->`.
                // `range` lives in the (implicitly imported) `builtins`
                // module, not the calling module, so its TypeId::module is
                // never empty here the way an own-module value type's
                // would be -- category + bare name is the right test.
                bool arg_is_range =
                    arg_type.has_value() && arg_type->category == TypeCategory::Value && arg_type->id.name == "range";
                if (arg_is_range) {
                    return "static_cast<int64_t>(" + emit_expr(node.children[0]) + ".len())";
                }
                // A fixed `std::tuple`: its arity, the argument still evaluated (tuple.md §4).
                if (arg_type.has_value() && arg_type->id.module.empty() && arg_type->id.name == "tuple" &&
                    !arg_type->is_generator) {
                    return "NatPy::rt::natpy_tuple_len(" + emit_expr(node.children[0]) + ")";
                }
                // `list`/`dict`/`set`/`frozenset`/`str`
                // (module "builtins") all expose a raw, non-dunder `.len()`
                // fast path (this compiler's own hardcoded-by-identity
                // dispatch calls it directly, bypassing virtual dispatch).
                // Anything else reaching here -- an `Iterable[T]`/
                // `Sequence[T]`/`Mapping[K, V]`-typed reference, or a
                // user-defined class implementing one of those -- has no
                // such raw method; only `Sized`'s real (dunder-mapped, but
                // not in the ref_map rename table, so spelled literally)
                // `__len__()` exists on its vtable.
                static const std::set<std::string> kBuiltinClassRawLenNames = {
                    "list", "dict", "set", "frozenset", "str",
                };
                bool arg_has_raw_len = arg_type.has_value() && is_builtins_module(arg_type->id.module) &&
                                        kBuiltinClassRawLenNames.count(arg_type->id.name) != 0;
                if (!arg_has_raw_len) return "static_cast<int64_t>(" + emit_member_prefix(node.children[0]) + "__len__())";
                return "NatPy::rt::natpy_len(" + emit_expr(node.children[0]) + ")";
            }
            if (bname == "reversed" && !node.children.empty() && node.annotations.resolved_dunder.has_value()) {
                // reversed(obj) on a *user-defined* class (checker.cpp's
                // matching type_of_call branch; dunder-methods.md §8):
                // every builtin/library-interface-typed argument leaves
                // resolved_dunder unset and never reaches here at all,
                // falling instead through the ordinary generic-function-
                // call codegen further below for the pre-existing
                // `reversed[T](items: Iterable[T]) -> list[T]` stdlib
                // function, unchanged.
                const std::optional<ResolvedType>& arg_type = node.children[0].type;
                bool arg_is_value = arg_type.has_value() && arg_type->category == TypeCategory::Value;
                if (*node.annotations.resolved_dunder == "__reversed__") {
                    // A declared __reversed__ (like __abs__/__int__/__round__
                    // above) has no C++ operator token -- a plain by-name
                    // method call, unrenamed.
                    return emit_member_prefix(node.children[0]) + "__reversed__()";
                }
                // "__reversed_fallback__": the class declares __getitem__ +
                // __len__ but not __reversed__ -- eager reversal via
                // indexing (deliberately NOT the Iterable-based swap the
                // stdlib function above uses, NOT a Sequence[T] iterator
                // rebuild). Delegates to NatPy::rt::natpy_reversed_fallback
                // (object.h) -- a genuine function template, not an inlined
                // C++ lambda IIFE: MSVC's parser rejects declaring a Ref<T>
                // local (or even just a same-typed parameter) inside a
                // lambda body for a nested-namespace template instantiation
                // like this one, while the identical declaration at ordinary
                // function scope compiles cleanly.
                std::string elem_cpp = "NatPy::rt::Ref<NatPy::rt::object>";
                if (node.type.has_value() && !node.type->id.args.empty()) {
                    elem_cpp = cpp_storage_type(classify_nested_type_id(node.type->id.args[0], ctx_),
                                                 own_.dotted_name, &ctx_);
                }
                std::string list_t = qualified_generic_class_name("list", ctx_) + "<" + elem_cpp + ">";
                std::string arg_expr = emit_expr(node.children[0]);
                std::ostringstream oss;
                oss << "NatPy::rt::natpy_reversed_fallback<" << list_t << ", " << (arg_is_value ? "true" : "false")
                    << ">(" << arg_expr << ")";
                return oss.str();
            }
            if (bname == "type" && node.children.size() == 1) {
                // `type(x)` lowers to the argument's type value -- the same
                // thing `x.__class__` produces: a reference-class instance's
                // virtual `__class__()`, a value type's `MyClass::s__class__()`,
                // a `type`-typed argument's own value, or the shared builtin
                // singleton for unknown/abstract receivers. The argument's
                // static type drives the choice (emit_type_value).
                if (node.children[0].type.has_value()) {
                    const ResolvedType& at = *node.children[0].type;
                    if (at.nullable && !at.is_none_marker) {
                        // `None`'s class, or the present value's (checker.cpp types it the flat `type`).
                        std::string inner = at.category == TypeCategory::Value ? "(*__natpy_v)" : "__natpy_v";
                        return "([&](const auto& __natpy_v) -> NatPy::rt::Ref<NatPy::rt::type> { if (!__natpy_v) "
                               "return NatPy::rt::natpy_none_class(); return " +
                               emit_type_value(inner, at.id) + "; }(" + emit_expr(node.children[0]) + "))";
                    }
                    return emit_type_value(emit_expr(node.children[0]), at.id);
                }
                return "NatPy::rt::__type()";
            }
            // `from cython import cast` & co.: the checker dispatched by the import's origin module.
            if (node.annotations.cython_native_call.has_value()) return emit_cython_native_call(node);
            if (node.annotations.cast_fills_slot) {
                return cpp_storage_type(*node.type, own_.dotted_name, &ctx_) + "(" + emit_stored_value_expr(node.children[0]) + ")";
            }
            if (node.annotations.is_typing_cast && !node.children.empty()) {
                // `cast(object, value)` (typing.cast's real argument order,
                // type first -- checker.cpp's type_of_call) on a value-typed
                // source is the boxing direction, not the unboxing one
                // (value-vs-reference.md §6): natpy_cast_object<T> only ever
                // goes *from* an `object` handle to a concrete T, so it has
                // nothing to consume here. Route it through the same
                // maybe_box_for_target/wrap_box path every implicit
                // value-into-`object` conversion already uses, so an
                // explicit `cast(object, p)` and an implicit box emit
                // identically.
                const std::optional<ResolvedType>& src_type = node.children[0].type;
                bool target_is_object = node.type.has_value() && node.type->category == TypeCategory::Reference &&
                                         node.type->id.module.empty() && node.type->id.name == "object" &&
                                         !node.type->nullable;
                if (target_is_object && src_type.has_value() && src_type->category == TypeCategory::Value &&
                    !src_type->nullable) {
                    return maybe_box_for_target(node.children[0], *node.type);
                }
                // A value already statically of the target type: `typing.cast` is a no-op, and
                // natpy_cast_object only ever reads a concrete T back out of an `object` handle.
                if (src_type.has_value() && node.type.has_value() && !src_type->nullable && !src_type->is_generator &&
                    src_type->id.module == node.type->id.module && src_type->id.name == node.type->id.name &&
                    src_type->id.args == node.type->id.args && !src_type->is_type_param) {
                    return emit_expr(node.children[0]);
                }
                if (node.type.has_value() && !node.type->nullable) {
                    return value_from_object(*node.type, emit_expr(node.children[0]));
                }
                std::string target_t = node.type.has_value() ? cpp_storage_type(*node.type, own_.dotted_name, &ctx_) : "NatPy::rt::object";
                // `cast(T, value)`: delegate to natpy_cast_object<T>, which
                // NTI-downcasts (natpy_downcast_ref) when T is a reference
                // class (`Ref<T>`) and unboxes otherwise (value types).
                return "NatPy::rt::natpy_cast_object<" + target_t + ">(" + emit_expr(node.children[0]) + ")";
            }
            if (bname == "list" && node.children.size() == 1) {
                // `list(iterable)` over an abstract `Sequence[T]`/`Iterable[T]`
                // (or any user class implementing __iter__/__next__): no
                // begin()/end() for the ordinary `list.__init__` codegen's
                // range-for to bind to, so build it up through the iterator
                // protocol instead. Concrete containers, generators and value
                // types (`range`) are excluded by needs_iter_protocol_ctor and
                // keep their existing, better-typed paths below.
                // With no annotation in scope (`result = list(items)` inside
                // builtins.py's own generic `sorted[T]`, or a plain
                // `xs = list(gen)`), the element type comes off the call's
                // own resolved `list[T]`, the argument's `Iterable[T]`, or --
                // for a generator argument, whose ResolvedType *is* its
                // element type with the is_generator marker set
                // (control-flow.md §3) -- the argument type itself.
                std::optional<ResolvedType> elem_t;
                if (node.type.has_value() && !node.type->id.args.empty()) {
                    elem_t = classify_nested_type_id(node.type->id.args[0], ctx_);
                } else if (node.children[0].type.has_value() && node.children[0].type->is_generator) {
                    ResolvedType gen_elem = *node.children[0].type;
                    gen_elem.is_generator = false;
                    elem_t = gen_elem;
                } else if (node.children[0].type.has_value() && !node.children[0].type->id.args.empty()) {
                    elem_t = classify_nested_type_id(node.children[0].type->id.args[0], ctx_);
                }
                // A generator argument joins the abstract-iterable shapes
                // here rather than falling through to the ordinary
                // `list.__init__` codegen, which has no element type to
                // instantiate the container with at all (it emitted a bare,
                // unparametrized `natpy_make_ref<list>`).
                bool arg_is_generator =
                    node.children[0].type.has_value() && node.children[0].type->is_generator;
                if (needs_iter_protocol_ctor(node.children[0]) || (arg_is_generator && elem_t.has_value())) {
                    std::string container_t = qualified_generic_class_name(fname, ctx_);
                    std::string elem = literal_element_type(elem_t);
                    return filled(node, container_t + "<" + elem + ">", [&](std::ostream& out, const std::string& result) {
                        if (!node.children[0].annotations.conversions.has(ConversionKind::Variance)) {
                            write_iterable_loop(out, 0, node.children[0], result + "->append(__e);");
                            return;
                        }
                        // Each element converts as it is appended: the source needs no view of its own.
                        TypedNode source = node.children[0];
                        source.annotations.conversions.erase(ConversionKind::Variance);
                        write_iterable_loop(out, 0, source,
                                            result + "->append(NatPy::rt::natpy_variance_convert<" + elem + ">(__e));");
                    });
                }
                // `list(some_range)` -- the sanctioned bridge for feeding a
                // `range` value into the eleven Sequence[T]-generic
                // builtins (sorted/enumerate/.../reversed, builtins.py's
                // own header comment): `range` is a deliberately flat
                // `@value_type` struct with no vtable slot, so it cannot
                // implement the virtual-dispatch `Sequence[T]` interface
                // those are written against, no matter what methods it
                // grows -- there is no "just add a method" fix for a value
                // type joining a reference-type interface. This is the
                // same `list(...)`-build-up shape already used for
                // set[T]/frozenset[T]/tuple[T, ...] just below, specialized
                // for `range` because range has no begin()/end() (or any
                // interface at all) for a plain iterating loop to walk --
                // only its own O(1) getitem()/len(), which this emits a
                // tight counting loop over instead of a "for x in ...".
                // Deliberately spelled `list(r)`, matching real Python's
                // own `list(range(...))` idiom, rather than a
                // NatPy-only-named method like `range.to_list()`: fixtures
                // differential-test against genuine CPython execution with
                // no implicit stdlib injection on the CPython side (see
                // tests/harness/run_tests.py's oracle_run), so a method
                // name with no real Python counterpart could never appear
                // in a `kind=case expect=run` fixture. `list(x)` has a
                // different-shaped codegen path just below for empty/
                // annotation-driven construction that drops a non-range
                // argument, so this branch is checked first.
                // checker.cpp's type_of_call sets is_list_from_range_call on
                // exactly this shape (a direct `range(...)` call as the
                // sole argument) -- read that instead of re-deriving the
                // same guard from the argument's resolved type here
                // (is_range_ctor_call's own "codegen reads the annotation"
                // precedent). Constructs a real `list[int]` (qualified stdlib
                // class, not a raw `ListCollection<...>` template name) via
                // its public `append`, so this loop keeps working unchanged
                // if `list[T]`'s internals ever change shape again.
                if (node.annotations.is_list_from_range_call) {
                    return filled(node, qualified_generic_class_name("list", ctx_) + "<int64_t>",
                                  [&](std::ostream& out, const std::string& result) {
                        const std::string items = fresh_temp_name("__range");
                        out << "auto " << items << " = " << emit_expr(node.children[0]) << ";\n"
                            << result << "->natpy_reserve(" << items << ".len());\n"
                            << "for (int64_t __i = 0; __i < " << items << ".len(); ++__i) {\n"
                            << ind(1) << result << "->append(" << items << "[__i]);\n}\n";
                    });
                }
            }
            // `list`/`dict` are real stdlib classes (natpy_stdlib/
            // builtins.py), so `list()`/`list(iterable)`/`dict()` fall
            // through to the ordinary real-class constructor-call codegen
            // further below (`class_id_for_name`/`find_class_interface`/
            // `emit_constructor_call`, the same path any user-defined
            // generic class's constructor call already uses), which
            // resolves `list.__init__`/`dict.__init__`.
            // `set`/`frozenset` stay hardcoded here.
            if (bname == "set" || bname == "frozenset") {
                // `set(iterable)` / `frozenset(iterable)`: populate the new
                // container by iterating the single positional argument and
                // `add`-ing each element -- the same shape emit_set_literal
                // uses for a `{...}` literal. The element C++ type is taken
                // from the annotation in scope first (the common, fully-typed
                // case -- e.g. `fs: frozenset[int] = frozenset({1, 2, 3})`),
                // falling back to the bound ITERABLE ARGUMENT's own element
                // type (`set(xs)` with `xs: list[int]`) -- the same
                // "argument's own resolved type" fallback the `list(iterable)`
                // branch above already applies, needed for exactly the same
                // reason: without it, an un-annotated `set(iterable)` (e.g.
                // one ternary branch with no annotation reachable from either
                // this call or the other branch) rendered a bare
                // `Ref<object>` element type instead of matching its real,
                // statically-known element type -- a genuine type mismatch
                // against a sibling branch/use site expecting the concrete
                // type, not just a cosmetic `object` widening.
                if (!node.children.empty()) {
                    // `set`/`frozenset` are real stdlib classes
                    // (natpy_stdlib/builtins.py) -- construct through the
                    // fully-qualified name.
                    std::string container_t = qualified_generic_class_name(fname, ctx_);
                    std::optional<ResolvedType> elem_t;
                    if (node.children[0].type.has_value() && node.children[0].type->is_generator) {
                        ResolvedType gen_elem = *node.children[0].type;
                        gen_elem.is_generator = false;
                        elem_t = gen_elem;
                    } else if (node.children[0].type.has_value() && !node.children[0].type->id.args.empty()) {
                        elem_t = classify_nested_type_id(node.children[0].type->id.args[0], ctx_);
                    }
                    const TypedNode& src = node.children[0];
                    const bool of_tuple = src.type.has_value() && is_fixed_tuple(*src.type);
                    const bool of_range = src.type.has_value() && src.type->category == TypeCategory::Value &&
                                          is_builtins_module(src.type->id.module) && src.type->id.name == "range";
                    // The call's own type: the source's element type, or what its slot widened it to.
                    std::string elem =
                        literal_element_type(elem_t,
                                             node.type.has_value() && node.type->id.args.size() == 1
                                                 ? &node.type->id.args[0]
                                                 : nullptr);
                    return filled(node, container_t + "<" + elem + ">", [&](std::ostream& out, const std::string& result) {
                        const std::string insert = result + "->insert_item";
                        if (of_tuple || of_range) {
                            write_static_length_source(out, 0, src, classify_nested_type_id(TypeId{"", "int", {}}, ctx_),
                                                       std::nullopt, insert, elem, result + "->natpy_reserve");
                            return;
                        }
                        const bool converts =
                            elem_t.has_value() && cpp_storage_type(*elem_t, own_.dotted_name, &ctx_) != elem;
                        write_iterable_loop(out, 0, src, converts ? feed_display_slot("__e", elem_t, std::nullopt, insert, elem)
                                                                  : insert + "(__e);");
                    });
                }
                // A bare `set()`/`frozenset()` (no argument, no annotation
                // in scope here) whose own `node.type->id.args` checker.cpp
                // already retargeted from its immediate use site --
                // retarget_bare_constructor_call/retarget_comprehension_elt_
                // bare_constructor_call, known-gaps.md #7 -- e.g.
                // `result.append(set())` where `result`'s own element type
                // is `set[int]`. `set`/`frozenset` never reach the ordinary
                // emit_constructor_call path (this whole function is a
                // hardcoded special case for them, just above), so that
                // fix's own node.type->id.args-consulting branch never
                // fires for these two -- mirrored here instead.
                if (node.type.has_value() && node.type->id.args.size() == 1 && !node.type->id.args[0].name.empty()) {
                    TypeId cid = class_id_for_name(fname);
                    if (!cid.name.empty()) {
                        ResolvedType inst{cid, TypeCategory::Reference};
                        inst.id.args = node.type->id.args;
                        std::string qname = bare_reference_inner_type(inst, own_.dotted_name, &ctx_);
                        return "NatPy::rt::natpy_make_init<" + qname + ">()";
                    }
                }
                return "NatPy::rt::natpy_make_init<" + qualified_generic_class_name(fname, ctx_) + "<NatPy::rt::Ref<NatPy::rt::object>>>()";
            }

            if (node.annotations.is_slice_ctor_call) {
                // slice(stop) / slice(start, stop) / slice(start, stop, step): the one-argument
                // form is the stop bound (checker.cpp's matching type_of_call branch).
                std::vector<std::string> bounds;
                for (const TypedNode& c : node.children) bounds.push_back(emit_slice_bound(c));
                if (bounds.size() == 1) bounds = {"std::nullopt", bounds[0], "std::nullopt"};
                while (bounds.size() < 3) bounds.push_back("std::nullopt");
                return render_class_name(class_id_for_name("slice")) + "(" + bounds[0] + ", " + bounds[1] + ", " +
                       bounds[2] + ")";
            }
            if (node.annotations.is_range_ctor_call) {
                // range(stop) / range(start, stop) / range(start, stop,
                // step) -- fills in CPython's own defaults (start=0,
                // step=1) textually, mirroring the arity dispatch
                // checker.cpp's matching type_of_call branch already
                // decided (is_range_ctor_call is only ever set there, after
                // confirming this is genuinely the compiler-provided
                // `range`, not a user class of the same name -- see that
                // annotation's own comment in typed_ir.h). Emits an
                // ordinary value-type constructor call
                // (qualified_class_name + "(...)"), exactly like any other
                // @value_type dataclass (emit_constructor_call's
                // `ci.is_value_type` branch below) -- `range` needs a
                // hand-written branch here only because of CPython's
                // argc-based constructor overload set, not anything about
                // its own methods, which are ordinary NatPy-stdlib Python
                // (natpy_stdlib/builtins.py).
                TypeId rid = class_id_for_name("range");
                std::string qname = !rid.name.empty() ? render_class_name(rid) : "range";
                if (node.children.size() == 1) {
                    return qname + "(0, " + emit_expr(node.children[0]) + ", 1)";
                }
                if (node.children.size() == 2) {
                    return qname + "(" + emit_expr(node.children[0]) + ", " + emit_expr(node.children[1]) + ", 1)";
                }
                return qname + "(" + emit_expr(node.children[0]) + ", " + emit_expr(node.children[1]) + ", " +
                       emit_expr(node.children[2]) + ")";
            }

            TypeId cid = class_id_for_name(fname);
            if (!cid.name.empty()) {
                if (const ClassInterface* ci = find_class_interface(cid, ctx_)) {
                    // `SomeIntEnum(expr)`/`SomeStrEnum(expr)`: runtime construction/
                    // validation from an arbitrary primitive expression
                    // (value-vs-reference.md §7) -- distinct from a literal member
                    // access (`SomeEnum.MEMBER`, already folded at compile time by
                    // enum_member_access/render_erased_enum_member_literal) and from
                    // an enum-member default argument (also compile-time-constant),
                    // neither of which reaches this Call-node path at all. An erased
                    // IntEnum/StrEnum declares no C++ class/singleton
                    // (emit_source.cpp's is_class check just above in emit_module),
                    // so the ordinary emit_constructor_call below -- which renders a
                    // plain `render_class_name(tid)(...)` call -- would emit the
                    // enum's own never-declared name and fail to compile (the bug
                    // this branch fixes). Route through the header-emitted
                    // `<Enum>__natpy_check(v)` helper (emit_header.cpp's
                    // emit_erased_enum_helpers) instead: it walks the same
                    // ClassInterface::enum_members lookup table the compile-time
                    // literal fold already uses, validates `v` against every
                    // declared member's own underlying literal, and returns `v`
                    // unchanged when one matches -- correct because an erased enum's
                    // value IS its own primitive -- or throws ValueError, matching
                    // real CPython's `SomeIntEnum(v)`/`SomeStrEnum(v)` for a value no
                    // member carries.
                    if (natpy::sema::is_erased_enum_kind(ci->enum_kind) && node.children.size() == 1) {
                        return render_erased_enum_helper(*ci, "check") + "(" + emit_expr(node.children[0]) + ")";
                    }
                    return emit_constructor_call(*ci, node, by_ast, cid);
                }
            }
            // `tuple(...)` -> `tuple[T, ...]` (checker.cpp's matching branch, tuple.md §6).
            if (bname == "tuple" && node.type.has_value() && node.type->id.module == "builtins" &&
                node.type->id.name == "_VarTuple") {
                TypeId vt{"builtins", "_VarTuple", {}};
                if (std::optional<std::string> taken = tuple_from_list(node)) return *taken;
                if (const ClassInterface* ci = find_class_interface(vt, ctx_)) {
                    return emit_constructor_call(*ci, node, by_ast, vt);
                }
            }

            // `object()`: a fresh featureless instance (a sentinel), same identity-over-spelling
            // guard as the exception branch below.
            if (cid.name.empty() && bname == "object" && node.children.empty()) {
                return "NatPy::rt::natpy_make_ref<NatPy::rt::object>()";
            }

            if (cid.name.empty() && is_builtin_exception_name(fname)) {
                // Direct construction of a hardcoded runtime-library
                // exception type (checker.cpp's matching type_of_call
                // branch) -- these 7 constructors all take a single
                // `std::string`/`const std::string&` message parameter
                // (exceptions.h), not a NatPy `NatPy::rt::Ref<NatPy::builtins::str>`, so the
                // single positional argument (already type-checked as an
                // ordinary `str` expression) needs converting via `->utf8()`
                // rather than being passed through
                // as-is, and wrapping in NatPy::rt::natpy_make_ref<> the way any other
                // reference-type constructor call is.
                //
                // Guarded by `cid.name.empty()` -- checked *after*
                // class_id_for_name above, on purpose: identity, not
                // spelling, the same precedence checker.cpp's matching
                // branch applies. class_id_for_name consults this module's
                // own symbol table, so a module that declares (or imports
                // unaliased) its own `class ValueError(...):` already took
                // the `emit_constructor_call` branch just above and never
                // reaches here; this branch only fires for the real
                // builtin, which has no ClassDecl/symbol_table entry of its
                // own to be found by name at all.
                return "NatPy::rt::natpy_make_ref<NatPy::rt::" + fname + ">(" + exception_args_expr(node.children, 0) + ")";
            }

            // A local of the same name (a nested def, a Callable parameter) shadows a module or imported function.
            const bool shadowed_by_local = is_declared(fname);
            auto fit = shadowed_by_local ? own_.functions.end() : own_.functions.find(fname);
            if (fit != own_.functions.end()) {
                const ResolvedFunction* callee = bound_signature(&fit->second, node);
                // Qualified when a member of the enclosing class hides it (`Struct.pack` calling the
                // module's `pack`); otherwise left unqualified so a function declared later in the
                // header still resolves inside a class template body.
                return (own_function_call_needs_qualification(fname) ? module_namespace(own_.dotted_name) + "::"
                                                                       : std::string()) +
                       cpp_safe_identifier(fname) + callee->cpp_suffix + "(" +
                       render_bound_args(node, by_ast, &callee->params, kwonly_call_struct_type(callee, nullptr)) +
                       ")";
            }

            // A bare call to a free function imported from another module
            // (explicitly, or via the S2.5 implicit `from builtins import
            // ...` synthesis) -- mirrors checker.cpp's matching
            // `own_.symbol_table` + cross-module-interface fallback (added
            // alongside this one): `own_.functions` only ever holds a
            // module's *own* declarations, so a call to e.g. `sorted(...)`
            // (declared in `builtins`) falls through to here. Without this,
            // it fell all the way to the raw-source-order fallback below,
            // which -- unlike `render_bound_args` -- has no BindingPlan to
            // consult and so silently drops any keyword argument
            // (`sorted(seq, reverse=True)` would emit bare `sorted(seq)`).
            // `ctx_.all_interfaces` (unlike S4/S5's own_/imports_) is S6's
            // whole-build map of every module's ResolvedInterface, keyed by
            // dotted module name -- exactly what's needed to look the real
            // callee params back up given only the (module, name) pair
            // `own_.symbol_table` carries.
            if (!shadowed_by_local) {
                auto sym_it = own_.symbol_table.find(fname);
                if (sym_it != own_.symbol_table.end() && sym_it->second.module != own_.dotted_name &&
                    ctx_.all_interfaces != nullptr) {
                    auto imp_it = ctx_.all_interfaces->find(sym_it->second.module);
                    if (imp_it != ctx_.all_interfaces->end()) {
                        auto ffit = imp_it->second.functions.find(sym_it->second.name);
                        if (ffit != imp_it->second.functions.end()) {
                            const ResolvedFunction* callee = bound_signature(&ffit->second, node);
                            // Must be namespace-qualified, not left to the file-scope `using`
                            // declaration that brings this name into scope -- an unqualified call
                            // inside a method body of a class that happens to declare its own
                            // method of the same name gets hidden by C++'s member-hides-namespace
                            // unqualified lookup rule, silently rebinding this call to `self.<name>()`
                            // instead of the free function (confirmed via a real crash: infinite
                            // mutual recursion between PresentationHostNode::stop_text_input() and
                            // PresentationHostNode::__natpy_set_focused_element() in a real game,
                            // where sdl3_controller.stop_text_input() shares a name with a
                            // PresentationHostNode method).
                            return module_namespace(sym_it->second.module) + "::" +
                                   cpp_safe_identifier(sym_it->second.name) + callee->cpp_suffix + "(" +
                                   render_bound_args(node, by_ast, &callee->params,
                                                      kwonly_call_struct_type(
                                                          callee, nullptr,
                                                          module_namespace(sym_it->second.module) + "::")) +
                                   ")";
                        }
                    }
                }
            }

            // A nested `def` call bound by parameter, an omitted one passing the default the `def` evaluated.
            // Any other Callable local (a std::function value) takes positional arguments in source order.
            std::string args_raw;
            if (node.annotations.local_def_args.has_value()) {
                for (const auto& [pname, index] : *node.annotations.local_def_args) {
                    if (!args_raw.empty()) args_raw += ", ";
                    args_raw += index.has_value() && *index < node.children.size()
                                    ? render_raw_arg(node.children[*index])
                                    : "*" + nested_def_default_name(node.annotations.nested_def_id.value_or(0), pname);
                }
            } else {
                args_raw = render_raw_args(node, by_ast);
            }
            std::string callee_text = resolved_name(fname);
            if (node.annotations.callee_narrowed_from.has_value()) {
                callee_text = narrowed_unwrap_expr(callee_text, *node.annotations.callee_narrowed_from);
            }
            // `f(f := g)` calls the old `f` (Python evaluates the callee first): the C++ callee is the variable
            // itself, so an argument that rebinds it would switch which function runs. A copy is a prvalue the
            // call evaluates before its arguments (control-flow.md §5, "evaluation order").
            bool rebound = false;
            if (walrus_assignment_names_.count(fname) != 0) {
                std::set<std::string> arg_walrus_targets;
                for (const TypedNode& c : node.children) add_walrus_targets(c, arg_walrus_targets);
                rebound = arg_walrus_targets.count(fname) != 0;
            }
            // A module-variable Callable the call may rebind (S5.8, store-effects.md): an owning copy.
            if (rebound || node.annotations.pin_callee) callee_text = "NatPy::rt::natpy_copy(" + callee_text + ")";
            return callee_text + "(" + args_raw + ")";
        }

        if (func->kind() == "Subscript") {
            // A directly-subscripted constructor call (`Box[int](5)`,
            // generics.md §4) is distinguished from a container constructor
            // (`list[int]()`/`dict[K, V]()`/...) by its base naming a real
            // user-defined generic class. checker.cpp's type_of_call routes
            // that shape through the same __init__/dataclass binding path a
            // bare `Box(5)` call uses, so a CallBindingPlan is already
            // available here.
            const AstNode* sub_base = func->child("value");
            std::string base_name =
                (sub_base != nullptr && sub_base->kind() == "Name") ? sub_base->string_field("id").value_or("") : "";

            // General call-site explicit generics (`f[T1,...](args)` /
            // `obj.method[T1,...](args)`, known-gaps.md gap #3):
            // checker.cpp's type_of_explicit_generic_call only ever sets
            // this annotation for a real user-defined generic free
            // function/method (never for the constructor-call shape just
            // below, which has no ResolvedFunction type params of its own
            // to substitute), so it's checked first here. The callee's own
            // CallBindingPlan (has_receiver, args_in_param_order, etc.) is
            // already built exactly like any other bound call --
            // render_bound_args/render_vararg_collection just need the
            // SUBSTITUTED params (not the callee's raw declaration, which
            // still carries the bare, unsubstituted `T`/`U` placeholders)
            // to render a vararg/list-of-T argument correctly; the explicit
            // template arguments themselves are spelled right after the
            // callee's name.
            if (std::optional<std::string> generic_call = emit_generic_call_with_type_args(node, by_ast, sub_base,
                                                                                            receiver_text)) {
                return *generic_call;
            }

            if (!base_name.empty()) {
                TypeId cid = class_id_for_name(base_name);
                if (!cid.name.empty()) {
                    if (const ClassInterface* ci = find_class_interface(cid, ctx_); ci != nullptr && !ci->type_params.empty()) {
                        // `cid` (class_id_for_name) is the bare, un-instantiated class
                        // TypeId -- checker.cpp's own type_of_constructor_call_for_tid
                        // for this exact `Box[int](...)` shape resolved the Subscript
                        // callee to the fully-instantiated `TypeId{module, name, [int]}`
                        // via `resolver_.resolve(func, ...)` and left it on `node.type`,
                        // so prefer that (matching `cid` by module/name) over the bare
                        // `cid` -- otherwise emit_constructor_call's own generic-field
                        // substitution (a bare `[]` literal argument bound to a
                        // `list[T]`/`Sequence[T]` field) has no concrete type argument to
                        // substitute with, and falls back to the literal, unsubstituted `T`.
                        TypeId effective_tid = cid;
                        if (node.type.has_value() && node.type->id.module == cid.module &&
                            node.type->id.name == cid.name && !node.type->id.args.empty()) {
                            effective_tid = node.type->id;
                        }
                        return emit_constructor_call(*ci, node, by_ast, effective_tid);
                    }
                }
            }
            // `mod.Box[int](5)`: the module-qualified constructor call, typed by the checker as the
            // instantiated class itself.
            if (sub_base != nullptr && sub_base->kind() == "Attribute" && node.type.has_value() &&
                node.type->id.name == sub_base->string_field("attr").value_or("")) {
                if (const ClassInterface* ci = find_class_interface(node.type->id, ctx_);
                    ci != nullptr && !ci->type_params.empty()) {
                    return emit_constructor_call(*ci, node, by_ast, node.type->id);
                }
            }
            // A native cpp libcpp container/pointer constructor call
            // (`vector[cython.int]()`, `cython.libcpp.unordered_map[K,
            // V]()`, bare-imported or dotted alike): checker.cpp's
            // type_of_call already resolved this Subscript-callee call to
            // the native container's own ResolvedType (is_native_cpp, via
            // resolver_.resolve on the Subscript itself) once it determined
            // `base_name` doesn't name a real user-defined generic class --
            // render that type directly and default-construct it, rather
            // than falling through to the list/dict/set/frozenset
            // literal-constructor fallback below, which otherwise
            // (wrongly) assumes any other bracketed, non-generic-class
            // constructor call must be one of those four.
            if (node.type.has_value() && node.type->is_native_cpp) {
                return cpp_storage_type(*node.type, own_.dotted_name, &ctx_) + "()";
            }
            if (!node.type.has_value()) return "0";
            return "NatPy::rt::natpy_make_init<" + bare_reference_inner_type(*node.type, own_.dotted_name, &ctx_) + ">()";
        }

        if (func->kind() == "Attribute") {
            const AstNode* base = func->child("value");
            std::string attr = func->string_field("attr").value_or("");
            if (node.annotations.method_name_override.has_value()) attr = *node.annotations.method_name_override;
            if (base == nullptr) return "0";

            if (node.annotations.lru_cache_call.has_value()) {
                const TypedAnnotations::LruCacheCall& call = *node.annotations.lru_cache_call;
                const std::string scope = call.owner.name.empty() ? (call.owner.module == own_.dotted_name ? "" : module_namespace(call.owner.module) + "::")
                                                                  : qualified_class_name(call.owner, own_.dotted_name, &ctx_) + "::";
                const std::string handle = scope + cpp_safe_identifier(call.function) + "__natpy_lru_cache()";
                if (attr == "cache_clear") return handle + ".clear()";
                return handle + ".info<" + cpp_storage_type(*node.type, own_.dotted_name, &ctx_) + ">()";
            }

            // `super().<method>(...)` in ANY method body (not just the
            // leading `super().__init__(...)` statement is_super_init_call_
            // stmt already lowers into the member-initializer list). Lowered
            // to a statically base-class-qualified call (`Base::method(args)`,
            // implicit `this`) rather than through `this->method(...)`, which
            // would just re-enter this very override via virtual dispatch.
            // `bare_reference_inner_type` (not plain qualified_class_name)
            // renders the base's own template arguments too (`list<T>`, not
            // bare `list`) -- see collect_transitive_vbase_inits for the
            // matching `__init__` case.
            //
            // checker.cpp binds this call against that same direct base, so
            // the arguments go through the ordinary CallBindingPlan machinery
            // every other call uses: `*args` packing (render_vararg_
            // collection), `*expr` spreads, omitted defaults, and the
            // keyword-only bundle struct. A call whose base method the
            // checker could not resolve carries no plan at all -- render its
            // arguments positionally, unbound, as a best effort.
            // `Base.method(obj, ...)` (functions-and-calls.md §3.2) lowers the same way, through `obj` instead of
            // the implicit `this`: `(obj)->Base::method(...)` runs exactly `Base`'s method.
            if (node.annotations.object_dunder.has_value()) {
                const std::string& dunder = *node.annotations.object_dunder;
                if (dunder == "__hash__") return "static_cast<int64_t>(this->natpy_default_hash())";
                if (dunder == "__eq__") return "this->natpy_default_eq(&*" + emit_expr(node.children[1]) + ")";
                return "NatPy::rt::natpy_make_ref<NatPy::builtins::str>(NatPy::rt::natpy_super_" +
                       std::string(dunder == "__str__" ? "str" : "repr") + "_utf8(this))";
            }
            const bool unbound_call = node.annotations.unbound_method_class.has_value() && !node.children.empty();
            if (unbound_call || (is_super_zero_arg_call_ast(base) && current_method_owner_class_ != nullptr &&
                                 !current_method_owner_class_->bases.empty())) {
                ResolvedBase super_base;
                if (unbound_call) {
                    super_base.id = *node.annotations.unbound_method_class;
                } else {
                    natpy::sema::ClassLookup super_lookup = [&](const TypeId& id) {
                        return find_class_interface(id, ctx_);
                    };
                    super_base = current_method_owner_class_->bases[natpy::sema::super_base_index(
                        *current_method_owner_class_, attr, super_lookup)];
                }
                const ClassInterface* base_ci = find_class_interface(super_base.id, ctx_);
                if (!unbound_call && attr == "__init__" && base_ci != nullptr && base_ci->is_value_type) {
                    // Not folded into the member-initializer list (emit_constructor): the base is assigned here.
                    return "static_cast<" + base_type_name(super_base.id) + "&>(*this) = " +
                           value_base_construction(super_base.id, node);
                }
                // The receiver an unbound call names: `this` stays implicit; a value type is its own (only) class,
                // so its method is reached directly.
                std::string receiver_prefix;
                if (unbound_call) {
                    std::string recv = emit_receiver_expr(node.children[0]);
                    if (base_ci != nullptr && base_ci->is_value_type) {
                        receiver_prefix = "(" + recv + ").";
                    } else if (recv != "this" || closure_depth_ > 0) {
                        receiver_prefix = "(" + recv + ")->";
                    }
                } else if (closure_depth_ > 0 && receiver_class_for_construction_ == nullptr) {
                    receiver_prefix = "this->";
                }
                std::string cpp_name = base_ci != nullptr ? cpp_method_name(attr, base_ci->is_value_type) : attr;
                if (base_ci != nullptr) cpp_name = covariant_call_name(*base_ci, attr, cpp_name, ctx_, own_.dotted_name);
                // A slice key reaches the container's native slice operation (typed_ir.h's
                // native_item_call) -- see the matching override at the other native_item_call
                // site below.
                if (node.annotations.native_item_call.has_value()) cpp_name = *node.annotations.native_item_call;
                std::string base_type_text =
                    bare_reference_inner_type(ResolvedType{super_base.id}, own_.dotted_name, &ctx_);
                // `super().__init__(...)` whose direct base is a builtin
                // exception -- the runtime primitives themselves, or a
                // compiled subclass that inherits their `*args` constructor
                // (exceptions.md §5). Their `__init__` takes the Python-level
                // args bundle, not this call's arguments one C++ parameter at
                // a time, so the ordinary bound-argument machinery below
                // cannot render it.
                bool base_takes_exception_args =
                    (super_base.id.module.empty() && is_builtin_exception_name(super_base.id.name)) ||
                    (base_ci != nullptr && exception_ctor_is_builtin(*base_ci, ctx_));
                bool has_keyword_args =
                    node.ast != nullptr && !node.ast->list("keywords").empty();
                const ResolvedFunction* base_method =
                    base_ci != nullptr ? find_method_recursive(*base_ci, attr, ctx_) : nullptr;
                // A dataclass base's synthesized `__init__` shadows any inherited one and has no declaration to
                // find: bind against its field signature, as a construction of that base would.
                ResolvedFunction synthesized_init;
                if (attr == "__init__" && base_ci != nullptr &&
                    !has_own_method(*base_ci, "__init__") &&
                    ((base_ci->dataclass.present && base_ci->dataclass.init) ||
                     inherited_dataclass_ctor_owner(*base_ci, ctx_) != nullptr)) {
                    synthesized_init.name = attr;
                    synthesized_init.params = ctor_param_types(*base_ci);
                    base_method = &synthesized_init;
                }
                // A walrus (`:=`) embedded in one of this call's own
                // arguments, whose target another of this same call's
                // arguments reads back (a real game's button.py:
                // `super().__init__(padding=padding, children=[outline :=
                // Panel(...)])`, read again by a later positional argument),
                // is not safe left inline: unlike Python's own left-to-right
                // argument evaluation, C++ gives no ordering guarantee
                // between one call's own arguments (only within each one),
                // so a later argument's read can run before an earlier
                // argument's embedded assignment does. Hoisted here into its
                // own preceding statement, ahead of computing the call text
                // below -- render_bound_args's own emit_expr calls, reaching
                // the very same NamedExpr node, see walrus_prebound_names_
                // already covering it and emit a bare read instead of
                // re-assigning (emit_named_expr's own comment). Skipped
                // whenever this call embeds no walrus at all, the
                // overwhelming common case.
                std::vector<const TypedNode*> embedded_walruses;
                for (size_t i = 1; i < node.children.size(); ++i) {
                    collect_embedded_named_exprs(node.children[i], embedded_walruses);
                }
                std::string hoist_prefix;
                std::vector<std::pair<std::string, bool>> hoisted_targets;  // name, was in walrus_assignment_names_
                for (const TypedNode* ne : embedded_walruses) {
                    std::string target;
                    if (ne->ast != nullptr) {
                        if (const AstNode* t = ne->ast->child("target"); t != nullptr) {
                            target = t->string_field("id").value_or("");
                        }
                    }
                    if (target.empty() || !is_declared(target)) continue;
                    bool was_assignment_name = walrus_assignment_names_.count(target) != 0;
                    walrus_assignment_names_.erase(target);
                    std::string value_text = ne->children.empty() ? "0" : emit_expr(ne->children[0]);
                    hoist_prefix += resolved_name(target) + " = " + value_text + "; ";
                    walrus_prebound_names_.insert(target);
                    hoisted_targets.emplace_back(target, was_assignment_name);
                }
                if (unbound_call && base_ci != nullptr && base_ci->is_value_type) base_type_text.clear();
                const std::string qualifier = receiver_prefix + (base_type_text.empty() ? "" : base_type_text + "::");
                std::string call_text;
                if (attr == "__init__" && base_takes_exception_args && !has_keyword_args) {
                    call_text = qualifier + "__init__(" + exception_args_expr(node.children, 1) + ")";
                } else if (base_method != nullptr && node.annotations.call_binding.has_value()) {
                    const std::vector<ResolvedParam> params = params_at_call(node, *base_method, *base_ci, super_base.id.args);
                    call_text = qualifier + cpp_name + "(" +
                                render_bound_args(node, by_ast, &params,
                                                   kwonly_call_struct_type(base_method, base_ci, "", &super_base.id)) +
                                ")";
                } else {
                    std::string args;
                    for (size_t i = 1; i < node.children.size(); ++i) {
                        if (i != 1) args += ", ";
                        args += emit_expr(node.children[i]);
                    }
                    call_text = qualifier + cpp_name + "(" + args + ")";
                }
                for (const auto& [target, was_assignment_name] : hoisted_targets) {
                    walrus_prebound_names_.erase(target);
                    if (was_assignment_name) walrus_assignment_names_.insert(target);
                }
                if (hoist_prefix.empty()) return call_text;
                return "[&]() { " + hoist_prefix + call_text + "; }()";
            }

            // math.trunc(obj)/math.floor(obj)/math.ceil(obj) on a user-
            // defined class (dunder-methods.md §3): checker.cpp's matching
            // branch resolves this to a plain by-name method dispatch
            // exactly like abs()/round() above, pushing a single child
            // (the argument itself, not the "math" base -- unlike every
            // module-qualified-call shape further below, whose loops
            // assume node.children[0] is the base) and annotating
            // resolved_dunder. Checked first, ahead of every other shape in
            // this function.
            if (node.annotations.resolved_dunder.has_value() && !node.children.empty() &&
                (attr == "trunc" || attr == "floor" || attr == "ceil") &&
                *node.annotations.resolved_dunder == ("__" + attr + "__")) {
                return emit_member_prefix(node.children[0]) +
                       *node.annotations.resolved_dunder + "()";
            }

            // `<list-typed receiver>.append(x)`: `list` is a real stdlib
            // class (natpy_stdlib/builtins.py), so `.append` resolves as an
            // ordinary bound-method call through checker.cpp's generic
            // find_class_interface/find_method_in_class_or_bases path,
            // exactly like any user-defined class's method -- it falls
            // through to the generic "Regular instance method call" handling
            // further below in this same function, not an early-return
            // block here. `bytearray.append`/`.copy()` (collections.md §8)
            // follow the same precedent: `bytearray` is a real stdlib class
            // too, declaring ordinary `append`/`copy` methods, so both
            // resolve through the same generic dispatch (a `bytes`-typed
            // `.append()` receiver never reaches here at all -- checker.cpp's
            // immutability gate rejects it at type-check time).

            // `<dict-typed receiver>.keys()/.values()/.items()`
            // (collections.md §6): `dict[K, V]` is a real stdlib class
            // (natpy_stdlib/builtins.py), declaring ordinary Python
            // `keys`/`values`/`items` methods; these fall through to the
            // generic "Regular instance method call" handling further below,
            // exactly like `list[T].append`/`.index`/... already do.

            // `Box[int].make(...)` / `t.make(...)` with `t: type[C]`: the class the checker resolved.
            if (node.annotations.static_call_class.has_value()) {
                const TypeId& cid = *node.annotations.static_call_class;
                if (const ClassInterface* ci = find_class_interface(cid, ctx_)) {
                    if (const ResolvedFunction* m = bound_signature(find_method_recursive(*ci, attr, ctx_), node)) {
                        return qualified_class_name(cid, own_.dotted_name, &ctx_) +
                               render_generic_args(cid, own_.dotted_name, &ctx_) + "::" +
                               cpp_method_name(attr, ci->is_value_type) + "(" +
                               render_bound_args(node, by_ast, &m->params, kwonly_call_struct_type(m, ci, "", &cid)) +
                               ")";
                    }
                }
            }

            // `Class.static_or_classmethod(...)` -- no receiver child.
            if (base->kind() == "Name" && !has_receiver) {
                std::string base_name = base->string_field("id").value_or("");
                TypeId cid = class_id_for_name(base_name);
                if (!cid.name.empty()) {
                    if (const ClassInterface* ci = find_class_interface(cid, ctx_)) {
                        if (const ResolvedFunction* m = bound_signature(find_method_recursive(*ci, attr, ctx_), node)) {
                            if (m->is_static || m->is_classmethod) {
                                return render_class_name(cid) + "::" +
                                       cpp_method_name(attr, ci->is_value_type) + "(" +
                                       render_bound_args(node, by_ast, &m->params, kwonly_call_struct_type(m, ci, "", &cid)) +
                                       ")";
                            }
                        }
                    }
                }

                // Cython native function calls through the module: cython.cast(...), cython.likely(...), etc.
                if (node.annotations.cython_native_call.has_value()) return emit_cython_native_call(node);

                // `<module>.function(...)`, e.g. `math.sin(x)`.
                for (const natpy::frontend::ImportDecl& imp2 : outline_.imports) {
                    if (imp2.kind != natpy::frontend::ImportKind::Import) continue;
                    std::string local2 = imp2.module_alias.value_or(imp2.module);
                    if (local2 != base_name) continue;
                    const ResolvedInterface* module_interface = find_module_interface(imp2.module);
                    if (module_interface == nullptr) break;
                    auto fit2 = module_interface->functions.find(attr);
                    if (fit2 == module_interface->functions.end()) break;
                    const ResolvedFunction* callee = bound_signature(&fit2->second, node);
                    return module_namespace(imp2.module) + "::" + cpp_safe_identifier(attr) + callee->cpp_suffix + "(" +
                           render_bound_args(node, by_ast, &callee->params,
                                             kwonly_call_struct_type(callee, nullptr,
                                                                     module_namespace(imp2.module) + "::")) +
                           ")";
                }
            }

            // Native C++ method dispatch (cython.libcpp.vector,
            // cython.libcpp.unordered_map/unordered_set, etc.): checker.cpp's
            // type_of_call deliberately never builds a CallBindingPlan for
            // this shape ("no binding plan needed -- codegen emits them in
            // source order", since a native method call is always plain
            // positional with no defaults/keyword binding to resolve), so
            // `has_receiver` is always false here -- this check must run
            // independently of it, unlike the ordinary method-call path
            // just below, which relies on a real CallBindingPlan.
            // `node.children[0]` is still always the receiver (checker.cpp
            // pushes it unconditionally before branching on is_native_cpp).
            if (!node.children.empty()) {
                const std::optional<ResolvedType>& native_recv_type = node.children[0].type;
                if (native_recv_type.has_value() &&
                    (native_recv_type->is_native_cpp || sema::is_native_cpp_module(native_recv_type->id.module))) {
                    const TypeId& tid = native_recv_type->id;
                    std::string libcpp_type;  // "vector", "unordered_map", etc.
                    if (tid.module == "cython.libcpp") {
                        libcpp_type = tid.name;
                    }
                    std::string native_recv_text = emit_receiver_expr(node.children[0]);
                    // Collect argument expressions from children after the receiver.
                    std::vector<std::string> arg_texts;
                    for (size_t i = 1; i < node.children.size(); ++i) {
                        arg_texts.push_back(emit_expr(node.children[i]));
                    }
                    // Use the cpp_libcpp_method_expression helper from sema.
                    std::optional<std::string> expr =
                        sema::cpp_libcpp_method_expression(libcpp_type, attr, native_recv_text, arg_texts);
                    if (expr.has_value()) return *expr;
                    // Fallback for unknown native method: emit as direct call.
                    return native_recv_text + "." + attr + "(" + render_bound_args(node, by_ast, nullptr) + ")";
                }
            }

            // Regular instance method call.
            if (has_receiver) {
                const std::optional<ResolvedType>& recv_type = node.children[0].type;
                const ClassInterface* ci = recv_type.has_value() ? find_class_interface(recv_type->id, ctx_) : nullptr;
                if (ci == nullptr && node.annotations.callee.has_value()) {
                    return receiver_text + "->" + attr + "(" + render_type_param_call_args(node, by_ast) + ")";
                }
                const ResolvedFunction* m =
                    bound_signature(ci != nullptr ? find_method_recursive(*ci, attr, ctx_) : nullptr, node);
                std::string cpp_name = ci != nullptr ? cpp_method_name(attr, ci->is_value_type) : attr;
                if (ci != nullptr) cpp_name = covariant_call_name(*ci, attr, cpp_name, ctx_, own_.dotted_name);
                // `cls.other_classmethod(...)`/`cls.some_static(...)` (also
                // reachable as `self.other_classmethod(...)`): `cls`/`self`
                // are typed identically to a plain instance of the
                // enclosing class (walk_method's self_type_stack_ push
                // above), so this generic bound-call path is the one that
                // resolves it -- but a static/classmethod has no `this` in
                // its C++ lowering (it's a static member function), so
                // `receiver_text->method()` below would be invalid even
                // when receiver_text is a real instance and not just "this".
                // Route it through the same qualified `ClassName::method()`
                // form as the `Class.static_or_classmethod(...)` (no-
                // receiver) call shape above.
                if (ci != nullptr && m != nullptr && (m->is_static || m->is_classmethod)) {
                    const TypeId& rid = recv_type->id;
                    const std::string member_of = receiver_text + (receiver_text == "this" || !ci->is_value_type ? "->" : ".");
                    if (node.annotations.static_slot) {
                        const ResolvedFunction slot = static_slot_signature(*m);
                        return member_of + static_slot_cpp_name(*declaring_class_of_method(*ci, attr), *m) + "(" +
                               render_bound_args(node, by_ast, &slot.params, kwonly_call_struct_type(m, ci, "", &rid)) +
                               ")";
                    }
                    // A receiver that is more than a name is still evaluated.
                    const bool plain = receiver_text == "this" || node.children[0].kind == TypedNodeKind::Name;
                    return (plain ? qualified_class_name(rid, own_.dotted_name, &ctx_) +
                                        render_generic_args(rid, own_.dotted_name, &ctx_) + "::"
                                  : member_of) +
                           cpp_name + "(" +
                           render_bound_args(node, by_ast, &m->params, kwonly_call_struct_type(m, ci, "", &rid)) +
                           ")";
                }
                // See the super().<item dunder>(slice) branch above (typed_ir.h's native_item_call).
                if (node.annotations.native_item_call.has_value()) cpp_name = *node.annotations.native_item_call;
                // See the `__call__` branch above for why `this` needs its
                // own exception here too.
                std::string dot_or_arrow = (receiver_text == "this") ? "->" : ((ci != nullptr && ci->is_value_type) ? "." : "->");
                // `m == nullptr` (a Callable-typed FIELD call, see the comment below) has no
                // ResolvedParam list to bind against -- render_bound_args' params-based self/cls
                // boxing (natpy_self_ref(this) for a Ref<T> slot) never triggers without one, so a
                // bare `self`/`cls` argument would lower to raw `this` here exactly like the
                // "Callable local" call shape render_raw_args already exists to handle (see its own
                // doc comment). Route through render_raw_args in that case instead, same as any
                // other std::function invocation with no bound-param signature.
                std::vector<ResolvedParam> params;
                if (m != nullptr) params = params_at_call(node, *m, *ci, recv_type->id.args);
                std::string call_args =
                    m != nullptr
                        ? render_bound_args(node, by_ast, &params,
                                             kwonly_call_struct_type(m, ci, "", recv_type.has_value() ? &recv_type->id : nullptr))
                        : render_raw_args(node, by_ast);
                // `m == nullptr` here means `attr` resolved as a Callable-typed FIELD, not a
                // method (checker.cpp's type_of_callable_field_call, which builds a real
                // CallBindingPlan straight off the field's own `Callable[...]` shape regardless
                // of whether the field's full declared type is nullable -- nullability lives
                // entirely in ResolvedType::nullable, not in a separate "Optional" TypeId, so a
                // `Callable[...] | None`-typed field resolves here exactly like a bare
                // `Callable[...]` one). A narrowed field read (`if self.__action is not None:
                // self.__action()`) is called through its own narrowing conversion, not through
                // `receiver_text->attr(...)`, which re-reads the still-nullable field and, when it
                // really is `Callable[...] | None` (`std::optional<std::function<...>>`), has no
                // call operator of its own.
                if (m == nullptr && node.annotations.callee_narrowed_from.has_value()) {
                    std::string field_read = receiver_text + dot_or_arrow + cpp_name;
                    std::string callee = narrowed_unwrap_expr(field_read, *node.annotations.callee_narrowed_from);
                    // A call that may replace the field it calls through (S5.8, store-effects.md): an owning copy.
                    if (node.annotations.pin_callee) callee = "NatPy::rt::natpy_copy(" + callee + ")";
                    return callee + "(" + call_args + ")";
                }
                if (m == nullptr && node.annotations.pin_callee) {
                    return "NatPy::rt::natpy_copy(" + receiver_text + dot_or_arrow + cpp_name + ")(" + call_args + ")";
                }
                // A frame-bound NullableRef local receiver is dereferenced in place; a callee
                // can neither rebind the caller's local nor drop the pointee its own +1 keeps alive.
                if (m != nullptr && dot_or_arrow == "->") {
                    return object_of(node.children[0], receiver_text) + dot_or_arrow + cpp_name + "(" + call_args + ")";
                }
                return receiver_text + dot_or_arrow + cpp_name + "(" + call_args + ")";
            }

            // Best-effort fallback: an unmodeled attribute-call shape.
            std::string base_text = !node.children.empty() ? emit_receiver_expr(node.children[0]) : std::string();
            std::string args_raw = render_raw_args(node, by_ast);
            return base_text + "->" + attr + "(" + args_raw + ")";
        }

        // An arbitrary callable expression (e.g. an IIFE, `(lambda: ...)()`)
        // -- type_of_call's fallback pushes it as children[0] + positional args.
        if (!node.children.empty()) {
            std::string callee_text = emit_expr(node.children[0]);
            std::string args;
            for (size_t i = 1; i < node.children.size(); ++i) {
                if (i != 1) args += ", ";
                args += emit_expr(node.children[i]);
            }
            return "(" + callee_text + ")(" + args + ")";
        }
        return "0";
    }

    // The arguments of a method called on a value of a type parameter: bound to the signature its bound declares.
    std::string render_type_param_call_args(const TypedNode& call, const std::map<const AstNode*, const TypedNode*>& by_ast) {
        const std::string& key = call.annotations.callee->key;
        const size_t colons = key.find("::");
        const size_t dot = key.rfind('.');
        const std::string module = key.substr(0, colons);
        const ClassInterface* declaring = find_class_interface(TypeId{module, key.substr(colons + 2, dot - colons - 2), {}}, ctx_);
        const ResolvedFunction* m = bound_signature(find_method_recursive(*declaring, key.substr(dot + 1), ctx_), call);
        KwBundle bundle(has_keyword_only_params(m->params) ? kwonly_struct_name(m->name) : "", /*implied=*/true);
        return render_bound_args(call, by_ast, &m->params, bundle);
    }

    // No ResolvedParam list exists for these callee shapes (a Callable-typed local's
    // std::function invocation, an unmodeled attribute call, ...), so callers can't route
    // through render_bound_args' params-based self/cls boxing -- but a bare `self`/`cls`
    // argument still needs the same treatment render_vararg_collection/emit_assign give it:
    // a raw `this` never converts to the `Ref<T>`/`NullableRef<T>` a std::function parameter
    // (or any other reference-typed slot) expects, and on a `@value_type` class it needs a
    // plain dereference instead. Without this, `self` lowered to bare `this` regardless of
    // where the call sits (functions-and-calls.md's self/cls argument-passing rule was
    // simply never consulted on this fallback path).
    std::string render_raw_args(const TypedNode& call, const std::map<const AstNode*, const TypedNode*>& by_ast) {
        std::string args;
        bool first = true;
        for (const AstNode* a : natpy::ir::positional_args(call)) {
            auto it = by_ast.find(a);
            if (it == by_ast.end()) continue;
            if (!first) args += ", ";
            first = false;
            args += render_raw_arg(*it->second);
        }
        return args;
    }

    std::string render_raw_arg(const TypedNode& arg_node) {
        if (is_bare_self_or_cls_name(arg_node)) {
            return (arg_node.type.has_value() && arg_node.type->category == TypeCategory::Value)
                       ? "(*this)"
                       : "NatPy::rt::natpy_self_ref(this)";
        }
        // Converts to either nullable storage, where `nullptr` is no std::optional.
        if (arg_node.ast != nullptr && is_none_literal(*arg_node.ast)) return "NatPy::rt::natpy_none";
        return upcast_into_marked_slot(emit_expr(arg_node), arg_node);
    }

    // The holder of the default of parameter `param` of the nested def numbered `id` (TypedAnnotations::
    // nested_def_id): a `std::optional` of the parameter's storage type, so it can be declared before the `def`
    // runs.
    static std::string nested_def_default_name(size_t id, const std::string& param) {
        return "__natpy_def" + std::to_string(id) + "_" + param;
    }

    // Declares, at the top of a body, the default holders of every nested def it contains (its own nested defs'
    // bodies excluded: those declare their own), so a call reaches them wherever the `def` sits in the body's
    // blocks.
    void emit_nested_default_holders(std::ostream& out, int indent, const TypedNode& n, bool is_body = true) {
        if (!is_body && n.kind == TypedNodeKind::Lambda) return;
        if (n.kind == TypedNodeKind::FunctionDef && !is_body) {
            const std::vector<std::string>& defaulted = n.annotations.nested_def_defaults;
            for (const auto& [pname, ptype] : n.annotations.nested_def_params) {
                if (std::find(defaulted.begin(), defaulted.end(), pname) == defaulted.end()) continue;
                out << ind(indent) << "std::optional<"
                    << (ptype.has_value() ? cpp_storage_type(*ptype, own_.dotted_name, &ctx_)
                                          : std::string("NatPy::rt::Ref<NatPy::rt::object>"))
                    << "> "
                    << nested_def_default_name(n.annotations.nested_def_id.value_or(0), pname) << ";\n";
            }
            return;  // its body declares its own nested defs' holders
        }
        for (const TypedNode& c : n.children) emit_nested_default_holders(out, indent, c, false);
    }

    // A nested `def` (function-in-function, control-flow.md §2's "nested
    // functions" case) lowers to a local `std::function`-typed variable
    // bound to a `[=]`-capturing lambda -- the same by-value-capture
    // simplification emit_lambda documents below (no fixture in this
    // battery mutates a captured outer name after the closure is created).
    // Unlike emit_lambda, a nested def's params/return are explicitly
    // annotated in source, so its signature is rendered precisely via
    // the types the checker resolved rather than falling back to generic `auto`
    // params -- this also lets the def call itself or be called with
    // ordinary (non-Callable-inferred) argument types.
    void emit_nested_functiondef(std::ostream& out, const TypedNode& node, int indent) {
        if (node.ast == nullptr || node.children.empty()) return;
        const KnownIntScope parameters(known_ints_);
        std::string name = node.ast->string_field("name").value_or("");

        std::vector<std::pair<std::string, std::string>> params;  // (cpp_type, name)
        std::map<std::string, std::string> own_copies;  // the parameters the body assigns, by value: name -> cpp_type
        for (const auto& [pname, ptype] : node.annotations.nested_def_params) {
            std::string type = ptype.has_value() ? cpp_param_type_by_rule(*ptype, own_.dotted_name, ctx_) : "auto";
            if (ptype.has_value() && ptype->id.module.empty() && ptype->id.name == "Callable") type = "const " + type + "&";
            params.emplace_back(std::move(type), pname);
            if (ptype.has_value() && name_bound_in(node.ast->list("body"), pname)) {
                own_copies[pname] = cpp_storage_type(*ptype, own_.dotted_name, &ctx_);
            }
        }
        // Defaults are evaluated where the `def` runs, once, into the holders the enclosing body declared
        // (emit_nested_default_holders); every bound call passes them on.
        for (size_t i = 0; i < node.annotations.nested_def_defaults.size() && i + 1 < node.children.size(); ++i) {
            // A `None` default spells natpy_none, which converts to either nullable storage the holder holds.
            const TypedNode& value = node.children[i + 1];
            bool none = value.type.has_value() && value.type->is_none_marker;
            out << ind(indent) << nested_def_default_name(node.annotations.nested_def_id.value_or(0),
                                                          node.annotations.nested_def_defaults[i])
                << ".emplace(" << (none ? std::string("NatPy::rt::natpy_none") : emit_stored_value_expr(value))
                << ");\n";
        }

        const std::optional<ResolvedType>& returns = node.annotations.nested_def_return;
        const bool returns_none = !returns.has_value();
        const std::string ret_type = returns_none ? "void" : cpp_storage_type(*returns, own_.dotted_name, &ctx_);

        std::string param_list;
        std::string type_list;
        for (size_t i = 0; i < params.size(); ++i) {
            const auto& [type, param] = params[i];
            auto copy = own_copies.find(param);
            param_list += (i != 0 ? ", " : "") + (copy != own_copies.end() ? copy->second : type) + " " +
                          cpp_safe_identifier(param);
            type_list += (i != 0 ? ", " : "") + type;
        }

        // A def whose local was declared ahead (local_decl_plan.h) assigns it.
        out << ind(indent);
        if (!is_declared(name)) out << "NatPy::rt::Function<" << ret_type << "(" << type_list << ")> ";
        out << cpp_safe_identifier(name) << " = ";
        mark_declared(name);

        push_scope();
        for (const auto& [ptype, pname] : params) {
            (void)ptype;
            mark_declared(pname);
        }
        // `global name` in this def: bound like a parameter (see emit_free_function), so an assignment writes
        // the namespace-scope module variable instead of declaring a local that shadows it.
        if (node.annotations.closure.has_value()) {
            for (const std::string& gname : node.annotations.closure->global_names) mark_global(gname);
        }
        const std::optional<ResolvedType> saved_ret_type = std::exchange(current_return_type_, std::nullopt);
        const std::string saved_ret_cpp = std::exchange(current_return_cpp_type_, returns_none ? std::string() : ret_type);
        // A nested def is never itself a generator (sema/checker.cpp's
        // check_nested_functiondef rejects that at compile time -- see its
        // own comment) -- reset generator-emission state defensively for
        // the duration of its body so a stray `yield` bug elsewhere can
        // never make this closure inherit the *enclosing* function's
        // generator-ness (which would otherwise leak through since these
        // are plain data members, not re-derived per node).
        bool saved_is_generator = current_function_is_generator_;
        current_function_is_generator_ = false;
        const int saved_protected_yield_depth = protected_yield_depth_;
        protected_yield_depth_ = 0;
        std::vector<FinallyFrame> saved_finally_stack = std::move(finally_stack_);
        std::vector<RaiseContext> saved_raise_contexts = std::move(raise_contexts_);
        bool saved_has_slot = has_return_slot_;
        std::ostringstream body;
        push_scope();
        ++closure_depth_;
        begin_return_slot(body, indent + 1, node.children[0], current_return_cpp_type_);
        emit_block_stmts(body, node.children[0], indent + 1);
        --closure_depth_;
        pop_scope();
        std::string body_text = body.str();
        const SelfCapture self = own_self_in_closure(node, body_text);
        out << "[=" << self.capture << "](" << param_list << ")" << (self.mutable_copy ? " mutable" : "") << " -> "
            << ret_type << " {\n"
            << body_text << ind(indent) << "}";
        finally_stack_ = std::move(saved_finally_stack);
        raise_contexts_ = std::move(saved_raise_contexts);
        protected_yield_depth_ = saved_protected_yield_depth;
        has_return_slot_ = saved_has_slot;
        current_return_type_ = saved_ret_type;
        current_return_cpp_type_ = saved_ret_cpp;
        current_function_is_generator_ = saved_is_generator;
        pop_scope();
        out << ";\n";
    }

    // The element type of a `list(...)`/`set(...)` construction or a comprehension: the type its elements are known by, else
    // `object`.
    std::string literal_element_type(const std::optional<ResolvedType>& first_elem_type, const TypeId* inferred_elem = nullptr) {
        // The checker's own inferred element type: the join of every element, nullable when one is
        // `None` (checker.cpp's infer_sequence_literal_arg) -- `[B(), C()]` is `list[A]`.
        if (inferred_elem != nullptr && !inferred_elem->name.empty()) {
            return cpp_storage_type(classify_nested_type_id(*inferred_elem, ctx_), own_.dotted_name, &ctx_);
        }
        if (first_elem_type.has_value()) return cpp_storage_type(*first_elem_type, own_.dotted_name, &ctx_);
        return "NatPy::rt::Ref<NatPy::rt::object>";
    }

    // The C++ types of a display's `count` slots (a list's or set's element; a dict's key and value): the type arguments
    // the checker gave the display. One without any (an empty `[]` nothing gave a type) takes its first element's type,
    // else `object`.
    std::vector<std::string> display_slot_types(const TypedNode& node, size_t count) {
        std::vector<std::string> slots;
        if (node.type.has_value() && node.type->id.args.size() == count) {
            for (const TypeId& arg : node.type->id.args) {
                slots.push_back(cpp_storage_type(classify_nested_type_id(arg, ctx_), own_.dotted_name, &ctx_));
            }
            return slots;
        }
        const size_t entries = node.children.size() / count;
        for (size_t i = 0; i < count; ++i) {
            const std::optional<ResolvedType> first = entries > 0 ? node.children[i * entries].type : std::nullopt;
            slots.push_back(first.has_value() ? cpp_storage_type(*first, own_.dotted_name, &ctx_) : kObjectRefCppType);
        }
        return slots;
    }

    // One element, key or value of a list/dict/set display, in a slot of C++ type `slot_cpp_type`. Its conversions
    // are the checker's (settle_conversions.h).
    std::string emit_literal_element(const TypedNode& child, const std::string& slot_cpp_type) {
        bool slot_is_object = slot_cpp_type == kObjectRefCppType || slot_cpp_type == kNullableObjectRefCppType;
        // A `None` element is never boxed -- routing it through
        // `wrap_box`/`natpy_to_object` would wrongly match `natpy_to_object`'s generic
        // value-boxing overload and produce a real, non-null boxed object, so
        // `x is None` on it would read `false`. It is spelled `natpy_none`
        // rather than emit_constant's context-blind `nullptr`, which converts
        // to a `NullableRef<U>` slot but not to the `std::optional<U>` one a
        // `list[int | None]` literal has.
        bool is_none = child.ast != nullptr && is_none_literal(*child.ast);
        if (is_none) return "NatPy::rt::natpy_none";
        if (!slot_is_object) {
            std::string text = emit_stored_value_expr(child);
            if (child.type.has_value() && child.type->is_generator) return generator_into_slot(text, child, std::nullopt);
            return upcast_ref_into_nullable(
                text, type_after_tuple_step(child),
                slot_cpp_type, already_at_slot_type(child));
        }
        return emit_stored_value_expr(child);
    }

    // One value converted into slot type `slot_cpp` inside an unpacking
    // display's build-up (collections.md §10): an `object` slot boxes a value
    // type or upcasts a handle (wrap_box); any other slot goes through
    // natpy_display_elem's direct-list-initialization, so a narrowing
    // conversion stays the compile error an ordinary display's
    // `std::initializer_list<T>{...}` element gives instead of a silent
    // truncation.
    std::string convert_to_display_slot(const std::string& text, const std::optional<ResolvedType>& src_type,
                                        const std::string& slot_cpp) {
        if (slot_cpp == kObjectRefCppType || slot_cpp == kNullableObjectRefCppType) {
            bool src_is_object = src_type.has_value() && src_type->id.module.empty() && src_type->id.name == "object";
            return src_is_object ? text : wrap_box(text, src_type);
        }
        return "NatPy::rt::natpy_display_elem<" + slot_cpp + ">(" + text + ")";
    }

    // One ordinary (non-unpacking) element of an unpacking display, converted
    // into `slot_cpp` -- emit_literal_element's rendering (None, self, boxing)
    // plus convert_to_display_slot's narrowing-checked conversion.
    std::string display_plain_element(const TypedNode& c, const std::string& slot_cpp) {
        std::string text = emit_literal_element(c, slot_cpp);
        if (slot_cpp == kObjectRefCppType || slot_cpp == kNullableObjectRefCppType) return text;
        return "NatPy::rt::natpy_display_elem<" + slot_cpp + ">(" + text + ")";
    }

    // Statements feeding every element a display's `*src` entry contributes
    // into `sink(...)` (e.g. `__d0->append`), each converted into `slot_cpp`
    // (collections.md §10), in iteration order. A fixed-shape tuple source is
    // unrolled slot by slot (a `std::tuple` has no runtime iteration); a
    // `range` walks its own indices; every other source iterates through
    // write_iterable_loop, the same lowering `list(iterable)` uses. Braced
    // so sibling entries' loop temporaries never collide.
    void write_unpack_into(std::ostream& out, const TypedNode& unpack, const std::string& sink, const std::string& slot_cpp) {
        if (unpack.children.empty()) return;
        write_unpack_into(out, unpack.children[0], unpack.type, tuple_step(unpack), sink, slot_cpp);
    }
    // `item`: the type `src` yields.
    void write_unpack_into(std::ostream& out, const TypedNode& src, const std::optional<ResolvedType>& item,
                           const std::optional<ResolvedType>& to_var_tuple, const std::string& sink,
                           const std::string& slot_cpp) {
        out << "{\n";
        bool fixed_tuple = src.type.has_value() && is_fixed_tuple(*src.type);
        bool is_range = src.type.has_value() && src.type->category == TypeCategory::Value &&
                        is_builtins_module(src.type->id.module) && src.type->id.name == "range";
        if (fixed_tuple || is_range) {
            write_static_length_source(out, 1, src, item, to_var_tuple, sink, slot_cpp, "");
        } else {
            write_iterable_loop(out, 1, src, feed_display_slot("__e", item, to_var_tuple, sink, slot_cpp));
        }
        out << "}\n";
    }

    static bool is_fixed_tuple(const ResolvedType& t) {
        return t.id.module.empty() && t.id.name == "tuple" && !t.is_generator;
    }

    std::string feed_display_slot(const std::string& elem_text, const std::optional<ResolvedType>& elem_type,
                                  const std::optional<ResolvedType>& to_var_tuple, const std::string& sink,
                                  const std::string& slot_cpp) {
        const std::string text = to_var_tuple.has_value() ? var_tuple_from_fixed(elem_text, *to_var_tuple) : elem_text;
        return sink + "(" + convert_to_display_slot(text, elem_type, slot_cpp) + ");";
    }

    // The elements of `src`, a fixed-shape tuple or a `range` (whose elements have type `range_elem`), fed into
    // `sink` with no intermediate container. `reserve`, when not empty, is told how many come.
    void write_static_length_source(std::ostream& out, int indent, const TypedNode& src,
                                    const std::optional<ResolvedType>& range_elem,
                                    const std::optional<ResolvedType>& to_var_tuple, const std::string& sink,
                                    const std::string& slot_cpp, const std::string& reserve) {
        if (is_fixed_tuple(*src.type)) {
            std::string tmp = fresh_temp_name("__unpack_tuple");
            const std::vector<TypeId>& slots = src.type->id.args;
            out << ind(indent) << hoist_decl(src) << tmp << " = " << emit_expr(src) << ";\n";
            if (!reserve.empty() && slots.size() > 1) out << ind(indent) << reserve << "(" << slots.size() << ");\n";
            for (size_t i = 0; i < slots.size(); ++i) {
                out << ind(indent)
                    << feed_display_slot("std::get<" + std::to_string(i) + ">(" + tmp + ")",
                                         classify_nested_type_id(slots[i], ctx_), to_var_tuple, sink, slot_cpp)
                    << "\n";
            }
            return;
        }
        std::string tmp = fresh_temp_name("__unpack_range");
        out << ind(indent) << "auto " << tmp << " = " << emit_expr(src) << ";\n";
        if (!reserve.empty()) out << ind(indent) << reserve << "(static_cast<size_t>(" << tmp << ".len()));\n";
        out << ind(indent) << "for (int64_t __i = 0, __n = " << tmp << ".len(); __i < __n; ++__i) {\n"
            << ind(indent + 1) << feed_display_slot(tmp + "[__i]", range_elem, to_var_tuple, sink, slot_cpp) << "\n"
            << ind(indent) << "}\n";
    }

    // A `[...]`/`{...}`/`(...)` display with a `*src` entry (collections.md
    // §10): its length is only known at runtime, so it is built up
    // statement by statement in element order -- `sink` is
    // the container's single-element insertion method (`append` for `list`,
    // `add` for `set`, `natpy_push` for `tuple[T, ...]`), `container_t` the
    // fully-qualified container type, `slot_cpp` its element C++ type.
    std::string emit_unpacking_display(const TypedNode& node, const std::string& container_t,
                                       const std::string& sink_method, const std::string& slot_cpp) {
        return filled(node, container_t, [&](std::ostream& out, const std::string& result) {
            const std::string sink = result + "->" + sink_method;
            for (const TypedNode& c : node.children) {
                if (c.kind == TypedNodeKind::Unpack) {
                    write_unpack_into(out, c, sink, slot_cpp);
                    continue;
                }
                const std::string item = lead(out, 0, c, Lifetime::Block, [&] { return display_plain_element(c, slot_cpp); });
                out << sink << "(" << item << ");\n";
            }
        });
    }

    // With `repeat`, the non-empty literal `node` times that count (repeats_list_literal).
    std::string emit_list_literal(const TypedNode& node, const TypedNode* repeat = nullptr) {
        const std::string elem = display_slot_types(node, 1)[0];
        // `[1, 2, 3]` constructs the real, fully-qualified stdlib `list`
        // class (not a raw `ListCollection<T>` template name) -- same
        // convention as emit_call's `list(...)` path above.
        std::string list_t = qualified_generic_class_name("list", ctx_) + "<" + elem + ">";
        if (node.children.empty()) return "NatPy::rt::natpy_make_init<" + list_t + ">()";
        if (repeat != nullptr) {
            // Braces: the items are evaluated in order, before the count.
            std::string items;
            for (const TypedNode& c : node.children) items += (items.empty() ? "" : ", ") + emit_literal_element(c, elem);
            return "typename " + list_t + "::template Repeated<" + std::to_string(node.children.size()) + ">{{" + items +
                   "}, static_cast<int64_t>(" + emit_expr(*repeat) + ")}.make()";
        }
        if (display_has_unpack(node)) return emit_unpacking_display(node, list_t, "append", elem);
        std::ostringstream oss;
        oss << "NatPy::rt::natpy_display<" << list_t << ">({";
        bool first_elem = true;
        for (const TypedNode& c : node.children) {
            if (!first_elem) oss << ", ";
            first_elem = false;
            oss << emit_literal_element(c, elem);
        }
        oss << "})";
        return oss.str();
    }

    std::string emit_dict_literal(const TypedNode& node) {
        // children = [k0..kn-1, v0..vn-1] (checker.cpp's Dict case: all keys
        // typed first, then all values) -- n is exactly half the children.
        size_t n = node.children.size() / 2;
        const std::vector<std::string> slots = display_slot_types(node, 2);
        const std::string& key_t = slots[0];
        const std::string& val_t = slots[1];
        // `dict` is a real stdlib class now (natpy_stdlib/builtins.py) --
        // construct through its fully-qualified name (same convention as
        // `emit_list_literal`'s `qualified_generic_class_name("list", ...)`
        // call), not the raw `DictCollection<K, V>` RT storage type.
        std::string dict_t = qualified_generic_class_name("dict", ctx_) + "<" + key_t + ", " + val_t + ">";
        if (n == 0) return "NatPy::rt::natpy_make_init<" + dict_t + ">()";
        if (display_has_unpack(node)) return emit_unpacking_dict_display(node, dict_t, key_t, val_t);
        std::ostringstream oss;
        oss << "NatPy::rt::natpy_display<" << dict_t << ">({";
        bool first_entry = true;
        for (size_t i = 0; i < n; ++i) {
            if (!first_entry) oss << ", ";
            first_entry = false;
            oss << "{" << emit_literal_element(node.children[i], key_t) << ", "
                << emit_literal_element(node.children[n + i], val_t) << "}";
        }
        oss << "})";
        return oss.str();
    }

    // A dict display with a `**src` entry (collections.md §10): built up
    // entry by entry in source order inside an IIFE, each `key: value` entry
    // evaluating its key before its value and a later entry overwriting an
    // earlier equal key, exactly like CPython. A `**src` entry copies `src`'s
    // pairs -- straight off a concrete `dict`'s storage, otherwise through the
    // `keys()`/`__getitem__` pair every `Mapping[K, V]` implements (the
    // protocol CPython itself uses for a non-dict mapping).
    std::string emit_unpacking_dict_display(const TypedNode& node, const std::string& dict_t, const std::string& key_t,
                                            const std::string& val_t) {
        const size_t n = node.children.size() / 2;
        // `{**d}` (and `dict(d)`) alone, of a dict of the same types, is its direct copy.
        if (n == 1 && node.children[0].kind == TypedNodeKind::Unpack && !node.children[0].children.empty()) {
            const TypedNode& src = node.children[0].children[0];
            if (src.type.has_value() && !src.type->nullable && is_builtins_module(src.type->id.module) &&
                src.type->id.name == "dict" && src.type->id.args.size() == 2 &&
                bare_reference_inner_type(*src.type, own_.dotted_name, &ctx_) == dict_t) {
                return "(" + emit_expr(src) + ")->_natpy_copy()";
            }
        }
        return filled(node, dict_t, [&](std::ostream& out, const std::string& result) {
            for (size_t i = 0; i < n; ++i) {
                const TypedNode& key = node.children[i];
                const TypedNode& value = node.children[n + i];
                if (key.kind != TypedNodeKind::Unpack) {
                    const std::string k = fresh_temp_name("__key");
                    out << "{\n" << ind(1) << "auto " << k << " = " << display_plain_element(key, key_t) << ";\n"
                        << ind(1) << result << "->setitem(" << k << ", " << display_plain_element(value, val_t) << ");\n}\n";
                    continue;
                }
                if (!key.children.empty()) write_unpack_dict(out, key, value, result, key_t, val_t);
            }
        });
    }

    // The pairs of a `**src` entry (`key`; `value` carries its values' conversions), stored into `result`.
    void write_unpack_dict(std::ostream& out, const TypedNode& key, const TypedNode& value, const std::string& result,
                           const std::string& key_t, const std::string& val_t) {
        const TypedNode& src = key.children[0];
        const std::string map = fresh_temp_name("__unpack_map");
        // A fixed-shape tuple key/value bound for a `tuple[T, ...]` slot (tuple.md §6).
        auto slot = [&](const std::string& text, const TypedNode& s, const std::string& slot_cpp) {
            std::string t = s.annotations.conversions.has(ConversionKind::Tuple) ? converted_tuple(s, text) : text;
            return convert_to_display_slot(t, s.type, slot_cpp);
        };
        out << "{\n" << ind(1) << hoist_decl(src) << map << " = " << emit_expr(src) << ";\n";
        if (is_plain_dict(src.type)) {
            out << ind(1) << "for (const auto& __kv : *" << map << ") {\n"
                << ind(2) << result << "->setitem(" << slot("__kv.first", key, key_t) << ", "
                << slot("__kv.second", value, val_t) << ");\n" << ind(1) << "}\n";
        } else {
            out << ind(1) << "auto __keys = " << map << "->keys();\n"
                << ind(1) << "while (__keys->__next__()) {\n"
                << ind(2) << "auto __k = __keys->__value__();\n"
                << ind(2) << result << "->setitem(" << slot("__k", key, key_t) << ", "
                << slot(map + "->__getitem__(__k)", value, val_t) << ");\n" << ind(1) << "}\n";
        }
        out << "}\n";
    }

    std::string emit_set_literal(const TypedNode& node) {
        const std::string elem = display_slot_types(node, 1)[0];
        // `set` is a real stdlib class now (natpy_stdlib/builtins.py) --
        // construct through its fully-qualified name (same convention as
        // `emit_list_literal`/`emit_dict_literal`), not the raw
        // `SetCollection<T>` RT storage type.
        std::string set_t = qualified_generic_class_name("set", ctx_) + "<" + elem + ">";
        if (node.children.empty()) return "NatPy::rt::natpy_make_init<" + set_t + ">()";
        if (display_has_unpack(node)) return emit_unpacking_display(node, set_t, "add", elem);
        std::ostringstream oss;
        oss << "NatPy::rt::natpy_display<" << set_t << ">({";
        bool first_elem = true;
        for (const TypedNode& c : node.children) {
            if (!first_elem) oss << ", ";
            first_elem = false;
            oss << emit_literal_element(c, elem);
        }
        oss << "})";
        return oss.str();
    }

    // Emits the nested for/if skeleton for a comprehension's `generators`
    // (control-flow.md §4's "multiple for/if clauses" -- CPython's own
    // left-to-right nesting order), consuming node.children in lockstep via
    // `child_idx` (typed_ir.h's ListComp/DictComp/SetComp flat-children
    // layout: [iter, target, if0, if1, ...] per generator, re-zipped against
    // a re-walk of the raw `generators` AST list since the checker doesn't
    // duplicate that structure into the IR). `emit_innermost` is called
    // once, at the deepest nesting level, to emit the actual insertion
    // statement -- called lazily (not precomputed) so the elt/key/value
    // expression it emits sees every generator target already
    // `mark_declared` in this emitter's own scope stack.
    // `reserve_into`, when set, names the list the innermost statement appends exactly one item to per iteration of a
    // lone generator: a range or a sized container then makes room for its items first (natpy_reserve_items).
    // `may_freeze` is false when the innermost statement itself may run user code, which the clauses' own analysis
    // (TypedAnnotations::frozen_clauses) does not see.
    void emit_comprehension_loops(std::ostream& out, const TypedNode& node, const std::vector<AstValue>& generators,
                                    size_t gen_idx, size_t& child_idx, int indent,
                                    const std::function<void(std::ostream&, int)>& emit_innermost,
                                    const char* reserve_into = nullptr, bool may_freeze = true) {
        if (gen_idx >= generators.size()) {
            emit_innermost(out, indent);
            return;
        }
        if (!generators[gen_idx].is_node()) {
            emit_comprehension_loops(out, node, generators, gen_idx + 1, child_idx, indent, emit_innermost, nullptr,
                                     may_freeze);
            return;
        }
        const AstNode& gen = generators[gen_idx].as_node();
        const TypedNode& iter_typed = node.children[child_idx++];
        const TypedNode& target_typed = node.children[child_idx++];
        const bool frozen = may_freeze && gen_idx < 32 && ((node.annotations.frozen_clauses >> gen_idx) & 1) != 0;
        // Nothing can release what a frozen clause iterates: a field is read where it is.
        auto read_in_place = [&](const TypedNode& source) {
            const bool unpinned = frozen && ((node.annotations.unpinned_clauses >> gen_idx) & 1) != 0;
            const AstNode* base = unpinned ? source.ast : nullptr;
            while (base != nullptr && base->kind() == "Attribute") base = base->child("value");
            const std::string root =
                base != nullptr && base->kind() == "Name" ? base->string_field("id").value_or("") : "";
            return !root.empty() && (is_declared(root) || root == receiver_name_);
        };
        const AstNode* iter_func = iter_typed.kind == TypedNodeKind::Call && iter_typed.ast != nullptr
                                       ? iter_typed.ast->child("func")
                                       : nullptr;
        const std::string iter_attr = iter_func != nullptr && iter_func->kind() == "Attribute"
                                          ? iter_func->string_field("attr").value_or("")
                                          : "";
        const bool dict_view = iter_attr == "items" || iter_attr == "keys" || iter_attr == "values";
        const bool dict_in_place = frozen && gen.child("target") != nullptr &&
                                   (dict_view ? is_plain_dict(dict_loop_source(iter_typed).type)
                                              : iter_typed.kind != TypedNodeKind::Call && is_plain_dict(iter_typed.type));
        const std::optional<IndexedLists> indexed = indexed_lists(iter_typed, target_typed);
        std::string iter_text = dict_in_place ? emit_expr(dict_loop_source(iter_typed))
                                : indexed.has_value() ? std::string() : emit_expr(iter_typed);
        std::string elem_cpp_type = "auto";
        bool iter_is_list = iter_typed.type.has_value() && is_builtins_module(iter_typed.type->id.module) &&
                             iter_typed.type->id.name == "list" && !iter_typed.type->id.args.empty();
        // `set`/`frozenset` are real stdlib classes (module "builtins")
        // with their own public member `begin()`/`end()` (natpy_stdlib/
        // builtins.py's `set[T]` class-body `__emit_cpp__` block, an
        // internal fast path -- see that class's own header comment) --
        // needs the same dereference-before-range-for treatment `list`
        // gets just below, for the same reason.
        bool iter_is_set = iter_typed.type.has_value() && is_builtins_module(iter_typed.type->id.module) &&
                            (iter_typed.type->id.name == "set" || iter_typed.type->id.name == "frozenset") &&
                            !iter_typed.type->id.args.empty();
        // `str` is the same direct-member `begin()`/`end()` fast path as emit_for's own
        // `is_member_iter` (non-generic, so `elem_cpp_type` is left at "auto").
        bool iter_is_str = iter_typed.type.has_value() && is_builtins_module(iter_typed.type->id.module) &&
                            iter_typed.type->id.name == "str";
        // A generator-typed iterated expression carries its *element* type in
        // the ordinary `id`/`category` fields (ResolvedType::is_generator),
        // not a real `list`/`str`/`bytes` object -- a generator yielding
        // `str` is a `GeneratorImpl<Ref<str>>` here, iterated through its own
        // ADL `begin()`/`end()` (generator.h) and never dereferenced. None of
        // the direct-member fast paths below may claim it.
        bool iter_is_generator = iter_typed.type.has_value() && iter_typed.type->is_generator;
        if (iter_is_generator) {
            iter_is_list = false;
            iter_is_set = false;
            iter_is_str = false;
        }
        bool iter_is_direct_member = iter_is_list || iter_is_set || iter_is_str;
        if (iter_is_list || iter_is_set) {
            elem_cpp_type = cpp_storage_type(classify_nested_type_id(iter_typed.type->id.args[0], ctx_), own_.dotted_name,
                                             &ctx_);
        }
        // A generator takes the same plain range-for as the direct-member
        // fast paths above, just without their dereference step.
        bool is_generator_iter = iter_is_generator;
        const AstNode* target_ast = gen.child("target");
        // See emit_for's matching comment: a target that isn't a bare name
        // (`for k, (a, b) in ...`) gets a fresh compiler-internal item name,
        // bound to the target inside the body -- always as fresh
        // declarations in the comprehension's own scope (emit_target_bind's
        // `fresh_names`).
        bool target_is_name = target_ast != nullptr && target_ast->kind() == "Name";
        std::string tname = target_is_name ? target_ast->string_field("id").value_or("__it")
                                           : fresh_temp_name("__item");
        std::string tname_cpp = cpp_safe_identifier(tname);

        // Emits the `ifs`/recursive-nesting/closing tail shared by every
        // iteration strategy below, plus the per-target destructuring
        // decls -- factored out so the three loop shapes (direct-member,
        // generator-ADL, general protocol-dispatch) don't triplicate it.
        std::vector<std::string> items;
        auto emit_body = [&](std::ostream& o, int body_indent) {
            push_scope();
            // The clause's names hide the enclosing ones.
            const std::optional<int64_t> step =
                iter_typed.annotations.is_range_ctor_call && target_is_name ? literal_range_step(iter_typed) : std::nullopt;
            const KnownInts outer_ints = known_ints_;
            std::optional<KnownIntScope> unpacked;
            if (!target_is_name) unpacked.emplace(known_ints_);
            const KnownIntScope counted(known_ints_, tname, step.has_value()
                                                                ? std::optional(range_variable(iter_typed, *step, outer_ints))
                                                                : std::nullopt);
            if (!dict_in_place) mark_declared(tname);
            if (indexed.has_value()) {
                bind_items(o, body_indent, *target_ast, target_typed, items, /*fresh_names=*/true);
            } else if (dict_in_place) {
                emit_dict_entry_bind(o, body_indent, iter_typed, *target_ast, target_typed, "__entry", nullptr);
            } else if (!target_is_name && target_ast != nullptr) {
                emit_target_bind(o, body_indent, *target_ast, target_typed, tname, /*fresh_names=*/true, BoundFrom::Item);
            }
            size_t num_ifs = gen.list("ifs").size();
            int cur_indent = body_indent;
            for (size_t i = 0; i < num_ifs; ++i) {
                const TypedNode& cond = node.children[child_idx++];
                const std::string test = lead(o, cur_indent, cond, Lifetime::Quiet, [&] { return emit_condition(cond); });
                o << ind(cur_indent) << "if (" << test << ") {\n";
                ++cur_indent;
            }
            emit_comprehension_loops(o, node, generators, gen_idx + 1, child_idx, cur_indent, emit_innermost, nullptr,
                                     may_freeze);
            for (size_t i = 0; i < num_ifs; ++i) {
                --cur_indent;
                o << ind(cur_indent) << "}\n";
            }
            pop_scope();
        };

        if (indexed.has_value()) {
            write_indexed_loop(out, indent, *indexed, *node.ast, [&](int at, const std::vector<std::string>& read) {
                items = read;
                emit_body(out, at);
            });
            return;
        }

        // Opens the block that holds the source in a local, unless a frozen clause reads it where it is; the text the
        // loop reads it by.
        bool held = false;
        auto hold_source = [&](const TypedNode& source, const char* local) -> std::string {
            const bool in_place = read_in_place(source);
            if (in_place && is_place(source)) return iter_text;
            // A local nothing in the comprehension rebinds keeps its list alive by itself.
            if (is_variable(source) && !ast_may_rebind_name(*node.ast, name_of(source))) return iter_text;
            held = true;
            out << ind(indent++) << "{\n"
                << ind(indent) << (in_place ? std::string("auto&& ") + local + " = " : loop_source_decl(source, node.ast, local))
                << iter_text << ";\n";
            return local;
        };

        if (dict_in_place) {
            const std::string source = hold_source(dict_loop_source(iter_typed), "__dict_src");
            if (reserve_into != nullptr) {
                out << ind(indent) << "NatPy::rt::natpy_reserve_items(*" << reserve_into << ", 0, static_cast<int64_t>("
                    << source << "->len()));\n";
            }
            out << ind(indent) << "for (const auto& __entry : *" << source << ") {\n";
            emit_body(out, indent + 1);
            out << ind(indent) << "}\n";
            if (held) out << ind(indent - 1) << "}\n";
            return;
        }

        // `range(...)` used directly as this generator clause's own iterated expression: same
        // fast path as emit_for_range (known-gaps.md #6 -- a comprehension's own `for` clause
        // never got this check, so `range(n)` fell all the way through to the general
        // protocol-dispatch branch below and failed to compile). Checked ahead of every other
        // branch, same precedence as emit_for's own `emit_for_range` call. No `is_generator`
        // guard needed here (unlike the direct-member/generator-iter checks above): a bare
        // `range(...)` call node can never be `is_generator`-typed (that flag only ever appears
        // on a *different* call's return type, e.g. `itertools.chain(...)`'s `Iterator[T]`),
        // and comprehension bodies have no assignment statements, so the loop variable can be
        // driven directly (no separate `__i` control variable needed, unlike emit_for_range,
        // which has to guard against `for i in range(n): i = 100` not affecting iteration).
        if (iter_typed.annotations.is_range_ctor_call && !iter_typed.children.empty() &&
            iter_typed.children.size() <= 3) {
            std::string start_text, stop_text, step_text;
            range_ctor_bounds(iter_typed, start_text, stop_text, step_text);
            std::optional<int64_t> literal_step = literal_range_step(iter_typed);
            const bool reserves = reserve_into != nullptr && literal_step == 1;
            const bool shadows = bounds_mention(iter_typed, tname);
            const auto plain = [&](const TypedNode& bound) { return is_int_literal(bound) || (bound.kind == TypedNodeKind::Name && is_place(bound)); };
            const bool named = !literal_step.has_value() || shadows ||
                               (reserves && !std::all_of(iter_typed.children.begin(), iter_typed.children.end(), plain));
            if (named) {
                out << ind(indent++) << "{\n"
                    << range_bounds_decl(indent, start_text, stop_text, literal_step.has_value() ? "" : step_text);
                start_text = "__rstart";
                stop_text = "__rend";
            }
            if (reserves) {
                out << ind(indent) << "NatPy::rt::natpy_reserve_items(*" << reserve_into << ", " << plain_int_literal(start_text)
                    << ", " << plain_int_literal(stop_text) << ");\n";
            }
            out << ind(indent) << range_loop_header(tname_cpp, start_text, stop_text, literal_step, !named && stop_is_fixed(iter_typed, *node.ast));
            emit_body(out, indent + 1);
            out << ind(indent) << "}\n";
            if (named) out << ind(indent - 1) << "}\n";
            return;
        }
        // A fixed tuple: same lowering as emit_for's own (tuple.md §4), the slots converted to the
        // target's element type and iterated as a `std::array`.
        if (iter_typed.type.has_value() && !iter_typed.type->is_generator && !iter_typed.type->nullable &&
            iter_typed.type->id.module.empty() && iter_typed.type->id.name == "tuple") {
            std::string elem_t = target_typed.type.has_value()
                                     ? cpp_storage_type(*target_typed.type, own_.dotted_name, &ctx_)
                                     : std::string("NatPy::rt::Ref<NatPy::rt::object>");
            out << ind(indent) << "for (" << elem_t << " " << tname_cpp << " : NatPy::rt::natpy_tuple_items<" << elem_t
                << ">(" << iter_text << ")) {\n";
            emit_body(out, indent + 1);
            out << ind(indent) << "}\n";
            return;
        }
        if (iter_is_direct_member) {
            // See emit_for's matching comment (same hazard, same fix):
            // binding a possibly-prvalue `NatPy::rt::Ref<list<T>>`/
            // `NatPy::rt::Ref<set<T>>`/`NatPy::rt::Ref<str>`/... iterable
            // (e.g. `[x for x in [1, 2, 3]]`) to a named `auto&&` before
            // dereferencing it, rather than writing `*(iter_text)` directly
            // as the range-init expression, is required to keep the
            // temporary `Ref` alive for the whole loop body under `--no-gc`
            // intrusive refcounting.
            const std::string source = hold_source(iter_typed, "__list_src");
            if (reserve_into != nullptr) {
                out << ind(indent) << "NatPy::rt::natpy_reserve_items(*" << reserve_into << ", 0, NatPy::rt::natpy_len("
                    << source << "));\n";
            }
            if (iter_is_list && !frozen) {
                // The live list, as emit_for_loop reads it: items the body appends are visited too.
                out << ind(indent) << "for (int64_t __li = 0; __li < NatPy::rt::natpy_len(" << source << "); ++__li) {\n";
                out << ind(indent + 1) << elem_cpp_type << " " << tname_cpp << " = " << source
                    << "->getitem(__li);\n";
            } else {
                const bool by_ref = frozen && !iter_is_str && in_place_element(iter_typed.type);
                out << ind(indent) << "for (" << (by_ref ? "const " : "") << elem_cpp_type << (by_ref ? "& " : " ")
                    << tname_cpp << " : *" << source << ") {\n";
            }
            emit_body(out, indent + 1);
            out << ind(indent) << "}\n";
            if (held) out << ind(indent - 1) << "}\n";
            return;
        }
        if (is_generator_iter) {
            // The generator is bound to a named local, never written as the range-init expression: when that
            // expression is an immediately invoked lambda (the evaluation-order hoist of a call with arguments),
            // MSVC reports C2011 ("<lambda_1>: 'class' type redefinition") for a lambda in a range-for's
            // range-init inside the comprehension's own lambda.
            out << ind(indent) << "{\n";
            out << ind(indent + 1) << "auto&& __gen_src = " << iter_text << ";\n";
            out << ind(indent + 1) << "for (" << elem_cpp_type << " " << tname_cpp << " : __gen_src) {\n";
            emit_body(out, indent + 2);
            out << ind(indent + 1) << "}\n";
            out << ind(indent) << "}\n";
            return;
        }
        // `[item for item in SomeEnum]` / `{item.value: item for item in SomeEnum}`
        // (SomeEnum the CLASS itself): same enum-class special case as
        // emit_for's own emit_for_enum_class, materializing the fixed,
        // compile-time-known member list from ClassInterface::enum_members
        // (declaration order) rather than requiring a real `__iter__` on the
        // `type_npy7` descriptor -- see that function's comment for the
        // full rationale.
        if (iter_typed.type.has_value() && iter_typed.type->id.name == "type" && iter_typed.type->id.args.size() == 1) {
            const ClassInterface* eci = find_class_interface(iter_typed.type->id.args[0], ctx_);
            if (eci != nullptr && eci->enum_kind != natpy::sema::EnumKind::None) {
                std::string enum_elem_cpp_type =
                    cpp_storage_type(ResolvedType{iter_typed.type->id.args[0], TypeCategory::Value}, own_.dotted_name,
                                     &ctx_);
                out << ind(indent) << "for (const " << enum_elem_cpp_type << "& " << tname_cpp << " : "
                    << enum_members_list(*eci, enum_elem_cpp_type) << ") {\n";
                emit_body(out, indent + 1);
                out << ind(indent) << "}\n";
                return;
            }
        }
        // General/abstract case -- same protocol-dispatch lowering as
        // emit_for's own matching branch (docs/03-semantics/control-flow.md,
        // docs/04-compiler-internals/cpp-glue.md's `Iterable[T]`/
        // `Iterator[T]` protocol docstrings): the iterated expression's
        // static type is not one of the concrete fast paths above -- e.g.
        // `dict[K, V].items()`'s declared `_Iterator[tuple[K, V]]` return
        // type, or any user-defined `Iterable[T]`/`Mapping[K, V]` --
        // dispatched dynamically via `__iter__()`/`__next__()`/`__value__()`
        // rather than a C++20 range-based `for`/ADL `begin()`/`end()`,
        // which this abstract interface does not provide.
        if (!iter_typed.type.has_value()) {
            elem_cpp_type = "auto";
        } else if (iter_typed.annotations.iteration_element_type.has_value()) {
            elem_cpp_type = cpp_storage_type(*iter_typed.annotations.iteration_element_type, own_.dotted_name, &ctx_);
        } else if (!iter_typed.type->id.args.empty() && !iter_typed.type->id.args[0].is_type_param) {
            elem_cpp_type = cpp_storage_type(classify_nested_type_id(iter_typed.type->id.args[0], ctx_), own_.dotted_name,
                                             &ctx_);
        }
        out << ind(indent) << "{\n";
        bool already_iterator = iter_typed.type.has_value() && is_builtin_iterator_type(iter_typed.type->id, ctx_);
        out << ind(indent + 1) << loop_source_decl(iter_typed, node.ast, already_iterator ? "__it" : "__iter_src")
            << iter_text << ";\n";
        if (iter_typed.annotations.iter_dunder_is_generator) {
            // See emit_for's matching branch: a raw generator `__iter__` is itself a C++ range.
            out << ind(indent + 1) << "for (" << elem_cpp_type << " " << tname_cpp << " : __iter_src" << member_operator(iter_typed) << "__iter__()) {\n";
            emit_body(out, indent + 2);
            out << ind(indent + 1) << "}\n";
            out << ind(indent) << "}\n";
            return;
        }
        if (!already_iterator) {
            out << ind(indent + 1) << "auto __it = __iter_src" << member_operator(iter_typed) << "__iter__();\n";
        }
        out << ind(indent + 1) << "while (__it->__next__()) {\n";
        out << ind(indent + 2) << elem_cpp_type << " " << tname_cpp << " = __it->__value__();\n";
        emit_body(out, indent + 2);
        out << ind(indent + 1) << "}\n";
        out << ind(indent) << "}\n";
    }

    // The element type a list/set comprehension builds with: its own element expression's
    // type, unless the checker retargeted the comprehension to a wider element type its
    // target slot expects (checker.cpp's retarget_comprehension_elt).
    std::optional<ResolvedType> comprehension_element_type(const TypedNode& node) {
        return comprehension_slot_type(node, 0, 1, node.children.back());
    }

    // Same for one slot (`arg_idx` of `arg_count` type arguments) of a comprehension, e.g. a dict comprehension's
    // key or value expression `elt`.
    std::optional<ResolvedType> comprehension_slot_type(const TypedNode& node, size_t arg_idx, size_t arg_count,
                                                        const TypedNode& elt) {
        if (!node.type.has_value() || node.type->id.args.size() != arg_count) return elt.type;
        const TypeId& built = node.type->id.args[arg_idx];
        if (built.name.empty()) return elt.type;
        if (elt.type.has_value() && elt.type->id == built) return elt.type;
        return classify_nested_type_id(built, ctx_);
    }

    // `node`'s value, a new `container` that statements ahead of the expression fill: `fill` writes them, for a
    // container named by its second argument.
    std::string filled(const TypedNode& node, const std::string& container,
                       const std::function<void(std::ostream&, const std::string&)>& fill) {
        const std::string handle = "NatPy::rt::Ref<" + container + ">";
        const std::string result = value_local(node, handle, "__result");
        const auto target = built_as_.find(&node);
        const bool named = target != built_as_.end() && target->second.used;
        std::ostringstream oss;
        oss << "auto " << result << " = NatPy::rt::natpy_make_ref<" << container
            << ">();\n";
        fill(oss, result);
        own_prelude_->add(oss.str(), !named);
        own_prelude_->result = result;
        return result;
    }

    // The local of type `cpp_type` that statements ahead of `node` leave its value in: the one a declaration is about to
    // give it to (`build_as`), else a new one named after `stem`.
    std::string value_local(const TypedNode& node, const std::string& cpp_type, const char* stem) {
        const auto target = built_as_.find(&node);
        if (target == built_as_.end() || target->second.cpp_type != cpp_type) return fresh_temp_name(stem);
        target->second.used = true;
        return target->second.name;
    }

    // A comprehension's value; `add` writes one item's statements.
    std::string build_in_loops(const TypedNode& node, const std::string& container,
                               const std::function<void(std::ostream&, int, const std::string&)>& add, bool reserves = false) {
        return filled(node, container, [&](std::ostream& out, const std::string& result) {
            size_t child_idx = 0;
            emit_comprehension_loops(out, node, node.ast->list("generators"), 0, child_idx, 0,
                                     [&](std::ostream& o, int at) { add(o, at, result); }, reserves ? result.c_str() : nullptr);
        });
    }

    std::string emit_list_comp(const TypedNode& node) {
        std::string list_object_t = qualified_generic_class_name("list", ctx_) + "<NatPy::rt::Ref<NatPy::rt::object>>";
        if (node.ast == nullptr || node.children.empty()) return "NatPy::rt::natpy_make_init<" + list_object_t + ">()";
        const TypedNode& elt = node.children.back();
        std::string elem = literal_element_type(comprehension_element_type(node));
        std::string list_t = qualified_generic_class_name("list", ctx_) + "<" + elem + ">";
        const std::vector<AstValue>& generators = node.ast->list("generators");
        const bool one_per_iteration =
            generators.size() == 1 && generators[0].is_node() && generators[0].as_node().list("ifs").empty();
        return build_in_loops(node, list_t, [&](std::ostream& o, int at, const std::string& result) {
            const std::string item = lead(o, at, elt, Lifetime::Block, [&] { return emit_literal_element(elt, elem); });
            o << ind(at) << result << "->append(" << item << ");\n";
        }, one_per_iteration);
    }

    // `next(x for x in xs if p(x))`, with a default or without: a loop that stops at the first item (control-flow.md §4a).
    std::optional<std::string> emit_next_of_genexpr(const TypedNode& node, const std::string& item) {
        const TypedNode& comp = node.children[0];
        if (comp.kind != TypedNodeKind::ListComp || comp.ast == nullptr || comp.ast->kind() != "GeneratorExp" ||
            comp.children.empty() || !comp.children.back().type.has_value()) {
            return std::nullopt;
        }
        const TypedNode& elt = comp.children.back();
        const bool has_default = node.annotations.next_call_has_default && node.children.size() >= 2;
        std::string otherwise;
        if (has_default) {
            const TypedNode& given = node.children[1];
            const bool none = given.type.has_value() && given.type->is_none_marker;
            otherwise = none ? none_literal_for(*node.type) : emit_stored_value_expr(given);
            if (!none && given.kind != TypedNodeKind::Constant) {
                const std::string local = fresh_temp_name("__default");
                own_prelude_->add(item + " " + local + " = " + otherwise + ";", !released_quietly(given.type));
                otherwise = "std::move(" + local + ")";
            }
        }
        const std::string found = fresh_temp_name("__next");
        const std::string found_t = "std::optional<" + cpp_storage_type(*elt.type, own_.dotted_name, &ctx_) + ">";
        auto loops = [&](std::ostream& out, int indent, const std::string& leave) {
            size_t child_idx = 0;
            emit_comprehension_loops(out, comp, comp.ast->list("generators"), 0, child_idx, indent, [&](std::ostream& o, int at) {
                const std::string value = lead(o, at, elt, Lifetime::Block, [&] { return emit_stored_value_expr(elt); });
                o << ind(at) << found << ".emplace(" << value << ");\n" << ind(at) << leave << "\n";
            });
        };
        std::ostringstream decl;
        if (comp.ast->list("generators").size() == 1) {
            decl << found_t << " " << found << ";\n";
            loops(decl, 0, "break;");
        } else {  // leaves every loop
            decl << "auto " << found << " = [&] {\n" << ind(1) << found_t << " " << found << ";\n";
            loops(decl, 1, "return " + found + ";");
            decl << ind(1) << "return " << found << ";\n}();";
        }
        own_prelude_->add(decl.str(), !released_quietly(elt.type));
        if (has_default) return "NatPy::rt::natpy_found_or<" + item + ">(std::move(" + found + "), " + otherwise + ")";
        return "NatPy::rt::natpy_found<" + item + ", " + qualified_generic_class_name("StopIteration", ctx_) + ">(std::move(" +
               found + "))";
    }

    // `any`, `all`, `sum`, `min`, `max` or `str.join` over a comprehension written in the call: one loop that feeds each
    // element to the result, with no list between them (control-flow.md §4a). `any`/`all` stop at the deciding element,
    // as CPython's do over a generator expression; over a list display every element is evaluated first there, which
    // only the others, whose own work cannot be observed, may interleave. nullopt leaves the call to its function.
    std::optional<std::string> emit_fused_comprehension(const TypedNode& node,
                                                        const std::map<const AstNode*, const TypedNode*>& by_ast) {
        const std::optional<natpy::ir::CallBindingPlan>& plan = node.annotations.call_binding;
        if (!plan.has_value() || plan->args_in_param_order.empty() || plan->vararg_param_index.has_value()) return std::nullopt;
        auto arg = [&](size_t i) -> const TypedNode* {
            if (i >= plan->args_in_param_order.size() || plan->args_in_param_order[i] == nullptr) return nullptr;
            auto it = by_ast.find(plan->args_in_param_order[i]);
            return it == by_ast.end() ? nullptr : it->second;
        };
        const TypedNode* comp = arg(0);
        if (comp == nullptr || comp->kind != TypedNodeKind::ListComp || comp->ast == nullptr || comp->children.empty()) {
            return std::nullopt;
        }
        const TypedNode& elt = comp->children.back();
        if (!elt.type.has_value()) return std::nullopt;
        // Testing, comparing or dropping any other element may run user code.
        const bool scalar = !elt.type->is_generator && !elt.type->is_type_param &&
                            (elt.type->id.module.empty() || is_builtins_module(elt.type->id.module)) &&
                            (elt.type->id.name == "int" || elt.type->id.name == "float" || elt.type->id.name == "bool" ||
                             elt.type->id.name == "str");
        // The loops as statements ahead of the call's value: `add` writes one element's, after `decl`.
        auto loops = [&](const std::string& decl, const std::function<std::string(std::ostream&, int)>& add) {
            std::ostringstream oss;
            if (!decl.empty()) oss << decl << "\n";
            size_t child_idx = 0;
            emit_comprehension_loops(oss, *comp, comp->ast->list("generators"), 0, child_idx, 0,
                                     [&](std::ostream& o, int at) {
                                         const std::string statement = add(o, at);
                                         o << ind(at) << statement << "\n";
                                     }, nullptr, scalar);
            return oss.str();
        };
        auto item_text = [&](std::ostream& o, int at) {
            return lead(o, at, elt, Lifetime::Block, [&] { return emit_stored_value_expr(elt); });
        };

        if (plan->has_receiver) {
            const AstNode* func = node.ast->child("func");
            const std::optional<ResolvedType>& on = node.children[0].type;
            if (func == nullptr || func->string_field("attr").value_or("") != "join" || !is_plain_str(on) ||
                !is_plain_str(elt.type)) {
                return std::nullopt;
            }
            const std::string joined = fresh_temp_name("__joined");
            const std::string joiner = "NatPy::rt::StrJoiner<" + render_imported_name("builtins", "str") + "> " + joined +
                                       "(" + emit_expr(node.children[0]) + ");";
            own_prelude_->add(loops(joiner, [&](std::ostream& o, int at) {
                const bool pieces = elt.kind == TypedNodeKind::JoinedStr && elt.ast != nullptr;
                return joined + ".add(" + (pieces ? string_parts_list(joined_str_parts(elt)) : item_text(o, at)) + ");";
            }));
            return joined + ".value()";
        }

        if (!node.annotations.callee.has_value()) return std::nullopt;
        const std::string& key = node.annotations.callee->key;
        if (key == "builtins::any" || key == "builtins::all") {
            if (comp->ast->kind() != "GeneratorExp") return std::nullopt;
            const bool any = key == "builtins::any";
            const std::string decides = any ? "true" : "false";
            const std::string otherwise = any ? "false" : "true";
            auto decided = [&](const std::string& then) {
                return [&, then](std::ostream& o, int at) {
                    const std::string test = lead(o, at, elt, Lifetime::Quiet, [&] {
                        return any ? emit_condition(elt) : emit_negated_condition(elt);
                    });
                    return "if (" + test + ") " + then;
                };
            };
            if (own_prelude_in_lambda_ || returned_ == &node) {
                own_prelude_->add(loops("", decided("return " + decides + ";")));
                return otherwise;
            }
            if (comp->ast->list("generators").size() > 1) {
                std::string text = "[&] {\n";
                for (const std::string& line : indented_lines(loops("", decided("return " + decides + ";")))) text += line;
                return text + ind(1) + "return " + otherwise + ";\n}()";
            }
            const std::string found = value_local(node, "bool", any ? "__any" : "__all");
            own_prelude_->result = found;
            own_prelude_->add(loops("bool " + found + " = " + otherwise + ";",
                                    decided("{ " + found + " = " + decides + "; break; }")));
            return found;
        }

        const bool sum = key == "builtins::sum";
        const bool max = key == "builtins::max";
        if ((!sum && !max && key != "builtins::min") || !node.type.has_value() ||
            !node.annotations.explicit_call_type_args.has_value() ||
            node.annotations.explicit_call_type_args->empty()) {
            return std::nullopt;
        }
        const ResolvedType& item = node.annotations.explicit_call_type_args->front();
        const std::string item_t = cpp_storage_type(item, own_.dotted_name, &ctx_);
        // The other argument is evaluated before the loops start: a constant, whose value nothing they do can change.
        const TypedNode* other = arg(sum ? 1 : 2);
        if (other != nullptr && (other->kind != TypedNodeKind::Constant || !other->type.has_value() ||
                                 other->type->nullable || other->type->is_none_marker || other->type->id != item.id)) {
            return std::nullopt;
        }
        if (sum) {
            const bool is_float = item.id.module.empty() && item.id.name == "float";
            const bool is_int = item.id.module.empty() && item.id.name == "int";
            if ((!is_float && !is_int) || item.nullable) return std::nullopt;
            const std::string start = other != nullptr ? emit_expr(*other) : is_float ? "0.0" : "0";
            const std::string type = is_float ? "double" : "int64_t";
            const std::string total = value_local(node, type, "__sum");
            own_prelude_->add(loops(type + " " + total + " = " + start + ";", [&](std::ostream& o, int at) {
                const std::string item_value = item_text(o, at);
                return is_float ? total + " += " + item_value + ";"
                                : total + " = NatPy::rt::natpy_iadd(" + total + ", " + item_value + ");";
            }));
            own_prelude_->result = total;
            return total;
        }
        // An element's `<` may be the user's, whose effects a list would keep after every element's own.
        if (arg(1) != nullptr || elt.type->id != item.id || elt.type->nullable != item.nullable ||
            (comp->ast->kind() != "GeneratorExp" && compares_with_user_code(item.id))) {
            return std::nullopt;
        }
        const std::string name = max ? "max" : "min";
        const std::string best = fresh_temp_name(max ? "__max" : "__min");
        own_prelude_->add(loops("std::optional<" + item_t + "> " + best + ";", [&](std::ostream& o, int at) {
            return "NatPy::rt::natpy_keep_" + name + "<" + item_t + ">(" + best + ", " + item_text(o, at) + ");";
        }), !released_quietly(item));
        return other != nullptr
                   ? "(" + best + ".has_value() ? *" + best + " : " + emit_expr(*other) + ")"
                   : "NatPy::rt::natpy_kept(std::move(" + best + "), \"" + name + "() iterable argument is empty\")";
    }

    static bool is_plain_str(const std::optional<ResolvedType>& t) {
        return t.has_value() && !t->nullable && !t->is_generator && !t->is_type_param && is_builtins_module(t->id.module) &&
               t->id.name == "str";
    }

    std::string emit_set_comp(const TypedNode& node) {
        std::string set_object_t = qualified_generic_class_name("set", ctx_) + "<NatPy::rt::Ref<NatPy::rt::object>>";
        if (node.ast == nullptr || node.children.empty()) return "NatPy::rt::natpy_make_init<" + set_object_t + ">()";
        const TypedNode& elt = node.children.back();
        std::string elem = literal_element_type(comprehension_element_type(node));
        std::string set_t = qualified_generic_class_name("set", ctx_) + "<" + elem + ">";
        return build_in_loops(node, set_t, [&](std::ostream& o, int at, const std::string& result) {
            const std::string item = lead(o, at, elt, Lifetime::Block, [&] { return emit_literal_element(elt, elem); });
            o << ind(at) << result << "->insert_item(" << item << ");\n";
        });
    }

    std::string emit_dict_comp(const TypedNode& node) {
        // `dict` is a real stdlib class now (natpy_stdlib/builtins.py) --
        // construct through its fully-qualified name, same convention as
        // `emit_dict_literal`/`emit_list_comp`.
        std::string dict_object_t = qualified_generic_class_name("dict", ctx_) + "<NatPy::rt::Ref<NatPy::rt::object>, NatPy::rt::Ref<NatPy::rt::object>>";
        if (node.ast == nullptr || node.children.size() < 2) return "NatPy::rt::natpy_make_init<" + dict_object_t + ">()";
        const TypedNode& key = node.children[node.children.size() - 2];
        const TypedNode& value = node.children.back();
        const std::string key_t = literal_element_type(comprehension_slot_type(node, 0, 2, key));
        const std::string val_t = literal_element_type(comprehension_slot_type(node, 1, 2, value));
        std::string dict_t = qualified_generic_class_name("dict", ctx_) + "<" + key_t + ", " + val_t + ">";
        return build_in_loops(node, dict_t, [&](std::ostream& o, int at, const std::string& result) {
            const std::string k = lead(o, at, key, Lifetime::Block, [&] { return emit_literal_element(key, key_t); });
            // The value's own statements may run before the store when they cannot tell the key from what it was.
            const std::string v = evaluation_order().facts(key, {}).inert()
                                      ? lead(o, at, value, Lifetime::Block, [&] { return emit_literal_element(value, val_t); })
                                      : emit_literal_element(value, val_t);
            o << ind(at) << result << "->setitem(" << k << ", " << v << ");\n";
        });
    }

    // How a closure reaches `self`. One that may outlive the call that creates it owns the receiver: `body` is
    // rewritten to go through a captured handle -- one word, so `self` and one more capture still fit a
    // std::function's inline buffer -- or, in a `@value_type`, reads the captured copy. One proven to stay within
    // the frame (TypedAnnotations::closure_within_frame) reads the frame's own `this`.
    // `capture` is what to add after the closure's `=`; `mutable_copy` whether the copy needs a `mutable` lambda.
    struct SelfCapture {
        std::string capture;
        bool mutable_copy = false;
    };
    SelfCapture own_self_in_closure(const TypedNode& node, std::string& body) const {
        const TypedAnnotations& a = node.annotations;
        if (a.closure_within_frame || self_is_copied_) return {};
        if (!a.closure_reads_self) {
            if (std::string probe = body; natpy::ir::verify_requested() && retarget_this(probe, "")) {
                throw std::logic_error("internal error: the closure on line " + std::to_string(node.span.line.value_or(0)) +
                                       " reads a receiver it does not capture");
            }
            return {};
        }
        if (member_scope_class_ != nullptr && member_scope_class_->is_value_type) return {", *this", true};
        retarget_this(body, kClosureSelf);
        return {std::string(", ") + kClosureSelf + " = NatPy::rt::natpy_self_ref(this)", false};
    }
    static constexpr const char* kClosureSelf = "__natpy_self";

    std::string emit_lambda(const TypedNode& node) {
        // An adapter for a compiler-intrinsic builtin passed as a value
        // (checker.cpp's try_type_callable_value_adapter) keeps `.ast` pointed at
        // the original `Name` the call site wrote -- argument identity --
        // and carries its synthetic `lambda p: <builtin>(p)` subtree here.
        const AstNode* lambda_ast = node.annotations.intrinsic_adapter_ast != nullptr
                                         ? node.annotations.intrinsic_adapter_ast.get()
                                         : node.ast;
        if (lambda_ast == nullptr) return "[](){}";
        const AstNode* args = lambda_ast->child("args");
        std::vector<std::string> param_names;
        if (args != nullptr) {
            for (const AstValue& v : args->list("posonlyargs")) {
                if (v.is_node()) param_names.push_back(v.as_node().string_field("arg").value_or("p"));
            }
            for (const AstValue& v : args->list("args")) {
                if (v.is_node()) param_names.push_back(v.as_node().string_field("arg").value_or("p"));
            }
        }
        // `functools.partial` bound values: evaluated here, once, in the enclosing scope, and captured by
        // value under their synthesized names.
        std::string captures = "=";
        const std::vector<std::string>& init_captures = node.annotations.lambda_init_captures;
        for (size_t i = 0; i < init_captures.size() && i + 1 < node.children.size(); ++i) {
            captures += ", " + cpp_safe_identifier(init_captures[i]) + " = " + emit_stored_value_expr(node.children[i + 1]);
        }
        push_scope();
        for (const std::string& p : param_names) mark_declared(p);
        for (const std::string& c : init_captures) mark_declared(c);
        const TypedNode* outer_discarded = discarded_value_node_;
        if (!node.children.empty() && node.children[0].type.has_value() && node.children[0].type->is_none_marker) {
            discarded_value_node_ = &node.children[0];  // a `-> None` lambda returns its call's `void`
        }
        ++closure_depth_;
        if (!param_names.empty()) ++auto_param_depth_;
        std::string body_text = "return 0;";
        {
            const KnownIntScope parameters(known_ints_);
            if (!node.children.empty()) {
                const TypedNode& result = node.children[0];
                // A walrus binds a local of the lambda's own, whatever an enclosing name of the same spelling is.
                std::ostringstream locals;
                std::vector<const TypedNode*> parts{&result};
                while (!parts.empty()) {
                    const TypedNode& part = *parts.back();
                    parts.pop_back();
                    if (part.kind == TypedNodeKind::Lambda) continue;
                    for (const TypedNode& c : part.children) parts.push_back(&c);
                    const AstNode* target = part.kind == TypedNodeKind::NamedExpr ? part.ast->child("target") : nullptr;
                    if (target == nullptr || !part.type.has_value()) continue;
                    const std::string name = target->string_field("id").value_or("");
                    walrus_assignment_names_.insert(name);
                    declare_unassigned_local(locals, 1, name, cpp_storage_type(*part.type, own_.dotted_name, &ctx_));
                }
                const Led body = led(result, Lifetime::Block,
                                     [&] { return upcast_into_marked_slot(emit_stored_value_expr(result), result); });
                std::ostringstream statements;
                statements << locals.str();
                write_prelude(statements, body.prelude, 1);
                body_text = statements.str().empty() ? "return " + body.text + ";"
                                                     : "\n" + statements.str() + ind(1) + "return " + body.text + ";\n";
            }
        }
        --closure_depth_;
        if (!param_names.empty()) --auto_param_depth_;
        discarded_value_node_ = outer_discarded;
        pop_scope();

        std::string params;
        for (size_t i = 0; i < param_names.size(); ++i) {
            if (i != 0) params += ", ";
            params += "auto " + cpp_safe_identifier(param_names[i]);
        }
        // Capture by value: every fixture's closures only read the captured
        // outer names (never mutate them after capture), so a by-value
        // capture observationally matches Python's closure-over-a-binding
        // semantics without needing the heap-cell promotion machinery
        // control-flow.md §2 describes for the general (mutate-after-
        // capture) case -- not exercised by this battery. A generic (`auto`
        // parameter) lambda converts implicitly to whatever
        // `std::function<R(Args...)>` the target Callable-typed slot
        // expects (mapping-tables.md's Callable[[A], R] -> std::function<
        // R(A)> routing in type_mapping.cpp).
        const SelfCapture self = own_self_in_closure(node, body_text);
        return "[" + captures + self.capture + "](" + params + ")" + (self.mutable_copy ? " mutable" : "") +
               (body_text[0] == '\n' ? " {" + body_text + "}" : " { " + body_text + " }");
    }

    // The checker's fixed_tuple_needs_conversion, for a branch of a conditional that adopted its slot's type.
    bool tuple_reaches_only_by_element(const TypeId& have, const TypeId& want) {
        for (size_t i = 0; i < have.args.size() && i < want.args.size(); ++i) {
            const ResolvedType h = classify_nested_type_id(have.args[i], ctx_);
            const ResolvedType w = classify_nested_type_id(want.args[i], ctx_);
            if (cpp_storage_type(h, own_.dotted_name, &ctx_) == cpp_storage_type(w, own_.dotted_name, &ctx_)) continue;
            if (is_fixed_tuple(h)) {
                if (!is_fixed_tuple(w) || tuple_reaches_only_by_element(have.args[i], want.args[i])) return true;
                continue;
            }
            const bool handle = h.category != TypeCategory::Value && !h.is_native_cpp;
            if (w.id.module.empty() && w.id.name == "object" && !handle) return true;
            if (handle && w.nullable && !h.nullable) return true;
        }
        return false;
    }

    static std::string name_of(const TypedNode& n) {
        return n.kind == TypedNodeKind::Name && n.ast != nullptr ? n.ast->string_field("id").value_or("") : "";
    }
    bool is_borrowed_name(const TypedNode& n) { return !name_of(n).empty() && is_borrowed(name_of(n)); }
    // The owning handle a `T*` parameter proved non-null is read as where a value is asked for (object_of drops it).
    std::string borrowed_as_handle(const TypedNode& n) {
        return "NatPy::rt::natpy_borrow_to_owned(" + resolved_name(name_of(n)) + ")";
    }
    // The raw pointer of `text`, an operand of `is` that is an object.
    std::string identity_pointer(const TypedNode& n, const std::string& text) {
        if (is_bare_self_or_cls_name(n) || (is_borrowed_name(n) && !n.annotations.narrowed_from.has_value())) return text;
        const std::string* pointer = lent_to_consumer(n);
        return pointer != nullptr ? *pointer : text + ".get()";
    }

    std::string emit_ifexp(const TypedNode& node) {
        // A statically decided, side-effect-free test: only the live arm was typed.
        if (node.annotations.dead_branch.has_value() && node.children.size() == 2) return emit_expr(node.children[1]);
        if (node.children.size() < 3) return "0";
        // emit_condition, not a bare emit_expr: the ternary's test needs the same container/
        // user-class __bool__ dispatch (natpy_truthy) an `if`/`while` condition gets, or a
        // truthy-only-non-null check on a list/str/... operand would silently misevaluate.
        std::string test = emit_condition(node.children[0]);
        // C++ gives `x = a ? b : c` to the assignment, and `a ? b : c ? d : e` to the last arm.
        if (node.children[0].kind == TypedNodeKind::NamedExpr || node.children[0].kind == TypedNodeKind::IfExp) test = "(" + test + ")";
        auto arm_text = [&](const TypedNode& arm) {
            return generator_into_slot(emit_stored_value_expr(arm), arm, node.type);
        };
        std::string true_expr = arm_text(node.children[1]);
        std::string false_expr = arm_text(node.children[2]);
        // Callable branches (a function, a lambda, an adapter) are distinct C++ types: give `?:` one, the result's
        // `std::function`; nullable, the optional of it, whose empty value a `None` branch is.
        if (node.type.has_value() && node.type->id.module.empty() && node.type->id.name == "Callable") {
            const ResolvedType* converted = converted_slot_type(node);
            const ResolvedType& result = converted != nullptr ? *converted : *node.type;
            std::string cpp_type = cpp_storage_type(result, own_.dotted_name, &ctx_);
            if (result.nullable) {
                // A None arm that is not the literal is an expression with effects, evaluated before its empty value.
                auto arm = [&](const TypedNode& child, const std::string& text) -> std::string {
                    if (!child.type.has_value() || !child.type->is_none_marker) return cpp_type + "(" + text + ")";
                    if (text == "nullptr") return cpp_type + "()";
                    return "((void)(" + text + "), " + cpp_type + "())";
                };
                return "(" + test + " ? " + arm(node.children[1], true_expr) + " : " + arm(node.children[2], false_expr) +
                       ")";
            }
            return "(" + test + " ? " + cpp_type + "(" + true_expr + ") : " + cpp_type + "(" + false_expr + "))";
        }
        // A borrowed local is a raw pointer, an owned arm a handle: `?:` needs one type.
        for (auto [arm, text, other] : {std::tuple{&node.children[1], &true_expr, &node.children[2]},
                                        std::tuple{&node.children[2], &false_expr, &node.children[1]}}) {
            if (arm->annotations.narrowed_from.has_value()) continue;  // already a handle (emit_expr_inner)
            if (is_borrowed_name(*arm) && !is_borrowed_name(*other)) *text = "NatPy::rt::natpy_borrow_to_owned(" + *text + ")";
        }
        if (true_expr != "nullptr") true_expr = joined(node.children[1], std::move(true_expr));
        if (false_expr != "nullptr") false_expr = joined(node.children[2], std::move(false_expr));
        if (node.type.has_value() && node.type->nullable) {
            // Both branches are built as the nullable storage: `?:` finds no common type for a `Ref<T>` and a
            // `nullptr`, nor for a value and `std::nullopt`. A `None` branch is the storage's own empty value.
            const std::string cpp_type = cpp_storage_type(*node.type, own_.dotted_name, &ctx_);
            const std::string none = is_optional_storage(*node.type) ? "std::nullopt" : cpp_type + "()";
            for (auto [arm, text] : {std::pair{&node.children[1], &true_expr}, std::pair{&node.children[2], &false_expr}}) {
                const bool runs = *text != "nullptr" && arm->type.has_value() && arm->type->is_none_marker;
                *text = *text == "nullptr" ? none
                        : runs             ? after_running(*text, cpp_type + "()")
                                           : cpp_type + "(" + *text + ")";
            }
        }
        return "(" + test + " ? " + true_expr + " : " + false_expr + ")";
    }

    // Runtime helper for a conversion flag (`!r`/`!s`/`!a`/none) plus spec (strings.md §8).
    static std::string format_helper_for_conversion(char conversion) {
        switch (conversion) {
            case 'r': return "NatPy::rt::natpy_format_repr_utf8";
            case 's': return "NatPy::rt::natpy_format_str_utf8";
            case 'a': return "NatPy::rt::natpy_format_ascii_utf8";
            default: return "NatPy::rt::natpy_format_utf8";
        }
    }

    // CPython's FormattedValue.conversion is the flag's character code, -1 for none.
    static char formatted_value_conversion(const AstNode& part) {
        const AstValue* conv = part.get("conversion");
        if (conv == nullptr || !conv->is_int() || conv->as_int() < 0) return 0;
        return static_cast<char>(conv->as_int());
    }

    static std::string string_view_literal(const std::string& text) {
        if (text.find('\0') == std::string::npos) return render_string_literal(text);
        return "std::string_view(" + render_string_literal(text) + ", " + std::to_string(text.size()) + ")";
    }

    // `parts` (literal text, or C++ convertible to std::string_view) concatenated into one std::string. The pieces form
    // a braced list, so they evaluate left to right as in Python, and a literal with an embedded NUL carries its length.
    std::string concat_string_parts(const std::vector<std::pair<bool, std::string>>& parts) {
        if (!all_literal(parts)) return "NatPy::rt::natpy_str_concat(" + string_parts_list(parts) + ")";
        std::string literal;
        for (const auto& [is_literal, text] : parts) literal += text;
        return "std::string(" + string_view_literal(literal) + ")";
    }
    static bool all_literal(const std::vector<std::pair<bool, std::string>>& parts) {
        return std::all_of(parts.begin(), parts.end(), [](const auto& part) { return part.first; });
    }

    // The pieces as the elements of a `std::initializer_list<std::string_view>`.
    std::string string_parts_list(const std::vector<std::pair<bool, std::string>>& parts) {
        std::string out = "{";
        bool first = true;
        for (const auto& [is_literal, text] : parts) {
            if (is_literal && text.empty()) continue;
            out += (first ? "" : ", ") + (is_literal ? string_view_literal(text) : text);
            first = false;
        }
        return out + "}";
    }

    // A format_spec JoinedStr as a C++ expression; nested fields consume children from child_idx.
    std::string joined_str_spec_expr(const AstNode& spec, const TypedNode& node, size_t& child_idx) {
        std::vector<std::pair<bool, std::string>> parts;
        for (const AstValue& v : spec.list("values")) {
            if (!v.is_node()) continue;
            const AstNode& part = v.as_node();
            if (part.kind() == "Constant") {
                const AstValue* val = part.get("value");
                if (val != nullptr && val->is_string()) parts.emplace_back(true, val->as_string());
            } else if (part.kind() == "FormattedValue") {
                parts.emplace_back(false, formatted_value_expr(part, node, child_idx));
            }
        }
        if (std::all_of(parts.begin(), parts.end(), [](const auto& p) { return p.first; })) {
            std::string text;
            for (const auto& p : parts) text += p.second;
            return string_view_literal(text);
        }
        return concat_string_parts(parts);
    }

    // `{value!conv:spec}` as a `std::string`-valued C++ expression.
    std::string formatted_value_expr(const AstNode& part, const TypedNode& node, size_t& child_idx) {
        if (child_idx >= node.children.size()) return "std::string()";
        const TypedNode& value_node = node.children[child_idx++];
        std::string value = emit_expr(value_node);
        const char conversion = formatted_value_conversion(part);
        if (conversion == 'r' || conversion == 'a') value = with_enum_repr(value_node, value);
        std::string spec = "\"\"";
        if (const AstNode* spec_ast = part.child("format_spec")) spec = joined_str_spec_expr(*spec_ast, node, child_idx);
        return format_helper_for_conversion(conversion) + "(" + value + ", " + spec + ")";
    }

    // An f-string (modules.md §7) is its pieces concatenated: each field through the runtime's `format()` helpers,
    // never `std::format`, whose machinery would otherwise be instantiated in every TU holding one (generic stdlib
    // bodies put f-strings in nearly every TU).
    std::string emit_joined_str(const TypedNode& node) {
        const auto parts = node.ast != nullptr ? joined_str_parts(node) : std::vector<std::pair<bool, std::string>>{};
        // Straight into the new string, without a `std::string` between.
        if (!all_literal(parts)) return "NatPy::rt::natpy_concat(" + string_parts_list(parts) + ")";
        const std::string text = node.ast != nullptr ? concat_string_parts(parts) : "std::string()";
        return "NatPy::rt::natpy_make_ref<" + render_imported_name("builtins", "str") + ">(" + text + ")";
    }

    // The f-string's pieces, in order: a literal's text, or a field's as a C++ expression.
    std::vector<std::pair<bool, std::string>> joined_str_parts(const TypedNode& node) {
        // A `str` field is read through a view of its own bytes, unless a later field may release it: a method's
        // result is held to the end of the expression.
        std::set<std::string> rebound;
        for (const TypedNode& c : node.children) add_walrus_targets(c, rebound);
        std::vector<EvalFacts> facts;
        for (const TypedNode& c : node.children) facts.push_back(evaluation_order().facts(c, rebound));
        const bool views = !order_shows(facts);
        std::vector<std::pair<bool, std::string>> parts;
        size_t child_idx = 0;
        for (const AstValue& v : node.ast->list("values")) {
            if (!v.is_node()) continue;
            const AstNode& part = v.as_node();
            if (part.kind() == "Constant") {
                const AstValue* val = part.get("value");
                if (val != nullptr && val->is_string()) parts.emplace_back(true, val->as_string());
                continue;
            }
            if (part.kind() != "FormattedValue") continue;
            if (child_idx >= node.children.size()) continue;
            const TypedNode& arg_node = node.children[child_idx];
            bool plain = part.child("format_spec") == nullptr && formatted_value_conversion(part) == 0;
            bool arg_is_str = arg_node.type.has_value() && !arg_node.type->nullable &&
                              is_builtins_module(arg_node.type->id.module) && arg_node.type->id.name == "str";
            if (plain && arg_is_str) {
                const std::string text = emit_expr(arg_node) + "->bytes()";
                const AstNode* func = arg_node.ast != nullptr ? arg_node.ast->child("func") : nullptr;
                const bool fresh = arg_node.kind == TypedNodeKind::Call && func != nullptr && func->kind() == "Attribute";
                parts.emplace_back(false, views || fresh ? text : "std::string(" + text + ")");
                ++child_idx;
            } else if (plain && arg_is_native_int(arg_node.type)) {
                parts.emplace_back(false, "std::to_string(" + emit_expr(arg_node) + ")");
                ++child_idx;
            } else {
                parts.emplace_back(false, formatted_value_expr(part, node, child_idx));
            }
        }
        return parts;
    }

    // Raw int64_t: its decimal `std::to_string` is Python's str().
    static bool arg_is_native_int(const std::optional<ResolvedType>& type) {
        if (!type.has_value()) return false;
        if (type->category != TypeCategory::Value) return false;
        if (type->nullable || type->is_type_param || type->is_generator || type->is_none_marker) return false;
        if (!type->id.module.empty() || !type->id.args.empty()) return false;
        return type->id.name == "int";
    }

    // StrFormatPlan::arg_names of the StrFormat being emitted -> their C++ text.
    std::map<std::string, std::string> str_format_arg_text_;

    std::string str_format_pieces_expr(const std::vector<StrFormatPiece>& pieces, const TypedNode& node) {
        std::vector<std::pair<bool, std::string>> parts;
        for (const StrFormatPiece& piece : pieces) {
            if (!piece.field) {
                parts.emplace_back(true, piece.literal);
                continue;
            }
            const StrFormatField& f = *piece.field;
            std::string value = emit_expr(node.children[f.value_child]);
            if (f.conversion == 'r' || f.conversion == 'a') value = with_enum_repr(node.children[f.value_child], value);
            std::string spec = f.spec.empty() ? "\"\"" : str_format_pieces_expr(f.spec, node);
            parts.emplace_back(false, format_helper_for_conversion(f.conversion) + "(" + value + ", " + spec + ")");
        }
        return concat_string_parts(parts);
    }

    // StrFormat (strings.md §8): side-effect-free args are read in place; otherwise all are
    // bound once, in order, inside an immediately-invoked lambda.
    std::string emit_str_format(const TypedNode& node) {
        const StrFormatPlan& plan = *node.annotations.str_format;
        std::string str_type = render_imported_name("builtins", "str");
        std::map<std::string, std::string> saved = str_format_arg_text_;
        bool inline_args = true;
        for (size_t i = 0; i < plan.arg_count; ++i) {
            const TypedNode& a = node.children[i];
            const TypedNode& leaf = a.kind == TypedNodeKind::UnaryOp && a.children.size() == 1 ? a.children[0] : a;
            bool trivial = (leaf.kind == TypedNodeKind::Name || leaf.kind == TypedNodeKind::Constant) &&
                           !a.annotations.gives_up() &&
                           !a.annotations.conversions.boxes();
            if (!trivial) inline_args = false;
        }
        const std::set<std::string> rebound = walrus_targets_of(node.children);
        for (size_t i = 0; i < plan.arg_count; ++i) {
            std::string text = emit_expr(node.children[i]);
            if (inline_args) {
                str_format_arg_text_[plan.arg_names[i]] = text;
            } else {
                const std::string local = fresh_temp_name("__arg");
                own_prelude_->add(hoist_decl_among(node.children[i], rebound) + local + " = " + text + ";",
                                  !released_quietly(node.children[i].type));
                str_format_arg_text_[plan.arg_names[i]] = local;
            }
        }
        std::string body = "NatPy::rt::natpy_make_ref<" + str_type + ">(" + str_format_pieces_expr(plan.pieces, node) + ")";
        str_format_arg_text_ = std::move(saved);
        return body;
    }
};

std::string emit_source(const TypedModule& typed, const ResolvedInterface& own_interface, const ModuleOutline& outline,
                         const std::map<std::string, ResolvedInterface>& all_interfaces,
                         bool emit_line_directives, const std::string& type_descriptor_definitions,
                         bool forward_decl_imports) {
    SourceEmitter emitter(typed, own_interface, outline, all_interfaces, emit_line_directives,
                          type_descriptor_definitions, forward_decl_imports);
    return emitter.render();
}

std::optional<std::string> render_typed_default_value(const TypedModule& typed, const ResolvedInterface& own_interface,
                                                      const ModuleOutline& outline,
                                                      const std::map<std::string, ResolvedInterface>& all_interfaces,
                                                      const AstNode& default_ast, const ResolvedType& target,
                                                      const std::set<std::string>& active_type_params,
                                                      const std::map<std::string, natpy::sema::EnumKind>& enum_bounds) {
    auto it = typed.default_values.find(&default_ast);
    if (it == typed.default_values.end()) return std::nullopt;
    // Every type spelled fully qualified (no import alias table), so the text is valid in a header or the .cpp.
    SourceEmitter emitter(typed, own_interface, outline, all_interfaces, /*emit_line_directives=*/false);
    emitter.set_type_param_scope(active_type_params, enum_bounds);
    return emitter.render_default_value(it->second, target);
}

std::string render_header_inline_definition(const TypedModule& typed, const ResolvedInterface& own_interface,
                                            const ModuleOutline& outline,
                                            const std::map<std::string, ResolvedInterface>& all_interfaces,
                                            const std::string& qname, bool emit_line_directives) {
    auto body_it = typed.functions.find(qname);
    if (body_it == typed.functions.end()) return "";
    // Rendered as in render_generic_definition: no import alias table exists in a header, so every type is spelled
    // fully qualified.
    SourceEmitter emitter(typed, own_interface, outline, all_interfaces, emit_line_directives);
    emitter.set_registry_site(own_interface.dotted_name + ":" + qname);
    emitter.set_body_in_header();
    std::ostringstream out;
    auto [method_qname, overload_index] = split_overload_body_key(qname);
    // One signature of an overloaded function: the entry of its `overloads` the body key names.
    auto signature = [&](const ResolvedFunction& rf) -> const ResolvedFunction* {
        if (!overload_index.has_value()) return &rf;
        return *overload_index < rf.overloads.size() ? &rf.overloads[*overload_index] : nullptr;
    };
    const size_t dot = method_qname.find('.');
    if (dot == std::string::npos) {
        auto fit = own_interface.functions.find(method_qname);
        if (fit == own_interface.functions.end()) return "";
        const ResolvedFunction* rf = signature(fit->second);
        if (rf == nullptr) return "";
        emitter.emit_free_function(out, *rf, body_it->second);
        check_noexcept_definition(own_interface.dotted_name, qname, rf, out.str());
        return out.str();
    }
    auto cit = own_interface.classes.find(method_qname.substr(0, dot));
    if (cit == own_interface.classes.end()) return "";
    const ClassInterface& ci = cit->second;
    const ResolvedFunction* rf = nullptr;
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == method_qname.substr(dot + 1)) {
            rf = signature(m);
            break;
        }
    }
    if (rf == nullptr) return "";
    emitter.emit_method(out, ci, *rf, body_it->second);
    check_noexcept_definition(own_interface.dotted_name, qname, rf, out.str());
    return out.str();
}

std::string render_generic_definition(const TypedModule& typed, const ResolvedInterface& own_interface,
                                       const ModuleOutline& outline,
                                       const std::map<std::string, ResolvedInterface>& all_interfaces,
                                       const std::string& qname, bool add_override, bool emit_line_directives,
                                       GenericSplice splice) {
    auto body_it = typed.functions.find(qname);
    if (body_it == typed.functions.end()) return "";

    // Header-spliced definition: no `using` alias block exists in the header, so this must render every type
    // fully-qualified -- achieved for free since populate_import_aliases() (called only by render(), the ordinary
    // .cpp path below) is never called here, leaving ctx_.import_aliases null. `&ctx_` must still be passed to type
    // rendering (not nullptr) so `@value_type` classification (find_class_interface) still works in this path --
    // an all-or-nothing nullptr here used to also blind that lookup, mis-rendering a value-type class nested in a
    // container as `Ref<...>` (see type_mapping.cpp's guess_category_of).
    SourceEmitter emitter(typed, own_interface, outline, all_interfaces, emit_line_directives);
    emitter.set_registry_site(own_interface.dotted_name + ":" + qname);
    std::ostringstream out;

    size_t dot = qname.find('.');
    if (dot == std::string::npos) {
        auto fit = own_interface.functions.find(qname);
        if (fit == own_interface.functions.end()) return "";
        emitter.set_active_type_params(type_param_names(fit->second.type_params));
        emitter.set_active_type_param_enum_bounds(fit->second.type_params);
        // Unlike a generic class's constructor/methods (see emit_constructor/
        // emit_method's own with_defaults wiring just below), a generic free
        // function DOES get a separate forward declaration carrying its
        // defaults (emit_header.cpp's own forward-declare loop, "carries the
        // default template argument... the definition below must not repeat
        // it") -- so this stays `with_defaults=false` (the parameter's
        // default), matching that comment's own contract.
        emitter.emit_free_function(out, fit->second, body_it->second);
        check_noexcept_definition(own_interface.dotted_name, qname, &fit->second, out.str());
        return out.str();
    }

    auto [method_qname, overload_index] = split_overload_body_key(qname);
    std::string cls_name = method_qname.substr(0, dot);
    std::string method_name = method_qname.substr(dot + 1);
    auto cit = own_interface.classes.find(cls_name);
    if (cit == own_interface.classes.end()) return "";
    const ClassInterface& ci = cit->second;
    // Activate class-level params first, then merge in method-level params.
    std::vector<std::string> combined_tp_names = type_param_names(ci.type_params);
    const ResolvedFunction* rf = nullptr;
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == method_name) { rf = &m; break; }
    }
    if (rf != nullptr && overload_index.has_value()) {
        rf = *overload_index < rf->overloads.size() ? &rf->overloads[*overload_index] : nullptr;
    }
    if (rf != nullptr) {
        for (const auto& tp : type_param_names(rf->type_params)) {
            combined_tp_names.push_back(tp);
        }
    }
    emitter.set_active_type_params(combined_tp_names);
    emitter.set_active_type_param_enum_bounds(ci.type_params);
    if (rf != nullptr) emitter.set_active_type_param_enum_bounds(rf->type_params);
    emitter.set_enclosing_class_is_generic(!ci.type_params.empty());
    if (method_name == "__init__" && ci.is_value_type) {
        if (rf != nullptr) emitter.emit_constructor(out, ci, *rf, body_it->second, /*qualify=*/false, /*body_indent=*/2);
        check_noexcept_definition(own_interface.dotted_name, qname, rf, out.str());
        return out.str();
    }
    if (method_name == "__del__" && ci.is_value_type) {
        // Same in-class-body splice as __init__ just above (generics.md §4: a template's members can't be split
        // across .h/.cpp).
        emitter.emit_destructor(out, ci, body_it->second, /*qualify=*/false, /*body_indent=*/2);
        return out.str();
    }
    // rf was already found above when building combined_tp_names.
    if (rf == nullptr) return "";
    if (splice == GenericSplice::Declaration) {
        emitter.emit_method(out, ci, *rf, body_it->second, /*qualify=*/false, /*body_indent=*/2, add_override,
                            /*declaration_only=*/true);
        return out.str();
    }
    bool out_of_class = splice == GenericSplice::OutOfClass;
    emitter.emit_method(out, ci, *rf, body_it->second, /*qualify=*/out_of_class, /*body_indent=*/out_of_class ? 1 : 2,
                        add_override);
    check_noexcept_definition(own_interface.dotted_name, qname, rf, out.str());
    return out.str();
}

}  // namespace natpy::codegen
