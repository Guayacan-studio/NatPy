// interface.h -- S4's output artifact: the per-module ResolvedInterface (see
// docs/04-compiler-internals/pipeline.md "S4 -- Interface resolution").
//
// Built from a module's ModuleOutline (S2) plus the already-resolved
// ResolvedInterfaces of every module it imports (guaranteed present by S3's
// topological wave ordering -- import_graph.h). This is everything S5 (this
// module's body checker, and every importer's body checker) and S6a (header
// emission) need to know about the module, and the *only* thing importers
// ever see of it (pipeline.md §1's "interface firewall").
#pragma once

#include <cstdint>
#include <functional>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "../frontend/outline.h"
#include "decorators.h"
#include "types.h"

namespace natpy::sema {

// A single resolved parameter, ready for C++ signature emission
// (value-vs-reference.md §4 + functions-and-calls.md §1-2). `self`/`cls`
// receivers are stripped before a ResolvedFunction's params are populated
// (modules.md §4) -- they never appear here.
// Refcount elision (docs/04-compiler-internals/refcount-elision.md, S5.5
// Phase 4). `Borrowed` means the callee only reads this reference parameter
// -- never stores, returns, or otherwise lets it escape -- so it is emitted
// as a non-owning `T*` and the caller passes `handle.operator->()` / `&x` /
// `this` with no +1/-1. Computed by a call-graph escape fixpoint over
// eligible functions; the safe default (absent summary, virtual/overridable
// method, opaque callee) is `Owned`.
enum class ParamOwnership { Owned, Borrowed };

struct ResolvedParam {
    std::string name;
    // For an ordinary parameter, its own declared type. For a `*args`
    // parameter (kind == VarArg), the *wrapped* collection type
    // `list[T]` (TypeId{"", "list", {T}}); for `**kwargs` (kind == KwArg),
    // `dict[str, V]` (TypeId{"", "dict", {str, V}}) -- see
    // functions-and-calls.md §8. `variadic_element_type` below carries the
    // unwrapped per-item type (T / V) for VarArg/KwArg parameters.
    ResolvedType type;
    ParamPassing passing = ParamPassing::Ref;
    ParamOwnership ownership = ParamOwnership::Owned;  // S5.5 Phase 4; see the enum
    bool has_default = false;
    // The default expression, kept as syntax (mirrors frontend::Param) --
    // S6 renders it; S4 only needs it to validate (Ref<T> defaults to None)
    // and to know a default is present for signature emission.
    const natpy::frontend::AstNode* default_expr = nullptr;
    // The parameter's own annotation AST: the target `default_expr` is typed against and emitted for.
    const natpy::frontend::AstNode* annotation = nullptr;
    natpy::diagnostics::SourceSpan span;
    // How this parameter binds at the call site (mirrors
    // frontend::ParamKind) -- PositionalOnly/PositionalOrKeyword params are
    // positionally fillable; KeywordOnly never is; VarArg/KwArg are the
    // `*args`/`**kwargs` collector slots (functions-and-calls.md §8), never
    // individually "required" or defaultable.
    natpy::frontend::ParamKind kind = natpy::frontend::ParamKind::PositionalOrKeyword;
    // VarArg/KwArg only: the resolved, unwrapped per-item type (the `T` in
    // `*args: T` / the `V` in `**kwargs: V`; the key type for `**kwargs` is
    // always `str`, not modeled here). Used to box each individually
    // collected argument against the right target type (checker.cpp's
    // maybe_mark_box) and to render the collection's element type at the
    // call site (emit_source.cpp). Unset for ordinary parameters.
    std::optional<ResolvedType> variadic_element_type;
    // True iff this parameter's default must be hoisted to a once-per-def
    // `static` cell rather than emitted as a native C++ default argument
    // (functions-and-calls.md §6): the default is a constructor-shaped
    // expression (`Call`, e.g. `list()`, `MC()`) whose *result* is a
    // Reference/Interface-category value -- identity Python shares across
    // every omitted call. Value-category defaults (primitives, and
    // `@value_type` dataclasses, which are always frozen -- see
    // value-vs-reference.md §2) and plain literal/`None` defaults are never
    // hoisted; computed once here (S4) so S6a/S6b agree without
    // recomputing the rule twice. See emit_header.cpp/emit_source.cpp.
    bool should_hoist_default = false;
    // The default's once-evaluated cell (functions-and-calls.md §6): when non-empty, the default is not
    // re-evaluated per call but read from `NatPy::<default_module>::<default_cell>()`, an accessor
    // over a function-local static that the declaring module's `__natpy_init_module__` evaluates where the
    // `def` stands in the source -- CPython's def-time evaluation. Set by S4 (assign_default_cells) on every
    // default that is not a literal, `None` or a `Final` module constant, and carried by the `.ntpi`, so
    // another module (or a library consumer) fills a skipped default by reading the same cell.
    std::string default_cell;
    // The module the default is written in, whose names it uses.
    std::string default_module;
    // What instantiates the cell of a default that depends on type parameters, which is a function template: those of the
    // class and the function that it or the parameter's type names, substituted along with `type`. Such a default has a
    // value per instantiation, made at each call that leaves the argument out.
    std::vector<ResolvedType> default_type_args;
    // True iff the Python source rebinds this exact parameter name anywhere
    // in the function/method's own body (outline.h's Param::
    // is_reassigned_in_body, copied through unchanged at S4). Only actually
    // consulted for a `passing == ConstRef` parameter -- emit_source.cpp's
    // function/method/constructor prologues give such a parameter a real,
    // mutable shadow local (copied once from the renamed, still-const-ref
    // actual C++ parameter) instead of changing `passing` itself, which
    // would break virtual-override signature matching across a method
    // family whose other members don't reassign their own copy. See
    // interface.cpp's own comment on this at its one real-parameter
    // resolution site.
    bool is_reassigned_in_body = false;
    // True iff the body writes through this parameter in place -- an attribute or subscript store rooted
    // at it (`p.x = v`, `p.a.b += v`, `del p.x`) -- or rebinds it as an unpacking target (`p, q = q, p`)
    // (outline.h's Param::is_mutated_in_body). A `const T&` parameter that is written either way gets the
    // same shadow copy a reassigned one does, so the caller never sees the write (value-vs-reference.md §4a).
    bool is_mutated_in_body = false;
    // Set on a synthesized dataclass constructor's parameters only (codegen builds them from
    // the class's fields): the class whose `__natpy_default_<name>()` helper produces this
    // parameter's default (emit_header.cpp's emit_dataclass_default_helpers), generic
    // arguments included -- every default rendering for it calls that helper instead of
    // re-rendering the field's own default expression.
    std::optional<TypeId> dataclass_default_owner;
    // Only populated during resolve_function, for a plain (non-vararg/kwarg)
    // parameter whose annotation is a real 2+-arm union (unions.md): the
    // arms themselves, `None`-nullability already folded into each one.
    // Empty for every ordinary parameter. Consumed immediately afterwards by
    // interface.cpp's union-param overload expansion, which replaces `type`
    // with one arm per synthesized ResolvedFunction::overloads entry and
    // clears this vector on the copy -- so a ResolvedFunction that has
    // already gone through expansion (or one with no union params at all)
    // never carries a non-empty `alternatives` on any of its own params.
    std::vector<ResolvedType> alternatives;
};

// What a call of one function may store, transitively (S5.8, docs/04-compiler-internals/store-effects.md): the field
// names it may assign on any object (`fields`), those it assigns through its own receiver (`self_fields`, a subset
// of what a caller sees as `fields` unless the receiver is the caller's own `self` or a fresh object), and the module
// variables it may rebind ("<module>::<name>"). `top`: it may run code the analysis cannot see (a virtual call, a
// `Callable`, user `__emit_cpp__`, a finalizer of a type that may be subclassed), so it may store anything.
// `type_callbacks`: it may run the dunders and finalizers of the types its call site binds (a generic body, the
// stdlib's own glue); the caller resolves that against its concrete types. Defaults to `top`, which is what a
// function the pass never saw (no body) must mean.
struct StoreSummary {
    bool top = true;
    bool type_callbacks = false;
    // `receiver_callbacks`: it may call any method of its own receiver virtually (a base-class method calling
    // `self.m()`); the caller resolves that against the receiver's class at its call site.
    bool receiver_callbacks = false;
    // `synchronizes`: it may take or release a lock, or otherwise order this thread with another, whose stores the
    // names below do not include.
    bool synchronizes = false;
    std::vector<std::string> fields;
    std::vector<std::string> self_fields;
    std::vector<std::string> globals;
    bool operator==(const StoreSummary&) const = default;
};

// Shared shape for both methods and free functions, fully resolved.
struct ResolvedFunction {
    std::string name;
    std::vector<ResolvedParam> params;  // self/cls already stripped
    ResolvedType return_type;
    bool returns_none = false;  // `-> None` (or no annotation) -> C++ `void`
    bool is_static = false;
    bool is_classmethod = false;
    // frontend::FunctionSig::uses_cls_value: this classmethod gives CPython's answer only when it runs for its
    // declaring class itself (checker.cpp's check_classmethod_cls_binding).
    bool uses_cls_value = false;
    bool is_overload = false;
    bool is_abstract = false;
    bool is_stub = false;      // abstract, with a body of nothing but `...`, `pass` or a docstring: C++ has none for it
    bool is_inline = false;    // @__inline__ (see docs/04-compiler-internals/cpp-glue.md)
    // What `@__noexcept__` says (outline.h's NoexceptSpec); the facts below are S5.7's
    // (noexcept-inference.md) and every one is folded into FP_iface.
    natpy::frontend::NoexceptSpec noexcept_spec = natpy::frontend::NoexceptSpec::Default;
    // A call of exactly this implementation, its arguments already evaluated, cannot propagate an
    // exception (prologue, stub body and body included; for a generator, creating it). True for `On`.
    bool nothrow = false;
    // A generator's body cannot throw, so iterating it cannot either.
    bool gen_body_nothrow = false;
    // Every native C++ default argument (evaluated at the call site) cannot throw.
    bool defaults_nothrow = false;
    // S5.7 proved `nothrow` for an eligible function (or a getter under a `noexcept` slot): emit `noexcept`.
    bool noexcept_inferred = false;
    // S5.8 (store-effects.md): which fields and module variables a call of exactly this implementation may store,
    // its callees' stores included. Folded into FP_iface.
    StoreSummary store_effects;
    // S5.5 (refcount-elision.md Phase 3g): a call of exactly this implementation with inert or plain data
    // arguments changes no list or array, stores no field, rebinds no module variable and releases nothing that
    // could run user code, so a frozen region may contain it. Folded into FP_iface.
    bool loop_safe = false;
    // `@functools.lru_cache` / `@cache` (frontend::FunctionSig::is_lru_cached): the public function memoizes its
    // results per argument tuple and its body lives under the hidden `<name>__natpy_lru_impl`. Its parameters
    // always keep the owning convention: the cache key holds them.
    bool is_lru_cached = false;
    int64_t lru_cache_maxsize = 128;  // entries kept, -1 for an unbounded cache
    // @final (typing.final) -- no subclass may override this method. Carried
    // cross-module (unlike frontend::FunctionSig::is_final, which only lives
    // on the declaring module's own outline) so validate.cpp's
    // check_final_inheritance can enforce this against a base class
    // imported from another module or a --lib bundle with no source.
    bool is_final = false;
    // True iff frontend::FunctionSig::is_generator was set (control-flow.md
    // §3: this `def`'s own body contains a `yield`, not counting a
    // further-nested def/lambda's). Drives codegen's `Generator<T>`
    // return-type substitution (in place of `return_type`/`returns_none`
    // above, which still carry whatever the source's own `-> Iterator[T]`
    // annotation resolved to, for anything that wants the "as annotated"
    // shape) and `co_yield`/`co_return` statement lowering.
    bool is_generator = false;
    // An `async def` (async.md §3). A call of it is an ordinary one that gives the `Coroutine[T]` or `AsyncGenerator[T]`
    // of `return_type`; its body is a second C++ function of the same name, with a CoroStart before its parameters.
    bool is_async = false;
    bool is_async_generator = false;
    // S6 only: the second of those C++ functions (codegen/coroutine_bodies.h).
    bool is_coroutine_body = false;
    // For a generator, the type T of what it yields, for `Generator<T>` (control-flow.md §3), with the category a TypeId
    // argument of the return type lacks; `object` where the declared return names none. For an `async def`, what its body
    // returns (`_NoneType` for None) or, in an async generator, yields (interface.cpp's set_element_type).
    std::optional<ResolvedType> element_type;
    // PEP 695 bracketed type parameters, resolved from
    // frontend::FunctionSig::type_params (see interface.cpp's
    // resolve_function / sema/types.h's ResolvedTypeParam). Empty for an
    // ordinary function. A method may carry its own type params in addition
    // to the enclosing class's (carried on ClassInterface::type_params below).
    std::vector<ResolvedTypeParam> type_params;
    // `typing.overload` signatures (functions-and-calls.md §11), resolved
    // from frontend::FunctionSig::overloads, in declaration order. Non-empty
    // only on an overloaded name's implementation entry, whose own
    // params/return_type stay the implementation's annotations and are never
    // emitted: callers bind against one of these overloads (the first whose
    // parameters accept the argument types, like mypy) and each overload is
    // emitted as its own C++ overload whose body is the implementation's body
    // checked against that overload's parameter types. Each overload's
    // parameter defaults are the implementation's (a stub's `= ...` only says
    // the parameter is optional).
    std::vector<ResolvedFunction> overloads;
    // A method with type parameters of its own that subclasses override or implement, on the class that declares it first:
    // it has a virtual slot (generic_dispatch.h).
    bool dispatches = false;
    // A static or class method some subclass redefines: a call through an instance goes to a virtual function beside it
    // (redefinitions.h, classes-inheritance.md §5e).
    bool has_static_slot = false;
    // An arithmetic dunder (`__add__`) whose reflected one a subclass redefines: the operator asks the right operand first
    // when its class derives from the left one's (redefinitions.h, classes-inheritance.md §5e).
    bool has_reflected_slot = false;
    // Checker-local, never serialized: this copy's types already carry the receiver's type arguments, so
    // substituting them again would capture a type parameter those arguments mention.
    bool receiver_substituted = false;
    // On an overload itself (is_overload): its index in the implementation
    // entry's `overloads`, i.e. the suffix of its body's overload_body_key.
    size_t overload_index = 0;
    // On an overload of a free function: appended to its C++ name when its C++ parameter types may be the very
    // types of another overload of the set (`cython.double` and `float` are both `double`), which C++ could not
    // tell apart -- `__natpy_overload_<i>`; empty for every other function (assign_overload_cpp_names,
    // functions-and-calls.md §11a). Every declaration, definition, call and address of the overload spells it.
    std::string cpp_suffix;
    // True on the implementation entry (never on one of its own `overloads`)
    // when `overloads` above was synthesized by union-param cartesian
    // expansion (unions.md) rather than by explicit `@overload` stubs --
    // purely a diagnostics/fingerprint distinction; every downstream
    // consumer (body-checking, call-site overload selection, C++ emission,
    // `.ntpi` serialization) treats both origins identically.
    bool is_union_expansion = false;
    // `-> NoReturn` / `-> Never` (typing): a call never completes normally -- it always raises (or loops forever).
    // `returns_none` is set too (C++ `void`, declared `[[noreturn]]`); definite assignment treats a call statement
    // of it as leaving the block, and the body itself may neither `return` nor reach its end (control-flow.md §5).
    bool is_noreturn = false;
    natpy::diagnostics::SourceSpan span;

    // The body runs in a coroutine frame, which outlives the call.
    bool suspends() const { return is_generator || is_async; }
    // Nothing its `return` statements give is wanted.
    bool body_returns_none() const {
        if (!is_async) return returns_none || is_generator;
        return is_async_generator || (element_type->id.module == "builtins" && element_type->id.name == "_NoneType");
    }
    // What it yields, when it does.
    std::optional<ResolvedType> yield_type() const {
        return is_generator || is_async_generator ? element_type : std::nullopt;
    }
};

// Whether this function's C++ declaration and definition carry `noexcept` (noexcept-inference.md).
// Every signature codegen emits for it -- header and source, wrappers and synthesized overrides of its
// slot -- reads this, so the two never disagree.
inline bool emits_noexcept(const ResolvedFunction& f) {
    return f.noexcept_spec == natpy::frontend::NoexceptSpec::On || f.noexcept_inferred;
}

struct ResolvedField {
    std::string name;
    ResolvedType type;
    // The class-body default expression (`x: int = 0`), mirroring
    // ResolvedParam's own has_default/default_expr/should_hoist_default
    // above -- only meaningful for a dataclass with no explicit __init__,
    // whose synthesized constructor turns each field into a defaulted
    // parameter (checker.cpp's type_of_constructor_call_for_tid,
    // emit_header.cpp's synthesized dataclass constructors). default_expr
    // is a raw AstNode* into the defining module's own outline AST and does
    // not survive the .ntpi interface firewall (see interface_io.cpp).
    bool has_default = false;
    const natpy::frontend::AstNode* default_expr = nullptr;
    // The field's own annotation AST: the target `default_expr`/`default_factory` is typed against and emitted for.
    const natpy::frontend::AstNode* annotation = nullptr;
    // `= field(default_factory=...)`/`compare=`/`hash=` (frontend::Field). default_factory, like
    // default_expr, does not survive the .ntpi firewall; has_default_factory does.
    const natpy::frontend::AstNode* default_factory = nullptr;
    bool has_default_factory = false;
    bool compare = true;
    bool repr = true;
    bool init = true;  // false: the synthesized `__init__` takes no such parameter
    std::optional<bool> hash;
    // `x: Final[T]` (final-constants.md), carried through from
    // frontend::Field::is_final -- only ClassInterface::class_constants
    // consumes it today.
    bool is_final = false;
    // The class-body default's once-evaluated cell (ResolvedParam::default_cell's counterpart): CPython
    // evaluates `x: T = value` once, when the class body runs, and every instance that has not assigned its
    // own `x` sees that one object. Each instance's field starts from the cell (a shared list stays shared);
    // a `ClassVar` (ClassInterface::class_vars) *is* the cell. Empty without a class-body value.
    std::string default_cell;
    std::string default_cell_module;
    // The instance field starts from the cell, not from a re-rendered literal: its value is an object whose
    // identity (or whose one-time evaluation) is observable. A literal default has a cell too, for `C.x`.
    bool default_shared = false;
    natpy::diagnostics::SourceSpan span;
};

// One resolved `@property` declaration (plan-properties.md Phase C). The
// getter/setter/deleter are *indices* into ClassInterface::methods -- NOT
// `ResolvedFunction*` pointers -- because a ClassInterface is stored by value
// in ResolvedInterface::classes and copied across module boundaries (the
// interface firewall, pipeline.md §1), so pointers into `methods` would
// dangle. The `__natpy_get_*`/`__natpy_set_*`/`__natpy_del_*` methods stay in
// `methods` (codegen emits them as ordinary C++ members); this entry just
// groups them under the property's original name and carries its two value
// types. They may differ (an asymmetric property, e.g. a `T | None` getter
// over a `T` setter, as mypy allows): a read is typed by the getter's return,
// a write (`obj.p = v`) is checked against the setter's parameter.
struct PropertyInfo {
    std::string name;
    ResolvedType value_type;         // the getter's return type
    ResolvedType setter_value_type;  // the setter's value parameter type (== value_type without a setter)
    size_t getter = 0;               // index into methods (always present when a
                                     // PropertyInfo exists -- a getterless entry is
                                     // dropped with a diagnostic at resolve_class)
    std::optional<size_t> setter;
    std::optional<size_t> deleter;
};

// A resolved class: category, linearized base chain, and fully resolved
// fields/methods. "Linearized base chain" here is best-effort (classes-
// inheritance.md notes single concrete inheritance + N interfaces; no
// codegen consumes this yet, see pipeline.md S4's "inheritance shape" bullet)
// -- it is simply every base's resolved TypeId + category, in `bases` order.
struct ResolvedBase {
    TypeId id;
    TypeCategory category = TypeCategory::Reference;
};

// `EnumKind` lives in types.h -- ResolvedTypeParam's enum-kind bound needs it
// there, and types.h cannot include this header.

// The inferred shape of an enum's member values, derived from their literal
// types at S4 (never source-declared): drives which `__natpy_get_value()`
// lowering shape S6 emits (§7's three special cases).
enum class EnumValueShape { AllInt, AllStr, Mixed };

// One resolved `enum.Enum` member (`NAME = <literal>`), in declaration
// order. `value_type` is the literal's own resolved type (`int`/`str`/
// `bool`/`float`); mixed-shape enums keep each member's own concrete type
// here even though `.value` itself types as `object`.
struct ResolvedEnumMember {
    std::string name;
    ResolvedType value_type;
    // The member's own literal value, carried through to S6 -- exactly one
    // of these is set (whichever matches `value_type`), and neither is set
    // for a member S4 already rejected as non-constant. Codegen needs the
    // literal itself, not just its type: an all-int enum's nested C++ `enum
    // class Value` uses the declared ints as explicit enumerator
    // initializers, and every `__natpy_get_value()` switch arm returns the
    // literal directly (value-vs-reference.md §7). The raw AST node is not
    // reachable from S6, so the value rides the interface instead.
    std::optional<int64_t> int_value;
    std::optional<std::string> str_value;
    natpy::diagnostics::SourceSpan span;
};

struct ClassInterface {
    // The tracked methods some proper subclass in the program declares, and whether classes the program does not have may
    // subclass this one too (redefinitions.h). Set by the driver once every module is resolved; not serialized.
    std::set<std::string> redefined_below;
    bool open_below = false;
    std::string name;
    TypeId id;
    TypeCategory category = TypeCategory::Reference;
    bool is_value_type = false;
    // Set (to Plain/IntEnum/StrEnum) when this class declares an `Enum`/
    // `IntEnum`/`StrEnum` base (value-vs-reference.md §7). An enum class
    // always also has category == TypeCategory::Value and is_value_type ==
    // true -- it rides the ordinary value-type box/unbox/pass-by-const-ref
    // machinery; enum_kind only selects the extra codegen (Value enum
    // class, EnumType marker base) layered on top.
    EnumKind enum_kind = EnumKind::None;
    EnumValueShape enum_value_shape = EnumValueShape::AllStr;
    std::vector<ResolvedEnumMember> enum_members;
    natpy::frontend::DataclassInfo dataclass;
    // Every dataclass field default / default_factory, ancestors' included, cannot throw (S5.7): a
    // synthesized constructor evaluates them at the call site.
    bool field_defaults_nothrow = false;
    // Declared by the stdlib's own build, whose `__emit_cpp__` storage holds only values of the class's fields and
    // type arguments (S5.8, store-effects.md §4). Any other class with hand-written C++ may release anything.
    bool trusted_glue = false;
    bool is_interface = false;
    // `class P(Protocol)` (generics.md §3): a structural contract, not a
    // class. It is never instantiated and never a base anything derives from
    // at the C++ level; its one job is to be a type parameter's bound, and a
    // type argument satisfies it by *having* its members, whatever it is --
    // a primitive, a @value_type struct or a reference class.
    bool is_protocol = false;
    // `@runtime_checkable` on it: a class that has its members is given it as a base, so `isinstance` finds it.
    bool is_runtime_checkable = false;
    bool is_final = false;  // @final (typing.final) -- emit C++ `final`; no subclassing
    // @__cpp_include__("header.h"[, undef_capture={...}]) propagated
    // verbatim from ClassDecl (see frontend/outline.h's CppIncludeSpec) --
    // one entry per stacked decorator. Non-empty means: emit `#include`
    // for each header in the module header (codegen/emit_header.cpp),
    // plus any requested undef-capture accessors, and -- when this class
    // declares no `__init__` of its own -- an automatic `using Base::Base;`
    // is not needed for *this* class (it only matters for a *subclass* of a
    // cpp_include-bearing base; see ClassInterface::bases resolution).
    std::vector<natpy::frontend::CppIncludeSpec> cpp_includes;
    std::optional<std::vector<std::string>> match_args;  // the class's own `__match_args__` (class_match_args)
    // Class-body-level `__emit_cpp__("...")` raw text, propagated verbatim
    // from ClassDecl::emit_cpp in source order (docs/04-compiler-internals/
    // cpp-glue.md). Spliced into the generated class body by
    // codegen/emit_header.cpp immediately after the opening `public:` label.
    std::vector<std::string> emit_cpp;
    std::vector<ResolvedBase> bases;
    std::vector<ResolvedField> fields;
    // Class-body `Final[T]` CONSTANTS (`class Colors: gray: Final[Color] =
    // Color(0.5, 0.5, 0.5, 1.0)`) -- deliberately kept OUT of `fields` so
    // every downstream field consumer (the dataclass/value-type constructor
    // parameter list, the member-initializer list, the exception copy
    // constructor, refcount analysis) skips them without needing its own
    // guard: they are not per-instance storage at all. Codegen emits each
    // as a real C++ `static inline const T name = <initializer>;` class
    // member (emit_header.cpp's render_class_constant_decl), the class-scope
    // counterpart of `77d72aa`'s module-level `Final` constexpr lowering,
    // and a `Colors.gray` read lowers to a plain qualified
    // `NatPy::<mod>::Colors::gray` (emit_source.cpp, keyed off
    // TypedAnnotations::class_constant_access).
    //
    // Eligibility (interface.cpp's class_constant_initializer_is_pure):
    // `Final[T]` + a class-body initializer, on a non-dataclass, non-enum
    // class, where T is Value category (a @value_type, an enum, or a scalar
    // -- never a Ref<T>, which would make this a cross-TU-ordered dynamic
    // initializer) and the initializer is a literal or a constructor call
    // whose arguments are all literals. Anything else stays an ordinary
    // field, exactly as before.
    std::vector<ResolvedField> class_constants;
    // Class-body `x: ClassVar[T] = value` attributes (classes-inheritance.md §4c): one value shared by the class,
    // its subclasses and every instance -- the field's default_cell, evaluated when the class body runs. Kept out
    // of `fields` (no per-instance storage, no dataclass parameter), like class_constants.
    std::vector<ResolvedField> class_vars;
    // Every member some method of this class reaches through `super().<name>` (FunctionSig::super_calls).
    std::vector<std::string> super_call_names;
    // Class-body PEP-695 `type X = <value>` aliases (frontend::ClassDecl::
    // type_aliases), resolved to a real ResolvedType keyed by name.
    // Deliberately NOT emitted as any member of the class or its `type`
    // singleton -- exactly like a module-level type alias (types.cpp's
    // own_type_aliases_by_name_), this is a purely compile-time binding with
    // no runtime representation. A read (`cls.AP` inside a @classmethod,
    // `GridBase.AP` externally -- checker.cpp's type_of_attribute) is typed
    // as the bare `type[C]` value the aliased class itself already has (C =
    // this map's ResolvedType::id), so the existing enum-member/class-
    // constant/property machinery for a `type[C]`-typed receiver applies to
    // `cls.AP.row`/`GridBase.AP.column` unchanged; emit_source.cpp's
    // emit_attribute discards the receiver and re-derives `C::s__class__()`
    // directly by name, same as the class_constant_access pattern above.
    // Non-generic only for now (mirrors ResolvedInterface::type_aliases at
    // module scope) -- a class-body alias with its own bracketed type
    // params is not yet supported.
    std::map<std::string, ResolvedType> type_aliases;
    // One entry per distinct property name among this class's own `@property`
    // methods (plan-properties.md Phase C), in declaration order -- the
    // property's getter/setter/deleter grouped by original name. See
    // PropertyInfo above; populated in resolve_class from
    // ClassDecl::properties (frontend/outline.h).
    std::vector<PropertyInfo> properties;
    std::vector<ResolvedFunction> methods;
    // PEP 695 bracketed type parameters (`class Box[T]:`), resolved from
    // frontend::ClassDecl::type_params. Non-empty here drives codegen's
    // "emit as a real C++ class template, header-only body" path
    // (generics.md §2/§4) and type_mapping.cpp's `Box[int]` ->
    // `Box<int64_t>` subscript rendering; a per-parameter bound/default
    // drives a `requires` clause / default template argument
    // (emit_header.cpp, generics.md's "Resolved" section).
    std::vector<ResolvedTypeParam> type_params;
    natpy::diagnostics::SourceSpan span;
};

// One entry of the module's symbol table (own declarations, self-mapped, +
// the aliases introduced by `from ... import`) -- what S5/S6/importers use
// to look an unqualified name up to its defining module + real name.
struct SymbolEntry {
    std::string module;  // defining module's dotted name ("" for a builtin)
    std::string name;    // the real (unaliased) name in that module
};

// One name a module makes importable purely by re-exporting it -- a
// source-level `from X import Y [as Z]` at module top level whose `Y` is not
// declared in this module (modules.md §1a, Python's implicit re-export).
// `module`/`name` point at the *canonical* origin (chased through any
// intermediate re-export hops), so a consumer resolves straight to where the
// symbol is really declared. `kind` lets codegen pick the right C++ spelling
// for the re-export without a second cross-module lookup.
struct ReexportOrigin {
    enum class Kind { Class, Function, Variable, TypeAlias, GenericTypeAlias, Decorator };
    std::string module;
    std::string name;
    Kind kind = Kind::Class;
};

// The per-module artifact S4 produces.
struct ResolvedInterface {
    std::string dotted_name;
    // Whether this module is the NatPy stdlib's own (loaded from the `natpy_stdlib` bundle), not a project or
    // library module that happens to share its name (a project's own `math.py` shadows the stdlib's, see
    // module-resolution.md). Set by the driver when it loads a bundle; never serialized. Passes that trust what a
    // stdlib function does (refcount-elision.md Phase 3b-3c, `math.sqrt` runs no user code) check this, not the
    // module's name.
    bool from_stdlib = false;

    std::map<std::string, ClassInterface> classes;      // by class name
    std::map<std::string, ResolvedFunction> functions;  // free functions, by name
    std::map<std::string, ResolvedType> variables;      // module-level vars, by name
    std::map<std::string, SymbolEntry> symbol_table;    // unqualified name -> (module, name)
    // Rendered C++ initializer text for every module-level `Final` constant
    // this module lowers to a real `inline constexpr`
    // (codegen/type_mapping.cpp's constexpr_eligible_final_module_vars /
    // render_constexpr_initializer -- see there for eligibility), by name.
    // Populated once in driver.cpp after every module's TypedModule is
    // available, before any module's S6 codegen runs. AnnotationContext
    // never carries another module's raw AST/outline, so this is what lets
    // a DIFFERENT module's default-argument codegen (a bare `Name` param
    // default referencing this module's Final constant, e.g. at a sparse-
    // keyword call site -- emit_source.cpp's render_bound_args) render the
    // constant's real value cross-module, the same way emit_header.cpp
    // already renders it for this module's own declaration.
    std::map<std::string, std::string> constexpr_final_var_text;
    // The value of each of those that is an `int` or a `bool`, which bounds the arithmetic of whoever reads it
    // (analysis/local_ints.h).
    std::map<std::string, int64_t> final_ints;
    // Found by S5 and set by the driver, for check_protocol_tests: a class of any module may be what a test misses.
    std::vector<ProtocolTest> protocol_tests;
    // Module vars whose ModuleVar::literal_final_value is set, by name: what a library-bundle
    // consumer's conditional imports read in place of the absent outline (modules.md §9).
    std::map<std::string, frontend::LiteralConst> literal_final_values;
    // Validated user-defined decorator templates (function-decorators.md
    // §3), by decorator name. Populated by S4; consumed by S5 (wrapper-body
    // typing) and S6 (wrapper-template / adapter / public-body emission).
    // Local entries hold AstNode* pointers into this module's own outline AST.
    // Imported entries are AST-free copies of a defining module's contract;
    // interface_io reconstructs only scalar custom-argument defaults.
    std::map<std::string, DecoratorSchema> decorators;
    // This module's own top-level `type X = ...` (PEP 695) aliases
    // (type-aliases.md), by alias name -- eagerly resolved to their final
    // ResolvedType (alias-of-alias chains already followed through, same as
    // sema/types.cpp's TypeResolver::resolve_own_type_alias does for the
    // same-module case). Eager rather than lazy (storing the raw AST value
    // expression) because ResolvedInterface must not carry a reference back
    // into this module's own outline AST/frontend types once published
    // cross-module (mirrors ClassInterface's own eagerly-resolved `id`/
    // `category` fields, which is exactly how a cross-module class reference
    // already crosses the module boundary). Consulted by an importing
    // module's TypeResolver (types.cpp's resolve_type_alias cross-module
    // fallback) and by codegen/type_mapping.cpp's resolve_alias_ast-adjacent
    // cross-module lookup, in both cases only after a same-module alias of
    // the same name is confirmed absent (local always shadows imported).
    std::map<std::string, ResolvedType> type_aliases;

    // Generic `type Pair[T] = tuple[T, T]` aliases (type-aliases.md's
    // "Generic aliases" section), by alias name. Distinguished from the
    // non-generic type_aliases above (which are eagerly resolved to a single
    // ResolvedType) because a generic alias's value depends on the type
    // arguments supplied at each use site -- the value AST and type param
    // names are stored here for cross-module subscript resolution.
    std::map<std::string, GenericAliasInfo> generic_type_aliases;

    // Names this module makes importable only by re-exporting them (a
    // source-level `from X import Y [as Z]` whose `Y` this module does not
    // itself declare), keyed by the local (post-`as`) name -> canonical
    // origin. modules.md §1a. Populated by resolve_interface; consulted by an
    // importing module's build_symbol_context (to chase a `from this-module
    // import Y` straight to the origin), by codegen's `.cpp` alias block, and
    // folded into fp_iface. The implicit S2.5 `from builtins import ...` edge
    // (ImportDecl::implicit) is excluded -- those names are in scope
    // everywhere already and are not this module's to re-export.
    std::map<std::string, ReexportOrigin> reexports;

    // Module-level `__cpp_include__(...)` statements, in source order
    // (ModuleOutline::cpp_includes, cpp-glue.md). Emitted ahead of every
    // class's own `@__cpp_include__` headers; an importer reads their
    // `undef_capture` symbols like a class's.
    std::vector<natpy::frontend::CppIncludeSpec> cpp_includes;

    // FP_iface(m): a deterministic hash over a canonical rendering of the
    // above, folding in the imported modules' own FP_iface values so
    // interface fingerprints chain through the import DAG (pipeline.md §3).
    uint64_t fp_iface = 0;
};

// What `@dataclass` does to a class's `__hash__` -- CPython's `_hash_action` table over
// (unsafe_hash, eq, frozen, own `__hash__`), classes-inheritance.md §5a. Inherit: leave
// `__hash__` alone (object identity or a base class's); Unhashable: `__hash__ = None`;
// Synthesize: hash the fields with `hash=True` (`compare=True` when unset). A class that is
// not a dataclass, or whose `unsafe_hash=True` collides with its own `__hash__` (a
// validate.cpp error), always inherits.
enum class DataclassHashAction { Inherit, Unhashable, Synthesize };
DataclassHashAction dataclass_hash_action(const ClassInterface& ci);

// Whether a subclass can override `m`, declared on `ci` (noexcept-inference.md §4): never for a final class,
// a value type, an enum, an `@final`, static or class method, or `__init__` (non-virtual).
// `ClassVar[T]` / `typing.ClassVar[T]` as a class-body annotation (classes-inheritance.md §4c): nullopt when
// `annotation` is something else, nullptr for a bare `ClassVar`, otherwise the `T` node.
std::optional<const natpy::frontend::AstNode*> classvar_annotation_inner(const natpy::frontend::AstNode* annotation);

// Whether evaluating default `d` once, when its `def` runs, differs observably from evaluating it at every call that omits
// it (functions-and-calls.md §6). Not for a literal (or an operator tree of literals), a class or function named as a
// value, an attribute of a class (an enum member, a class constant) or a `Final` module constant. Anything else does: a
// call, a display, a comprehension, a plain module variable that a `global` statement may rebind later.
bool default_is_evaluated_once(const natpy::frontend::AstNode& d, const ResolvedInterface& own,
                               const std::map<std::string, ResolvedInterface>& imports);

// `__helper`: CPython mangles the name with its class's, so a subclass's method of that name is another one
// (classes-inheritance.md §5d).
bool is_private_method(const ResolvedFunction& m);

bool method_is_overridable(const ClassInterface& ci, const ResolvedFunction& m);

// Whether `f` takes part in a dataclass's synthesized `__hash__`.
bool dataclass_field_hashed(const ResolvedField& f);

// Resolves a class by identity, for the helpers below (each stage has its own lookup).
using ClassLookup = std::function<const ClassInterface*(const TypeId&)>;

// The bases owning a `noexcept` virtual slot named `name` that a method of `ci` overrides: on each base path, the
// nearest base declaring it. With `arity`, a base method with another parameter count is hidden, not overridden.
std::set<std::string> noexcept_slot_owners(const ClassInterface& ci, const std::string& name,
                                           std::optional<size_t> arity, const ClassLookup& lookup);

// Whether `m`, declared on `ci`, is a `noexcept` virtual slot: it emits `noexcept`, or it is a bodied override of
// such a slot, which S5.7 proves nothrow and marks or rejects (noexcept-inference.md §4). Structural, so it does
// not depend on the order S5.7 decides a module's methods in.
bool is_noexcept_slot(const ClassInterface& ci, const ResolvedFunction& m, const ClassLookup& lookup);

// Whether instances of the class behind `b` carry instance state (classes-inheritance.md §1a): it or an ancestor
// declares a field or class-body `__emit_cpp__` storage, or an ancestor is a hand-written runtime class (no
// ClassInterface, e.g. `Exception`). `object`
// and value bases carry none. A class has at most one stateful base, its primary base, inherited non-virtually;
// every stateless base is inherited `virtual`.
bool base_is_stateful(const ResolvedBase& b, const ClassLookup& lookup);
bool class_is_stateful(const ClassInterface& ci, const ClassLookup& lookup);

// The index in `ci.bases` of its stateful base, if any.
std::optional<size_t> primary_base_index(const ClassInterface& ci, const ClassLookup& lookup);

// Whether `ci`'s class object is the runtime's one `generic_type` rather than a descriptor class of its own
// (classes-inheritance.md §7): a generic class or a non-generic interface whose descriptor would carry only its
// identity -- a reference class with no property, whose compiled bases are all erased too. So every compiled
// ancestor of an erased class is erased, and a `type[C]` converts to any ancestor's `type[...]` in C++.
bool class_descriptor_is_erased(const ClassInterface& ci, const ClassLookup& lookup);

// The direct base `super().<name>` is spelled through from a method of `ci`: the one whose MRO holds the first class
// after `ci` in `ci`'s C3 MRO (CPython's) that has `name` -- a method, a property, or a dataclass's synthesized
// `__init__`. A hand-written runtime base is assumed to have it. 0 when no base has it.
size_t super_base_index(const ClassInterface& ci, const std::string& name, const ClassLookup& lookup);

// `id`'s C3 linearization, `object` excluded; empty when its bases admit no consistent order.
std::vector<TypeId> class_mro(const TypeId& id, const ClassLookup& lookup);

// Whether every class of the program that has the members of a `@runtime_checkable` Protocol some module tests with
// `isinstance`, and that the tested value may be, derives from it; a diagnostic at each test where one does not, since NTI
// would answer False where CPython answers True (runtime-type-info.md §5b). Run once every module is checked.
bool check_protocol_tests(const std::map<std::string, ResolvedInterface>& modules,
                          natpy::diagnostics::DiagnosticSink& diagnostics);

// The classes of `module` that `ci`'s fields and signatures name as `type[C]`: C++ spells that type `C::type_npy7`, which
// needs `C` defined first.
std::set<std::string> classes_named_as_type(const ClassInterface& ci, const std::string& module);

// A name that two unrelated bases of a class both declare and the class does not: CPython takes the first in its MRO,
// also through a reference to the other base (classes-inheritance.md §1b).
struct InheritedChoice {
    std::string name;
    const ClassInterface* owner = nullptr;          // the class whose member it is
    std::vector<const ClassInterface*> others;      // the other declarations no class in the MRO overrides
};
// The methods (static, class and `__init__` included; an accessor under its own name) of `ci` that C++ cannot choose by
// itself. Not those a direct base has already chosen.
std::vector<InheritedChoice> inherited_choices(const ClassInterface& ci, const ClassLookup& lookup);

// Where `ci`'s MRO sends a `super().<name>` call made in one of its ancestors somewhere other than the class NatPy's
// static super() resolution reaches (the cooperative diamond): the diagnostic text, or nullopt.
std::optional<std::string> super_call_mro_divergence(const ClassInterface& ci, const ClassLookup& lookup);

// `'A', 'B'`, for a diagnostic naming classes.
std::string quoted_class_list(const std::set<std::string>& names);

// CPython's dataclass field order for `ci`: every dataclass ancestor's fields, base-first
// (reached through non-dataclass bases too), then `ci`'s own; a redeclared field keeps its
// original position and takes the new declaration.
std::vector<ResolvedField> dataclass_fields(const ClassInterface& ci, const ClassLookup& find_class);

// The `__post_init__` a synthesized dataclass `__init__` calls on an instance of `ci`: its own, else the nearest
// ancestor's; nullptr when it has none.
const ResolvedFunction* dataclass_post_init(const ClassInterface& ci, const ClassLookup& find_class,
                                            TypeId* owner = nullptr);

// Whether the synthesized dataclass `__init__` that constructs `ci` runs on the built object rather than as its C++
// constructor (dataclasses.md §6a): it ends with a `__post_init__` call, or leaves an `init=False` field to one.
bool dataclass_init_is_method(const ClassInterface& ci, const ClassLookup& find_class);

// Whether the @value_type `ci`, instantiated with `args` (empty for a non-generic one), is a C++
// standard-layout type: all of its fields are declared in one class of its @value_type hierarchy,
// no field stores a fixed tuple of two or more slots inline (a `std::tuple` of several slots never is
// standard-layout), none is a `Callable` (libstdc++'s `std::function` is not), and every @value_type stored inline in a field (directly, as `T | None` or in a
// tuple) is one too. A field typed by a type parameter with no argument counts as standard-layout.
bool value_type_is_standard_layout(const ClassInterface& ci, const std::vector<TypeId>& args,
                                   const ClassLookup& find_class);

// An aggregate parameter type (value-vs-reference.md §4a): a fixed tuple (`tuple[A, B]`, never
// `tuple[T, ...]`) or a @value_type class, non-nullable and not a type parameter.
bool is_aggregate_param_type(const ResolvedType& type);

// The passing convention of an aggregate parameter (value-vs-reference.md §4a), a function of its type
// only: always `const T&` (ConstRef), whatever its size. A generator's are by value instead (ByValue for
// a @value_type, the tuple's own `passing()`): its frame outlives the call that created it. nullopt when
// `type` is not an aggregate or is an erased enum (`IntEnum`/`StrEnum` are an `int`/`str`) -- the type's
// own `passing()` then stands.
std::optional<ParamPassing> aggregate_param_passing(const ResolvedType& type, bool in_generator,
                                                    const ClassLookup& lookup);

// Replaces every type of a parameter list, or of a whole signature, by what `f` makes of it.
template <typename F>
void map_types(std::vector<ResolvedParam>& params, F&& f) {
    for (ResolvedParam& p : params) {
        p.type = f(p.type);
        for (ResolvedType& arg : p.default_type_args) arg = f(arg);
        if (p.variadic_element_type.has_value()) p.variadic_element_type = f(*p.variadic_element_type);
    }
}
template <typename F>
void map_types(ResolvedFunction& fn, F&& f) {
    map_types(fn.params, f);
    fn.return_type = f(fn.return_type);
    if (fn.element_type.has_value()) fn.element_type = f(*fn.element_type);
}

// The attributes that the positional sub-patterns of a class pattern `C(p, q)` test, in order (pattern-matching.md §6):
// what `ci` or its nearest base writes as `__match_args__`, or, for a dataclass, the parameters of its `__init__`. nullopt
// when no class of the chain gives any.
std::optional<std::vector<std::string>> class_match_args(const ClassInterface& ci, const ClassLookup& find_class);

// The parameters of the `__init__` a dataclass synthesizes from its `fields` (dataclass_fields), less the `init=False`
// ones; `owner`, the class constructed, owns each default (ResolvedParam::dataclass_default_owner).
std::vector<ResolvedParam> dataclass_init_params(const std::vector<ResolvedField>& fields, const TypeId& owner);

// What constructing an object of a class runs, found as CPython finds `__init__`: the first class of the MRO that declares
// one, that `@dataclass` gives one, or that is an exception of the runtime, whose own takes any arguments.
struct Constructor {
    enum class Kind { None, Init, Dataclass, Exception };
    Kind kind = Kind::None;
    const ClassInterface* owner = nullptr;   // the class it is of, for Init and Dataclass
    const ResolvedFunction* init = nullptr;  // for Init: the declaration, whose overloads a call chooses among
};
Constructor constructor_of(const ClassInterface& ci, const ClassLookup& find_class);

// The parameters a call constructing `ci` binds against: its constructor's (constructor_of). nullopt when it has none
// (`object()`'s empty constructor).
std::optional<std::vector<ResolvedParam>> constructor_params(const ClassInterface& ci, const ClassLookup& find_class);

// Whether `ci` is constructed by a runtime exception's `__init__`, which takes any arguments.
bool exception_ctor_is_builtin(const ClassInterface& ci, const ClassLookup& find_class);

// Whether `@dataclass` gives `ci` itself the dunder `name` -- `__eq__` (eq=True), `__hash__`
// (dataclass_hash_action other than Inherit), `__lt__`/`__le__`/`__gt__`/`__ge__`
// (order=True). Codegen emits these (emit_header.cpp); they are not in `ci.methods`, so a
// structural member lookup (a Protocol bound) asks here as well.
bool dataclass_synthesizes_dunder(const ClassInterface& ci, const std::string& name);

// Adapts every already-resolved import's ResolvedInterface down to the
// narrow ExternalModuleView shape types.h's resolver consumes (see types.h's
// header comment on why it doesn't depend on ResolvedInterface directly).
// Shared by interface.cpp's own resolve_interface (S4) and checker.cpp's
// BodyChecker (S5) -- each stage builds its own TypeResolver over the same
// already-resolved imports, so both need the identical adaptation; keeping a
// single copy avoids the two call sites' adaptations drifting apart.
std::map<std::string, ExternalModuleView> build_external_views(
    const std::map<std::string, ResolvedInterface>& already_resolved_imports);

// Resolves `outline`'s ResolvedInterface. `already_resolved_imports` must
// already contain an entry for every module `outline` imports (guaranteed by
// calling this once per module in import_graph.h's `waves` order, wave 0
// first -- see driver.cpp). Structural validation (modules.md §5,
// functions-and-calls.md §2 -- see validate.h) runs as part of this call;
// its diagnostics are appended to `diagnostics` alongside any resolution
// diagnostics.
ResolvedInterface resolve_interface(const natpy::frontend::ModuleOutline& outline,
                                     const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                                     natpy::diagnostics::DiagnosticSink& diagnostics);

// The indices of the members iterating an enum yields: a member repeating an earlier one's value is that member's alias
// (value-vs-reference.md §7) and is left out.
std::vector<size_t> iterated_enum_members(const ClassInterface& ci);

// Recomputes `iface.fp_iface` over its current (possibly post-S4-mutated)
// contents -- used after S5.5 stamps `ResolvedParam::ownership`, so the
// fingerprint and the serialized `.ntpi` reflect the borrowed-parameter
// summary. Same canonical form `resolve_interface` computed at S4.
void recompute_fp_iface(ResolvedInterface& iface, const natpy::frontend::ModuleOutline& outline,
                        const std::map<std::string, ResolvedInterface>& already_resolved_imports);

// The TypedModule::functions key under which S5 stores the body of overload
// `index` of the function/method keyed `qname` ("f"/"Cls.m") -- the
// implementation's body checked against that overload's parameter types
// (ResolvedFunction::overloads).
std::string overload_body_key(const std::string& qname, size_t index);

// Inverse of overload_body_key: `key`'s function/method key and overload
// index, or (key, nullopt) for an ordinary, non-overload key.
inline std::pair<std::string, std::optional<size_t>> split_overload_body_key(const std::string& key) {
    const size_t hash = key.rfind('#');
    if (hash == std::string::npos) return {key, std::nullopt};
    return {key.substr(0, hash), static_cast<size_t>(std::stoull(key.substr(hash + 1)))};
}

}  // namespace natpy::sema
