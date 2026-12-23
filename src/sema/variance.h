// variance.h -- the shared variance core (docs/03-semantics/generic-variance.md):
// one lattice, one type-walker and one conversion planner used by every pass
// that needs to reason about a generic type parameter's declaration-site
// variance -- S4's inference pass and override-return-widening pass
// (interface.cpp) today; S5's assignability check (checker.cpp's
// validate_variance_soundness) and, in a later phase, its own
// maybe_mark_variance_conversion. Previously each of those kept its own,
// independently-drifted copy of "does this class derive that one", "look up
// a class, falling back to builtins", and "is this slot's mismatch sound" --
// this header is the single place those now live.
#pragma once

#include <functional>
#include <optional>
#include <string>
#include <vector>

#include "interface.h"
#include "types.h"

namespace natpy::sema {

// The inference *accumulator*'s lattice -- the same four values as
// types.h's Variance (Bivariant included, generic-variance.md §4), used
// during the fixed point in interface.cpp's infer_module_type_param_variance
// before a parameter's answer has settled. Bivariant is the fixed point's
// seed and the identity element of variance_meet: "no evidence yet, could
// still turn out either way". Unlike the pre-Bivariant-storage design, this
// is now a perfectly ordinary resting state too -- a class whose type
// parameter has no real occurrence anywhere (a "phantom") converges here and
// stays here, and collapse_lattice below maps it straight through to
// Variance::Bivariant, not folded into Invariant or Covariant.
enum class VarianceLattice { Bivariant, Covariant, Contravariant, Invariant };

Variance collapse_lattice(VarianceLattice v);
VarianceLattice lattice_of(Variance v);

// The meet (greatest lower bound) of two accumulated claims about the same
// type parameter: Bivariant (top) is the identity, Invariant (bottom)
// absorbs everything, and two disagreeing non-top claims (Covariant vs.
// Contravariant) collapse to Invariant. Every occurrence folds into the
// running answer via this meet, so the accumulator only ever moves *down*
// the four-element lattice as more evidence arrives -- a fixed-point loop
// seeded at Bivariant is therefore genuinely monotone (never oscillates,
// terminates with no iteration cap needed for correctness).
VarianceLattice variance_meet(VarianceLattice a, VarianceLattice b);

// The position one specific occurrence of a type parameter sits at --
// distinct from VarianceLattice, which is the *combined* answer across every
// occurrence. Unlike VarianceLattice this has no top element: a concrete
// occurrence is always in exactly one of these three positions.
enum class VariancePosition { Covariant, Contravariant, Invariant };

VariancePosition flip_position(VariancePosition p);

// Multiplies an accumulated position by one more nesting level's own
// declared/inferred variance -- sign multiplication, Invariant absorbing.
VariancePosition multiply_position(VariancePosition pos, Variance slot_variance);

// The lattice-level counterpart of multiply_position above, used only by
// walk_type's own recursion (below): multiplies `pos` by one more nesting
// level's own slot variance, which -- mid-fixed-point, via
// VarianceWorkingLookup -- may still be the unresolved top element. Returns
// nullopt exactly when `slot_variance` is Bivariant: with no evidence yet
// for which direction that slot even runs, an occurrence nested inside it
// carries no evidence either, and must contribute nothing to the
// accumulator (VarianceLattice::Bivariant is variance_meet's own identity,
// so "contribute nothing" and "skip this subtree's occurrences entirely"
// are the same thing) -- multiplying a definite sign by "unknown" cannot
// itself become a definite sign, in either direction, so the caller must
// not recurse into that subtree at all this pass (once the slot itself
// resolves, a later pass sees a real Covariant/Contravariant/Invariant
// value here and correctly recurses then).
std::optional<VariancePosition> multiply_position_lattice(VariancePosition pos, VarianceLattice slot_variance);

// Whether `m`'s own occurrences of a type parameter can ever constrain that parameter's
// inferred variance, or ever need forwarding through a synthesized variance view -- the single
// shared answer to "is this member virtual for variance purposes", used by interface.cpp's
// infer_one_type_param, checker.cpp's validate_variance_soundness, variance.cpp's own
// view_ineligibility_reason and emit_header.cpp's view_forwardable_method alike, so the four
// stay in lockstep by construction rather than by four independently-maintained comments.
// False for:
//   - a `@final` method (interface.h's ResolvedFunction::is_final) -- check_final_inheritance
//     (validate.cpp) rejects any subclass override of it at check time, so its own vtable slot,
//     even though still emitted `virtual` in C++ (codegen makes no is_final-specific emission
//     choice), is never actually reached through a different override anywhere; a synthesized
//     view derives G<T...> (the target instantiation) directly, so a final member it doesn't
//     forward is simply inherited from G<T...> unchanged, and its own signature's occurrences
//     of G's type parameters -- reachable only from `self` at the object's own (target)
//     instantiation, never through a source-instantiation override -- place no constraint on
//     them (generic-variance.md §3/§6's C#-contrast paragraph has the full soundness argument).
//   - a method declaring its own bracketed type parameters (`ResolvedFunction::type_params`) --
//     generics.md §2's own table: a member function template can never reach a C++ vtable slot
//     in the first place, so it is unconditionally non-virtual regardless of which name (if any)
//     it shares with the class's own type parameters (a strict generalization of the older,
//     same-name-only `method_shadows`/`method_shadows_type_param` checks each of those two
//     passes also runs for an unrelated reason -- keeping the method's *own* type parameter's
//     occurrences from being misattributed to a same-named class type parameter -- which stays
//     necessary independently of this predicate whenever this predicate alone doesn't already
//     skip the whole method).
// Every other member (`__init__`/`__del__`, `@staticmethod`/`@classmethod`, a `**kwargs`
// parameter, a non-adapter generator, ...) has its own, separately-motivated exclusion at each
// call site (a constructor/destructor is exempt from variance inference for a different reason,
// generic-variance.md §3; a view has no `this` to convert a static call through; ...) and is
// intentionally left to that call site's own check, not folded in here.
bool is_virtual_for_variance(const ResolvedFunction& m);

// ClassLookup (interface.h: "resolves a class by identity, for the helpers
// below -- each stage has its own lookup") is reused here unchanged:
// implemented by each caller (interface.cpp during S4, before
// ResolvedInterface exists yet; checker.cpp during S5, against its own
// ResolvedInterface + imports) since the two phases hold their class tables
// in different shapes.

// `lookup`, with the fallback every caller needs: a handful of
// container/primitive builtins (`list`, `dict`, `frozenset`, a fixed
// `tuple`, `object`, ...) are spelled with an empty TypeId::module
// everywhere outside their own ClassInterface, which is recorded under the
// real `builtins` module (natpy_stdlib/builtins.py) -- types.h's "not owned
// by any NatPy module" convention. A plain `lookup(id)` on such an id always
// misses; this tries the `builtins`-qualified id first (audit #4: without
// this, `frozenset`/a fixed `tuple`'s own base-chain variance is invisible
// to the walker, so any type parameter reaching them through a base clause
// or a nested generic argument comes out invariant no matter what those
// classes' own bodies actually license).
const ClassInterface* lookup_class_or_builtin(const ClassLookup& lookup, const TypeId& id);

// Supplies the fixed point's own in-progress, still-lattice-valued answer
// for a same-module class it is currently inferring -- consulted by
// walk_type's own recursion (below) in place of that class's stored,
// already-three-valued ResolvedTypeParam::variance, so an occurrence
// reached through a not-yet-resolved sibling's slot sees the true
// Bivariant-or-not state instead of whatever stand-in a stored, collapsed
// Variance would otherwise force it to read as. Returns nullptr for any
// class this particular fixed point isn't tracking -- a cross-module class,
// or a same-module one outside the current fixed point's own scope -- and
// walk_type then falls back to that class's stored (already-final)
// ResolvedTypeParam::variance exactly as if no lookup had been supplied at
// all. Keyed by the referenced class's own TypeId (module + name), not by
// ClassInterface identity, since the fixed point's `working` map is itself
// keyed by name.
using VarianceWorkingLookup = std::function<const std::vector<VarianceLattice>*(const TypeId&)>;

// The `int`/`str` a member of an IntEnum/StrEnum is, and is stored as (value-vs-reference.md §7); nullopt for any
// other type.
std::optional<TypeId> erased_enum_value(const ClassLookup& lookup, const TypeId& id);

// Finds `derived`'s own instantiation of the class named (base_module,
// base_name) by walking its base chain, substituting each hop's own formal
// type parameters with the previous hop's concrete arguments -- the same
// substitution a C++ compiler performs implicitly when instantiating a
// derived template. Shared by plan_conversion's own generic-`G` case and by
// any caller (interface.cpp's override-return pass) that needs the
// intermediate instantiation itself, not just a yes/no answer, to build its
// own per-slot diagnostic.
std::optional<TypeId> find_base_instantiation(const ClassLookup& lookup, const TypeId& derived,
                                              const std::string& base_module, const std::string& base_name);

// Walks every occurrence of the bracketed type parameter named `param_name`
// inside `t` (a field's, parameter's or return annotation's fully resolved
// type), starting at `root_pos`, folding each occurrence's contributed
// VarianceLattice value into `acc` via variance_meet. Handles, at any
// nesting depth:
//   - a nullable leaf -- no special-casing needed, since nullability never
//     changes which position an occurrence sits at.
//   - `Callable[[Args...], Ret]` -- each argument is contravariant, the
//     return keeps the enclosing position (mypy's own function-type rule).
//   - `_VarTuple[T]` and a fixed `tuple[T0, ...]` -- every element is
//     covariant (tuple.md: read-only through indexing/iteration).
//   - a referenced class `G[...]`'s own per-slot declared variance
//     (`lookup_class_or_builtin(G)->type_params[i].variance`), multiplying
//     the enclosing position by that slot's sign -- this is what lets a
//     base class's or an unrelated referenced class's own variance
//     propagate through a nested reference to it.
// `working_lookup`, when supplied, is consulted first for every nested
// generic-class reference's own per-slot variance (VarianceWorkingLookup's
// own comment above has the full rationale) -- only interface.cpp's fixed
// point itself supplies this; every other caller (checker.cpp's
// validate_variance_soundness, running after every class's variance has
// already settled) omits it and gets the pre-existing, stored-variance-only
// behavior.
// `depth` guards against a pathologically self-referential shape; nothing
// realistic nests anywhere near the cap.
void walk_type(const ResolvedType& t, const std::string& param_name, VariancePosition root_pos, VarianceLattice& acc,
               const ClassLookup& lookup, const VarianceWorkingLookup& working_lookup = nullptr, int depth = 0);

// A per-type-parameter-name bound lookup, threaded through plan_conversion so
// a source spelled as a bare (unsubstituted) type parameter can consult its
// own declared bound (generics.md's "T: Bound" syntax) instead of being
// treated as opaque outside the bare-`object` erasure case. Each caller
// supplies its own scope: checker.cpp's current function/class type-param
// table during S5, interface.cpp's own during S4. Returns nullptr when
// `name` has no bound (an unbounded parameter, or a name not in scope at
// all) -- every existing call site omits this and gets the pre-existing,
// bound-blind behavior, since it is a trailing defaulted parameter.
using TypeParamBoundLookup = std::function<const ResolvedType*(const std::string&)>;

// ---- plan_conversion: the recursive assignability/coercion planner ----

// What realizing a sound conversion from `from` to `to` needs at the C++
// level. `needs_runtime_work` is false only for the two cases that need no
// conversion emitted at all: an exact identity, or a plain top-level
// reference upcast with every generic argument (if any) identical -- every
// other sound shape (a differing variant slot, a numeric promotion, a
// value boxed to `object`, a nullable lift, ...) sets it true so a caller
// knows a real runtime conversion has to be emitted.
// `views_needed` accumulates, bottom-up across every recursive slot (a
// fixed/var tuple's elements, a Callable's parameters/return, a generic
// class's own differing argument slots), the identity (module + name, args
// cleared) of every generic class whose *own* instance needs a synthesized
// runtime variance view to realize this plan -- one entry per differing
// generic-class conversion step, duplicates included (needs_view_for below
// is the deduplicating reader). Empty whenever the whole plan is identity or
// a plain upcast/box/numeric-promotion/lift with no nested generic-class
// slot difference.
struct ConversionPlan {
    bool needs_runtime_work = false;
    std::vector<TypeId> views_needed;
};

// Deduplicates ConversionPlan::views_needed by class identity (module +
// name), preserving first-seen order -- the whole-plan answer to "which
// generic classes does realizing this conversion need a view for", so a
// caller (checker.cpp's nested-eligibility check, audit #14) can run
// view_ineligibility_reason over every one of them, not just the top level.
std::vector<TypeId> needs_view_for(const ConversionPlan& plan);

// The TypeId-level planner: the single source of truth for "is `from`
// assignable to `to`", covering (recursively, at unbounded nesting depth):
//   - identity
//   - a reference-type upcast, including the implicit universal `object`
//     base every reference class has even when its own ClassInterface::
//     bases never names it (classes-inheritance.md)
//   - a nullable lift (`T -> T | None`; the reverse -- a nullable source
//     into a non-nullable target -- is rejected, audit #10)
//   - boxing a value type (a native scalar or a `@value_type` class) to the
//     unqualified, non-nullable `object`
//   - numeric promotion (`bool -> int -> float`, never the reverse)
//   - a fixed tuple, element by element (each element covariant)
//   - `Callable`: parameters contravariant, return covariant
//   - a generic `G[...]`: finds `from`'s own instantiation of `G` by
//     walking its base chain (substituting each hop's own formal type
//     parameters with the previous hop's concrete arguments), then for
//     every argument slot that differs, recurses according to that slot's
//     own declared variance -- covariant recurses `from -> to`,
//     contravariant recurses `to -> from`, invariant requires the two
//     arguments to already be identical, Bivariant (a phantom slot no
//     member observes) licenses any pair at all with no recursion and no
//     runtime work for that slot. Any number of differing slots is sound,
//     each independently.
//   - a source type param `T` with a resolved bound `B` (audit #10): recurses
//     `plan(B, to)`, so `Source[T: Animal] -> Source[Animal]` is licensed
//     through `T`'s own bound even though `T` itself is opaque. A *target*
//     type param is only ever accepted when the source is that exact same
//     parameter (covered by the plain identity case above, no separate
//     branch needed) -- so `Sink[Animal] -> Sink[T: Animal]` correctly stays
//     rejected. Only consulted when `bound_lookup` is supplied.
// Returns nullopt when no sound conversion exists (an invariant slot's
// mismatch, an unrelated pair of classes, a value type narrowed to some
// reference class other than `object`, a nullable source into a
// non-nullable target, an unbounded/unresolvable type param outside the
// bare-`object` erasure case, ...).
std::optional<ConversionPlan> plan_conversion(const TypeId& from, const TypeId& to, const ClassLookup& lookup,
                                              const TypeParamBoundLookup& bound_lookup = nullptr, int depth = 0);

// The ResolvedType-level entry point: delegates to the TypeId-level planner
// above.
std::optional<ConversionPlan> plan_conversion(const ResolvedType& from, const ResolvedType& to,
                                              const ClassLookup& lookup,
                                              const TypeParamBoundLookup& bound_lookup = nullptr, int depth = 0);

// ---- join_types / meet_types: the lattice's binary operators ----
//
// The least-upper-bound (`join_types`) and greatest-lower-bound
// (`meet_types`) of two resolved types, used wherever two independently
// typed expressions must be reconciled into one static type: `==`/`or`/
// `and` coercion and control-flow narrowing joins (checker.cpp's own
// common_class_ancestor, audit #3) and, in a later phase, generic-function
// type-argument inference's own per-occurrence fold (audit #4). Both share
// one recursive per-slot rule:
//   - identical (nullability aside) -> itself.
//   - both numeric primitives -> the promotion ladder `bool < int < float`:
//     join picks the wider, meet the narrower.
//   - a `Callable[[Args...], Ret]` pair of equal arity -> combined
//     parameter-wise and on the return, exactly like plan_conversion's own
//     Callable case: a parameter position is contravariant, so it takes the
//     *opposite* operation from the one being computed (join_types combines
//     two Callables' parameters via meet_types, and vice versa); the return
//     position keeps the same operation as the enclosing call.
//   - a fixed tuple (equal arity) or a var-length tuple -> combined
//     element-wise, every element covariant (same operation as the
//     enclosing call, tuple.md: read-only).
//   - the same generic class `G[...]` on both sides -> combined per slot
//     according to that slot's own declared variance: a covariant slot
//     takes the enclosing call's own operation, a contravariant slot takes
//     the opposite one (the same sign-flip plan_conversion's own per-slot
//     recursion uses), an invariant slot requires the two arguments to
//     already be identical or the whole combination fails. A Bivariant slot
//     (a phantom no member observes) has no sign to flip -- it takes the
//     enclosing call's own operation directly (same as a covariant slot,
//     order-independent since neither operand's value at it is evidence of
//     anything), and only on failure falls back: `join_types` to `object`
//     (always sound, since nothing ever reads through the slot), `meet_types`
//     to failing the whole combination (a meet has no safe wider fallback).
//   - a value type (a native scalar or a `@value_type` class, on either
//     side) that isn't the same type on both sides -> `join_types` boxes to
//     `object` (the only relation a value type has to anything else);
//     `meet_types` has no sound answer (nullopt) -- a value type's identity
//     is exact, so nothing narrower than itself exists.
//   - two different reference classes -> `join_types` walks each side's own
//     single-inheritance Reference base chain (generic-variance.md) for
//     their nearest common ancestor, falling back to the universal `object`
//     base every reference class has when the chains never meet;
//     `meet_types` returns whichever side is a subtype of the other (audit
//     #3's "the one that derives the other"), or nullopt when neither is.
// Nullability: `join_types` is nullable if either side is; `meet_types` is
// nullable only if both sides are.
std::optional<ResolvedType> join_types(const ResolvedType& a, const ResolvedType& b, const ClassLookup& lookup);
std::optional<ResolvedType> meet_types(const ResolvedType& a, const ResolvedType& b, const ClassLookup& lookup);

// Whether `g` (and every class in its own base chain) is a sound target for
// a synthesized variance view (a later phase's own runtime adapter, not yet
// built by Phase 1 of the variance rework -- this function is exposed now so
// that phase can consume it with no further checker-side design work):
//   - `g` must actually be generic (declare at least one bracketed type
//     parameter) -- a non-generic class has nothing to vary.
//   - no class in the chain may declare an instance field -- an ordinary
//     field is both readable and assignable through the class's own static
//     type (exactly why validate_variance_soundness rejects it from
//     inference in the first place), which a thin view forwarding to a
//     differently-instantiated `__inner` could never honor soundly.
//   - no class in the chain may carry an opaque `@__cpp_include__` base --
//     a view has no hand-written C++ counterpart to be a subclass of.
//   - `g` itself must not be `@final` -- a view is a real subclass.
// Returns nullopt when eligible, or a human-readable reason when not.
std::optional<std::string> view_ineligibility_reason(const ClassInterface& g, const ClassLookup& lookup);

}  // namespace natpy::sema
