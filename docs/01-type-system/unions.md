# Unions — `A | B`

> A real union (2+ non-`None` members, `typing.Union[...]` included) is
> compile-time overload sugar, legal only in a parameter annotation: how it
> expands into C++ overloads, what a call site binds to, and the handful of
> places a union is rejected outright.

`X | None` (a single member plus `None`) is ordinary nullability
([nullability.md](nullability.md)) and stays legal everywhere a type is
accepted. A **real** union -- two or more distinct, non-`None` members -- is
legal **only** in a function or method parameter's own annotation, or in the
return annotation of an `@overload`-declared implementation (never emitted
there; see §5). Anywhere else -- a local, a field, a module variable, a plain
return type, a generic argument (`list[Cat | Dog]`), a type alias, a
`cast`/`isinstance` target -- it is a compile-time error:

```python
def speak(pet: Cat | Dog) -> str:      # OK: a parameter annotation
    if isinstance(pet, Cat):
        return "cat:" + pet.sound()
    return "dog:" + pet.sound()        # the Dog expansion's own copy

pets: list[Cat | Dog] = []             # error: only allowed in a parameter annotation
```

`object | X` (any member count) still absorbs every other member -- `object`
already accepts anything, so it collapses to a single `object` slot with no
expansion, exactly like a single remaining member.

## 1. Expansion into overloads

A function or method with one or more union parameters is sugar for writing
it once per arm combination: it expands into a cartesian product of C++
overloads, reusing the identical machinery an explicit `typing.overload`
already drives (`functions-and-calls.md §11` -- per-overload body checking,
call-site selection, C++ emission, `.ntpi` serialization). The
implementation's own body is checked once per combination, against that
combination's concrete (non-union) parameter types -- no narrowing needed,
since each copy already has the right type:

```python
def mtd(data: ICat | IEvent | None) -> int:
    return data.age if data else 0
```

expands to:

```cpp
int64_t mtd(NatPy::rt::NullableRef<ICat> data);
int64_t mtd(NatPy::rt::NullableRef<IEvent> data);
```

Rules:

- **Order**: cartesian product, first union parameter outermost, arms in
  written order (after flattening `A | B | ...`/`Union[A, B, ...]`, folding
  `None` into every arm's own nullability, and deduplicating). Capped at 64
  combinations -- beyond that, a compile error naming the count.
- **`None`**: a `None` member propagates into every arm of that parameter
  (`ICat | IEvent | None` -> a `NullableRef<ICat>` overload and a
  `NullableRef<IEvent>` overload, not a third "None" overload).
- **Call-site selection**: the first expansion (declaration order) whose
  parameters accept the argument types, mypy's own `@overload` rule. A bare
  `None` literal argument converts equally well to every nullable arm's own
  C++ type, so the compiler emits an explicit cast to the *first* accepting
  overload's exact type to keep the call unambiguous:
  `mtd(None)` -> `mtd(static_cast<NullableRef<ICat>>(nullptr))`.
- **Defaults**: a union parameter's default belongs to *one* expansion only -- the arm its own
  literal belongs to (`x: int | str = "a"` keeps it on the `str` arm; an `int` literal on `int`, a
  `bool` on `bool`/`int`/`float` in that order, `bytes` on `bytes`), or the *first* arm for any
  default that is not a literal. A call omitting the argument binds that expansion, and C++ never
  sees two equally viable defaulted overloads; the other arms take the argument as required. A
  `None` default is the one value every arm can share (`int | Iterable[int] | str | None = None`,
  as `bytes.__init__`).
- **`__init__`**: a union-parameter or `@overload`-declared `__init__` is expanded into one
  non-virtual `void __init__(...)` C++ overload per signature; a construction site binds the first
  accepting one (`no @overload of '__init__' accepts argument types (...)` otherwise) and emits the
  chosen overload's argument conversions.
- **Rejected union arms**: a member that is itself a type parameter
  (`def put(self, value: T | str)` inside `class Box[T]`) can never become a
  concrete C++ overload arm -- rejected with "cannot expand over a type
  parameter". A function or method that declares its own bracketed type
  parameters (`def f[T](...)`) may not have a union parameter at all, for the
  same reason. A nested `def`'s own parameters are resolved through the
  ordinary (non-alternatives) annotation path, so a union there hits the same
  "only allowed in a parameter annotation" rejection a local would.
- **Value-type arms**: a union of `@value_type`/primitive arms expands the
  same way as reference arms -- no `std::variant`, no runtime tag; each
  expansion is a plain, separately-typed C++ overload
  (`Vector2I | Vector2F` -> two overloads, not one `std::variant<Vector2I,
  Vector2F>` parameter).
- **Arms that are the same C++ type**: `x: cython.double | float` expands into
  two overloads that are both `double` in C++; on a free function the
  `cython.double` one is emitted under a C++ name of its own
  (`f__natpy_overload_0`), on a method it is a compile error
  ([functions-and-calls.md §11a](../03-semantics/functions-and-calls.md)).

## 2. Overloadable dunders and identical-set overriding

Beyond the binary operator dunders `@overload` already covered
([functions-and-calls.md §11](../03-semantics/functions-and-calls.md)),
`__getitem__`/`__setitem__`/`__delitem__`/`__init__` may now be
`@overload`-declared or union-expanded, and an abstract method may be
overloaded. `list.__setitem__` is the motivating case -- CPython's own
typeshed triple `(key: int, value: T)` / `(key: SupportsIndex, value: T)` /
`(key: slice, value: Iterable[T])` -- written as three explicit `@overload`
stubs (its `value` member is `T | Iterable[T]`, and `T` is a type parameter,
so it cannot be union-param-expanded on its own; the stubs spell each arm
concretely instead). The `int` arm is always declared FIRST: a plain `int`
key then binds it directly, with zero boxing and no virtual `__index__()`
call (§4 below). A subscript (`obj[key]`, `obj[key] = v`, `del obj[key]`) on
a class whose item dunder is overloaded selects the matching overload from
the key's own static type, the same first-match rule as an ordinary call.

Overriding an overloaded method (explicit `@overload` or union-expanded) is
sound, and therefore allowed, only when both sides expand to the **identical
ordered signature list** -- same count, each position's parameter types
(identity and nullability) and return type equal, checked after substituting
the base's own generic parameters through the override's concrete
instantiation. Each side's C++ overload is then a genuine virtual override of
its twin. Any other shape keeps the original rejection: C++ name hiding would
silently drop whichever base overload the override does not redeclare.

## 3. `@overload`

An `@overload`-declared name is never touched by union expansion: a function
that already has explicit stub signatures is not further expanded, even if
its implementation's own parameters or return type are spelled as unions --
those are documentation only, never emitted (the stubs are what callers bind
against and what gets compiled). A union *inside* a stub itself, though, is
rejected -- "an @overload signature names one type per parameter" -- since a
stub names one exact signature, never a family of them.

Overload resolution itself (selection rule, one C++ overload per stub, what
can and cannot be overloaded) is documented once, in
[functions-and-calls.md §11](../03-semantics/functions-and-calls.md); this
section only calls out the union-specific parts (§§1-2 above).

## 4. `SupportsIndex`

`typing.SupportsIndex` is an **ordinary interface** (one `__index__(self) ->
int` method, declared in `builtins` as `_SupportsIndex` and re-exported by
`typing`), so a user class implementing `__index__` is one -- and only such a
class is. An `int` (or `bool`) is **never** implicitly boxed into a
`SupportsIndex` slot: there is no adapter, and a plain `int` argument into a
parameter typed only `SupportsIndex` is a plain type error, exactly as it
would be against any other unrelated interface. (An earlier design carried an
`int`/`bool` into such a slot through a heap-allocated `builtins._IntIndex`
adapter, read back through a virtual `__index__()` call on every access; that
adapter has been removed -- unconditionally boxing and virtually dispatching
every index into a container this heavily used was an unacceptable tax.)

Instead, every stdlib method that used to take a bare `SupportsIndex` key now
declares an explicit `int` overload FIRST (§2 above): `list[T]`'s
`__getitem__`/`__setitem__`/`__delitem__`/`insert`/`pop`, `_Sequence[T]`'s
own abstract `__getitem__`, and every other `_Sequence`/`_MutableSequence`
implementer (`str`, `_VarTuple[T]`, `array.array`) declare the identical
ordered arm list -- `int`, then `SupportsIndex`, then (where applicable)
`slice`. A plain `int` key binds the `int` arm directly: no boxing, no
virtual call, the same native storage access the type always had. A
`SupportsIndex`-implementing value (like a user `__index__` class) binds the
`SupportsIndex` arm and is read through an ordinary virtual `__index__()`
call, same as CPython's own dynamic dispatch. Overload *selection* no longer
special-cases `SupportsIndex` at all -- an `int`/`bool` argument is accepted
by an overload parameter only when that parameter's own type is `int`/`bool`
(or `object`), exactly like any other argument binding; a fixed tuple is
still accepted by an `Iterable[T]`-shaped parameter (unaffected, a separate
conversion).

`list`'s index-taking methods follow typeshed's signatures --
`insert(index: int | SupportsIndex, value)`, `pop(index: int = -1 |
SupportsIndex)`, `__setitem__` / `__delitem__` (§2) -- so a subclass's
mypy-clean override is a real (virtual) override, signature for signature
across all three arms. Subscript syntax on a `list` itself (`a[i]`, `a[i:j] =
vs`, `del a[i]`) stays on the native storage fast path; it reaches these
dunders only through a subclass that overrides them
([dunder-methods.md §7](../03-semantics/dunder-methods.md)).

## 5. Compile-time dispatch, no runtime tag

Every union is gone by the time C++ exists: `mtd(cat_instance)` and
`mtd(event_instance)` call two different, ordinary C++ overloads, chosen by
the compiler from each argument's *static* type -- there is no shared
runtime representation, no tag, no `std::variant`, and no dynamic dispatch
over "which member is this." This is the redesign's central deviation from
naive runtime polymorphism: two call sites of the same `mtd` may run through
entirely different machine code paths, decided once, at compile time, from
the argument's declared type -- not from what the value "actually is" at
runtime. `isinstance()` inside an expansion's own body still narrows
normally ([nullability.md §4](nullability.md)); it just never needs to ask
"which union member" since each expansion's parameter is never a union in
the first place. Inside an expansion (or an `@overload` copy), an `isinstance`
test against another member folds to `False` at compile time, whatever either
class's shape, and its branch is never checked in that copy: the copy answers
for its own parameter type alone (`Mouse` in the `Cat` expansion of `Cat | Mouse`). A class combining both
(`class CatMouse(Cat, Mouse)`) therefore takes the first matching arm and never
sees the other arm's branch -- a deliberate consequence of compile-time arm
selection. A class that is no member folds as anywhere else, only where no
object can be of both ([classes-inheritance.md §1a](classes-inheritance.md)).

**`*xs: int | str` and `**kw: int | str`** expand to nothing: one call may mix the members, so each item is an `object`,
narrowed with `isinstance` as any other. What a call passes is not checked against the members.

**Rebinding the parameter to one member.** `if isinstance(o, int): o = F(o)` for `o: F | int`, a statement of the body
itself (`not isinstance`, `elif` and `else` included), makes the parameter an `F` for the rest of the body: in the `int`
expansion the test is decided, so its branch joins the body and what it assigns is a local of its own
(`Checker::arm_definition`). Deeper in the body, or with a class only known at run time, an assignment must keep the
parameter's member type: use another name.

## 6. Callable capture of an overloaded name

An `@overload`-declared (or union-expanded) function/method can be used as a
*value* -- `c: Callable[[IEvent | None], int] = mtd` -- when the target
`Callable[...]` type is known (an annotated assignment, a `Callable`-typed
parameter -- including a positional call argument, not only a keyword one --
or the return of a `Callable`-typed function) and names one expansion's exact
parameter/return signature, nullability included: the compiler selects the
first such expansion (declaration order) and emits a `static_cast` to its
exact C++ function-pointer type (`R(*)(P...)` for a free function or a
`@staticmethod`/`@classmethod`) or member-pointer type (`R (Cls::*)(P...)`
for a bound instance method, folded into its usual `natpy_make_bound_method`
argument). No signature matching exactly -- e.g. every arm names a
different class than the target -- is a compile error naming every
available signature: `no signature of 'f' matches Callable[[...], R];
available: (...), (...)`. An unannotated `c = mtd` still cannot be used as a
value (there is no slot to select against) -- annotate the target with the
exact `Callable[...]` shape you mean, or wrap the call in a lambda. The one
exception is a free function whose overloads differ by native scalar types
(`cython.float` next to `float`, [primitives.md §2.2](primitives.md)): when
exactly one overload has no native scalar in its signature, it is the
function's value wherever no slot selects another.

## 7. What to write where a union is rejected

A value that "is a `Cat` or a `Dog`" in a local, a field, a return type, a generic argument
(`list[Cat | Dog]`), a module variable or a type alias has no representation here (§5: a union is
gone before C++ exists), so each of those positions is rejected with a diagnostic that names these
alternatives:

- **A common base class or `Protocol`** -- the usual answer. `class Pet` (or `class Pet(Protocol)`)
  with the shared methods, `Cat(Pet)` and `Dog(Pet)`; then `pets: list[Pet]`, `field: Pet`,
  `def make() -> Pet`. Virtual dispatch does what the union's two arms would do, and
  `isinstance(p, Cat)` narrows back to the member.
- **`object`** narrowed with `isinstance()` -- for unrelated members, including value types
  (`x: object = 3`; `if isinstance(x, int): ...`). A value type is boxed on the way in and unboxed
  by the narrowing; `isinstance(x, (int, str))` tests several members at once
  ([nullability.md §4](nullability.md)).
- **Two fields, or a pair of functions**, when the members are used at different places (a `Cat`
  slot and a `Dog` slot, each `X | None`).
- **A parameter union**, which stays legal (§1): the callee is expanded per member, the caller
  passes whichever it has.

`X | None` is not a union (§ top): a local, field, return type or generic argument may use it freely.

## Open design questions

- **Unions outside a parameter.** The smallest sound design is a *closed tagged union*: a
  non-parameter `A | B` (two or more distinct non-`None` members) lowers to a stdlib generic
  `_Union2[A, B]` wrapper over `std::variant`, constructed implicitly from either member, read only
  through `isinstance(x, A)` narrowing (a `std::get_if` plus a shadow variable, the way a
  `NullableRef` shadow narrows today) and passed to a union parameter by unwrapping into the
  expansion that matches its active member. It needs (a) the wrapper in `natpy_stdlib/builtins.py`,
  (b) narrowing facts for a wrapper key (nullability.md §4.1 already tracks keys for `T | None`),
  (c) assignability rules from each member and between unions of different width, and (d) variance
  and `==`/hash rules for containers of unions -- none of it is local to one function, so it is not
  implemented. The restriction in this document is deliberate until that wrapper exists.

## See also

- [nullability.md](nullability.md) — `X | None`, narrowing shapes,
  control-flow type narrowing.
- [value-vs-reference.md](value-vs-reference.md) — `@value_type`
  classes/primitives as ordinary (non-`std::variant`) union arms.
- [generics.md](generics.md) — why a union arm can never be a type
  parameter.
- [functions-and-calls.md §11](../03-semantics/functions-and-calls.md) —
  `@overload` itself: selection rule, per-overload body checking, what can
  and cannot be overloaded.
