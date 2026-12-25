#include "type_mapping.h"

#include "cpp_text.h"
#include "int_range.h"

#include <algorithm>

#include <cassert>
#include <cctype>
#include <charconv>
#include <cmath>
#include <cstdlib>
#include <cstdio>
#include <iterator>
#include <limits>
#include <set>
#include <sstream>
#include <string_view>

namespace natpy::codegen {

std::pair<std::string, std::string> class_public_name(const std::string& module, const std::string& name) {
    static const std::map<std::string, std::pair<std::string, std::string>> kPublicNames = {
        {"_VarTuple", {"tuple", "builtins"}},
        {"_RangeSequence", {"range", "builtins"}},
        {"_Sized", {"Sized", "collections.abc"}},
        {"_Iterable", {"Iterable", "collections.abc"}},
        {"_Iterator", {"Iterator", "collections.abc"}},
        {"_Generator", {"Generator", "collections.abc"}},
        {"_Reversible", {"Reversible", "collections.abc"}},
        {"_Container", {"Container", "collections.abc"}},
        {"_Collection", {"Collection", "collections.abc"}},
        {"_Sequence", {"Sequence", "collections.abc"}},
        {"_MutableSequence", {"MutableSequence", "collections.abc"}},
        {"_Mapping", {"Mapping", "collections.abc"}},
        {"_MutableMapping", {"MutableMapping", "collections.abc"}},
        {"_Set", {"Set", "collections.abc"}},
        {"_MutableSet", {"MutableSet", "collections.abc"}},
        {"_PathLike", {"PathLike", "os"}},
        {"_SupportsIndex", {"SupportsIndex", "typing"}},
    };
    if (module == "builtins") {
        auto it = kPublicNames.find(name);
        if (it != kPublicNames.end()) return it->second;
    }
    return {name, module};
}

using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::sema::ParamPassing;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedType;
using natpy::sema::TypeCategory;
using natpy::sema::TypeId;
using natpy::sema::is_native_cpp_module;
using natpy::sema::is_virtual_module;

namespace {

// Looks up `module::name` in the .cpp emitter's local alias table
// (AnnotationContext::import_aliases, set only by emit_source.cpp's own
// SourceEmitter). Returns the local `using` alias (e.g. "str" for
// "builtins::str"), or nullopt when ctx has no alias table (header emission)
// or the symbol isn't in it.
std::optional<std::string> local_import_alias(const std::string& module, const std::string& name,
                                              const AnnotationContext* ctx) {
    if (ctx == nullptr || ctx->import_aliases == nullptr) return std::nullopt;
    auto it = ctx->import_aliases->find(module + "::" + name);
    if (it == ctx->import_aliases->end()) return std::nullopt;
    if (ctx->used_import_aliases != nullptr) ctx->used_import_aliases->insert(it->second);
    return it->second;
}

std::vector<std::string> split_dotted(const std::string& dotted_name) {
    std::vector<std::string> parts;
    std::string current;
    for (char c : dotted_name) {
        if (c == '.') {
            parts.push_back(current);
            current.clear();
        } else {
            current += c;
        }
    }
    if (!current.empty()) parts.push_back(current);
    return parts;
}

// A dotted module segment that happens to collide with a reserved C++
// keyword (e.g. the `enum` stdlib module) cannot be spelled as a C++
// namespace identifier verbatim -- delegates to the shared
// cpp_safe_identifier escape (this file's own public entry point, defined
// just below).
std::string cpp_namespace_part(const std::string& part) { return cpp_safe_identifier(part); }

// The macros some supported toolchain defines in the prelude every generated translation unit includes. The
// preprocessor knows no scope, so a name spelled like one is renamed wherever it is declared, and on every host, so
// that emitted C++ does not depend on the machine it was emitted on.
constexpr std::string_view kReservedMacros[] = {
#include "codegen/reserved_macros.inc"
};
static_assert(std::is_sorted(std::begin(kReservedMacros), std::end(kReservedMacros)));

}  // namespace

std::string cpp_safe_identifier(const std::string& name) {
    static const std::set<std::string> cpp_keywords = {
        "alignas", "alignof", "and", "and_eq", "asm", "auto", "bitand", "bitor", "bool",
        "break", "case", "catch", "char", "char8_t", "char16_t", "char32_t", "class",
        "compl", "concept", "const", "consteval", "constexpr", "constinit", "const_cast",
        "continue", "co_await", "co_return", "co_yield", "decltype", "default", "delete",
        "do", "double", "dynamic_cast", "else", "enum", "explicit", "export", "extern",
        "false", "float", "for", "friend", "goto", "if", "inline", "int", "long", "mutable",
        "namespace", "new", "noexcept", "not", "not_eq", "nullptr", "operator", "or",
        "or_eq", "private", "protected", "public", "register", "reinterpret_cast", "requires",
        "return", "short", "signed", "sizeof", "static", "static_assert", "static_cast",
        "struct", "switch", "template", "this", "thread_local", "throw", "true", "try", "typedef",
        "typeid", "typename", "union", "unsigned", "using", "virtual", "void", "volatile",
        "wchar_t", "while", "xor", "xor_eq",
        // Reserved spellings a supported compiler claims as keywords, builtins or predefined macros. Most are
        // reserved identifiers (`__x`, `_X`), but MSVC also takes the single-underscore SEH/calling-convention
        // aliases (`_leave`, `_try`, ...), which are ordinary Python names. A blanket `__x`/`_X` rename is not
        // used: the stdlib's own `_Iterable`-style classes are spelled that way in hand-written runtime C++.
        // MSVC
        "__leave", "_leave", "__try", "_try", "__except", "_except", "__finally", "_finally", "__asm", "_asm",
        "__inline", "_inline", "__forceinline", "__cdecl", "_cdecl", "__stdcall", "_stdcall", "__fastcall",
        "_fastcall", "__thiscall", "__vectorcall", "__clrcall", "__declspec", "_declspec", "__based", "_based",
        "__int8", "__int16", "__int32", "__int64", "__ptr32", "_ptr32", "__ptr64", "_ptr64", "__unaligned",
        "__w64", "__sptr", "__uptr", "__restrict", "__event", "__hook", "__unhook", "__raise", "__super",
        "__interface", "__identifier", "__if_exists", "__if_not_exists", "__noop", "__assume", "__alignof",
        "__uuidof", "__abstract", "__sealed", "__single_inheritance", "__multiple_inheritance",
        "__virtual_inheritance", "__nullptr", "__wchar_t", "__pragma",
        // GCC / Clang
        "__asm__", "__attribute__", "__attribute", "__typeof__", "__typeof", "__extension__", "__real__",
        "__imag__", "__label__", "__alignof__", "__restrict__", "__inline__", "__volatile__", "__const",
        "__const__", "__signed", "__signed__", "__thread", "__auto_type", "__builtin_va_list", "__complex__",
        "__decltype", "__null", "__int128", "__float128", "__bf16", "__fp16",
        // C keywords and predefined macros reachable from a C++ translation unit
        "_Bool", "_Complex", "_Imaginary", "_Alignas", "_Alignof", "_Atomic", "_Generic", "_Noreturn",
        "_Static_assert", "_Thread_local", "_Pragma", "__func__", "__FUNCTION__", "__PRETTY_FUNCTION__",
        "__FUNCSIG__", "__FUNCDNAME__", "__LINE__", "__FILE__", "__DATE__", "__TIME__", "__COUNTER__",
        "__cplusplus", "__STDC__", "__VA_ARGS__", "__VA_OPT__", "__has_include", "__has_cpp_attribute",
        "__has_attribute", "__has_builtin", "__has_feature",
        // Locals that emitted loops and comprehensions declare around the program's own expressions
        "__result", "__list_src", "__gen_src", "__iter_src", "__it", "__i", "__li", "__lb", "__ln", "__e",
        "__rstart", "__rstop", "__rend", "__rstep",
    };
    // The C type names emitted code spells unqualified: a variable or a field of that name would hide the type from
    // the rest of its scope (`int64_t int64_t = ...; int64_t x = ...;`).
    static const std::set<std::string> c_type_names = {
        "int8_t", "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t",
        "intptr_t", "uintptr_t", "intmax_t", "uintmax_t", "size_t", "ptrdiff_t",
    };
    // Macro families every C++ library or SDK release adds to (tools/gen_reserved_macros.py leaves them out).
    const auto in_macro_family = [&](std::string_view prefix) { return name.compare(0, prefix.size(), prefix) == 0; };
    if (cpp_keywords.count(name) || c_type_names.count(name) || in_macro_family("_LIBCPP_") ||
        in_macro_family("__libcpp_") || in_macro_family("_GLIBCXX_") || in_macro_family("__glibcxx_") ||
        in_macro_family("MAC_OS_") ||
        std::binary_search(std::begin(kReservedMacros), std::end(kReservedMacros), std::string_view(name))) {
        return name + "_npy7";
    }
    return name;
}

std::string module_path_slashes(const std::string& dotted_name) {
    std::string out = dotted_name;
    for (char& c : out) {
        if (c == '.') c = '/';
    }
    return out;
}

namespace {
bool is_root_module(const std::string& dotted_name) {
    return dotted_name.find('.') == std::string::npos;
}
}  // namespace

std::string module_header_relpath(const std::string& dotted_name) {
    if (is_root_module(dotted_name)) {
        return dotted_name + "/__init__.h";
    }
    return module_path_slashes(dotted_name) + ".h";
}

std::string module_source_relpath(const std::string& dotted_name) {
    if (is_root_module(dotted_name)) {
        return dotted_name + "/__init__.cpp";
    }
    return module_path_slashes(dotted_name) + ".cpp";
}

std::string module_own_header_include(const std::string& dotted_name) {
    std::string path = module_header_relpath(dotted_name);
    auto slash = path.find_last_of('/');
    return path.substr(slash + 1);
}

std::string library_identifier(const std::string& library_name) {
    std::string id;
    for (char c : library_name) {
        id += (std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '_') ? c : '_';
    }
    return id;
}

std::string library_api_macro(const std::string& library_name) { return "NATPY_API_" + library_identifier(library_name); }

std::string library_api_prologue(const std::string& library_name) {
    const std::string api = library_api_macro(library_name);
    const std::string suffix = library_identifier(library_name);
    return "#if !defined(" + api + ")\n#if defined(NATPY_BUILDING_" + suffix + ")\n#define " + api +
           " NATPY_DSO_EXPORT\n#elif defined(NATPY_SHARED_" + suffix + ")\n#define " + api +
           " NATPY_DSO_IMPORT\n#else\n#define " + api + "\n#endif\n#endif\n";
}

std::string module_namespace(const std::string& dotted_name) {
    std::string out = "NatPy";
    for (const std::string& part : split_dotted(dotted_name)) {
        out += "::" + cpp_namespace_part(part);
    }
    return out;
}

std::string with_short_module_names(std::string text, const natpy::sema::ResolvedInterface& iface,
                                    const std::map<std::string, natpy::sema::ResolvedInterface>& all_interfaces) {
    std::set<std::string> roots{"rt"};
    std::set<std::string> nested;  // what a namespace, class or type parameter on the way to the root one may be called
    auto add_params = [&](const std::vector<natpy::sema::ResolvedTypeParam>& params) {
        for (const natpy::sema::ResolvedTypeParam& param : params) nested.insert(cpp_safe_identifier(param.name));
    };
    for (const auto& [name, cls] : iface.classes) {
        nested.insert(cpp_safe_identifier(name));
        add_params(cls.type_params);
        for (const natpy::sema::ResolvedFunction& method : cls.methods) add_params(method.type_params);
    }
    for (const auto& [_, function] : iface.functions) add_params(function.type_params);
    for (const auto& [name, _] : iface.symbol_table) nested.insert(cpp_safe_identifier(name));  // `using` aliases
    auto split = [&](const std::string& module) {
        size_t from = 0;
        for (size_t dot = module.find('.'); from <= module.size(); dot = module.find('.', from)) {
            const size_t end = std::min(dot, module.size());
            (from == 0 ? roots : nested).insert(cpp_safe_identifier(module.substr(from, end - from)));
            from = end + 1;
        }
    };
    split(iface.dotted_name);
    for (const auto& [module, _] : all_interfaces) split(module);
    for (const std::string& name : nested) roots.erase(name);
    return drop_redundant_parens(shorten_module_names(text, roots));
}

std::string namespace_open(const std::string& dotted_name) {
    std::ostringstream out;
    out << "namespace " << module_namespace(dotted_name) << " {\n";
    return out.str();
}

std::string namespace_close(const std::string& dotted_name) {
    std::ostringstream out;
    out << "}  // namespace " << module_namespace(dotted_name) << "\n";
    return out.str();
}

std::string qualified_class_name(const TypeId& id, const std::string& current_module, const AnnotationContext* ctx) {
    if (std::optional<std::string> alias = local_import_alias(id.module, id.name, ctx)) return *alias;
    // `str` has a member function named `bytes`, which would hide the class inside `str`'s own body.
    if (id.module == "builtins" && id.name == "bytes") return "NatPy::builtins::bytes";
    // A builtin class (`list`, `dict`, ...) whose bare name this module rebinds with a variable or function of its
    // own (`list: int = 3`): the bare spelling would name that declaration.
    if (id.module.empty() && ctx != nullptr && ctx->own_interface != nullptr &&
        ctx->own_interface->classes.count(id.name) == 0 &&
        (ctx->own_interface->variables.count(id.name) != 0 || ctx->own_interface->functions.count(id.name) != 0)) {
        return "NatPy::builtins::" + id.name;
    }
    if (id.module.empty() || id.module == current_module) {
        return id.name;
    }
    return module_namespace(id.module) + "::" + id.name;
}

namespace {

// The category of a *nested* generic-argument TypeId (a list/dict element type), which carries none: `ctx` looks its
// class up; without one, everything but a primitive counts as a Reference.
// An `IntEnum`/`StrEnum` erases to its underlying primitive at the C++ level
// (value-vs-reference.md §7): no struct is emitted for either, so every
// spelling of one -- a field, a parameter, a return, a nested generic argument
// (`dict[MyInt, bool]` -> `dict<int64_t, bool>`) -- must render as `int`/`str`
// instead. Returns nullopt for anything else, including a plain `Enum`, which
// keeps its own flat struct.
//
// Needs `ctx` to resolve the class; with none, the TypeId falls through
// unchanged and emits the enum's own (never-declared) C++ name, which the C++
// compiler rejects outright. That loud failure is deliberate -- a miss can
// never silently compile into the wrong type.
std::optional<TypeId> erased_enum_underlying(const TypeId& id, const AnnotationContext* ctx) {
    if (id.is_type_param) return std::nullopt;
    // The bare `IntEnum`/`StrEnum` base used as a type: no class declares it
    // (sema/types.cpp's marker), so it never resolves below -- but it names
    // exactly the erased family, so it erases the same way and needs no ctx.
    if (id.module.empty() && (id.name == "IntEnum" || id.name == "StrEnum")) {
        TypeId out = id.name == "IntEnum" ? TypeId{"", "int", {}} : TypeId{"builtins", "str", {}};
        out.nullable = id.nullable;
        return out;
    }
    const natpy::sema::ClassInterface* ci = ctx != nullptr ? find_class_interface(id, *ctx) : nullptr;
    if (ci == nullptr || !natpy::sema::is_erased_enum_kind(ci->enum_kind)) return std::nullopt;
    TypeId out = ci->enum_kind == natpy::sema::EnumKind::IntEnum ? TypeId{"", "int", {}}
                                                                 : TypeId{"builtins", "str", {}};
    out.nullable = id.nullable;
    return out;
}

// `id` with every erased enum anywhere inside it replaced by its underlying
// primitive -- the top-level type and, recursively, every generic argument.
TypeId erase_enums_in(const TypeId& id, const AnnotationContext* ctx) {
    if (std::optional<TypeId> under = erased_enum_underlying(id, ctx)) return *under;
    if (id.args.empty()) return id;
    TypeId out = id;
    for (TypeId& a : out.args) a = erase_enums_in(a, ctx);
    return out;
}

// `type` with every erased enum inside it replaced, or nullopt when it holds
// none (the overwhelmingly common case, so callers pay one lookup and return).
// The category is re-derived from the underlying primitive, since a StrEnum's
// own nominal Value category is not what `Ref<str>` storage needs.
std::optional<ResolvedType> erase_enum_resolved_type(const ResolvedType& type, const AnnotationContext* ctx);
TypeCategory guess_category_of(const TypeId& id, const AnnotationContext* ctx);

std::optional<ResolvedType> erase_enum_resolved_type(const ResolvedType& type, const AnnotationContext* ctx) {
    if (ctx == nullptr || type.is_type_param || type.is_native_cpp) return std::nullopt;
    TypeId erased = erase_enums_in(type.id, ctx);
    if (canonical_type_id(erased) == canonical_type_id(type.id)) return std::nullopt;
    ResolvedType out = type;
    out.id = erased;
    out.category = guess_category_of(erased, ctx);
    return out;
}

TypeCategory guess_category_of(const TypeId& id, const AnnotationContext* ctx) {
    if (id.module.empty() && (id.name == "int" || id.name == "float" || id.name == "bool")) return TypeCategory::Value;
    if (const natpy::sema::ClassInterface* ci = ctx != nullptr ? find_class_interface(id, *ctx) : nullptr) {
        // An erased enum carries its underlying primitive's category, not
        // is_value_type's answer: a StrEnum is a `Ref<str>` (Reference)
        // even though every enum is nominally a value type.
        if (natpy::sema::is_erased_enum_kind(ci->enum_kind)) {
            return ci->enum_kind == natpy::sema::EnumKind::IntEnum ? TypeCategory::Value : TypeCategory::Reference;
        }
        return ci->is_value_type ? TypeCategory::Value : TypeCategory::Reference;
    }
    return TypeCategory::Reference;
}

// Builds the ResolvedType this file's various nested-generic-arg call sites
// need to spell a TypeId::args entry via cpp_storage_type -- category via
// guess_category_of's own best-effort guess, except when `id` itself is a
// bracketed type parameter (`T`, generics.md §3, e.g. the `T` inside a
// generic function's own `list[T]` parameter): TypeId::is_type_param
// survives into nested positions (see types.h's comment on that field)
// precisely so this constructor can recover it here and route through
// cpp_storage_type's own is_type_param bare-rendering, instead of
// mis-wrapping an opaque `T` as `Ref<T>`.
ResolvedType nested_resolved_type(const TypeId& id, const AnnotationContext* ctx) {
    return ResolvedType{id, guess_category_of(id, ctx), id.nullable, false, id.is_type_param};
}

// Builds the bare (unwrapped) inner type name for a resolved type -- the
// thing that goes inside `Ref<...>` / `NullableRef<...>` / `std::optional<
// ...>`, or stands alone for a value type. Container element args are
// recovered from TypeId::args (see type_mapping.h's header comment on the
// nested-nullability blind spot of this path).
std::string bare_inner_from_type_id(const TypeId& id, TypeCategory category, const std::string& current_module,
                                   const AnnotationContext* ctx);

std::string bare_inner_from_type_id(const TypeId& id, TypeCategory category, const std::string& current_module,
                                   const AnnotationContext* ctx) {
    if (std::optional<TypeId> under = erased_enum_underlying(id, ctx)) {
        return bare_inner_from_type_id(*under, guess_category_of(*under, ctx), current_module, ctx);
    }
    // `list`/`dict`/`set`/`frozenset`/`bytearray`/`bytes` are real stdlib
    // classes (natpy_stdlib/builtins.py, module "builtins") with real
    // (generic or non-generic) `ClassInterface`s, so `TypeId{"builtins",
    // "list"/.../"bytes", [args if any]}` falls straight through to the
    // generic-class-instantiation fallback at the bottom of this function
    // (`qualified_class_name(id, current_module) + render_generic_args(id,
    // current_module)` -- an empty `render_generic_args` result for the
    // non-generic `bytearray`/`bytes`), exactly like any other user-defined
    // class (generic `Box[T]` or plain `Foo`) -- no special case needed.
    if (id.module.empty() && id.name == "object") return "NatPy::rt::object";
    // The flat/erased `type` value -- provided by the runtime library
    // (`NatPy::rt::type`, object.h), not by natpy_stdlib/builtins.py, so
    // there is no `ClassInterface` to fall through to for it. Checker.cpp
    // spells its TypeId two ways depending on origin: `resolve_name`'s bare
    // annotation form leaves `module` empty (matching `object` above), while
    // `type(x)`/`.__class__` value-producing sites (type_value_type_for)
    // spell it `{"builtins", "type", {}}` -- both name the same runtime
    // singleton, so both are matched here.
    if ((id.module.empty() || id.module == "builtins") && id.name == "type" && id.args.empty()) {
        return "NatPy::rt::type";
    }
    // The concrete, parametrized `type[C]` value (checker.cpp's
    // type_value_type_for -- a bare class name, or a `type[C]`-annotated
    // variable) -- unlike the flat/erased `type` above (zero args, matched
    // just above and resolved directly to `NatPy::rt::type`), `type` itself
    // is not a class template, so a non-empty `id.args` here must NOT be
    // rendered as `NatPy::rt::type<...>` (an undefined template
    // instantiation). Instead it names the concrete nested `<Class>::type`
    // descriptor (emit_header.cpp's emit_type_descriptor) -- the type a
    // `type[C]`-typed variable's C++ storage must carry so its property data
    // members are reachable.
    if (id.module == "builtins" && id.name == "type" && id.args.size() == 1) {
        const TypeId& cls_id = id.args[0];
        // `type[T]` for a bracketed type parameter: `T::type_npy7` is a
        // dependent name that does not exist -- at every call site `T` is
        // deduced as the whole `Ref<Concrete::type_npy7>` handle, exactly
        // like an ordinary bare `x: T` parameter. Spell it as plain `T` so the parameter still
        // takes part in template argument deduction.
        if (cls_id.is_type_param) return cls_id.name + "__desc";
        // `int`, `float` and `bool` have no class of their own: their value is the plain `type`.
        if (cls_id.module.empty() && natpy::sema::is_builtin_primitive_name(cls_id.name)) return "NatPy::rt::type";
        return (mentions_type_param(cls_id) ? "typename " : "") + qualified_class_name(cls_id, current_module, ctx) +
               render_generic_args(cls_id, current_module, ctx) + "::type_npy7";
    }
    // Seven runtime-library exception classes (`exceptions.md` §5 -- real,
    // hand-written `Exception` subclasses in runtime/include/natpy_rt/
    // exceptions.h, not redeclared in natpy_stdlib/builtins.py). Same
    // identity-first rationale as `str`/`object` above: a user module
    // declaring its own `class ValueError:` (ordinary reference-type class,
    // not inheriting the real one) resolves first to the user module's
    // version (via `qualified_class_name`'s `id.module == current_module`
    // branch returning the bare user-class name) and only the empty-
    // module fallback below reaches this hardcoded-by-spelling mapping.
    // See AGENTS.md's "identity, not spelling for compiler-hardcoded type
    // names" rule.
    if (id.module.empty() && natpy::sema::is_builtin_exception_name(id.name)) {
        return "NatPy::rt::" + id.name;
    }
    (void)category;
    // Anything else reaching here with non-empty args is a user-defined
    // generic class instantiation (`Box[int]`, generics.md §4) -- every
    // builtin generic-shaped name (list/dict/set/frozenset/Callable/tuple)
    // is intercepted by name above/in cpp_storage_type before this fallback
    // is ever reached, so a non-empty `id.args` here can only mean a real
    // C++ class template's own template-argument list.
    return qualified_class_name(id, current_module, ctx) + render_generic_args(id, current_module, ctx);
}

}  // namespace

// Renders `<Arg0Cpp, Arg1Cpp, ...>` for a generic TypeId's args, each spelled
// via cpp_storage_type (mirrors std_function_type/std_tuple_type's own
// nested-arg rendering) -- empty string when `id.args` is empty. Shared by
// the generic-class instantiation rendering paths above and exported so
// emit_source.cpp can instantiate a generic class's synthesized descriptor/
// type accessor at a concretely-typed use site (`A[int].age` / `type(a)`).
// Declared in type_mapping.h (external linkage -- deliberately NOT in the
// anonymous namespace, unlike bare_inner_from_type_id, because it is used
// across translation units).
std::string render_generic_args(const TypeId& id, const std::string& current_module,
                                 const AnnotationContext* ctx) {
    if (id.args.empty()) return "";
    std::string joined;
    for (size_t i = 0; i < id.args.size(); ++i) {
        if (i != 0) joined += ", ";
        joined += cpp_storage_type(nested_resolved_type(id.args[i], ctx), current_module, ctx);
    }
    return "<" + joined + ">";
}

namespace {
// `Callable[[A, B], R]` -> `std::function<R(A, B)>` from the ResolvedType
// (mapping-tables.md's Callable routing; TypeId::args flattens to
// [ArgTypeIds..., ReturnTypeId] -- see sema/types.cpp's resolve_subscript).
std::string std_function_type(const TypeId& id, const std::string& current_module, const AnnotationContext* ctx) {
    std::string ret_t = "void";
    std::string joined;
    if (!id.args.empty()) {
        const TypeId& ret_id = id.args.back();
        // `-> None` (e.g. `Callable[[I, S], None]`, the shape of _Property[I, V, S]'s
        // `fset`/`fdel` fields): TypeId carries no "none marker" of its own
        // (nested_resolved_type always sets is_none_marker=false), so it must
        // be recognized by identity here, exactly like an ordinary function's
        // `returns_none` is checked separately from its ResolvedType.
        bool ret_is_none = ret_id.module.empty() && ret_id.name == "None";
        // `ctx` threaded through (like std_tuple_type) so guess_category_of
        // can see a `@value_type` arg -- without it a value-type parameter
        // (`Callable[[Vector2I], None]`) is mis-categorized Reference and
        // rendered `Ref<Vector2I>`, which no `void(Vector2I)` function matches.
        ret_t = ret_is_none ? "void" : cpp_storage_type(nested_resolved_type(ret_id, ctx), current_module, ctx);
        for (size_t i = 0; i + 1 < id.args.size(); ++i) {
            if (i != 0) joined += ", ";
            joined += cpp_storage_type(nested_resolved_type(id.args[i], ctx), current_module, ctx);
        }
    }
    return "NatPy::rt::Function<" + ret_t + "(" + joined + ")>";
}
}  // namespace

// `tuple[T0, ..., Tn]` -> `std::tuple<T0, ..., Tn>` (tuple.md §2 / operators-
// dunders.md §6's "Multi-dimensional subscripting" -- a std::tuple argument
// to __getitem__/__setitem__ is spelled bare, never `Ref<...>`-wrapped, so
// this is intercepted before the category-based Value/Reference switch
// below, the same way Callable is).
std::string std_tuple_type(const TypeId& id, const std::string& current_module, const AnnotationContext* ctx) {
    std::string joined;
    for (size_t i = 0; i < id.args.size(); ++i) {
        if (i != 0) joined += ", ";
        joined += cpp_storage_type(nested_resolved_type(id.args[i], ctx), current_module, ctx);
    }
    return "std::tuple<" + joined + ">";
}

// Renders a native C++ type (cython.* / cython.libcpp.*) to its C++ spelling.
std::string cpp_native_storage_type(const ResolvedType& type, const std::string& current_module,
                                    const AnnotationContext* ctx) {
    const TypeId& id = type.id;
    // Use the sema table for all virtual module type lookups.
    const sema::NativeTypeInfo* nti = sema::find_native_type(id.module, id.name);
    if (nti == nullptr) return "NatPy::rt::object";

    // pointer[T] -> T*
    if (nti->kind == sema::NativeKind::Pointer) {
        if (!id.args.empty()) {
            return cpp_storage_type(nested_resolved_type(id.args[0], ctx), current_module, ctx) + "*";
        }
        return "void*";
    }
    // libcpp containers and iterators: render args in template brackets
    if (nti->is_template()) {
        auto render_args = [&]() -> std::string {
            if (id.args.empty()) return "";
            std::string joined;
            for (size_t i = 0; i < id.args.size(); ++i) {
                if (i != 0) joined += ", ";
                joined += cpp_storage_type(nested_resolved_type(id.args[i], ctx), current_module, ctx);
            }
            return "<" + joined + ">";
        };
        std::string args = render_args();
        if (id.name == "vector") return "std::vector" + args;
        if (id.name == "vector_iterator") return "std::vector" + args + "::iterator";
        if (id.name == "unordered_map") return "std::unordered_map" + args;
        if (id.name == "unordered_map_iterator") return "std::unordered_map" + args + "::iterator";
        if (id.name == "unordered_set") return "std::unordered_set" + args;
        if (id.name == "unordered_set_iterator") return "std::unordered_set" + args + "::iterator";
    }
    // All other primitives (cython.int, cython.libc.stdint.uint8_t, etc.)
    return nti->cpp_type;
}

std::string cpp_storage_type(const ResolvedType& type, const std::string& current_module,
                             const AnnotationContext* ctx) {
    // A value whose only type is `None` (`x = None` with nothing else assigned, `None or None`) is
    // held as an always-null `object | None`: that is what it prints, compares and boxes as.
    if (type.is_none_marker) return "NatPy::rt::NullableRef<NatPy::rt::object>";
    if (std::optional<ResolvedType> erased = erase_enum_resolved_type(type, ctx)) {
        return cpp_storage_type(*erased, current_module, ctx);
    }
    if (type.is_generator) {
        // A generator-call result (control-flow.md §3, types.h's comment on
        // ResolvedType::is_generator) -- `type` itself already describes
        // the element type T, so wrap the very same ResolvedType (flag
        // cleared, to avoid infinite recursion) in `GeneratorImpl<...>`
        // (the hand-written RT coroutine-handle type, generator.h) rather
        // than going through the ordinary Ref<T>/std::optional<T> rules
        // below. Not `Generator<T>` -- that name is natpy_stdlib/
        // builtins.py's Python-visible wrapper class (a real `Iterator[T]`),
        // never what a coroutine's own C++ return type is.
        ResolvedType elem = type;
        elem.is_generator = false;
        return "NatPy::rt::GeneratorImpl<" + cpp_storage_type(elem, current_module, ctx) + ">";
    }
    if (type.is_type_param) {
        // An opaque bracketed type parameter (`T`, generics.md §3): rendered
        // bare everywhere -- never Ref<T>/std::optional<T>-wrapped -- since
        // the caller's own concrete substitution already carries whatever
        // wrapping it needs; wrapping again here would double up.
        //
        // A *locally* nullable type param (`T | None` written inside the
        // generic body itself, e.g. functools.reduce's `initial: T | None`)
        // is the one exception: nothing about T's own substitution supplies
        // that extra nullability, so it needs an explicit wrapper here.
        // `Nullable<T>` (object.h) is that wrapper: it resolves to exactly
        // the storage T's own category already uses (`NullableRef<U>` for a
        // Reference substitution, `std::optional<U>` for a Value one), and
        // is idempotent, so a nullable type argument collapses to one layer
        // the way Python's own `Optional[Optional[X]]` does (generics.md §7).
        if (type.nullable) return "NatPy::rt::Nullable<" + type.id.name + ">";
        return type.id.name;
    }
    // Native C++ types (cython.* / cython.libcpp.*): render directly.
    if (type.is_native_cpp || is_native_cpp_module(type.id.module)) {
        const std::string native = cpp_native_storage_type(type, current_module, ctx);
        return type.nullable ? "std::optional<" + native + ">" : native;
    }
    if (type.id.module.empty() && type.id.name == "Callable") {
        std::string fn = std_function_type(type.id, current_module, ctx);
        return type.nullable ? "std::optional<" + fn + ">" : fn;
    }
    if (type.id.module.empty() && type.id.name == "tuple") {
        std::string t = std_tuple_type(type.id, current_module, ctx);
        return type.nullable ? "std::optional<" + t + ">" : t;
    }
    if (type.category == TypeCategory::Value) {
        if (type.id.module.empty() && type.id.name == "int") {
            return type.nullable ? "std::optional<int64_t>" : "int64_t";
        }
        if (type.id.module.empty() && type.id.name == "float") {
            return type.nullable ? "std::optional<double>" : "double";
        }
        if (type.id.module.empty() && type.id.name == "bool") {
            return type.nullable ? "std::optional<bool>" : "bool";
        }
        // A @value_type dataclass (possibly a generic one, `@value_type
        // class Box[T]:` instantiated as `Box[int]`).
        std::string bare = qualified_class_name(type.id, current_module, ctx) + render_generic_args(type.id, current_module, ctx);
        return type.nullable ? "std::optional<" + bare + ">" : bare;
    }
    // Reference or Interface category.
    std::string inner = bare_inner_from_type_id(type.id, type.category, current_module, ctx);
    return type.nullable ? "NatPy::rt::NullableRef<" + inner + ">" : "NatPy::rt::Ref<" + inner + ">";
}

std::string bare_reference_inner_type(const ResolvedType& type, const std::string& current_module,
                                      const AnnotationContext* ctx) {
    if (type.is_type_param) return type.id.name;
    return bare_inner_from_type_id(type.id, type.category, current_module, ctx);
}

std::optional<std::string> cpp_aggregate_param_type(const ResolvedType& type, ParamPassing passing,
                                                     const std::string& current_module, const AnnotationContext* ctx) {
    if (!natpy::sema::is_aggregate_param_type(type) || erase_enum_resolved_type(type, ctx).has_value()) {
        return std::nullopt;
    }
    const bool is_tuple = type.id.module.empty() && type.id.name == "tuple";
    if (is_tuple && passing == ParamPassing::ConstRef) {
        return "const " + cpp_storage_type(type, current_module, ctx) + "&";
    }
    if (!is_tuple && passing == ParamPassing::ByValue) return cpp_storage_type(type, current_module, ctx);
    return std::nullopt;  // the type's own passing(): cpp_param_type spells it
}

std::string cpp_param_type_by_rule(const ResolvedType& type, const std::string& current_module,
                                   const AnnotationContext& ctx) {
    natpy::sema::ClassLookup lookup = [&](const TypeId& id) { return find_class_interface(id, ctx); };
    ParamPassing passing =
        natpy::sema::aggregate_param_passing(type, /*in_generator=*/false, lookup).value_or(type.passing());
    if (std::optional<std::string> agg = cpp_aggregate_param_type(type, passing, current_module, &ctx)) return *agg;
    return cpp_param_type(type, current_module, &ctx);
}

std::string cpp_param_type(const ResolvedType& type, const std::string& current_module,
                           const AnnotationContext* ctx) {
    if (std::optional<ResolvedType> erased = erase_enum_resolved_type(type, ctx)) {
        return cpp_param_type(*erased, current_module, ctx);
    }
    if (type.is_generator) return cpp_storage_type(type, current_module, ctx);  // Generator<T> is move-only; pass as-is
    if (type.is_type_param) return cpp_storage_type(type, current_module, ctx);  // see cpp_storage_type's matching comment
    if (type.is_native_cpp || is_native_cpp_module(type.id.module)) {
        // cython.*/cython.libcpp.* types (e.g. vector[T]) aren't NatPy-declared
        // classes -- qualified_class_name below would mis-namespace them (see
        // cpp_storage_type's matching is_native_cpp branch). passing() still
        // reports ConstRef for these (Value category, non-builtin-primitive
        // name), so this must win over the switch below. A numeric scalar and a pointer pass by value.
        if (!native_scalar_cpp_type(type).empty() || (type.id.module == "cython" && type.id.name == "pointer")) return cpp_storage_type(type, current_module, ctx);
        return "const " + cpp_storage_type(type, current_module, ctx) + "&";
    }
    switch (type.passing()) {
        case ParamPassing::ByValue:
            return cpp_storage_type(type, current_module, ctx);
        case ParamPassing::OptionalValue:
            return cpp_storage_type(type, current_module, ctx);
        case ParamPassing::Ref:
            return cpp_storage_type(type, current_module, ctx);
        case ParamPassing::NullableRef:
            return cpp_storage_type(type, current_module, ctx);
        case ParamPassing::ConstRef: {
            std::string bare = qualified_class_name(type.id, current_module, ctx) + render_generic_args(type.id, current_module, ctx);
            return "const " + bare + "&";
        }
    }
    return cpp_storage_type(type, current_module, ctx);
}

namespace {

const natpy::sema::ClassInterface* find_class_interface_anywhere(const std::string& module, const std::string& name,
                                                                   const AnnotationContext& ctx) {
    if (ctx.own_interface != nullptr && module == ctx.own_interface->dotted_name) {
        auto it = ctx.own_interface->classes.find(name);
        if (it != ctx.own_interface->classes.end()) return &it->second;
    }
    if (ctx.all_interfaces == nullptr) return nullptr;
    auto mit = ctx.all_interfaces->find(module);
    if (mit != ctx.all_interfaces->end()) {
        auto cit = mit->second.classes.find(name);
        if (cit != mit->second.classes.end()) return &cit->second;
    }
    return nullptr;
}

// The module that declares the class named `name` here, and its name there; nullopt when this module names none.
std::optional<natpy::sema::SymbolEntry> resolve_class_name(const std::string& name, const AnnotationContext& ctx) {
    const ResolvedInterface& own = *ctx.own_interface;
    const auto found = own.symbol_table.find(name);
    if (found == own.symbol_table.end()) {
        if (find_class_interface_anywhere("builtins", name, ctx) == nullptr) return std::nullopt;
        return natpy::sema::SymbolEntry{"builtins", name};
    }
    const natpy::sema::SymbolEntry& entry = found->second;
    // Anything else of this module that takes a builtin class's name (`list: int = 3`) is not a class: a type
    // spelled `list[...]` still names the builtin one (CPython evaluates annotations lazily).
    if (entry.module == own.dotted_name && own.classes.count(entry.name) == 0)
        return natpy::sema::SymbolEntry{"builtins", name};
    return entry;
}

}  // namespace

std::string qualified_generic_class_name(const std::string& name, const AnnotationContext& ctx) {
    if (ctx.own_interface == nullptr) return name;
    const std::optional<natpy::sema::SymbolEntry> found = resolve_class_name(name, ctx);
    if (!found.has_value()) return name;
    const natpy::sema::SymbolEntry& origin = *found;
    if (origin.module == ctx.own_interface->dotted_name) return origin.name;
    if (std::optional<std::string> alias = local_import_alias(origin.module, origin.name, &ctx)) {
        return *alias;
    }
    return module_namespace(origin.module) + "::" + origin.name;
}

const natpy::sema::ClassInterface* find_class_interface(const TypeId& id, const AnnotationContext& ctx) {
    return find_class_interface_anywhere(id.module, id.name, ctx);
}

bool base_holds_field(const natpy::sema::ClassInterface& ci, const std::string& name, const AnnotationContext& ctx) {
    std::vector<const natpy::sema::ClassInterface*> pending{&ci};
    for (size_t i = 0; i < pending.size(); ++i) {
        for (const natpy::sema::ResolvedBase& b : pending[i]->bases) {
            const natpy::sema::ClassInterface* base = find_class_interface(b.id, ctx);
            if (base == nullptr) continue;
            for (const natpy::sema::ResolvedField& f : base->fields) {
                if (f.name == name) return true;
            }
            pending.push_back(base);
        }
    }
    return false;
}

bool descriptor_is_erased(const natpy::sema::ClassInterface& ci, const AnnotationContext& ctx) {
    return natpy::sema::class_descriptor_is_erased(
        ci, [&](const TypeId& id) { return find_class_interface(id, ctx); });
}

// Best-effort classification of a *nested* generic-argument TypeId (a list/
// dict element type reached only through TypeId::args, never through a raw
// annotation AST) -- the TypeId-only counterpart of guess_category_of above.
// Nullability comes from the TypeId's own `nullable` flag.
natpy::sema::ResolvedType classify_nested_type_id(const TypeId& id, const AnnotationContext& ctx) {
    natpy::sema::ResolvedType rt;
    rt.id = id;
    rt.nullable = id.nullable;
    rt.is_type_param = id.is_type_param;  // see types.h's comment: survives into nested arg positions
    if (id.module.empty()) {
        rt.category = (id.name == "int" || id.name == "float" || id.name == "bool") ? natpy::sema::TypeCategory::Value
                                                                                       : natpy::sema::TypeCategory::Reference;
        return rt;
    }
    const natpy::sema::ClassInterface* ci = find_class_interface(id, ctx);
    rt.category = ci != nullptr ? ci->category : natpy::sema::TypeCategory::Reference;
    return rt;
}

natpy::sema::ResolvedType substitute_type_params(const natpy::sema::ResolvedType& t,
                                                 const std::vector<natpy::sema::ResolvedTypeParam>& params,
                                                 const std::vector<TypeId>& args, const AnnotationContext& ctx) {
    return natpy::sema::substitute_type_params(t, params, args, [&ctx](const TypeId& id) { return classify_nested_type_id(id, ctx); });
}

namespace {
bool is_builtin_iterator_type_impl(const TypeId& id, const AnnotationContext& ctx, std::set<std::string>& visited) {
    if (id.module == "builtins" && id.name == "_Iterator") return true;
    std::string key = id.module + ":" + id.name;
    if (visited.count(key) != 0) return false;
    visited.insert(key);
    const natpy::sema::ClassInterface* ci = find_class_interface(id, ctx);
    if (ci == nullptr) return false;
    for (const natpy::sema::ResolvedBase& b : ci->bases) {
        if (is_builtin_iterator_type_impl(b.id, ctx, visited)) return true;
    }
    return false;
}
}  // namespace

// True iff `id` names natpy_stdlib/builtins.py's own `Iterator[T]` class, or
// any class that (recursively, through its bases) inherits it -- identity
// check (module + name), not spelling (AGENTS.md's "identity, not
// spelling" rule). Used by emit_source.cpp's general/protocol-based for-loop
// lowering: when the iterated expression's static type already satisfies
// this (e.g. `for x in cd.__iter__():` where `cd.__iter__()` -- a
// generator-shaped override wrapped in `Generator[T]`, see
// emit_header.cpp's emit_generator_adapter -- already returns a real
// `Ref<Iterator[T]>`), the loop drives `__next__`/`__value__` on that value
// directly instead of first calling `.__iter__()` on it. `Iterator[T]`
// does override `__iter__` to `return self` (the standard CPython idiom,
// compiled via emit_source.cpp's `self`-as-value lowering to
// `natpy_self_ref(this)`, see object.h), so calling `.__iter__()` here
// would work correctly too -- this fast path is purely a performance
// optimization (skips one redundant virtual call + Ref construction) kept
// independently of that, not a workaround for a codegen gap.
bool is_builtin_iterator_type(const TypeId& id, const AnnotationContext& ctx) {
    std::set<std::string> visited;
    return is_builtin_iterator_type_impl(id, ctx, visited);
}

// See type_mapping.h's doc comment.
bool is_builtin_list_type(const TypeId& id) {
    return is_builtins_module(id.module) && id.name == "list";
}

namespace {
bool is_builtin_exception_id(const TypeId& id) {
    return id.module.empty() && natpy::sema::is_builtin_exception_name(id.name);
}
}  // namespace

bool is_exception_derived_class(const natpy::sema::ClassInterface& ci, const AnnotationContext& ctx) {
    for (const natpy::sema::ResolvedBase& b : ci.bases) {
        if (is_builtin_exception_id(b.id)) return true;
        const natpy::sema::ClassInterface* bci = find_class_interface_anywhere(b.id.module, b.id.name, ctx);
        if (bci != nullptr && is_exception_derived_class(*bci, ctx)) return true;
    }
    return false;
}

bool exception_ctor_is_builtin(const natpy::sema::ClassInterface& ci, const AnnotationContext& ctx) {
    const natpy::sema::ClassInterface* c = &ci;
    while (c != nullptr) {
        if (c->dataclass.present || c->bases.empty()) return false;
        for (const natpy::sema::ResolvedFunction& m : c->methods) {
            if (m.name == "__init__") return false;
        }
        if (is_builtin_exception_id(c->bases[0].id)) return true;
        c = find_class_interface_anywhere(c->bases[0].id.module, c->bases[0].id.name, ctx);
    }
    return false;
}

bool dataclass_init_is_method(const natpy::sema::ClassInterface& ci, const AnnotationContext& ctx) {
    return natpy::sema::dataclass_init_is_method(ci, [&](const TypeId& id) { return find_class_interface(id, ctx); });
}

std::vector<natpy::sema::ResolvedField> collect_value_type_fields(const natpy::sema::ClassInterface& ci,
                                                                    const AnnotationContext& ctx) {
    return natpy::sema::dataclass_fields(
        ci, [&ctx](const natpy::sema::TypeId& id) { return find_class_interface_anywhere(id.module, id.name, ctx); });
}

namespace {

// `escape_high` distinguishes the two literal kinds this file emits. In a
// narrow `"..."` literal each escape denotes one byte, so escaping the raw
// UTF-8 bytes is both safe and desirable. In a `U"..."` literal each escape
// denotes one whole char32_t, so `U"\303\251"` would be two code units
// (0xC3, 0xA9) instead of the single code point U+00E9 -- the UTF-8 bytes
// must reach the C++ compiler raw so its source-charset decoding assembles
// them.
std::string render_string_literal_impl(const std::string& value) {
    std::string out = "\"";
    for (char c : value) {
        unsigned char uc = static_cast<unsigned char>(c);
        switch (c) {
            case '"':
                out += "\\\"";
                break;
            case '\\':
                out += "\\\\";
                break;
            case '\n':
                out += "\\n";
                break;
            case '\t':
                out += "\\t";
                break;
            case '\r':
                out += "\\r";
                break;
            default:
                // C0 controls, DEL and (when `escape_high`) non-ASCII bytes
                // become fixed-3-digit octal escapes. Octal escapes are
                // capped at 3 digits by the C++ grammar, so a following
                // literal digit can never be maximal-munched into the escape
                // (`"\303\2510"` is three escapes then "0"); `\xc3` has no
                // such cap and would swallow the digit. Escaping every byte
                // this way also makes the emitted `.cpp` pure ASCII, so the
                // literal's value does not depend on the host compiler's
                // input charset.
                if (uc < 0x20 || uc == 0x7f || uc >= 0x80) {
                    char buf[5];
                    std::snprintf(buf, sizeof(buf), "\\%03o", static_cast<unsigned int>(uc));
                    out += buf;
                } else {
                    out += c;
                }
        }
    }
    out += "\"";
    return out;
}

}  // namespace

std::string exception_family_cpp_type(const TypeId& id) {
    return "NatPy::rt::NatpyExceptionFamily<NatPy::rt::natpy_type_hash(" + render_string_literal(id.module + "." + id.name) +
           ")>";
}

std::string render_string_literal(const std::string& value) {
    return render_string_literal_impl(value);
}

std::string render_static_str_literal(const std::string& value) {
    return "NatPy::rt::natpy_text(" + render_string_literal(value) + ")";
}

// The longest literal named by its own text: it is part of the instantiation's mangled name.
constexpr size_t kMostNamed = 48;

std::string render_shared_str_literal(const std::string& value, const std::string& str_type) {
    if (value.size() <= kMostNamed) return render_string_literal(value) + "_s";
    return "NatPy::rt::natpy_long_literal<" + str_type + ">([] { return " + render_static_str_literal(value) + "; })";
}

std::string render_bytes_literal_expr(const std::string& raw, const std::string& bytes_type) {
    if (raw.size() <= kMostNamed) {
        return "NatPy::rt::natpy_bytes_literal<" + bytes_type + ", " + render_string_literal(raw) + ">()";
    }
    std::string out = "[]() -> const NatPy::rt::Ref<" + bytes_type + ">& { ";
    out += "static const uint8_t __d[] = {";
    for (size_t i = 0; i < raw.size(); ++i) {
        if (i != 0) out += ", ";
        out += std::to_string(static_cast<unsigned>(static_cast<unsigned char>(raw[i])));
    }
    out += "}; ";
    out += "static const auto* const __b = [] { auto* b = new NatPy::rt::Ref<" + bytes_type +
           ">(NatPy::rt::natpy_make_ref<" + bytes_type + ">()); ";
    out += "(*b)->natpy_assign_bytes(__d, " + std::to_string(raw.size()) + "); ";
    return out + "return b; }(); return *__b; }()";
}

std::string render_empty_state(const std::string& storage) {
    if (storage.starts_with("NatPy::rt::Ref<") || storage.starts_with("NatPy::rt::NullableRef<")) return "NatPy::rt::LateInit{}";
    if (storage == "double") return "0.0";
    if (storage == "int64_t") return "0";
    if (storage == "bool") return "false";
    return "NatPy::rt::natpy_late_init_value<" + storage + ">()";
}

std::string render_enum_member(const std::string& enum_class, const std::string& member) {
    const std::string name = cpp_safe_identifier(member);
    return name == "Value" ? enum_class + "(" + enum_class + "::Value::Value)" : enum_class + "::" + name;
}

std::string render_int_literal(int64_t value) {
    // INT64_C expands to the exact-width suffix (`LL` on an LP64 target
    // where int64_t is `long long`, `L` on an LP64 target where it's plain
    // `long`, etc.) so the literal's C++ type always matches int64_t itself
    // rather than the value-dependent default int/long/long long a bare
    // decimal literal would get -- see the header comment on why this
    // matters for generic template-argument deduction specifically.
    return "INT64_C(" + std::to_string(value) + ")";
}

std::string render_double_literal(double value) {
    // The fewest digits that read back as `value`.
    std::string s;
    for (int digits = 15;; ++digits) {
        std::ostringstream out;
        out.precision(digits);
        out << value;
        s = out.str();
        if (std::strtod(s.c_str(), nullptr) == value) break;
    }
    if (s.find('.') == std::string::npos && s.find('e') == std::string::npos) {
        s += ".0";
    }
    return s;
}

std::optional<bool> integer_signedness(const std::optional<ResolvedType>& type) {
    if (!type.has_value() || type->nullable) return std::nullopt;
    if (type->id.module.empty() && type->id.name == "int") return true;
    static const std::set<std::string> kSigned = {"char", "short", "int", "long", "long long", "int8_t",
                                                  "int16_t", "int32_t", "int64_t"};
    static const std::set<std::string> kUnsigned = {"unsigned long", "unsigned long long", "size_t", "uint8_t",
                                                    "uint16_t", "uint32_t", "uint64_t"};
    std::string cpp = native_scalar_cpp_type(type);
    if (kSigned.count(cpp) != 0) return true;
    if (kUnsigned.count(cpp) != 0) return false;
    return std::nullopt;
}

std::string native_scalar_cpp_type(const std::optional<ResolvedType>& type) {
    if (!type.has_value()) return "";
    const sema::NativeTypeInfo* nti = sema::find_native_scalar(type->id);
    return nti != nullptr ? nti->cpp_type : "";
}

std::string render_native_numeric_literal(const natpy::frontend::AstValue& value, const std::string& cpp_type) {
    const bool is_int = value.is_int();
    if (cpp_type == "float" || cpp_type == "double") {
        double d = is_int ? static_cast<double>(value.as_int()) : value.as_double();
        if (cpp_type == "double") return render_double_literal(d);
        // The double rounded to float (what `cython.cast` gives), spelled as its shortest float literal.
        char buf[64];
        auto res = std::to_chars(buf, buf + sizeof(buf), static_cast<float>(d));
        std::string text(buf, res.ptr);
        if (text.find_first_of(".e") == std::string::npos) text += ".0";
        return text + "f";
    }
    // A plain literal in its range is an `int` already.
    if (is_int && cpp_type == "int" && value.as_int() >= 0 && value.as_int() <= std::numeric_limits<int32_t>::max()) {
        return std::to_string(value.as_int());
    }
    if (is_int) return "static_cast<" + cpp_type + ">(" + render_int_literal(value.as_int()) + ")";
    // An integer literal past int64_t, accepted only into an unsigned 64-bit slot it fits.
    return "static_cast<" + cpp_type + ">(UINT64_C(" + value.big_int_digits() + "))";
}

namespace {

// Unary/binary op tokens `constexpr_eligible_final_module_vars` /
// `render_constexpr_initializer` recognize. Kept as the single source of
// truth for both (one map lookup drives both "is this eligible" and "what
// token do I emit"), so the two functions can never drift out of sync about
// which ops qualify. Deliberately excludes Div/FloorDiv/Mod/Pow/MatMult: none
// has a single plain C++ token that reproduces Python's own semantics here
// (FloorDiv/Mod need natpy_ifloordiv's sign correction; Pow has no C++
// operator at all) -- a `Final` constant using one of those still compiles
// fine, just via the ordinary lazy module-var path, not this one.
const std::map<std::string, std::string>& constexpr_binop_tokens() {
    static const std::map<std::string, std::string> tokens = {
        {"Add", "+"}, {"Sub", "-"}, {"Mult", "*"}, {"LShift", "<<"},
        {"RShift", ">>"}, {"BitOr", "|"}, {"BitAnd", "&"}, {"BitXor", "^"},
    };
    return tokens;
}

const std::map<std::string, std::string>& constexpr_unaryop_tokens() {
    static const std::map<std::string, std::string> tokens = {
        {"USub", "-"}, {"UAdd", "+"}, {"Not", "!"}, {"Invert", "~"},
    };
    return tokens;
}

// Value-category int/float/bool are the only C++ storage types here that
// are literal types (usable in a `constexpr` initializer) -- everything
// else (str, bytes, a plain/`@dataclass` class, `@value_type`, list/dict/
// set/...) is Reference category or heap-allocated through `Ref<T>`/
// `StringStorage` even when Value category, so none of it is eligible.
bool is_constexpr_scalar_final_type(const ResolvedType& type) {
    return type.is_final && type.category == TypeCategory::Value && !type.nullable && !type.is_type_param &&
           !type.is_generator && type.id.module.empty() &&
           (type.id.name == "int" || type.id.name == "float" || type.id.name == "bool");
}

// A leaf type of a constexpr tuple, or a nested tuple of them (never nullable).
bool is_constexpr_tuple_type_id(const TypeId& id) {
    if (id.nullable || id.is_type_param || !id.module.empty()) return false;
    if (id.name == "int" || id.name == "float" || id.name == "bool") return id.args.empty();
    if (id.name != "tuple" || id.args.empty()) return false;
    for (const TypeId& arg : id.args) {
        if (!is_constexpr_tuple_type_id(arg)) return false;
    }
    return true;
}

// The C++ spelling of a constexpr tuple type, from its TypeId alone (leaves are the three scalars).
std::string constexpr_tuple_type_text(const TypeId& id) {
    if (id.name == "int") return "int64_t";
    if (id.name == "float") return "double";
    if (id.name == "bool") return "bool";
    std::string out = "std::tuple<";
    for (size_t i = 0; i < id.args.size(); ++i) {
        if (i != 0) out += ", ";
        out += constexpr_tuple_type_text(id.args[i]);
    }
    return out + ">";
}

// A `Final` fixed-length tuple whose elements are int/float/bool or such tuples: a literal type, so a
// constant initializer makes it a real `constexpr`.
bool is_constexpr_tuple_final_type(const ResolvedType& type) {
    if (!type.is_final || type.nullable || type.is_generator) return false;
    if (type.id.name != "tuple") return false;
    return is_constexpr_tuple_type_id(type.id);
}

// The value of a constant initializer.
struct ConstValue {
    enum class Kind { Bool, Int, Float } kind;
    int64_t i = 0;  // a Bool's too
    double d = 0;

    static ConstValue of_bool(bool v) { return {Kind::Bool, v ? 1 : 0, 0}; }
    static ConstValue of_int(int64_t v) { return {Kind::Int, v, 0}; }
    static ConstValue of_float(double v) { return {Kind::Float, 0, v}; }
    bool is_float() const { return kind == Kind::Float; }
    double as_double() const { return is_float() ? d : static_cast<double>(i); }
};

// What eligibility and rendering of one module's `Final` initializers read besides the AST: the module's
// own interface (is `len` the builtin; which names are imported from where), every module's interface (the
// declared type of a tuple, for `len`), the `import m` aliases, and the value of each scalar constant
// accepted so far.
struct ConstexprFoldContext {
    const ResolvedInterface& iface;
    const std::map<std::string, ResolvedInterface>& all;
    std::map<std::string, std::string> module_aliases;  // local name -> dotted module
    std::map<std::string, ConstValue> values;
    bool spells_names = true;  // whether a rendered initializer names the other constants or spells their values
};

// A fixed-length `Final` tuple's declared arity (its length is static whatever its elements are).
std::optional<int64_t> final_tuple_arity(const ResolvedType& type) {
    if (!type.is_final || type.nullable || !type.id.module.empty() || type.id.name != "tuple") return std::nullopt;
    return static_cast<int64_t>(type.id.args.size());
}

// The arity of the `Final` tuple that `name` is in module `module`, through whatever re-exports it.
std::optional<int64_t> final_tuple_arity_of(const ConstexprFoldContext& fold, const std::string& module,
                                            const std::string& name) {
    const auto m = fold.all.find(module);
    if (m == fold.all.end()) return std::nullopt;
    if (auto var = m->second.variables.find(name); var != m->second.variables.end())
        return final_tuple_arity(var->second);
    const auto entry = m->second.symbol_table.find(name);
    if (entry == m->second.symbol_table.end() || entry->second.module == module) return std::nullopt;
    return final_tuple_arity_of(fold, entry->second.module, entry->second.name);
}

// `len(NAME)` / `len(mod.NAME)` of a `Final` fixed tuple, when `len` is the builtin: its arity.
std::optional<int64_t> constexpr_len_arity(const AstNode& call, const ConstexprFoldContext& fold) {
    const AstNode& func = call.node("func");
    if (func.kind() != "Name" || func.string_field("id").value_or("") != "len") return std::nullopt;
    if (fold.iface.symbol_table.count("len") != 0) return std::nullopt;  // not the implicit builtin
    if (call.list("args").size() != 1 || !call.list("keywords").empty()) return std::nullopt;
    const AstNode& arg = call.list("args")[0].as_node();
    if (arg.kind() == "Name")
        return final_tuple_arity_of(fold, fold.iface.dotted_name, arg.string_field("id").value_or(""));
    if (arg.kind() != "Attribute" || arg.node("value").kind() != "Name") return std::nullopt;
    auto alias = fold.module_aliases.find(arg.node("value").string_field("id").value_or(""));
    if (alias == fold.module_aliases.end()) return std::nullopt;
    return final_tuple_arity_of(fold, alias->second, arg.string_field("attr").value_or(""));
}

std::optional<int64_t> exact(const char* op, int64_t l, int64_t r) {
    const std::optional<IntRange> v = int_range_of(op, {l, l}, {r, r});
    return v.has_value() ? std::optional<int64_t>(v->lo) : std::nullopt;
}

// `base ** exp`, or nullopt when it leaves int64_t.
std::optional<int64_t> exact_power(int64_t base, int64_t exp) {
    int64_t result = 1;
    while (true) {
        if (exp % 2 != 0) {
            const std::optional<int64_t> next = exact("Mult", result, base);
            if (!next.has_value()) return std::nullopt;
            result = *next;
        }
        exp /= 2;
        if (exp == 0) return result;
        const std::optional<int64_t> square = exact("Mult", base, base);
        if (!square.has_value()) return std::nullopt;
        base = *square;
    }
}

std::optional<int64_t> int_binop(const std::string& op, int64_t l, int64_t r) {
    if (op == "Add" || op == "Sub" || op == "Mult") return exact(op.c_str(), l, r);
    if (op == "BitOr") return l | r;
    if (op == "BitAnd") return l & r;
    if (op == "BitXor") return l ^ r;
    if (r < 0 || (op != "Pow" && r > 62)) return std::nullopt;
    if (op == "LShift") return exact("Mult", l, int64_t{1} << r);
    if (op == "RShift") return l >> r;
    return exact_power(l, r);
}

// The value of a constant initializer: literals, `+ - ~ not`, `constexpr_binop_tokens` and `**` over constants,
// earlier constants of the module, and the `len` of a `Final` tuple. nullopt for anything else, and where the value
// leaves its type or the operation raises: that initializer runs at import, as any other does (modules.md §6.4a).
std::optional<ConstValue> constant_value(const AstNode& node, const ConstexprFoldContext& fold) {
    const std::string& kind = node.kind();
    if (kind == "Constant") {
        const AstValue& v = *node.get("value");
        if (v.is_bool()) return ConstValue::of_bool(v.as_bool());
        if (v.is_int()) return ConstValue::of_int(v.as_int());
        if (v.is_double() && std::isfinite(v.as_double())) return ConstValue::of_float(v.as_double());
        return std::nullopt;
    }
    if (kind == "Name") {
        auto it = fold.values.find(node.string_field("id").value_or(""));
        return it != fold.values.end() ? std::optional<ConstValue>(it->second) : std::nullopt;
    }
    if (kind == "Call") {
        const std::optional<int64_t> arity = constexpr_len_arity(node, fold);
        return arity.has_value() ? std::optional<ConstValue>(ConstValue::of_int(*arity)) : std::nullopt;
    }
    if (kind == "UnaryOp") {
        const std::optional<ConstValue> v = constant_value(node.node("operand"), fold);
        if (!v.has_value()) return std::nullopt;
        const std::string& op = node.node("op").kind();
        if (op == "Not") return ConstValue::of_bool(v->as_double() == 0);
        if (op == "Invert") return ConstValue::of_int(~v->i);
        if (v->is_float()) return op == "USub" ? ConstValue::of_float(-v->d) : *v;
        const std::optional<int64_t> i = exact(op == "USub" ? "Sub" : "Add", 0, v->i);
        return i.has_value() ? std::optional<ConstValue>(ConstValue::of_int(*i)) : std::nullopt;
    }
    if (kind != "BinOp") return std::nullopt;
    const std::string& op = node.node("op").kind();
    if (op != "Pow" && constexpr_binop_tokens().count(op) == 0) return std::nullopt;
    const std::optional<ConstValue> l = constant_value(node.node("left"), fold);
    const std::optional<ConstValue> r = constant_value(node.node("right"), fold);
    if (!l.has_value() || !r.has_value()) return std::nullopt;
    if (l->is_float() || r->is_float()) {
        if (op == "Pow") return std::nullopt;
        const double a = l->as_double();
        const double b = r->as_double();
        const double d = op == "Add" ? a + b : op == "Sub" ? a - b : a * b;
        return std::isfinite(d) ? std::optional<ConstValue>(ConstValue::of_float(d)) : std::nullopt;
    }
    const std::optional<int64_t> i = int_binop(op, l->i, r->i);
    if (!i.has_value()) return std::nullopt;
    const bool bits = op == "BitOr" || op == "BitAnd" || op == "BitXor";
    const bool stays_bool = bits && l->kind == ConstValue::Kind::Bool && r->kind == ConstValue::Kind::Bool;
    return stays_bool ? ConstValue::of_bool(*i != 0) : ConstValue::of_int(*i);
}

// Renders an initializer `constant_value` accepted: as written, except where C++ would compute something else --
// it has no `**`, and a `bool` operand is a 32-bit `int` there.
std::string render_constexpr_initializer(const AstNode& node, const ConstexprFoldContext& fold) {
    const std::string& kind = node.kind();
    const ConstValue value = constant_value(node, fold).value();
    const auto is_bool = [&](const char* operand) {
        return constant_value(node.node(operand), fold)->kind == ConstValue::Kind::Bool;
    };
    if (kind == "Name" && fold.spells_names) return cpp_safe_identifier(node.string_field("id").value_or(""));
    if (kind == "UnaryOp") {
        const std::string& op = node.node("op").kind();
        if (op == "Not" || !is_bool("operand")) {
            return "(" + constexpr_unaryop_tokens().at(op) + render_constexpr_initializer(node.node("operand"), fold) +
                   ")";
        }
    }
    if (kind == "BinOp" && node.node("op").kind() != "Pow" &&
        (value.is_float() || (!is_bool("left") && !is_bool("right")))) {
        return "(" + render_constexpr_initializer(node.node("left"), fold) + " " +
               constexpr_binop_tokens().at(node.node("op").kind()) + " " +
               render_constexpr_initializer(node.node("right"), fold) + ")";
    }
    if (value.is_float()) return render_double_literal(value.d);
    if (value.kind == ConstValue::Kind::Bool) return value.i != 0 ? "true" : "false";
    return render_int_literal(value.i);
}

// Whether `node` initializes a constexpr tuple of type `type`: a display whose leaves are constants.
bool is_constexpr_tuple_initializer(const AstNode& node, const TypeId& type, const ConstexprFoldContext& fold) {
    if (type.name != "tuple") return constant_value(node, fold).has_value();
    if (node.kind() != "Tuple") return false;
    const std::vector<AstValue>& elts = node.list("elts");
    if (elts.size() != type.args.size()) return false;
    for (size_t i = 0; i < elts.size(); ++i) {
        if (!is_constexpr_tuple_initializer(elts[i].as_node(), type.args[i], fold)) return false;
    }
    return true;
}

std::string render_constexpr_tuple_initializer(const AstNode& node, const TypeId& type,
                                               const ConstexprFoldContext& fold) {
    if (type.name != "tuple") return render_constexpr_initializer(node, fold);
    const std::vector<AstValue>& elts = node.list("elts");
    std::string out = constexpr_tuple_type_text(type) + "{";
    for (size_t i = 0; i < elts.size(); ++i) {
        if (i != 0) out += ", ";
        out += render_constexpr_tuple_initializer(elts[i].as_node(), type.args[i], fold);
    }
    return out + "}";
}

}  // namespace

std::optional<HomogeneousTupleShape> constexpr_homogeneous_tuple_shape(const ResolvedType& type) {
    if (!is_constexpr_tuple_final_type(type)) return std::nullopt;
    std::string first = constexpr_tuple_type_text(type.id.args[0]);
    for (size_t i = 1; i < type.id.args.size(); ++i) {
        if (constexpr_tuple_type_text(type.id.args[i]) != first) return std::nullopt;
    }
    return HomogeneousTupleShape{std::move(first), type.id.args.size()};
}

std::vector<ConstexprFinalDecl> constexpr_final_module_decls(
    const natpy::frontend::ModuleOutline& outline, const ResolvedInterface& iface,
    const std::map<std::string, ResolvedInterface>* all_interfaces) {
    std::vector<ConstexprFinalDecl> decls;
    ConstexprFoldContext fold{iface, *all_interfaces, {}, {}, true};
    for (const natpy::frontend::ImportDecl& imp : outline.imports) {
        if (imp.kind != natpy::frontend::ImportKind::Import) continue;
        if (imp.module_alias.has_value()) {
            fold.module_aliases[*imp.module_alias] = imp.module;
        } else if (imp.module.find('.') == std::string::npos) {
            fold.module_aliases[imp.module] = imp.module;
        }
    }
    // An initializer as the module's header spells it, and with every value in place, as an importer does.
    const auto both = [&](const auto& render) {
        std::string in_header = render();
        fold.spells_names = false;
        std::string text = render();
        fold.spells_names = true;
        return std::pair{std::move(in_header), std::move(text)};
    };
    for (const AstNode& stmt : outline.ast.nodes("body")) {
        if (stmt.kind() != "AnnAssign") continue;
        const AstNode& target = stmt.node("target");
        const std::string name = target.string_field("id").value_or("");
        const auto variable = iface.variables.find(name);
        if (variable == iface.variables.end()) continue;  // an attribute, or no variable's declaration
        const ResolvedType& type = variable->second;
        const AstNode* value = stmt.child("value");
        if (value == nullptr) continue;
        if (is_constexpr_scalar_final_type(type)) {
            const std::optional<ConstValue> v = constant_value(*value, fold);
            if (!v.has_value()) continue;
            auto [in_header, text] = both([&] { return render_constexpr_initializer(*value, fold); });
            decls.push_back({name, std::move(in_header), std::move(text)});
            fold.values.emplace(name, type.id.name == "float" ? ConstValue::of_float(v->as_double())
                                      : type.id.name == "int" ? ConstValue::of_int(v->i)
                                                              : *v);
        } else if (is_constexpr_tuple_final_type(type) && is_constexpr_tuple_initializer(*value, type.id, fold)) {
            auto [in_header, text] = both([&] { return render_constexpr_tuple_initializer(*value, type.id, fold); });
            decls.push_back({name, std::move(in_header), std::move(text)});
        }
    }
    return decls;
}

std::set<std::string> constexpr_eligible_final_module_vars(
    const natpy::frontend::ModuleOutline& outline, const ResolvedInterface& iface,
    const std::map<std::string, ResolvedInterface>* all_interfaces) {
    std::set<std::string> names;
    for (const ConstexprFinalDecl& d : constexpr_final_module_decls(outline, iface, all_interfaces)) names.insert(d.name);
    return names;
}

std::optional<std::string> render_foreign_name(const std::string& name, const std::string& module,
                                               const AnnotationContext& ctx) {
    const auto declared = ctx.all_interfaces->find(module);
    if (declared == ctx.all_interfaces->end()) return std::nullopt;
    const ResolvedInterface& iface = declared->second;
    if (auto text = iface.constexpr_final_var_text.find(name); text != iface.constexpr_final_var_text.end())
        return text->second;
    if (iface.variables.count(name) != 0) return module_namespace(module) + "::" + cpp_safe_identifier(name);
    const auto entry = iface.symbol_table.find(name);
    if (entry == iface.symbol_table.end() || entry->second.module == module) return std::nullopt;
    return render_foreign_name(entry->second.name, entry->second.module, ctx);
}

bool has_keyword_only_params(const std::vector<natpy::sema::ResolvedParam>& params) {
    for (const auto& p : params) {
        if (p.kind == natpy::frontend::ParamKind::KeywordOnly) return true;
    }
    return false;
}

size_t first_cpp_default_param_index(const std::vector<natpy::sema::ResolvedParam>& params) {
    size_t from = 0;
    for (size_t i = 0; i < params.size(); ++i) {
        const natpy::sema::ResolvedParam& p = params[i];
        if (p.kind == natpy::frontend::ParamKind::VarArg || p.kind == natpy::frontend::ParamKind::KwArg) continue;
        if (!p.has_default) from = i + 1;
    }
    return from;
}

std::vector<const natpy::sema::ResolvedParam*> collect_keyword_only_params(
    const std::vector<natpy::sema::ResolvedParam>& params) {
    std::vector<const natpy::sema::ResolvedParam*> out;
    for (const auto& p : params) {
        if (p.kind == natpy::frontend::ParamKind::KeywordOnly) out.push_back(&p);
    }
    return out;
}

std::string kwonly_struct_name(const std::string& function_or_method_name) {
    return function_or_method_name + "__KwOnly";
}

namespace {
bool type_id_mentions_param(const TypeId& id, const std::string& name) {
    if (id.is_type_param && id.name == name) return true;
    for (const TypeId& arg : id.args) {
        if (type_id_mentions_param(arg, name)) return true;
    }
    return false;
}
bool resolved_type_mentions_param(const ResolvedType& t, const std::string& name) {
    if (t.is_type_param && t.id.name == name) return true;
    return type_id_mentions_param(t.id, name);
}
}  // namespace

std::vector<natpy::sema::ResolvedTypeParam> kwonly_struct_relevant_type_params(
    const std::vector<natpy::sema::ResolvedTypeParam>& type_params,
    const std::vector<natpy::sema::ResolvedParam>& params) {
    std::vector<natpy::sema::ResolvedTypeParam> result;
    std::vector<const natpy::sema::ResolvedParam*> kwonly = collect_keyword_only_params(params);
    for (const natpy::sema::ResolvedTypeParam& tp : type_params) {
        bool used = false;
        for (const natpy::sema::ResolvedParam* p : kwonly) {
            if (resolved_type_mentions_param(p->type, tp.name)) {
                used = true;
                break;
            }
        }
        if (used) result.push_back(tp);
    }
    return result;
}

// A type parameter that appears as a `type[T]` descriptor slot is spelled as
// the bare class in C++ (cpp_storage_type's own `type[T]` branch), not as the
// `Ref<...>` storage its values use -- so both the requires clause and an
// explicit template argument for it have to skip the usual wrapping.
bool type_param_used_as_type_descriptor(const std::string& name,
                                         const std::vector<natpy::sema::ResolvedParam>* params) {
    if (params == nullptr) return false;
    for (const natpy::sema::ResolvedParam& p : *params) {
        const natpy::sema::TypeId& id = p.type.id;
        if (id.name != "type" || id.args.size() != 1) continue;
        if (id.args[0].is_type_param && id.args[0].name == name) return true;
    }
    return false;
}

bool kwonly_struct_has_unsound_optional_type_param(const std::vector<natpy::sema::ResolvedTypeParam>& type_params,
                                                    const std::vector<natpy::sema::ResolvedParam>& params) {
    // A *required* keyword-only parameter always carries a real value at
    // every call site (sema/binding.cpp's MissingRequired rejects any call
    // that omits it) -- so even when its type mentions this owner's own
    // type parameter (e.g. `make_pair[T](first: T, *, second: T)`), C++20
    // aggregate CTAD always has a genuinely-typed value to deduce that
    // template argument from. An *optional* one is the unsound case (see
    // kwonly_struct_usage_name's own comment): an omitted call supplies
    // only a placeholder (`std::nullopt`, ...) whose shape doesn't
    // structurally match the templated field's real type, so CTAD fails.
    for (const natpy::sema::ResolvedParam& p : params) {
        if (p.kind != natpy::frontend::ParamKind::KeywordOnly || !p.has_default) continue;
        for (const natpy::sema::ResolvedTypeParam& tp : type_params) {
            if (resolved_type_mentions_param(p.type, tp.name)) return true;
        }
    }
    return false;
}

bool kwonly_struct_bundle_disqualified(const std::vector<natpy::sema::ResolvedTypeParam>& type_params,
                                        const std::vector<natpy::sema::ResolvedParam>& params,
                                        bool nested_in_generic_class) {
    // A method's own bundle struct, when it needs any of the method's own
    // type parameters at all, is nested two levels deep when the enclosing
    // class is itself generic (`template<typename T> class Box { ...
    // template<typename U> struct zip_with__KwOnly { ... }; ... };`) -- a
    // real C++20 aggregate CTAD limitation in at least one compiler this
    // project supports (Apple clang 16 rejects `Box<int64_t>::zip_with__
    // KwOnly{...}` with "no viable constructor or deduction guide", even
    // though the exact same shape works fine both one level shallower --
    // an ordinary generic method on a NON-generic class -- and for a
    // namespace-scope generic free function) makes this specific shape
    // unreliable to rely on, required-vs-optional distinction aside.
    if (nested_in_generic_class && !kwonly_struct_relevant_type_params(type_params, params).empty()) return true;
    return kwonly_struct_has_unsound_optional_type_param(type_params, params);
}

std::string kwonly_struct_usage_name(const std::string& function_or_method_name,
                                      const std::vector<natpy::sema::ResolvedTypeParam>& type_params,
                                      const std::vector<natpy::sema::ResolvedParam>& params,
                                      bool nested_in_generic_class) {
    // Ineligible when an OPTIONAL keyword-only parameter's type mentions
    // one of this function's/method's own type parameters (e.g.
    // `list.sort[U = T]`'s optional `key: Callable[[T], U] | None`) -- a
    // call site that OMITS it has no real value of the relevant shape to
    // construct the struct literal from (its placeholder is a bare
    // `std::nullopt`, not a genuine `std::optional<std::function<U(T)>>`),
    // so C++20 aggregate CTAD can't deduce the struct's own template
    // argument there -- or when the struct would need its own template
    // parameters *and* nest inside an already-generic class
    // (kwonly_struct_bundle_disqualified's own comment: not reliably
    // supported by every compiler this project targets). Returning "" falls
    // all the way back to the pre-existing "keyword-only params are just
    // trailing default params" lowering for this one shape, exactly as
    // before this feature existed. A *required* reference (e.g.
    // `make_pair[T](first: T, *, second: T)`) not nested in a generic class
    // is safe -- every call always supplies a genuinely-typed value -- and
    // templates the struct over kwonly_struct_relevant_type_params instead.
    if (kwonly_struct_bundle_disqualified(type_params, params, nested_in_generic_class)) return "";
    std::string name = kwonly_struct_name(function_or_method_name);
    std::vector<natpy::sema::ResolvedTypeParam> relevant = kwonly_struct_relevant_type_params(type_params, params);
    if (relevant.empty()) return name;
    std::string args;
    for (size_t i = 0; i < relevant.size(); ++i) {
        if (i != 0) args += ", ";
        args += relevant[i].name;
    }
    return name + "<" + args + ">";
}

}  // namespace natpy::codegen
