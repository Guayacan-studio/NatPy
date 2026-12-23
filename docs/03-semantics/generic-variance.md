# Generic variance (covariance / contravariance)

> Every PEP 695 generic class's own type-parameter variance is **inferred**
> from how its body actually uses it -- there is no variance-declaring syntax
> of any kind. `Iterable[T]`/`Iterator[T]`/`Sequence[T]`/`Mapping[K, V]` infer
> non-invariant; `list[T]`/`dict[K, V]`/every mutable, pre-existing generic
> class infers exactly what it always behaved as (invariant), so this is a
> strictly additive feature. Assignability between two differently-
> parameterized instantiations of the same generic class -- or between an
> override's return type and the base method's -- is licensed per type-
> parameter position according to its inferred variance, recursively at any
> nesting depth, and realized at the C++ level through a real, runtime "view"
> object -- never a silent unchecked cast and never a runtime copy.
>
> The view is **fully, automatically synthesized**: `emit_header.cpp`'s
> `emit_variance_view` walks a class's own full virtual base-chain MRO and
> generates a companion `G__variance_view<F0,...,T0,...>` class template right
> next to every eligible generic class `G`, with no author code involved at
> all -- there is no hand-written adapter class and no naming convention to
> follow. `NatPy::rt::natpy_variance_convert<TTo>` (`runtime/include/natpy_rt/
> detail/variance.h`, §6) is the single recursive runtime dispatcher that
> realizes every sound element-level conversion a view's forwarding methods
> need: a reference-type upcast, a value boxed to `object` on demand, a
> nullable lift, a numeric promotion, a nested tuple/`Callable`/generic
> element, or wrapping a nested value in its own view. A view is also fully
> **transparent**: `is`, `isinstance` (with real narrowing), `cast`, `==`,
> `hash()`, `repr()`/`str()`, `type(x)`/`x.__class__` and dict-key lookup all
> see straight through it to the real object it wraps, via a `virtual object*
> __natpy_view_target__()` hook every reference object carries (default
> `return this`). A class can also be genuinely **contravariant** (`Sink[T]`,
> `io.Writer[T]`) or **mixed** -- one covariant and one contravariant type
> parameter at once (`Mapping[K, V]`, a user `Lookup[K, V]`, §9) -- inferred
> and view-synthesized by the identical mechanism, no separate feature. See
> `tests/cases/generic_variance_covariant.py`,
> `tests/cases/generic_variance_auto_views.py`,
> `tests/cases/generic_variance_transparency.py`,
> `tests/cases/generic_variance_yield_lambda.py`,
> `tests/cases/generic_variance_contravariant.py`,
> `tests/cases/generic_variance_mixed.py`,
> `tests/errors/err_generic_variance_invariant_mismatch.py`, and
> `tests/errors/err_generic_variance_value_type_narrow_target_rejected.py`.

## 1. The problem this fixes

Every NatPy generic class monomorphizes to one concrete C++ class template
per type argument (`generics.md` §2): `Iterable<Cat>` and `Iterable<Animal>`
are two unrelated C++ types, even when `Cat` derives `Animal`. With no
further mechanism, assigning one where the other was declared always falls
through to whatever the C++ backend makes of it -- usually a raw,
uninformative `no known conversion from Ref<...> to Ref<...>` compile error
(`known-gaps.md` #5), regardless of whether the two classes involved a type
that is actually safe to treat this way.

Real Python's own static checkers (mypy, pyright) don't reject this
uniformly either: `list[Cat]` is correctly **not** assignable to
`list[Animal]` (a `list[Animal]`-typed parameter could `.append()` an
unrelated `Animal` into what the caller still thinks is a `list[Cat]`), but
`Iterable[Cat]` **is** assignable to `Iterable[Animal]` -- an `Iterable` only
ever hands values *out*, so widening what a caller can do with what comes out
is always safe. NatPy's own `_Iterable`/`_Iterator`/`_Sequence`/`_Mapping`
interfaces need exactly this to get the same treatment, and any future
generic class -- stdlib or user-defined -- gets it automatically, with no
compiler change and no per-class authored code.

## 2. Inference, not declaration

NatPy deliberately has **no syntax for declaring variance**:

- A bracket-syntax marker (`class Iterable[+T]:`) cannot be parsed at all.
  NatPy parses PEP 695 type-parameter lists through the real, unmodified
  upstream CPython 3.14 grammar (`builder/cpython_ast_support.py` fetches it
  verbatim from python.org's release tarball at build time -- see
  `AGENTS.md`'s "CPython 3.14 AST dependency" section) -- a `+`/`-` prefix
  inside a `[...]` type-parameter list is not a production in that grammar.
  Confirmed directly: `ast.parse("class Foo[+T]:\n    pass\n")` on a real
  CPython 3.14 interpreter raises `SyntaxError: invalid syntax` before any
  NatPy code ever runs. Making it parse would mean forking and permanently
  maintaining a patched copy of CPython's own grammar/parser-generator
  output against a dependency this project deliberately keeps as a pristine,
  redownloaded-per-build upstream artifact -- a much larger, ongoing-
  maintenance architectural change, not something to bolt on for this
  feature.
- A naming convention (`T_co`/`T_contra`, matching pre-PEP-695 typeshed's
  `TypeVar("T_co", covariant=True)` spelling) would need no grammar change,
  but isn't how real mypy treats the *modern* PEP 695 syntax, and this
  project tracks real Python/mypy semantics wherever practical
  (`AGENTS.md`).

Real mypy's own behavior for a class using PEP 695 syntax is neither of the
above: it **infers** each type parameter's variance from how the class body
actually uses it. NatPy's compiler does the same thing, mechanically, as a
real compiler pass -- not a heuristic or a docs-only claim.

```python
class Iterable[T]:                    # ordinary PEP 695, no marker anywhere
    def __iter__(self) -> Iterator[T]: ...
```

`T` here appears only in a method's return type, nested one level inside
`Iterator[T]`. Once `Iterator`'s own `T` is independently inferred covariant
(by the same algorithm, applied to `Iterator`'s own body), the nesting
doesn't flip the sign, so `Iterable`'s `T` also comes out covariant. No
annotation, no marker, no special-cased name anywhere in the source.

## 3. The inference algorithm

Implemented in `src/sema/interface.cpp`'s `infer_module_type_param_variance`
(`interface.cpp:304`, calling `infer_one_type_param` at `:251` once per type
parameter), run once per module right after every class in it has a fully
resolved method/field list (`resolve_interface` calls it immediately after
the classes-resolution loop -- `resolve_type_params` itself runs too early,
mid-class-resolution, to see the owning class's own body yet). The actual
walk (every rule below) lives in the shared `src/sema/variance.h`/`.cpp`
module (`walk_type`), not in `interface.cpp` itself -- `checker.cpp`'s own
`validate_variance_soundness` (§5), its `maybe_mark_variance_conversion`
(§4), and S4's own `resolve_override_covariant_returns` (§8) all reuse the
identical walk and the identical `plan_conversion` recursive planner, so a
change to one of these rules automatically applies everywhere it matters.

For each type parameter `T` of a class `C`, every occurrence of `T` across
`C`'s own fields, base clauses and (non-constructor) methods contributes a
**position**:

| Occurrence | Contributed position |
|---|---|
| A method's return type (`def f(self) -> T`) | Covariant (an "output") |
| A method's parameter type (`def f(self, x: T)`) | Contravariant (an "input") |
| An ordinary instance field's declared type (`x: T`) | Invariant -- a field is both readable and assignable through the class's own static type |
| A base clause's own argument (`class Sub[T](Base[T]):`) | Covariant root, then multiplied by `Base`'s own already-inferred slot variance exactly like any other nested occurrence below -- this is what lets an inherited member's own use of `T` (a `Base.put(x: T)` that `Sub` never re-mentions at all) still force `Sub`'s own `T` to the correct variance |
| `__init__`/`__new__`'s own parameters | Not counted at all -- see §5 |

A union member can never be a type parameter (unions.md: rejected at the
point a union parameter would expand into overloads) -- a class's own type
parameter `T` never occurs as a union arm at all, so `walk_type` needs no
union-specific case; each of a union parameter's *expansions* is an
ordinary, non-union parameter type, checked like any other occurrence above.

A **nested** occurrence -- `T` appearing as a generic argument of some other
class `G` inside one of those positions, e.g. `-> Iterator[T]` or
`-> list[T]` -- multiplies the accumulated position by `G`'s own already-
inferred variance for that argument slot, exactly like multiplying signs
(`G`'s own type parameters are looked up through `lookup_class_or_builtin`,
the same "container/primitive builtins live under the real `builtins`
module" fallback every pass in this doc uses, so a nested `frozenset[T]`/
fixed `tuple[T, ...]` sees `frozenset`'s/`tuple`'s own real declared variance
rather than defaulting to invariant):

- `G`'s slot is **covariant** (e.g. `Iterator`'s own `T`): the position
  passes through unchanged. `-> Iterator[T]` in an (outer-covariant) return
  position stays covariant for `T`.
- `G`'s slot is **contravariant**: the position flips.
  `Callable[[T], R]`'s own parameter list is contravariant in each argument
  (mypy's own rule for function types), so `T` appearing there inside an
  (outer-covariant) return position becomes *contravariant* for `T`.
- `G`'s slot is **invariant** (e.g. `list`'s own `T`): the position collapses
  to invariant regardless of where it started. `-> list[T]` forces `T`
  invariant even though it's syntactically in a return position -- a `list`
  is mutable, so a value handed out through it could just as easily be
  mutated through the same reference the caller holds.
- `G`'s slot is still **unresolved** (`VarianceLattice::Bivariant`, mid-fixed-
  point -- see "Monotone fixed-point iteration" below) or, once fully
  resolved, is itself a **phantom** (`Variance::Bivariant`, no member of `G`
  ever observes that slot at all): the occurrence contributes **no evidence
  at all**, not a position multiplied through -- there is no sign to
  multiply by, unresolved or absent alike, so `T`'s own accumulator is left
  untouched by this occurrence rather than picking up a stand-in sign that
  could later turn out wrong.

A fixed `tuple[T0, ...]`/the homogeneous `_VarTuple[T]` treats every element
as covariant (read-only through indexing/iteration, `tuple.md`), and
`Callable[[Args...], Ret]` is a structural shape with no `ClassInterface` of
its own, so `walk_type` special-cases it directly rather than going through
the generic per-slot lookup.

A method that declares its own bracketed type parameter of the same name
(`def get[T](self) -> T:` inside a class that also has its own class-level
`T`) shadows the class's `T` entirely -- inference skips that method
altogether when computing the *class's* `T` (`interface.cpp`'s
`method_shadows`, checked by identity against the method's own
`ResolvedTypeParam` list, not by a name-string comparison alone that could
conflate two same-named-but-distinct parameters), since every occurrence
inside it refers to the method's own, distinct type parameter, never the
class's. `_Sequence[T]`'s own `index`/`count` are the stdlib's real instance
of this: both declare their own method-level `[U]` (`index[U](self, value: U,
...)`, `count[U](self, value: U)`), so their `value: U` parameter never
contributes to `_Sequence`'s own class-level `T` at all -- see §7 for why
this is what makes `_Sequence` infer covariant.

### 3.1 Only a genuinely virtual member's own occurrences count

More generally, **only a member that is a real C++ virtual-dispatch target
contributes any evidence at all** -- `src/sema/variance.h`'s
`is_virtual_for_variance` is the single shared predicate `interface.cpp`'s
`infer_one_type_param`, `checker.cpp`'s `validate_variance_soundness` (§5),
`variance.cpp`'s own `view_ineligibility_reason` and `emit_header.cpp`'s
`view_forwardable_method` (§6.2) all consult, so the four passes can never
drift out of sync on this question. It excludes:

- **A `@final` method** (`typing.final`, `ResolvedFunction::is_final`) --
  `check_final_inheritance` (`validate.cpp`) rejects any subclass override
  of it at check time, so its own vtable slot (still emitted `virtual` in
  C++ -- codegen makes no `is_final`-specific emission choice today) is
  never actually reached through a *different* override anywhere.
- **A method declaring its own bracketed type parameters** -- generics.md
  §2's own table: a member function template can never reach a C++ vtable
  slot in the first place, so it is unconditionally non-virtual regardless
  of which name (if any) it shares with a class type parameter. This
  generalizes the same-name-only `method_shadows` check above to *every*
  own-type-param method, not only one that happens to reuse a class type
  parameter's exact name.

**Why this is sound: the C#-contrast argument.** A C#-style variance
conversion is a plain reference conversion -- the object's own members still
run at their original, *source* instantiation, so C# has to apply variance
rules to every member to stay sound. A NatPy variance conversion is
different in kind: it builds a real view object, `G__variance_view<F...,
T...>`, that **derives `G<T...>`** -- the caller's own *target*
instantiation (§6) -- and holds a handle to the real `G<F...>` object. A
forwarded (genuinely virtual) member's *override* on the view is what
realizes the conversion, one call at a time; a member the view does *not*
forward is simply **inherited from `G<T...>` unchanged**, and runs at the
target instantiation on the view object itself, reaching the wrapped source
object only indirectly, through `self`'s other, *forwarded* (and therefore
already variance-checked) members. A `@final` method's or a member-template
method's own parameter/return types are therefore never reached through a
mismatched instantiation at all -- there is no second, differently-typed
override of them anywhere in the hierarchy to be unsound relative to -- so
neither excluding them from inference nor from view-forwarding ever loses
soundness. `_Mapping[K, V]`'s own `get` (§9) is the motivating, executable
case: a `@final def get(self, key: K, default_value: V | None = None) -> V |
None` has `default_value: V` in an ordinary input position, but since `get`
is never forwarded, that occurrence places no constraint on `V`'s inferred
variance at all, and a `Mapping[str, Animal]`-typed view over a real
`dict[str, Cat]` still resolves `.get(k, default)` correctly: it is
`_Mapping[str, Animal]::get`, inherited unchanged, calling back into the
view's own (forwarded, virtual) `__getitem__`/`__contains__` to reach the
wrapped `dict[str, Cat]`.

A class that is *not* itself view-eligible (§6.1 -- e.g. it declares an
instance field) is excluded from this rule's motivation but not from the
rule itself: such a class is invariant in every type parameter anyway
(via the field), so a final method's own occurrences there are harmless
either way, and applying one uniform predicate everywhere (rather than
special-casing "only when a view could exist") keeps inference, soundness
validation and view forwarding answering the identical question.

Every occurrence's contribution is combined via `variance_meet` (the meet of
a four-element lattice, `VarianceLattice::Bivariant` (top, "no evidence yet")
down to `Invariant` (bottom)): two occurrences agreeing leave the running
answer alone; two disagreeing (covariant vs. contravariant, or either vs.
invariant) collapse it to **invariant**; an occurrence with no evidence at
all (the unresolved-or-phantom case just above) is `variance_meet`'s own
identity and leaves the running answer exactly as it was. A type parameter
with zero occurrences anywhere stays at the seed and is *stored* as
`Variance::Bivariant` (§4's own real fourth resting state, `types.h`) rather
than folded into `Invariant` or `Covariant` -- an unconstrained ("phantom")
parameter never silently becomes variant, but it is also never silently
made *invariant* either, since nothing ever actually needs it to be.

### Monotone fixed-point iteration (`_Iterable` <-> `_Iterator`, and every other mutual reference)

`_Iterable[T]`'s own inference needs `_Iterator`'s already-inferred variance
(the nested `-> Iterator[T]` slot), and `_Iterator[T]` references itself
(`-> Iterator[T]` inside `_Iterator` itself). This is resolved with a
**monotone** fixed-point iteration over every class in the module
(`infer_module_type_param_variance`'s own loop, `interface.cpp`): each type
parameter's *working* answer (`working[name]`, a `VarianceLattice` per
parameter) starts at the lattice's own top, `Bivariant` ("no evidence yet,
could still turn out either way"), and every pass folds that class's freshly
recomputed candidate into the working answer via `variance_meet` against the
*previous* pass's own value, rather than overwriting it outright -- so the
working answer only ever moves **down** the four-element lattice, pass over
pass, no matter what a not-yet-converged neighbor's own value happened to be
in any one particular pass. This is what makes the loop genuinely monotone
(guaranteed to reach a fixed point, with no possibility of oscillating back
and forth depending on which class happens to be visited in which order, the
failure mode an earlier, overwrite-based version of this algorithm had).

`walk_type`'s own nested lookups read a referenced class's per-slot variance
through `VarianceWorkingLookup` (`variance.h`) whenever that class is one
this same fixed point is still tracking -- `working`'s own current lattice
value directly, never a value written back into `ResolvedTypeParam::
variance` mid-loop (there is no intermediate "read-side proxy" any more): a
not-yet-resolved slot's true answer *is* `VarianceLattice::Bivariant`, and an
occurrence reached through it contributes no evidence at all rather than
picking up a stand-in sign (§3's own "still unresolved" bullet above) --
this is what makes the loop sound as well as monotone. An earlier design
read a not-yet-converged slot as `Covariant` (sign multiplication's own
identity element) instead: that avoided a self-referential covariant pair
like `_Iterable`/`_Iterator` prematurely collapsing to `Invariant`, but was
unsound in the *other* sign -- an occurrence genuinely reached
**contravariantly** through the same not-yet-resolved slot (e.g. a covariant
`Producer[T]` holding a `feed(self, s: Sink[T]) -> None` where `Sink[T]` is
itself contravariant but not yet resolved) would multiply out to the wrong
sign for that pass's candidate, and once folded into `working` via
`variance_meet` a later, correctly-signed pass could never recover it --
meeting two disagreeing non-top claims always collapses to `Invariant`, the
lattice's own absorbing bottom. Contributing no evidence at all, in either
direction, is what a genuinely unresolved slot's occurrence actually is.

The loop still carries a generous iteration cap
(`std::max<size_t>(64, total_params * 4 + 8)`, `interface.cpp`) as a safety
net against a pathological input, not because correctness depends on it:
monotone descent over a lattice of height 4 is guaranteed to terminate on
its own, in at most 4 passes total regardless of how many classes
participate in a cycle. The stdlib's own `_Iterable`/`_Iterator` mutual
recursion converges in exactly two passes in practice.

### Cross-module references

A nested reference to a class defined in a different, already-resolved
module is always looked up fully fixed (import dependency-graph wave
ordering guarantees this -- `pipeline.md` §1), never re-inferred, since that
module's own `infer_module_type_param_variance` pass already ran to
completion before this module's own imports resolve it.

## 4. Assignability

`checker.cpp`'s `maybe_mark_variance_conversion` (`checker.cpp:4600`, called
from `maybe_mark_box` -- the same funnel every return/assignment/annotated-
declaration/bound-argument slot already routes through, `checker.cpp:2908`)
detects a sound coercion: given a value whose type implements some generic
class `G` (directly, or transitively through its own base chain --
`find_base_instantiation` walks it, substituting each hop's formal type
parameters with the previous hop's concrete arguments, the same substitution
a C++ compiler performs implicitly when instantiating a derived template)
with concrete arguments differing from a target `G[...]`-shaped slot only
where `G`'s own inferred variance licenses it, the checker marks that value
for a view-wrapping conversion instead of leaving the mismatch to the C++
backend.

This is deliberately keyed off the **target's own declared class**, not the
value's concrete class: a `list[Cat]` value flowing into an
`Iterable[Animal]`-declared slot reaches `_Iterable[Cat]` only through
`list`'s own indirect `_Sequence`/`_Reversible`/`_Collection` ancestry, and
`list` itself stays exactly as invariant as always -- only `_Iterable`'s own
inferred variance (looked up on `_Iterable`, never on `list`) licenses the
coercion. This is exactly a real game's own motivating case for this feature
(`ItemGenerator.data`, `panel.py`): a `list[TD]` value returned where
`Iterable[object]` is declared.

The soundness question itself -- "is `from` assignable to `to`" -- is
answered by `src/sema/variance.h`'s `plan_conversion`, the single, shared,
recursive assignability/coercion planner every pass in this document uses
(inference's own `walk_type` reuses its helpers, `resolve_override_
covariant_returns` (§8) calls it directly, `validate_variance_soundness`
(§5) is built on the same `walk_type`). `plan_conversion` returns an
`optional<ConversionPlan>`: `nullopt` when no sound conversion exists, or a
plan whose `needs_runtime_work` flag says whether any C++-level conversion
has to be emitted at all (false only for an exact identity or a plain
top-level reference upcast with every generic argument already identical --
every other sound shape sets it true). It handles, recursively and at
unbounded nesting depth:

- **Identity.**
- **A reference-type upcast**, including the implicit universal `object`
  base every reference class has even when its own `ClassInterface::bases`
  never names it explicitly (an ordinary class with no explicit Python base
  records no base at all -- `object` is virtual/implicit,
  `classes-inheritance.md`) -- widening all the way to bare `object` is
  licensed the same way as widening to any real intermediate base.
- **A nullable lift** (`T -> T | None`): the reverse -- a nullable source
  into a non-nullable target -- is unconditionally rejected. Every other
  case first strips nullability and compares the two underlying classes,
  since nullability never changes which class-identity relation applies.
- **Value-type erasure to `object`** (only at the unqualified,
  non-nullable `object` target, never to any other reference class -- a
  value type has no subtype relation to any reference class at all, since
  there is no `ClassInterface` base chain to walk for `int`/`float`/`bool`/
  a `@value_type` dataclass). `checker.cpp`'s
  `value_type_narrowed_to_non_object_reference` detects the unsound
  narrower-target shape directly and rejects it with its own diagnostic
  rather than letting it fall through to the C++ backend's own
  compiler-specific `static_cast` failure text; see `tests/errors/
  err_generic_variance_value_type_narrow_target_rejected.py`.
- **Numeric promotion** (`bool -> int -> float`, mirroring mypy's own
  promotion rules, never the reverse).
- **A fixed tuple**, element by element (each element recursed
  independently, covariant).
- **The homogeneous `_VarTuple[T]`** (`tuple[T, ...]`), its one element type
  recursed covariant.
- **`Callable`**: every parameter recurses contravariant (the target's own
  parameter type must accept the source's), the return recurses covariant.
- **A generic `G[...]`**: `find_base_instantiation` locates `from`'s own
  instantiation of `G`, then for every argument slot that differs from
  `to`'s, recurses according to that slot's own declared variance --
  covariant recurses `from -> to`, contravariant recurses `to -> from`, an
  invariant slot has no recursive call at all (an unequal invariant slot is
  an immediate `nullopt`), and a **Bivariant** slot (a phantom no member of
  `G` observes, §3) licenses the differing pair unconditionally, with no
  recursive call and no runtime work for that slot at all -- since nothing
  ever reads a value through it, no pair of type arguments could ever be
  unsound there. **Any number of differing slots is sound, each
  independently** -- a two-slot `Pair[K, V]` differing in only its covariant
  `V` slot, or a class differing in several slots at once, licenses exactly
  as soundly as a single-slot difference does.

`plan_conversion` also has a `ResolvedType`-level entry point, which simply
delegates to the `TypeId`-level planner above -- a union is never a real
runtime type to convert into (unions.md), so there is nothing extra for it
to consult.

### 4.0 `join_types`/`meet_types`: reconciling two independently-typed values

`plan_conversion` answers "is `from` assignable to `to`" for one
already-known source and target. A different question -- "what is the
*narrowest common type* (or *widest common type*) of two values neither of
which is the other's declared target" -- comes up wherever two independently
typed expressions must be reconciled into one static type: `==`/`or`/`and`
coercion and control-flow narrowing joins (`checker.cpp`'s
`common_class_ancestor`, now `join_types` itself, audit #3) and generic-
function type-argument inference's own per-occurrence fold (§10.1, audit
#4). `src/sema/variance.h`'s `join_types` (least upper bound) and
`meet_types` (greatest lower bound) share one recursive per-slot rule,
summarized here and fully specified in that header's own doc comment:

- Identical (nullability aside) -> itself.
- Both numeric primitives -> the promotion ladder `bool < int < float`:
  join picks the wider, meet the narrower.
- A `Callable[[Args...], Ret]` pair of equal arity -> combined parameter-wise
  and on the return: a parameter position is contravariant, so it takes the
  **opposite** operation from the one being computed (`join_types` combines
  two Callables' parameters via `meet_types`, and vice versa); the return
  position keeps the same operation as the enclosing call.
- A fixed tuple (equal arity) or a var-length tuple -> combined element-wise,
  every element covariant (same operation as the enclosing call).
- The same generic class `G[...]` on both sides -> combined per slot
  according to that slot's own declared variance: a covariant slot takes the
  enclosing call's own operation, a contravariant slot takes the opposite
  one (the same sign-flip `plan_conversion`'s own per-slot recursion uses),
  an invariant slot requires the two arguments to already be identical or
  the whole combination fails, and a Bivariant slot (a phantom no member
  observes) takes the enclosing call's own operation with no sign to flip,
  falling back on failure to `object` for `join_types` (always sound) or to
  failing the whole combination for `meet_types` (no safe wider fallback).
- A value type (a native scalar or a `@value_type` class) that isn't the
  same type on both sides -> `join_types` boxes to `object`; `meet_types` has
  no sound answer (`nullopt`).
- Two different reference classes -> `join_types` walks each side's own
  single-inheritance chain for their nearest common ancestor, falling back
  to the universal `object` base; `meet_types` returns whichever side is a
  subtype of the other, or `nullopt` when neither is.

Nullability: `join_types` is nullable if either side is; `meet_types` is
nullable only if both sides are. §10.1 (generic-function inference) and §9
(the `Lookup[K, V]` worked example) both build directly on these two
operators; so does §10.3's `isinstance` narrowing (`meet_types`), and
`==`/`or`/`and` (`join_types`, via `common_class_ancestor`).

### 4.1 What still needs its own class-eligibility check

A `plan_conversion`-licensed generic coercion additionally needs a real C++
view object to exist for the *target's* own class (§6) -- `plan_conversion`
itself only answers "is this type-level relationship sound", not "can
codegen realize it". `natpy::sema::view_ineligibility_reason` (§6) is the
separate, structural check for that; `maybe_mark_variance_conversion` calls
it only once a `plan_conversion` has already succeeded and a differing slot
genuinely needs runtime work, and reports its own diagnostic (naming the
exact structural reason) rather than emitting C++ that cannot compile.

### 4.2 An invariant slot's mismatch is rejected at check time too

A differing argument at an **invariant** slot (`known-gaps.md` #5 --
`evm__Box[T]` in `tests/errors/err_generic_variance_invariant_mismatch.py`,
whose `T` appears both as `put`'s parameter and `get`'s return, forcing
invariance per §3's table) is never sound at all: there is no variance rule
that could license it for any concrete substitution. `maybe_mark_variance_
conversion` reports this with its own diagnostic ("... is not assignable to
...: type parameter '...' is invariant") instead of leaving it to the C++
backend, whose own compiler-specific text for the resulting raw type
mismatch isn't portable across toolchains -- clang phrases it "no matching
function for call to ...", MSVC's `cl.exe` "cannot convert argument 1
from ...".

## 5. Compile-time soundness validation

`checker.cpp`'s `validate_variance_soundness` (`checker.cpp:4302`)
re-derives, independently of the inference pass, that a class's *declared*
(i.e. already-inferred) non-invariant variance is actually safe for every
real member signature. It is genuinely **position-aware**, via
`src/sema/variance.h`'s shared `walk_type` (the identical nested-position
multiplication the inference pass itself uses, not a blind "does this name
appear anywhere in the annotation" textual sweep): a member's own occurrence
of the type parameter is checked against its *resolved* position after
threading through any nesting (a referenced generic's own per-slot variance,
`Callable`'s own parameter-list flip, ...), not the position its enclosing
member merely looks like from the outside. This is what makes it a genuine
cross-check rather than a tautology: a member whose own textual position
looks like an input (say, a method parameter) but whose type parameter
occurrence resolves to a covariant position after nesting
(`each(f: Callable[[T], None])`, `T` declared covariant) is correctly left
alone, while one that looks fine on the surface but resolves to the wrong
sign is caught. Because variance is inferred from this same walk, this never
fires in ordinary operation on stdlib/generated code (inference already
forces invariant the moment its own walk sees a disqualifying position) --
it exists as a regression safety net, the same role a "does the inferred
answer actually hold" cross-check plays in mypy's own variance-inference
implementation, in case a future change to the inference pass or the codegen
it feeds ever falls out of sync with this validator.

`__init__`/`__new__` parameters are exempt from both the inference pass
(§3) and this validation, matching real mypy's own carve-out: a
constructor's parameters run before any covariant/contravariant "view" of
the not-yet-constructed instance could exist, so they can never be reached
through one.

## 6. The view adapter (codegen)

A checker-licensed coercion still needs a real C++ object: `Ref<
Iterable<Cat>>` has no implicit conversion to `Ref<Iterable<Animal>>` on its
own (they're unrelated template instantiations). `emit_header.cpp`'s
`emit_variance_view` (`emit_header.cpp:3339`) synthesizes one **entirely
automatically**, right after `G`'s own class definition, for every generic
class `src/sema/variance.h`'s `view_ineligibility_reason` accepts -- no
hand-written adapter class, no naming convention, no per-class compiler
registry entry. This is the C#-`IEnumerable<out T>`-style mechanism: an
author declares an ordinary generic class or implements a variant interface,
and every sound covariant or contravariant conversion compiles with no
extra code anywhere.

### 6.1 Eligibility (`view_ineligibility_reason`)

A class `G` (and every class in its own base chain) is a sound view target
only when all of the following hold:

- `G` actually declares at least one bracketed type parameter (a non-generic
  class has nothing to vary).
- No class in the chain declares an instance field -- an ordinary field is
  both readable and assignable through the class's own static type (exactly
  why `validate_variance_soundness` rejects it from inference in the first
  place), which a thin view forwarding to a differently-instantiated
  `__inner` could never honor soundly.
- No class in the chain carries an opaque `@__cpp_include__` base -- a view
  has no hand-written C++ counterpart to be a subclass of.
- `G` itself is not `@final` -- a view is a real C++ subclass.
  The builtin containers are final ([collections.md §4a](../02-runtime-library/collections.md)), so
  none of them gets a view. Being invariant, they never need one.

An ineligible target gets a clear diagnostic naming the exact structural
reason (§4.1) instead of invalid emitted C++.

### 6.2 What gets synthesized

For an eligible `G` with type parameters `T0,...,Tn`, `emit_variance_view`
emits (right after `G`'s own emission, in the same header):

```cpp
template <typename __F0, ..., typename __Fn, typename __T0, ..., typename __Tn>
class G__variance_view final : public G<__T0, ..., __Tn> {
    NatPy::rt::Ref<G<__F0, ..., __Fn>> __inner;
public:
    explicit G__variance_view(NatPy::rt::Ref<G<__F0, ..., __Fn>> inner)
        : __inner(std::move(inner)) {}

    // one override per forwardable method in G's full base-chain MRO:
    R_T m(P_T... p) override {
        return NatPy::rt::natpy_variance_convert<R_T>(
            __inner->m(NatPy::rt::natpy_variance_convert<P_F>(p)...));
    }

    NatPy::rt::object* __natpy_view_target__() override { return __inner->__natpy_view_target__(); }
    // the view's own NatpyDynOps entries (runtime-type-info.md §3a), not overrides
    using natpy_own_dyn = G__variance_view;
    NatPy::rt::Ref<NatPy::rt::type> natpy_own_class() { return __inner->__class__(); }
    std::string natpy_own_repr_utf8() { return __inner->natpy_dynamic_repr_utf8(); }
    std::string natpy_own_str_utf8() { return __inner->natpy_dynamic_str_utf8(); }
    std::string natpy_own_format_utf8(std::string_view spec) { return __inner->natpy_dynamic_format_utf8(spec); }
    bool natpy_own_eq(NatPy::rt::object* other) {
        return __inner->natpy_dynamic_eq(other != nullptr ? other->__natpy_view_target__() : other);
    }
    size_t natpy_own_hash() { return __inner->natpy_dynamic_hash(); }
    bool natpy_own_truthy() { return __inner->natpy_dynamic_truthy(); }
    NatPy::rt::NatpyItems natpy_own_items(NatPy::rt::NatpyItemSink& sink) { return __inner->natpy_dynamic_items(sink); }
};

namespace NatPy { namespace rt {
template <typename __F0, ..., typename __Fn>
struct natpy_variance_traits<Module::G<__F0, ..., __Fn>> {
    static constexpr bool has_view = true;
    template <typename __T0, ..., typename __Tn>
    static Ref<Module::G<__T0, ..., __Tn>> wrap(const Ref<Module::G<__F0, ..., __Fn>>& inner) {
        return natpy_make_ref<Module::G__variance_view<__F0, ..., __Fn, __T0, ..., __Tn>>(inner);
    }
};
} }
```

The view derives `G<T0,...,Tn>` -- the caller's own **declared target**
instantiation -- and holds one non-owning `Ref<G<F0,...,Fn>>` handle to the
real object's **actual** instantiation. It uses a real C++ constructor, not
`natpy_make_init` (`emit_header.cpp`'s own comment: this is an internal, RT-shaped
class like `_Generator`, never a Python-authored one, so it skips the
two-phase-construction convention `classes-inheritance.md` §4a describes for
ordinary Python classes).

`collect_view_methods` (`emit_header.cpp:3295`, walking `collect_view_methods_
impl`) gathers `G`'s full virtual MRO: `base_ci`'s own methods first, then
its bases recursively, with each hop's formal type parameters substituted
into `G`'s own type-parameter space (the same substitution
`find_base_instantiation` performs) -- the first class level a name is found
at wins, so a subclass's own override (never an ancestor's now-shadowed
signature) is what the view forwards.

`view_forwardable_method` (`emit_header.cpp:3310`) excludes only
`__init__`/`__del__` (two-phase construction, not part of the Python-visible
virtual surface), `@staticmethod`/`@classmethod` methods (no `this` to
convert through), a method with its own bracketed type parameters (a member
function template can never reach a C++ vtable slot in the first place), and
any `**kwargs` parameter (its per-item conversion would need a dict-keyed
rebuild this compiler doesn't generate for a view). Everything else forwards:

- **A `@property` getter/setter/deleter** is an ordinary method here, no
  special-casing needed -- each is already renamed to its own unique
  `__natpy_get_<name>`/`__natpy_set_<name>`/`__natpy_del_<name>` C++
  identifier at the outline stage (`frontend/outline.cpp`), so forwarding it
  exactly like any other method is what makes `view.prop`/`view.prop = v`
  see straight through to `__inner`. A setter's parameter is an ordinary
  contravariant position and a getter's return an ordinary covariant one --
  inference (§3) already treats a property this way, so no separate rule is
  needed at the view layer either.
- **A keyword-only or `*args` method** forwards too: `emit_variance_view`
  rebuilds the F-side kwonly presence-bitmask struct (reusing
  `render_kwonly_struct_decl`) or var-tuple argument at the call site, exactly
  like an ordinary method call would.
- **A generator method** forwards through its own real, `Ref`-returning
  `_Iterator` adapter override (`generator_adapter_applicable`) -- the raw
  coroutine slot (`NatPy::rt::GeneratorImpl<T>`) has no view-adapter form of
  its own, but the adapter it hides behind is an ordinary virtual method the
  view forwards like any other.

`view_forwardable_method` is kept in lockstep with `variance.cpp`'s own
`view_ineligibility_reason` (§6.1), which runs the identical two residual-
unforwardable checks (`**kwargs`, a generator with no adapter) so a shape
this pass can't forward is never silently dropped from the view -- it makes
the whole class view-ineligible instead, with the offending member named in
the diagnostic (`tests/errors/err_variance_view_unforwardable.py`,
`err_variance_nested_view_ineligible.py`). `tests/cases/
generic_variance_mixed.py` §9-10 exercise a property getter/setter, a
keyword-only method, a `*args` method and a generator method all forwarding
through a synthesized view, on a class that would otherwise be abstract (its
`@property`/kwonly/`*args` bodies are all implemented concretely on the
generic base itself, calling abstract `_get`/`_set` helpers, so the class
stays view-eligible -- an instance field anywhere in the chain would not).

**Direction matters, and it falls out for free.** Each forwarded method's
own parameters convert **T-side -> F-side** (a caller holding the
`G<T...>`-typed view passes a T-shaped argument, which the real
`G<F...>`-shaped method underneath needs converted down to F -- a
contravariant-direction conversion) before the inner call, and the inner
call's own F-shaped result converts **F-side -> T-side** (a covariant-
direction conversion) before returning. Getting these two directions
swapped is exactly the soundness bug variance analysis exists to prevent.
This function needs no separate per-slot-variance branch to get it right:
each parameter/return position's own conversion direction is simply "the
type this exact position resolves to under the T-side substitution" vs.
"...under the F-side substitution", substituted directly from `G`'s own
`ResolvedTypeParam` list -- whichever one is `from` and which is `to` at
that position already encodes the slot's variance correctly, covariant or
contravariant alike.

### 6.3 The runtime dispatcher: `NatPy::rt::natpy_variance_convert`

`runtime/include/natpy_rt/detail/variance.h`'s `natpy_variance_convert<TTo>(value)`
is the recursive, `if constexpr`-branched dispatcher every conversion site
(a view's own forwarding methods, and the call-site conversion emitted for a
`Variance` conversion step, `emit_source.cpp`) calls into.
`TFrom`/`TTo` are concrete C++ types by the time any instantiation of it
compiles, so every branch resolves once, at that one instantiation's own
compile time -- there is no runtime type test anywhere in this file. It
never re-derives *whether* a conversion is sound (that is exclusively the
checker's job, §4); a shape the checker should never have licensed simply
fails a `static_assert` with a readable message, or -- for the one shape
that must never even be expressible, `NullableRef<T> -> Ref<T>` narrowing --
fails to compile with an ordinary "no matching constructor", since no
branch in this file ever reaches it.

Its cases, in the order they're tried:

1. **`TTo == TFrom`**: identity, a plain copy (a same-shape plan never
   reaches here from generated code -- the checker emits no conversion at
   all for it -- but a recursive call into an element/slot position can
   still land here, e.g. an untouched tuple element).
2. **`Ref<G<From...>> -> Ref<G<To...>>`, detected via `natpy_variance_traits<
   G<From...>>::wrap<To...>`**: constructs the synthesized `G__variance_view`
   directly. Probed through `variance_detail::view_conversion_trait`, which
   is unconditionally `false` for any `G` with no view specialization (the
   unspecialized primary `natpy_variance_traits` carries no `wrap`), so
   dispatch falls through to the remaining cases rather than hard-erroring
   on a missing specialization.
3. **`std::tuple<...> -> std::tuple<...>`**: element by element, each a
   recursive `natpy_variance_convert<>` call -- a nested tuple, a boxed element, or
   an upcast element are all just another call at that slot.
4. **`std::optional<V> -> NullableRef<object>`**: `nullopt` maps to `None`
   directly (never boxed); a present value is boxed **on demand**, never
   eagerly for a whole container.
5. **`Ref<Y> -> NullableRef<X>`** (a nullable lift, possibly combined with an
   upcast): routed through `Ref<X>` first (an upcast when `X != Y`, identity
   when `X == Y`) so the same recursive machinery realizes both at once;
   `NullableRef<T>`'s own converting constructor from `Ref<T>` performs the
   lift.
6. **`std::is_constructible_v<TTo, const TFrom&>`**: a plain reference
   upcast, already sound by ordinary C++ overload resolution once the
   checker restricted `TFrom`/`TTo` to a licensed pair.
7. **A plain value (a primitive, a `@value_type` struct, a fixed tuple)
   erased into `Ref<object>`/`NullableRef<object>`**: `natpy_box(value)`, on
   demand, exactly where this one value is produced -- never an eager,
   whole-collection copy (`value-vs-reference.md` §6).
8. Anything else: a `static_assert` failure naming this a compiler bug, not
   a source-level type error -- the checker should never have licensed a
   shape this dispatcher has no case for.

At the call site (`emit_source.cpp`), a value the checker gave a `Variance`
step ([conversion-ir.md §2](../04-compiler-internals/conversion-ir.md), holding
both the value's own matching base instantiation and the target type) is wrapped
in `NatPy::rt::natpy_variance_convert<CppTo>(expr)`, `CppTo = cpp_storage_type(to)`;
the pre-existing `maybe_upcast_arg` (the general derived-to-base
call-argument upcast helper, unrelated to variance) is told to skip a value
already carrying this step, so it doesn't derive its own, wrong,
un-widened upcast target and wrap the already-correct conversion in a
second, incompatible `static_cast`.

This is a real, thin, non-owning-of-the-underlying-data view: constructing
it is O(1), and every forwarded call pulls through it one virtual dispatch
at a time, never eagerly copying the container or its elements. Boxing a
value-typed element happens once per value, exactly where it's produced
(inside the forwarding method's own body), never eagerly for a whole
collection up front -- mirroring the CLR's own per-value-type-instantiation
boxing thunk for a covariant generic interface (`IEnumerable<out T>`).

### 6.4 Transparency

Every reference `object` carries a `virtual object* __natpy_view_target__()`
hook (`runtime/include/natpy_rt/object_{refcount,gc}.h`), defaulting to
`return this`; a `G__variance_view` overrides it to forward to `__inner->
__natpy_view_target__()` (chaining correctly through a view-of-a-view, §7).
This single hook is what makes a view observably indistinguishable from the
object it wraps, matching real Python (`q: Producer[Animal] = p` never
allocates a wrapper at all -- `q`/`p` are simply two static types for the
same one object):

- **`is`/`is not`** (`emit_source.cpp:7201`): both operands are compared via
  `NatPy::rt::natpy_view_target_or_null(...)` (`object.h`'s null-safe
  wrapper around the hook), so a view-typed handle and the original it wraps
  compare identical.
- **`isinstance`/isinstance-narrowing and `cast`** (`emit_source.cpp:9681`,
  `natpy_downcast_ref`/`natpy_downcast_nullable_ref` in `object_{refcount,gc}.h`):
  a view's own NTI TypeInfo (flagged `NATPY_TI_VIEW`) publishes nothing
  matchable, so every lookup on it misses and the miss path retries on
  `__natpy_view_target__()` ([runtime-type-info.md §4](../01-type-system/runtime-type-info.md)).
  The test therefore runs against the unwrapped target, not the view's own
  static base (which is narrower than the real dynamic type underneath), so
  `isinstance(items, ConcreteClass)` narrows correctly even when `items` is
  statically a view, and the resulting downcast handle owns the real object
  directly, never a second view wrapping it. A view never answers for its own
  class.
- **`==`, `hash()`, `repr()`, `str()`, `format()`, `type(x)`/`x.__class__`**:
  the view declares `using natpy_own_dyn = <view>;`, so its `NatpyDynOps` table
  ([runtime-type-info.md §3a](../01-type-system/runtime-type-info.md)) calls its
  own `natpy_own_eq`/`natpy_own_hash`/`natpy_own_repr_utf8`/`natpy_own_str_utf8`/
  `natpy_own_format_utf8`/`natpy_own_class` hooks, which all forward straight to
  `__inner`'s `object`-level dispatch (`natpy_dynamic_*`, `__class__()`).
  `natpy_own_eq`'s `other` operand is unwrapped too
  (`other != nullptr ? other->__natpy_view_target__() : other`), since the
  other side of `==` may itself be a view over the same underlying object.

Wrapping an already-wrapped value (a "view of a view") is accepted rather
than specially collapsed: each hop costs O(1), and the transparency chain
above (every hook forwards to `__inner`'s own target) makes the number of
hops unobservable from Python.

## 7. Scope: what's covered, what's deferred

**Covered:**

- Every generic class's own type-parameter variance is inferred purely from
  usage (§3) -- `_Iterable[T]`/`_Iterator[T]`/`_Sequence[T]` infer covariant;
  `_Mapping[K, V]` infers `K` invariant (a plain parameter in `__getitem__`,
  and produced by `keys`/`items`; `get`'s own `key: K`/`default_value: V`
  occurrences don't participate at all -- `get` is `@final`, §3.1) and `V`
  covariant (it only ever appears in a genuinely-virtual return position:
  `__getitem__`'s own return, `items`'s `tuple[K, V]`, `values`'s `V`);
  `list`/`dict`/`set`/`frozenset`/every other pre-existing, genuinely
  mutable generic class infers exactly its historical (invariant) behavior.
  `_Sequence[T]` infers covariant because its own `index`/`count` take their
  search value through a method-level type parameter `U`, not the class's
  own `T` (§3's shadowing rule) -- `T` is therefore output-only across
  `_Sequence`'s entire surface.
- **The view is synthesized automatically for every eligible class** (§6),
  with no hand-written adapter and no naming convention -- `_Mapping`,
  `_Collection`, `_Reversible`, and any user-defined generic class get a
  view for free the moment inference lands on a non-invariant parameter and
  `view_ineligibility_reason` finds nothing disqualifying (no instance
  field anywhere in the base chain, no opaque `@__cpp_include__` base, not
  `@final`, actually generic). `tests/cases/generic_variance_auto_views.py`
  exercises a user-defined `Producer[T]` with no view class written
  anywhere, a two-slot `Pair[K, V]`, nested `Iterable[Iterable[Cat]]`, a
  genuinely contravariant `Sink[T]`, value-type erasure through a
  synthesized (not hand-written) view, and a view of a view -- and proves
  the stdlib's own `Iterable`/`Iterator` still coerce with no hand-written
  adapter behind them at all.
- **Any number of differing, variance-licensed type-argument slots per
  coercion, at any nesting depth** (`plan_conversion`, §4) -- a two-slot
  `Pair[K, V]` differing only in its covariant `V`, or a `list[list[Cat]] ->
  Iterable[Iterable[Animal]]` nested shape, are both sound and both realized
  through the same recursive `natpy_variance_convert` machinery (§6.3). This
  includes numeric promotion, fixed-tuple and `Callable` element
  conversion, and a nullable lift, each nested inside a differing slot.
- **A genuinely contravariant slot converts in the correct, opposite
  direction** from a covariant one (§6.2) -- a `Sink[Animal]` value is
  assignable to a `Sink[Cat]`-declared slot, and the synthesized view's
  forwarding method converts its own parameter `Cat -> Animal` (not
  `Animal -> Cat`, the covariant-shaped direction) before the inner call.
- **A nullable source into a non-nullable target is rejected**, and a
  nullable source into a nullable target lifts correctly (§4) -- `Iterable
  [Cat | None]` is not assignable to `Iterable[Animal]`, even though `Cat`
  derives `Animal` and `Iterable`'s own `T` is covariant, since the target
  promises every element is non-null and nothing re-checks that per
  element.
- **A mismatch at a genuinely invariant slot -- including one nested inside
  an otherwise-sound outer shape -- is rejected at check time**, both for a
  class's own top-level type argument (§4.2) and for a nested one
  (`Iterable[Box[Cat]]` is not assignable to `Iterable[Box[Animal]]` when
  `Box[T]` itself infers invariant, even though `Iterable` is covariant).
- **Full transparency** (§6.4) -- `is`, `isinstance` with real narrowing,
  `cast`, `==`, `hash`, `repr`, `str`, `type()`/`__class__`, and dict-key
  lookup through a view all behave identically to the same operations on the
  unwrapped object.
- **`yield` values and a lambda's implicit-return body** are routed through
  the same `maybe_mark_box`/`maybe_mark_variance_conversion` funnel a `def`'s
  `return` statement already uses (`checker.cpp:3665` for `yield`,
  `pending_lambda_return_type_`/`type_of_lambda` for a lambda) -- a
  generator declared to yield a wider type than its body actually produces,
  or a lambda flowing into a `Callable[[...], R]`-typed slot where `R` is a
  sound covariant widening of the lambda's own body type, both compile and
  convert correctly with no special-casing beyond reusing the existing
  funnel. See `tests/cases/generic_variance_yield_lambda.py`.
- **Container-literal and comprehension elements** are retargeted to the
  target's own element type directly (`retarget_container_literal`/
  `retarget_comprehension_elt_bare_constructor_call`, run right before
  `maybe_mark_variance_conversion` at every one of its call sites) rather
  than wrapped in a view -- strictly better than a wrapper for a brand-new
  literal/comprehension with no other aliases a callee could corrupt
  (`known-gaps.md` #5's own note): no indirection at all, and no risk of the
  two mechanisms disagreeing. The element-fit rule is the single `display_mismatch` predicate
  shared with `@overload` selection (collections.md §10), for lists, sets and dicts alike
  (keys and values independently).
- **The same retargeting flows through conditionals.** A literal, comprehension or
  argument-less `list()`/`set()`/`dict()` written as one branch of `a if c else b`, or one
  operand of an `x or y` chain, is retargeted to the use-site type
  (`retarget_conditional_branches`, recursive through nested and parenthesized ternaries and
  through literal/comprehension elements), and the conditional's own type is then re-derived
  from its branches. `xs: list[Base] = [Left()] if flag else []` and
  `d: dict[str, object] = {"a": 1} if a else ({"k": 2} if b else {})` therefore need no
  `cast`. Every remaining (non-fresh) branch is still its own conversion into the target,
  so `[Left()] if flag else other_list_of_left` is rejected as invariant. Without a target
  the branches still join as before. Parameter defaults, dataclass-field defaults and
  `default_factory` lambda bodies are typed against their own slot like a `return` value
  (`check_default_value`), so they retarget the same way (functions-and-calls.md §2).
  `tests/cases/ternary_literal_target_typing.py`, `tests/cases/default_value_target_typing.py`,
  `tests/errors/err_ternary_literal_branch_other_branch_invariant.py`.
- **Value-type erasure to `object` at a covariant slot** (§4) -- a value
  type (a native scalar or a `@value_type` class) implementing `G[int]`
  (say) is assignable to a `G[object]`-declared slot for any covariant `G`,
  boxed on demand at the one point the view actually produces the value,
  never as an eager, whole-collection copy. This closes a real game's actual
  blocking case: `panel.py`'s `ItemGenerator[TW, TD].data` property
  returning `list[TD]` (`TD` bound to a plain `int` at some call sites)
  where `Iterable[object]` is declared no longer needs a manual per-element
  copy loop.
- **Identity-preserving pass-through for a no-op coercion.** When the
  value's own concrete instantiation already exactly matches the target's,
  `plan_conversion`'s early match returns `needs_runtime_work = false` and
  no view is constructed at all -- the original reference flows through
  unchanged, so `is`/`isinstance` against that exact instantiation stay
  intact.
- **Covariant *method-override* return types** (§8), including numeric
  promotion, nesting and value-type erasure inside the one differing slot
  the override pass still licenses (see §8's own note on its remaining
  single-slot restriction).
- **Structural `Iterable[T]` conformance is genuinely accepted, not merely
  rejected with a diagnostic.** Real CPython/mypy accept a class defining a
  bare `__iter__` (no nominal `Iterable[T]` base at all) wherever
  `Iterable[T]` is declared -- `Iterable` is one of the ABCs CPython itself
  recognizes structurally (`collections.abc.Iterable.__subclasshook__`).
  `interface.cpp`'s `synthesize_structural_iterable_bases`
  (`interface.cpp:574`, run at S4 before variance inference) turns a
  class's own structural `__iter__() -> Iterator[T]` into a real, nominal
  `_Iterable[T]` base -- ordinary C++ interface inheritance, not a
  wrapper/view, so every existing nominal-relationship check
  (`find_base_instantiation`, §8's override-return widening, `isinstance`)
  "just works" against it with no further special-casing anywhere else in
  the compiler. Deliberately narrower than a fully general structural-
  adapter mechanism: it only recognizes the one well-known,
  single-abstract-method shape (`_Iterable[T]`'s entire surface is
  `__iter__`), not an arbitrary user-defined Protocol -- `_Iterator[T]`
  (whose extra `__next__`/`__value__` split has no direct CPython-structural
  equivalent) and any `__iter__` that doesn't resolve to exactly the
  `Iterator[T]` shape are unaffected and still get a check-time diagnostic
  (`maybe_mark_variance_conversion`'s own
  `structural_iterable_conformance_violation` fallback) instead of falling
  through to codegen's raw, uninformative `static_cast` failure. See
  `tests/cases/iterable_structural_conformance.py` and
  `tests/errors/err_iterable_structural_conformance_wrong_shape.py`.

**Deliberately deferred, not implemented:**

- **A nested-interface return shape genuinely mixing more than one
  independently-differing slot per single override-return-widening
  decision.** `resolve_override_covariant_returns` (§8) still stops at the
  first differing slot it finds and requires it to be the *only* one --
  unlike `maybe_mark_variance_conversion`'s own general
  `plan_conversion`-based licensing (§4), which has no such restriction for
  an ordinary expression flowing into a typed slot. A two-slot override
  return (e.g. `Pair[Node, Node]` overriding a base's `Pair[Base, Base]`,
  differing in both `K` and `V` at once) still needs the whole return
  narrowed manually or falls back to the raw C++ compile error this feature
  otherwise eliminates. This is `interface.cpp`'s own choice to keep naming
  the exact offending type parameter in its diagnostic and to keep parity
  with its own established single-slot capability, not a limitation of
  `plan_conversion` itself.
- **Use-site variance** (a call-site `Iterable[+T]`-shaped spelling, as
  opposed to this feature's whole-class declaration-site inference). Not
  part of PEP 695 and not needed by any known consumer.

## 8. Covariant method-override return types

§4's assignability licensing applies to one *expression* flowing into one
typed slot (a return statement, an assignment, a bound call argument). A
method **override** with a differently-parameterized but variance-sound
return type is a different shape entirely: it is not one value flowing
anywhere, it is two C++ virtual method declarations (the base's and the
override's) that both have to compile as one coherent vtable slot.

```python
class Parent:
    def items(self) -> Iterable[Base]: ...

class Child(Parent):
    def items(self) -> Iterable[Node]:  # ordinary, mypy-clean covariant override
        ...
```

C++ has no covariant-return support for two unrelated template
instantiations (`_Iterable<Node>` doesn't derive from `_Iterable<Base>` at
the C++ level, even though generic-variance.md's own inference says
`Iterable[Node]` is a sound narrowing of `Iterable[Base]`), so emitting each
override's own literal declared return type produces:

```
error: virtual function 'items' has a different return type ('Ref<_Iterable<Ref<Node>>>')
than the function it overrides (which has return type 'Ref<_Iterable<Ref<Base>>>')
```

`interface.cpp`'s `resolve_override_covariant_returns`
(`interface.cpp:616`) runs once per module, immediately after variance
inference (§3), for exactly this shape: for every method that genuinely
overrides a base method (same name, byte-identical parameter types once the
base's own type parameters are substituted -- see that function's own
comment on why parameter types can never vary across an override) with a
*different* return type, it walks the differing type-argument slots between
the override's return and the base's (substituted) return and re-applies
§4's own `plan_conversion` to each: covariant recurses
`plan_conversion(matching_arg, want_arg)`, contravariant the reverse. When
exactly one slot differs and that recursion succeeds, the override's own
`ResolvedFunction::return_type` is overwritten in place with the base's
(substituted) return type -- for every purpose this compiler has for it:
virtual signature emission (S6a), call-site typing, and the override's own
body's return-statement checking (S5). This one change is enough on its own:

- `emit_header.cpp` renders an identical C++ virtual signature at every
  level, since both `ResolvedFunction::return_type`s are now literally the
  same `TypeId` -- no codegen changes needed.
- Checking the override's own body seeds `return_type_stack_` from this same
  (now-widened) `return_type`, so the pre-existing `maybe_mark_variance_
  conversion` (§4) -- run at every `return` statement through the ordinary
  funnel, with no new call site of its own -- automatically wraps the return
  expression's real value (still `Iterable[Node]`, from `self.__items()`)
  into the matching synthesized view on the way out.

When the difference is *not* variance-licensed (an invariant slot, or the
wrong direction for a contravariant one), or when *more than one* slot
differs, this pass reports a diagnostic naming the offending type parameter
and its class -- the same "reject at check time with a clear diagnostic"
policy §4.2 already applies to a single expression, now applied at the
whole-signature granularity (`tests/errors/
err_override_covariant_return_invariant_mismatch.py`). The "only one
differing slot" restriction here is `interface.cpp`'s own choice (§7's
deferred-scope note), not something `plan_conversion` itself imposes --
`plan_conversion`'s own generic-`G` case licenses any number of differing
slots independently; this pass simply still finds and licenses slots one at
a time, rather than delegating the whole return-type comparison to a single
top-level `plan_conversion` call, so it can keep naming the exact offending
type parameter in its diagnostic.

This must run in S4 (`interface.cpp`), not S5 (`checker.cpp`, where §4's own
expression-level licensing lives): S6a's header emission reads S4's
`ResolvedInterface` directly and never waits on S5's own output
(`04-compiler-internals/pipeline.md`'s stage diagram), so the return-type
decision has to be finalized before `resolve_interface` returns.
`interface.cpp`'s own `ClassLookup` (S4's own class table, not yet a real
`ResolvedInterface`) and `checker.cpp`'s (S5's `Checker` instance) each
still supply their own lookup closure to `plan_conversion`, since S4 cannot
depend on S5's `Checker` class.

**Trade-off versus real mypy:** this makes the override's return type
`Iterable[Base]` for *every* purpose, including a call through a
statically-known-`Child` reference (`Child().items()` types as
`Iterable[Base]` here, where real mypy would report the narrower
`Iterable[Node]`). Preserving the narrower static type at a
provably-non-virtual call site would need two C++ methods under two names
(the override's own true implementation, plus a virtual adapter under the
base's exact signature -- the same shape `emit_header.cpp`'s
`emit_generator_adapter` already uses for a generator overriding
`Iterator[T]`) and a checker-side static devirtualization rule deciding
which name a given call site should reach. That is real, substantially
larger design and codegen work with no concrete consumer needing the
precision back yet, so it is not implemented -- accepted as a documented,
conservative simplification rather than the larger redesign. See
`tests/cases/override_covariant_return.py`.

### 8a. Override parameter widening

A parameter is the mirror-image position: a method override may soundly
*widen* a parameter's declared type, never narrow it.

```python
class Parent:
    def accept(self, x: Cat) -> str: ...

class Child(Parent):
    def accept(self, x: Animal) -> str:  # ordinary, mypy-clean widening override
        ...
```

This is sound because a caller reaching `Child.accept` through the base's
own (narrower) `Parent`-typed contract can only ever pass a `Cat` -- which
the wider override handles too. A caller who statically knows the receiver
is `Child` may pass anything assignable to `Animal`, exactly as mypy allows.
The reverse (an override parameter *narrower* than the base's) is unsound --
a caller holding the `Parent`-typed reference could pass some other
`Animal`, which the narrower override's own body was never checked
against -- and is rejected with a diagnostic naming the offending parameter
(`interface.cpp`'s `resolve_override_param_widening`,
`tests/errors/err_override_param_narrowed.py`).

Unlike §8's covariant-return widening, this is **not** resolved by
overwriting the override's own declared parameter type in place. A
parameter, unlike a return value, is read by the override's own body and is
also the target of a statically-known-derived call site's own argument
(`child.accept(some_animal)`, `child` typed exactly `Child`) that mypy
itself types against the override's own *wider* declared signature --
overwriting `ResolvedParam::type` to the base's narrower type, the return
pass's own trick, would make both of those wrongly reject an `Animal`
argument. So `ResolvedParam::type` is left alone (the override's own true
declared type, driving S5 body-checking and every ordinary call-site lookup
unchanged), and the base's narrower substituted type is recorded on a new,
purely-S6a-facing field, `ResolvedParam::override_vtable_type` (`.ntpi`
format 18), set only at a widened slot.

Codegen (`emit_header.cpp`) then renders **two** C++ methods under the
override's own name, exactly like `emit_generator_adapter`'s existing
generator-adapter shape (a small, fully inline forwarding wrapper, needing
no out-of-line `.cpp` definition even for a non-template class):

- The **primary** declaration: `m`'s own signature exactly as declared (its
  own wider parameter types, unmodified) -- an ordinary sibling overload,
  not a C++ override at all (its signature doesn't match the base's vtable
  slot), holding the actual translated Python body. It is still declared
  `virtual`, so a still-deeper override (a grandchild widening even
  further) can genuinely C++-override *this* slot in turn, rather than
  needing to match all the way back to whichever ancestor first declared
  the name.
- The **forwarder**, `emit_override_param_widening_forwarder`: the base's
  exact (substituted) parameter types wherever `override_vtable_type` is
  set, `m`'s own declared type at every other slot, marked `override`, whose
  one-line body converts each widened argument via
  `NatPy::rt::natpy_variance_convert` and forwards into the primary declaration by
  an ordinary unqualified call -- resolved by plain C++ overload resolution
  between the two same-named sibling declarations (always an exact match on
  one side or the other, never ambiguous).

A direct call through a statically-known-`Child` reference
(`child.accept(some_animal)`) resolves, via ordinary NatPy method lookup, to
`Child`'s own `ResolvedFunction` (still typed at its own wide declared
parameters) and so binds to the **primary** declaration directly -- real
mypy-matching precision, unlike §8's own covariant-return trade-off, and
with no static-devirtualization machinery needed: S5's call-site typing
never has to choose between two C++ names, since the checker only ever sees
one NatPy-level method per (class, name) to begin with. A call through a
`Parent`-typed reference resolves to `Parent`'s own (narrower) signature and
reaches the override via ordinary virtual dispatch into the **forwarder**,
which converts and forwards into the primary declaration.

**Scope limits:**

- Only a plain positional parameter (`PositionalOnly`/`PositionalOrKeyword`)
  participates. A keyword-only/`*args`/`**kwargs` parameter changes the
  emitted C++ signature shape in a way the forwarder doesn't reproduce, so a
  method with any such parameter among its widened slots is left to the
  pre-existing byte-identical-only matching (no regression: such a method
  was never recognized as a widened override before this feature existed
  either -- it simply keeps hiding the base method, the original bug this
  feature otherwise fixes).
- A chain of three or more levels, each widening the *same* parameter
  further (`Parent` -> `Child` (widens to `Animal`) -> `Grandchild` (widens
  to `object`)), works correctly for virtual dispatch at every level (each
  widening step introduces its own new, independently overridable virtual
  slot, and `Child`'s own forwarder implementing `Parent`'s contract is
  inherited into `Grandchild` unchanged) but is subject to one ordinary C++
  name-hiding caveat: `Grandchild`'s own declarations of the name hide
  `Child`'s from unqualified lookup *at the `Grandchild` level specifically*
  (a `using Child::accept;` would restore it) -- so
  `grandchild_ref.accept(some_cat)`, with `grandchild_ref` typed exactly
  `Grandchild` and `some_cat` narrower than `Grandchild`'s own widened
  parameter type, does not resolve at that call site today. Every test this
  feature ships with is a two-level hierarchy, where no hiding is possible.

See `tests/cases/generic_variance_contravariant.py` sections 7-9.

## 9. Mixed-variance contracts

Everything above covers a class that is purely covariant (`Iterable[T]`) or
purely contravariant (`Sink[T]`, §6.2's own example). A class with *two*
type parameters used in opposite positions is inferred **mixed** -- one
covariant slot and one contravariant slot on the same class, at the same
time -- with no extra mechanism: §3's algorithm already computes each type
parameter's variance independently, and §4's `plan_conversion`/§6's view
synthesis already handle any number of differing slots per coercion, each
according to its own inferred sign.

```python
class Lookup[K, V]:
    @abstractmethod
    def __getitem__(self, key: K) -> V: ...
    @abstractmethod
    def get(self, key: K) -> V | None: ...
    @abstractmethod
    def __contains__(self, key: K) -> bool: ...
```

`K` appears only as a parameter across all three methods (never a return) --
purely an input, so `K` infers **contravariant**. `V` appears only as a
return (`__getitem__`'s `V`, `get`'s `V | None`) -- purely an output, so `V`
infers **covariant**. The result is a genuine `in K, out V` contract, mypy's
own PEP 695 inference would reach the identical answer for this shape, and
it is exactly C#'s own hand-declared `interface IComparer<in K>`/
`IEnumerable<out V>` shape, fused onto one class -- except NatPy never
*declares* it (§2): it falls out of the method bodies alone.

A conversion licensing both slots **at once**, in opposite directions, is
ordinary `plan_conversion` recursion (§4's generic-`G` case) -- no special
casing for "two slots, two different signs" is needed, since each slot's own
recursive call already carries its own direction:

```python
class AnimalToCat(Lookup[Animal, Cat]):
    def __getitem__(self, key: Animal) -> Cat: ...
    def get(self, key: Animal) -> Cat | None: ...
    def __contains__(self, key: Animal) -> bool: ...

def use(lk: Lookup[Cat, Animal]) -> None:
    animal = lk[Cat()]   # sound: K contravariant (Animal -> Cat), V covariant (Cat -> Animal)
```

`Lookup[Animal, Cat]` converts to a `Lookup[Cat, Animal]`-declared slot: `K`
widens `Animal -> Cat` (the contravariant direction, exactly like `Sink[T]`
alone) while `V` widens `Cat -> Animal` (the covariant direction, exactly
like `Iterable[T]` alone) **in the same instantiation, in the same view**.
`emit_variance_view` (§6.2) emits one `Lookup__variance_view<__F0, __F1,
__T0, __T1>` whose single synthesized `get`/`__getitem__`/`__contains__`
overrides each independently convert their own parameter contravariantly and
their own return covariantly -- there is no per-class "is this class mixed"
branch anywhere in codegen either, because §6.2's own direction rule
(`"the type this exact position resolves to under the T-side substitution"
vs. "...under the F-side substitution"`) already reads the correct sign
per position, uniformly. See `tests/cases/generic_variance_mixed.py` §1
(`gvm__Lookup`) for the executable version of this example, and §9
(`gvm__Box[T, U]`, a property getter/setter pair split across two
independent type parameters -- T read-only, U write-only) for the same
shape reached through a `@property` instead of an ordinary method.

**Why `Mapping[K, V]` stays invariant in K even though `V` is covariant.**
`_Mapping[K, V]` (§7) is *not* `Lookup[K, V]`'s shape: on top of
`__getitem__`/`get`/`__contains__`, it also declares `keys(self) ->
Iterator[K]` and `items(self) -> Iterator[tuple[K, V]]` -- both *produce* K,
not just consume it. An occurrence in an output position contributes
Covariant evidence (§3's table); an occurrence in an input position
contributes Contravariant; §3's `variance_meet` folds disagreeing evidence
to **Invariant**, so K's mixed input/output usage across `_Mapping`'s own
surface lands there, not at Bivariant or either single sign. This is the
same shape, and the same answer, real C#'s own `IReadOnlyDictionary<TKey,
TValue>` reaches: it is declared `<TKey, out TValue>` (`TKey` carries no
`in`/`out` marker at all -- C#'s own spelling for invariant), for the
identical reason -- `Keys`/`this[TKey]` both use `TKey`, one to produce it,
one to consume it. `_Mapping.get`'s own real, two-argument shape
(`runtime/python/natpy_stdlib/builtins.py`) is `@final` specifically so its
`default_value: V` input occurrence never joins V's inferred-variance
evidence at all (§3.1); see this section's own stdlib note below for the
full shape and why marking it `@final` is what makes this sound.

**Shaping a class to get a `in K, out V` contract is inference-only, by
design (§2) -- there is no declaration syntax that would make one type
parameter's variance different from what its own body's usage implies.** The
only lever an author has is *which members the class declares, and how each
one uses each type parameter* -- exactly `Lookup[K, V]` vs. `Mapping[K, V]`
above: drop the K-producing members (`keys`/`items`) and K goes from
invariant to contravariant; add them back and it returns to invariant. There
is no way to keep `keys()`/`items()` on the class and still have K infer
anything other than invariant, because the underlying soundness question
(`known-gaps.md` #5) doesn't change: a caller holding a `Mapping[Animal,
V]`-typed view over a real `dict[Cat, V]` could call `.keys()` and get back
something the view's own declared element type (`Animal`) permits treating
as *any* Animal, when the real storage only ever produced Cats -- unsound in
one direction -- while a caller holding a `Mapping[Cat, V]`-typed view over
a real `dict[Animal, V]` could call `__getitem__`/`__contains__`/`get` with
a Cat key that the real, wider-keyed storage never actually indexes on --
unsound in the other. Both directions are live at once, which is exactly
what "invariant" means.

**Stdlib note: `_Mapping.get`'s real, `@final`, two-argument shape.** Real
typeshed's own `Mapping.get` is two `@overload` stubs sharing one
type-erased implementation, using a *second*, independent type variable for
the default (`get(self, key: _KT) -> _VT | None` and `get[_T](self, key:
_KT, default: _VT | _T) -> _VT | _T`). NatPy cannot reproduce that exact
shape: `functions-and-calls.md` §11 disallows `@overload` on any method with
its own bracketed type parameters at all ("the overload would only be
chosen per C++ instantiation, so the generic body has no single result type
to check against"), and separately, a method's own type parameter can never
be virtual in C++ (generics.md §2's own table) -- so a `get[D](self, key: K,
default: D) -> V | D` could never be *this* class's polymorphically-
dispatched member in the first place; a member function template has no
fixed vtable slot to be reached through at all.

An earlier design (superseded) worked around this by giving `_Mapping.get`
a one-argument, V-output-only shape, leaving `dict`/`_OrderedDict` to
declare their own separate, concrete, two-argument `get(key,
default_value)` -- a different arity, so not a narrowed override of
`_Mapping.get` at all. That kept V covariant, but broke every ordinary
`Mapping[K, V]`-typed caller passing a default (`m.get(k, fallback)`, valid,
CPython-accepted Python that real mypy also types cleanly against
`Mapping`'s own two-argument stub) -- the whole point of typing a parameter
`Mapping[K, V]` in the first place is to accept `dict` and every other
concrete mapping through one shared, real-shaped interface.

§3.1's `is_virtual_for_variance` rule fixes this properly: `_Mapping.get`
is the real, `@final`, two-argument shape --

```python
@final
def get(self, key: K, default_value: V | None = None) -> V | None:
    if key in self:
        return self[key]
    return default_value
```

-- matching every existing `dict`/`_OrderedDict` caller's own signature
exactly. `default_value: V` is an ordinary input occurrence, but `get` is
`@final`, so `is_virtual_for_variance` excludes it from V's inferred-
variance evidence entirely (§3.1) -- V still infers covariant purely from
`__getitem__`'s and `items`'s own occurrences. It is also never forwarded
by a synthesized view (§6.2's `view_forwardable_method` runs the identical
predicate): a `Mapping[str, Animal]`-typed view over a real `dict[str,
Cat]` resolves `.get(k, default)` to `_Mapping[str, Animal]::get`,
inherited unchanged from the view's own base (the *target* instantiation),
calling back into the view's own forwarded (virtual, variance-checked)
`__getitem__`/`__contains__` to reach the wrapped `dict[str, Cat]` -- see
§3.1's own C#-contrast paragraph for why this is sound. `dict`/
`_OrderedDict` no longer declare their own `get` at all: `@final` forbids
overriding it (`check_final_inheritance`, §3.1), and they simply inherit
this identical one, still dispatching into their own concrete
`__contains__`/`__getitem__` overrides through ordinary virtual calls -- no
lost fast path, just no longer a separate C++ override. This also mirrors
real mypy/typeshed's own answer for this exact call shape (unlike the
superseded one-argument design, which diverged from it): `tests/cases/
generic_variance_mixed.py` §12 exercises `.get(k)` and `.get(k, default)`
both through a `Mapping[str, Animal]`-typed view over a real `dict[str,
Cat]`, and through a plain `Mapping[str, int]`-typed receiver with no
widening involved at all.

## 10. Generic-function inference, `Callable`, `cast` and `isinstance` (audit #4/#6/#7/#8)

### 10.1 Generic-function type-argument inference: the two-bound model

A free generic function's own type parameter (`def feed_both[T](a: Sink[T],
b: Sink[T], value: T) -> None`) is inferred from its call-site arguments the
same variance-aware way an assignment target is checked, not by unifying
every occurrence to one value and hoping they all agree: `checker.cpp`'s
`TypeParamBinding` (`checker.cpp:8644`) tracks up to three independent
constraints per type parameter, folded in per argument as `record_type_
param_binding` walks each argument's own resolved type against the
parameter's declared shape:

- Every **covariant** occurrence (a plain return-shaped position, or one
  reached through an even number of contravariant slots) only ever proves a
  **lower bound** -- the argument must be assignable *into* whatever `T`
  resolves to, so multiple covariant occurrences combine via `join_types`
  (§9's own binary operator, the least `T` still wide enough for all of
  them).
- Every **contravariant** occurrence (`Sink[T]`'s own plain parameter shape)
  only ever proves an **upper bound** -- `T` must be assignable *into* the
  argument's own element type, so multiple contravariant occurrences combine
  via `meet_types` (the widest `T` that still fits inside all of them).
- An **invariant** occurrence pins an exact value every other occurrence,
  lower or upper alike, must agree with.

Two `Sink[T]` arguments (`gvm__feed_both(animal_sink, object_sink, cat)`)
each contribute an upper bound; `meet_types(Animal, object)` narrows to
`Animal`, so `T` resolves to `Animal` -- the narrowest type still safely
acceptable to *every* sink passed in. Two `Producer[T]` arguments
(`gvm__pick_first(cat_producer, animal_producer)`) each contribute a lower
bound; `join_types(Cat, Animal)` widens to `Animal`, so `T` resolves to
`Animal` -- the widest type still safely producible by either. A type
parameter collecting *both* a lower and an upper bound (a plain `T`
argument alongside a `Sink[T]` one at the same call) is sound exactly when
the lower bound is assignable to the upper one (`plan_conversion`), and
resolves to the upper (more constraining) bound. A same-kind combination
that itself fails (`join_types`/`meet_types` returning `nullopt`, or two
disagreeing invariant occurrences) is a real diagnostic naming `T` and both
conflicting bindings -- never a silent first-occurrence-wins, which would
license an unsound instantiation no single occurrence's own type actually
supports. See `tests/cases/generic_variance_mixed.py` §4.

### 10.2 `Callable`-to-`Callable` variance

A plain `Callable[[...], R] -> Callable[[...], R2]` assignment (no
`ClassInterface` on either side -- `Callable` is a structural shape, §4) is
routed through the same `plan_conversion`/`maybe_mark_variance_conversion`
funnel as any other generic coercion: each parameter position recurses
contravariantly, the return covariantly (§4's own `Callable` case), and a
plan that needs runtime work (a boxing conversion, a nested view, a nullable
lift, in a parameter or the return) is realized at the call site by
`NatPy::rt::natpy_variance_convert`'s own `Function`-to-`Function` case
(§6.3, `natpy_rt/function.h`): it wraps the source callable in a lambda that converts each argument
`A2 -> A1` and the result `R1 -> R2` on every call, an identity
copy when nothing actually differs. The converted `Function` keeps the source's
identity, so it still compares and hashes as the same callable (operators-dunders.md §9). `Callable[[object], None] ->
Callable[[int], None]` (an `int` argument boxed to `object` on the way in)
and `Callable[[int], Cat] -> Callable[[int], Animal]` (a `Cat` return
upcast to `Animal` on the way out) both go through this path with no
special-casing beyond what §4/§6.3 already provide for any other generic
shape. See `tests/cases/generic_variance_mixed.py` §5 and §10 (a `Callable
[[T], None]` parameter nested inside a covariant class, needing the
`Function` boxing case specifically).

### 10.3 `cast` and `isinstance`: static relatedness, never a runtime variance check

**`cast(T, x)`** (`checker.cpp`'s `check_cast_relatedness`, `checker.cpp:
4893`) decides which of three things a cast is, purely from `x`'s own
*static* type and `T`:

1. `T` is a sound `plan_conversion` widening of `x`'s static type: a
   **licensed view** -- the same `natpy_variance_convert`/synthesized-view
   machinery §4/§6 already use for an ordinary assignment, with no runtime
   check at all (`cast(Sink[Animal], cat_sink)` on a statically-`Sink[Cat]`
   `x` never fails, exactly like assigning it would not).
2. Otherwise, `x`'s static type is a sound `plan_conversion` widening of
   `T` (the reverse direction): an ordinary **downcast**, left to the
   pre-existing runtime `natpy_cast_object` codegen (an NTI lookup,
   runtime-type-info.md §5), unchanged -- may throw exactly as before.
3. Neither direction holds: the two types are unrelated, a **compile-time
   error** ("neither is a sound variance conversion or a subtype of the
   other") rather than an unchecked `static_cast` or a run-time test NatPy's own
   strict typing would otherwise silently emit. See `tests/errors/
   err_variance_cast_unrelated.py`.

**`isinstance(x, G[Args])`** narrowing (`checker.cpp`'s `isinstance_meet`,
generalized to `meet_types`, audit #8) works the same way: when `x`'s own
static type already licenses `G[Args]` via `plan_conversion` (a real,
already-known-sound relationship, exactly case 1 above), the check is
**statically true** -- folded to a constant by `static_isinstance_outcome`
(`checker.cpp:3024`), and the narrowed type inside the guarded block is
reached through a variance view (`natpy_variance_convert`), never a runtime
type test. `tests/cases/generic_variance_mixed.py` §7 has the
executable example: `isinstance(cat_sink, Sink[Animal])` on a value already
statically known to be a (contravariantly widened) `Sink[Animal]` folds to
`true` at compile time. Otherwise `isinstance_meet` still narrows via an
ordinary runtime NTI test against the exact spelled instantiation
(`natpy_isa<Sink<Cat>>`), same as before this feature existed. A target class
unrelated to the operand's class folds to `false` only when the two cannot meet
in one class -- both stateful, either `@final`, or value types
([classes-inheritance.md §1a](../01-type-system/classes-inheritance.md)); an
interface or a field-less mixin on either side keeps the runtime test.

**Deliberate deviation: both `cast` and `isinstance` reason about variance
only from an operand whose *static* type is already the generic class in
question.** Real CPython itself has no runtime variance-aware `isinstance`
either -- `isinstance(x, Sink[Cat])` against a *parameterized* generic
raises `TypeError: isinstance() argument 2 cannot be a parameterized
generic` unconditionally, which is why every fixture in this codebase that
exercises this checks it through a `try: ... except TypeError:` (see
`tests/cases/generic_variance_mixed.py` §6-7's own comments for the harness
convention this follows). NatPy's own generic `isinstance`/`cast` support at
all is already a documented deviation from that CPython behavior
(`generics.md`, AGENTS.md's "Deliberate deviations" list); this section's
own rule is the variance-specific refinement of it: from an operand whose
static type is `object` or an unrelated base (never `G[...]` itself, even
loosely), `isinstance(x, Sink[Cat])`/`cast(Sink[Cat], x)` is an **exact-
instantiation check** (`natpy_isa<Sink<Cat>>`, whose id names `Cat` exactly), the same as it would be
for an invariant class -- it never walks `Sink`'s own inferred contravariant
`T` to accept, say, a real `Sink<Animal>` object reached only through an
`object`-typed handle with no static `Sink[...]`-shaped type anywhere in its
history. This is settled, not pending: a C#-style runtime walk would answer
`True` for an object whose C++ class is a different instantiation
(`Sink<Animal>`, not `Sink<Cat>`), and the narrowed value would then need a
variance view built where only the target is known -- views are synthesized
for a (from, to) pair known at compile time (§6), so that would take a
type-erased forwarding layer on every variant generic. NatPy does not
provide one.

## See also

- [`01-type-system/generics.md`](../01-type-system/generics.md) -- the base
  generics mechanism (monomorphization, bounds, constraint sets) this
  feature layers variance-aware assignability on top of.
- [`04-compiler-internals/known-gaps.md`](../04-compiler-internals/known-gaps.md)
  #5 -- the invariance limitation this feature narrows (but does not
  eliminate: `list`/`dict`/`set`/every genuinely mutable container stays
  invariant, correctly).
- [`04-compiler-internals/cpp-glue.md`](../04-compiler-internals/cpp-glue.md)
  -- `__emit_cpp__[T]`, the primitive category `NatPy::rt::natpy_variance_convert`
  itself is an ordinary example of (a runtime helper reached from
  hand-written/RT-internal C++, not from Python-authored glue -- the
  synthesized view's own body is emitted directly by `emit_header.cpp`,
  never through `__emit_cpp__`).

## Open design questions

- **A two-or-more-differing-slot covariant method-override return** (§7,
  §8) -- `resolve_override_covariant_returns` still licenses only one
  differing, variance-licensed slot per override, unlike §4's general
  expression-level licensing (any number of slots, `plan_conversion`
  itself). Extending the override pass to the same generality would mean
  either delegating its whole return-type comparison to one top-level
  `plan_conversion` call (losing the ability to name the exact offending
  slot in a rejection diagnostic) or walking multiple slots itself the way
  it already walks one. No known consumer needs more than one differing
  slot in an override's own return type yet.
- **A three-or-more-level override-parameter-widening chain's own name
  hiding** (§8a) -- a `Grandchild` further widening a parameter `Child`
  already widened hides `Child`'s own C++ declarations of that name from
  unqualified lookup at the `Grandchild` level specifically (an ordinary
  C++ rule, not a NatPy-specific gap), so a direct call through a
  statically-known-`Grandchild` reference passing the type `Child`'s own
  (intermediate) widening accepted, but not `Grandchild`'s own, fails to
  resolve. A `using <ImmediateBase>::<name>;` declaration alongside the
  forwarder would fix it; not yet implemented since every current consumer
  is a two-level hierarchy.
