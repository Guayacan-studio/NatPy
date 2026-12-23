#include "type_mapping.h"

#include "cpp_text.h"

#include <algorithm>

#include <cassert>
#include <cctype>
#include <charconv>
#include <cmath>
#include <cstdlib>
#include <cstdio>
#include <iterator>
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
using natpy::sema::is_cython_primitive_name;
using natpy::sema::cython_primitive_cpp_type;
using natpy::sema::is_cython_libcpp_container_name;
using natpy::sema::is_cython_libcpp_iterator_name;
using natpy::sema::find_native_type;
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
            if (!current.empty()) parts.push_back(current);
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

bool is_none_literal_ast(const AstNode& node) {
    if (node.kind() != "Constant") return false;
    const AstValue* v = node.get("value");
    return v != nullptr && v->is_null();
}

// Optional[X] / Union[X, None] / Union[None, X] -- Subscript-spelled sugar
// for `X | None` (mirrors types.cpp's resolve_subscript Optional/Union
// handling on the sema side, kept in sync by hand since this file walks the
// AST independently for codegen text rather than consulting ResolvedType).
// Returns the inner base AST node when `subscript_node` names one of these
// AND resolves to a nullable shape (a bare `Union[X, Y]` with no `None` arm
// returns nullptr, same as this file's BinOp path leaves non-`X | None`
// BinOps alone).
const AstNode* unwrap_optional_or_union_subscript_none(const AstNode& subscript_node) {
    const AstNode* base = subscript_node.child("value");
    const AstNode* slice = subscript_node.child("slice");
    if (base == nullptr || slice == nullptr) return nullptr;
    std::string base_name;
    if (base->kind() == "Name") {
        base_name = base->string_field("id").value_or("");
    } else if (base->kind() == "Attribute") {
        base_name = base->string_field("attr").value_or("");
    }
    if (base_name == "Optional") return slice;
    if (base_name == "Union") {
        std::vector<const AstNode*> elts;
        if (slice->kind() == "Tuple") {
            for (const AstValue& v : slice->list("elts")) {
                if (v.is_node()) elts.push_back(&v.as_node());
            }
        } else {
            elts.push_back(slice);
        }
        const AstNode* first_non_none = nullptr;
        bool saw_none = false;
        for (const AstNode* e : elts) {
            if (is_none_literal_ast(*e)) {
                saw_none = true;
                continue;
            }
            if (first_non_none == nullptr) first_non_none = e;
        }
        return saw_none ? first_non_none : nullptr;
    }
    return nullptr;
}

std::string get_id(const AstNode& node) { return node.string_field("id").value_or(""); }

// typing.Final[T] (final-constants.md) is pure annotation sugar: returns T's own AST node when
// `subscript_node` is `Final[T]`, else nullptr. The `const` qualifier itself is not decided here --
// it comes from the caller consulting the statement's own sema-resolved is_final flag.
const AstNode* unwrap_final_subscript(const AstNode& subscript_node) {
    if (natpy::frontend::final_annotation_kind(&subscript_node) != natpy::frontend::FinalAnnotation::Subscript) {
        return nullptr;
    }
    return subscript_node.child("slice");
}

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
    return slash == std::string::npos ? path : path.substr(slash + 1);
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

std::string escape_line_directive_path(const std::string& path) {
    std::string out;
    out.reserve(path.size());
    for (char c : path) {
        if (c == '\\' || c == '"') out += '\\';
        out += c;
    }
    return out;
}

const char* const kLineDirectiveResetSentinel = "/*__natpy_line_reset__*/\n";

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
    return shorten_module_names(text, roots);
}

std::string resolve_line_directive_resets(const std::string& content, const std::string& generated_filename) {
    if (content.find(kLineDirectiveResetSentinel) == std::string::npos) return content;
    std::string result;
    result.reserve(content.size());
    size_t line_no = 1;
    size_t pos = 0;
    const size_t sentinel_len = std::char_traits<char>::length(kLineDirectiveResetSentinel);
    while (pos < content.size()) {
        if (content.compare(pos, sentinel_len, kLineDirectiveResetSentinel) == 0) {
            result += "#line " + std::to_string(line_no + 1) + " \"" + escape_line_directive_path(generated_filename) +
                      "\"\n";
            ++line_no;  // the sentinel's own embedded '\n' must still count toward later resets
            pos += sentinel_len;
            continue;
        }
        char c = content[pos];
        result += c;
        if (c == '\n') ++line_no;
        ++pos;
    }
    return result;
}

std::optional<std::string> imported_class_alias(const std::string& module, const std::string& name,
                                                 const AnnotationContext* ctx);

std::string namespace_open(const std::string& dotted_name) {
    std::ostringstream out;
    out << "namespace NatPy {\n";
    for (const std::string& part : split_dotted(dotted_name)) {
        out << "namespace " << cpp_namespace_part(part) << " {\n";
    }
    return out.str();
}

std::string namespace_close(const std::string& dotted_name) {
    std::ostringstream out;
    std::vector<std::string> parts = split_dotted(dotted_name);
    for (auto it = parts.rbegin(); it != parts.rend(); ++it) {
        out << "}  // namespace " << cpp_namespace_part(*it) << "\n";
    }
    out << "}  // namespace NatPy\n";
    return out.str();
}

std::string qualified_class_name(const TypeId& id, const std::string& current_module) {
    return qualified_class_name(id, current_module, nullptr);
}

std::string qualified_class_name(const TypeId& id, const std::string& current_module, const AnnotationContext* ctx) {
    if (ctx != nullptr) {
        if (std::optional<std::string> alias = local_import_alias(id.module, id.name, ctx)) {
            return *alias;
        }
        if (std::optional<std::string> alias = imported_class_alias(id.module, id.name, ctx)) {
            return *alias;
        }
    }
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

// Best-effort category guess for a *nested* generic-argument TypeId (list/
// dict element types reached only through cpp_storage_type's ResolvedType-
// only path, never through render_type_annotation's AST-walking path, which
// classifies precisely via AnnotationContext). Primitives are recognized by
// name; everything else defaults to Reference. This under-classifies a
// value-type dataclass nested inside a container reached this way (it would
// wrongly wrap it in `Ref<...>`) -- not exercised by any fixture as a field/
// parameter/return type (only as a local variable declaration, which always
// goes through the precise AST-based path instead), so left as a documented
// limitation rather than threading a full interface map into this helper.
// `ctx`, when non-null, upgrades this from a name-based guess to a real
// lookup (find_class_interface's is_value_type) -- resolves the
// documented under-classification for a @value_type dataclass nested
// inside a container (this file's own header comment on
// cpp_storage_type_is_default_constructible's tuple/module-variable
// callers: with no ctx, this guessed Reference for e.g. a `Box[Point2D]`
// module variable's `Point2D` argument, wrongly wrapping it in `Ref<...>`
// and mismatching the class's own constructor call, which the AST-based
// path renders correctly).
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
    if (ctx == nullptr) return std::nullopt;
    const natpy::sema::ClassInterface* ci = find_class_interface(id, *ctx);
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
    if (ctx != nullptr) {
        if (const natpy::sema::ClassInterface* ci = find_class_interface(id, *ctx)) {
            // An erased enum carries its underlying primitive's category, not
            // is_value_type's answer: a StrEnum is a `Ref<str>` (Reference)
            // even though every enum is nominally a value type.
            if (natpy::sema::is_erased_enum_kind(ci->enum_kind)) {
                return ci->enum_kind == natpy::sema::EnumKind::IntEnum ? TypeCategory::Value
                                                                        : TypeCategory::Reference;
            }
            return ci->is_value_type ? TypeCategory::Value : TypeCategory::Reference;
        }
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
ResolvedType nested_resolved_type(const TypeId& id, const AnnotationContext* ctx = nullptr) {
    return ResolvedType{id, guess_category_of(id, ctx), id.nullable, false, id.is_type_param};
}

// Builds the bare (unwrapped) inner type name for a resolved type -- the
// thing that goes inside `Ref<...>` / `NullableRef<...>` / `std::optional<
// ...>`, or stands alone for a value type. Container element args are
// recovered from TypeId::args (see type_mapping.h's header comment on the
// nested-nullability blind spot of this path).
std::string bare_inner_from_type_id(const TypeId& id, TypeCategory category, const std::string& current_module,
                                   const AnnotationContext* ctx);

std::string bare_inner_from_type_id(const TypeId& id, TypeCategory category, const std::string& current_module) {
    return bare_inner_from_type_id(id, category, current_module, nullptr);
}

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
    if (id.name == "str" && (id.module == "builtins" || id.module.empty())) {
        return qualified_class_name(id, current_module, ctx);
    }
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
        // like an ordinary bare `x: T` parameter (see bare_type_of's
        // matching comment). Spell it as plain `T` so the parameter still
        // takes part in template argument deduction.
        if (cls_id.is_type_param) return cls_id.name + "__desc";
        return qualified_class_name(cls_id, current_module, ctx) + render_generic_args(cls_id, current_module, ctx) +
               "::type_npy7";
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
// `Callable[[A, B], R]` -> `std::function<R(A, B)>` from the ResolvedType-only
// path (mapping-tables.md's Callable routing; TypeId::args flattens to
// [ArgTypeIds..., ReturnTypeId] -- see sema/types.cpp's resolve_subscript).
// Mirrors the AST-based path's Callable handling in bare_type_of/full_cpp_type
// above; needed here too since a function's declared *return type* (e.g.
// `make_adder`'s `-> Callable[[int], int]`) is rendered from its
// already-resolved ResolvedType in the header, not from raw annotation AST.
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
    if (nti->is_pointer) {
        if (!id.args.empty()) {
            return cpp_storage_type(nested_resolved_type(id.args[0], ctx), current_module, ctx) + "*";
        }
        return "void*";
    }
    // libcpp containers and iterators: render args in template brackets
    if (nti->is_libcpp_container || nti->is_libcpp_iterator) {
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
        return cpp_native_storage_type(type, current_module, ctx);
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
        // name), so this must win over the switch below. A numeric scalar passes by value.
        if (!native_scalar_cpp_type(type).empty()) return cpp_storage_type(type, current_module, ctx);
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

struct ClassOrigin {
    std::string module;
    std::string name;
    bool is_value_type = false;
    bool found = false;
};

const natpy::sema::ClassInterface* find_class_interface_anywhere(const std::string& module, const std::string& name,
                                                                   const AnnotationContext& ctx) {
    if (ctx.own_interface != nullptr && module == ctx.own_interface->dotted_name) {
        auto it = ctx.own_interface->classes.find(name);
        if (it != ctx.own_interface->classes.end()) return &it->second;
    }
    if (ctx.all_interfaces != nullptr) {
        auto mit = ctx.all_interfaces->find(module);
        if (mit != ctx.all_interfaces->end()) {
            auto cit = mit->second.classes.find(name);
            if (cit != mit->second.classes.end()) return &cit->second;
        }
    }
    return nullptr;
}

// PEP 696 (`class Box[T = int]:`), mirrored here for the same reason
// resolve_subscript's generic-instantiation branch is mirrored by
// cpp_constructible_type above (this AST-walking codegen path never routes
// through TypeResolver): when `ci` is generic and EVERY one of its type
// parameters carries a resolved default, renders the `<Arg0, ...>` suffix a
// BARE reference to the class needs to become a complete, concrete C++ type
// (`Box` alone -- template or not -- never names a complete type on its
// own). Returns "" (not an error) when any type parameter lacks a default,
// so a bare reference to a non-fully-defaulted generic class keeps today's
// pre-existing (already best-effort/degraded) bare-name rendering.
std::string generic_default_args_suffix(const natpy::sema::ClassInterface* ci, const std::string& current_module,
                                        const AnnotationContext& ctx) {
    if (ci == nullptr || ci->type_params.empty()) return "";
    std::vector<std::string> arg_ts;
    arg_ts.reserve(ci->type_params.size());
    for (const auto& tp : ci->type_params) {
        if (!tp.default_value.has_value()) return "";
        arg_ts.push_back(cpp_storage_type(*tp.default_value, current_module, &ctx));
    }
    std::string joined;
    for (size_t i = 0; i < arg_ts.size(); ++i) {
        if (i != 0) joined += ", ";
        joined += arg_ts[i];
    }
    return "<" + joined + ">";
}

ClassOrigin resolve_class_name(const std::string& name, const AnnotationContext& ctx) {
    if (ctx.own_interface == nullptr) return ClassOrigin{};

    auto sit = ctx.own_interface->symbol_table.find(name);
    // A module-level variable or function of this module that takes a builtin class's name (`list: int = 3`) is
    // not a class: a type spelled `list[...]` still names the builtin one (CPython evaluates annotations lazily).
    const bool own_non_class = sit != ctx.own_interface->symbol_table.end() &&
                               sit->second.module == ctx.own_interface->dotted_name &&
                               ctx.own_interface->classes.count(sit->second.name) == 0 &&
                               (ctx.own_interface->variables.count(name) != 0 ||
                                ctx.own_interface->functions.count(name) != 0);
    if (sit != ctx.own_interface->symbol_table.end() && !own_non_class) {
        const natpy::sema::SymbolEntry& se = sit->second;
        const natpy::sema::ClassInterface* ci = find_class_interface_anywhere(se.module, se.name, ctx);
        return ClassOrigin{se.module, se.name, ci != nullptr && ci->is_value_type, true};
    }
    // Fallback for builtins names not in symbol_table: search known builtins
    // module interfaces.
    if (ctx.all_interfaces != nullptr) {
        auto mit = ctx.all_interfaces->find("natpy_stdlib.builtins");
        if (mit == ctx.all_interfaces->end()) mit = ctx.all_interfaces->find("builtins");
        if (mit != ctx.all_interfaces->end() && mit->second.classes.count(name) != 0) {
            const natpy::sema::ClassInterface* ci = &mit->second.classes.at(name);
            return ClassOrigin{mit->first, name, ci->is_value_type, true};
        }
    }
    return ClassOrigin{};
}

// Reconstructs a dotted Attribute chain's (prefix, leaf) -- mirrors
// sema/types.cpp's dotted_prefix_and_leaf, duplicated here rather than
// shared because that helper is file-local (anonymous namespace) to
// types.cpp.
std::optional<std::pair<std::string, std::string>> dotted_prefix_and_leaf(const AstNode& node) {
    if (node.kind() != "Attribute") return std::nullopt;
    std::string leaf = node.string_field("attr").value_or("");
    const AstNode* value = node.child("value");
    if (value == nullptr) return std::nullopt;
    if (value->kind() == "Name") return std::make_pair(get_id(*value), leaf);
    if (value->kind() == "Attribute") {
        auto inner = dotted_prefix_and_leaf(*value);
        if (!inner.has_value()) return std::nullopt;
        return std::make_pair(inner->first + "." + inner->second, leaf);
    }
    return std::nullopt;
}

std::map<std::string, std::string> module_bindings_of(const natpy::frontend::ModuleOutline* outline) {
    std::map<std::string, std::string> bindings;
    if (outline == nullptr) return bindings;
    for (const auto& imp : outline->imports) {
        if (imp.kind == natpy::frontend::ImportKind::Import) {
            std::string local = imp.module_alias.value_or(imp.module);
            bindings[local] = imp.module;
        }
    }
    return bindings;
}

// `m.Alias` (`import m`, or `import m as x` and `x.Alias`) naming a `type Alias = ...` of module `m`: its resolved
// type, the counterpart of cross_module_alias_type for a qualified spelling (type-aliases.md §3). nullopt for
// anything else -- a class `m.C` falls through to the caller's ordinary handling.
std::optional<ResolvedType> qualified_alias_type(const AstNode& expr, const AnnotationContext& ctx) {
    if (expr.kind() != "Attribute" || ctx.all_interfaces == nullptr) return std::nullopt;
    std::optional<std::pair<std::string, std::string>> prefix_leaf = dotted_prefix_and_leaf(expr);
    if (!prefix_leaf.has_value()) return std::nullopt;
    std::map<std::string, std::string> bindings = module_bindings_of(ctx.outline);
    auto bit = bindings.find(prefix_leaf->first);
    if (bit == bindings.end()) return std::nullopt;
    auto mit = ctx.all_interfaces->find(bit->second);
    if (mit == ctx.all_interfaces->end()) return std::nullopt;
    const ResolvedInterface* defining = &mit->second;
    std::string name = prefix_leaf->second;
    if (auto rx = defining->reexports.find(name); rx != defining->reexports.end()) {
        auto oit = ctx.all_interfaces->find(rx->second.module);
        if (oit == ctx.all_interfaces->end()) return std::nullopt;
        defining = &oit->second;
        name = rx->second.name;
    }
    auto ait = defining->type_aliases.find(name);
    if (ait == defining->type_aliases.end()) return std::nullopt;
    return ait->second;
}

struct BareType {
    std::string inner;  // unwrapped type name (goes inside Ref<...>/optional<...>, or stands alone)
    bool is_value = false;
    bool ok = true;  // false only for a shape we couldn't classify -- degrades to a best-effort Ref<object>
    // True iff `inner` is a bare, opaque type-parameter name (generics.md
    // §3, e.g. `T`) rather than a real class/primitive -- mirrors
    // sema::ResolvedType::is_type_param. wrap_non_nullable/wrap_nullable
    // short-circuit on this before applying Ref<...>/optional<...>, the
    // same "never re-wrapped" rule cpp_storage_type's is_type_param path
    // already applies to a resolved param/return/field position.
    bool is_type_param = false;
};

// A same-module `type X = <value>` (PEP 695) alias is a pure compile-time
// substitution: every AST-based annotation entry point (full_cpp_type's
// BinOp-union top-level check, unwrap_none_union) needs to see straight
// through a bare Name that names one, chasing an alias-of-alias chain,
// *before* doing its own structural dispatch on the node's kind -- mirrors
// sema/types.cpp's TypeResolver::resolve_type_alias, needed again here since
// this AST-walking codegen path never routes through TypeResolver. `seen`
// guards against a self-referential alias (gives up substitution rather than
// looping forever). Cross-module aliases (`from m import SomeAlias`) can't be
// substituted this way -- the defining module's raw annotation AST isn't
// reachable from here (AnnotationContext only carries the *current* module's
// ModuleOutline) -- so a bare Name that still names an alias after this
// returns is handled separately by cross_module_alias_type below, which
// renders straight from the defining module's already-resolved
// ResolvedInterface::type_aliases entry instead of substituting an AST node.
const AstNode* resolve_alias_ast(const AstNode* expr, const AnnotationContext& ctx, std::set<std::string>& seen) {
    if (expr == nullptr || expr->kind() != "Name" || ctx.outline == nullptr) return expr;
    std::string id = get_id(*expr);
    if (seen.count(id) != 0) return expr;
    for (const AstValue& v : ctx.outline->ast.list("body")) {
        if (!v.is_node()) continue;
        const AstNode& stmt = v.as_node();
        if (stmt.kind() != "TypeAlias") continue;
        const AstNode* name_node = stmt.child("name");
        if (name_node == nullptr || name_node->kind() != "Name" || get_id(*name_node) != id) continue;
        const AstNode* value = stmt.child("value");
        if (value == nullptr) return expr;
        seen.insert(id);
        return resolve_alias_ast(value, ctx, seen);
    }
    return expr;
}

const AstNode* resolve_alias_ast(const AstNode* expr, const AnnotationContext& ctx) {
    std::set<std::string> seen;
    return resolve_alias_ast(expr, ctx, seen);
}

// Cross-module counterpart to resolve_alias_ast: `id` reaches here only when
// it is STILL a bare Name after resolve_alias_ast's own-module chain-walk
// (i.e. not a same-module alias -- local always shadows imported, so this is
// only ever consulted second), mirroring resolve_class_name's own
// symbol_table-based cross-module lookup for classes just below it in this
// file. `ctx.own_interface->symbol_table` already carries a (module, name)
// entry for ANY `from m import S` symbol regardless of whether `S` is a
// class/function/var/alias (interface.cpp populates it generically), so this
// reuses that same table rather than needing its own symbol-alias tracking.
// Returns nullopt for a plain (non-alias) class Name, so callers fall through
// to their ordinary class-name handling unaffected.
std::optional<ResolvedType> cross_module_alias_type(const std::string& id, const AnnotationContext& ctx) {
    if (ctx.own_interface == nullptr) return std::nullopt;
    auto sit = ctx.own_interface->symbol_table.find(id);
    if (sit == ctx.own_interface->symbol_table.end()) return std::nullopt;
    const natpy::sema::SymbolEntry& se = sit->second;
    const ResolvedInterface* defining = nullptr;
    if (se.module == ctx.own_interface->dotted_name) {
        defining = ctx.own_interface;
    } else if (ctx.all_interfaces != nullptr) {
        auto mit = ctx.all_interfaces->find(se.module);
        if (mit != ctx.all_interfaces->end()) defining = &mit->second;
    }
    if (defining == nullptr) return std::nullopt;
    auto ait = defining->type_aliases.find(se.name);
    if (ait == defining->type_aliases.end()) return std::nullopt;
    return ait->second;
}

// Forward declarations needed by bare_type_from_alias_value below (mutual
// recursion with bare_type_of and full_cpp_type, both defined later).
BareType bare_type_of(const AstNode& expr, const AnnotationContext& ctx);
// A class's type argument: `None` there is `builtins._NoneType` (generics.md §7a).
std::string type_arg_cpp(const AstNode& arg, const AnnotationContext& ctx);
std::string wrap_non_nullable(const BareType& b, bool as_param);

// `tuple[T, ...]`'s element annotation (tuple.md §8), or nullptr for any other slice.
static const AstNode* var_tuple_elem_annotation(const AstNode* slice) {
    if (slice == nullptr || slice->kind() != "Tuple") return nullptr;
    const std::vector<AstValue>& elts = slice->list("elts");
    if (elts.size() != 2 || !elts[0].is_node() || !elts[1].is_node()) return nullptr;
    const AstNode& last = elts[1].as_node();
    if (last.kind() != "Constant") return nullptr;
    const AstValue* v = last.get("value");
    if (v == nullptr || !v->is_string() || v->as_string() != "Ellipsis") return nullptr;
    return &elts[0].as_node();
}

static std::string var_tuple_class_name(const AnnotationContext& ctx) {
    bool in_builtins = ctx.own_interface != nullptr && ctx.own_interface->dotted_name == "builtins";
    return in_builtins ? std::string("_VarTuple") : module_namespace("builtins") + "::_VarTuple";
}
std::string full_cpp_type(const AstNode* expr, const AnnotationContext& ctx, bool as_param);
std::string wrap_nullable(const BareType& b);

// Looks up a generic type alias (`type Pair[T] = tuple[T, T]`) by base name,
// returning its value AST and type param names. Tries same-module first (via
// ctx.outline->type_aliases), then cross-module (via symbol_table +
// ctx.all_interfaces->generic_type_aliases). Returns {nullptr, empty} when
// `base_name` does not name a generic alias (callers fall through to their
// existing behavior).
struct GenericAliasLookupResult {
    const natpy::frontend::AstNode* value = nullptr;
    std::vector<std::string> type_param_names;
    bool found = false;
};

GenericAliasLookupResult lookup_generic_alias(const std::string& base_name, const AnnotationContext& ctx,
                                              const std::string& base_prefix = std::string()) {
    // `m.Alias[...]`: the generic alias of the module `m` names (`import m`, `import m as x`).
    if (!base_prefix.empty()) {
        if (ctx.all_interfaces == nullptr) return {nullptr, {}, false};
        std::map<std::string, std::string> bindings = module_bindings_of(ctx.outline);
        auto bit = bindings.find(base_prefix);
        if (bit == bindings.end()) return {nullptr, {}, false};
        auto mit = ctx.all_interfaces->find(bit->second);
        if (mit == ctx.all_interfaces->end()) return {nullptr, {}, false};
        auto git = mit->second.generic_type_aliases.find(base_name);
        if (git == mit->second.generic_type_aliases.end()) return {nullptr, {}, false};
        return {git->second.value, git->second.type_param_names, true};
    }
    // Same-module check
    if (ctx.outline != nullptr) {
        for (const auto& alias : ctx.outline->type_aliases) {
            if (alias.name == base_name && !alias.type_params.empty()) {
                std::vector<std::string> names;
                names.reserve(alias.type_params.size());
                for (const auto& tp : alias.type_params) names.push_back(tp.name);
                return {alias.value, std::move(names), true};
            }
        }
    }
    // Cross-module check
    if (ctx.own_interface != nullptr && ctx.all_interfaces != nullptr) {
        auto sit = ctx.own_interface->symbol_table.find(base_name);
        if (sit != ctx.own_interface->symbol_table.end()) {
            const auto& se = sit->second;
            auto mit = ctx.all_interfaces->find(se.module);
            if (mit != ctx.all_interfaces->end()) {
                auto git = mit->second.generic_type_aliases.find(se.name);
                if (git != mit->second.generic_type_aliases.end()) {
                    return {git->second.value, git->second.type_param_names, true};
                }
            }
        }
    }
    return {nullptr, {}, false};
}

// Whether `value`, a type written inside a generic alias, names one of the alias's type parameters.
bool mentions_alias_param(const AstNode& value, const std::map<std::string, std::string>& param_subst) {
    if (value.kind() == "Name") return param_subst.count(get_id(value)) != 0;
    for (const char* part : {"value", "slice", "left", "right"}) {
        const AstNode* child = value.child(part);
        if (child != nullptr && mentions_alias_param(*child, param_subst)) return true;
    }
    if (value.kind() != "Tuple" && value.kind() != "List") return false;
    for (const AstValue& v : value.list("elts")) {
        if (v.is_node() && mentions_alias_param(v.as_node(), param_subst)) return true;
    }
    return false;
}

// Renders a generic alias's value AST node with type parameters substituted
// by their concrete C++ type strings, returning a BareType (same contract as
// bare_type_of -- the caller applies Ref<...>/NullableRef<...>/std::optional<
// ...> wrapping). For a Name node, checks the substitution map first; for a
// Subscript, renders the base name and substitutes args; for a BinOp (X|None),
// renders the base with substitution and wraps as nullable.
BareType bare_type_from_alias_value(const AstNode* value,
                                      const std::map<std::string, std::string>& param_subst,
                                      const AnnotationContext& ctx) {
    if (value == nullptr) return {"NatPy::rt::object", false, false};
    if (value->kind() == "Name") {
        auto it = param_subst.find(get_id(*value));
        if (it != param_subst.end()) {
            // The concrete arg's C++ string is already the complete storage
            // spelling ("int64_t", "NatPy::rt::Ref<...>", a bare "T"), so it
            // carries `is_type_param` -- the flag that tells wrap_nullable/
            // wrap_non_nullable this needs no wrapper of their own -- rather
            // than a value-vs-reference classification it cannot recover from
            // a string.
            BareType out;
            out.inner = it->second;
            out.ok = true;
            out.is_type_param = true;
            return out;
        }
        return bare_type_of(*value, ctx);
    }
    if (value->kind() == "BinOp") {
        // `type Maybe[T] = T | None`: the alias's own `| None` applies to
        // whatever the argument substitutes to, which is exactly what
        // `Nullable<...>` spells for any of them -- a value type, a reference
        // handle, another still-opaque type parameter (generics.md §7).
        const AstNode* left = value->child("left");
        const AstNode* right = value->child("right");
        const AstNode* non_none = nullptr;
        if (left != nullptr && right != nullptr) {
            if (is_none_literal_ast(*right)) non_none = left;
            else if (is_none_literal_ast(*left)) non_none = right;
        }
        if (non_none != nullptr) {
            BareType inner = bare_type_from_alias_value(non_none, param_subst, ctx);
            std::string spelled = wrap_non_nullable(inner, false);
            BareType out;
            out.inner = "NatPy::rt::Nullable<" + spelled + ">";
            out.ok = true;
            // Already the complete storage spelling: neither wrapper may add to it.
            out.is_type_param = true;
            return out;
        }
    }
    if (value->kind() == "Subscript") {
        const AstNode* base = value->child("value");
        const AstNode* slice = value->child("slice");
        std::string base_name = base != nullptr && base->kind() == "Name" ? get_id(*base) : "";
        // Collect rendered argument strings
        auto render_arg = [&](const AstNode& arg_node) -> std::string {
            // `list[T]` inside the alias's value is itself written in the alias's parameters.
            if (mentions_alias_param(arg_node, param_subst)) {
                return wrap_non_nullable(bare_type_from_alias_value(&arg_node, param_subst, ctx), false);
            }
            return full_cpp_type(&arg_node, ctx, false);
        };
        std::vector<std::string> arg_ts;
        if (slice != nullptr) {
            if (slice->kind() == "Tuple") {
                for (const AstValue& v : slice->list("elts")) {
                    if (!v.is_node()) continue;
                    if (v.as_node().kind() == "List") {  // `Callable[[A, B], R]`'s parameters
                        for (const AstValue& p : v.as_node().list("elts")) {
                            if (p.is_node()) arg_ts.push_back(render_arg(p.as_node()));
                        }
                        continue;
                    }
                    arg_ts.push_back(render_arg(v.as_node()));
                }
            } else {
                arg_ts.push_back(render_arg(*slice));
            }
        }
        std::string joined;
        for (size_t i = 0; i < arg_ts.size(); ++i) {
            if (i != 0) joined += ", ";
            joined += arg_ts[i];
        }
        // Dispatch by base name
        if (base_name == "tuple") {
            if (const AstNode* elem = var_tuple_elem_annotation(slice)) {
                return {var_tuple_class_name(ctx) + "<" + render_arg(*elem) + ">", false, true};
            }
            return {"std::tuple<" + joined + ">", true};
        }
        if (base_name == "Callable") {
            if (!arg_ts.empty()) {
                std::string ret = arg_ts.back();
                std::string paramsJoined;
                for (size_t i = 0; i + 1 < arg_ts.size(); ++i) {
                    if (i != 0) paramsJoined += ", ";
                    paramsJoined += arg_ts[i];
                }
                return {"NatPy::rt::Function<" + ret + "(" + paramsJoined + ")>", true};
            }
            return {"NatPy::rt::Function<void()>", true};
        }
        // Generic class
        if (!base_name.empty()) {
            ClassOrigin origin = resolve_class_name(base_name, ctx);
            if (origin.found) {
                std::string qn = (ctx.own_interface && origin.module == ctx.own_interface->dotted_name)
                                     ? origin.name
                                     : module_namespace(origin.module) + "::" + origin.name;
                return {qn + "<" + joined + ">", origin.is_value_type, true};
            }
            return {"NatPy::rt::object", false, false};
        }
        return {"NatPy::rt::object", false, false};
    }
    if (value->kind() == "BinOp") {
        // Only handles T | None (the only supported union)
        const AstNode* op = value->child("op");
        const AstNode* left = value->child("left");
        const AstNode* right = value->child("right");
        if (op != nullptr && op->kind() == "BitOr" && left != nullptr && right != nullptr) {
            const AstNode* base_expr = is_none_literal_ast(*right) ? left : (is_none_literal_ast(*left) ? right : left);
            if (base_expr != nullptr) {
                BareType bare = bare_type_from_alias_value(base_expr, param_subst, ctx);
                // Return a nullable-wrapped result already fully rendered.
                // The caller (bare_type_of -> full_cpp_type) expects a BareType,
                // but for X|None the wrapping IS the full type. We return the
                // full wrapped string here and mark it as non-value so the
                // caller's wrap_non_nullable won't double-wrap.
                return {wrap_nullable(bare), false, true};
            }
        }
        return bare_type_of(*value, ctx);
    }
    return bare_type_of(*value, ctx);
}

// Combines resolve_alias_ast's own-module chain-walk with cross_module_alias_
// type's fallback: returns the imported alias's already-resolved ResolvedType
// when `expr` (after own-module substitution) is still a bare Name naming a
// cross-module alias, else nullopt (either it substituted to something else,
// or it's an ordinary class/type-parameter Name -- either way the caller's
// existing AST-based dispatch handles it unchanged).
std::optional<ResolvedType> qualified_alias_type(const AstNode& expr, const AnnotationContext& ctx);

std::optional<ResolvedType> resolve_cross_module_alias_ast(const AstNode* expr, const AnnotationContext& ctx) {
    const AstNode* substituted = resolve_alias_ast(expr, ctx);
    if (substituted != nullptr && substituted->kind() == "Attribute") return qualified_alias_type(*substituted, ctx);
    if (substituted == nullptr || substituted->kind() != "Name") return std::nullopt;
    return cross_module_alias_type(get_id(*substituted), ctx);
}

std::string full_cpp_type(const AstNode* expr, const AnnotationContext& ctx, bool as_param);

// Returns the virtual module (`cython`, `cython.libcpp`, `cython.libc.stdint`)
// and real symbol name for a bare identifier imported via
// `from <virtual-module> import <name>` (optionally `as <alias>`) in ctx's
// own module -- e.g. `int8_t` for `from cython.libc.stdint import int8_t`,
// or `("cython", "int")` for `cy_int` given `from cython import int as
// cy_int`. outline.cpp's is_recognized_external_module skips these imports
// entirely (no ImportDecl is ever created for them -- sema/types.cpp's
// build_symbol_context carries the identical comment/workaround for the
// checker's own TypeResolver::resolve_name), so unlike an ordinary class
// import this can't be looked up through ctx.outline->imports and has to
// scan the raw AST directly. Mirrors that checker-side scan; needed again
// here because this AST-walking codegen path never routes through
// TypeResolver at all (see this file's other "duplicate the minimal lookup"
// precedents, e.g. the `type[C]` Subscript branch below).
std::optional<std::pair<std::string, std::string>> virtual_module_import_owner(const std::string& id,
                                                                                  const AnnotationContext& ctx) {
    if (ctx.outline == nullptr) return std::nullopt;
    for (const AstValue& stmt_val : ctx.outline->ast.list("body")) {
        if (!stmt_val.is_node()) continue;
        const AstNode& stmt = stmt_val.as_node();
        if (stmt.kind() != "ImportFrom") continue;
        std::string mod = stmt.string_field("module").value_or("");
        if (!sema::is_virtual_module(mod)) continue;
        for (const AstValue& alias_val : stmt.list("names")) {
            if (!alias_val.is_node()) continue;
            const AstNode& alias_node = alias_val.as_node();
            std::string sym_name = alias_node.string_field("name").value_or("");
            if (sym_name.empty()) continue;
            std::string local = alias_node.string_field("asname").value_or(sym_name);
            if (local == id) return std::make_pair(mod, sym_name);
        }
    }
    return std::nullopt;
}

// The erased `IntEnum`/`StrEnum` class a bare annotation name refers to, or
// null. Own module first, then any interface in scope -- the AST path has only
// the spelling to go on, and an enum name is not otherwise ambiguous here.
const natpy::sema::ClassInterface* erased_enum_by_bare_name(const std::string& name, const AnnotationContext& ctx) {
    auto erased = [](const natpy::sema::ClassInterface* ci) {
        return ci != nullptr && natpy::sema::is_erased_enum_kind(ci->enum_kind) ? ci : nullptr;
    };
    if (ctx.own_interface != nullptr) {
        auto it = ctx.own_interface->classes.find(name);
        if (it != ctx.own_interface->classes.end()) return erased(&it->second);
    }
    if (ctx.all_interfaces != nullptr) {
        for (const auto& [mod, iface] : *ctx.all_interfaces) {
            (void)mod;
            auto cit = iface.classes.find(name);
            if (cit != iface.classes.end()) {
                if (const natpy::sema::ClassInterface* hit = erased(&cit->second)) return hit;
            }
        }
    }
    return nullptr;
}

// The bare (unwrapped, nullability stripped) C++ type of an imported alias's already-resolved
// type (`from m import Triangle`): bare_reference_inner_type is exactly what cpp_storage_type would
// put inside Ref<...>, which a Reference/Interface-category alias needs; every other alias's
// non-nullable cpp_storage_type is already the bare, unwrapped spelling -- a Value-category type, and
// the shapes cpp_storage_type spells without a handle whatever their category (a fixed tuple, a
// `Callable`, a native C++ type), which wrap_nullable then makes `std::optional`, as it does for them.
// `ctx` classifies the nested arguments (`Vec` in `tuple[Vec, Vec, Vec]`), which the alias's TypeId
// carries without a category.
BareType bare_of_cross_module_alias(ResolvedType rt, const AnnotationContext& ctx) {
    rt.set_nullable(false);
    std::string current_module = ctx.own_interface != nullptr ? ctx.own_interface->dotted_name : "";
    const bool unwrapped = rt.category == TypeCategory::Value || rt.is_native_cpp ||
                           is_native_cpp_module(rt.id.module) ||
                           (rt.id.module.empty() && (rt.id.name == "tuple" || rt.id.name == "Callable"));
    std::string inner = unwrapped ? cpp_storage_type(rt, current_module, &ctx)
                                  : bare_reference_inner_type(rt, current_module, &ctx);
    return BareType{inner, unwrapped, true, false};
}

BareType bare_type_of(const AstNode& expr, const AnnotationContext& ctx) {
    const std::string& k = expr.kind();
    // An `IntEnum`/`StrEnum` annotation erases to its underlying primitive
    // (value-vs-reference.md §7) -- same rule cpp_storage_type applies on the
    // ResolvedType path, applied here for the AST-based path (local variable
    // annotations), which is the only one that can see nested nullability.
    if (k == "Name" || k == "Attribute") {
        std::string bare_name;
        if (k == "Name") {
            bare_name = get_id(expr);
        } else if (std::optional<std::string> a = expr.string_field("attr")) {
            bare_name = *a;
        }
        const natpy::sema::ClassInterface* eci =
            bare_name.empty() ? nullptr : erased_enum_by_bare_name(bare_name, ctx);
        // The bare `IntEnum`/`StrEnum` base names no declared class, so erased_enum_by_bare_name never sees it.
        if (eci == nullptr && k == "Name" && bare_name == "IntEnum") return {"int64_t", true};
        if (eci == nullptr && k == "Name" && bare_name == "StrEnum") {
            return {qualified_class_name(TypeId{"builtins", "str", {}}, ctx.own_interface->dotted_name, &ctx), false};
        }
        if (eci != nullptr) {
            if (eci->enum_kind == natpy::sema::EnumKind::IntEnum) return {"int64_t", true};
            return {qualified_class_name(TypeId{"builtins", "str", {}}, ctx.own_interface->dotted_name, &ctx), false};
        }
    }
    if (k == "Name") {
        std::string id = get_id(expr);
        if (ctx.active_type_params.count(id) != 0) {
            // A bare occurrence of the enclosing generic definition's own
            // type parameter (e.g. `previous: T = ...`, or the `T` inside
            // `out: list[T] = []`, both reached only through this
            // AST-walking path -- a param/return/field position instead
            // goes through cpp_storage_type's ResolvedType::is_type_param
            // check, which this mirrors). Checked before the primitive-name
            // shortcuts below since a type parameter could in principle
            // shadow one of those spellings.
            return {id, false, true, true};
        }
        // An imported alias reached as one member of a larger annotation (`Triangle | None`,
        // `list[Triangle]`): it has no AST of its own here, only its defining module's resolved type.
        if (std::optional<ResolvedType> cross = cross_module_alias_type(id, ctx)) {
            return bare_of_cross_module_alias(*cross, ctx);
        }
        if (id == "int") return {"int64_t", true};
        if (id == "float") return {"double", true};
        if (id == "bool") return {"bool", true};
        if (id == "str") {
            // `str` is a real, non-generic stdlib class -- prefer the local
            // alias (`Ref<str>` over `Ref<NatPy::builtins::str>`) when the
            // .cpp emitter's alias table is present; the builtins module may
            // be keyed as either "builtins" or "natpy_stdlib.builtins".
            if (std::optional<std::string> alias = local_import_alias("builtins", "str", &ctx)) return {*alias, false};
            if (std::optional<std::string> alias = local_import_alias("natpy_stdlib.builtins", "str", &ctx)) return {*alias, false};
            return {"NatPy::builtins::str", false};
        }
        if (id == "object") return {"NatPy::rt::object", false};
        if (id == "Any") {
            // `Any` erased to `object` (mirrors sema/types.cpp's
            // resolve_name): the `typing.py` placeholder `class Any` never
            // actually renders. `ContextManager`/`Supports*` are real
            // interfaces now and fall through to ordinary class resolution.
            return {"NatPy::rt::object", false};
        }
        if (id == "type") return {"NatPy::rt::type", false};
        // sema's resolve_name: the runtime root stands for it.
        if (id == "BaseException") return {"NatPy::rt::Exception", false};
        if (natpy::sema::is_builtin_exception_name(id)) {
            // Builtin runtime-library exception types (see sema/types.cpp's
            // matching resolve_name case): not in any module's symbol_table
            // (they aren't user- or import-declared), so resolve_class_name
            // below would otherwise misclassify them as an unresolvable
            // `object` fallback.
            return {"NatPy::rt::" + id, false};
        }
        ClassOrigin origin = resolve_class_name(id, ctx);
        if (origin.found) {
            std::string qualified;
            if (std::optional<std::string> alias = local_import_alias(origin.module, origin.name, &ctx)) {
                qualified = *alias;
            } else {
                qualified = (origin.module.empty() || (ctx.own_interface && origin.module == ctx.own_interface->dotted_name))
                                 ? origin.name
                                 : module_namespace(origin.module) + "::" + origin.name;
            }
            // A BARE reference to a fully-defaulted generic class (`b: Box =
            // Box(5)`, PEP 696) needs its default args spelled out here --
            // `Box` alone never names a complete type (generics.md's
            // "Resolved" section on defaulted type parameters).
            const natpy::sema::ClassInterface* ci = find_class_interface_anywhere(origin.module, origin.name, ctx);
            std::string current_module = ctx.own_interface != nullptr ? ctx.own_interface->dotted_name : "";
            qualified += generic_default_args_suffix(ci, current_module, ctx);
            return {qualified, origin.is_value_type};
        }
        // A virtual-module native scalar type imported bare (`from
        // cython.libc.stdint import int8_t`, `from cython import int as
        // cy_int`) instead of accessed through its dotted module path
        // (`cython.int`, handled by the Attribute branch's find_native_type
        // call below). Pointer/libcpp-container/libcpp-iterator native
        // types need subscript args to form a complete type and can't be
        // named this way (mirrors the Attribute branch's own fallthrough
        // for the same shapes); this only completes for a plain scalar.
        if (auto vm = virtual_module_import_owner(id, ctx)) {
            if (const sema::NativeTypeInfo* nti = sema::find_native_type(vm->first, vm->second)) {
                if (!(nti->is_pointer || nti->is_libcpp_container || nti->is_libcpp_iterator)) {
                    return {nti->cpp_type, true};
                }
            }
        }
        // Unknown name (builtin container bare, e.g. "Callable" used oddly,
        // or a genuinely unresolvable reference): best-effort fallback.
        return {"NatPy::rt::object", false, false};
    }
    if (k == "Attribute") {
        auto prefix_leaf = dotted_prefix_and_leaf(expr);
        if (!prefix_leaf.has_value()) return {"NatPy::rt::object", false, false};
        // `m.Alias`, one member of a larger annotation (`list[geo.Tri]`): its defining module's resolved type.
        if (std::optional<ResolvedType> alias = qualified_alias_type(expr, ctx)) {
            return bare_of_cross_module_alias(*alias, ctx);
        }

        // Handle native C++ types by table lookup: any virtual module prefix.
        const sema::NativeTypeInfo* nti = sema::find_native_type(prefix_leaf->first, prefix_leaf->second);
        if (nti != nullptr) {
            if (nti->is_pointer || nti->is_libcpp_container || nti->is_libcpp_iterator) {
                // These need subscript args to form a complete type; fall through.
                return {"NatPy::rt::object", false, false};
            }
            // Primitives from cython, cython.libc.stdint, etc.: render as C++ type.
            return {nti->cpp_type, true};
        }

        std::map<std::string, std::string> bindings = module_bindings_of(ctx.outline);
        auto bit = bindings.find(prefix_leaf->first);
        std::string module = bit != bindings.end() ? bit->second : prefix_leaf->first;
        const natpy::sema::ClassInterface* ci = find_class_interface_anywhere(module, prefix_leaf->second, ctx);
        std::string qualified;
        if (std::optional<std::string> alias = local_import_alias(module, prefix_leaf->second, &ctx)) {
            qualified = *alias;
        } else {
            qualified = (ctx.own_interface && module == ctx.own_interface->dotted_name) ? prefix_leaf->second
                                                                                          : module_namespace(module) + "::" + prefix_leaf->second;
        }
        return {qualified, ci != nullptr && ci->is_value_type, ci != nullptr};
    }
    if (k == "Subscript") {
        const AstNode* base = expr.child("value");
        const AstNode* slice = expr.child("slice");
        std::string base_name = base != nullptr && base->kind() == "Name" ? get_id(*base) : "";
        std::string base_module;
        if (base != nullptr && base->kind() == "Attribute") {
            auto prefix_leaf = dotted_prefix_and_leaf(*base);
            if (prefix_leaf.has_value()) {
                base_module = prefix_leaf->first;
                base_name = prefix_leaf->second;
            }
        } else if (base != nullptr && base->kind() == "Name") {
            // A virtual-module native container/pointer type imported bare
            // (`from cython.libcpp import unordered_map`) instead of
            // accessed through its dotted module path -- same
            // bare-vs-dotted gap the scalar Name branch above closes, just
            // for the pointer/libcpp-container/libcpp-iterator shapes this
            // Subscript branch handles. Resolving base_module/base_name
            // here (to the real, possibly-de-aliased symbol name) lets the
            // ordinary `is_virtual_module(base_module)` check just below
            // fire exactly as it already does for the dotted spelling.
            if (auto vm = virtual_module_import_owner(base_name, ctx)) {
                base_module = vm->first;
                base_name = vm->second;
            }
        }

        // Helper to collect rendered argument strings from the slice
        auto collect_args = [&]() -> std::vector<std::string> {
            std::vector<std::string> arg_ts;
            if (slice != nullptr) {
                if (slice->kind() == "Tuple") {
                    for (const AstValue& v : slice->list("elts")) {
                        if (v.is_node()) arg_ts.push_back(type_arg_cpp(v.as_node(), ctx));
                    }
                } else {
                    arg_ts.push_back(type_arg_cpp(*slice, ctx));
                }
            }
            return arg_ts;
        };

        // Handle native pointer/libcpp types by table lookup: any virtual module.
        if (!base_module.empty() && sema::is_virtual_module(base_module)) {
            const sema::NativeTypeInfo* nti = sema::find_native_type(base_module, base_name);
            if (nti != nullptr && (nti->is_pointer || nti->is_libcpp_container || nti->is_libcpp_iterator)) {
                std::vector<std::string> arg_ts = collect_args();
                std::string joined;
                for (size_t i = 0; i < arg_ts.size(); ++i) {
                    if (i != 0) joined += ", ";
                    joined += arg_ts[i];
                }
                if (nti->is_pointer) {
                    return {arg_ts.empty() ? "void*" : arg_ts[0] + "*", true};
                }
                // Note: bare_type_of is only called in AST contexts where base
                // is a Name/Attribute literal, so we hardcode the C++ spelling
                // by type name here rather than going through the full table.
                if (base_name == "vector") return {"std::vector<" + joined + ">", true};
                if (base_name == "vector_iterator") return {"std::vector<" + joined + ">::iterator", true};
                if (base_name == "unordered_map") return {"std::unordered_map<" + joined + ">", true};
                if (base_name == "unordered_map_iterator") return {"std::unordered_map<" + joined + ">::iterator", true};
                if (base_name == "unordered_set") return {"std::unordered_set<" + joined + ">", true};
                if (base_name == "unordered_set_iterator") return {"std::unordered_set<" + joined + ">::iterator", true};
                return {"NatPy::rt::object", false, false};
            }
        }
        // `list`/`dict`/`set`/`frozenset` are real, generic stdlib classes,
        // so `list[T]`/`dict[K, V]`/`set[T]`/`frozenset[T]` fall through to
        // the generic user-defined-class-instantiation fallback below
        // (same mechanism `Box[T]` already uses), which resolves them via
        // `resolve_class_name` + `ci->type_params` instead of a bare name
        // string.
        if (base_name == "tuple") {
            // `tuple[T0, ..., Tn]` -> `std::tuple<T0, ..., Tn>` (tuple.md §2 /
            // operators-dunders.md §6's multi-dim-subscript worked example).
            // `is_value = true` so wrap_non_nullable/wrap_nullable spell it
            // bare / `const std::tuple<...>&` rather than `Ref<...>`-wrapping
            // it, the same treatment as Callable's std::function above.
            if (const AstNode* elem = var_tuple_elem_annotation(slice)) {
                return {var_tuple_class_name(ctx) + "<" + full_cpp_type(elem, ctx, false) + ">", false};
            }
            std::vector<std::string> elem_ts;
            if (slice != nullptr) {
                if (slice->kind() == "Tuple") {
                    for (const AstValue& v : slice->list("elts")) {
                        if (v.is_node()) elem_ts.push_back(type_arg_cpp(v.as_node(), ctx));
                    }
                } else {
                    elem_ts.push_back(type_arg_cpp(*slice, ctx));
                }
            }
            std::string joined;
            for (size_t i = 0; i < elem_ts.size(); ++i) {
                if (i != 0) joined += ", ";
                joined += elem_ts[i];
            }
            return {"std::tuple<" + joined + ">", true};
        }
        // typing.Iterable[T]/Iterator[T]/Sequence[T]/Mapping[K, V] are all
        // real, ordinary pure-Python stdlib classes (natpy_stdlib/
        // builtins.py) -- not annotation-only markers like Protocol/Generic/
        // ABC (sema/types.cpp's resolve_name). `base_name` for any of these
        // four always resolves through `resolve_class_name` below (a real,
        // generic `ClassInterface` with `ci->type_params` non-empty),
        // falling straight into the ordinary "user-defined generic class
        // instantiation" branch further down -- no special case needed here.
        if (base_name == "type" && base_module.empty()) {
            // `type[C]` (this feature's own annotation form; mirrors
            // sema/types.cpp's resolve_subscript "type[C]" branch) -- the
            // concrete nested `<Class>::type` descriptor (emit_header.cpp's
            // emit_type_descriptor), not `NatPy::builtins::type` itself.
            // Needed again here (not just in sema/types.cpp) since this
            // AST-walking codegen path never routes through TypeResolver
            // (see the generic-class-instantiation branch below's own
            // comment for the same "duplicate the minimal lookup"
            // convention already established in this file). `is_value =
            // false` so the wrap_* helpers below `Ref<...>`-wrap it, like
            // any other reference-category class.
            if (slice != nullptr) {
                // A builtin class with no compiled descriptor: the flat `type` (sema's is_descriptorless_builtin_class).
                if (slice->kind() == "Name") {
                    std::string n = slice->string_field("id").value_or("");
                    if (n == "int" || n == "float" || n == "bool" || n == "object" ||
                        natpy::sema::is_builtin_exception_name(n)) {
                        return {"NatPy::rt::type", false};
                    }
                }
                BareType inner = bare_type_of(*slice, ctx);
                // `type[T]` for a generic (PEP 695) type parameter `T`
                // (repro: `def check[T: Base](item_type: type[T])`):
                // `T::type_npy7` is ill-formed here -- `T` names a
                // *dependent* type inside the template, and (worse) `T`
                // itself is deduced, at any call site, as the WHOLE
                // `Ref<Derived::type_npy7>` handle (mirroring the ordinary
                // bare `x: T` parameter convention just below: template
                // argument deduction only ever sees the caller's concrete
                // C++ argument type, never "the class inside the handle"),
                // not the bare class `Derived` -- so appending `::type_npy7`
                // would be reaching for a nested type that doesn't exist on
                // `T` even once concrete. Returning `inner` verbatim (its
                // `is_type_param` flag intact) instead spells this parameter
                // as plain `T`, exactly like `x: T` -- which both compiles
                // (no dependent name at all) and keeps `T` appearing in the
                // parameter list so ordinary template argument deduction
                // from the call-site's `type[Concrete]`-valued argument
                // (`Ref<Concrete::type_npy7>`) still works.
                if (inner.is_type_param) {
                    inner.inner += "__desc";
                    return inner;
                }
                return {inner.inner + "::type_npy7", false};
            }
        }
        if (base_name == "Callable") {
            // `Callable[[A, B], R]` -> `std::function<R(A, B)>` (control-flow.md
            // §2's closure target-type routing). `slice` is
            // Tuple([List([A, B]), R]); marked `is_value = true` so the
            // wrap_* helpers below spell it bare / `const std::function<...>&`
            // rather than `Ref<std::function<...>>` -- std::function is a
            // value type here, never a refcounted NatPy reference type.
            std::string ret_t = "void";
            std::vector<std::string> arg_ts;
            if (slice != nullptr && slice->kind() == "Tuple") {
                const std::vector<AstValue>& elts = slice->list("elts");
                if (!elts.empty() && elts[0].is_node() && elts[0].as_node().kind() == "List") {
                    for (const AstValue& av : elts[0].as_node().list("elts")) {
                        if (av.is_node()) arg_ts.push_back(full_cpp_type(&av.as_node(), ctx, false));
                    }
                }
                // `-> None` (e.g. `Callable[[Box, object | None], None]`): `full_cpp_type`
                // has no "None annotation" case of its own (it's a return-type-only
                // spelling, never a real value's type), so calling it on the bare `None`
                // literal node falls through to the boxed-`object` default instead of
                // `void` -- mirrors std_function_type's `ret_is_none` check for the
                // ResolvedType-only path just above in this file.
                if (elts.size() > 1 && elts[1].is_node() && !is_none_literal_ast(elts[1].as_node())) {
                    ret_t = full_cpp_type(&elts[1].as_node(), ctx, false);
                }
            }
            std::string joined;
            for (size_t i = 0; i < arg_ts.size(); ++i) {
                if (i != 0) joined += ", ";
                joined += arg_ts[i];
            }
            return {"NatPy::rt::Function<" + ret_t + "(" + joined + ")>", true};
        }
        // A user-defined generic class instantiation (`Box[int]`,
        // generics.md §4) reached from raw annotation AST -- e.g. a local
        // variable declaration `b: Box[int] = Box(5)`. Mirrors
        // sema/types.cpp's resolve_subscript generic-class branch, needed
        // again here since this AST-walking codegen path never routes
        // through TypeResolver (see resolve_alias_ast's comment above for
        // the same "duplicate the minimal lookup" convention this codebase
        // already established for type aliases).
        if (!base_name.empty()) {
            ClassOrigin origin = resolve_class_name(base_name, ctx);
            const natpy::sema::ClassInterface* ci =
                origin.found ? find_class_interface_anywhere(origin.module, origin.name, ctx) : nullptr;
            if (ci != nullptr && !ci->type_params.empty()) {
                std::vector<std::string> arg_ts;
                if (slice != nullptr) {
                    if (slice->kind() == "Tuple") {
                        for (const AstValue& v : slice->list("elts")) {
                            if (v.is_node()) arg_ts.push_back(type_arg_cpp(v.as_node(), ctx));
                        }
                    } else {
                        arg_ts.push_back(type_arg_cpp(*slice, ctx));
                    }
                }
                std::string qualified;
                if (std::optional<std::string> alias = local_import_alias(origin.module, origin.name, &ctx)) {
                    qualified = *alias;
                } else {
                    qualified = (ctx.own_interface && origin.module == ctx.own_interface->dotted_name)
                                    ? origin.name
                                    : module_namespace(origin.module) + "::" + origin.name;
                }
                std::string joined;
                for (size_t i = 0; i < arg_ts.size(); ++i) {
                    if (i != 0) joined += ", ";
                    joined += arg_ts[i];
                }
                return {qualified + "<" + joined + ">", ci->is_value_type};
            }
        }
        // Generic type alias subscript (`type Pair[T] = tuple[T, T]`;
        // `Pair[int]` here). Checked after the generic-class-instantiation
        // branch above (which already handled real classes with type params)
        // -- if the base name isn't a class but IS a generic alias, look it
        // up, build a substitution map, and render via bare_type_from_alias_value.
        if (!base_name.empty()) {
            GenericAliasLookupResult gar = lookup_generic_alias(base_name, ctx, base_module);
            if (gar.found && !gar.type_param_names.empty()) {
                // Collect concrete arg C++ type strings from the Subscript's
                // slice node.
                std::vector<std::string> arg_ts;
                if (slice != nullptr) {
                    if (slice->kind() == "Tuple") {
                        for (const AstValue& v : slice->list("elts")) {
                            if (v.is_node()) arg_ts.push_back(type_arg_cpp(v.as_node(), ctx));
                        }
                    } else {
                        arg_ts.push_back(type_arg_cpp(*slice, ctx));
                    }
                }
                if (!arg_ts.empty()) {
                    std::map<std::string, std::string> param_subst;
                    for (size_t i = 0; i < gar.type_param_names.size() && i < arg_ts.size(); ++i) {
                        param_subst[gar.type_param_names[i]] = arg_ts[i];
                    }
                    return bare_type_from_alias_value(gar.value, param_subst, ctx);
                }
            }
        }
        // Anything else generic-shaped: best-effort, not exercised by any
        // fixture's declared-local subscripted type.
        return {"NatPy::rt::object", false, false};
    }
    return {"NatPy::rt::object", false, false};
}

std::string wrap_non_nullable(const BareType& b, bool as_param) {
    if (b.is_type_param) return b.inner;  // never Ref<T>-wrapped -- see BareType::is_type_param
    if (b.is_value) return as_param ? "const " + b.inner + "&" : b.inner;
    return "NatPy::rt::Ref<" + b.inner + ">";
}

std::string wrap_nullable(const BareType& b) {
    // `T | None` -- see cpp_storage_type's is_type_param branch for why
    // `Nullable<T>` rather than a category-chosen wrapper. The two renderers
    // must agree: this path handles annotations reached as raw AST.
    if (b.is_type_param) return "NatPy::rt::Nullable<" + b.inner + ">";
    if (b.is_value) return "std::optional<" + b.inner + ">";
    return "NatPy::rt::NullableRef<" + b.inner + ">";
}

// The member annotations of a union annotation -- a flattened `A | B | ...` chain, or
// `Union[...]`/`Optional[...]`'s elements (nested ones included) -- or nothing when `expr` isn't
// one. Mirrors sema/types.cpp's resolve_union_of (unions.md §1), which this AST-walking path
// must agree with.
void collect_union_arm_asts(const AstNode& expr, const AnnotationContext& ctx, std::vector<const AstNode*>& out) {
    const AstNode* e = resolve_alias_ast(&expr, ctx);
    if (e->kind() == "BinOp") {
        const AstNode* op = e->child("op");
        if (op != nullptr && op->kind() == "BitOr" && e->child("left") != nullptr && e->child("right") != nullptr) {
            collect_union_arm_asts(*e->child("left"), ctx, out);
            collect_union_arm_asts(*e->child("right"), ctx, out);
            return;
        }
    }
    if (e->kind() == "Subscript" && e->child("value") != nullptr && e->child("slice") != nullptr) {
        const AstNode* base = e->child("value");
        std::string base_name = base->kind() == "Name" ? base->string_field("id").value_or("")
                                : base->kind() == "Attribute" ? base->string_field("attr").value_or("")
                                                              : std::string();
        const AstNode* slice = e->child("slice");
        if (base_name == "Union" || base_name == "Optional") {
            if (slice->kind() == "Tuple") {
                for (const AstValue& v : slice->list("elts")) {
                    if (v.is_node()) collect_union_arm_asts(v.as_node(), ctx, out);
                }
            } else {
                collect_union_arm_asts(*slice, ctx, out);
            }
            if (base_name == "Optional") out.push_back(nullptr);  // the implicit `None` member
            return;
        }
    }
    out.push_back(e);
}

// The C++ type of a `X | None`/`Optional[X]` annotation (unions.md §1): the sole non-None
// member's own (possibly nullable) storage. A real 2+-non-None-member union is only legal in a
// parameter annotation (expanded into overloads by sema before this ever runs, functions-and-
// calls.md §11); it never reaches this AST-level renderer, which handles only the plain-
// nullability shape. nullopt when `expr` isn't this shape at all.
std::optional<std::string> union_annotation_cpp_type(const AstNode& expr, const AnnotationContext& ctx, bool as_param) {
    std::vector<const AstNode*> arm_asts;
    collect_union_arm_asts(expr, ctx, arm_asts);
    if (arm_asts.size() < 2) return std::nullopt;
    bool saw_none = false;
    std::vector<BareType> arms;
    for (const AstNode* a : arm_asts) {
        if (a == nullptr || is_none_literal_ast(*a)) {
            saw_none = true;
            continue;
        }
        BareType b = bare_type_of(*a, ctx);
        bool dup = false;
        for (const BareType& existing : arms) dup = dup || existing.inner == b.inner;
        if (!dup) arms.push_back(b);
    }
    if (arms.size() != 1) return std::nullopt;
    return saw_none ? wrap_nullable(arms[0]) : wrap_non_nullable(arms[0], as_param);
}

std::string type_arg_cpp(const AstNode& arg, const AnnotationContext& ctx) {
    if (is_none_literal_ast(arg)) {
        return qualified_class_name(TypeId{"builtins", "_NoneType", {}}, ctx.own_interface->dotted_name, &ctx);
    }
    return full_cpp_type(&arg, ctx, false);
}

std::string full_cpp_type(const AstNode* expr, const AnnotationContext& ctx, bool as_param) {
    if (expr == nullptr) return "NatPy::rt::Ref<NatPy::rt::object>";
    if (std::optional<ResolvedType> cross = resolve_cross_module_alias_ast(expr, ctx)) {
        std::string current_module = ctx.own_interface != nullptr ? ctx.own_interface->dotted_name : "";
        return as_param ? cpp_param_type(*cross, current_module, &ctx) : cpp_storage_type(*cross, current_module, &ctx);
    }
    expr = resolve_alias_ast(expr, ctx);
    if (expr->kind() == "Subscript") {
        if (const AstNode* inner = unwrap_final_subscript(*expr)) {
            expr = resolve_alias_ast(inner, ctx);
        }
    }
    // A union annotation -- each member resolved through its own alias (`CB | None` where
    // `type CB = Callable[...]`: resolve_alias_ast above only substitutes a WHOLE bare Name).
    if (std::optional<std::string> u = union_annotation_cpp_type(*expr, ctx, as_param)) return *u;
    // A real 2+-non-None-member union reaching here at all is unreachable for any program sema
    // accepted (unions.md: legal only in a parameter annotation, which never renders through this
    // AST-level path) -- this is a defensive fallback to the `object` handle, not a supported shape.
    if (expr->kind() == "BinOp") return "NatPy::rt::Ref<NatPy::rt::object>";
    if (expr->kind() == "Subscript") {
        const AstNode* base = expr->child("value");
        std::string base_name = base != nullptr && base->kind() == "Name" ? base->string_field("id").value_or("")
                                : base != nullptr && base->kind() == "Attribute" ? base->string_field("attr").value_or("")
                                                                                : std::string();
        if (base_name == "Union") return "NatPy::rt::Ref<NatPy::rt::object>";
    }
    BareType bare = bare_type_of(*expr, ctx);
    return wrap_non_nullable(bare, as_param);
}

}  // namespace

std::string render_type_annotation(const AstNode* annotation, const AnnotationContext& ctx, bool as_param) {
    return full_cpp_type(annotation, ctx, as_param);
}

std::optional<std::string> imported_class_alias(const std::string& module, const std::string& name,
                                                 const AnnotationContext* ctx) {
    // `ctx->import_aliases` is the same null-in-header-emission guard
    // local_import_alias (above) already honors -- AnnotationContext's own
    // doc comment says it's "Always null in the header emitter ..., so this
    // is a strict no-op for header emission". Gating on `import_aliases`
    // (rather than just `outline`/`all_interfaces`, which are set in header
    // context too) is what makes that true: without it this would return an
    // alias-shaped name a header, with no `using` declaration in scope,
    // can't actually resolve.
    if (ctx == nullptr || ctx->outline == nullptr || ctx->all_interfaces == nullptr || ctx->import_aliases == nullptr) {
        return std::nullopt;
    }
    for (const natpy::frontend::ImportDecl& imp : ctx->outline->imports) {
        if (imp.kind != natpy::frontend::ImportKind::FromImport) continue;
        if (!module.empty() && imp.module != module) continue;
        auto mit = ctx->all_interfaces->find(imp.module);
        if (mit == ctx->all_interfaces->end()) continue;
        auto cit = mit->second.classes.find(name);
        if (cit == mit->second.classes.end() || !cit->second.type_params.empty()) continue;
        for (const auto& sym : imp.symbols) {
            if (sym.name == name) {
                std::string local = sym.alias.value_or(sym.name);
                // A module-level variable or function of that name rebinds it: spell the class qualified.
                if (ctx->own_interface != nullptr && (ctx->own_interface->variables.count(local) != 0 ||
                                                      ctx->own_interface->functions.count(local) != 0)) {
                    return std::nullopt;
                }
                if (ctx->used_import_aliases != nullptr) ctx->used_import_aliases->insert(local);
                return local;
            }
        }
    }
    return std::nullopt;
}

std::string qualified_generic_class_name(const std::string& name, const AnnotationContext& ctx) {
    ClassOrigin origin = resolve_class_name(name, ctx);
    if (!origin.found) return name;
    if (ctx.own_interface != nullptr && origin.module == ctx.own_interface->dotted_name) return origin.name;
    if (std::optional<std::string> alias = local_import_alias(origin.module, origin.name, &ctx)) {
        return *alias;
    }
    if (std::optional<std::string> alias = imported_class_alias(origin.module, origin.name, &ctx)) {
        return *alias;
    }
    return module_namespace(origin.module) + "::" + origin.name;
}

namespace {
const AstNode* unwrap_none_union(const AstNode* annotation, const AnnotationContext& ctx) {
    if (annotation == nullptr) return nullptr;
    annotation = resolve_alias_ast(annotation, ctx);
    // A general union (unions.md §1) has no single member type to construct or classify: its
    // storage is the `object` handle.
    if (std::optional<std::string> u = union_annotation_cpp_type(*annotation, ctx, false)) {
        if (*u == "NatPy::rt::Ref<NatPy::rt::object>" || *u == "NatPy::rt::NullableRef<NatPy::rt::object>") {
            return nullptr;
        }
    }
    if (annotation->kind() == "Subscript") {
        const AstNode* inner = unwrap_optional_or_union_subscript_none(*annotation);
        return inner != nullptr ? inner : annotation;
    }
    if (annotation->kind() != "BinOp") return annotation;
    const AstNode* left = annotation->child("left");
    const AstNode* right = annotation->child("right");
    if (left == nullptr || right == nullptr) return annotation;
    return is_none_literal_ast(*right) ? left : (is_none_literal_ast(*left) ? right : left);
}

// cross_module_alias_type's counterpart for cpp_constructible_type/
// is_value_type_annotation, which -- unlike full_cpp_type -- need the
// UNWRAPPED inner type plus the value/reference classification
// (bare_of_cross_module_alias).
std::optional<BareType> cross_module_alias_bare(const AstNode* annotation, const AnnotationContext& ctx) {
    std::optional<ResolvedType> cross = resolve_cross_module_alias_ast(annotation, ctx);
    if (!cross.has_value()) return std::nullopt;
    return bare_of_cross_module_alias(*cross, ctx);
}
}  // namespace

std::string cpp_constructible_type(const AstNode* annotation, const AnnotationContext& ctx) {
    if (std::optional<BareType> cross = cross_module_alias_bare(annotation, ctx)) return cross->inner;
    const AstNode* effective = unwrap_none_union(annotation, ctx);
    if (effective == nullptr) return "NatPy::rt::object";
    return bare_type_of(*effective, ctx).inner;
}

bool is_value_type_annotation(const AstNode* annotation, const AnnotationContext& ctx) {
    if (std::optional<BareType> cross = cross_module_alias_bare(annotation, ctx)) return cross->is_value;
    const AstNode* effective = unwrap_none_union(annotation, ctx);
    if (effective == nullptr) return false;
    return bare_type_of(*effective, ctx).is_value;
}

const natpy::sema::ClassInterface* find_class_interface(const TypeId& id, const AnnotationContext& ctx) {
    return find_class_interface_anywhere(id.module, id.name, ctx);
}

bool base_holds_field(const natpy::sema::ClassInterface& ci, const std::string& name, const AnnotationContext& ctx) {
    std::vector<const natpy::sema::ClassInterface*> pending{&ci};
    for (size_t i = 0; i < pending.size() && i < 256; ++i) {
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
// emit_header.cpp's generator_adapter_applicable -- already returns a real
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
    return (id.module.empty() || id.module == "builtins" || id.module == "natpy_stdlib.builtins") && id.name == "list";
}

std::optional<std::vector<std::string>> resolve_aliased_container_args(const AstNode* annotation,
                                                                          const std::string& base_name,
                                                                          size_t n_args,
                                                                          const AnnotationContext& ctx) {
    if (annotation == nullptr) return std::nullopt;
    // Cross-module alias (`from m import IntList` where `type IntList =
    // list[int]` is defined in `m`): resolve_cross_module_alias_ast already
    // gives back the fully-resolved ResolvedType (TypeAlias resolution
    // happened back in S5's ResolvedInterface construction), so the element
    // types are right there in TypeId::args -- no AST node to walk.
    if (std::optional<ResolvedType> cross = resolve_cross_module_alias_ast(annotation, ctx)) {
        bool name_matches = cross->id.name == base_name || (base_name == "set" && cross->id.name == "frozenset") ||
                             (base_name == "list" && (cross->id.name == "Sequence" || cross->id.name == "_Sequence"));
        if (!name_matches || cross->id.args.size() != n_args) return std::nullopt;
        std::string current_module = ctx.own_interface != nullptr ? ctx.own_interface->dotted_name : "";
        std::vector<std::string> out;
        for (const TypeId& arg : cross->id.args) out.push_back(cpp_storage_type(nested_resolved_type(arg, &ctx), current_module, &ctx));
        return out;
    }
    // Own-module `type` alias (possibly a chain of aliases): resolve_alias_ast
    // substitutes straight through to the underlying annotation AST (a
    // `list[int]`-shaped Subscript, if that's what the chain bottoms out at).
    const AstNode* resolved = resolve_alias_ast(annotation, ctx);
    if (resolved == nullptr || resolved->kind() != "Subscript") return std::nullopt;
    const AstNode* base = resolved->child("value");
    std::string bn = base != nullptr && base->kind() == "Name" ? get_id(*base) : "";
    // A `list` literal also satisfies a `Sequence[T]`-annotated target (the abstract
    // read-only view `builtins.py`'s `class list[T](_Sequence[T])` implements): a
    // return/assignment annotated `Sequence[Base]` still builds a concrete `list`
    // (upcast at the use site), so its element type is inferable from `Sequence[T]`'s
    // own subscript exactly like a `list[T]` annotation's -- same reasoning as
    // checker.cpp's retarget_empty_container_literal sequence_compatible case.
    bool sequence_compatible = base_name == "list" && (bn == "Sequence" || bn == "_Sequence");
    if (bn != base_name && !(base_name == "set" && bn == "frozenset") && !sequence_compatible) return std::nullopt;
    const AstNode* slice = resolved->child("slice");
    if (slice == nullptr) return std::nullopt;
    std::vector<std::string> out;
    if (n_args == 1) {
        out.push_back(render_type_annotation(slice, ctx, false));
        return out;
    }
    if (slice->kind() != "Tuple") return std::nullopt;
    const std::vector<AstValue>& elts = slice->list("elts");
    if (elts.size() != n_args) return std::nullopt;
    for (const AstValue& v : elts) {
        if (!v.is_node()) return std::nullopt;
        out.push_back(render_type_annotation(&v.as_node(), ctx, false));
    }
    return out;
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
    for (int depth = 0; c != nullptr && depth < 64; ++depth) {
        if (c->dataclass.present || c->bases.empty()) return false;
        for (const natpy::sema::ResolvedFunction& m : c->methods) {
            if (m.name == "__init__") return false;
        }
        if (is_builtin_exception_id(c->bases[0].id)) return true;
        c = find_class_interface_anywhere(c->bases[0].id.module, c->bases[0].id.name, ctx);
    }
    return false;
}

natpy::sema::ResolvedType resolved_type_of_type_arg(const natpy::sema::TypeId& id, const AnnotationContext* ctx) {
    return nested_resolved_type(id, ctx);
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
std::string render_string_literal_impl(const std::string& value, bool escape_high) {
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
                if (uc < 0x20 || uc == 0x7f || (escape_high && uc >= 0x80)) {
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

size_t utf8_codepoint_count(const std::string& value) {
    size_t n = 0;
    for (char c : value) {
        // Continuation bytes (0b10xxxxxx) belong to the codepoint started by
        // the preceding lead byte; every other byte starts one.
        if ((static_cast<unsigned char>(c) & 0xC0u) != 0x80u) ++n;
    }
    return n;
}

std::string render_string_literal(const std::string& value) {
    return render_string_literal_impl(value, /*escape_high=*/true);
}

std::string render_static_str_literal(const std::string& value) {
    return "NatPy::rt::natpy_text(" + render_string_literal(value) + ")";
}

// The longest literal named by its own text: it is part of the instantiation's mangled name.
constexpr size_t kMostNamed = 48;

std::string render_shared_str_literal(const std::string& value, const std::string& str_type) {
    if (value.size() <= kMostNamed) {
        return "NatPy::rt::natpy_literal<" + str_type + ", " + render_string_literal(value) + ">()";
    }
    return "[]() -> const NatPy::rt::Ref<" + str_type + ">& { static const auto* const __s = new NatPy::rt::Ref<" +
           str_type + ">(NatPy::rt::natpy_make_ref<" + str_type + ">(" + render_static_str_literal(value) +
           ")); return *__s; }()";
}

std::string render_bytes_literal_expr(const std::string& raw, const std::string& bytes_type) {
    if (raw.size() <= kMostNamed) {
        return "NatPy::rt::natpy_bytes_literal<" + bytes_type + ", " + render_string_literal(raw) + ">()";
    }
    std::string out = "[]() -> const NatPy::rt::Ref<" + bytes_type + ">& { ";
    if (!raw.empty()) {
        out += "static const uint8_t __d[] = {";
        for (size_t i = 0; i < raw.size(); ++i) {
            if (i != 0) out += ", ";
            out += std::to_string(static_cast<unsigned>(static_cast<unsigned char>(raw[i])));
        }
        out += "}; ";
    }
    out += "static const auto* const __b = [] { auto* b = new NatPy::rt::Ref<" + bytes_type +
           ">(NatPy::rt::natpy_make_ref<" + bytes_type + ">()); ";
    if (!raw.empty()) out += "(*b)->natpy_assign_bytes(__d, " + std::to_string(raw.size()) + "); ";
    return out + "return b; }(); return *__b; }()";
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
    if (std::isnan(value)) return "std::numeric_limits<double>::quiet_NaN()";
    if (std::isinf(value)) return value > 0 ? "std::numeric_limits<double>::infinity()"
                                             : "-std::numeric_limits<double>::infinity()";
    // The fewest digits that read back as `value`.
    std::string s;
    for (int digits = 15; digits <= 17; ++digits) {
        std::ostringstream out;
        out.precision(digits);
        out << value;
        s = out.str();
        if (std::strtod(s.c_str(), nullptr) == value) break;
    }
    if (s.find('.') == std::string::npos && s.find('e') == std::string::npos &&
        s.find('E') == std::string::npos && s.find("inf") == std::string::npos &&
        s.find("nan") == std::string::npos) {
        s += ".0";
    }
    return s;
}

std::optional<bool> integer_signedness(const std::optional<ResolvedType>& type) {
    if (!type.has_value() || type->nullable) return std::nullopt;
    if (type->id.module.empty() && type->id.name == "int" && type->category == TypeCategory::Value) return true;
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
    if (!type.has_value() || type->nullable || !type->id.args.empty()) return "";
    const sema::NativeTypeInfo* nti = find_native_type(type->id.module, type->id.name);
    if (nti == nullptr || nti->is_pointer || nti->is_libcpp_container || nti->is_libcpp_iterator || nti->is_function ||
        nti->cpp_type == "void") {
        return "";
    }
    return nti->cpp_type;
}

std::string render_native_numeric_literal(const natpy::frontend::AstValue& value, const std::string& cpp_type) {
    const bool is_int = value.is_int();
    if (cpp_type == "float" || cpp_type == "double") {
        double d = is_int ? static_cast<double>(value.as_int()) : value.as_double();
        if (cpp_type == "double") return render_double_literal(d);
        if (std::isnan(d)) return "std::numeric_limits<float>::quiet_NaN()";
        if (std::isinf(d)) return d > 0 ? "std::numeric_limits<float>::infinity()" : "-std::numeric_limits<float>::infinity()";
        // The double rounded to float (what `cython.cast` gives), spelled as its shortest float literal.
        char buf[64];
        auto res = std::to_chars(buf, buf + sizeof(buf), static_cast<float>(d));
        std::string text(buf, res.ptr);
        if (text.find_first_of(".e") == std::string::npos) text += ".0";
        return text + "f";
    }
    if (is_int) return "static_cast<" + cpp_type + ">(" + render_int_literal(value.as_int()) + ")";
    // An integer literal past int64_t, accepted only into an unsigned 64-bit slot it fits.
    if (!value.big_int_digits().empty()) return "static_cast<" + cpp_type + ">(UINT64_C(" + value.big_int_digits() + "))";
    return render_double_literal(value.as_double());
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
    if (!type.is_final) return false;
    if (type.category != TypeCategory::Value) return false;
    if (type.nullable || type.is_type_param || type.is_generator || type.is_none_marker) return false;
    if (!type.id.module.empty() || !type.id.args.empty()) return false;
    return type.id.name == "int" || type.id.name == "float" || type.id.name == "bool";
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
    if (!type.is_final || type.nullable || type.is_type_param || type.is_generator || type.is_none_marker) return false;
    if (type.is_native_cpp || type.id.name != "tuple") return false;
    return is_constexpr_tuple_type_id(type.id);
}

// What eligibility and rendering of one module's `Final` initializers read besides the AST: the module's
// own interface (is `len` the builtin; which names are imported from where), every module's interface (the
// declared type of an imported tuple, for `len`), the `import m` aliases, and the arity of each own tuple
// constant accepted so far.
struct ConstexprFoldContext {
    const ResolvedInterface* iface = nullptr;
    const std::map<std::string, ResolvedInterface>* all = nullptr;
    std::map<std::string, std::string> module_aliases;  // local name -> dotted module
    std::map<std::string, int64_t> own_tuple_arity;
};

// A fixed-length `Final` tuple's declared arity (its length is static whatever its elements are).
std::optional<int64_t> final_tuple_arity(const ResolvedType& type) {
    if (!type.is_final || type.nullable || !type.id.module.empty() || type.id.name != "tuple") return std::nullopt;
    if (type.id.args.empty()) return std::nullopt;
    return static_cast<int64_t>(type.id.args.size());
}

std::optional<int64_t> imported_final_tuple_arity(const ConstexprFoldContext& fold, const std::string& module,
                                                  const std::string& name) {
    if (fold.all == nullptr) return std::nullopt;
    std::string mod = module;
    std::string nm = name;
    for (int hop = 0; hop < 8; ++hop) {
        auto mod_it = fold.all->find(mod);
        if (mod_it == fold.all->end()) return std::nullopt;
        auto var_it = mod_it->second.variables.find(nm);
        if (var_it != mod_it->second.variables.end()) return final_tuple_arity(var_it->second);
        auto sym_it = mod_it->second.symbol_table.find(nm);  // a re-export: follow it to its declaring module
        if (sym_it == mod_it->second.symbol_table.end() || sym_it->second.module.empty() ||
            (sym_it->second.module == mod && sym_it->second.name == nm)) {
            return std::nullopt;
        }
        mod = sym_it->second.module;
        nm = sym_it->second.name;
    }
    return std::nullopt;
}

// `len(NAME)` / `len(mod.NAME)` of a `Final` fixed tuple, when `len` is the builtin: its arity.
std::optional<int64_t> constexpr_len_arity(const AstNode& call, const ConstexprFoldContext& fold) {
    if (fold.iface == nullptr) return std::nullopt;
    const AstNode* func = call.child("func");
    if (func == nullptr || func->kind() != "Name" || func->string_field("id").value_or("") != "len") return std::nullopt;
    auto len_sym = fold.iface->symbol_table.find("len");
    if (len_sym != fold.iface->symbol_table.end() && len_sym->second.module != "builtins") return std::nullopt;
    if (fold.iface->variables.count("len") != 0 || fold.iface->functions.count("len") != 0) return std::nullopt;
    const std::vector<AstValue>& args = call.list("args");
    if (args.size() != 1 || !args[0].is_node() || !call.list("keywords").empty()) return std::nullopt;
    const AstNode& arg = args[0].as_node();
    if (arg.kind() == "Name") {
        std::string id = arg.string_field("id").value_or("");
        auto own_it = fold.own_tuple_arity.find(id);
        if (own_it != fold.own_tuple_arity.end()) return own_it->second;
        auto sym_it = fold.iface->symbol_table.find(id);
        if (sym_it != fold.iface->symbol_table.end() && sym_it->second.module != fold.iface->dotted_name &&
            !sym_it->second.module.empty()) {
            return imported_final_tuple_arity(fold, sym_it->second.module, sym_it->second.name);
        }
        return std::nullopt;
    }
    if (arg.kind() == "Attribute") {
        const AstNode* base = arg.child("value");
        if (base == nullptr || base->kind() != "Name") return std::nullopt;
        auto alias_it = fold.module_aliases.find(base->string_field("id").value_or(""));
        if (alias_it == fold.module_aliases.end()) return std::nullopt;
        return imported_final_tuple_arity(fold, alias_it->second, arg.string_field("attr").value_or(""));
    }
    return std::nullopt;
}

// Fully evaluates a `**`-containing subtree to its actual integer value at NatPy-compile
// time, since C++ has no `**` operator to fall back on rendering as literal source text the
// way every other constexpr_binop_tokens op can (render_constexpr_initializer just emits `a
// op b`). Deliberately narrower than is_constexpr_literal_initializer's own recursion: no
// `Name` references (an earlier constant's *value* isn't available here, only its eligibility
// as a name -- see eligible_so_far) and no float operands (Python's `**` on two ints can still
// produce a float for a negative exponent, which this only rejects by returning nullopt).
// Returns nullopt for anything not a pure int/bool literal combination, including a negative
// `**` exponent (Python itself would return a float there, never a valid int64_t constant).
std::optional<int64_t> eval_constexpr_int_literal(const AstNode* node) {
    if (node == nullptr) return std::nullopt;
    const std::string& kind = node->kind();
    if (kind == "Constant") {
        const AstValue* v = node->get("value");
        if (v == nullptr || v->is_null()) return std::nullopt;
        if (v->is_bool()) return v->as_bool() ? 1 : 0;
        if (v->is_int()) return v->as_int();
        return std::nullopt;
    }
    if (kind == "UnaryOp") {
        const AstNode* op = node->child("op");
        std::optional<int64_t> operand = eval_constexpr_int_literal(node->child("operand"));
        if (op == nullptr || !operand.has_value()) return std::nullopt;
        const std::string& opk = op->kind();
        if (opk == "USub") return -*operand;
        if (opk == "UAdd") return *operand;
        if (opk == "Invert") return ~*operand;
        if (opk == "Not") return *operand == 0 ? 1 : 0;
        return std::nullopt;
    }
    if (kind == "BinOp") {
        const AstNode* op = node->child("op");
        std::optional<int64_t> l = eval_constexpr_int_literal(node->child("left"));
        std::optional<int64_t> r = eval_constexpr_int_literal(node->child("right"));
        if (op == nullptr || !l.has_value() || !r.has_value()) return std::nullopt;
        const std::string& opk = op->kind();
        if (opk == "Add") return *l + *r;
        if (opk == "Sub") return *l - *r;
        if (opk == "Mult") return *l * *r;
        if (opk == "LShift") return *l << *r;
        if (opk == "RShift") return *l >> *r;
        if (opk == "BitOr") return *l | *r;
        if (opk == "BitAnd") return *l & *r;
        if (opk == "BitXor") return *l ^ *r;
        if (opk == "Pow") {
            if (*r < 0) return std::nullopt;
            int64_t result = 1;
            for (int64_t i = 0; i < *r; ++i) result *= *l;
            return result;
        }
        return std::nullopt;
    }
    return std::nullopt;
}

bool is_constexpr_literal_initializer(const AstNode* node, const std::set<std::string>& eligible_so_far,
                                      const ConstexprFoldContext& fold) {
    if (node == nullptr) return false;
    const std::string& kind = node->kind();
    if (kind == "Constant") {
        const AstValue* v = node->get("value");
        return v != nullptr && !v->is_null() && (v->is_bool() || v->is_int() || v->is_double());
    }
    if (kind == "UnaryOp") {
        const AstNode* op = node->child("op");
        const AstNode* operand = node->child("operand");
        if (op == nullptr || operand == nullptr || constexpr_unaryop_tokens().count(op->kind()) == 0) return false;
        return is_constexpr_literal_initializer(operand, eligible_so_far, fold);
    }
    if (kind == "BinOp") {
        const AstNode* op = node->child("op");
        const AstNode* left = node->child("left");
        const AstNode* right = node->child("right");
        if (op == nullptr || left == nullptr || right == nullptr) return false;
        // `**` has no C++ operator to render as source text (unlike every other op here) --
        // only accepted when the whole subtree is a pure int/bool literal combination that
        // eval_constexpr_int_literal can fold to an actual value at NatPy-compile time (no
        // `Name` operands, no negative exponent); render_constexpr_initializer folds the same
        // subtree the same way, so the two never disagree on eligibility.
        if (op->kind() == "Pow") return eval_constexpr_int_literal(node).has_value();
        if (constexpr_binop_tokens().count(op->kind()) == 0) return false;
        return is_constexpr_literal_initializer(left, eligible_so_far, fold) &&
               is_constexpr_literal_initializer(right, eligible_so_far, fold);
    }
    if (kind == "Name") {
        std::optional<std::string> id = node->string_field("id");
        return id.has_value() && eligible_so_far.count(*id) > 0;
    }
    if (kind == "Call") return constexpr_len_arity(*node, fold).has_value();
    return false;
}

// Renders a node `is_constexpr_literal_initializer` accepted.
std::string render_constexpr_initializer(const AstNode& node, const ConstexprFoldContext& fold) {
    const std::string& kind = node.kind();
    if (kind == "Constant") {
        const AstValue* v = node.get("value");
        if (v->is_bool()) return v->as_bool() ? "true" : "false";
        if (v->is_int()) return render_int_literal(v->as_int());
        return render_double_literal(v->as_double());
    }
    if (kind == "UnaryOp") {
        const std::string& token = constexpr_unaryop_tokens().at(node.child("op")->kind());
        return "(" + token + render_constexpr_initializer(*node.child("operand"), fold) + ")";
    }
    if (kind == "BinOp") {
        // `**` has no C++ operator: is_constexpr_literal_initializer only ever admits a `Pow`
        // BinOp once eval_constexpr_int_literal already proved the whole subtree folds to a
        // real value, so render that folded value directly as an integer literal instead of
        // `constexpr_binop_tokens` (which deliberately has no "Pow" entry).
        if (node.child("op")->kind() == "Pow") {
            std::optional<int64_t> folded = eval_constexpr_int_literal(&node);
            assert(folded.has_value() && "Pow subtree admitted by is_constexpr_literal_initializer must fold");
            return render_int_literal(*folded);
        }
        const std::string& token = constexpr_binop_tokens().at(node.child("op")->kind());
        return "(" + render_constexpr_initializer(*node.child("left"), fold) + " " + token + " " +
               render_constexpr_initializer(*node.child("right"), fold) + ")";
    }
    if (kind == "Call") return render_int_literal(*constexpr_len_arity(node, fold));
    // Name: a reference to an earlier constexpr-eligible module var, in this
    // same module -- always reachable bare at namespace scope.
    return cpp_safe_identifier(node.string_field("id").value_or(""));
}

// A tuple display `node` whose shape matches `type` and whose leaves are constant scalars (no names: the
// text is reused verbatim as a default in an importing module).
bool is_constexpr_tuple_initializer(const AstNode* node, const TypeId& type, const ConstexprFoldContext& fold) {
    if (node == nullptr) return false;
    if (type.name != "tuple") {
        static const std::set<std::string> no_names;
        return is_constexpr_literal_initializer(node, no_names, fold);
    }
    if (node->kind() != "Tuple") return false;
    const std::vector<AstValue>& elts = node->list("elts");
    if (elts.size() != type.args.size()) return false;
    for (size_t i = 0; i < elts.size(); ++i) {
        if (!elts[i].is_node() || !is_constexpr_tuple_initializer(&elts[i].as_node(), type.args[i], fold)) return false;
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

bool is_constexpr_final_type(const ResolvedType& type) {
    return is_constexpr_scalar_final_type(type) || is_constexpr_tuple_final_type(type);
}

std::optional<HomogeneousTupleShape> constexpr_homogeneous_tuple_shape(const ResolvedType& type) {
    if (!is_constexpr_tuple_final_type(type) || type.id.args.empty()) return std::nullopt;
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
    ConstexprFoldContext fold;
    fold.iface = &iface;
    fold.all = all_interfaces;
    for (const natpy::frontend::ImportDecl& imp : outline.imports) {
        if (imp.kind != natpy::frontend::ImportKind::Import || imp.implicit) continue;
        if (imp.module_alias.has_value()) {
            fold.module_aliases[*imp.module_alias] = imp.module;
        } else if (imp.module.find('.') == std::string::npos) {
            fold.module_aliases[imp.module] = imp.module;
        }
    }
    std::set<std::string> eligible;
    for (const AstValue& v : outline.ast.list("body")) {
        if (!v.is_node()) continue;
        const AstNode& stmt = v.as_node();
        if (stmt.kind() != "AnnAssign") continue;
        const AstNode* target = stmt.child("target");
        if (target == nullptr || target->kind() != "Name") continue;
        std::optional<std::string> name = target->string_field("id");
        if (!name.has_value()) continue;
        auto var_it = iface.variables.find(*name);
        if (var_it == iface.variables.end()) continue;
        const AstNode* value = stmt.child("value");
        if (value == nullptr) continue;
        if (is_constexpr_scalar_final_type(var_it->second)) {
            if (!is_constexpr_literal_initializer(value, eligible, fold)) continue;
            eligible.insert(*name);
            decls.push_back({*name, render_constexpr_initializer(*value, fold)});
        } else if (is_constexpr_tuple_final_type(var_it->second)) {
            if (!is_constexpr_tuple_initializer(value, var_it->second.id, fold)) continue;
            fold.own_tuple_arity[*name] = static_cast<int64_t>(var_it->second.id.args.size());
            decls.push_back({*name, render_constexpr_tuple_initializer(*value, var_it->second.id, fold)});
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

std::optional<std::string> render_final_name_default(const AstNode& name_node, const AnnotationContext& ctx,
                                                       const std::string* owner_module) {
    if (name_node.kind() != "Name") return std::nullopt;
    std::optional<std::string> id = name_node.string_field("id");
    if (!id.has_value()) return std::nullopt;

    // Cross-module: `name_node` lives in `owner_module`'s own scope, not whichever module
    // `ctx` was built for -- the raw-AST walk below over `ctx.outline` would never find it.
    // Look it up in the driver-precomputed map instead (populated for every module; see
    // driver.cpp / this function's own doc comment in type_mapping.h).
    std::string own_module_name = ctx.own_interface != nullptr ? ctx.own_interface->dotted_name : std::string();
    if (owner_module != nullptr && *owner_module != own_module_name) {
        if (ctx.all_interfaces == nullptr) return std::nullopt;
        auto mod_it = ctx.all_interfaces->find(*owner_module);
        if (mod_it == ctx.all_interfaces->end()) return std::nullopt;
        auto text_it = mod_it->second.constexpr_final_var_text.find(*id);
        if (text_it != mod_it->second.constexpr_final_var_text.end()) return text_it->second;
        // Not declared in `owner_module` either -- `owner_module` may itself
        // only re-import the name (`from yet_another import THE_CONST`) and
        // use it bare as ITS OWN param default (e.g. framework_element.py's
        // `tab_index: int = INT_H_MAX`, imported there from limits.py).
        // `constexpr_final_var_text` is keyed strictly by declaring module
        // (driver.cpp never populates it for a re-exported name), but
        // `owner_module`'s own symbol_table already resolves the name to its
        // real declaring module -- follow that redirection one hop, exactly
        // like the same-module branch below does for its own re-exports.
        auto sym_it = mod_it->second.symbol_table.find(*id);
        if (sym_it != mod_it->second.symbol_table.end() && sym_it->second.module != *owner_module) {
            auto mod_it2 = ctx.all_interfaces->find(sym_it->second.module);
            if (mod_it2 != ctx.all_interfaces->end()) {
                auto text_it2 = mod_it2->second.constexpr_final_var_text.find(sym_it->second.name);
                if (text_it2 != mod_it2->second.constexpr_final_var_text.end()) return text_it2->second;
            }
        }
        return std::nullopt;
    }

    if (ctx.outline == nullptr || ctx.own_interface == nullptr) return std::nullopt;
    auto var_it = ctx.own_interface->variables.find(*id);
    if (var_it == ctx.own_interface->variables.end() || !is_constexpr_final_type(var_it->second)) {
        // Not declared in this module's own `variables` -- it may still be a `Final`
        // constant merely *imported* here (`from other import THE_CONST`) and used
        // bare as a param default. `variables`/`constexpr_final_var_text` are keyed
        // strictly by declaring module (driver.cpp never populates them for a
        // re-exported/imported name), but `symbol_table` already resolves an
        // unqualified name to its real declaring module for exactly this case.
        auto sym_it = ctx.own_interface->symbol_table.find(*id);
        if (sym_it != ctx.own_interface->symbol_table.end() && sym_it->second.module != own_module_name &&
            ctx.all_interfaces != nullptr) {
            auto mod_it2 = ctx.all_interfaces->find(sym_it->second.module);
            if (mod_it2 != ctx.all_interfaces->end()) {
                auto text_it2 = mod_it2->second.constexpr_final_var_text.find(sym_it->second.name);
                if (text_it2 != mod_it2->second.constexpr_final_var_text.end()) return text_it2->second;
            }
        }
        return std::nullopt;
    }
    // This module's own constant declarations, in source order (a constant only sees earlier ones).
    for (const ConstexprFinalDecl& d : constexpr_final_module_decls(*ctx.outline, *ctx.own_interface, ctx.all_interfaces)) {
        if (d.name == *id) return d.text;
    }
    return std::nullopt;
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

bool type_id_references_any_type_param(const TypeId& id) {
    if (id.is_type_param) return true;
    for (const TypeId& arg : id.args) {
        if (type_id_references_any_type_param(arg)) return true;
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
