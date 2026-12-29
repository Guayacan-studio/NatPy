# Generics (`class Box[T]`, generic functions and methods)

> **Status: implemented.** PEP 695 `class Box[T]:` (plain, `@dataclass`, and
> `@value_type`), `def first[T](...)` free functions, and `def sort[U](...)`
> methods are monomorphized as real C++ class/function/method templates.
> Bounded (`T: SomeBase`), **constrained** (`T: (float, Vec2)`, §6) and
> defaulted (PEP 696, `T = int`) type parameters, bare references to
> fully-defaulted generics (`b: Box = Box(5)`), and **generic type aliases**
> (`type Pair[T] = tuple[T, T]`) are implemented too.
> Generic bodies are checked against their own type parameters (§3), not left
> to the C++ instantiation, and a bound may be a structural `Protocol`. Old-style `TypeVar`/`Generic[T]` remains out of
> scope.
> Nullable type parameters (`T | None`, §7) collapse the way Python's own
> `Optional[Optional[X]]` does.
> See `tests/cases/generics.py`, `tests/cases/generics_constrained.py`,
> `tests/cases/generic_nullable_type_param.py`,
> `tests/cases/generic_body_checked.py`, `tests/cases/typing_misc.py`, `tests/multi/cross_module_generic_type_alias/`,
> and `tests/multi/cross_module_constrained_generic/`.

## 1. Syntax in scope

PEP 695's bracketed type-parameter syntax (Python 3.12+) is the only supported
form. `TypeVar` + `Generic[T]` stays a silently-ignored marker.

```python
# Class-level
class Box[T]:
    def __init__(self, value: T) -> None:
        self.value = value

# Free function-level
def first[T](items: list[T]) -> T:
    return items[0]

# Method-level (PEP 695 for methods)
class list[T]:
    def sort[U = T](self, *, key: Callable[[T], U] | None = None,
                    reverse: bool = False) -> None: ...

# Bounded
class OrderedBox[T: Ordered]:
    def __init__(self, value: T) -> None: ...

# Constrained (closed set of admissible type arguments, §6)
class KeyFrames[TVal: (float, Vec2)]:
    def __init__(self, value: TVal) -> None: ...

# Defaulted (PEP 696)
class Box[T = int]:
    def __init__(self, value: T) -> None: ...
```

**Method-level type parameters** stack on top of class-level ones. A method
with its own `[U]` generates a *separate* `template<typename U>` prefix in
addition to the class's own `template<typename T>`. C++ forbids member
function templates from being `virtual`, so `emit_header.cpp` suppresses the
`virtual` keyword for methods with their own type params (§4a: one that subclasses override).

**Bare reference to a fully-defaulted generic** (`b: Box = Box(5)` where every
type param has a default) auto-fills all defaults to produce a complete
concrete instantiation (`Box<int64_t>`). A subscript that leaves the last
parameters out takes their defaults: with `class Table[D, K = int]`,
`Table[str]` is the type `Table[str, int]`, whether the class is the module's
own or imported. A default is a concrete type, never another parameter. Fewer
arguments than the parameters without a default, or more than the class has,
is a compile-time error.

## 2. Mapping to C++ templates

Each generic class or function is emitted as one C++ template. No per-shape
codegen synthesis (that is `tuple`'s mechanism, not this one):

| Python | C++ |
|--------|-----|
| `class Box[T]` | `template <typename T> class Box : virtual public object { ... };` |
| `@value_type class Box[T]` | `template <typename T> struct Box { ... };` |
| `def first[T](...)` | `template <typename T> T first(...) { ... }` |
| `def sort[U](...)` (in generic class) | `template <typename U> void sort(...) { ... }` (never `virtual`) |
| `T: SomeBase` | `template <typename T> requires std::convertible_to<T, Ref<SomeBase>>` (reference), or `template <typename T> requires std::derived_from<T, SomeBase>` (value); a function's or method's own parameter only, never a class's (below) |
| `T: (float, Vec2)` | `template <typename T> requires (std::same_as<T, double> \|\| std::same_as<T, Vec2>)` (§6) |
| `T = int` | `template <typename T = int64_t>` |
| `T \| None` (in a generic body) | `NatPy::rt::Nullable<T>` (§7) |

A generic class/function body is emitted **inline in the header** (C++
templates cannot be split across `.h`/`.cpp`). The body-rendering reuses the
same `SourceEmitter` that renders non-generic bodies, via
`render_generic_definition`. A member of a generic class, and a member
template of any class (`def make[R](self, ...)`), is only *declared* in the
class body (template header, parameter defaults, `virtual`/`override`); its
definition (`template <typename T> ... Box<T>::m(...) { ... }`,
`template <typename R> ... Owner::make(...) { ... }`) follows every class of
the module. The header orders class definitions only by their bases, so a body
written inside the class could use another class of the same module (construct
it, call its methods) while that class is still incomplete -- C++ checks a
template's non-dependent expressions where the template is defined.

A class template states a constraint set (§6) but no bound: a field, a signature or the class's own body names
`Store<Ref<Body>>` where `Body` may still be incomplete, and C++ would find `Body` not derived from anything there. The
checker holds every instantiation to its bounds instead, wherever it is named -- a field, a signature, a base class, a
local annotation, a constructor call: `type argument 'Plain' does not satisfy the bound 'Component' of type parameter 'C'
of 'Store'`. An enclosing generic's own `U` satisfies a bound only by declaring one that does (`[U: Component]`).

Within the body, type parameter `T` is rendered bare (no `Ref<T>`/`optional<T>`
wrapping) — the caller's concrete substitution already carries whatever
wrapping that concrete type needs. A *nullable* one (`T | None`) is the one
exception, and renders as `NatPy::rt::Nullable<T>` — see §7.

Construction with explicit instantiation (`b2 = Box[int](5)`) is supported for
both `AnnAssign`-driven (`b: Box[int] = Box(5)`) and Subscript-callee
(`b = Box[int](5)`) spellings; the latter is the recommended spelling when
there is no separate LHS annotation.

A bare constructor call (`Box(5)`, `Changed(0, [], items)`) is, as in mypy, a
call to a constructor generic in the class's own type parameters: its
arguments bind them exactly like a generic function call's (joins included),
through `__init__`'s parameters -- a dataclass's synthesized one, or one
inherited through generic bases -- and the arguments are then typed against
the bound parameter types, so an empty `[]` next to an argument that binds `T`
builds as a `list[T]`, in either order: an argument that waits for its slot's type (an empty
display, a bare `list()`, a display of only `None`s) binds a type parameter only when no other
argument does, as `object` (a constrained one's first constraint: `sum([])` is `0`). Inside a generic body `T` may bind to the enclosing
class's own type parameter, whatever its name: `checker.cpp` renames the callee's parameters that have the name of one in
scope (`rename_type_params_apart`), so a type parameter of a slot is in scope exactly when it is the body's own.

When neither the arguments nor a slot say what a type parameter is, a fresh variable is an error (`cannot infer the type
arguments of 'Box()' -- write them, e.g. 'Box[object]()', or annotate the variable`), as `x = []` is; anywhere else
(`Box().size()`, `raise Failed("x")`) the parameter takes its default, its first constraint, its bound or `object`.

**A typed slot decides what the arguments leave open.** The result of a generic call or constructor that flows
into a declared variable, field, argument, element or `return` of another instantiation is built at the slot's
type when every argument fits there (`x: list[int] = same([])`, `b: Box[Animal] = Box(Cat())`, `xs: list[object]
= list(names)`). A constructor takes the slot's type arguments, as if they were written; a function does only
for what its arguments left open, a number to promote, or a narrower type they also fit, because a wider one
changes what its body does (`sorted(names)` over `object` would compare addresses). Otherwise the result keeps
the type its arguments give it and is checked against the slot like any other value, so `a: list[int] = make()`
with `make() -> list[object]` is an `invariant` error. `tests/harness/test_assignability_matrix_e2e.py` holds
every pair of types to that check in every kind of slot.

A type parameter that only a lambda's parameters mention is taken from that slot before the lambda is typed: with
`by_field[T, V](get: Callable[[T], V], want: V) -> Callable[[T], bool]`, `p: Callable[[User], bool] = by_field(lambda
u: u.age, 30)` binds `T` to `User`. Without such a slot it is an error (`cannot infer the type of the lambda parameter
'u'`): annotate the variable, or pass a `def`.

## 2a. Generics that grow their own type arguments

CPython has one `P` for every `T`; C++ compiles one class per type argument, so a `P[T]` that needs a `P[list[T]]` needs a
`P[list[list[T]]]` next, without end. What makes such a class possible is a step that is compiled only where it is used:

- A method whose signature names its own class at a larger instantiation (`def many(self) -> P[list[T]]`) is implicitly
  `@final`, unless it overrides or implements a base's method. A `@final` method that overrides nothing is an ordinary
  C++ member, not a virtual one, and C++ compiles a member of a class template only for the instantiations that call it.
  A subclass cannot override it.
- Any other method that builds the larger instantiation in its body needs `@final` written on it.
- A method with type parameters of its own is a member template, compiled on use as well.

What still never ends is a compile error naming the instantiation: a method or function that calls *itself* at a larger
type (`def depth(self, n): return P([self.v]).depth(n + 1)`, polymorphic recursion), and a field of the class at a larger
instantiation (`rest: Tree[tuple[T, T]] | None`). CPython runs both; NatPy cannot, since the number of types would depend
on run-time values (`src/sema/instantiation_growth.h` has the criterion).

```
error: 'P[list[T]]' here is instantiated from 'P' at an ever larger type argument for 'T', without end: every type NatPy
       compiles is known at compile time (generics.md §2a) -- '@final' on 'boxed_size' compiles it only for the types it
       is called on
```

## 3. Type-checking a generic body

A generic body is checked against what its own type parameters actually
promise, at the NatPy level — not left to surface as a C++ template-
instantiation diagnostic pointing into a generated header.

What a `T`-typed expression can do depends on how `T` was declared:

| Declaration | What the body may do with a `T` |
|-------------|--------------------------------|
| `[T]` (unbounded) | what `object` offers: `is`/`is not` (where `T` stands for a type whose values have no identity, whether one is a copy of the other, never through a user's `__eq__`: §3a), `==`/`!=`, `str()`/`repr()`/`print()`/`hash()`, truthiness, storing it in a `list[T]`/`dict[K, T]`, passing it to a `T`/`T \| None`/`object` slot, `isinstance` narrowing |
| `[T: SomeBase]` (bounded, nominal) | everything above, plus every member `SomeBase` declares — methods, fields and properties, dispatched virtually |
| `[T: SomeProtocol]` (bounded, structural) | everything the protocol declares, on a type argument that merely *has* those members — a primitive, a `@value_type` struct or a reference class, with no inheritance involved |
| `[T: Enum]` (enum-kind bound, implicit from a bare plain-`Enum` parameter annotation — see [value-vs-reference.md §7](value-vs-reference.md) point 7) | `.name` (`str`), `.value` (the erased `object`, since the admissible classes disagree on their value shape), `==`/`!=`. Exact: it admits plain `Enum` classes only — `IntEnum`/`StrEnum` erase to `int`/`str` and are annotated bare instead, needing no bound at all |
| `[T: (A, B)]` (constrained, §6) | everything the *whole set* offers: a member or operator must be available on **every** arm, which is exactly what each instantiation compiles against. A numeric primitive arm brings its own operators |

**§3a. `is` between two values of a type parameter** (`natpy_same_object`). Two handles are compared as pointers. A type
whose values have no identity (a number, a tuple, a `@value_type`) has only copies, so `is` asks whether one is a copy of
the other. The struct's own `==` answers when that is a synthesized comparison of fields which runs none of the user's
code, and equal bytes always do, so a NaN is itself. Only for the others does codegen emit `natpy_same_fields`, which
compares field by field: a struct with a user's `__eq__`, or with a field whose `==` may run one (a class handle, an
`object`, a type parameter); one with no `==`; one
whose `==` calls more than copies equal, having a `field(compare=False)` or a field compared by content (a `list`, a
`dict`; not a `str`, which nothing can change); and one that holds a float beside a handle, whose bytes say nothing. The
first group also carries `natpy_eq_runs_code`, by which `in`, `index`, `count`, `remove` and `==` of a list know to read
it live (collections.md §6a).

**A Protocol bound also compares signatures.** The body calls the argument's own method as C++ calls it, so for each method
the Protocol declares, the class's must take as many arguments (a further one needs a default, and a `*args` takes none of
them), each parameter must take
the declared type as it is, and the result must be one the declared type holds; anything else is a compile error (`its 'f'
takes 'str' for 'x', where the Protocol declares 'int'`). Parameters are matched by position. An `int` for a `float` and a
`Dog` for an `Animal` or a `Dog | None` are taken as they are; boxing is not, so a method that takes `object` does not answer a declaration
that says `int`. The result is converted to the declared type where the body calls (`natpy_declared`): an `int` is boxed for
an `object`, a `Dog` becomes an `Animal | None`, a generator an `Iterator[int]`, a `list[Dog]` a view as `Sequence[Animal]`.
`def __lt__(self, other: object)` declares the order of a class with itself, whatever that takes.

Reaching for anything else is a source-level error naming the fix:

```
error: 'area' is not available on type parameter 'T' -- give it a bound, e.g. '[T: Shape]'
error: '__lt__' is not available on type parameter 'T' -- give it a bound, e.g. '[T: SomeBase]'
error: '__sub__' is not available on every type in the constraint set of 'T' (int, str)
error: incompatible type: 'T' is not assignable to 'int'
error: incompatible type: 'int' is not assignable to 'T'
```

The last one holds whatever the bound is: inside `def f[T: Shape](x: T) -> T`, a `Shape()` or a `Circle()` is no `T`,
which the caller may have bound to another class. A bound that nothing derives from (an enum, a `@final` class) is the one
class `T` can be, so its values are.

Unary operators, `x[i]` and `len(x)` are judged the same way, and so is a `T` used as the index of a list or a string
(every type it stands for has to be an int, or have `__index__`). A `T` given to a callee's constrained parameter needs a
constraint set within the callee's: `sum(xs)` of a `list[T]` asks for `[T: (int, float)]`.

An operator resolved through a bound or a constraint set keeps its result a
`T` when the operator returns its own operand type (the usual arithmetic
shape, `__add__(self, other: Self) -> Self`), so `a + (b - a) * t` stays a
`T` throughout. Otherwise the declared return type is used.

The other operand has to be one that the bound's dunder takes. An ordering between a `T: A` and an `A`, or between two
parameters bound by `A`, compares both as `A`, with the ordering that `A` declares.

### Structural bounds (`class P(Protocol)`)

A nominal bound (`T: Shape`) admits exactly the classes deriving from `Shape` (a call that binds anything else is a
check error; an empty `[]` for a `list[T]`, a `None` for a `T | None` or no argument at all binds `T` to `Shape`),
which no primitive and no `@value_type` struct ever can.

Where the bound is a generic class (`T: Sequence[Animal]`) and the argument becomes one only by a conversion, the call
binds `T` to what the argument converts to, not to its own type: a fixed tuple binds the `tuple[Animal, ...]`, and a
`range` (for `Sequence[int]`) and a `list[Dog]` bind `Sequence[Animal]` itself. A result of type `T` is then of that type,
where mypy keeps `list[Dog]`. A type argument the program writes itself is not converted: `f[list[Dog]](dogs)` is a check
error, and so is passing on the `S` of an enclosing `[S: Sequence[Dog]]`. A generic class binds a tuple or a `range` the
same way, and keeps `list[Dog]`, since C++ holds a class template to no bound. A **Protocol** bound
says what a type must *have* instead:

```python
class Sortable(Protocol):
    @abstractmethod
    def __lt__(self, other: object) -> bool: ...


class Bag[T: Sortable]:
    items: list[T]

    def smallest(self) -> T:
        best = self.items[0]
        for x in self.items:
            if x < best:      # `<` comes from the bound
                best = x
        return best
```

`Bag[int]`, `Bag[str]`, `Bag[Money]` (a `@value_type` with its own `__lt__`)
and `Bag[Ranked]` (an ordinary class with one) all satisfy it; a class with no
`__lt__` is rejected where it is bound, naming the missing member:

```
error: type argument 'Plain' does not satisfy the bound 'Sortable' of type
       parameter 'T' of 'Bag': it has no '__lt__'
```

Conformance is checked at every site that binds a type argument from a call —
an explicit `f[T](...)`, an inferred call, and a generic constructor
`Bag[Plain](...)` -- and at every annotation that names one (`b: Bag[Plain]`, §2).

A Protocol's `@property` is satisfied by a property or by a plain attribute, as in mypy: the body reads it through the
protocol's `natpy_read_<name>` helper, which each instantiation resolves. A Protocol's plain attribute needs a plain
attribute; a class that declares a property of that name is rejected (`its 'size' is a property, where the Protocol
declares a plain attribute`). A `T` that also admits value types reaches its members through `natpy_member_access`, since
a struct takes `.` where a handle takes `->`.

A protocol is a contract, not a class: it emits no instances (`Sortable()` is
a compile error). A class may name it as a base, and one that has the members of a `@runtime_checkable` protocol is given
it ([runtime-type-info.md §5b](runtime-type-info.md)). A variable, parameter or element whose type is a protocol
(`d: Drawable`, `list[Drawable]`) holds instances of the classes that have it as a base in one of those two ways: a class
that only has the members of a protocol without `@runtime_checkable` is a compile error there, where mypy accepts it.
Codegen turns an operator-shaped
protocol bound into a C++ requires-expression as a backstop —
`requires(const T& a, const T& b) { { a < b }; }` — behind NatPy's own check,
which is the primary diagnostic. The right operand is another `T` where the dunder takes an `object` or the protocol, and
a value of the type it declares otherwise: `__add__(self, o: int)` tests `a + std::declval<const int64_t&>()`. A protocol
member with no operator form contributes nothing to that clause, and neither do `%` (a class has no C++ operator of
Python's meaning) and a comparison with another type (a class has it as a member only).

The body reaches such a member through a runtime helper that each instantiation resolves, since a number computes where a
class has a member to call: `natpy_bound_truediv`/`floordiv`/`mod`/`pow`, `natpy_bound_lt`/`le`/`gt`/`ge` for an ordering
against another type, and `natpy_bound_getitem`.

On a number, `natpy_member_access` gives a `NatpyNumberMembers`, whose members are the dunders a number has: `x.__lt__(3)`
works for `T = int` as for a class. An operator that the Protocol declares to return a `float`
gives one for an `int` too (nullability.md §4.1), and a number whose operator gives a `float` does not satisfy a Protocol
that declares an `int`:

```
error: type argument 'float' does not satisfy the bound 'Mods' of type parameter
       'T' of 'mods': its '__mod__' gives a 'float', where the Protocol declares 'int'
```

A third bound flavor exists that has no PEP 695 spelling at all: a bare plain
`Enum` *parameter annotation* desugars to an implicit type parameter bounded by
that enum kind (value-vs-reference.md §7 point 7). It is checked at every
binding site like the other two, and its C++ backstop is a concept over the
enum struct's own compile-time tag rather than `std::derived_from` — a plain
enum is a flat, base-less value struct, so there is no base to derive from.
`IntEnum`/`StrEnum` need no bound: they erase to `int`/`str`, so a bare one is
already an ordinary primitive slot.

Two things stay unchecked, deliberately:

- A type parameter belonging to a *callee* rather than to this body — the
  `it` of a `lambda it: it.val` handed to `sorted(items, key=...)` is typed
  with `sorted`'s own `T`, which this call site binds but the lambda's body
  does not declare.
- A body marked `@__opaque_body__`
  ([cpp-glue.md](../04-compiler-internals/cpp-glue.md)), the escape hatch for
  a constraint that has no spelling at all — "a `T` whose values compare
  against an int literal", say. No stdlib module needs it today.

A call through the bound may leave out trailing defaulted parameters, which the type argument's own method then fills. It
cannot leave one out ahead of a given argument (`t.draw(n=4)` of a `draw(self, x: int = 1, n: int = 3)`): C++ has to be
told `x`, whose default is the one of the class behind `T` and not the Protocol's, so that is a check error. Through a
nominal bound it works, since an override keeps its base's defaults.

## 4. Interaction with existing features

- **Inheritance.** A generic class can be a base (`class Box[T](object):` is
  redundant). A concrete class can inherit a specific instantiation
  (`class IntBox(Box[int]):`). Cross-module generics work via ordinary
  `#include` (the template header).
- **`isinstance`** targets a specific instantiation, never the unbound
  generic: `isinstance(x, Sequence[int])` is a real run-time NTI test of that
  exact instantiation, `natpy_isa<Sequence<int64_t>>(...)`, whose id mixes
  `Sequence`'s with `int`'s ([runtime-type-info.md §2](runtime-type-info.md)). Bare `isinstance(x, Sequence)` (no `[T]`) is a
  compile-time error for any class with type params.
- **`isinstance` against parameterized generics** is a deliberate, permanent
  divergence from CPython (which raises `TypeError` for any parameterized
  generic in `isinstance()`). A
  parameterized target also **narrows** the checked name inside the `if`
  body, same as a bare-`Name` target (memory-model.md's downcasting
  resolution): `if isinstance(x, Reversible[T]): x.__reversed__()` type-checks
  and lowers to `natpy_downcast_ref<Reversible<T>>(x)` at each narrowed read
  (`checker.cpp`'s `isinstance_facts` and `narrow_read`), not just a boolean test.
- **`@dataclass` equality/hashing** follows ordinary value-type/reference-type
  rules per concrete instantiation.
- **Method-level generics** cannot be `virtual` (C++ constraint). Emit skips
  `virtual` for methods with type params; an abstract or overridden one is dispatched as §4a describes.

### 4a. Generic methods that subclasses override

The visitor pattern needs a method with a type parameter of its own to be dispatched on the object's class:

```python
class Shape(ABC):
    @abstractmethod
    def accept[R](self, v: Visitor[R]) -> R: ...

class Circle(Shape):
    def accept[R](self, v: Visitor[R]) -> R:
        return v.circle(self)
```

The class that declares the method first is its *root*. A root is dispatched when it is abstract, or when a class of its own
module overrides it (`ResolvedFunction::dispatches`, `src/sema/generic_dispatch.h`). `Shape::accept<R>` is then an ordinary
member template that finds the body to run, and each class's body is the template `accept__natpy_impl<R>`:

- **A class of the root's module** answers the virtual `accept__natpy_body()` with its number, and `accept<R>` calls that
  body directly at the caller's `R`: one virtual call and a `switch`, no conversion and no allocation.
- **Any other class** -- one of an importing module, which the root cannot know, or a class template -- is reached through
  the virtual `accept__natpy_erased`, where `R` is `object | None` (or the class bounding it). The arguments are converted
  with the views of [generic-variance.md](../03-semantics/generic-variance.md) and the result is unboxed back to `R`.

So the erased slot must be able to carry the signature, wherever the classes are; anything else is rejected at the
definition:

- a type parameter is unbounded or bounded by a plain class (no Protocol, constraint set, enum or value type);
- a parameter uses it covariantly: `R`, `R | None`, `Visitor[R]` with `R` only returned, `Callable[[int], R]` -- not
  `list[R]` or `Callable[[R], int]`;
- the result is `R`, `R | None`, a fixed tuple of them, or a type without `R` -- not `list[R]`;
- the method has no keyword-only, `*args` or `**kwargs` parameter, no `@overload` and no `yield`;
- an override has the root's signature, up to the names of its type parameters.

A concrete generic method of another module that nothing overrides there has no slot, so overriding it is an error too:
a call through the base class would not reach the override. The builtin abstract collections are
the exception: their `Sequence.index`/`count`, `MutableSequence.remove` and `MutableMapping.update` are templates only to
accept any comparable argument, a redeclaration is allowed and runs where the static type is the class declaring it, and a
call through the abstract base runs the base's own version, which is written over the methods the class does implement. `super().accept(v)` and `Shape.accept(s, v)` call that class's
body directly.

### `type[T]` parameters

A parameter annotated `type[T]` (`def find[T: Node](nodes: list[Node], node_type: type[T]) -> list[T]`) takes a class
as its argument, and `T` is that class's *instances* everywhere else in the signature and body: `list[T]`, `T | None`
and `cast(T, x)` are the instance types, while `isinstance(x, node_type)` tests against the class value. The C++
parameter is the class's nested descriptor, deduced as an extra template parameter `T__desc`, and `T` defaults to the
instance storage type the descriptor names (`natpy_rt/object.h`'s `type_instance_t`). When `T` appears in another
parameter too (`make[E](kind: type[E], fn: Callable[[E], str])`), the call spells both arguments, as C++ could not deduce
`T` from a lambda or a subclass. A method may declare its own
`type[T]` parameter the same way; `isinstance(x, node_type)` does not narrow `x` to `T`, so an instance is recovered
with `cast(T, x)`.

## 5. Explicit call-site type instantiation

A call to a generic free function or method can supply its type
arguments explicitly, `name[T1, ..., Tn](args)`, instead of relying on
inference from the arguments — useful when inference would otherwise land
on the wrong type, or when it cannot infer at all (today: a type parameter
that only appears in a `lambda` argument's return type).

Inference and this spelling produce the *same* emitted call. Whenever the
checker can bind every one of a callee's type parameters from the
arguments, it records them and codegen spells them out —
`first<int64_t>(seq)`, never a bare `first(seq)` left to C++ deduction.
That is what lets an argument bind through a parameter C++ could not deduce
from: a `T | None` parameter (the alias `Nullable<T>`, §7), a generic
parameter nested inside another (`list[Iterable[T]]` taking a literal
`[["a"], ["b"]]`), or an argument that is a *subclass* of the declared
generic (`list[str]` for an `Iterable[T]` parameter, matched through its
base chain). A parameter the checker cannot bind is left to deduction
rather than guessed at:

```python
def first[T](seq: Sequence[T]) -> T:
    return seq[0]

x = first[int](some_seq)           # explicit, same result as inference
groups = groupby[str, str](items, key)  # resolves both K and T explicitly

# Composes with a generic receiver class's own type parameter:
box: Box[int] = Box(5)
y = box.identity[str]("hi")
```

The given type arguments substitute the callee's type parameters
throughout its signature (parameters and return type), including nested
occurrences (`list[Iterable[T]]`), and the call is type-checked and
lowered exactly as an ordinary bound call would be from there. Supplying
the wrong number of type arguments, or subscripting a name that doesn't
name a generic function/method at all, is a compile-time error — distinct
from subscripting a generic *class* to construct it (`Box[int](5)`, §4
above), which is not affected by this mechanism.

An ordinary call with no subscript on the callee is unaffected — inference
runs exactly as it always has.

## 6. Constrained type parameters (`T: (A, B)`)

A type parameter can name a **closed set** of admissible type arguments
instead of a single bound — the PEP 695 spelling of a constrained
`TypeVar("T", A, B)`: the parenthesized set goes where a bound would
(`class KeyFrames[TVal: (float, Vec2)]:`, `def lerp[T: (float, Vec2)](...)`;
CPython parses it as `TypeVar.bound = Tuple(...)`). A parameter is either
bounded or constrained, never both, and every member must resolve to a real
concrete type (an unresolvable member is an ordinary unresolved-name error,
unlike a bound naming a protocol-style abstract name, which is tolerated).

Nothing else about the generic changes. The class or function is still one
C++ template, monomorphized per concrete type argument, and its body is
still checked opaquely against `T` (§3) — the members do not have to share a
base, an interface, or any category: `float` (a primitive) and `Vec2` (a
`@value_type` struct) and a reference class can all sit in one set, since
what has to type-check is each *instantiation's* body against that member,
exactly as C++ evaluates the template. That is what makes an
`a + (b - a) * t`-shaped interpolation over `TVal` work: each member brings
its own `+`/`-`/`*`.

What a constraint set adds is **instantiation-site validation**: every
spelling that binds a concrete type to the parameter is checked for set
membership, and a miss is a source-level compile error naming the set —

```
type argument 'str' is not a member of the constraint set of type parameter
'TVal' of 'KeyFrames' -- must be one of (float, Vec2)
```

- A generic-class subscript in any position — an annotation
  (`k: KeyFrames[str]`), a base class (`class S(KeyFrames[str])`), a
  Subscript-callee constructor (`KeyFrames[str](...)`) — all resolve through
  `types.cpp`'s `resolve_subscript`, the single enforcement point for classes
  (`constrained_type_arg_violation`). This works across modules: the set is
  carried in the defining module's `.ntpi` interface
  (`ResolvedTypeParam::constraints`, `ExternalClassInfo::type_param_constraints`).
- An explicit function/method instantiation (`lerp[int](...)`, §5) is checked
  in `type_of_explicit_generic_call`.
- An inferred free-function call (`lerp(1, 3, 0.5)` binding `T = int` from
  the arguments) is checked in `infer_generic_return_type`.
  An inferred binding that is not itself a member but fits one binds the
  **first member it fits**, mypy's rule for constrained type variables:
  `sum([True, False])` against `sum[T: (int, float)]` instantiates `T = int`
  (the `bool` elements are promoted as the list literal is built, or through
  a variance view for a non-literal `list[bool]`), and returns `2`, not a
  `bool`.
- A type argument that is itself an *enclosing* generic's opaque parameter
  (`class Sub[U: (float, Vec2)](KeyFrames[U]):`) is not judged at the
  source level — only the outer instantiation can decide it, which the C++
  `requires` clause does.

Codegen mirrors the set as a C++20 constraint (§2's table row): each member
is spelled as the storage type a concrete argument substitutes (`double`, a
bare value struct, `NatPy::rt::Ref<C>` for a reference class), so
`std::same_as` compares against exactly what the instantiation site passes.
The clause is a backstop for the residual-type-param case above; the NatPy
diagnostic is the primary, and expected, failure mode.

## 7. Nullability and type parameters (`T | None`)

Nullability **unions**, and a union with itself collapses: `T | None` with
`T = int | None` is `int | None`, not a nested double-optional. That is
Python's own rule (`Optional[Optional[int]]` *is* `Optional[int]`), and it is
what makes a collection of nullable values work — `Box[int | None]`,
`list[X | None]`, `Iterable[X | None]` all name a `T` that is itself nullable.

The checker applies the union in one place, when a type argument is
substituted into a slot (`substitute_resolved_type_with_params`, checker.cpp),
at every depth: a bare `T`, a nested `list[T | None]`, a receiver-substituted
field, a generic alias's own value.

Codegen spells the result with one runtime alias (object.h):

```cpp
template <typename T> struct nullable_of              { using type = std::optional<T>; };
template <typename U> struct nullable_of<Ref<U>>      { using type = NullableRef<U>; };
template <typename U> struct nullable_of<NullableRef<U>>   { using type = NullableRef<U>; };
template <typename U> struct nullable_of<std::optional<U>> { using type = std::optional<U>; };
template <typename T> using Nullable = typename nullable_of<T>::type;
```

`Nullable<T>` is idempotent, so the collapse holds in C++ too, and it names
exactly the storage the concrete category already uses — a generic signature
and a concrete one agree on the ABI with no bridging helper at the call site.

```python
class Box[T]:
    items: list[T]
    first: T | None

    def find(self, item: T) -> T | None:
        for x in self.items:
            if x == item:
                return x
        return None

    def get_or(self, i: int, fallback: T | None) -> T:
        if fallback is not None:
            return fallback
        return self.items[i]
```

```cpp
template <typename T>
class Box : virtual public NatPy::rt::object {
public:
    NatPy::rt::Ref<NatPy::builtins::list<T>> items;
    NatPy::rt::Nullable<T> first;

    virtual NatPy::rt::Nullable<T> find(T item) {
        for (T x : *this->items) {
            if (NatPy::rt::PythonEquator{}(x, item)) {
                return x;
            }
        }
        return NatPy::rt::natpy_none;
    }

    virtual T get_or(int64_t i, NatPy::rt::Nullable<T> fallback) {
        if (!NatPy::rt::natpy_is_none(fallback)) {
            return NatPy::rt::natpy_unwrap(fallback);
        }
        return this->items->getitem(i);
    }
};
```

At an instantiation, `Nullable<T>` resolves and the call site sees ordinary
concrete storage — `Box<int64_t>::find` returns `std::optional<int64_t>`,
`Box<Ref<X>>::find` returns `NullableRef<X>`, and `Box<std::optional<int64_t>>`
(that is, `Box[int | None]`) returns `std::optional<int64_t>` again, collapsed.

Four helpers make a generic body compile for *every* substitution, including
the ones where `T` is not nullable at all (object.h):

| Written | Emitted | Why |
|---------|---------|-----|
| `None` bound to a `T`/`T \| None` slot | `NatPy::rt::natpy_none` | converts to whichever storage `T` turns out to be |
| `x is None` on a `T`-typed value | `NatPy::rt::natpy_is_none(x)` | a non-nullable `T` can still substitute to a nullable type (`Box[int \| None]`), so this cannot fold at definition time; the non-nullable overload folds it at instantiation |
| the narrowed value after `if x is not None:` | `NatPy::rt::natpy_unwrap(x)` | one spelling for `std::optional`'s `*`, `NullableRef`'s unchecked unwrap, and a non-nullable `T` |
| a `T`-typed value into an `object` slot | `NatPy::rt::natpy_param_to_object(x)` | boxes a value, upcasts a handle; for a nullable `T` its None fits an `object \| None` slot and raises `NullPointerException` at an `object` one |

`==`/`!=` with an opaque operand lower to `NatPy::rt::PythonEquator{}(a, b)`
rather than a raw C++ `==`: that is the same structural dispatch
`list[T].index`/`in` already use, and it folds to the primitive `==` for an
`int`/`float`/`str` substitution.

A generic alias carries its own `| None` through instantiation:
`type Maybe[T] = T | None` makes `Maybe[int]` exactly `int | None` and
`Maybe[T]` (inside another generic body) exactly `Nullable<T>`.

### 7a. `None` as a type argument

A type argument of `None` — written (`Future[None]`, `list[None]`, `Box[None]`) or
bound by a `-> None` callable's result — is **`builtins._NoneType`**, a
field-less `@value_type` that stands for the value `None`: its instances are all
equal, falsy, print as `None`, and `is None`/`== None` on one is `True`. A
`None` literal converts to it. `Callable[..., None]`, `Generator[..., None,
None]`, `Optional`/`Union` and the other typing forms keep their own `None`: a type
parameter bound to a whole `Callable[[...], None]` (`list.index[U](value: U)`
given a `-> None` callback) is that callable type, not a `_NoneType`-returning
one, so the argument is passed as it is and keeps its identity.

A `-> None` callable passed for a `Callable[[...], R]` parameter (a `-> None`
function, or a lambda whose body is a `-> None` call) binds `R` to `_NoneType`,
and is adapted at the argument (`NatPy::rt::natpy_returning<_NoneType>(f)`,
`object.h`) to return `_NoneType()` after running, so the generic body calls it
as it calls any other `Callable[[...], R]`:

```python
def run[R](fn: Callable[[], R]) -> list[R]:
    return [fn()]

run(lambda: show(7))    # list[None]; prints [None], as CPython does
```

So does a `None` that alone says what a parameter is: `Box(None)` is a `Box[None]`.

A `_NoneType` value is not a `T | None`: `is None` on one is a constant, not a
narrowing test.

## Open design questions

- **Structural conformance is by member name, not by signature.** A type
  argument satisfies a Protocol bound when it *has* a member of each declared
  name; the parameter and return types of that member are not compared
  against the protocol's. A mismatch there still fails, as a C++
  instantiation error rather than a NatPy one.
- **A bound in an annotation position is only checked by the emitted C++
  constraint** (`b: Bag[Plain]` as a field/parameter type, or a base class).
  The three call-shaped binding sites are checked at the source level.
- **Build cost of template proliferation.** Per-instantiation compilation cost
  is ordinary C++ template behavior. Not expected to be blocking at v1 scale,
  but unconformed by a dedicated fixture.

## See also

- [value-vs-reference.md](value-vs-reference.md) — the Value/Reference
  category split a concrete substitution resolves to.
- [classes-inheritance.md](classes-inheritance.md) — single inheritance,
  `@dataclass`, virtual `object`.
- [../02-runtime-library/tuple.md](../02-runtime-library/tuple.md) — the other
  generic mechanism (per-shape codegen synthesis).
- [../03-semantics/type-aliases.md](../03-semantics/type-aliases.md) — the
  other purely-compile-time-erased construct.
