#include "types.h"

#include <functional>
#include <map>
#include <set>

namespace natpy::sema {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::frontend::ClassDecl;
using natpy::frontend::ImportDecl;
using natpy::frontend::ImportKind;
using natpy::frontend::is_none_literal;
using natpy::frontend::ModuleOutline;
using natpy::frontend::TypeExpr;

namespace {

std::string get_id(const AstNode& node) { return node.string_field("id").value_or(""); }

// is_none_literal is shared (frontend/ast.h) -- see tests/errors/
// err_default_ref_none.py and the BinOp union case below for why a bare
// `None` literal always parses as Constant(value=None), never Name("None").

// A bare Name, or the trailing segment of a dotted Attribute path -- used to
// pull a plausible class name out of a base-class type expression without
// needing full module resolution (own-module base lookups and the "ABC"
// marker both only need this).
std::optional<std::string> simple_name_of(TypeExpr expr) {
    if (expr == nullptr) return std::nullopt;
    if (expr->kind() == "Name") return get_id(*expr);
    if (expr->kind() == "Attribute") return expr->string_field("attr");
    return std::nullopt;
}

// Reconstructs the dotted prefix + leaf attribute name of an Attribute chain
// (`core_math.Token` -> ("core_math", "Token"); `pkg.mod.Token` ->
// ("pkg.mod", "Token")). Returns nullopt for any shape deeper than a chain
// of Name/Attribute nodes (e.g. a subscripted or called base expression).
std::optional<std::pair<std::string, std::string>> dotted_prefix_and_leaf(const AstNode& node) {
    if (node.kind() != "Attribute") return std::nullopt;
    std::string leaf = node.string_field("attr").value_or("");
    const AstNode* value = node.child("value");
    if (value == nullptr) return std::nullopt;
    if (value->kind() == "Name") {
        return std::make_pair(get_id(*value), leaf);
    }
    if (value->kind() == "Attribute") {
        std::optional<std::pair<std::string, std::string>> inner = dotted_prefix_and_leaf(*value);
        if (!inner.has_value()) return std::nullopt;
        return std::make_pair(inner->first + "." + inner->second, leaf);
    }
    return std::nullopt;
}

}  // namespace

// ---- canonical rendering / ordering -------------------------------------

namespace {
// Appends canonical_type_id's rendering of `id` into `out` in place, rather
// than each recursive call allocating (and then concatenating) its own
// std::string -- this is on the hot path of every MRO walk's visited-set key
// and every fingerprint computation, so avoiding the per-node ostringstream/
// std::string churn matters.
void append_canonical_type_id(const TypeId& id, std::string& out) {
    out += id.module;
    out += ':';
    out += id.name;
    if (id.nullable) out += '?';
    if (!id.args.empty()) {
        out += '[';
        for (size_t i = 0; i < id.args.size(); ++i) {
            if (i > 0) out += ',';
            append_canonical_type_id(id.args[i], out);
        }
        out += ']';
    }
}
}  // namespace

std::string canonical_type_id(const TypeId& id) {
    std::string out;
    append_canonical_type_id(id, out);
    return out;
}

std::optional<std::string> constrained_type_arg_violation(const std::string& owner_name, const std::string& param_name,
                                                          const TypeId& arg, const std::vector<TypeId>& constraints) {
    if (constraints.empty() || arg.is_type_param) return std::nullopt;
    std::string allowed;
    for (const TypeId& c : constraints) {
        if (c == arg) return std::nullopt;
        if (!allowed.empty()) allowed += ", ";
        allowed += c.name;
    }
    return "type argument '" + arg.name + "' is not a member of the constraint set of type parameter '" +
           param_name + "' of '" + owner_name + "' -- must be one of (" + allowed + ")";
}

bool TypeId::operator<(const TypeId& other) const {
    // Lexicographic comparison over the same fields canonical_type_id would
    // render (module, name, nullable, args), field by field, without ever
    // materializing a canonical string -- this runs on every TypeId ordered-
    // container operation, so avoiding the recursive ostringstream render
    // canonical_type_id does matters. Order of fields doesn't need to match
    // canonical_type_id's textual rendering, only needs to be a strict weak
    // order consistent with TypeId::operator==.
    if (module != other.module) return module < other.module;
    if (name != other.name) return name < other.name;
    if (nullable != other.nullable) return !nullable && other.nullable;
    return args < other.args;
}

std::string canonical_resolved_type(const ResolvedType& type) {
    std::string out;
    append_canonical_type_id(type.id, out);
    out += ":cat=";
    out += std::to_string(static_cast<int>(type.category));
    out += ":null=";
    out += (type.nullable ? '1' : '0');
    return out;
}

bool is_builtin_primitive_name(const std::string& name) { return name == "int" || name == "float" || name == "bool"; }

bool is_builtin_exception_name(const std::string& name) {
    static const std::set<std::string> kBuiltinExceptions = {
        "Exception", "LookupError", "KeyError", "TypeError", "IndexError", "ValueError", "AssertionError",
        "NullPointerException",
    };
    return kBuiltinExceptions.count(name) != 0;
}

bool is_descriptorless_builtin_class(const ResolvedType& t) {
    if (t.is_none_marker) return true;
    if (!t.id.args.empty() || !(t.id.module.empty() || t.id.module == "builtins")) return false;
    const std::string& n = t.id.name;
    return n == "int" || n == "float" || n == "bool" || n == "object" || (t.id.module.empty() && is_builtin_exception_name(n));
}

std::string builtin_exception_base_name(const std::string& name) {
    if (name == "Exception") return "";
    if (name == "KeyError" || name == "IndexError") return "LookupError";
    return name == "NullPointerException" ? "ValueError" : "Exception";
}

// `Enum`/`IntEnum`/`StrEnum` (from `enum`) are recognized by bare, module-
// empty spelling exactly like the builtin exceptions above -- unlike
// `ABC`/`Generic`/`Protocol` (classify_class_by_name's marker-ignore list),
// they have real codegen consequences (value-vs-reference.md §7), so they
// are never treated as a no-op marker.
bool is_enum_base_name(const std::string& name) { return name == "Enum" || name == "IntEnum" || name == "StrEnum"; }

bool is_enum_base_marker(const TypeId& id) { return id.module.empty() && is_enum_base_name(id.name); }

std::optional<EnumKind> enum_bound_of(const ResolvedTypeParam& tp) {
    if (!tp.bound.has_value() || !is_enum_base_marker(tp.bound->id)) return std::nullopt;
    if (tp.bound->id.name == "IntEnum") return EnumKind::IntEnum;
    if (tp.bound->id.name == "StrEnum") return EnumKind::StrEnum;
    return EnumKind::Plain;
}

bool enum_kind_satisfies(EnumKind bound, EnumKind arg) {
    // Exact match only. A plain `Enum` bound cannot admit an `IntEnum`/
    // `StrEnum` the way CPython's subclass relation would: those two erase to
    // `int`/`str` (value-vs-reference.md §7) and keep no runtime identity, so
    // the very members a plain-`Enum`-bounded body relies on -- `.name` above
    // all -- do not exist on the erased value. A bare `IntEnum`/`StrEnum`
    // annotation is the way to be polymorphic over those, and it needs no
    // bound at all: it simply IS an `int`/`str` slot.
    return arg != EnumKind::None && bound == arg;
}

// Only a *plain* `Enum` is restricted: `IntEnum`/`StrEnum` erase to their
// underlying primitive (value-vs-reference.md §7), so a bare one is an
// ordinary `int`/`str` slot and is legal in every type position. A plain
// `Enum` has no such lowering -- it still desugars to an implicit bounded
// type parameter, which only a parameter position can carry.
bool mentions_plain_enum_marker(const TypeId& id) {
    if (id.module.empty() && id.name == "Enum") return true;
    for (const TypeId& a : id.args) {
        if (mentions_plain_enum_marker(a)) return true;
    }
    return false;
}

std::optional<std::string> enum_base_marker_misuse(const ResolvedType& t, const std::string& where) {
    if (!mentions_plain_enum_marker(t.id)) return std::nullopt;
    return "a bare 'Enum' is only allowed as a whole parameter annotation, where it desugars to an implicit "
           "enum-kind-bounded type parameter (value-vs-reference.md §7); a " +
           where +
           " needs a concrete enum class -- write the enum's own name (an 'IntEnum'/'StrEnum' has no such "
           "restriction: both erase to their underlying int/str)";
}

// `Flag`/`IntFlag` are recognized only so validate.cpp can reject them with
// a clear diagnostic ("won't implement", value-vs-reference.md §7 point 3) --
// they never contribute a real category.
bool is_rejected_enum_base_name(const std::string& name) { return name == "Flag" || name == "IntFlag"; }

std::string unsupported_tuple_class_hint(const std::string& name) {
    if (name != "NamedTuple" && name != "namedtuple") return {};
    return "; '" + name + "' is not supported (a named tuple is a tuple that is also a class, which has no static "
           "type here) -- write a frozen '@dataclass' and read fields by attribute, or a plain 'tuple[...]' "
           "when it is only unpacked (tuple.md §7)";
}

bool mentions_type_param(const TypeId& id) {
    return id.is_type_param || std::any_of(id.args.begin(), id.args.end(), [](const TypeId& a) { return mentions_type_param(a); });
}

TypeArgs bind_type_args(const std::vector<ResolvedTypeParam>& params, const std::vector<TypeId>& args) {
    TypeArgs bound;
    for (size_t i = 0; i < params.size() && i < args.size(); ++i) bound[params[i].name] = args[i];
    return bound;
}

TypeId substitute_type_params(const TypeId& id, const TypeArgs& args) {
    if (id.is_type_param) {
        auto it = args.find(id.name);
        return it != args.end() ? bound_type_param(id, it->second) : id;
    }
    TypeId out = id;
    for (TypeId& a : out.args) a = substitute_type_params(a, args);
    return out;
}

TypeId substitute_type_params(const TypeId& id, const std::vector<ResolvedTypeParam>& params, const std::vector<TypeId>& args) {
    return substitute_type_params(id, bind_type_args(params, args));
}

ResolvedType substitute_type_params(const ResolvedType& t, const TypeArgs& args, const TypeOfId& type_of) {
    if (!t.is_type_param) {
        ResolvedType out = t;
        out.id = substitute_type_params(t.id, args);
        return out;
    }
    auto it = args.find(t.id.name);
    if (it == args.end()) return t;
    ResolvedType out = type_of(it->second);
    out.set_nullable(out.nullable || t.nullable);
    out.is_generator = out.is_generator || t.is_generator;
    return out;
}

ResolvedType substitute_type_params(const ResolvedType& t, const std::vector<ResolvedTypeParam>& params,
                                    const std::vector<TypeId>& args, const TypeOfId& type_of) {
    return substitute_type_params(t, bind_type_args(params, args), type_of);
}

// ---- cython.* native type tables (docs/01-type-system/primitives.md) ----

namespace {

const std::set<std::string> kVirtualModules = {
    "cython", "cython.libcpp", "cython.libc.stdint",
};

const std::map<std::pair<std::string, std::string>, NativeTypeInfo> kNativeTypes = {
    // cython primitives
    {{"cython", "short"},     {"short", TypeCategory::Value, true, true, false, false}},
    {{"cython", "int"},       {"int", TypeCategory::Value, true, true, false, false}},
    {{"cython", "float"},     {"float", TypeCategory::Value, true, false, true, false}},
    {{"cython", "double"},    {"double", TypeCategory::Value, true, false, true, false}},
    {{"cython", "bint"},      {"bool", TypeCategory::Value, true, false, false, true}},
    {{"cython", "long"},      {"long", TypeCategory::Value, true, true, false, false}},
    {{"cython", "longlong"},  {"long long", TypeCategory::Value, true, true, false, false}},
    {{"cython", "ulong"},     {"unsigned long", TypeCategory::Value, true, false, false, false}},
    {{"cython", "ulonglong"}, {"unsigned long long", TypeCategory::Value, false, false, false, false}},
    {{"cython", "char"},      {"char", TypeCategory::Value, true, true, false, false}},
    {{"cython", "void"},      {"void", TypeCategory::Value, false, false, false, false}},
    {{"cython", "size_t"},    {"size_t", TypeCategory::Value, false, true, false, false}},
    {{"cython", "pointer"},   {"void*", TypeCategory::Value, false, false, false, false, /*is_pointer=*/true}},
    // cython.libcpp containers and iterators
    {{"cython.libcpp", "vector"},                {"std::vector", TypeCategory::Value, false, false, false, false, false, true}},
    {{"cython.libcpp", "vector_iterator"},       {"std::vector::iterator", TypeCategory::Value, false, false, false, false, false, false, true}},
    {{"cython.libcpp", "unordered_map"},         {"std::unordered_map", TypeCategory::Value, false, false, false, false, false, true}},
    {{"cython.libcpp", "unordered_map_iterator"},{"std::unordered_map::iterator", TypeCategory::Value, false, false, false, false, false, false, true}},
    {{"cython.libcpp", "unordered_set"},         {"std::unordered_set", TypeCategory::Value, false, false, false, false, false, true}},
    {{"cython.libcpp", "unordered_set_iterator"},{"std::unordered_set::iterator", TypeCategory::Value, false, false, false, false, false, false, true}},
    // cython.libc.stdint types
    {{"cython.libc.stdint", "int8_t"},   {"int8_t", TypeCategory::Value, true, true, false, false}},
    {{"cython.libc.stdint", "int16_t"},  {"int16_t", TypeCategory::Value, true, true, false, false}},
    {{"cython.libc.stdint", "int32_t"},  {"int32_t", TypeCategory::Value, true, true, false, false}},
    {{"cython.libc.stdint", "int64_t"},  {"int64_t", TypeCategory::Value, true, true, false, false}},
    {{"cython.libc.stdint", "uint8_t"},  {"uint8_t", TypeCategory::Value, true, true, false, false}},
    {{"cython.libc.stdint", "uint16_t"}, {"uint16_t", TypeCategory::Value, true, true, false, false}},
    {{"cython.libc.stdint", "uint32_t"}, {"uint32_t", TypeCategory::Value, true, true, false, false}},
    {{"cython.libc.stdint", "uint64_t"}, {"uint64_t", TypeCategory::Value, true, true, false, false}},
};

const std::map<std::string, NativeTypeInfo> kNativeFunctions = {
    {"cast",    {"static_cast", TypeCategory::Value, false, false, false, false, false, false, false, true}},
    {"sizeof",  {"sizeof", TypeCategory::Value, false, false, false, false, false, false, false, true}},
    {"likely",  {"__builtin_expect", TypeCategory::Value, false, false, false, false, false, false, false, true}},
    {"unlikely",{"__builtin_expect", TypeCategory::Value, false, false, false, false, false, false, false, true}},
    {"address", {"&", TypeCategory::Value, false, false, false, false, false, false, false, true}},
    {"offsetof", {"offsetof", TypeCategory::Value, false, false, false, false, false, false, false, true}},
};

// Virtual modules we recognize: "cython" and any module whose prefix matches.
// "cython.libcpp.vector" is not a virtual module itself but "cython.libcpp" is.
bool is_virtual_module_name(const std::string& module) {
    return kVirtualModules.count(module) != 0;
}

}  // namespace

bool is_virtual_module(const std::string& module) {
    return is_virtual_module_name(module);
}

bool is_stdlib_intrinsic_symbol(const std::string& module, const std::string& name) {
    return (module == "array" && name == "array") || (module == "copy" && name == "deepcopy") ||
           (module == "dataclasses" &&
            (name == "asdict" || name == "astuple" || name == "replace" || name == "is_dataclass"));
}

const NativeTypeInfo* find_native_type(const std::string& module, const std::string& name) {
    auto it = kNativeTypes.find({module, name});
    return it != kNativeTypes.end() ? &it->second : nullptr;
}

bool is_native_cpp_module(const std::string& module) {
    return is_virtual_module_name(module);
}

std::string type_id_display(const TypeId& id, bool with_nullable) {
    // `cython.float` and Python `float` share a bare name.
    std::string out = is_native_cpp_module(id.module) ? id.module + "." + id.name : id.name;
    if (id.module.empty() && id.name == "Callable" && !id.args.empty()) {
        // Spelled as written: `Callable[[A, B], R]`.
        out += "[[";
        for (size_t i = 0; i + 1 < id.args.size(); ++i) {
            if (i != 0) out += ", ";
            out += type_id_display(id.args[i], /*with_nullable=*/true);
        }
        out += "], " + type_id_display(id.args.back(), /*with_nullable=*/true) + "]";
    } else if (!id.args.empty()) {
        out += "[";
        for (size_t i = 0; i < id.args.size(); ++i) {
            if (i != 0) out += ", ";
            out += type_id_display(id.args[i], /*with_nullable=*/true);
        }
        out += "]";
    }
    if (with_nullable && id.nullable) out += " | None";
    return out;
}

bool is_native_cpp(const ResolvedType& type) {
    if (type.is_native_cpp) return true;
    return is_native_cpp_module(type.id.module);
}

bool is_cython_libcpp_iterator_name(const std::string& name) {
    const NativeTypeInfo* info = find_native_type("cython.libcpp", name);
    return info != nullptr && info->is_libcpp_iterator;
}

bool is_cython_native_function_name(const std::string& name) {
    auto it = kNativeFunctions.find(name);
    return it != kNativeFunctions.end();
}

TypeCategory native_cpp_category() { return TypeCategory::Value; }

std::optional<std::string> cpp_libcpp_method_expression(const std::string& libcpp_type,
                                                          const std::string& method_name,
                                                          const std::string& receiver_text,
                                                          const std::vector<std::string>& arg_texts) {
    auto args_joined = [&]() -> std::string {
        std::string s;
        for (size_t i = 0; i < arg_texts.size(); ++i) {
            if (i != 0) s += ", ";
            s += arg_texts[i];
        }
        return s;
    };
    auto call = [&](const std::string& cpp_method) -> std::string {
        return receiver_text + "." + cpp_method + "(" + args_joined() + ")";
    };
    auto subscript_get = [&]() -> std::string {
        if (arg_texts.size() != 1) return "";
        return receiver_text + "[" + arg_texts[0] + "]";
    };
    auto subscript_set = [&]() -> std::string {
        if (arg_texts.size() != 2) return "";
        return receiver_text + "[" + arg_texts[0] + "] = " + arg_texts[1];
    };
    auto add = [&]() -> std::string {
        if (arg_texts.size() != 1) return "";
        return receiver_text + " + " + arg_texts[0];
    };
    auto first_second = [&](const std::string& field) -> std::string {
        return receiver_text + "->" + field;
    };

    if (libcpp_type == "vector") {
        if (method_name == "push_back") return call("push_back");
        if (method_name == "pop_back") return call("pop_back");
        if (method_name == "size") return call("size");
        if (method_name == "capacity") return call("capacity");
        if (method_name == "reserve") return call("reserve");
        if (method_name == "clear") return call("clear");
        if (method_name == "__getitem__") return subscript_get();
        if (method_name == "__setitem__") return subscript_set();
        if (method_name == "begin") return call("begin");
        if (method_name == "end") return call("end");
        if (method_name == "data") return call("data");
    }
    if (libcpp_type == "unordered_map") {
        if (method_name == "insert") {
            // `unordered_map[K, V].insert(self, k: K, v: V) -> None`
            // (primitives.md §3.2) takes the key/value as two separate
            // Python arguments, but `std::unordered_map::insert` takes one
            // `value_type` (a `std::pair<const K, V>`) -- wrap them into a
            // brace-init pair rather than passing two plain arguments
            // (which `call("insert")` would, and no such 2-argument
            // overload exists).
            if (arg_texts.size() == 2) return receiver_text + ".insert({" + arg_texts[0] + ", " + arg_texts[1] + "})";
            return call("insert");
        }
        if (method_name == "erase") return call("erase");
        if (method_name == "find") return call("find");
        if (method_name == "size") return call("size");
        if (method_name == "clear") return call("clear");
        if (method_name == "__getitem__") return subscript_get();
        if (method_name == "__setitem__") return subscript_set();
        if (method_name == "begin") return call("begin");
        if (method_name == "end") return call("end");
    }
    if (libcpp_type == "unordered_set") {
        if (method_name == "insert") return call("insert");
        if (method_name == "erase") return call("erase");
        if (method_name == "size") return call("size");
        if (method_name == "count") return call("count");
        if (method_name == "clear") return call("clear");
        if (method_name == "begin") return call("begin");
        if (method_name == "end") return call("end");
    }
    if (libcpp_type == "vector_iterator" || libcpp_type == "unordered_map_iterator" ||
        libcpp_type == "unordered_set_iterator") {
        if (method_name == "__add__") return add();
        if (method_name == "first") return first_second("first");
        if (method_name == "second") return first_second("second");
    }
    return std::nullopt;
}

ParamPassing ResolvedType::passing() const {
    if (nullable) {
        // `Callable[...]`/`tuple[...]` are special-cased to `std::optional<...>`
        // storage in type_mapping.cpp's `cpp_storage_type` regardless of their
        // tracked TypeCategory (both stay `TypeCategory::Reference`, a
        // classification that predates that std::optional carve-out) --
        // mirror that special-case here too, so a nullable `Callable`/`tuple`
        // parameter's *default value* renders as `std::nullopt` (emit_header.cpp's
        // `render_default_value_expr`) instead of `nullptr` -- which, for a
        // `std::optional<std::function<...>>`, would construct an *engaged*
        // optional wrapping an empty `std::function` (its own nullptr-taking
        // constructor) rather than a disengaged optional, making `key is None`
        // false for an omitted `key=` argument and crashing with
        // `std::bad_function_call` the first time the "narrowed" empty
        // std::function is invoked.
        bool optional_style =
            category == TypeCategory::Value || (id.module.empty() && (id.name == "Callable" || id.name == "tuple"));
        return optional_style ? ParamPassing::OptionalValue : ParamPassing::NullableRef;
    }
    if (category == TypeCategory::Value) {
        return is_builtin_primitive_name(id.name) ? ParamPassing::ByValue : ParamPassing::ConstRef;
    }
    return ParamPassing::Ref;
}

// ---- symbol context -------------------------------------------------------

ModuleSymbolContext build_symbol_context(const ModuleOutline& outline,
                                          std::map<std::string, ExternalModuleView> imported_modules) {
    ModuleSymbolContext ctx;
    ctx.own_outline = &outline;
    ctx.imported_modules = std::move(imported_modules);

    for (const ImportDecl& imp : outline.imports) {
        if (imp.kind == ImportKind::Import) {
            std::string local = imp.module_alias.value_or(imp.module);
            ctx.module_bindings[local] = imp.module;
        } else {
            for (const auto& sym : imp.symbols) {
                std::string local = sym.alias.value_or(sym.name);
                std::string tgt_module = imp.module;
                std::string tgt_name = sym.name;
                // Follow a re-export hop (modules.md §1a): if `imp.module`
                // itself only re-exported this name, resolve straight to the
                // canonical origin so the per-module ExternalModuleView
                // lookups (classes/type_aliases) still hit.
                auto mv = ctx.imported_modules.find(imp.module);
                if (mv != ctx.imported_modules.end()) {
                    auto rx = mv->second.reexports.find(sym.name);
                    if (rx != mv->second.reexports.end()) {
                        tgt_module = rx->second.first;
                        tgt_name = rx->second.second;
                    }
                }
                ctx.from_import_aliases[local] = std::make_pair(tgt_module, tgt_name);
            }
        }
    }

    // Virtual module imports (cython.*, cython.libc.stdint, etc.) are
    // skipped by outline.cpp's is_recognized_external_module, so no ImportDecl
    // is created above.  Scan the raw AST to find them and inject the
    // bindings so the type resolver can later look up e.g. `uint8_t` imported
    // via `from cython.libc.stdint import uint8_t`, or `cy.double` after
    // `import cython as cy`.
    for (const AstValue& stmt_val : outline.ast.list("body")) {
        if (!stmt_val.is_node()) continue;
        const AstNode& stmt = stmt_val.as_node();
        if (stmt.kind() == "Import") {
            for (const AstValue& alias_val : stmt.list("names")) {
                if (!alias_val.is_node()) continue;
                const AstNode& alias_node = alias_val.as_node();
                std::string mod = alias_node.string_field("name").value_or("");
                if (!is_virtual_module_name(mod)) continue;
                ctx.module_bindings[alias_node.string_field("asname").value_or(mod)] = mod;
            }
            continue;
        }
        if (stmt.kind() != "ImportFrom") continue;
        std::string mod = stmt.string_field("module").value_or("");
        if (!is_virtual_module_name(mod)) continue;
        for (const AstValue& alias_val : stmt.list("names")) {
            if (!alias_val.is_node()) continue;
            const AstNode& alias_node = alias_val.as_node();
            std::string sym_name = alias_node.string_field("name").value_or("");
            if (sym_name.empty()) continue;
            std::string local = alias_node.string_field("asname").value_or(sym_name);
            ctx.from_import_aliases[local] = std::make_pair(mod, sym_name);
        }
    }
    return ctx;
}

// ---- TypeResolver -----------------------------------------------------

TypeResolver::TypeResolver(ModuleSymbolContext ctx) : ctx_(std::move(ctx)) {
    if (ctx_.own_outline == nullptr) return;
    for (const ClassDecl& cls : ctx_.own_outline->classes) {
        own_classes_by_name_[cls.name] = &cls;
    }
    for (const frontend::TypeAliasInfo& alias : ctx_.own_outline->type_aliases) {
        own_type_aliases_by_name_[alias.name] = &alias;
    }
    for (const AstValue& v : ctx_.own_outline->ast.list("body")) {
        if (!v.is_node()) continue;
        const AstNode& stmt = v.as_node();
        if (stmt.kind() != "TypeAlias") continue;
        const AstNode* name_node = stmt.child("name");
        if (name_node == nullptr || name_node->kind() != "Name") continue;
        own_type_alias_ast_by_name_[get_id(*name_node)] = &stmt;
    }
}

const ClassDecl* TypeResolver::find_own_class(const std::string& name) const {
    auto it = own_classes_by_name_.find(name);
    return it != own_classes_by_name_.end() ? it->second : nullptr;
}

std::optional<TypeCategory> TypeResolver::classify_class_by_name(const std::string& name) {
    // `Generic` / `Protocol` (from `class Box(Generic[T]):` /
    // `class P(Protocol):`) are compile-time-only markers -- a class using
    // one as a base gets no base from it. `ABC` is NOT here: it is a real
    // (empty) class in `abc.py` now, resolved through the ordinary import
    // path below.
    if (name == "Generic" || name == "Protocol") return std::nullopt;

    auto cached = class_category_cache_.find(name);
    if (cached != class_category_cache_.end()) return cached->second;

    const ClassDecl* own = find_own_class(name);
    if (own != nullptr) {
        if (classifying_.count(name) != 0) {
            // A base cycle (shouldn't happen for valid Python, but never
            // hang) -- report as Reference, the most conservative default.
            return TypeCategory::Reference;
        }
        classifying_.insert(name);

        bool has_enum_base = false;
        bool has_str_enum_base = false;
        for (TypeExpr base : own->bases) {
            std::optional<std::string> base_name = simple_name_of(base);
            if (base_name.has_value() && is_enum_base_name(*base_name)) {
                has_enum_base = true;
                has_str_enum_base = (*base_name == "StrEnum");
                break;
            }
        }

        TypeCategory category;
        if (has_str_enum_base) {
            // A StrEnum erases to `str` at the C++ level
            // (value-vs-reference.md §7), so it must carry `str`'s own
            // category -- everything downstream (passing convention,
            // nullability spelling, boxing) then falls out unchanged.
            // An IntEnum erases to `int` and stays Value, like `int` itself.
            category = TypeCategory::Reference;
        } else if (own->is_value_type || has_enum_base) {
            category = TypeCategory::Value;
        } else {
            bool any_base_is_interface = false;
            for (TypeExpr base : own->bases) {
                std::optional<std::string> base_name = simple_name_of(base);
                if (!base_name.has_value()) continue;
                std::optional<TypeCategory> base_cat = classify_class_by_name(*base_name);
                if (base_cat.has_value() && *base_cat == TypeCategory::Interface) {
                    any_base_is_interface = true;
                }
            }
            // A class is only an interface when it declares no concrete
            // methods of its own. (classes-inheritance.md: an interface is
            // shape-only; a class that adds a real method body to an
            // interface base -- e.g. stdlib `_Property[I, V, S]` overriding
            // `property.__get__` with a concrete wrapper -- is a Reference
            // class that implements the interface.)
            bool has_concrete_method = false;
            for (const natpy::frontend::FunctionSig& m : own->methods) {
                if (!m.is_abstract) {
                    has_concrete_method = true;
                    break;
                }
            }
            if (own->is_interface_shape ||
                (own->fields.empty() && any_base_is_interface && !has_concrete_method)) {
                category = TypeCategory::Interface;
            } else {
                category = TypeCategory::Reference;
            }
        }

        classifying_.erase(name);
        class_category_cache_[name] = category;
        return category;
    }

    auto alias_it = ctx_.from_import_aliases.find(name);
    if (alias_it != ctx_.from_import_aliases.end()) {
        const std::string& module = alias_it->second.first;
        const std::string& symbol = alias_it->second.second;
        auto mod_it = ctx_.imported_modules.find(module);
        if (mod_it != ctx_.imported_modules.end()) {
            auto cls_it = mod_it->second.classes.find(symbol);
            if (cls_it != mod_it->second.classes.end()) {
                class_category_cache_[name] = cls_it->second.category;
                return cls_it->second.category;
            }
        }
    }

    return std::nullopt;
}

bool TypeResolver::is_value_type_class(const std::string& name) {
    std::optional<TypeCategory> cat = classify_class_by_name(name);
    return cat.has_value() && *cat == TypeCategory::Value;
}

void TypeResolver::set_active_type_params(std::vector<std::string> names) {
    active_type_params_ = std::set<std::string>(names.begin(), names.end());
}

void TypeResolver::clear_active_type_params() { active_type_params_.clear(); }

std::vector<std::string> TypeResolver::class_type_params_by_name(const std::string& name) const {
    const ClassDecl* own = find_own_class(name);
    if (own != nullptr) {
        std::vector<std::string> names;
        names.reserve(own->type_params.size());
        for (const auto& tp : own->type_params) names.push_back(tp.name);
        return names;
    }
    auto alias_it = ctx_.from_import_aliases.find(name);
    if (alias_it != ctx_.from_import_aliases.end()) {
        auto mod_it = ctx_.imported_modules.find(alias_it->second.first);
        if (mod_it != ctx_.imported_modules.end()) {
            auto cls_it = mod_it->second.classes.find(alias_it->second.second);
            if (cls_it != mod_it->second.classes.end()) return cls_it->second.type_params;
        }
    }
    return {};
}

std::vector<std::vector<TypeId>> TypeResolver::class_type_param_constraints_by_name(const std::string& name) {
    const ClassDecl* own = find_own_class(name);
    if (own != nullptr) {
        std::vector<std::vector<TypeId>> sets;
        sets.reserve(own->type_params.size());
        for (const auto& tp : own->type_params) {
            std::vector<TypeId> ids;
            for (const natpy::frontend::TypeExpr& c : tp.constraints) {
                DiagnosticSink throwaway;
                std::optional<ResolvedType> resolved = resolve(c, throwaway);
                if (resolved.has_value()) ids.push_back(resolved->id);
            }
            sets.push_back(std::move(ids));
        }
        return sets;
    }
    auto alias_it = ctx_.from_import_aliases.find(name);
    if (alias_it != ctx_.from_import_aliases.end()) {
        auto mod_it = ctx_.imported_modules.find(alias_it->second.first);
        if (mod_it != ctx_.imported_modules.end()) {
            auto cls_it = mod_it->second.classes.find(alias_it->second.second);
            if (cls_it != mod_it->second.classes.end()) return cls_it->second.type_param_constraints;
        }
    }
    return {};
}

std::optional<std::vector<std::string>> TypeResolver::own_class_method_names(const std::string& name) {
    const ClassDecl* decl = find_own_class(name);
    if (decl == nullptr) return std::nullopt;
    std::vector<std::string> names;
    names.reserve(decl->methods.size());
    for (const auto& m : decl->methods) names.push_back(m.name);
    return names;
}

std::vector<std::optional<TypeId>> TypeResolver::class_type_param_defaults_by_name(const std::string& name) {
    if (const ClassDecl* own = find_own_class(name)) {
        std::vector<std::optional<TypeId>> defaults(own->type_params.size());
        if (!resolving_defaults_.insert(name).second) return defaults;
        for (size_t i = 0; i < defaults.size(); ++i) {
            if (own->type_params[i].default_value == nullptr) continue;
            DiagnosticSink throwaway;  // the class's own resolution reports it
            if (std::optional<ResolvedType> resolved = resolve(own->type_params[i].default_value, throwaway)) {
                defaults[i] = resolved->id;
            }
        }
        resolving_defaults_.erase(name);
        return defaults;
    }
    if (auto alias_it = ctx_.from_import_aliases.find(name); alias_it != ctx_.from_import_aliases.end()) {
        if (auto mod_it = ctx_.imported_modules.find(alias_it->second.first); mod_it != ctx_.imported_modules.end()) {
            auto cls_it = mod_it->second.classes.find(alias_it->second.second);
            if (cls_it != mod_it->second.classes.end()) return cls_it->second.type_param_defaults;
        }
    }
    return {};
}

bool TypeResolver::append_default_type_args(const std::string& name, std::vector<TypeId>& args) {
    const size_t count = class_type_params_by_name(name).size();
    if (args.size() >= count) return true;
    const std::vector<std::optional<TypeId>> defaults = class_type_param_defaults_by_name(name);
    for (size_t i = args.size(); i < count; ++i) {
        if (i >= defaults.size() || !defaults[i].has_value()) return false;
        args.push_back(*defaults[i]);
    }
    return true;
}

std::vector<TypeId> TypeResolver::default_type_args(const std::string& name) {
    std::vector<TypeId> args;
    return append_default_type_args(name, args) ? args : std::vector<TypeId>{};
}

std::optional<ResolvedType> TypeResolver::resolve_class_reference(const std::string& name) {
    std::optional<TypeCategory> category = classify_class_by_name(name);
    if (!category.has_value()) return std::nullopt;

    const ClassDecl* own = find_own_class(name);
    if (own != nullptr) {
        ResolvedType rt;
        rt.id = TypeId{ctx_.own_outline->dotted_name, name, default_type_args(name)};
        rt.category = *category;
        rt.nullable = false;
        return rt;
    }

    auto alias_it = ctx_.from_import_aliases.find(name);
    if (alias_it != ctx_.from_import_aliases.end()) {
        ResolvedType rt;
        rt.id = TypeId{alias_it->second.first, alias_it->second.second, default_type_args(name)};
        rt.category = *category;
        rt.nullable = false;
        return rt;
    }

    return std::nullopt;  // unreachable given classify_class_by_name's own contract
}

// The compiler-known builtin types spelled `int`/`float`/`bool`/`object`/`type`/`str` -- reached
// by their bare name when nothing shadows it, and always as `builtins.<name>`.
static std::optional<ResolvedType> builtin_primitive_type(const std::string& id) {
    ResolvedType rt;
    if (id == "int" || id == "float" || id == "bool") {
        rt.id = TypeId{"", id, {}};
        rt.category = TypeCategory::Value;
        return rt;
    }
    if (id == "object" || id == "type") {
        rt.id = TypeId{"", id, {}};
        rt.category = TypeCategory::Reference;
        return rt;
    }
    if (id == "str") {
        rt.id = TypeId{"builtins", "str", {}};
        rt.category = TypeCategory::Reference;
        return rt;
    }
    return std::nullopt;
}

std::optional<ResolvedType> TypeResolver::resolve_name(const std::string& id, DiagnosticSink& diagnostics,
                                                         const SourceSpan& span) {
    if (active_type_params_.count(id) != 0) {
        // A bracketed type parameter (`class Box[T]:` / `def first[T](...)`)
        // referenced inside its own class/function's annotations
        // (generics.md §3): opaque until instantiated. It hides a class, alias or import of its name.
        ResolvedType rt;
        rt.id = TypeId{"", id, {}, /*is_type_param=*/true};
        rt.category = TypeCategory::Reference;  // harmless default; never consulted for is_type_param
        rt.is_type_param = true;
        return rt;
    }

    // A native type imported from a virtual module (`from cython import int`, `from cython import
    // bint as bool`) shadows the builtin of the same spelling, as any module-level import does.
    auto vmod_alias_it = ctx_.from_import_aliases.find(id);
    if (vmod_alias_it != ctx_.from_import_aliases.end() && is_virtual_module_name(vmod_alias_it->second.first)) {
        const std::string& mod = vmod_alias_it->second.first;
        const std::string& sym = vmod_alias_it->second.second;
        const NativeTypeInfo* nti = find_native_type(mod, sym);
        if (nti != nullptr && !nti->is_function) {
            ResolvedType rt;
            rt.id = TypeId{mod, sym, {}};
            rt.category = nti->category;
            rt.is_native_cpp = true;
            return rt;
        }
    }
    if (std::optional<ResolvedType> builtin = builtin_primitive_type(id)) return builtin;
    if (id == "LiteralString") {
        // PEP 675 / mypy semantics: LiteralString is str plus a compile-time-only
        // constraint on argument *provenance*, not a distinct runtime representation
        // (03-semantics). It erases to the identical `builtins.str` ResolvedType the
        // bare `str` case above produces, with only is_literal_string_param set so
        // checker.cpp's call-binding can still tell "declared LiteralString" apart from
        // "declared str" after this resolve -- codegen never sees the difference: a
        // LiteralString-typed parameter's body reads `msg` as plain `str`, no special
        // lowering.
        ResolvedType rt;
        rt.id = TypeId{"builtins", "str", {}};
        rt.category = TypeCategory::Reference;
        rt.is_literal_string_param = true;
        return rt;
    }
    if (id == "BaseException" && !resolve_class_reference(id).has_value()) {
        // NatPy's exception root is `Exception` (exceptions.md §1): as a type -- a context manager's
        // `__exit__(self, t: type[BaseException] | None, v: BaseException | None, tb: TracebackType | None)`
        // -- `BaseException` denotes it, exactly as in an `except BaseException` clause.
        ResolvedType rt;
        rt.id = TypeId{"", "Exception", {}};
        rt.category = TypeCategory::Reference;
        return rt;
    }
    if (is_builtin_exception_name(id)) {
        // Builtin runtime-library exception types (exceptions.md §1/§5): a
        // user class can subclass any of these (`class ValidationError
        // (Exception): ...`) as an ordinary single-inheritance reference
        // type, same as any other builtin reference type (str/object above).
        // Every one of them is a real, distinct NatPy class -- none map to
        // a bare std:: exception type.
        //
        // Identity, not spelling (AGENTS.md's general rule, and checker.cpp's
        // matching construction-call/isinstance branches): checked *after*
        // `resolve_class_reference` below finds no real user-declared/
        // imported class of the same name -- a module (or one of its
        // imports) that declares its own `class ValueError:`, unrelated to
        // the runtime exception hierarchy, must keep resolving *that* class
        // in a type annotation (e.g. a function's `-> ValueError` return
        // type) too, not just at a construction call site.
        std::optional<ResolvedType> class_ref = resolve_class_reference(id);
        if (class_ref.has_value()) return class_ref;
        ResolvedType rt;
        rt.id = TypeId{"", id, {}};
        rt.category = TypeCategory::Reference;
        return rt;
    }
    // `bytes`/`bytearray` are real stdlib classes (natpy_stdlib/builtins.py,
    // module "builtins"), resolved by `resolve_class_reference` below exactly
    // like `list`/`dict`/`set`/`frozenset` (neither is subscripted in an annotation --
    // no `bytes[T]` spelling, collections.md §8 -- but `resolve_class_
    // reference` doesn't require subscripting; it just needs a real
    // `ClassDecl`/import-alias entry, which the S2.5 implicit `from
    // builtins import ...` synthesis (driver.cpp) already provides).
    // `NoReturn`/`Never` (typing): a function so annotated returns nothing at all -- the `None` marker, with
    // interface.cpp's is_noreturn_annotation recording that it never returns either.
    if (id == "None" || id == "NoneType" || id == "NoReturn" || id == "Never") {
        // `types.NoneType` (whitelisted no-op import, outline.cpp's
        // is_recognized_external_module) is the same marker as a bare
        // `None` annotation -- CPython's own `type(None)` identity, not a
        // distinct NatPy-native type.
        ResolvedType rt;
        rt.id = TypeId{"", "None", {}};
        rt.category = TypeCategory::Reference;
        rt.is_none_marker = true;
        return rt;
    }
    if (id == "TracebackType" && !resolve_class_reference(id).has_value()) {
        // `types.TracebackType` (a whitelisted no-op import): NatPy has no traceback objects, so the third
        // parameter of `__exit__` always receives None (dunder-methods.md §9). `TracebackType | None` -- the
        // conventional annotation -- is `object | None`; nothing else ever reaches it.
        ResolvedType rt;
        rt.id = TypeId{"", "object", {}};
        rt.category = TypeCategory::Reference;
        return rt;
    }
    if (id == "Any") {
        // `Any` carries no NatPy-native static behavior -- erased to plain
        // `object`, the same treatment an explicitly `object`-typed slot
        // gets. This bare-name special case runs *before* the ordinary
        // import resolution below, so `typing.py`'s placeholder `class Any`
        // never actually stands in -- the erasure always wins.
        //
        // `ContextManager` / `SupportsIndex` / `SupportsInt` / ... are NOT
        // here anymore: they are real `@abstractmethod` interfaces in
        // `typing.py` now, resolved through the ordinary import path like
        // any other interface. `LiteralString` has its own bare-name case
        // above (erases to `str` + is_literal_string_param, unlike Any's
        // full erasure to `object` -- see that case's comment). `IO` is
        // likewise a real class (`io.IO[T]`), reachable only via `import io`.
        ResolvedType rt;
        rt.id = TypeId{"", "object", {}};
        rt.category = TypeCategory::Reference;
        return rt;
    }
    if (id == "Generic" || id == "Protocol") {
        // Recognized non-class markers (a class using one as a base gets no
        // base from it) -- not a real type, but not an error
        // either; silently unresolvable rather than diagnosed.
        return std::nullopt;
    }
    if ((is_enum_base_name(id) || is_rejected_enum_base_name(id)) && !resolve_class_reference(id).has_value()) {
        // `Enum`/`IntEnum`/`StrEnum` (and the rejected `Flag`/`IntFlag`
        // spellings, resolved here too so validate.cpp's check_enum_
        // declaration -- which runs after this resolve pass -- gets a clean
        // diagnostic instead of a spurious "unresolved type name" on top of
        // its own "not supported" one): identity-based markers exactly like
        // the builtin exceptions above, not a real declared/imported class
        // (outline.cpp's is_recognized_external_module treats `enum` as a
        // no-op import). Unlike ABC/Generic/Protocol these carry a real
        // category -- a class with this base is a value type
        // (classify_class_by_name gives the *class itself* this treatment
        // already; this branch is what lets `resolver.resolve(base, ...)`
        // build a `ResolvedBase` for it instead of erroring).
        ResolvedType rt;
        rt.id = TypeId{"", id, {}};
        // A bare `StrEnum` erases to `Ref<str>`, so it carries `str`'s own
        // Reference category; `IntEnum` erases to `int` and stays Value, as
        // does the plain `Enum` marker (which does not erase at all).
        rt.category = id == "StrEnum" ? TypeCategory::Reference : TypeCategory::Value;
        return rt;
    }

    std::optional<ResolvedType> class_ref = resolve_class_reference(id);
    if (class_ref.has_value()) return class_ref;

    std::optional<ResolvedType> alias = resolve_type_alias(id, diagnostics, span);
    if (alias.has_value()) return alias;

    diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                             "unresolved type name '" + id + "'" + unsupported_tuple_class_hint(id), span);
    return std::nullopt;
}

const frontend::TypeAliasInfo* TypeResolver::find_own_type_alias(const std::string& id) const {
    auto it = own_type_aliases_by_name_.find(id);
    return it != own_type_aliases_by_name_.end() ? it->second : nullptr;
}

std::vector<std::pair<std::string, SourceSpan>> TypeResolver::own_type_alias_declarations() const {
    std::vector<std::pair<std::string, SourceSpan>> out;
    out.reserve(own_type_alias_ast_by_name_.size());
    for (const auto& [name, stmt] : own_type_alias_ast_by_name_) {
        out.emplace_back(name, stmt->span());
    }
    return out;
}

std::optional<ResolvedType> TypeResolver::resolve_own_type_alias(const std::string& id, DiagnosticSink& diagnostics,
                                                                    const SourceSpan& span) {
    if (resolving_alias_.count(id) != 0) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "type alias '" + id + "' is defined in terms of itself", span);
        return std::nullopt;
    }
    auto it = own_type_alias_ast_by_name_.find(id);
    if (it == own_type_alias_ast_by_name_.end()) return std::nullopt;
    const AstNode* value = it->second->child("value");
    if (value == nullptr) return std::nullopt;
    resolving_alias_.insert(id);
    // The type parameters in force are of the code that names the alias, not of the alias.
    std::set<std::string> outer;
    outer.swap(active_type_params_);
    std::optional<ResolvedType> result = resolve(value, diagnostics);
    outer.swap(active_type_params_);
    resolving_alias_.erase(id);
    return result;
}

std::optional<ResolvedType> TypeResolver::resolve_type_alias(const std::string& id, DiagnosticSink& diagnostics,
                                                                const SourceSpan& span) {
    std::optional<ResolvedType> own = resolve_own_type_alias(id, diagnostics, span);
    if (own.has_value()) return own;

    // Cross-module: `from m import SomeAlias` (type-aliases.md §3/§4),
    // consulted only once a same-module alias of the same name is confirmed
    // absent -- local always shadows imported, mirroring
    // resolve_class_reference's own precedence (own-module class lookup
    // before the from_import_aliases fallback).
    auto alias_it = ctx_.from_import_aliases.find(id);
    if (alias_it != ctx_.from_import_aliases.end()) {
        auto mod_it = ctx_.imported_modules.find(alias_it->second.first);
        if (mod_it != ctx_.imported_modules.end()) {
            auto ta_it = mod_it->second.type_aliases.find(alias_it->second.second);
            if (ta_it != mod_it->second.type_aliases.end()) return ta_it->second;
        }
    }
    return std::nullopt;
}

std::optional<ResolvedType> TypeResolver::resolve_attribute(const AstNode& node, DiagnosticSink& diagnostics) {
    std::optional<std::pair<std::string, std::string>> prefix_leaf = dotted_prefix_and_leaf(node);
    if (!prefix_leaf.has_value()) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve, "unsupported type expression shape", node.span());
        return std::nullopt;
    }
    const std::string& prefix = prefix_leaf->first;
    const std::string& leaf = prefix_leaf->second;
    // `import m as alias`: the prefix names the module it binds.
    auto binding_it = ctx_.module_bindings.find(prefix);
    const std::string module = binding_it != ctx_.module_bindings.end() ? binding_it->second : prefix;

    // Handle native C++ types by table lookup: any virtual module
    // (cython, cython.libcpp, cython.libc.stdint, ...) whose leaf name
    // is a known native type or function.
    const NativeTypeInfo* nti = find_native_type(module, leaf);
    if (nti != nullptr) {
        if (nti->is_function) {
            // Native functions (cast, sizeof, etc.) are resolved by
            // checker.cpp's type_of_call, not here.
            return std::nullopt;
        }
        ResolvedType rt;
        rt.id = TypeId{module, leaf, {}};
        rt.category = nti->category;
        rt.is_native_cpp = true;
        rt.nullable = false;
        return rt;
    }

    // `builtins.int` names the builtin whatever a module-level import (`from cython import int`)
    // made the bare name mean.
    if (module == "builtins") {
        if (std::optional<ResolvedType> builtin = builtin_primitive_type(leaf)) return builtin;
    }

    auto mod_it = ctx_.imported_modules.find(module);
    if (mod_it == ctx_.imported_modules.end()) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "unresolved module reference '" + prefix + "' in type expression", node.span());
        return std::nullopt;
    }
    auto cls_it = mod_it->second.classes.find(leaf);
    if (cls_it == mod_it->second.classes.end()) {
        // `m.Alias` for a `type Alias = ...` of module `m` (type-aliases.md §3): the same substitution a
        // `from m import Alias` gets.
        if (auto ta = mod_it->second.type_aliases.find(leaf); ta != mod_it->second.type_aliases.end()) {
            return ta->second;
        }
        // A name the module only re-exports resolves where it is declared (modules.md §1a).
        if (auto rx = mod_it->second.reexports.find(leaf); rx != mod_it->second.reexports.end()) {
            if (auto origin_it = ctx_.imported_modules.find(rx->second.first); origin_it != ctx_.imported_modules.end()) {
                auto origin_cls = origin_it->second.classes.find(rx->second.second);
                if (origin_cls != origin_it->second.classes.end()) {
                    ResolvedType rt;
                    rt.id = origin_cls->second.id;
                    rt.category = origin_cls->second.category;
                    rt.nullable = false;
                    return rt;
                }
                auto origin_ta = origin_it->second.type_aliases.find(rx->second.second);
                if (origin_ta != origin_it->second.type_aliases.end()) return origin_ta->second;
            }
        }
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "unresolved type '" + leaf + "' in module '" + module + "'", node.span());
        return std::nullopt;
    }
    ResolvedType rt;
    rt.id = cls_it->second.id;
    rt.category = cls_it->second.category;
    rt.nullable = false;
    return rt;
}

// A generic alias whose value was a bare type parameter (`type Maybe[T] = T |
// None`) is concrete once instantiated: it is no longer opaque, and its
// category is the argument's, not the Reference default a type param carries.
void TypeResolver::reclassify_after_substitution(ResolvedType& resolved) {
    resolved.nullable = resolved.nullable || resolved.id.nullable;
    resolved.id.nullable = resolved.nullable;
    if (!resolved.is_type_param || resolved.id.is_type_param) return;
    resolved.is_type_param = false;
    const std::string& name = resolved.id.name;
    if (resolved.id.module.empty() && (name == "int" || name == "float" || name == "bool")) {
        resolved.category = TypeCategory::Value;
        return;
    }
    if (std::optional<TypeCategory> c = classify_class_by_name(name)) resolved.category = *c;
}

void TypeResolver::substitute_type_params_in_place(TypeId& type,
                                                      const std::vector<std::string>& type_param_names,
                                                      const std::vector<TypeId>& concrete_type_ids) {
    if (type.is_type_param) {
        for (size_t i = 0; i < type_param_names.size() && i < concrete_type_ids.size(); ++i) {
            if (type.name == type_param_names[i]) {
                // The alias slot's own `| None` (`type Maybe[T] = T | None`)
                // unions with the argument's, and collapses if both carry it.
                bool slot_nullable = type.nullable;
                type = concrete_type_ids[i];
                // Substituting one type parameter for another (`Maybe[T]`
                // written inside a generic body) leaves the result opaque.
                type.is_type_param = concrete_type_ids[i].is_type_param;
                type.nullable = type.nullable || slot_nullable;
                return;
            }
        }
        return;
    }
    for (TypeId& arg : type.args) {
        substitute_type_params_in_place(arg, type_param_names, concrete_type_ids);
    }
}

std::optional<ResolvedType> TypeResolver::resolve_generic_alias_subscript(const std::string& base_name,
                                                                             const AstNode& node,
                                                                             std::vector<TypeId> concrete_args,
                                                                             DiagnosticSink& diagnostics,
                                                                             const std::string& base_prefix) {
    // 1. Try same-module generic alias (a qualified `m.Alias[...]` never names one)
    const frontend::TypeAliasInfo* alias = base_prefix.empty() ? find_own_type_alias(base_name) : nullptr;
    bool is_generic = alias != nullptr && !alias->type_params.empty();
    if (!is_generic) {
        // 2. Try cross-module: look up the alias's defining module -- the one a `from m import Alias` names, or for
        // `m.Alias[...]` the module `m` binds.
        std::optional<std::pair<std::string, std::string>> origin;
        if (auto alias_it = ctx_.from_import_aliases.find(base_name); alias_it != ctx_.from_import_aliases.end()) {
            origin = alias_it->second;  // `m.Alias` too: resolve_subscript entered it under its dotted name
        } else if (!base_prefix.empty()) {
            auto binding_it = ctx_.module_bindings.find(base_prefix);
            origin = std::make_pair(binding_it != ctx_.module_bindings.end() ? binding_it->second : base_prefix,
                                    base_name);
        }
        if (origin.has_value()) {
            auto mod_it = ctx_.imported_modules.find(origin->first);
            if (mod_it != ctx_.imported_modules.end()) {
                auto ga_it = mod_it->second.generic_type_aliases.find(origin->second);
                if (ga_it != mod_it->second.generic_type_aliases.end()) {
                    const GenericAliasInfo& gai = ga_it->second;
                    if (gai.resolved.has_value()) {
                        ResolvedType resolved = *gai.resolved;
                        substitute_type_params_in_place(resolved.id, gai.type_param_names, concrete_args);
                        reclassify_after_substitution(resolved);
                        return resolved;
                    }
                    if (!gai.type_param_names.empty() && gai.value != nullptr) {
                        // Activate type params and resolve the value against
                        // the defining module's context. The value AST node is
                        // from the defining module's outline, but Name nodes
                        // inside it resolve the same way -- bare type-param
                        // names are caught by active_type_params_ (which only
                        // checks the string, not which module the AST came
                        // from).
                        std::vector<std::string> prior_params;
                        if (!active_type_params_.empty()) {
                            prior_params.assign(active_type_params_.begin(), active_type_params_.end());
                        }
                        set_active_type_params(gai.type_param_names);
                        std::optional<ResolvedType> resolved = resolve(gai.value, diagnostics);
                        set_active_type_params(prior_params);
                        if (resolved.has_value() && !concrete_args.empty()) {
                            substitute_type_params_in_place(resolved->id, gai.type_param_names, concrete_args);
                            reclassify_after_substitution(*resolved);
                        }
                        return resolved;
                    }
                }
            }
        }
        return std::nullopt;
    }

    // Same-module generic alias
    std::vector<std::string> tparam_names;
    tparam_names.reserve(alias->type_params.size());
    for (const auto& tp : alias->type_params) tparam_names.push_back(tp.name);

    std::vector<std::string> prior_params;
    if (!active_type_params_.empty()) {
        prior_params.assign(active_type_params_.begin(), active_type_params_.end());
    }
    set_active_type_params(tparam_names);
    std::optional<ResolvedType> resolved = resolve(alias->value, diagnostics);
    set_active_type_params(prior_params);
    if (resolved.has_value() && !concrete_args.empty()) {
        substitute_type_params_in_place(resolved->id, tparam_names, concrete_args);
        reclassify_after_substitution(*resolved);
    }
    return resolved;
}

std::optional<ResolvedType> TypeResolver::resolve_subscript(const AstNode& node, DiagnosticSink& diagnostics) {
    const AstNode* base = node.child("value");
    const AstNode* slice = node.child("slice");
    if (base == nullptr) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve, "malformed generic type expression", node.span());
        return std::nullopt;
    }

    std::string base_name;
    std::string base_module;  // non-empty when base is a dotted attribute referencing cython module
    if (base->kind() == "Name") {
        base_name = get_id(*base);
    } else if (base->kind() == "Attribute") {
        base_name = base->string_field("attr").value_or("?");
        // Reconstruct the dotted prefix to detect cython.* subscripts
        std::optional<std::pair<std::string, std::string>> prefix_leaf = dotted_prefix_and_leaf(*base);
        if (prefix_leaf.has_value()) {
            base_module = prefix_leaf->first;
        }
    } else {
        base_name = "?";
    }

    if ((base_name == "Generic" || base_name == "Protocol") && base_module.empty()) {
        // `class Box(Generic[T]):` / `class P(Protocol[T]):` -- the
        // subscripted marker base contributes no base (mirrors the bare
        // `Generic`/`Protocol` handling in resolve_name /
        // classify_class_by_name). Without this the `typing.py` placeholder
        // `class Generic` (no type params) would make `Generic[T]` an
        // arity error.
        return std::nullopt;
    }
    if (base_name == "Final") {
        // typing.Final[X] (final-constants.md) -- pure annotation sugar:
        // resolves to X's own type, tagged is_final so codegen emits
        // `const` and checker.cpp enforces write-once. The bare `Final`
        // (no subscript) form is handled separately in checker.cpp's
        // check_ann_assign, since it needs the initializer's inferred type,
        // not just the annotation node.
        if (slice == nullptr) return std::nullopt;
        std::optional<ResolvedType> inner = resolve(slice, diagnostics);
        if (!inner.has_value()) return std::nullopt;
        inner->is_final = true;
        return inner;
    }
    if (base_name == "Optional") {
        // typing.Optional[X] -- pure sugar for `X | None` (nullability.md
        // §3), resolved the same way resolve_binop_union handles the
        // native spelling.
        if (slice == nullptr) return std::nullopt;
        std::optional<ResolvedType> inner = resolve(slice, diagnostics);
        if (!inner.has_value()) return std::nullopt;
        inner->set_nullable(true);
        return inner;
    }
    if (base_name == "type" && base_module.empty() && find_own_class("type") == nullptr) {
        // `type[C]` (classes-inheritance.md's type[C] divergence note): the
        // concrete, parametrized type-value annotation -- pure annotation
        // sugar wrapping the slice's own resolved class identity (`resolve`
        // on a bare class name already produces its ordinary instance-type
        // reference, exactly what's needed here), not a real generic-class
        // instantiation (`type` itself declares no type_params). Mirrors
        // checker.cpp's expression-typing counterpart
        // (type_value_type_for/is_type_value_type) for `a_typ: type[C] = C`.
        // Guarded like every other builtin-identity special case in this
        // codebase ("identity, not spelling"): a module that declares its
        // own `class type:` shadows the builtin and must not be intercepted
        // here.
        if (slice == nullptr) return std::nullopt;
        std::optional<ResolvedType> inner = resolve(slice, diagnostics);
        if (!inner.has_value()) return std::nullopt;
        ResolvedType rt;
        rt.id = TypeId{"builtins", "type", {inner->id}};
        rt.category = TypeCategory::Reference;
        // A builtin class with no compiled descriptor (runtime-type-info.md §5a) has only the flat `type` to hold it.
        if (is_descriptorless_builtin_class(*inner)) rt.id.args.clear();
        return rt;
    }
    if (base_name == "Union") {
        // typing.Union[X, Y, ...] -- the same union as `X | Y | ...`.
        std::vector<const AstNode*> elts;
        if (slice != nullptr) {
            if (slice->kind() == "Tuple") {
                for (const AstValue& v : slice->list("elts")) {
                    if (v.is_node()) elts.push_back(&v.as_node());
                }
            } else {
                elts.push_back(slice);
            }
        }
        if (elts.empty()) return std::nullopt;
        return resolve_union_of(elts, node.span(), diagnostics);
    }

    // `tuple[T, ...]` (tuple.md §6): the homogeneous, variable-length tuple, a
    // stdlib class distinct from the fixed-shape `tuple[A, B]` below.
    if (base_name == "tuple" && base_module.empty() && slice != nullptr && slice->kind() == "Tuple") {
        const std::vector<AstValue>& elts = slice->list("elts");
        if (elts.size() == 2 && elts[1].is_node() && elts[1].as_node().kind() == "Constant") {
            const AstValue* ev = elts[1].as_node().get("value");
            if (ev != nullptr && ev->is_string() && ev->as_string() == "Ellipsis" && elts[0].is_node()) {
                std::optional<ResolvedType> elem = resolve(&elts[0].as_node(), diagnostics);
                if (!elem.has_value()) return std::nullopt;
                ResolvedType rt;
                rt.id = TypeId{"builtins", "_VarTuple", {elem->id}};
                rt.category = TypeCategory::Reference;
                return rt;
            }
        }
    }

    // `mod.Box[int]`, `typing.Sequence[int]`: a module-qualified generic resolves like the same name
    // from-imported, chasing a re-export to its origin. The dotted key can never collide with a
    // real name in `from_import_aliases`.
    if (base->kind() == "Attribute" && !base_module.empty() && !is_virtual_module_name(base_module)) {
        auto binding_it = ctx_.module_bindings.find(base_module);
        const std::string module = binding_it != ctx_.module_bindings.end() ? binding_it->second : base_module;
        if (auto view_it = ctx_.imported_modules.find(module); view_it != ctx_.imported_modules.end()) {
            std::pair<std::string, std::string> origin{module, base_name};
            if (auto rx = view_it->second.reexports.find(base_name); rx != view_it->second.reexports.end()) {
                origin = rx->second;
            }
            base_name = base_module + "." + base_name;
            ctx_.from_import_aliases[base_name] = std::move(origin);
        }
    }

    std::vector<TypeId> args;
    auto push_arg = [&](const AstNode& elt_node) {
        if (elt_node.kind() == "List") {
            // A `Callable[[A, B], R]`-style parameter list: flatten each
            // element into its own arg rather than modeling a nested
            // parameter-list type (best-effort -- no fixture needs anything
            // deeper than "doesn't crash" here).
            for (const AstValue& v : elt_node.list("elts")) {
                if (!v.is_node()) continue;
                std::optional<ResolvedType> r = resolve(&v.as_node(), diagnostics);
                if (r.has_value()) args.push_back(r->id);
            }
            return;
        }
        std::optional<ResolvedType> r = resolve(&elt_node, diagnostics);
        if (!r.has_value()) return;
        // `None` as a class's type argument (`Future[None]`, `list[None]`) is the value type
        // `builtins._NoneType` (generics.md §7a); the typing forms keep their own `None`.
        static const std::set<std::string> kKeepsNone = {"Callable", "Generator", "AsyncGenerator", "Coroutine",
                                                         "Optional", "Union", "Literal", "Final", "ClassVar",
                                                         "Annotated", "type"};
        if (r->is_none_marker && kKeepsNone.count(base_name) == 0) {
            args.push_back(TypeId{"builtins", "_NoneType", {}});
            return;
        }
        args.push_back(r->id);
    };

    if (slice != nullptr) {
        if (slice->kind() == "Tuple") {
            for (const AstValue& v : slice->list("elts")) {
                if (v.is_node()) push_arg(v.as_node());
            }
        } else {
            push_arg(*slice);
        }
    }

    // Handle cython.pointer[T], cython.libcpp.vector[T], etc.
    // Must come before the generic-class branch below (cython types are
    // not real classes with type_params).
    if (!base_module.empty() && is_virtual_module_name(base_module)) {
        const NativeTypeInfo* nti = find_native_type(base_module, base_name);
        if (nti != nullptr && (nti->is_pointer || nti->is_libcpp_container || nti->is_libcpp_iterator)) {
            ResolvedType rt;
            rt.id = TypeId{base_module, base_name, args};
            rt.category = nti->category;
            rt.is_native_cpp = true;
            rt.nullable = false;
            return rt;
        }
        // Primitive types with args (e.g. cython.int[?]) are not valid; let fall through.
    }
    // When base_module is empty and base_name is a from-import alias for a
    // virtual module type (e.g. `from cython.libcpp import vector_iterator`;
    // `vector_iterator[cython.int]` in subscript position), resolve it via
    // the from_import_aliases injected by build_symbol_context.
    if (base_module.empty()) {
        auto alias_it = ctx_.from_import_aliases.find(base_name);
        if (alias_it != ctx_.from_import_aliases.end()) {
            const std::string& mod = alias_it->second.first;
            const std::string& sym = alias_it->second.second;
            if (is_virtual_module_name(mod)) {
                const NativeTypeInfo* nti = find_native_type(mod, sym);
                if (nti != nullptr && (nti->is_pointer || nti->is_libcpp_container || nti->is_libcpp_iterator)) {
                    ResolvedType rt;
                    rt.id = TypeId{mod, sym, args};
                    rt.category = nti->category;
                    rt.is_native_cpp = true;
                    rt.nullable = false;
                    return rt;
                }
            }
        }
    }
    // Also handle bare "pointer" from a from-import alias: Name("pointer") with
    // base_module empty but the name is a known subscripted cython type.
    if (base_module.empty() && base_name == "pointer" && !args.empty()) {
        const NativeTypeInfo* nti = find_native_type("cython", "pointer");
        if (nti != nullptr) {
            ResolvedType rt;
            rt.id = TypeId{"cython", "pointer", args};
            rt.category = nti->category;
            rt.is_native_cpp = true;
            rt.nullable = false;
            return rt;
        }
    }

    // A user-defined generic class instantiation (`Box[int]`, generics.md
    // §4): only taken when `base_name` both classifies as a real class *and*
    // declares non-empty bracketed type parameters -- anything else (the
    // four builtin containers, `Callable`, `tuple`, or a non-generic class
    // subscripted by mistake) falls through to the container-shaped default
    // below.
    if (!class_type_params_by_name(base_name).empty()) {
        std::optional<TypeCategory> cat = classify_class_by_name(base_name);
        if (cat.has_value()) {
            // Every `Box[X]` spelling -- annotation, base class, Subscript-
            // callee constructor -- resolves through here, so this is the one
            // place a constrained parameter's set is enforced (generics.md §6).
            std::vector<std::string> param_names = class_type_params_by_name(base_name);
            const size_t written = slice == nullptr ? 0 : slice->kind() == "Tuple" ? slice->list("elts").size() : 1;
            // An argument that did not resolve has its own diagnostic.
            if (args.size() == written && (!append_default_type_args(base_name, args) || args.size() > param_names.size())) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "'" + base_name + "[...]' expects " + std::to_string(param_names.size()) +
                                             " type argument(s), got " + std::to_string(written),
                                         node.span());
                args.resize(param_names.size(), TypeId{"", "object", {}});
            }
            std::vector<std::vector<TypeId>> constraint_sets = class_type_param_constraints_by_name(base_name);
            for (size_t i = 0; i < args.size() && i < constraint_sets.size(); ++i) {
                std::optional<std::string> violation =
                    constrained_type_arg_violation(base_name, param_names[i], args[i], constraint_sets[i]);
                if (violation.has_value()) {
                    diagnostics.emplace_back(Severity::Error, Stage::Resolve, *violation, node.span());
                }
            }
            std::string owning_module;
            std::string owning_name = base_name;
            if (find_own_class(base_name) != nullptr) {
                owning_module = ctx_.own_outline->dotted_name;
            } else {
                auto alias_it = ctx_.from_import_aliases.find(base_name);
                if (alias_it != ctx_.from_import_aliases.end()) {
                    // A `from m import Real as base_name` (or a re-export
                    // chain that renamed it): the resolved TypeId must carry
                    // the *canonical* class name, not this module's local
                    // alias -- otherwise a downstream `find_class_interface`
                    // looks up a name that doesn't exist in `m`.
                    owning_module = alias_it->second.first;
                    owning_name = alias_it->second.second;
                }
            }
            ResolvedType rt;
            rt.id = TypeId{owning_module, owning_name, args};
            rt.category = *cat;
            rt.nullable = false;
            return rt;
        }
    }

    // Generic type alias subscript (`type Pair[T] = tuple[T, T]`; `Pair[int]`
    // here). Only attempted when `base_name` does NOT name a class with its
    // own type params (the generic-class branch above already handled that).
    if (!args.empty()) {
        std::optional<ResolvedType> alias_result =
            resolve_generic_alias_subscript(base_name, node, args, diagnostics, base_module);
        if (alias_result.has_value()) return alias_result;
    }

    ResolvedType rt;
    rt.id = TypeId{"", base_name, std::move(args)};
    rt.category = TypeCategory::Reference;  // containers are always heap-allocated
    rt.nullable = false;
    return rt;
}

namespace {

// Flattens an `A | B | ...` chain (parenthesized sub-unions included) into its arm expressions.
void collect_union_arm_exprs(const AstNode& node, std::vector<const AstNode*>& out) {
    const AstNode* op = node.kind() == "BinOp" ? node.child("op") : nullptr;
    if (op != nullptr && op->kind() == "BitOr" && node.child("left") != nullptr && node.child("right") != nullptr) {
        collect_union_arm_exprs(*node.child("left"), out);
        collect_union_arm_exprs(*node.child("right"), out);
        return;
    }
    out.push_back(&node);
}

}  // namespace

std::optional<ResolvedType> TypeResolver::resolve_binop_union(const AstNode& node, DiagnosticSink& diagnostics) {
    const AstNode* op = node.child("op");
    if (op == nullptr || op->kind() != "BitOr") {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve, "unsupported binary type expression", node.span());
        return std::nullopt;
    }
    std::vector<const AstNode*> arm_exprs;
    collect_union_arm_exprs(node, arm_exprs);
    return resolve_union_of(arm_exprs, node.span(), diagnostics);
}

std::optional<ResolvedType> TypeResolver::resolve_union_of(const std::vector<const AstNode*>& arm_exprs,
                                                            const SourceSpan& span, DiagnosticSink& diagnostics) {
    bool saw_none = false;
    std::vector<ResolvedType> arms;
    auto add_arm = [&](ResolvedType arm) {
        saw_none = saw_none || arm.nullable;
        arm.set_nullable(false);
        for (const ResolvedType& existing : arms) {
            if (existing.id == arm.id) return;
        }
        arms.push_back(std::move(arm));
    };
    for (const AstNode* e : arm_exprs) {
        if (is_none_literal(*e)) {
            saw_none = true;
            continue;
        }
        std::optional<ResolvedType> arm = resolve(e, diagnostics);
        if (!arm.has_value()) return std::nullopt;
        add_arm(*arm);
    }
    if (arms.empty()) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve, "a union needs at least one non-None member", span);
        return std::nullopt;
    }
    // A single remaining arm (after None-folding/dedup) is plain nullability
    // -- legal everywhere, not a real union at all (unions.md §1).
    if (arms.size() == 1) {
        ResolvedType only = arms[0];
        if (saw_none) only.set_nullable(true);
        return only;
    }
    // `object | X` (any arm count) absorbs every other arm -- `object` already
    // accepts anything, so the union collapses to a single `object` slot with
    // no expansion (unions.md §1).
    for (const ResolvedType& a : arms) {
        if (a.id.module.empty() && a.id.name == "object") {
            ResolvedType obj = a;
            obj.set_nullable(saw_none);
            return obj;
        }
    }
    // A genuine 2+-arm union. Only legal in a parameter annotation (or an
    // `@overload` implementation's return annotation) -- resolve_function
    // brackets that one resolve() call with set_param_union_context(true).
    if (!allow_param_union_) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "a union type is only allowed in a parameter annotation (unions.md); for a local, field, return "
                                  "type or generic argument use a common base class or Protocol, or 'object' narrowed "
                                  "with isinstance()",
                                  span);
        return std::nullopt;
    }
    // A union arm that is itself a type parameter is only rejected when this
    // union is actually about to be expanded into overloads -- an
    // `@overload` implementation's own (never-emitted, documentation-only)
    // parameter annotation may still spell one for readability (e.g.
    // `value: T | Iterable[T]` mirroring the stubs' real, non-union
    // signatures) -- so that check lives in interface.cpp's
    // expand_union_param_overloads instead, gated on fn.overloads being
    // empty (unions.md).
    last_alternatives_.clear();
    last_alternatives_.reserve(arms.size());
    for (ResolvedType a : arms) {
        if (saw_none) a.set_nullable(true);
        last_alternatives_.push_back(a);
    }
    ResolvedType first = arms[0];
    if (saw_none) first.set_nullable(true);
    return first;
}

std::optional<ResolvedType> TypeResolver::resolve(TypeExpr expr, DiagnosticSink& diagnostics) {
    if (expr == nullptr) return std::nullopt;

    const std::string& kind = expr->kind();
    if (kind == "Constant") {
        if (is_none_literal(*expr)) {
            ResolvedType rt;
            rt.id = TypeId{"", "None", {}};
            rt.category = TypeCategory::Reference;
            rt.is_none_marker = true;
            return rt;
        }
        const std::optional<std::string> quoted = expr->string_field("value");
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 quoted == "Ellipsis" ? "'...' names no parameter types: write them ('Callable[[int, str], R]')"
                                 : quoted.has_value() ? "a string cannot be used as a type expression: write '" + *quoted +
                                                          "' without the quotes (a class may be named before its "
                                                          "declaration)"
                                                    : "a literal cannot be used as a type expression",
                                 expr->span());
        return std::nullopt;
    }
    if (kind == "Name") {
        std::string id = get_id(*expr);
        if (id == "Final") {
            // Bare `Final` (no subscript) borrows its type from an
            // initializer expression -- meaningful only for a local
            // variable's own `x: Final = value` (checker.cpp's
            // check_ann_assign intercepts that case before ever reaching
            // here). Anywhere else that resolves a bare type annotation
            // (module-level vars via interface.cpp, class fields) has no
            // initializer available to infer from, so it must be spelled
            // `Final[T]` explicitly instead.
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "bare 'Final' requires an explicit type argument here -- use 'Final[T]'",
                                      expr->span());
            return std::nullopt;
        }
        return resolve_name(get_id(*expr), diagnostics, expr->span());
    }
    if (kind == "Attribute") {
        return resolve_attribute(*expr, diagnostics);
    }
    if (kind == "Subscript") {
        return resolve_subscript(*expr, diagnostics);
    }
    if (kind == "BinOp") {
        return resolve_binop_union(*expr, diagnostics);
    }

    if (kind == "Starred") {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "an unpacked type parameter ('*Ts', PEP 646 TypeVarTuple) is not supported: NatPy "
                                 "collects '*args: T' into one list[T]; type heterogeneous arguments as 'object' and "
                                 "narrow each with isinstance() (known-gaps.md §1)",
                                 expr->span());
        return std::nullopt;
    }
    diagnostics.emplace_back(Severity::Error, Stage::Resolve, "unsupported type expression of kind '" + kind + "'",
                              expr->span());
    return std::nullopt;
}

}  // namespace natpy::sema
