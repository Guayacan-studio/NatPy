# Value Types vs. Reference Types

> The foundational architectural split between stack/inline value types and
> heap-allocated, reference-counted reference types.

NatPy's type checker categorizes every type into one of two categories. This
split mirrors the design of modern runtimes like C#, Swift, and Mojo.

## 1. The two categories

- **Value Types** (`int`, `float`, `bool`, `std::optional<T>`): passed by copy
  or `const T&`, allocated directly on the stack or inline inside arrays and
  objects. They carry **zero reference-counting overhead**.
- **Reference Types** (`Ref<T>`, `NullableRef<T>`): passed by copying the
  lightweight pointer wrapper, which increments/decrements the intrusive
  reference counter. They are **always allocated on the heap** and inherit from
  `object` (see [memory-model.md](memory-model.md)).

## 2. `@value_type` dataclasses

A standard class or plain `@dataclasses.dataclass` is a **reference type** (inherits from
`object`, accessed via `Ref<T>`). A `frozen` dataclass annotated with
`@natpy.value_type` is instead a pure value type: a flat C++ `struct` with no virtual
table and no refcount, and it does **not** inherit from C++ `object`.

Because value types are immutable, copying them on the stack mimics Python's
reference semantics observationally — a copy of a frozen object is
indistinguishable from a reference to it.

### Why value types stay flat

NatPy enforces **single inheritance** for dataclasses and requires that a
`@value_type` only inherit from another `@value_type`. Removing virtual methods
ensures the struct remains a **trivially copyable standard-layout type**, so it
fits within CPU registers or cache lines.

```python
from dataclasses import dataclass
from natpy import value_type

# Python (NatPy source)
@dataclass(frozen=True)
@value_type
class Point2D:
    x: float
    y: float

@dataclass(frozen=True)
@value_type
class Point3D(Point2D):
    z: float
```

```cpp
// C++ (emitted)
#include <type_traits>

// Flattened stack-allocated value type.
struct Point2D {
    double x; // Native 64-bit primitive double.
    double y;

    // Generated constructor.
    Point2D(double x_val, double y_val) : x(x_val), y(y_val) {}
};

// Single inheritance preserves sequential memory layout.
struct Point3D : public Point2D {
    double z;

    // Generated constructor routing to base.
    Point3D(double x_val, double y_val, double z_val)
        : Point2D(x_val, y_val), z(z_val) {}
};

// Compile-time sanity checks injected by the compiler framework.
static_assert(std::is_standard_layout_v<Point3D>,
              "Optimization breach: value_type must remain standard C-layout!");
static_assert(!std::is_polymorphic_v<Point3D>,
              "Optimization breach: value_type must not contain virtual functions!");
```

`Point3D` is a single contiguous block of 24 bytes (3 × 8-byte doubles) — no
vtable pointer, no refcount.

The `is_standard_layout_v` assertion is emitted only where C++ actually gives the
struct a standard layout (`value_type_is_standard_layout`, [primitives.md
§4.1](primitives.md), which also gates `cython.offsetof`): not when a base and a
subclass both declare fields, as `Point2D`/`Point3D` do, and not when a field
stores a fixed tuple of two or more slots (`pair: tuple[int, int]` is a
`std::tuple<int64_t, int64_t>`, which no C++ library lays out as standard-layout) or a `Callable`.
Such a struct is otherwise an ordinary value type -- flat, copied, compared,
hashed and printed like any other; `!is_polymorphic_v` is asserted always.

A value type cannot hold itself -- in a field, a `T | None`, a tuple, its base or a value type it holds -- because the
instance would have no finite size: a compile error. A `list` of it, or a class with a field of it, holds a reference.

A value type's methods are `const` members: they run on the value read-only.
Assigning, augmenting or deleting `self.<field>` anywhere but `__init__` is a
compile error, even on a non-frozen `@value_type` -- the value a method is
called on may be a copy of a list element or a field that CPython would mutate
in place, so the write has no faithful meaning; a method returns a new value
instead (`dataclasses.replace(self, ...)`). A non-frozen value type's fields can
still be assigned from outside (`k.at = (1, 2)` on a local `k`). For the same
reason, a `cython.libcpp` field of `self` cannot be used through an operation C++
offers only on a non-const object (`self.items.push_back(x)`, `self.items.data()`,
`self.items[0] = x`, `cython.address(self.items)`: [primitives.md §3](primitives.md));
its read-only accessors (`size()`, `self.items[0]`) are fine, and a method that
needs the rest copies the field into a local first (`v = self.items`).

## 2a. A user-authored `__init__` on a value type

A `@value_type` that declares no `__init__` gets exactly one constructor: the mechanical one
over its declared fields in declaration order (`timedelta(int64_t us)` for a
one-field `timedelta`). This is why the stdlib value types historically
exposed `.new(...)` classmethod factories instead of a real
`timedelta(days=1, hours=2)` call — Cython could not give a flat value type
an arbitrary CPython-shaped constructor.

NatPy can. A `@value_type` class that declares its own
`def __init__(self, ...) -> None` -- a plain one, or a `@dataclass`, whatever
its `init=` says, since a class's own `__init__` wins over the generated one in
CPython too:

- **suppresses** the mechanical field constructor entirely (there is exactly
  one constructor);
- emits that `__init__` as the C++ struct's real constructor — an arbitrary
  positional + keyword signature with **native C++ default arguments** for
  the Python parameter defaults;
- lowers the `__init__` body like any other method body: `self.field = expr`
  becomes `this->field = expr;`. Value-type fields stay **plain, non-`const`
  members** (frozen-ness is enforced by the absence of setters, not by
  `const`), so body assignment in the constructor is well-formed. The body
  must assign every field that has no in-struct default on every path, as a
  reference class's does (classes-inheritance.md §4a);
- calls the base's constructor where `super().__init__(...)` stands: as the
  first statement it is the base's own initializer, `Base(args)`; anywhere else
  (after a local, in a branch) the base starts empty and the call is a store,
  `static_cast<Base&>(*this) = Base(args)`. The base is always a dataclass, since
  a value type cannot override an `__init__` its base declares.

An `__init__` with a union parameter or overloads is one constructor per
signature, and a generic value type's is defined in the header.

```python
from dataclasses import dataclass
from natpy import value_type

@dataclass(frozen=True, init=False)
@value_type
class timedelta:
    us: int  # single stored field

    def __init__(self, days: float = 0.0, seconds: float = 0.0,
                 microseconds: float = 0.0) -> None:
        self.us = round(days * 86_400_000_000.0
                        + seconds * 1_000_000.0 + microseconds)
```

```cpp
struct timedelta {
    int64_t us;                                   // plain, non-const
    timedelta(double days = 0.0, double seconds = 0.0,
              double microseconds = 0.0);         // the user __init__
    // ...auto-derived operator==, operator<=>, __hash__ still come from the
    //    field list, unchanged.
};
// out-of-line in the .cpp:
timedelta::timedelta(double days, double seconds, double microseconds) {
    this->us = /* round(...) */;
}
```

A user-defined constructor does **not** break `std::is_standard_layout_v` or
`!std::is_polymorphic_v`, and does **not** delete the implicit copy/move
constructor pass-by-value relies on — the static asserts still hold.

Rules and interactions:

- **`init=False` with no `__init__` is a compile error** — it would leave the
  struct with no constructor at all.
- `order=True` / `eq` / the auto `__hash__` are unchanged — still generated
  from the declared field list.
- An **internal raw construction path** (needed when the public constructor
  no longer takes the storage field directly — e.g. `timedelta`'s
  arithmetic dunders building a result from a raw microsecond count) is
  spelled as a `__emit_cpp__` **static factory** on the struct (an
  unambiguous static member, never a second constructor overload), reached
  from stdlib Python through a one-line module-private helper. See
  `runtime/python/natpy_stdlib/datetime.py` for the worked example across
  `timedelta` / `date` / `datetime`.

## 2b. `@property` getters on a value type

A `@value_type` struct can carry **getter-only** `@property` accessors, just
like a reference class (full lowering table in
[classes-inheritance.md §7](classes-inheritance.md)). The getter is a
non-virtual `const` member function, so
`std::is_standard_layout_v` / `!std::is_polymorphic_v` still hold. Bare
`v.year` (no call) invokes the getter on the struct **by value** —
`v.__natpy_get_year()`, no `Ref<>` indirection. It composes with
`@dataclass(init=False)` + a custom `__init__`, with `order`/`eq`/auto
`__hash__`, and with `@value_type` inheritance (a value-type base's property
is visible on a derived value type).

A `@value_type` is frozen, so a `@property` **setter** or **deleter** on one
is a compile error. To change one field of a value, build a new one with
`dataclasses.replace(row, field=...)` ([dataclasses.md §5](dataclasses.md)),
for example `rows[i] = replace(rows[i], color=c)`. The class-level `_Property<I, V, S>` descriptor object and
the static `type(v).year` / `T.year.fget(v)` form are **not** available on a
value type (the descriptor round-trips the instance through
`natpy_cast_object`, which needs `I` to be a `Ref<>` to an `object`
subclass) — read the property on an instance. The stdlib `datetime`
(`d.year`, `td.days`, `dt.microsecond`, ...) and `uuid` (`u.hex`, `u.urn`,
`u.version`, `u.variant`) types use this.

## 2c. Assigning a field

A `@value_type` that is not `frozen` lets its fields be assigned, where the value lives: a variable (`p.x = 1`), a
field of an object or of another value (`h.p.x += 1`), an element of a `list` or a value of a `dict` (`ps[0].x = 30`,
which reaches the element in its container, `natpy_slot`, instead of a copy). Any other expression -- a call, a
property, a class's own `__getitem__` -- hands out a copy, and assigning a field of it is a compile error. A copy is a
value of its own: `p = ps[0]` followed by `p.x = 1` leaves `ps` alone, where CPython's `p` is the element.

A value type cannot hold a value of its own type, directly, through another value type, as `V | None` or in a fixed-length
tuple (a compile error): it would have no finite size. A `list[V]` field may.

## 3. Nullable value types — `std::optional<T>`

Because value types do not inherit from `object`, the syntax
`int | None` (or `Point2D | None`) maps directly to C++'s stack-allocated
`std::optional<T>`. This bypasses heap allocation and reference counting for raw
types entirely, keeping data within contiguous CPU cache lines.

```python
# Python (NatPy source)
def handle(x: int | None):
    if x is not None:
        print(x)
```

```cpp
// C++ (emitted)
void handle(std::optional<int64_t> x) {
    if (x.has_value()) {
        std::cout << x.value() << "\n";
    }
}
```

## 4. Argument passing strategy

NatPy chooses the passing convention at code-generation time based on the
category of the argument. This is applied automatically; users never annotate it.

```python
# Python (NatPy source)
def evaluate(token: UserToken) -> bool:   # UserToken is a @value_type dataclass
    return token.id > 1000
```

```cpp
// C++ (emitted) — pass-by-const-reference eliminates copying costs entirely.
bool evaluate(const UserToken& token) {
    return token.id > 1000;
}
```

| Argument category | User syntax | Generated C++ parameter | Performance |
|---|---|---|---|
| Primitives | `x: int` | `int64_t x` | Passed in CPU registers. |
| Standard reference types | `obj: MyClass` | `Ref<MyClass> obj` | 8-byte handle; bumps atomic refcount. |
| Nullable reference types | `obj: MyClass \| None` | `NullableRef<MyClass> obj` | 8-byte handle, may be null. |
| Borrowed reference parameter | `obj: MyClass` (free fn / `@staticmethod`, read-only) | `MyClass* obj` | Non-owning `T*`, **no +1/−1** — chosen by the S5.5 ownership analysis when a free function or `@staticmethod` only dereferences its argument ([refcount-elision.md](../04-compiler-internals/refcount-elision.md)); `-fno-refcount-opt` reverts to `Ref<MyClass>`. |
| `@value_type` dataclasses | `token: UserToken` | `const UserToken& token` | Zero-copy const reference (§4a). |
| Fixed tuples | `t: tuple[float, float, float]` | `const std::tuple<double, double, double>& t` | Zero-copy const reference (§4a). |
| Nullable value types | `x: int \| None` | `std::optional<int64_t> x` | Passed natively on the stack. |

Rationale: reference types are already cheap to pass by value (copying an 8-byte
`Ref<T>` just bumps a counter), but copying a multi-field value type or tuple copies all
its bytes — so they are emitted as `const T&`.

### 4a. Aggregate parameters: always `const T&`

A parameter whose type is a fixed tuple (`tuple[A, B, C]`, `std::tuple<...>`; never the
variable-length `tuple[T, ...]`, a `Ref`) or a `@value_type` (an enum included) is **always**
`const T&`, whatever its size. The rule reads the type and nothing else: what the body does
never changes the signature, so a function's exported C++ signature -- its header, its
`.ntpi` (format 34), the address `overload_pointer` / a `Callable` takes, a virtual slot every
override must match -- is the same however the body is later edited. It applies to free
functions, methods, `@staticmethod`/`@classmethod`s, constructors (`__init__`) and every
`@overload` arm; S4 stamps it on `ResolvedParam::passing` once every class is resolved
(`assign_aggregate_param_passing`, `sema/interface.cpp`).

Why: on arm64 and x86-64 an aggregate over 16 bytes passed by value travels as a pointer to a
copy the *caller* makes, and the copy stays even when the callee is defined in the same unit
and LLVM proves it `readonly nocapture` -- one `memcpy` per call the inliner leaves alone. A
5-body n-body step passing a 280-byte `tuple[Body, Body, Body, Body, Body]` five times went from
2.26 s to 1.66 s on an M4 Max by this convention alone. Inlining decisions are left to Clang.

Python sees value semantics regardless, because two copies are made where -- and only where --
a `const T&` could otherwise show it is a reference:

- **The callee copies what it writes.** A parameter the body reassigns (`t = ...`, `t += ...`,
  `for t in ...`, a walrus), writes through (`p.x = v`, `p.a.b += v`, `del p.x` on a non-frozen
  `@value_type`), rebinds in an unpacking target (`a, b = b, a`) or uses through an operation C++
  offers only on a non-const object (a `cython.libcpp` container method such as `v.push_back(x)`,
  `v.data()` or `m[k]` on it or on a chain rooted at it, `cython.address(p)`:
  [primitives.md §3](primitives.md)) is copied once, on entry,
  into a mutable local the body uses instead (`T p__reassigned = p;`,
  `emit_reassigned_param_shadow_prologue`); the caller never sees the write. The writes are
  decided in the outline (`Param::is_reassigned_in_body` / `is_mutated_in_body`), the non-const
  native uses by the checker, which knows the receiver's type
  (`TypedFunctionBody::native_mutable_params`); both inside the function, so the signature is
  untouched.
- **The caller copies what the call could change.** An argument is bound as is only when the
  call cannot modify it while it runs: a prvalue (a call's result, a constructor, a tuple
  display, a literal, an operator result) or a variable of the calling frame (a local or
  parameter, or one a closure captured by value), unless a walrus among the same call's
  arguments rebinds it. Anything else -- a module variable (one declared `global` included), a
  field (`self.f`, `obj.f`), a container element (`xs[i]` is a reference into the list's
  storage, which the callee might grow), a value a `cython.libcpp` accessor returns by
  reference -- is passed as `NatPy::rt::natpy_copy(arg)`, a prvalue that lives until the
  full-expression ends (`const_ref_arg_is_stable`, `emit_source.cpp`). A read already pinned by
  store effects ([store-effects.md](../04-compiler-internals/store-effects.md)) is that copy.
  `nonlocal` rebinding is a compile error ([control-flow.md §2](../03-semantics/control-flow.md)),
  so a captured local is always stable.

Exceptions, each dictated by C++ rather than by a body:

- **A generator** takes its aggregates by value: its coroutine starts suspended and outlives
  the call that created it, so a reference to the caller's temporary would dangle.
- **An override of a generic base's bare `T` slot** (`class BodySink(Sink[Body])` overriding
  `def put(self, v: T)`) takes the concrete type by value, as the base's `T v` does -- otherwise
  it would not be a C++ override.
- **An erased enum** (`IntEnum`/`StrEnum`) is its underlying `int64_t` / `Ref<str>` (§7).
- **Out of scope**: a type parameter `T` itself (the template's own by-value `T`), a nullable
  aggregate (`tuple[...] | None`, `Body | None`: `std::optional`), a synthesized dataclass
  constructor's parameters (they are sinks of the fields), and lambdas and nested `def`s,
  whose `Function` signatures are their own ([control-flow.md §2a](../03-semantics/control-flow.md)).
  A `__emit_cpp__` body sees its aggregate parameters as `const T&` like any other body; glue
  that needs to modify one copies it.

The caller's rule is the same wherever a user dunder receives the argument through an
operator rather than a call: a binary operator, forward or reflected (`a + G` binds `G` to
`__add__`'s `other`, `G + a` to `__radd__`'s), an augmented assignment (`a += self.v`: the
in-place dunder, or the binary one it falls back to), an ordering comparison decided by a
class's own dunder (`a < G`, `3 < a` through the reflected `__gt__`), `in` (`G in a`:
`__contains__`'s item), a subscript read, store or delete (`a[self.key]`, `a[k] = self.v`,
`del a[G]`), a property setter (`o.p = o.q`) and `__call__`. Each binds its operand to the
dunder's `const T&` parameter with `natpy_copy` exactly when an ordinary call would
(`copy_unstable_dunder_arg`, `emit_source.cpp`); a parameter the dunder takes by value (a
generic `T`, an `object`) needs no copy of its own.

**The receiver is never copied -- a design decision.** A `@value_type` method runs on the object it is called
on, as `this`, even when that object is a module variable, a field or a container element that the method could
change while it runs. Take `G.step()` where `step` rebinds `G` (`global G; G = Body(...)`) and then reads
`self.x`. CPython's `self` is still the old value, so it reads the old `x`. NatPy's `this` is `G` itself, so it
reads the new one. The same holds for `self.pos.moved()` when `moved` writes `self.pos` of the owner through
another reference. Copying the receiver the way §4a copies arguments would put a copy of the whole value in front
of every method call on a field or a global (`self.pos.length()`, `body.vel.scaled(dt)`). That is the most common
call shape in numeric and game code, and the copy is paid even when nothing aliases. When fidelity and speed
conflict like this, NatPy picks speed and documents it here. A method that must see its receiver as it was at the
call copies it first (`v = G; v.step()`).

## 5. Collection layouts benefit from the split

This unified design lets collection layers reach flat memory efficiency. Arrays
of frozen value dataclasses become completely flat arrays of pure structures,
avoiding all pointer chasing.

```python
# Python (NatPy source)
from dataclasses import dataclass

@dataclass
class UserSession:          # standard mutable reference type
    username: str

mesh_points:    list[Point3D]         = list()  # flat array of 24-byte structs
boundary_points: list[Point2D | None] = list()  # flat array of optionals
active_users:   list[UserSession]     = list()  # array of pointers
```

```cpp
// C++ (emitted)
// 1. Array of raw structures: [ [x,y,z], [x,y,z], [x,y,z] ]
NatPy::builtins::list<Point3D> mesh_points = natpy_make_ref<NatPy::builtins::list<Point3D>>();

// 2. Array of optionals: [ [x,y,bool], [x,y,bool] ]
NatPy::builtins::list<std::optional<Point2D>> boundary_points =
    natpy_make_ref<NatPy::builtins::list<std::optional<Point2D>>>();

// 3. Array of intrusive smart pointer references: [ 64-bit ptr, 64-bit ptr ]
NatPy::builtins::list<Ref<UserSession>> active_users =
    natpy_make_ref<NatPy::builtins::list<Ref<UserSession>>>();
```

### Equality of a value type without `__eq__`

A `@value_type` compares with `==` only through an `__eq__` — its own, or the
one `@dataclass(frozen=True)` synthesizes (`eq=True`, the default). Without one,
CPython would compare by identity, and a copied value has no identity, so a
direct `==`/`!=` between two such values is a compile error naming the fix.
Inside a container the value still stores, indexes and iterates normally, and the
equality behind `in`/`count()`/`index()` matches nothing — what identity gives
CPython for two distinct objects (`PythonEquator`'s Overload G2, `collections.h`).

## 6. Boxing value types to `object`

Value types are flat C++ structs with no refcount and no `object` base. But
Python's object model treats *everything* as an `object`: an `int` can be
appended to a `list[object]`, passed to a parameter typed `o: object`, or stored
in a field whose declared type is `object`. To preserve that observable OOP
semantics without forcing every value type to carry a vtable, NatPy boxes value
types on demand — the same strategy C# uses for its value types.

Boxing is **structural and lazy**: the value type keeps its flat layout
everywhere it is used at its concrete type. Only when a value flows into an
`object`-typed slot does the compiler emit a `natpy_box(...)` call that wraps it in a
reference-counted `Boxed<T>` (which *does* inherit `object`). This covers every
`object` boundary uniformly — call arguments, assignments, `list[object]` /
`dict[str, object]` elements, return values, and a primitive literal *default*
on a parameter typed `object` or `object | None` (`def f(x: object = 0)` emits
`Ref<object> x = natpy_box<int64_t>(0)`); `= None` stays the bare null spelling. Unboxing is
explicit — real `typing.cast(T, o)` (type first, matching CPython's own
argument order — recognized by the compiler as a bare-name intrinsic
regardless of which module it was imported from, checker.cpp's
`type_of_call`) — and is type-checked at runtime so a wrong cast surfaces as
a `ValueError` rather than undefined memory access. However, note that
`typing.cast` can be used to cast between reference types too.

**A nullable value boxes what it holds.** An `int | None`, `tuple[...] | None`,
`Callable[...] | None` or nullable `@value_type` is a `std::optional` in C++; into
an `object | None` slot a present value is boxed as its own type and `None`
becomes the null handle, so `o is None` answers as in CPython. The optional itself
is never boxed (`natpy_box` refuses one at compile time). `cast(T | None, o)` is
the reverse: `None` stays `None`, anything else is checked as `cast(T, o)`. A
literal `None` cast to a non-nullable `T` is a compile error.

**Sequence-shaped values are boxed as the sequence they are.** A fixed tuple
held as `object` becomes the `tuple[J, ...]` it converts to in any `Iterable`
slot (J: the slots' shared type, else `object`; tuple.md §6), and a `range`
becomes its `_RangeSequence` view (builtins.md §3a). Either one therefore
answers `isinstance(o, Iterable[J])`/`Sequence[J]`, while still reporting
`tuple`/`range` as its class name and repr. Reading one back --
`cast(tuple[int, str], o)`, `cast(range, o)`, or the narrowing after
`isinstance(o, tuple[int, str])`/`isinstance(o, range)` -- accepts either
representation (a fixed-tuple target is rebuilt item by item and checked per
item), and `==`, `hash()` and `in` compare such tuples by their items whatever
shape each side is held in.

See [memory-model.md §5](memory-model.md) for the `Boxed<T>`, `box`, and
`unbox` runtime signatures and their C++ reference implementations.

```python
# Python (NatPy source)
from typing import cast
from dataclasses import dataclass
from natpy import value_type

@dataclass(frozen=True)
@value_type
class Point:
    x: float
    y: float

def consume(o: object) -> None:
    print(o)

mixed: list[object] = list()
mixed.append(5)            # int boxes implicitly into object
mixed.append(Point(1.0, 2.0))  # Point boxes implicitly into object

consume(42)                # implicit box at the call site

p = cast(Point, mixed[1])  # explicit unbox; raises ValueError if the box holds no Point
print(p.x)
```

```cpp
// C++ (emitted) — Equivalent inside the module's namespace NatPy::<module> { ... }.
// `Point` stays a flat struct (no refcount, no vtable):
struct Point {
    double x;
    double y;
    Point(double x_val, double y_val) : x(x_val), y(y_val) {}
};

void consume(Ref<object> o) {
    // print(o) routes through object's dispatch / string conversion.
    std::cout << o << "\n";
}

/* for simplification we are assuming: 
template<typename T> using list = NatPy::builtins::list<T>;
template<typename T> using box = NatPy::rt::natpy_box<T>;
template<typename T> using unbox = NatPy::rt::natpy_unbox<T>;
template <typename T> using Ref = NatPy::rt::Ref<T>;
template <typename T> using Ref = NatPy::rt::natpy_make_ref<T>;
*/

// list[object] -> Ref<list<Ref<object>>>.
Ref<list<Ref<object>>> mixed = natpy_make_ref<list<Ref<object>>>();

// 1. 'mixed.append(5)' -> 5 is boxed to Boxed<int64_t> on the way in.
mixed->append(natpy_box(static_cast<int64_t>(5)));

// 2. 'mixed.append(Point(1.0, 2.0))' -> Point is boxed on the way in.
mixed->append(natpy_box(Point(1.0, 2.0)));

// 3. 'consume(42)' -> implicit box at the call site.
consume(natpy_box(static_cast<int64_t>(42)));

// 4. 'cast(Point, mixed[1])' -> runtime type-checked unbox.
Point p = natpy_unbox<Point>(mixed->get(1));   // ValueError unless the object is exactly a Boxed<Point>
std::cout << p.x << "\n";
```

Notes and observable semantics:

- **Cost model.** Each box is one heap allocation plus the intrusive refcount
  bump; each `cast` is one NTI exact-class test (a virtual call, one load and a
  compare against `Point`'s constant id, [runtime-type-info.md §5](runtime-type-info.md)).
  The codegen emits
  them only at `object` boundaries — a tight loop over `list[int]` never boxes,
  only `list[object]` does.
- **Identity of a boxed value** is the identity of the *box*, not the value
  inside: two `natpy_box(5)` expressions yield two distinct `Ref<object>`. That
  matches C# boxing and avoids the refcounting ambiguity of "is this the same
  int?". Equality over boxed operands is routed on the static target type: when
  both sides are statically the same concrete value type (e.g. both `int`),
  the compiler unboxes and compares by value; when both sides are statically
  `object`, the comparison dispatches to the operand's `__eq__` (identity by
  default, see [operators-dunders.md](../03-semantics/operators-dunders.md));
  when one side is statically `object` and the other a concrete value type,
  `==` compares with what the object holds, as Python does (`natpy_py_eq`): `o == 5`
  is `True` for a boxed `5`, `5.0` or an object whose `__eq__` says so. Ordering such a
  pair is a compile-time error: `cast` first.
- **No virtual dispatch over the value.** A boxed `Point` is an `object`, but
  it carries no vtable for `Point`'s own methods — to call `Point.something`
  you `cast` it back to `Point` first. Inheritance and dispatch stay on the
  reference-type side of the split. **The one exception is
  stringification**: `repr(o)`/`str(o)`/`print(o)` on an `object`-typed slot
  do dispatch at runtime to the boxed value's own `__repr__`/`__str__` (the
  `print(o)` line in the example above prints `42`, exactly as CPython does),
  because `Boxed<T>` supplies its own entries for the stringification
  dispatch `object` declares for the purpose (its `NatpyDynOps` table,
  [runtime-type-info.md §3a](runtime-type-info.md)) — see
  [memory-model.md §5](memory-model.md). A reference instance with no
  `__repr__`/`__str__` of its own reaches `object`'s default implementation
  there, CPython's `<module.ClassName object at 0x...>`. That hook is
  deliberately the *only* such member: it is what makes `print` of an
  `object` observable-equivalent to CPython, and widening it to arbitrary
  methods would mean giving every value type a vtable, which is exactly what
  this split exists to avoid.
- **Nullability composes.** `object | None` lowers to `NullableRef<object>`; a
  value type boxed into a nullable slot simply goes through the same `box`
  helper, producing `Ref<object>` decaying to `NullableRef<object>`.
- **Why a runtime wrapper rather than an autogenerated per-value-type class.**
  A single generic `Boxed<T>` template keeps the runtime library small (one
  generic type whose NTI id is the boxed type's own), lets the compiler emit
  uniform `box`/`unbox` calls independent of `T`, and keeps the box's class
  test a single compare. Per-value-type generated classes would multiply the generated
  symbols and complicate cross-module `cast`s.

## 7. Enum types

NatPy's `enum.Enum` is a value type, so it is stack-allocated and passed by `const T&`. 
It is also boxed when flowing into an `object`-typed slot, and unboxed via `cast` when flowing back out. 

Calling the class with a member's value (`Color("my_red")`, or `Priority(2)` for an int-valued
`Enum`) looks the member up and raises `ValueError` for a value no member carries. Members are
singletons, so `is` between two members compares the members. A member that repeats an earlier
member's value -- an alias in CPython -- is not supported on a plain `Enum` and is rejected;
on an `IntEnum` or `StrEnum` it is one, which iterating the class skips, and `@enum.unique` rejects it there too.

Lowering an enum type happens like this:

```python
from enum import Enum
class Color(Enum):
    RED = "my_red"
    GREEN = "my_green"
    BLUE = "my_blue"

    def my_mtd(self) -> str:
        return self.name
```

`name` and `value` are `@property`-style getters, so they follow the same
renaming rule as any other property
([classes-inheritance.md §7](classes-inheritance.md)): `__natpy_get_value()` /
`__natpy_get_name()`. An enum is a value type, so, as for any value type, no
`_Property` descriptor (`__prop_<name>()` accessor) is emitted for them:
read them on a member.

```cpp
// final: enum classes cannot be subclassed.
class Color final {
public:
    enum class Value : int64_t {
        RED,
        GREEN,
        BLUE
    };

    constexpr Color(Value value) : _value(value) {}
    
    // constructor from enum value
    explicit Color(Ref<str> value) { 
        if (value == NatPy::rt::StaticStr{"my_red", 6, 6}) {
            _value = Value::RED;
        } else if (value == NatPy::rt::StaticStr{"my_green", 8, 8}) {
            _value = Value::GREEN;
        } else if (value == NatPy::rt::StaticStr{"my_blue", 7, 7}) {
            _value = Value::BLUE;
        } else {
            throw NatPy::builtins::ValueError("Invalid enum value");
        }
    }
    
    // in this case NatPy determined the enum values all are the same type (`str` type).
    // otherwise it would have been Ref<object> and the actual values would have been boxed.
    // value is emitted as a property getter, per classes-inheritance.md §7 naming.
    Ref<str> __natpy_get_value() const {
        switch (_value) {
            case Value::RED:   return natpy_make_ref<str>(NatPy::rt::StaticStr{"my_red", 6, 6});
            case Value::GREEN: return natpy_make_ref<str>(NatPy::rt::StaticStr{"my_green", 8, 8});
            case Value::BLUE:  return natpy_make_ref<str>(NatPy::rt::StaticStr{"my_blue", 7, 7});
        }
        std::unreachable();
    }

    // name is emitted as a property getter, per classes-inheritance.md §7 naming.
    constexpr std::string_view __natpy_get_name() const {
        switch (_value) {
            case Value::RED:   return "RED";
            case Value::GREEN: return "GREEN";
            case Value::BLUE:  return "BLUE";
        }
        std::unreachable();
    }

    // binops and hashing
    constexpr auto operator<=>(const Color& other) const = default;
    // __hash__(self) -> int is a Python `int`, so this returns int64_t like any
    // other compiled __hash__ (collections.md's PythonHasher does its own
    // static_cast<size_t> at the call site -- the dunder itself never does).
    constexpr int64_t __hash__() const {
        return static_cast<int64_t>(std::hash<Value>()(_value));
    }
    
    // Enum's nested `type_npy7` descriptor derives from the RT marker base
    // `NatPy::rt::EnumType` instead of the bare `NatPy::rt::type`.
    //
    // RED/GREEN/BLUE and __members__ are ordinary, non-static fields of this
    // singleton -- constructed once, in declaration order, the first time
    // `s__class__()` is called (a member constant is a plain value, not a
    // computed getter, so it needs no `_Property<I, V, S>`). `__members__`'s own
    // initializer references its sibling fields by unqualified name
    // (`RED`/`GREEN`/`BLUE`, implicit `this->`), which is why they must be
    // declared earlier in the class body.
    class type_npy7 : public virtual NatPy::rt::EnumType {
    public:
        type_npy7() : NatPy::rt::type("Color", "..."),
                  RED(Color(Value::RED)),
                  GREEN(Color(Value::GREEN)),
                  BLUE(Color(Value::BLUE)),
                  __members__(natpy_make_ref<dict<Ref<str>, Color>>({
                      {natpy_make_ref<str>(NatPy::rt::StaticStr{"RED", 3, 3}), RED},
                      {natpy_make_ref<str>(NatPy::rt::StaticStr{"GREEN", 5, 5}), GREEN},
                      {natpy_make_ref<str>(NatPy::rt::StaticStr{"BLUE", 4, 4}), BLUE}
                  })) {}

        const Color RED;
        const Color GREEN;
        const Color BLUE;

        // Allows iterating over the enum members in Python -- a plain field,
        // not a method: accessed as `Color.__members__`, matching CPython's
        // own non-callable `__members__` (a `mappingproxy`), never
        // `Color.__members__()`.
        const Ref<dict<Ref<str>, Color>> __members__;

        // NTI members and the key function, per classes-inheritance.md §7.
        ...
    }
    
    // Emit any other type methods, per classes-inheritance.md §7.
    ...

private:
    Value _value;
};
```

**`Color.RED` is a static constant of the class** (`inline constexpr Color Color::RED(Value::RED);` in the header), so
reading one costs nothing, through a `type[Color]` variable too: every `type[Color]` is `Color`, since an enum is final.
A member named `Value`, like the nested discriminant, is written `Color(Color::Value::Value)` where it is read.
`Color.__members__` is a field of the `type` singleton (`s__class__()`, classes-inheritance.md §7), a plain value rather
than a `_Property<I, V, S>` descriptor:

```python
c = Color.RED               # Color::RED
print(c.value)               # c.__natpy_get_value() -> "my_red"
print(c.name)                 # c.__natpy_get_name()  -> "RED"
Color.__members__             # Color::s__class__()->__members__ -- attribute, not a call
Color["RED"]                  # Color.__members__["RED"]; KeyError for any other name

typ = Color
assert Color.RED == typ.RED                    # typ->RED reads the same singleton field
assert Color.RED == typ.__members__["RED"]      # typ->__members__ likewise
```

There are special cases that are optimized on lowering:

1. If all the enum values are int then the C++ `enum class` is emitted using the explicit values as declared in Python, 
   then `_value` is returned directly by `__natpy_get_value()`.
2. `IntEnum` and `StrEnum` do not use this struct at all -- they erase to
   `int64_t`/`Ref<str>`; see point 6.
3. Won't implement: `enum.Flag`, declaration using functional syntax, `enum.IntFlag`, `enum.EnumCheck`, `@~enum.property`, `@verify`, `@global_enum`, `@enum.member`, `@enum.nonmember`, syntax like this: `class MyIntEnum(int, Enum)` or `class MyIntEnum(str, Enum)` (however error message indicating suggestion to use IntEnum/StrEnum instead).
4. A negative member value (`A = -5`) is accepted like any other int literal. A member written with an annotation
   (`A: int = 5`) is an error: its type is the enum.
5. **`enum.auto()` is implemented**, resolved entirely at compile time
   (`sema/interface.cpp`'s enum-member resolution recognizes the literal,
   no-arg `auto()` call shape on a member's right-hand side and substitutes
   CPython's own default `_generate_next_value_` result before any codegen
   ever sees it — one more than the highest int member so far, or 1, for
   `Enum`/`IntEnum`; the lowercased member name for `StrEnum`). `auto` itself has
   no real declaration in `natpy_stdlib/enum.py` — it is a reserved C++
   keyword, so unlike `Enum`/`IntEnum`/`StrEnum` it cannot even exist as a
   real (never-instantiated) stub class the way those three do; `enum`'s
   no-op-import whitelisting (`outline.cpp`'s
   `is_recognized_external_module`) makes a declaration unnecessary. Only
   `enum.Flag`/`IntFlag` (point 3 above) remain unimplemented, deliberately
   left excluded rather than half-implemented; revisit as its own design
   pass if a concrete need reappears.
   **A flag set is written as an `IntEnum` with an int expression per member:**

   ```python
   class Perm(IntEnum):
       R = 1
       W = 2
       X = 4
       RW = R | W            # an earlier member is its raw value, as in a CPython class body
       ALL = R | W | X
       HIGH = 1 << 8
   ```

   A member's right-hand side may be an int literal, `auto()`, or a compile-time int expression
   over literals and earlier members of the same class (unary `-` `+` `~`; binary `+ - * // % << >>
   | & ^`), folded in `sema/interface.cpp` to the member's value. `|`, `&` and `^` on `IntEnum`
   members are ordinary `int` operations (a value is tested with `(value & Perm.X) != 0`), and
   `Perm(3)` finds the member with that value; there is no `Perm.R | Perm.W` member synthesized
   for a combination not declared, which is what `IntFlag` would add. Anything else on the
   right-hand side -- a call, an object, a tuple (`MERCURY = (3.303e23, 2.4397e6)`), a string in an
   `IntEnum` -- is rejected with a diagnostic that says so, and so is an enum that declares `__init__`: its members are
   constants, which nothing constructs. To attach an object or several
   fields to a member, keep them in a `dict` keyed by the member, or in a method that returns
   them for `self`:

   ```python
   class Planet(Enum):
       MERCURY = 1
       EARTH = 2

       def mass(self) -> float:
           return _MASSES[self]

   _MASSES: dict[Planet, float] = {Planet.MERCURY: 3.303e23, Planet.EARTH: 5.976e24}
   ```

6. **`IntEnum`/`StrEnum` erase to `int`/`str`.** Neither emits a C++ type at
   all. An `IntEnum` lowers to `int64_t`, a `StrEnum` to `Ref<str>` — no
   struct, no nested `Value` discriminant, no type descriptor. A member read
   folds to its underlying literal at the use site, so `MyInt.A0` *is*
   `INT64_C(1)` and `MyStr.A0` *is* `natpy_make_ref<str>("a0")`.

   ```python
   class MyInt(IntEnum):
       A0 = auto()

   a: dict[MyInt, bool]        # lowers exactly like dict[int, bool]
   a[MyInt.A0] = True          # passes as an int
   a[23] = True                # compile error: 23 is not a MyInt
   ```

   They stay **distinct types in the checker**: the conversion runs one way
   only. A `MyInt` flows into any `int` slot — it *is* an int — but a bare
   `int`, a `str`, or a different enum never flows back. That is NatPy's one
   nominal-assignability rule; everything else still relies on the C++
   backend. The diagnostic names both directions and the two ways out
   (`MyInt.<MEMBER>`, or `MyInt(<value>)` for a checked conversion).

   A bare `IntEnum`/`StrEnum` annotation is legal in **every** type position —
   field, variable, return, container element, parameter — because it is
   simply an `int`/`str` slot that any enum of that kind already satisfies.
   No template, no boxing, no implicit genericity.

   What erasure costs is runtime identity, so these are compile errors:

   - `type(x)`, `x.__class__`, `isinstance(x, MyInt)` — there is no runtime
     type to recover; compare against a member instead (`x == MyInt.A0`).
   - The class itself as a value (`t: type = MyInt`, `print(MyInt)`,
     `issubclass(MyInt, int)`, `MyInt["A0"]`) — there is no class object. What
     the compiler lowers statically stays legal: `MyInt.A0`, `MyInt(1)`,
     `MyInt.__members__`, `for m in MyInt`, comprehensions over it and
     `list`/`tuple`/`sorted`/`reversed(MyInt)`.
   - A method declared by the enum itself (`class C(StrEnum): def shout(self)`)
     — there is no class to hold it; write a function that takes the member.
     The methods of the underlying `int`/`str` (`MyStr.A0.upper()`) are called
     as on any other `int`/`str`.

   And one thing prints differently: inside a container or an `object`, a member is the plain `int`/`str` it
   holds, so `print([MyInt.A0])` gives `[0]` where CPython gives `[<MyInt.A0: 0>]`. `print(m)` and `repr(m)` of a
   member itself are CPython's.
   - `.name` on a *bare* `IntEnum`/`StrEnum`-typed value — which enum a value
     came from is not knowable at runtime. `.name` on a value typed with the
     concrete class is fine: the class is known statically, and a per-enum
     reverse lookup is emitted for it.

   `.value` is the identity. `str()` already matches CPython (since 3.11
   `IntEnum`/`StrEnum` inherit `int.__str__`/`str.__str__`), and `repr()`,
   `!r`, `%r` and a dataclass's `repr` of such a field route through the same
   reverse lookup to keep `<MyInt.A0: 1>` (`NatpyEnumMember`, repr.h); inside a
   container the member is a plain `1`. Next to a value of another type (`p if c
   else 3`, `[p, 3]`) it is the `int`/`str` it erases to. Every
   `str`/`int` method works on a member, because the value genuinely is one.
   Aliases (two names, one value) resolve to the first name, as in CPython,
   and `isinstance(x, int)` on an `IntEnum` is now simply true — the
   divergence the marker descriptors used to paper over is gone for these two
   kinds.

7. **A plain `Enum` does not erase.** Its members may be int, str or mixed, so
   there is no single lowering: it keeps the flat `final` struct, the nested
   discriminant and the type descriptor described above, and `.name`,
   `.value`, `__class__` and `isinstance` all keep working on it.

   A bare `Enum` used as an annotation therefore still has no single type to
   name, and desugars to an implicit, enum-kind-bounded **type parameter**:

   ```python
   def label(v: Enum) -> str:     # ≡ def label[__E0: Enum](v: __E0) -> str
       return v.name
   ```

   ```cpp
   template <typename __E0> requires NatPy::rt::IsAnyEnum<__E0>
   NatPy::rt::Ref<NatPy::builtins::str> label(__E0 v) { ... }
   ```

   The bound is **exact**: it admits plain `Enum` classes only. It cannot
   admit an `IntEnum`/`StrEnum` the way CPython's subclass relation would —
   those erase and keep no runtime identity, so the very members such a body
   relies on do not exist on them. To be polymorphic over those, annotate the
   bare `IntEnum`/`StrEnum`, which needs no bound at all.

   Because the lowering is a C++ template, a bare `Enum` is confined to a
   whole parameter, and is a compile error elsewhere, each diagnostic naming
   the fix: a field/variable/return/nested-container type; `*args`/`**kwargs`;
   a parameter with a default (C++ cannot deduce a template argument from
   one); and a virtually-dispatched method or `@abstractmethod`, since a C++
   member function template cannot be virtual and allowing it would silently
   cost the method its overriding. A `@staticmethod`/`@classmethod`, or a
   method of a `@final`/`@value_type`/enum class, is fine.

### `isinstance` and the enum type descriptors

`isinstance(x, int)` on an `IntEnum` and `isinstance(x, str)` on a `StrEnum`
are simply **true** — since point 6 those values *are* an `int`/`str`, exactly
as in CPython. The divergence this section used to document is gone for the two
erased kinds, along with the machinery that worked around it.

A **plain `Enum`** still keeps a flat struct and a real type descriptor, so it
still needs the runtime library's marker base class (`object.h`):

```cpp
namespace NatPy::rt {
    // Marker base for a plain enum's nested `type_npy7` descriptor -- lets a
    // runtime check recognize "this is some Enum" without inspecting the
    // Value discriminant's underlying representation.
    class EnumType : public virtual type {};
}
```

Nothing emits a descriptor for an erased enum:
a boxed `IntEnum`/`StrEnum` is a genuine `Boxed<int64_t>` / `Ref<str>` that
the ordinary downcast already answers for.

The compile-time `EnumTag` tag and the `IsAnyEnum`
concept constrain a plain `Enum` bound's implicit type parameter (point 7).
They key on a `static constexpr` member of the enum struct rather than on the
nested descriptor: that descriptor is emitted out-of-line because it holds
complete-type members, so a concept naming it would be ill-formed where the
constraint is checked. A `static constexpr` member affects neither standard
layout nor polymorphism, so the struct's own `static_assert`s still hold.

## Open design questions

(none remaining in this document)

## See also

- [memory-model.md](memory-model.md) — `object`, the canonical `Ref<T>`, and
  the `Boxed<T>` / `box` / `unbox` runtime definitions.
- [nullability.md](nullability.md) — `NullableRef<T>` for nullable reference types.
- [strings.md](../02-runtime-library/strings.md) — `str`, which is a reference
  type *inside* a value type (8-byte handle).
