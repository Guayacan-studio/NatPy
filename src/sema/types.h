// types.h -- S4's type model: the global TypeId, the value/reference/
// interface category classification, and the type-expression resolver (see
// docs/04-compiler-internals/pipeline.md "S4 -- Interface resolution" and
// docs/01-type-system/value-vs-reference.md / nullability.md).
//
// A `TypeExpr` (frontend/outline.h) is a small unresolved syntactic subtree
// left over from S2. Resolving it needs: (a) the current module's own
// declarations (ModuleOutline), (b) the aliases introduced by `from ...
// import` / `import ... as`, and (c) every *already resolved* imported
// module's own class categories (guaranteed available by S3's wave
// ordering -- see import_graph.h). This header intentionally does not
// depend on interface.h's `ResolvedInterface` (that would create a circular
// dependency, since ResolvedInterface itself is built out of ResolvedTypes);
// instead callers adapt a `ResolvedInterface` down to the small
// `ExternalModuleView` shape declared below.
#pragma once

#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "../frontend/outline.h"

namespace natpy::sema {

// The three-way split every referenced type is classified into (pipeline.md
// S4, value-vs-reference.md §1-2, classes-inheritance.md).
//   - Value: a primitive (int/float/bool) or a `@value_type` frozen
//     dataclass. Stack-allocated / inline; never refcounted.
//   - Reference: a plain class or `@dataclass` (not `@value_type`), or a
//     builtin reference type (`str`, `list[T]`, `dict[K,V]`). Heap-allocated,
//     accessed through `Ref<T>`.
//   - Interface: a pure-abstract class (classes-inheritance.md). Also
//     accessed through `Ref<T>` at the C++ level, but kept distinct here
//     because interface implementers use multi-inheritance + virtual
//     inheritance of `object` (classes-inheritance.md §1).
enum class TypeCategory { Value, Reference, Interface };

// A global type identity: defining module (dotted name; "" for a builtin
// that isn't owned by any NatPy module -- int/float/bool/str/object/list/
// dict/...) + the type's own name + resolved generic arguments (list[T],
// dict[K,V]). Two TypeIds are equal iff module+name+args all match.
struct TypeId {
    std::string module;
    std::string name;
    std::vector<TypeId> args;
    // True when `name` is a bracketed type parameter (`T`) rather than a
    // real type -- mirrors ResolvedType::is_type_param, but carried on the
    // TypeId itself (not just the top-level ResolvedType wrapping it) so the
    // flag survives into *nested* generic-argument positions, e.g. the `T`
    // in `list[T]` inside a generic function's own `items: list[T]`
    // parameter -- TypeId::args is std::vector<TypeId>, not
    // std::vector<ResolvedType> (see this header's own comment above), so
    // this is the only place a nested arg can carry the flag through to
    // codegen (type_mapping.cpp), which otherwise has no way to tell a
    // nested `T` apart from a real single-word class name.
    bool is_type_param = false;
    // Mirrors ResolvedType::nullable (nullability.md §3) for the same reason
    // is_type_param above mirrors ResolvedType::is_type_param: TypeId::args
    // is std::vector<TypeId>, not std::vector<ResolvedType>, so flags that
    // survive into nested generic-argument positions (e.g. the `None` in
    // `list[set[T] | None]`) must be carried on the TypeId itself.
    bool nullable = false;

    bool operator==(const TypeId& other) const {
        return module == other.module && name == other.name && args == other.args && nullable == other.nullable;
    }
    bool operator!=(const TypeId& other) const { return !(*this == other); }
    bool operator<(const TypeId& other) const;  // defined in types.cpp; canonical-string order
};

// What a type parameter occurrence (`T` or `T | None`) becomes when `T` is bound to `arg`: the occurrence's own
// nullability unions with the argument's (generics.md §7).
inline TypeId bound_type_param(const TypeId& occurrence, TypeId arg) {
    arg.nullable = arg.nullable || occurrence.nullable;
    return arg;
}

// The per-parameter C++-facing passing convention chosen from
// value-vs-reference.md §4's table, purely as a function of (category,
// nullable, "is this a primitive or a value-type dataclass").
enum class ParamPassing {
    ByValue,       // int64_t / double / bool
    Ref,           // Ref<T> -- standard reference types and interfaces
    NullableRef,   // NullableRef<T>
    ConstRef,      // const T& -- @value_type dataclasses
    OptionalValue  // std::optional<T> -- nullable value types
};

// A fully resolved type reference: identity + category + nullability
// (nullability.md §3's routing: nullable value type stays Value category
// with `nullable=true` -> std::optional<T>; nullable reference/interface
// stays its category with `nullable=true` -> NullableRef<T>).
struct ResolvedType {
    TypeId id;
    TypeCategory category = TypeCategory::Reference;
    bool nullable = false;
    // True for the synthetic "None"/void marker produced when a TypeExpr is
    // the bare `None` literal used as a return annotation (`-> None`). Not a
    // real value/reference type; only meaningful as a return type.
    bool is_none_marker = false;
    // True when `id.name` names a bracketed type parameter (`T`) in scope at
    // this TypeExpr's own definition site (generics.md §3: "T is opaque").
    // `category` is left at its harmless Reference default (never consulted
    // for a type-param type -- codegen checks this flag explicitly wherever
    // it would otherwise decide Ref<T>/std::optional<T> wrapping, rendering
    // the bare name unwrapped instead, since the caller's own concrete
    // substitution already carries whatever wrapping it needs).
    bool is_type_param = false;
    // True when this ResolvedType is the result of calling a generator
    // function (control-flow.md §3) -- e.g. `totals = running_totals(...)`,
    // an unannotated local assigned directly from a generator call, or the
    // implicit type of `count_from(0)` as a `for` loop's own range-
    // expression. When set, `id`/`category`/`nullable` above describe the
    // generator's *element* type T directly (exactly ResolvedFunction::
    // element_type, interface.h) -- NOT a container of T -- so codegen
    // (type_mapping.cpp's cpp_storage_type/cpp_param_type) renders
    // `Generator<T>` by wrapping the *rest* of this same ResolvedType
    // (with this flag cleared) rather than going through the ordinary
    // Ref<T>/std::optional<T> wrapping rules any other Reference/Value type
    // would get. Set by sema/checker.cpp's type_of_bound_call for a call to
    // a `ResolvedFunction` with `is_generator == true`; every other call
    // site of this struct defaults it false and never needs to touch it.
    bool is_generator = false;
    // True on the type of a generator *expression*: it is typed and emitted as an eager `list[T]`
    // (checker.cpp's GeneratorExp case), but a program may only use it where an `Iterable[T]` is
    // accepted -- a concrete container slot rejects it, as it would a real generator.
    bool is_genexpr = false;
    // True on the `object` a read yields where the program has proven it an int or a float
    // (`isinstance(x, (int, float))`): a value like any other `object`, computed with as a `float`.
    bool is_number = false;
    // True when this ResolvedType is a native C++ type from the cython.*
    // family (cython.int, cython.pointer[T], cython.libcpp.vector[T], etc.).
    // When true, codegen renders the type directly as its C++ spelling
    // (e.g. "int", "int64_t*") with no Ref<T>/NullableRef<T>/std::optional<T>
    // wrapping. All native C++ types are Value category, but unlike Python
    // primitives they do NOT participate in the Python boxing/operator
    // dispatch system -- codegen emits the raw C++ type/expression.
    bool is_native_cpp = false;
    // True when this binding was declared `typing.Final`/`Final[T]`
    // (03-semantics -- Final constants). Set by checker.cpp's
    // check_ann_assign when it detects the special form, threaded through
    // ModuleVar/Field for codegen. Drives: (a) a `const` prefix on the
    // emitted C++ declaration for locals and module vars (codegen/
    // emit_source.cpp, emit_header.cpp), and (b) write-once enforcement in
    // checker.cpp (reassignment/augmented-assignment of a `Final` name is a
    // compile-time error). Not consulted for class fields -- those are
    // tracked separately on frontend::Field and enforced without emitting
    // `const` (see Field::is_final's own comment).
    bool is_final = false;
    // True when this binding's declared type is `typing.LiteralString`
    // (PEP 675 / 03-semantics). `id`/`category` above are already the plain
    // `builtins.str` ResolvedType -- LiteralString has no distinct runtime
    // representation, matching mypy's own model. This flag is the only thing
    // that survives resolve_name's erasure to str; checker.cpp's call-binding
    // consults it to require the *argument expression* passed at a call site
    // to be provably a string literal (a Constant, a `+`/`*` combination of
    // literal-string operands, or an f-string whose every interpolation is
    // itself literal-string) -- see is_literal_string_expr in checker.cpp.
    bool is_literal_string_param = false;

    // Nullability lives in two places -- on this type and on its own `TypeId`,
    // which is what a nested generic-argument position carries (see TypeId's
    // own comment) -- and every writer must keep the two in step, or a slot
    // renders as one shape here and another as somebody's `list[...]`
    // argument. Nullability is a union, so setting it twice is idempotent:
    // `T | None` with a nullable `T` is still one layer (generics.md §7).
    void set_nullable(bool value) {
        nullable = value;
        id.nullable = value;
    }

    ParamPassing passing() const;
};

// A resolved PEP 695 bracketed type parameter (generics.md's "Resolved"
// section: bounded/defaulted type parameters). Mirrors
// frontend::TypeParamInfo, one level more resolved:
//   - `bound_name` is the bound's raw identifier when the bound expression
//     is a simple `Name` (e.g. "SomeBase" in `T: SomeBase`) -- kept
//     regardless of whether the name resolves to a real class, purely for
//     diagnostics/fingerprinting purposes (interface.cpp's
//     join_type_params folds it into FP_out/FP_iface so a bound edit
//     invalidates caching correctly); codegen does not key any behavior off
//     this raw string.
//   - `bound` is the resolved ResolvedType of the bound expression, resolved
//     the same way any other annotation is (via TypeResolver), only
//     populated when it actually resolves to a real class/interface (a bound
//     naming an abstract protocol-style name with no backing NatPy class
//     leaves this nullopt -- not diagnosed as an unresolved-name error, since
//     it isn't a real class anywhere; see interface.cpp's
//     resolve_type_params). `emit_header.cpp`'s render_requires_clause uses
//     this field directly: when populated (and `find_class_interface` can
//     look up the class), it emits a `std::derived_from<T, Bound>`
//     constraint; when absent, no constraint is emitted and `T` stays
//     unbounded at the C++ level.
//   - `default_value` is the resolved ResolvedType of `TypeVar.default_value`
//     (`T = int`), used to render a C++20 default template argument
//     (emit_header.cpp).
// Which `enum` base family a class declared, if any (value-vs-reference.md
// §7). `None` means the class is not an enum at all. Lives here rather than
// beside the rest of ClassInterface because a ResolvedTypeParam's bound can
// be an enum kind (see enum_bound_of below).
enum class EnumKind { None, Plain, IntEnum, StrEnum };

// Declaration-site* variance of a generic type parameter
// (docs/03-semantics/generic-variance.md). Invariant is the default and
// matches every pre-existing generic class/TypeVar unchanged (exact type-arg
// equality required at every instantiation-compatibility check, known-gaps.md
// #5).
//
// *NatPy has no variance-marking syntax at all -- deliberately: a
// bracket-syntax marker (`[+T]`/`[-T]`) can't be spelled, since NatPy parses
// PEP 695 type parameter lists through the real, unmodified upstream CPython
// 3.14 grammar (builder/cpython_ast_support.py fetches it verbatim from the
// official GitHub tag archive at build time), which has no grammar
// production for a `+`/`-`-prefixed type parameter (confirmed against a live
// CPython 3.14 `ast.parse`); and a naming convention (`T_co`/`T_contra`)
// would need no grammar change but also isn't how real mypy treats PEP 695
// syntax. Instead, `Covariant`/`Contravariant` here are *inferred* --
// interface.cpp's infer_module_type_param_variance computes each type
// parameter's variance purely from how it's used in its own class's body
// (mirroring mypy's own inference for the modern type-parameter syntax:
// output-only -> covariant, input-only -> contravariant, both/mutable field
// use/unconstrained -> invariant), so an ordinary `class Box[T]:` needs no
// annotation of any kind to potentially resolve to something other than
// invariant.
//
// `Bivariant` is the fourth, genuinely-reachable resting state: a "phantom"
// type parameter no member of the class (or its base chain) ever actually
// observes -- e.g. a `class Phantom[T]:` with no field/method mentioning `T`
// at all, or one only ever threaded opaquely through a base's own type
// argument with nothing downstream reading it either. Since nothing ever
// reads or writes a value through that slot, *every* pair of type arguments
// is a sound conversion for it in both directions at once (generic-
// variance.md §4's licensing table) -- storing it as `Covariant` (the
// previous design) was unsound: a class that only reaches the phantom
// slot *contravariantly* through some base (`Producer[T]` holding a
// `Sink[Phantom[T]]` reference) would then have that base conversion
// rejected, since a stored-Covariant `Phantom` only converts one direction.
enum class Variance { Invariant, Covariant, Contravariant, Bivariant };

struct ResolvedTypeParam {
    std::string name;
    std::optional<std::string> bound_name;
    std::optional<ResolvedType> bound;
    // The resolved members of a constrained parameter's set (`T: (float,
    // Vector2F)`, generics.md §6; frontend::TypeParamInfo::constraints).
    // Unlike `bound`, every member must resolve to a real concrete type --
    // the set is a closed list of admissible type arguments, checked by
    // constrained_type_arg_violation at each instantiation site and mirrored
    // by emit_header.cpp's `(std::same_as<T, A> || ...)` requires clause.
    std::vector<ResolvedType> constraints;
    std::optional<ResolvedType> default_value;
    // Declaration-site variance (generic-variance.md) -- starts at this
    // struct's own Invariant default (resolve_type_params runs too early,
    // mid-class-resolution, to see the owning class's own body yet) and is
    // overwritten once every class in the module has a fully resolved
    // method/field list, by interface.cpp's infer_module_type_param_variance
    // (a monotone fixed point over variance.h's VarianceLattice/walk_type).
    Variance variance = Variance::Invariant;
};

// Diagnostic text when `arg` is not a member of `constraints` (generics.md
// §6), nullopt when it is -- or when the check is vacuous: an empty set
// (unconstrained/bounded param), or an `arg` that is itself an opaque type
// parameter of an enclosing generic (`class Sub[U: (A, B)](Base[U])`), which
// only the C++ requires clause can judge, at that outer instantiation.
std::optional<std::string> constrained_type_arg_violation(const std::string& owner_name, const std::string& param_name,
                                                          const TypeId& arg, const std::vector<TypeId>& constraints);

// The bare, module-empty `Enum`/`IntEnum`/`StrEnum` marker that resolve_name
// produces (there is no such declared class). A real class always carries a
// non-empty module, so this is an identity test, not a spelling one.
bool is_enum_base_marker(const TypeId& id);

// True iff `id` is the marker above or carries it anywhere in its type
// arguments (`list[StrEnum]`) -- the marker is legal only as a whole
// parameter annotation, so every other annotation position screens with this.
bool type_mentions_enum_base_marker(const TypeId& id);

// The enum kind a type parameter is bounded by, when its bound is the marker
// above (`def f(v: StrEnum)`'s implicit parameter, value-vs-reference.md §7).
std::optional<EnumKind> enum_bound_of(const ResolvedTypeParam& tp);

// Whether an argument of kind `arg` may bind a parameter bounded by `bound`,
// mirroring CPython's own subclass relation: `Enum` admits all three kinds,
// `IntEnum`/`StrEnum` only their own.
bool enum_kind_satisfies(EnumKind bound, EnumKind arg);

// True for the two kinds that *erase* at the C++ level (value-vs-reference.md
// §7): an `IntEnum` lowers to `int64_t`, a `StrEnum` to `Ref<str>`, so no
// struct, no nested `Value` discriminant and no type descriptor is emitted for
// either. They stay distinct types in the checker -- an `int` is not assignable
// to an `IntEnum` -- but carry no runtime identity of their own, which is why
// `type(x)`/`x.__class__`/`isinstance(x, SomeIntEnum)` are compile errors on
// them. A plain `Enum` is NOT erased: its members may be int, str or mixed, so
// it keeps the flat struct and the descriptor.
inline bool is_erased_enum_kind(EnumKind k) { return k == EnumKind::IntEnum || k == EnumKind::StrEnum; }

// Diagnostic text when the enum-base marker appears somewhere only a concrete
// enum class is legal. `where` names the position ("field type", "return
// type", ...). nullopt when `t` is clean.
std::optional<std::string> enum_base_marker_misuse(const ResolvedType& t, const std::string& where);

std::string canonical_type_id(const TypeId& id);
std::string canonical_resolved_type(const ResolvedType& type);

// True iff `name` is one of the eight hardcoded runtime-library exception
// type names (exceptions.md §1/§5) -- Exception/LookupError/KeyError/
// TypeError/IndexError/ValueError/AssertionError/NullPointerException. None of these
// has a ClassDecl/symbol-table entry of its own (types.cpp's resolve_name
// recognizes them as types by this same identity check); every one of them
// is a real, distinct NatPy class -- none map to a bare std:: exception
// type. AGENTS.md's "identity, not spelling" rule applies: callers must
// check for a real user-declared/imported class of the same name FIRST (a
// module that declares its own `class ValueError:` shadows this) and only
// fall back to this predicate once that lookup comes back empty.
bool is_builtin_exception_name(const std::string& name);

// `int`/`float`/`bool`/`object`/`None` or a runtime exception: a class whose `type` value is a runtime singleton held
// as the flat `type` (a runtime exception's descriptors are not a per-class chain a `type[C]` could name).
bool is_descriptorless_builtin_class(const ResolvedType& t);

// The direct base of builtin exception `name` (runtime/include/natpy_rt/exceptions.h); empty for `Exception`.
std::string builtin_exception_base_name(const std::string& name);

// True iff `name` is the bare, module-empty spelling of `Enum`/`IntEnum`/
// `StrEnum` (value-vs-reference.md §7) -- recognized the same "identity, not
// spelling" way as is_builtin_exception_name above, but unlike ABC/Generic/
// Protocol these DO have real codegen consequences, so classify_class_by_name
// never treats them as a no-op marker.
bool is_enum_base_name(const std::string& name);

// True iff `name` is `Flag`/`IntFlag` -- recognized only so validate.cpp can
// reject them with a clear "not supported" diagnostic (§7 point 3); never a
// real category.
bool is_rejected_enum_base_name(const std::string& name);

// The "write this instead" tail of a diagnostic for `NamedTuple` / `namedtuple`, which NatPy does not support
// (tuple.md §7); empty for any other name.
std::string unsupported_tuple_class_hint(const std::string& name);

// Metadata for a known native C++ type from the `cython.*` family.
// All fields reflect the spec matrix at docs/01-type-system/primitives.md.
struct NativeTypeInfo {
    std::string cpp_type;       // C++ spelling ("int", "unsigned long long", "uint8_t", ...)
    TypeCategory category;      // always Value for primitives
    bool auto_to_int;           // Auto -> int column
    bool from_int;              // From int column
    bool from_float;            // From float column
    bool from_bool;             // From bool column
    bool is_pointer = false;    // cython.pointer[T]
    bool is_libcpp_container = false;  // vector, unordered_map, unordered_set
    bool is_libcpp_iterator = false;   // vector_iterator, etc.
    bool is_function = false;   // cast, sizeof, offsetof, likely, unlikely, address
};

// True for "cython" / "cython.libcpp" / "cython.libc.stdint" etc.
// All cython.* modules are virtual (no on-disk source, no graph edges).
bool is_virtual_module(const std::string& module);

// Look up NativeTypeInfo by (module, name). Returns nullptr if unknown.
const NativeTypeInfo* find_native_type(const std::string& module, const std::string& name);

// Shortcut: (module + "." + name) form.
const NativeTypeInfo* find_native_type_by_dotted(const std::string& dotted);

// True for a TypeId whose module identifies it as a native C++ primitive/
// pointer/libcpp type from the `cython.*` family.
bool is_native_cpp_module(const std::string& module);

// `id` as source spells it (`list[str | None]`), for diagnostics; its own `| None` only `with_nullable`.
std::string type_id_display(const TypeId& id, bool with_nullable);

// True iff `type` is a native C++ type (cython.int, cython.pointer[T],
// cython.libcpp.vector[T], etc.) -- checks resolved type flag or module name.
bool is_native_cpp(const ResolvedType& type);

// True iff `id` names a cython primitive (not pointer, not libcpp).
bool is_cython_primitive_name(const std::string& name);

// C++ type string for a cython primitive type name.
std::string cython_primitive_cpp_type(const std::string& name);

// True iff `id` is a cython libcpp container type (vector/unordered_map/
// unordered_set, not iterator) -- table-driven.
bool is_cython_libcpp_container_name(const std::string& name);

// True iff `id` is a cython libcpp iterator type -- table-driven.
bool is_cython_libcpp_iterator_name(const std::string& name);

// True iff `name` is one of the cython native functions (cast/sizeof/offsetof/likely/
// unlikely/address).
bool is_cython_native_function_name(const std::string& name);

// The ResolvedType category for a native C++ type.
// All cython.* and cython.libcpp.* types are treated as Value category
// (they're not Ref<T>-managed reference types).
TypeCategory native_cpp_category();

// Returns the C++ expression for a cython.libcpp.* method call given the
// receiver type name, method name, and the bound receiver expression text.
// For example, for a call `v.push_back(x)` where v: vector[int], returns
// "v.push_back(x)". Returns nullopt if this method isn't recognized on
// the given libcpp type.
std::optional<std::string> cpp_libcpp_method_expression(const std::string& libcpp_type,
                                                          const std::string& method_name,
                                                          const std::string& receiver_text,
                                                          const std::vector<std::string>& arg_texts);

// Returns the C++ expression for a cython pointer arithmetic operation
// (pointer + int, pointer - int, pointer - pointer).
std::string cpp_pointer_arithmetic(const std::string& ptr_text, const std::string& op_symbol,
                                    const std::string& other_text, bool is_pointer_diff);

// A minimal read-only view of one already-resolved imported module's class
// declarations -- just enough for this module's type-expression resolver to
// classify a cross-module type reference without depending on interface.h's
// full ResolvedInterface shape (see header comment above).
struct ExternalClassInfo {
    TypeId id;
    TypeCategory category = TypeCategory::Reference;
    bool is_value_type = false;
    // PEP 695 bracketed type parameters (`class Box[T]:`), bare names only --
    // mirrors frontend::ClassDecl::type_params/ClassInterface::type_params.
    // Needed cross-module so a subscripted reference to an imported generic
    // class (`Box[int]` where `Box` lives in another module) can be told
    // apart from an ordinary (non-generic) imported class subscripted by
    // mistake (types.cpp's resolve_subscript).
    std::vector<std::string> type_params;
    // Parallel to `type_params`: each parameter's constraint set as TypeIds
    // (empty for an unconstrained/bounded one), so a consuming module can
    // validate `Box[X]` against an imported constrained class without the
    // defining module's outline (generics.md §6).
    std::vector<std::vector<TypeId>> type_param_constraints;
    // Parallel to `type_params`: each parameter's PEP 696 default.
    std::vector<std::optional<TypeId>> type_param_defaults;
};

// Info for a generic `type Pair[T] = tuple[T, T]` alias stored on
// ExternalModuleView/ResolvedInterface so a consuming module can resolve a
// subscripted reference (e.g. `Pair[int]`). `type_param_names` carries the
// bare names of the alias's type parameters; `value` is the RHS AST node
// (owned by the defining module's ModuleOutline, which stays alive for the
// full compilation).
struct GenericAliasInfo {
    std::vector<std::string> type_param_names;
    const natpy::frontend::AstNode* value = nullptr;
    // `value` resolved in the defining module, its type parameters left as such: what an importer substitutes, whose own
    // scope need not have the names `value` mentions.
    std::optional<ResolvedType> resolved;
};

struct ExternalModuleView {
    std::string dotted_name;
    std::map<std::string, ExternalClassInfo> classes;  // by class name (not alias)
    // This module's own top-level `type X = ...` aliases, already eagerly
    // resolved (see ResolvedInterface::type_aliases in interface.h -- adapted
    // down the same way `classes` is adapted from ClassInterface).
    std::map<std::string, ResolvedType> type_aliases;  // by alias name (not alias-of-alias)
    // Generic type aliases (`type Pair[T] = tuple[T, T]`), by name -- the
    // non-generic counterpart above carries eagerly-resolved values; these
    // carry the type param names and a value AST pointer into the defining
    // module's outline.
    std::map<std::string, GenericAliasInfo> generic_type_aliases;
    // Names this module re-exports (modules.md §1a), local name -> canonical
    // (origin module, origin name). Lets build_symbol_context rewrite a
    // `from this-module import Y` alias straight to where `Y` is really
    // declared, so the ordinary per-module classes/type_aliases lookups
    // below still hit. Adapted from ResolvedInterface::reexports.
    std::map<std::string, std::pair<std::string, std::string>> reexports;
};

// The module-local naming context a type-expression resolver needs: the
// module's own outline (for own-declaration lookups), the aliases
// introduced by `from a.b.c import S [as T]` (local name -> (module,
// symbol)), and the local prefixes usable for `import a.b.c [as x]` (local
// prefix -> dotted module, e.g. "core_math" -> "core_math", or "x" ->
// "a.b.c" when aliased).
struct ModuleSymbolContext {
    const natpy::frontend::ModuleOutline* own_outline = nullptr;
    std::map<std::string, std::pair<std::string, std::string>> from_import_aliases;
    std::map<std::string, std::string> module_bindings;
    std::map<std::string, ExternalModuleView> imported_modules;  // keyed by dotted module name
};

// Builds a ModuleSymbolContext from a module's own outline and its
// (already S3-ordered) resolved imports. `imported_modules` should already
// contain an ExternalModuleView for every module `outline.imports`
// references (interface.cpp builds these from ResolvedInterface).
ModuleSymbolContext build_symbol_context(const natpy::frontend::ModuleOutline& outline,
                                          std::map<std::string, ExternalModuleView> imported_modules);

// The stateful type-expression resolver: given a ModuleSymbolContext, resolves
// TypeExpr subtrees (Name / dotted Attribute / Subscript generic / `X|None`
// BinOp union) to ResolvedType, and classifies own-module classes into a
// TypeCategory (memoized -- classification of a class may need to recurse
// into its bases, including sibling classes in the same module regardless of
// declaration order).
class TypeResolver {
public:
    // Builds the own-module lookup indexes (own_classes_by_name_,
    // own_type_aliases_by_name_, own_type_alias_ast_by_name_) once here
    // rather than re-scanning ctx.own_outline's class list / AST body on
    // every find_own_class/find_own_type_alias/resolve_own_type_alias call --
    // those are called from resolve_name for essentially every bare name
    // reference in the module, so a per-call linear scan is needlessly
    // repeated work.
    explicit TypeResolver(ModuleSymbolContext ctx);

    // Resolves any TypeExpr to a ResolvedType. `expr == nullptr` (no
    // annotation present) returns std::nullopt without emitting a
    // diagnostic -- callers that require an annotation (validate.cpp's
    // untyped-parameter rule) check for that separately, since "missing
    // annotation" and "annotation present but unresolvable" are different
    // errors.
    std::optional<ResolvedType> resolve(natpy::frontend::TypeExpr expr,
                                         natpy::diagnostics::DiagnosticSink& diagnostics);

    // Classifies a bare name as a class category, own-module or imported
    // (via a from-import alias). Returns nullopt if `name` isn't a known
    // class in scope at all (a builtin primitive, an unresolvable name, or a
    // recognized non-class marker like "ABC" from `abc.ABC`). Memoized.
    std::optional<TypeCategory> classify_class_by_name(const std::string& name);
    void reclassify_after_substitution(ResolvedType& resolved);

    // True iff `name` resolves to a class (own or imported) whose category
    // is Value.
    bool is_value_type_class(const std::string& name);

    // The method names declared directly on class `name` (own module: read
    // straight from the outline's ClassDecl; imported: not available through
    // this narrow view -- imported class method names aren't needed by any
    // current validation rule, so this only serves own-module lookups and
    // returns nullopt otherwise). Used by validate.cpp's value-type
    // method-override rule.
    std::optional<std::vector<std::string>> own_class_method_names(const std::string& name);

    // Looks up the ClassDecl for `name` in the module's own outline, or
    // nullptr if `name` isn't an own-module class.
    const natpy::frontend::ClassDecl* find_own_class(const std::string& name) const;

    const ModuleSymbolContext& context() const { return ctx_; }

    // Declares `names` as the bracketed type parameters in scope for the
    // class/function currently being resolved (generics.md §3-4): while
    // active, `resolve_name` recognizes each of these bare names as an
    // opaque type-parameter reference (ResolvedType::is_type_param) instead
    // of emitting "unresolved type name". `TypeResolver` is constructed once
    // per module and reused across every class/function resolve_interface
    // walks (interface.cpp) / every body checker walks (checker.cpp), so
    // this is a scoped setter, not a constructor argument -- callers must
    // pair a `set_active_type_params` before resolving a generic class's/
    // function's own annotations with a `clear_active_type_params` after,
    // so an unrelated sibling class/function never sees stale type params
    // still in scope. Passing an empty vector is equivalent to clearing.
    void set_active_type_params(std::vector<std::string> names);
    const std::set<std::string>& active_type_params() const { return active_type_params_; }
    void clear_active_type_params();

    // The bracketed type parameters (bare names) declared on class/function
    // `name`, own-module or imported -- empty if `name` isn't a known
    // generic class. Used by resolve_subscript to tell a genuine generic
    // instantiation (`Box[int]`, `Box` has non-empty type_params) apart from
    // an ordinary container/Callable/tuple subscript or a non-generic class
    // subscripted by mistake (which keeps today's degraded handling). Public
    // because checker.cpp's type_of_call needs the same test to recognize a
    // directly-subscripted constructor call (`Box[int](5)`, generics.md §4).
    std::vector<std::string> class_type_params_by_name(const std::string& name) const;
    // Parallel to class_type_params_by_name: each parameter's constraint set
    // (generics.md §6), empty entries for unconstrained/bounded parameters. An
    // own-module class's set is resolved on the spot from its outline (any
    // unresolvable member was already diagnosed by resolve_type_params, so
    // this resolution is silent); an imported class's comes off its
    // ExternalClassInfo.
    std::vector<std::vector<TypeId>> class_type_param_constraints_by_name(const std::string& name);
    // Parallel to class_type_params_by_name: each parameter's PEP 696 default.
    std::vector<std::optional<TypeId>> class_type_param_defaults_by_name(const std::string& name);
    // Appends to `args` the defaults of the parameters of class `name` they leave out; false when one of those has none.
    bool append_default_type_args(const std::string& name, std::vector<TypeId>& args);

    // Every `type X = ...` (PEP 695) alias declared at this module's own top
    // level, as (name, declaration span) pairs -- exposed so interface.cpp
    // can enumerate and eagerly resolve each one into
    // ResolvedInterface::type_aliases (type-aliases.md §4), reusing
    // resolve_own_type_alias below rather than re-implementing the AST scan.
    std::vector<std::pair<std::string, natpy::diagnostics::SourceSpan>> own_type_alias_declarations() const;

    // Same-module PEP 695 `type X = ...` with type_param lookup, returning the
    // full TypeAliasInfo (nullptr for `value` when not found, or when the
    // name decorates an import alias rather than an own-module TypeAlias
    // statement). Used by resolve_subscript to detect generic-alias subscripts.
    // Returns nullopt for a non-generic alias that resolve_own_type_alias
    // would handle (non-generic aliases are never reached here -- they are
    // resolved eagerly into ResolvedType by interface.cpp and the resolve_name
    // -> resolve_type_alias fallback instead).
    const natpy::frontend::TypeAliasInfo* find_own_type_alias(const std::string& id) const;

    // Resolves a same-module `type X = ...` alias by name only -- no
    // cross-module fallback (that lives in the private resolve_type_alias
    // below, which calls this first). Public so interface.cpp can eagerly
    // resolve each of own_type_alias_declarations()'s names into
    // ResolvedInterface::type_aliases, reusing the same chain-following /
    // self-reference cycle-guard logic the same-module lookup uses.
    std::optional<ResolvedType> resolve_own_type_alias(const std::string& id,
                                                        natpy::diagnostics::DiagnosticSink& diagnostics,
                                                        const natpy::diagnostics::SourceSpan& span);

private:
    ModuleSymbolContext ctx_;
    std::map<std::string, TypeCategory> class_category_cache_;
    std::set<std::string> classifying_;  // cycle guard for classify_class_by_name
    std::set<std::string> resolving_alias_;  // cycle guard for resolve_type_alias
    std::set<std::string> active_type_params_;
    // The own classes whose defaults are being resolved: a default that needs itself (`B = G[int]`) has no value.
    std::set<std::string> resolving_defaults_;
    // Own-module lookup indexes, built once by the constructor from
    // ctx_.own_outline (empty when ctx_.own_outline is null) -- see the
    // constructor's own doc comment.
    std::map<std::string, const natpy::frontend::ClassDecl*> own_classes_by_name_;
    std::map<std::string, const natpy::frontend::TypeAliasInfo*> own_type_aliases_by_name_;
    std::map<std::string, const natpy::frontend::AstNode*> own_type_alias_ast_by_name_;

    std::optional<ResolvedType> resolve_class_reference(const std::string& name);
    // The type arguments of a bare reference to class `name` (`b: Box = Box(5)`, generics.md §1): every parameter's
    // default, or none when some parameter lacks one.
    std::vector<TypeId> default_type_args(const std::string& name);
    std::optional<ResolvedType> resolve_name(const std::string& id, natpy::diagnostics::DiagnosticSink& diagnostics,
                                              const natpy::diagnostics::SourceSpan& span);
    // A `type X = <value>` (PEP 695) alias -- a pure compile-time
    // substitution, not a distinct type of its own (control-flow.md-style "no
    // new runtime concept" precedent). Tries resolve_own_type_alias (this
    // module's own top-level `TypeAlias` statements) first -- a local alias
    // always shadows an imported one of the same name -- then, only if that
    // finds nothing, falls back to a `from m import SomeAlias` cross-module
    // lookup through ctx_.from_import_aliases + ctx_.imported_modules[...]
    // .type_aliases (already eagerly resolved by the defining module's own
    // S4 pass -- see interface.h's ResolvedInterface::type_aliases). Returns
    // nullopt (not an error) if `id` isn't a registered alias either way, so
    // callers fall through to their own "unresolved name" diagnostic.
    std::optional<ResolvedType> resolve_type_alias(const std::string& id, natpy::diagnostics::DiagnosticSink& diagnostics,
                                                     const natpy::diagnostics::SourceSpan& span);
    std::optional<ResolvedType> resolve_attribute(const natpy::frontend::AstNode& node,
                                                   natpy::diagnostics::DiagnosticSink& diagnostics);
    std::optional<ResolvedType> resolve_subscript(const natpy::frontend::AstNode& node,
                                                    natpy::diagnostics::DiagnosticSink& diagnostics);
    // Substitutes type-param references in `type` with the corresponding entry
    // from `concrete_type_ids` (indexed by position in `type_param_names`).
    // Walks TypeId::args recursively to replace any TypeId with is_type_param
    // true whose name matches one of the param names.
    static void substitute_type_params_in_place(TypeId& type,
                                                  const std::vector<std::string>& type_param_names,
                                                  const std::vector<TypeId>& concrete_type_ids);
    // Looks up a generic alias (same-module or cross-module) and resolves the
    // Subscript `node` by activating the alias's type params, resolving the
    // value expression, and substituting the concrete args into the result.
    // Returns nullopt when `base_name` does not name a generic alias.
    std::optional<ResolvedType> resolve_generic_alias_subscript(const std::string& base_name,
                                                                  const natpy::frontend::AstNode& node,
                                                                  std::vector<TypeId> concrete_args,
                                                                  natpy::diagnostics::DiagnosticSink& diagnostics,
                                                                  const std::string& base_prefix = std::string());
    std::optional<ResolvedType> resolve_binop_union(const natpy::frontend::AstNode& node,
                                                     natpy::diagnostics::DiagnosticSink& diagnostics);
    // The union of `arm_exprs` (a flattened `A | B | ...` chain or `Union[A, B, ...]`'s
    // elements, `None` included), per docs/01-type-system/unions.md.
    std::optional<ResolvedType> resolve_union_of(const std::vector<const natpy::frontend::AstNode*>& arm_exprs,
                                                  const natpy::diagnostics::SourceSpan& span,
                                                  natpy::diagnostics::DiagnosticSink& diagnostics);

public:
    // Scopes the following resolve() calls (unions.md): while active, a real
    // (2+ arm, non-`object`) union resolved anywhere in the expression tree
    // is accepted rather than diagnosed as "only allowed in a parameter
    // annotation" -- its (nullable-folded) arms are recorded into
    // `last_alternatives_` instead of being collapsed, for the caller to pick
    // up via take_last_alternatives() right after the resolve() call.
    // Callers must pair a `true` with a `false` (or call take_last_alternatives,
    // which does not itself clear the context) around exactly the one
    // resolve() call this applies to -- interface.cpp's resolve_function is
    // the only caller, scoping it around one parameter annotation (or, for an
    // `@overload` implementation's own return annotation, around that).
    void set_param_union_context(bool allow) { allow_param_union_ = allow; }
    // Takes (and clears) the arms recorded by the union just resolved under
    // set_param_union_context(true) -- empty when that resolve() call did not
    // resolve a real multi-arm union (an ordinary type, or `X | None`, or a
    // union that collapsed via the `object` absorption rule all fold to a
    // single ResolvedType with nothing recorded here).
    std::vector<ResolvedType> take_last_alternatives() {
        std::vector<ResolvedType> out = std::move(last_alternatives_);
        last_alternatives_.clear();
        return out;
    }

private:
    bool allow_param_union_ = false;
    std::vector<ResolvedType> last_alternatives_;
};

// The compiler-intrinsic stdlib functions (`copy.deepcopy`, `dataclasses.asdict/astuple/replace/is_dataclass`,
// `array.array`), resolved by the identity of their defining module and name rather than by call spelling.
bool is_stdlib_intrinsic_symbol(const std::string& module, const std::string& name);

// `copy` and `dataclasses` never enter a module's outline imports; only their intrinsic names matter.
inline bool is_external_intrinsic_module(const std::string& module) {
    return module == "dataclasses" || module == "copy";
}

// An `isinstance(x, P)` of a `@runtime_checkable` Protocol in a module's bodies: what `x` was declared as, and where.
struct ProtocolTest {
    TypeId protocol;
    TypeId operand;
    natpy::diagnostics::SourceSpan span;
};

}  // namespace natpy::sema
