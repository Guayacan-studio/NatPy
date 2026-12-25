# `dataclasses` reflection: `is_dataclass`/`astuple`/`asdict`/`replace`

> Specifies the four `dataclasses` module functions beyond `@dataclass`
> itself (whose own compile-time recognition and codegen are specified in
> [value-vs-reference.md §2](value-vs-reference.md)). Written once here
> rather than four times in [`05-stdlib/scope-triage.md`](../05-stdlib/scope-triage.md),
> per that document's own recommendation.

## 1. The shared field-order primitive

`@dataclass`'s own constructor synthesis already needs an ordered field
list — every dataclass ancestor's own fields (recursively, base-first,
reached through non-dataclass bases too), then the class's own fields, a
redeclared field keeping its original position: Python's dataclass
inheritance field concatenation. `sema/interface.h`'s
`dataclass_fields(ClassInterface, ClassLookup)` is that one walk; each stage
passes its own class lookup and keeps a thin wrapper under the name it
already used:

- `sema/checker.cpp`'s `collect_dataclass_fields` — constructor-argument
  binding (S5) and all four functions below.
- `codegen/type_mapping.h`'s `collect_value_type_fields(ClassInterface,
  AnnotationContext)` — `emit_header.cpp`'s constructor/dunder synthesis
  (S6) and, again, all four functions below at codegen time.

`sema/interface.h`'s `constructor_params(ClassInterface, ClassLookup)` is
built on it: the parameters a construction of a class binds against, found
as CPython finds `__init__` -- the nearest class of its chain declaring one,
else the nearest dataclass's synthesized constructor over that field list.

`copy.deepcopy(x) -> T` ([05-stdlib/modules.md](../05-stdlib/modules.md)'s
`copy` row) reuses this same primitive for its `@dataclass`-instance case —
each field is recursively deep-copied and the instance rebuilt via the
identical field-order walk `asdict`/`astuple`/`replace` use below, following
the same leaf-compiler-intrinsic shape (`checker.cpp`'s `deepcopy_supported`,
`emit_source.cpp`'s `emit_deepcopy_value`). A dataclass that holds itself
(`kids: list[Node]`) is copied by a lambda that calls itself. There is no memo:
an object reached twice is copied twice, and a cycle never ends.

All four functions below (and `is_dataclass`, `copy.deepcopy`) are **leaf
compiler intrinsics** — recognized by *import identity* in `checker.cpp`'s
`type_of_call` (`name_stdlib_intrinsic`/`attribute_stdlib_intrinsic`): the
`from dataclasses import asdict [as x]` origin or the `dataclasses.asdict`
module-attribute spelling, never the bare call-site name, so a user `def
asdict` (local or imported) is an ordinary call. They are not real functions
with bodies. `runtime/python/natpy_stdlib/dataclasses.py` declares stub
signatures for each purely for readability; none is ever type-checked or
emitted (`dataclasses` is in `outline.cpp`'s
`is_recognized_external_module` whitelist, so the stubs aren't
required for `from dataclasses import ...` to resolve).

Each function requires its target argument's static type to be a real
`@dataclass`-decorated class (`ClassInterface::dataclass.present`,
`outline.cpp`'s `interpret_dataclass_decorator`) — a non-dataclass argument
is a compile-time error (`is_dataclass` is the one exception: see below).
This works identically for a `@value_type` dataclass (flat struct,
`.`-accessed fields) and a plain reference-type `@dataclass` (`->`-accessed
fields) — codegen picks the accessor from the argument's own
`TypeCategory`, same as every other value/reference-polymorphic intrinsic
in this codebase (`abs()`'s `__abs__` dispatch, etc.).

## 2. `is_dataclass(x) -> bool`

Fully compile-time-decidable and folds to a literal `true`/`false`
(`TypedAnnotations::constant_bool`, the same mechanism `issubclass`/
`callable` use) — `x`'s argument expression is still evaluated for its
side effects via a comma-expression, exactly like `callable()`.

**Deliberate divergence from CPython:** real `is_dataclass(x)` inspects
`x`'s actual *runtime* type. NatPy decides this from `x`'s *static* type
instead — for a statically `object`-typed (type-erased) argument, this
folds to `false` rather than raising a compile error (unlike `callable()`'s
"undecidable is a hard error" precedent), since a `false` answer is at
least conservative and consistent, and NatPy has no way to probe an erased
handle against every known `@dataclass` type. If `x`'s static type is
concretely known, the answer is always exactly right.

## 3. `astuple(x) -> tuple[T0, ..., Tn]`

The call's own resolved type is the specific `tuple[...]` shape for `x`'s
static class, built by walking `collect_dataclass_fields` in checker.cpp
and copying each field's `TypeId` into the result's `id.args` — this must
be a per-call-site compiler intrinsic, not a generic runtime function,
because the tuple shape varies per dataclass type (same reasoning
[`../02-runtime-library/tuple.md`](../02-runtime-library/tuple.md)'s own
per-shape codegen synthesis already establishes).

No per-field children are pushed onto the `Call` node in checker.cpp —
`emit_source.cpp`'s codegen re-derives the identical field list
structurally from `x`'s class via `collect_value_type_fields`, and emits a
plain `std::make_tuple(x->f0, x->f1, ...)` (or `x.f0, x.f1, ...` for a
`@value_type` `x`). This is the same "checker validates broadly, codegen
re-derives structurally" split `isinstance`/`cast` already establish.

**Shallow by design, like `asdict` (§4).** CPython's `astuple()` recurses: a nested dataclass field becomes a
nested tuple, lists, tuples and dicts are rebuilt with their elements converted, and every other value is
`copy.deepcopy`-ed. NatPy's `astuple(x)` takes each field as it is: `astuple(Cell(V(1.0), 3))` is `(V(x=1.0), 3)`
where CPython gives `((1.0,), 3)`, and a list field is the same list object, not a copy. This is a deliberate
decision, not a gap. Its result type is the plain `tuple[T0, ..., Tn]` of the field types. A recursive conversion
would make it a different, deeply nested tuple type per call site (`list[DC]` becoming `list[tuple[...]]`,
`dict[K, DC]` becoming `dict[K, tuple[...]]`). That type is undecidable from the static type whenever a field holds
a dataclass subclass with more fields, and it does not compose with generic code. Code that needs the nested
form calls `astuple` on the nested field itself.

## 4. `asdict(x) -> dict[str, object]`

**Deliberately shallow/non-recursive**, unlike CPython's own `asdict()`,
which recurses into nested dataclass/list/dict/tuple field values and
deep-copies everything. NatPy's `asdict(x)` boxes each field directly to
`object` (`wrap_box`, the same helper every implicit value-into-`object`
conversion already uses) and inserts it under its own field name (the values are `object | None` when a
field is nullable) — a
nested dataclass field is boxed as an opaque `object`, not walked into.
This is an explicit, accepted scoping decision (not an oversight): a
recursive version would need to know, per field, whether its *static*
type is itself a dataclass and recurse the whole boxing/dict-building
codegen shape conditionally — a real design extension, deferred until a
concrete need for recursive `asdict()` appears.

Codegen emits an IIFE building a fresh `dict[str, object]` and calling its
raw `setitem` class-body method (the same `__emit_cpp__` primitive
`dict[K, V]`'s own Python-level `__setitem__` bridges into) once per field,
in field-list order.

## 5. `replace(x, **changes) -> SameType`

Synthesizes a full constructor call over `x`'s own field list, substituting
each field named in `changes` with its (already type-checked) override
expression and reading every other field straight off `x`.

Unlike `astuple`/`asdict`, this one genuinely needs extra runtime
expressions carried from checker.cpp to codegen — a `**changes` value may
itself have side effects (a function call, for instance), so its
expression must be evaluated in NatPy source order regardless of which
field it targets, and can't just be re-derived structurally at codegen
time the way `astuple`/`asdict`'s bare field reads are. Each keyword
argument's *value* is type-checked and appended to `node.children`
starting at index 1 (`node.children[0]` is `x` itself);
`TypedAnnotations::replace_kwarg_names` records, in that same order, which
field each extra child overrides. A keyword name that doesn't match any of
`x`'s fields is a compile-time error (`"replace() got an unexpected field
'...'"`), not a silently-accepted no-op.

Codegen walks `collect_value_type_fields` in field-list order; for each
field, if `replace_kwarg_names` names it, emits that override, else a
`x->field`/`x.field` read of the escaped member name. It wraps the joined
argument list in a plain value-type constructor call (`ClassName(...)`) or in
`natpy_make_ref<ClassName>(...)`, matching `x`'s own `TypeCategory`.

As in CPython, `x` is evaluated exactly once, and then the overrides in source
order. C++ leaves the evaluation order of constructor arguments unspecified,
and `x` would otherwise be read once per kept field. So codegen emits an
immediately invoked lambda. It copies `x` into a local, binds each override in
source order to a local of the field's declared type
(`std::remove_cv_t<decltype(x.field)>`), and then constructs. Only when `x` is
a plain name, there is at most one override, and no override contains a walrus
(which could rebind that name) is the constructor call emitted inline. Then
neither order is observable.

Each override fills its field the way a constructor argument would: the checker
checks it against the field's type (substituted for a generic dataclass) and
marks its conversions (`maybe_mark_box`, e.g. a fixed tuple into a
`tuple[T, ...]` field), and codegen upcasts a subclass into a `Base | None`
field. In a `@value_type` method, `replace(self, ...)` reads the fields through
`(*this)`.

## 6. Field defaults and `dataclasses.field(...)`

A field's default (`x: int = 0`) or `field(...)` options (`x: list[int] =
field(default_factory=list)`, recognized by S2 on the class-body annotated
assignment -- outline.cpp's `interpret_dataclass_field_call`) shape the
synthesized constructor and dunders. The call is `dataclasses.field` by its import, under any name
(`dataclasses.field(...)`, `from dataclasses import field as f`); a user's own function called `field` is an
ordinary default.

- `default=` -- the same as a plain `= value`.
- `default_factory=` -- a no-parameter lambda, or the name of anything callable
  without arguments (`default_factory=list` is `lambda: list()`), called
  on every construction that omits the field, so each instance gets a fresh
  value (the only way to give a field a mutable default).
- `compare=` -- whether the field takes part in `__eq__`/ordering
  (classes-inheritance.md §5a).
- `hash=` -- whether the field takes part in `__hash__`; unset follows
  `compare`, as in CPython.
- `repr=` -- whether the field shows in the synthesized `__repr__`.
- `init=` -- `False` makes the field no constructor parameter (§6a).

`compare`, `hash`, `repr` and `init` take a literal `True` or `False` (`hash` also
`None`, its default), since they shape the generated code. Every other option
(`kw_only=`, `metadata=`) and positional arguments are compile errors, as is `default` together with
`default_factory`, and `field(...)` on a class that is not a `@dataclass`
(validate.cpp's `validate_dataclasses`).

Each defaulted field gets one `static` helper on its class,
`__natpy_default_<field>()` (emit_header.cpp's
`emit_dataclass_default_helpers`), and it is the only place the default is
rendered: the synthesized constructor's own C++ default argument calls it, and
so does every call site that omits the field before a later keyword argument
(`Event(tag=1, old_items=[x])`, functions-and-calls.md §3 step 6) -- through
the constructed class, generic arguments included, even from another module.
A `default_factory` helper calls the factory each time; a lambda factory's
body is type-checked against the field's own annotated type like a `return` value
(`lambda: [Left()] if FLAG else []` for a `list[Base]` field builds a `list[Base]`; nested
literals and ternaries retarget as at every other use site,
generic-variance.md). Any other non-literal
default is evaluated once, on first use, and shared by every instance, as
CPython evaluates it once when the class is created; a literal (number,
string, `None`, enum member) is simply returned. As in CPython, a mutable
default -- a list, dict or set, or an instance of an unhashable
(`eq=True`, non-frozen) dataclass -- is a compile error pointing at
`default_factory`, and a field without a default may not follow one with a
default, inherited fields included. A generic dataclass's helpers are defined
out of line after the module-level variable declarations, so a default may read a
module variable.

A subclass that declares no `__init__` of its own -- dataclass or not --
inherits its nearest dataclass ancestor's synthesized constructor, whose
parameters are that ancestor's full field list; a dataclass's own
synthesized constructor shadows any inherited `__init__`.

## 6a. `__post_init__` and `field(init=False)`

The synthesized `__init__` ends with `self.__post_init__()` when the class or an ancestor declares one (the first in the
class's MRO, a mixin's included), after every field is set, defaults included. It runs once per construction, on the object's own class: a subclass's override is
what a base's `__init__` calls, and `super().__post_init__()` is an ordinary call. A hand-written `__init__` does not
call it, nor does `copy.deepcopy`; `replace()` does, since it constructs.

An `init=False` field is no parameter of the constructor and no keyword of `replace()`. It starts from its default, or
from nothing: then `__post_init__` must assign it on every path before reading it (`analysis/definite_init.cpp`, S5.4,
the rule `__init__` follows). A `__post_init__` that calls `super().__post_init__()` leaves the inherited fields to it.

A dataclass with either (`interface.h`'s `dataclass_init_is_method`) has no C++ field constructor. A reference one is
built empty and its `void __init__(...)` run on the object (`natpy_make_init`, classes-inheritance.md §4a), so
`__post_init__` may store `self` elsewhere or raise like any method; a `@value_type` one stores its fields in the
struct's constructor, over the empty state, and calls it there. Other dataclasses are unaffected.

`__post_init__` takes no parameters: `InitVar` is not supported. In a frozen dataclass it may check its fields but not
assign them, as in CPython, where only `object.__setattr__` could.

## 7. An instance of a subclass

`replace`, `asdict`, `astuple` and `copy.deepcopy` rebuild `x` from the fields of its static class. Where `x` holds an
instance of a subclass, which may have more, they raise `TypeError` (`natpy_require_exact`, `natpy_rt/copy.h`) instead of
dropping them; CPython follows the dynamic class. Narrow `x` with `isinstance` first.

## See also

- [value-vs-reference.md §2](value-vs-reference.md) — `@dataclass`/
  `@value_type` itself: layout, field-order inheritance, the
  `collect_dataclass_fields`/`collect_value_type_fields` primitive these
  four functions reuse.
- [`../05-stdlib/scope-triage.md`](../05-stdlib/scope-triage.md) — the
  `dataclasses` row's classification summary.
- [`../05-stdlib/modules.md`](../05-stdlib/modules.md) — the `dataclasses`
  row in the stdlib module inventory.
- `tests/cases/dataclasses_reflection.py` — differential-tested coverage
  over both a `@value_type` dataclass (including an inherited base field)
  and a plain reference-type `@dataclass`.
