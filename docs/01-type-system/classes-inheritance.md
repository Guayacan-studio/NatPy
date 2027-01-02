# Classes, Inheritance, and Interfaces

> Single inheritance of state plus any number of interfaces and field-less
> mixins, mapped onto C++ with one non-virtual primary base and virtual
> stateless bases, so a class with many interfaces still has exactly one
> `object` (and one reference counter).

NatPy supports:

- **Single inheritance** of concrete classes (one base class).
- **Interfaces** — pure-abstract contracts, multiple of which a class may
  implement (like Java / C#).
- **`@dataclass`** and **`@value_type`** modifiers (see
  [value-vs-reference.md](value-vs-reference.md)).
- **`@property`** / `@<name>.setter` / `@<name>.deleter` computed attributes
  with class- and instance-level descriptor access (see
  [§7](#7-properties-property)).

This document focuses on the inheritance shapes and the `Ref<T>` casting glue.
The root base type `object` and the canonical `Ref<T>` handle are defined once
in [memory-model.md](memory-model.md) and referenced from here; this document
does not re-emit their definitions.

## 1. Why virtual inheritance of `object`

`object`'s shape depends on the memory-model backend (see
[memory-model.md](memory-model.md) — default SGCL-backed garbage collection,
or the original intrusive refcounting under `--no-gc`), but the reason for
virtual inheritance is the same either way: `object` must appear **exactly
once** in an object's layout. Under `--no-gc` this is because the reference
counter must be a single, unambiguous location to `retain()`/`release()`;
under the default backend it is because `object` is the one polymorphic root
NatPy's own upcast conversions convert through, and the root every NTI type
test starts from (its `__natpy_ti__()` accessor and the `object`-relative
deltas of [runtime-type-info.md](runtime-type-info.md)). An ambiguous base would
break that conversion the same way an ambiguous counter would break
refcounting. The performant way to guarantee a single `object` subobject when
a class implements multiple interfaces is to make every interface inherit
**virtually** from `object`; virtual inheritance folds it into a single
layout position regardless of how many interfaces are implemented.

## 1a. Stateful and stateless bases

A base is **stateful** when it or one of its ancestors declares an instance
field or class-body `__emit_cpp__` storage ([cpp-glue.md](../04-compiler-internals/cpp-glue.md):
`list`'s vector, `threading.Lock`'s mutex), or when an ancestor is a
hand-written runtime class with no `ClassInterface` (`Exception` and the
other runtime exceptions). `object`
and value bases are never stateful. Every other base is **stateless**: an
interface, or a field-less class that may carry concrete methods (a mixin,
the collection ABCs such as `_Sequence[T](_Reversible[T], _Collection[T])`).
`sema::base_is_stateful` decides it, and S4 and S6 use the same predicate.

- A class has **at most one** stateful base, its **primary base**. Two
  stateful bases are a resolve-stage diagnostic
  (`class 'D' inherits instance state from more than one base ('A', 'B')`,
  `tests/errors/err_two_stateful_bases.py`). A class whose state reaches it
  through two bases would need two copies of that state or a layout C++
  cannot give.
- The primary base is inherited **non-virtually** (`public B`).
- Every stateless base is inherited **`virtual public`**, so a diamond such as
  `_Sequence[T]`'s two paths to `_Iterable[T]` keeps one subobject.
- A class with no base inherits `virtual public NatPy::rt::object`.

The stateful classes therefore form a single chain from `object` down to
every concrete class: NTI's **primary chain**, which a fixed-depth display
indexes in O(1) ([runtime-type-info.md §1](runtime-type-info.md)). The stateless
bases are looked up in the class's hashed secondary table. Inheriting the
primary base non-virtually also means an inherited field is reached at a fixed
offset, with no virtual-base offset load. Only the primary base takes
constructor arguments, so a synthesized dataclass constructor initializes its
primary base alone, and that base initializes its own ancestors.

**`isinstance` folding.** The checker folds `isinstance(x, C)` to `False` at
compile time (`static_isinstance_outcome`) only when `x`'s static class and
`C` are unrelated and cannot meet in one class: both stateful (a class has at
most one stateful base), either one `@final`, or value types. An interface or
a field-less mixin on either side stays a run-time test, because a subclass
may combine it with the other class. Inside one copy of a union expansion or
an `@overload` set, an unrelated class still folds to `False` whatever its
shape: each copy answers for its own parameter type alone
([unions.md](unions.md)).

**`super()` and mixins.** `super().<name>` reaches the first class after
the current one in its C3 MRO (CPython's linearization of the class's own
bases) that has `name` -- a method, a property, or a dataclass's synthesized
`__init__`; a hand-written runtime base is assumed to have it -- and the call
is spelled through the direct base whose own MRO contains that class
(`sema::super_base_index`, shared by the checker and S6). In
`class P(Mixin, Base)`, `super().__init__()` reaches `Base.__init__` when
`Mixin` declares none; in a diamond `class D(A, B)` over a common `Base`,
`super().m()` reaches `B.m` before `Base.m`, as CPython does. The MRO is the
class's own, not `type(self)`'s ([functions-and-calls.md §3.1](../03-semantics/functions-and-calls.md)).

## 1b. A method two bases have

Where two bases that do not derive from one another both have a method (a property accessor, a dunder), a class that does
not define it takes the first one's in its MRO, as in CPython, and so does a call through a reference to the other base:

```python
class X(M1, M2):  # both define who()
    pass

m: M2 = X()
m.who()           # M1's
```

C++ would call the name ambiguous and leave `M2`'s slot to `M2`. `X` gets `who() override { return M1::who(); }`, which
fills both slots where their signatures agree; a slot of another signature gets a forwarder (§5d) to the first one's, which
a subclass of `X` overrides once for both. A static or class method and an `__init__` are chosen by a C++ `using`.
Rejected, because no object could have both: an instance method beside a static one; a generator beside a method that is
none; two methods with the same parameters and different return types, even where `X` defines the name itself; a first
method that does not take the calls or return the type of the second; and an attribute that both bases declare, unless as
a property. So is a method either of whose declarations is overloaded or generic, unless `X` defines it: it has no single
slot that a call through the other base could reach.

Bases that admit no consistent method resolution order (`class X(A, B)` where `B` derives from `A`) are an error, where
CPython raises `TypeError`; so is a field or method declared twice in one class body (CPython keeps the last).

## 2. How the compiler translates user code

### Emitting an interface (`IBase`)

An interface maps to a C++ class containing only pure virtual functions (`= 0`)
and **virtual public** inheritance from the reference base.

```cpp
class IBase : virtual public object {
public:
    // Pure virtual method: no memory payload, just a vtable slot.
    virtual int mtd(double param) = 0;
};
```

### Emitting a concrete base class (`Base`)

A concrete base also inherits **virtually** from `object`, so any later
subclass that also implements interfaces still ends up with a single
`object` subobject (a single counter under `--no-gc`; a single conversion
root under the default backend).

```cpp
class Base : virtual public object {
    // Base class logic / fields go here.
};
```

### Emitting a subclass (`A`)

`A` inherits its stateful base `Base` non-virtually and its interface
virtually (§1a). Because both `Base` and `IBase` inherit *virtually* from
`object`, C++ folds the reference counter into a single layout position.

```cpp
class A : public Base, virtual public IBase {
    public: int64_t field1; // Native primitive at a fixed memory offset.

    // Constructor initializes fields.
    public: A() : field1(0) {}

    // Overriding the interface method.
    public: int mtd(double param) override {
        return 0;
    }
};
```

A class, and a PEP 695 type parameter of a class or function, cannot be named
like a C++ reserved word or a reserved C++ name (`new`, `auto`, `friend`,
`NULL`, ...): both are spelled in every type the program writes, so they keep
their source spelling and such a name is a compile error. Variables,
functions, methods and parameters of those names are renamed in the emitted
C++ instead (`cpp_safe_identifier`, type_mapping.cpp), and so are those named
`swap`, which the C++ library calls on any type it moves: native code reaches
`swap` as `swap_npy7`.

A method's receiver is the C++ object itself, so its name cannot be rebound: `self = x` and `self += x` are compile errors.

## 2a. `@final` classes and methods

`@final` (`typing.final`) on a class emits it as a C++ `final` class. On a
method, it marks a method that no subclass may override. Both are enforced
by the checker on resolved bases (`check_final_inheritance`, `validate.cpp`):

- **Any base spelling:** bare, subscripted (`Box[int]`) and module-qualified
  (`m.Base`) bases are all covered, as are implicitly-imported builtins and
  bases from another module or `--lib` bundle.
- **The whole ancestor chain:** a `@final` method may not be overridden at any
  depth below its declaring class.

Violating either rule is a NatPy diagnostic, never a C++ error.

A final class adds no vtable slot of its own: a method that overrides nothing
is emitted without `virtual`, and one matching a base virtual still overrides
it. A call through a reference to the final class is then a direct call that
the C++ compiler can inline.

`list`, `dict`, `OrderedDict`, `set`, `frozenset`, `tuple[T, ...]`, `str`,
`bytes`, `bytearray` and `array.array` are final
([collections.md §4a](../02-runtime-library/collections.md)).

## 2b. Abstract classes

A class with an `@abstractmethod` (or an abstract property) it neither implements nor inherits an implementation of
cannot be constructed: `cannot instantiate abstract class 'Q': it does not implement the abstract method 'f'`, where
CPython raises `TypeError` at run time. Methods are looked up in C3 order, so in `class Button(Named, Drawn)` the
`draw` of `Drawn` implements the one `Named` leaves abstract. So does the
`draw` of a `Mixin` unrelated to `Shape` in `class C(Mixin, Shape)` (§1b). As in CPython, deriving from `ABC` without one
leaves a class constructible.

An abstract method may have a body, which a subclass runs through `super()` (`super().__init__()`, `super().close()`): it
is the definition of the pure virtual function. One that is only declared (`...`, `pass` or a docstring) has none, and a
`super()` call that reaches it is a compile error, where CPython returns `None`.

## 3. Smart pointer casting (`Ref<T>`)

Because interfaces use C++ multiple inheritance, the physical memory address of the
`IBase` subobject inside `class A` may be shifted by a few bytes. `Ref<T>`
therefore needs a converting constructor so a `Ref<A>` can be assigned to a
`Ref<IBase>` safely. That converting constructor is part of the canonical
`Ref<T>` defined in [memory-model.md §2](memory-model.md)

The factory helper is the same `natpy_make_ref<T>(args...)` defined in
[memory-model.md §2](memory-model.md); it is reused for every reference type
in NatPy.

The other direction, a downcast (`isinstance` narrowing, `cast`), never uses
C++ RTTI. `natpy_downcast_ref<Derived>(ref)` asks NTI for the `Derived`
subobject (`natpy_try_cast`, [runtime-type-info.md §5](runtime-type-info.md)),
which is one load and one compare against a constant id for a primary-chain
target, or a bit test and a popcount for an interface. It then adopts the
adjusted pointer into a new handle. A mismatch is a `ValueError`
(`Invalid cast from <class> to <target>`).

## 4. Execution footprint

```cpp
int main() {
    // 1. Instantiation: allocates 'A' and sets ref_count to 1.
    Ref<A> obj_a = natpy_make_ref<A>();
    obj_a->field1 = 42; // Fast offset access.

    // 2. Upcasting to interface: the converting constructor resolves the vtable
    //    adjustments for IBase while calling .retain() safely.
    Ref<IBase> obj_interface = obj_a; // ref_count becomes 2.

    // 3. Virtual method invocation: resolves via the vtable in 1-2 ns.
    int result = obj_interface->mtd(3.14);

    // 4. Scope exit: obj_interface drops (ref to 1), obj_a drops
    //    (ref to 0 → deletes memory).
    return 0;
}
```

The generated C++ executes via strict hardware-level pointer indexing with zero
dictionary-lookup overhead.

## 4a. `__init__` → a plain method, not the C++ constructor

A Python `__init__` body is an ordinary method body: it may run code before
the base initializer, call `super().__init__(...)` from inside an `if`, from
inside a loop, or twice, and return early. A C++ constructor is none of those
things — every base subobject is fully initialized before the constructor body
opens, and the base constructor call can be neither deferred, skipped nor
repeated.

So `__init__` is not lowered to a C++ constructor at all. A reference class
emits two separate things:

- A **trivial constructor**, generated by the compiler, that does mechanical
  setup only: bases default-construct, and every field is constructed in its
  storage type's **empty state** (`NatPy::rt::natpy_late_init_value<T>()`,
  `runtime/include/natpy_rt/detail/late_init.h`) — zero for a primitive,
  `None` for a `T | None` slot, an empty `Callable` (`NatPy::rt::Function`), a **null handle for
  a `Ref<T>`** (the one tag-gated hole in its non-null invariant,
  [nullability.md](nullability.md)), member-wise/element-wise for a
  `@value_type` struct or a tuple, and an `Enum`'s **first declared member**
  for a plain `Enum` field (an `IntEnum`/`StrEnum` field erases to
  `int64_t`/`Ref<str>` and uses that primitive's/reference's own empty state
  instead — value-vs-reference.md §7).
- A **plain, non-virtual method** named `__init__`, holding the translated
  Python body, called on the object after it already exists.

Every compiled reference class gets the trivial constructor, not only one that
declares `__init__`. That is the invariant that makes deep chains work without
any argument forwarding: C++ makes the most-derived class initialize every
virtual base, and if every class is default-constructible, nothing ever has to
be threaded up an inheritance chain. The one exception is a class whose
synthesized `@dataclass` constructor is itself callable with no arguments
(every field defaulted) — a second zero-argument constructor would make
`Base()` ambiguous, and that constructor already produces the class's empty
state.

**Out-of-line storage constructor.** When a field is a `Ref<T>`/`NullableRef<T>`
of an imported class `T` that the class's header only forward-declares
([modules.md §1](../03-semantics/modules.md)), the trivial constructor and the
destructor are not inline: the header declares `C();` and `~C();`
(with the library's export macro) and the module's `.cpp` defines them
(`C::C() : ... {}` with the same empty-state initializers, `C::~C() = default;`),
because building and destroying a `Ref<T>` needs `T` complete and only the
`.cpp` includes `T`'s header. Every other class keeps the inline constructor,
and a subclass in another module default-constructs such a base through the
out-of-line one unchanged -- including from a module that never names `T`.

`__init__` is **non-virtual**. The call site always knows the concrete class
it is instantiating, so virtual dispatch would only add vtable traffic;
non-virtual also matches Python, where `Base.__init__(self, ...)` names one
specific implementation rather than dispatching.

**Construction is two steps**, spelled as one expression so it still nests
wherever an expression can (a call argument, a comprehension element, a
`natpy_raise(...)` operand):

```cpp
// Python: obj = MyClass(2, 4)
auto obj = NatPy::rt::natpy_make_init<MyClass>(2, 4);
// natpy_make_init<T>(args...) == { Ref<T> r = natpy_make_ref<T>(); r->__init__(args...); return r; }
```

Which constructor a class runs is decided once, by sema's `constructor_of`, as CPython finds `__init__`: the first class
of the MRO that declares one, that `@dataclass` gives one (not under `init=False`), or that is a builtin exception. The
checker, the emitted class and every call read that answer.

A class that declares no `__init__` of its own emits none, and
`natpy_make_init<Derived>(args)` finds the nearest ancestor's by ordinary C++ name
lookup — the same one Python's own semantics name. A `@dataclass` with no
hand-written `__init__` keeps its synthesized field constructor and is
constructed with a plain `natpy_make_ref` instead. A class with neither -- no
`__init__` anywhere in its hierarchy and no dataclass constructor -- has only
the trivial constructor, so like CPython's `object.__init__` it takes no
arguments: `A(a=2)` or `A(1)` is a compile error (`'A()' takes no arguments`,
checker.cpp's `type_of_constructor_call_for_tid`), as is passing such a class
as a `Callable` that supplies arguments. A hierarchy that reaches a
hand-written C++ class (no `ClassInterface`, a `@__cpp_include__` or a
class-body `__emit_cpp__`) is left to that class's own constructors.

**`super().__init__(...)` is an ordinary qualified call**, `Base::__init__(...)`
(for the base §1a's `super()` rule selects), emitted exactly where the Python source wrote it. Nothing constrains its
position: it may sit inside a branch or a loop, run more than once, or follow
any statement at all. Where no base has a constructor (a root class, one over `ABC`), `super().__init__()` reaches
`object.__init__`, which does nothing, and its statement is dropped; passing
it an argument is the same `TypeError` CPython raises, reported statically
(`sema/validate.cpp`'s `check_super_init_args`).

**Reading a field before its assigning statement runs.** CPython raises
`AttributeError` (the attribute does not exist yet). NatPy has no
per-attribute existence bit: the field reads back as the empty state above.
NatPy keeps this *deterministic* rather than checked — a primitive reads `0`,
an optional reads `None`, and a reference field's null handle crashes on
dereference. No read ever observes indeterminate storage, which is the
guarantee that matters.

**Every field without a default must be assigned by the time `__init__`
returns**, when its empty state is a sentinel no read may observe: a
non-nullable `Ref<T>` (including `str`, `list`, and every user class), a
`Callable`, a fixed-shape `tuple`, or a `@value_type` struct holding one of
those. A path from `__init__`'s entry to the end of its body or to a `return`
that leaves such a field unassigned is a compile-time error
(`analysis/definite_init.cpp`, S5.4), not a runtime surprise, and it costs
nothing at runtime.
The paths are those of definite assignment
([control-flow.md §5](../03-semantics/control-flow.md)): a handler finds unset
what its `try` stores after something that may raise, so
`try: self.a = f()` with an `except ValueError: pass` is rejected, while a
handler that raises, stores the field or calls a `NoReturn` function is not. Unpacking, a spread, hashing a key and the
truth of a class with a `__bool__` or `__len__`, its own or a subclass's, may raise, but not unpacking a fixed tuple into as
many names, spreading a builtin container or hashing a number or a string; `is`, and comparing, adding, subtracting or multiplying
numbers and strings, may not.

The bar is "unsafe sentinel", not "CPython would raise `AttributeError`".
CPython raises for an unassigned `int` field too, but its empty state here is
the legitimate `0` this section already promises — flagging it would reject a
large amount of correct code for no safety gain. An `int`, a `float`, a
`bool`, a `T | None`, a plain `Enum` and an `IntEnum`/`StrEnum` are therefore
never required.

The guarantee is deliberately *by the time `__init__` returns*, not *before
`self` can be observed*. Handing `self` to a child's constructor while the
field pointing back at that child is still unassigned —
`self.items = Bucket(self)` — is an ordinary, correct back-reference, and the
stricter rule would reject it.

What *is* rejected is `__init__` reading such a field itself before some path
into the read has assigned it, since the read would dereference the null
sentinel. That covers a direct `self.f` read and a read reached through
`self.m(...)` or a `self.p` property getter of the same class, followed
transitively. A bare `self.m` that is not called (a bound-method value such as `Button(self.on_click)`) runs
nothing and reads nothing, exactly like the lambda around the same call. A method that also assigns the field anywhere is assumed to
assign it before it reads it. A method inherited from another module, and code
reached through `self` handed elsewhere, are not followed. The error names the
method and points at the read inside it.

A field written through a `@property` counts as assigned: for a setter that
does nothing but assign through to one backing field, that backing field is
what the write reaches; for any other setter, whose body the analysis does not
follow, every field it mentions is exempted rather than risk reporting a write
as a miss.

**If `__init__` raises**, the half-built object is already a fully-formed
`Ref<T>` held by `natpy_make_init`, and it unwinds and releases like any other
local — which also means a `__del__` runs on a partially-initialized object
under `--no-gc`, exactly as CPython runs `__del__` when `__init__` raises.
Every field already holds the defined empty state above, so nothing observes
indeterminate storage; a `__del__` that dereferences a still-unassigned
`Ref<T>` field crashes, the same hazard as reading one.
## 4b. Every field is declared in the class body

A class's fields are exactly the annotated names in its class body
(`x: T`, optionally with a default). This is a rule, not a fallback: an
instance has a fixed C++ layout, so assigning an attribute -- in `__init__`,
in any other method, or from outside -- only ever writes a declared field (or
an inherited one, or a property setter), never creates one. Assigning an
undeclared name is a compile error stating the rule:

```
'Cart' declares no field 'total' -- declare 'total: T' in the class body
```

```python
class Cart:
    total: int
    items: list[int]

    def __init__(self, n: int) -> None:
        self.total = n * 2
        self.items = []
```

A class body only declares: methods, annotated names, `type` aliases, the `NAME = value` members of an Enum (one per
statement: neither `A = B = 1` nor unpacking), other names of a method (§4d), a docstring, `...` and `pass`, and the
glue call `__emit_cpp__("...")`. Any other statement -- a call, a loop, a nested class, `Other.x: int = 1` -- is a compile
error: CPython runs a class body, NatPy does not. A method declares its receiver (`self`, or the class in a
`@classmethod`); without one it is a compile error unless it is a `@staticmethod`, where CPython raises `TypeError` at
the call.

## 4c. Class-body values and `ClassVar`

In CPython, `x: T = value` in a class body creates a **class attribute**,
evaluated once when the class body runs; an instance reads it until it
assigns an `x` of its own. NatPy keeps the instance field §4b describes and
gives it that class attribute's semantics:

- **Evaluated once.** A value that is not a literal (a call, a display, a
  module variable -- the same rule as a parameter default,
  [functions-and-calls.md §6](../03-semantics/functions-and-calls.md)) is
  evaluated into a once-evaluated cell (`ResolvedField::default_cell`) where the
  class body states it, during the module's initialization.
- **Every instance starts from it.** The compiler-generated constructor (§4a)
  initializes the field from the class-body value -- the cell's object, so a
  mutable one is shared by every instance that does not assign its own, as in
  CPython -- before `__init__` runs. A hand-written `__init__` need not assign
  it, and definite initialization (§4a) counts it as initialized. A
  `field(default_factory=...)` creates no class attribute: a class whose own
  `__init__` leaves such a field unassigned is rejected.
- **Readable on the class.** `C.x`, through a bare class name (or a subclass's
  name), reads the cell. Assigning `C.x = v` is rejected: it would change what
  every instance without its own `x` reads, which per-instance storage cannot
  follow -- declare shared state as a `ClassVar` instead.
- A value whose type or expression depends on a type parameter of a
  non-dataclass generic class cannot be one shared value and is rejected unless
  it is a literal (assign it in `__init__`).

`x: ClassVar[T] = value` (`typing.ClassVar`) declares **class state**: no
per-instance storage, no dataclass field, no constructor parameter -- one
value, the cell (`ClassInterface::class_vars`), shared by the class, its
subclasses and every instance:

```python
class Counter:
    created: ClassVar[int] = 0

    def __init__(self) -> None:
        Counter.created += 1          # NatPy::m::__natpy_classattr_7Counter_7created() += 1
```

- Read through the class, a subclass, an instance or a classmethod's `cls`.
- Assigned only through the class that declares it (`Counter.created = ...`):
  CPython would give a subclass (`Sub.created = ...`) or an instance
  (`self.created = ...`, also rejected by mypy) a separate, shadowing
  attribute, and `cls.created = ...` would do so whenever the classmethod runs
  for a subclass.
- A subclass cannot redeclare it (as a `ClassVar` or as a field), nor can a
  `ClassVar` redeclare a base's field: each would shadow a value NatPy reads
  statically.
- It needs a value, a type (`ClassVar[T]`, not a bare `ClassVar`), and neither
  may mention a type parameter (one value serves every parametrization).

## 4d. Other names of a method

`__rmul__ = __mul__` or `length = size` in a class body, the right side a method defined above it in the same body,
gives the method a second name: it is lowered to a second `def` with the same signature and body
(`frontend/desugar_method_alias.cpp`), so, as in CPython, a subclass that overrides `size` leaves `length` as it was. A
property is aliased with the accessors it has so far. Any other unannotated assignment in the body of a class that is
not an Enum is a compile error, except a dunder bound to a plain value (`__slots__ = ("x",)`).

## 5. `@dataclass`, `@classmethod`, `@staticmethod`

- A plain `class` or `@dataclass` is a **reference type** (inherits
  `object`, accessed via `Ref<T>`).
- A frozen `@dataclass` annotated with `@value_type` is a **value type** — a
  flat C++ `struct` that does **not** inherit from `object`. See
  [value-vs-reference.md](value-vs-reference.md); the same document explains
  how value types are still reachable from `object`-typed positions via the
  `Boxed<T>` boxing mechanism.
- `@staticmethod` maps cleanly to a native C++ `static` member function (§5e: a call through an instance).
- `@classmethod` maps cleanly to a native C++ `static` member function, with `cls` bound statically to the
  declaring class. Reading `cls.attr` (a class variable, a class constant) is therefore exact. A classmethod
  that uses `cls` as a class *value* -- `cls(...)`, `cls.m(...)`, `cls` passed, returned or compared --
  gives CPython's answer only when it runs for its declaring class, so a call to one is accepted only through
  that class's own name (`Base.make()`), through `cls` inside another classmethod of it, or through an instance
  of a class that has no subclasses (@final, @value_type); a call through a subclass (`Derived.make()`), an
  instance or a `type[C]` value is rejected (`classmethod 'Base.make' uses 'cls' as a class value ...`):
  CPython would bind `cls` to the subclass.
- A static or class method cannot take the name of a base's instance method, nor an
  instance method the name of a base's static or class method: instance methods dispatch
  through C++ virtual functions and static ones do not, so a call through the base would
  never reach the replacement CPython calls. Both are compile errors (`the static method
  'f' of class 'B' replaces the instance method 'f' of base class 'A'`).
- dataclasses can be frozen with `@dataclass(frozen=True)` to make them immutable.
- The class decorators are `@dataclass`, `@value_type`, `@final`, `@enum.unique`, `@runtime_checkable` and the
  cpp-glue `@__cpp_include__` / `@__instantiate__`, each under whatever name it is imported
  ([function-decorators.md §2](../03-semantics/function-decorators.md)). Any other class decorator is a compile
  error: a class has no run-time object it could replace or register.

### `dataclass` signature

This is the full signature of the `@dataclass` decorator, which will be recognized by the compiler itself.

```python
dataclass(init=True, repr=True, eq=True, order=False, unsafe_hash=False, frozen=False,
          match_args=True, kw_only=False, slots=False, weakref_slot=False)
```

Compile rules:
- `init` → default `True`: emit a constructor with parameters for each
  field. `init=False` is supported **on a `@value_type` class**: it
  suppresses that mechanical field constructor so the class can supply its
  own CPython-shaped `def __init__(self, ...)`, which is lowered as the C++
  struct's constructor, as it is without `init=False` (see
  [value-vs-reference.md §2a](value-vs-reference.md)). `init=False` on a
  `@value_type` with no `__init__` is a compile error. On a non-`@value_type`
  dataclass it leaves the constructor to the next class of the MRO (§4a).
- `repr` → emit a `__repr__` method. Not yet supported. Using this option will emit a compiler error.
- `eq` → emit `__eq__` equality comparison (§5a), for reference and value
  dataclasses alike.
- `order` → emit `__lt__`, `__le__`, `__gt__`, `__ge__` rich comparison (§5a).
- `unsafe_hash` → emit `__hash__` even for a non-frozen dataclass (§5a).
- `frozen` → emit a frozen dataclass.
- `match_args` → the positions of a class pattern are the parameters of the synthesized `__init__`, in order
  ([pattern-matching.md §6](../03-semantics/pattern-matching.md)); `match_args=False` gives the class none. A
  `__match_args__` tuple written in a class body, of any class, comes first.
- `kw_only` → emit a `__kw_only__` tuple. Not yet supported. Using this option will emit a compiler error.
- `slots` → emit a `__slots__` tuple. Won't be supported. Using this option will emit a compiler error.
- `weakref_slot` → emit a `__weakref__` slot. Not yet supported. Using this option will emit a compiler error.

### Examples

```python
# Python (NatPy source)
class NetworkClient:
    timeout: int

    def __init__(self, timeout: int):
        self.timeout = timeout

    @staticmethod
    def ping() -> bool:
        return True

    @classmethod
    def create_default(cls) -> NetworkClient:
        return NetworkClient(30)
```

```cpp
// C++ (emitted) — inside the module's namespace NatPy::<module> { ... }.
class NetworkClient : public object {
    public: int64_t timeout;

    public: NetworkClient(int64_t t) : timeout(t) {}

    // 1. staticmethod → native static function.
    public: static bool ping() {
        return true;
    }

    // 2. classmethod drops 'cls' and behaves as a static class factory.
    public: static Ref<NetworkClient> create_default() {
        return natpy_make_ref<NetworkClient>(30);
    }
};

// Usage:
//   if (NetworkClient::ping()) { ... }
//   Ref<NetworkClient> client = NetworkClient::create_default();
```

How to emit a Frozen Dataclass:

```python
# Python (NatPy source)
@dataclass(frozen=True)
class Point:
    x: int
    y: int
```

```cpp
class Point {
    // private storage for the fields
    private: int64_t x__npy;
    private: int64_t y__npy;

    // public accessors for the fields, also constexpr
    public: constexpr int64_t x() const { return x__npy; }
    public: constexpr int64_t y() const { return y__npy; }

    // Frozen dataclass → C++20 constexpr synthetic constructor
    public: constexpr Point(int64_t x, int64_t y) : x__npy(x), y__npy(y) {}

    ...
};
```

It is a compile-time error to modify a frozen dataclass's attribute, outside an `__init__` it writes itself (which
CPython rejects at run time).

### 5a-i. `Final` fields (`x: Final[int]`)

A single field annotated `typing.Final[T]` — independent of whether the
whole class is `@dataclass(frozen=True)` — is a narrower, per-field version
of the same write-once idea, but with a deliberately different codegen
answer: **no `const` is emitted for the field itself.** Forcing `const` on
an ordinary C++ member requires every constructor that sets it to use a
member-initializer list (`: x(x_val)`); a dataclass's compiler-synthesized
constructor already does this, but a hand-written `__init__` that assigns
`self.x = value` in its *body* does not, and rewriting that pattern into an
initializer list is out of scope here. Forcing `const` would also ripple
into the class's copy/move semantics for classes that don't need it.

Instead, a `Final` field is enforced purely at NatPy's semantic-checking
layer: it may be written at most once, and only from within `__init__` —
any other write (a second assignment in `__init__`, or any write from a
different method) is a compile-time error. The emitted field is otherwise
ordinary — a plain, mutable C++ member, exactly as if `Final` weren't
present. See [modules.md §8](../03-semantics/modules.md) for the full
`Final` specification, including the local-variable/module-variable case,
which *does* emit `const`.

### 5a. Synthesized `__eq__`, `__hash__` and ordering

`@dataclass` synthesizes CPython's comparison dunders, over the fields that
take part in them -- every dataclass field in field order (dataclass
ancestors' fields first, base-first, reached through non-dataclass bases too;
a redeclared field keeps its original position), minus those declared
`field(compare=False)`:

- **`eq=True`** (the default): `a == b` is `True` when `a is b`, otherwise
  when `b`'s runtime class is *exactly* `a`'s (CPython's `other.__class__ is
  self.__class__`) and every compared field is `==`; a `Derived` instance is
  never equal to a `Base` one, whichever side the comparison starts from. A
  class's own `__eq__` is kept as written. `!=` is its negation.
- **`__hash__`**, per CPython's `unsafe_hash`/`eq`/`frozen` table
  (`sema::dataclass_hash_action`):

  | `unsafe_hash` | `eq` | `frozen` | own `__hash__` | result |
  |---|---|---|---|---|
  | `False` | `True` | `True` | no | hash of the field tuple (`hash=True` fields, `compare=True` when `hash` is unset) |
  | `False` | `True` | `False` | no | unhashable: `hash(x)` (and so a dict key/set member) raises `TypeError` |
  | `False` | `False` | any | no | inherited (object identity, or the base class's) |
  | `True` | any | any | no | hash of the field tuple |
  | any | any | any | yes | the class's own `__hash__`; with `unsafe_hash=True` a compile error (CPython's "cannot overwrite attribute `__hash__`") |

  So equal instances of a frozen dataclass are interchangeable dict keys and
  set members, and `in` on a list compares them field by field.

  A `@value_type` follows the same table, with one difference: a value has no
  identity, so the "inherited" row has nothing to hash by. A value type that
  hashes neither by its own `__hash__` nor by a synthesized one (`eq=False`, a
  plain `@value_type` class, or a frozen one with such a field) is a compile
  error wherever it is hashed -- a `dict` key, a `set`/`frozenset` member,
  `hash()` (`'P' cannot be hashed as a dict key: a @value_type has no identity
  to hash by`). An unhashable one (`eq=True`, not frozen) raises CPython's
  `TypeError: unhashable type` when hashed, directly or as a field or tuple
  element of a hashed frozen value; a container merely typed with it is fine.
  The synthesized `__hash__` is `noexcept` only when every hashed field hashes
  without raising.
- **`order=True`**: `<`/`<=`/`>`/`>=` compare the compared fields as tuples
  (the first pair that is not `==` decides; all equal makes `<=`/`>=` true).
  Comparing against another class raises `TypeError`, as CPython's
  `NotImplemented` round trip ends. `order=True` with `eq=False`, or with a
  class's own `__lt__`/`__le__`/`__gt__`/`__ge__`, is a compile error (the
  `ValueError`/`TypeError` CPython raises at class creation).

A reference dataclass gets these as virtual members with the same C++ shape
as a user-authored dunder (`operator==(Ref<object>)`, `int64_t __hash__()`,
`operator<(Ref<object>)`, ...), so every dispatcher that already honors a
hand-written dunder (`PythonHasher`/`PythonEquator`/`PythonLess`, the `Ref<T>`
comparison operators, `natpy_dynamic_eq`/`natpy_dynamic_hash` for an
`object`-typed value) honors the synthesized one, and a subclass's own
synthesized version overrides its base's. Each field is compared, hashed and
ordered through `natpy_dataclass_field_eq`/`natpy_dataclass_hash`/
`natpy_dataclass_order` (collections.h); a field whose type has no `==`, hash
or ordering raises `TypeError` when the comparison actually runs, as in
CPython, instead of failing to compile a class that merely declares it. A
`@value_type` dataclass gets the same semantics as member operators on its
struct.

```python
# Python (NatPy source)
@dataclass(frozen=True)
class Key:
    language: str
    value: str
```

```cpp
// C++ (emitted, abridged)
class Key : virtual public NatPy::rt::object {
public:
    Ref<builtins::str> language;
    Ref<builtins::str> value;
    virtual bool operator==(Ref<object> other) {
        if (this == other.get()) return true;
        auto* peer = NatPy::rt::natpy_dataclass_peer(this, other.get());
        return peer != nullptr && natpy_dataclass_field_eq(this->language, peer->language) &&
               natpy_dataclass_field_eq(this->value, peer->value);
    }
    virtual int64_t __hash__() { return NatPy::rt::natpy_dataclass_hash(this->language, this->value); }
};
```

### 5a-ii. Synthesized `__repr__`

With `repr=True` (the default) and no `__repr__` of its own, a `@dataclass`
(reference or `@value_type`) gets CPython's `__repr__`: the instance's
*dynamic* class name (a plain subclass reports its own name) followed by
`name=repr(value)` for every field not declared `field(repr=False)`, in
field order -- `Point(xs=[3], n=0, name='a')`. It is a virtual
`Ref<str> __repr__()` like a user-written one (overriding an ancestor's), so
`print`, `str()`, f-strings and container reprs all pick it up through the
existing repr dispatch; `NatPy::rt::natpy_dataclass_repr` builds the text.
`@dataclass(repr=False)` keeps the default `<module.C object at 0x...>`.

A class that inherits from itself, directly or through its bases, is a compile error (`inherits from itself`).

## 5c. Covariant return types of an override

An override may narrow the base method's return class (`def make(self) -> Sub` over `def make(self) -> Base`).
`Ref<Sub>` is not a C++ covariant return of `Ref<Base>`, so the narrowing method is emitted under the hidden
name `make_covariant<N>` (`N` counts the narrowings along the override chain), together with a virtual
forwarder under the previous slot's name and return type. A call through the base keeps virtual dispatch and
the base's return type; a call through the subclass names the hidden slot and keeps the narrow type, as does
a bound-method value and `super().make()`. A chain of narrowings numbers its slots 1, 2, ...; an override that
repeats its base's narrow type overrides the same hidden slot. The forwarder is declared in the class and
defined in the module's `.cpp`, because the narrow class may be declared after the owner in the header and
the `Ref<Sub>` to `Ref<Base>` (or `NullableRef`) conversion needs both complete; an `X | None` return and an
interface or ABC base work the same way. A property getter narrows like a method. So does an `async def`, by what its `await` gives
([async.md](../03-semantics/async.md) §3). A generic
base's return type is taken as the subclass instantiates it: over `G[int]`, `def p(self) -> int` narrows a
`-> T | None`. Scope: non-generic classes,
instance methods with no `@overload` (generic arguments are covered
by [generic-variance.md](../03-semantics/generic-variance.md) §8).

A return type whose values are not, and do not convert to, the base's (`-> str` over `-> int`, `-> A | None` over `-> A`,
`-> list[int]` over `-> dict[str, int]`, `-> list[Cat]` over `-> list[Animal]`) is a compile error:
`'C.p' overrides a method that returns 'int' and cannot return 'str'`. So is narrowing one in a generic class. The
forwarder boxes a value or adapts a callable when the base returns `object`, `Callable[..., object]` or a `Sequence`
(for a `range`). A generator method is overridden by another generator, never by a method returning an iterator.
A generator overriding a method that is none is a coroutine of its own (`items_generator_impl`) and a virtual method
under the slot's name that wraps it in the iterator it declares; a declared return narrower than the base's
(`-> Iterator[int]` over `-> Iterable[int]`, `-> object` or `-> Iterator[int] | None`) takes a hidden slot like any
other. In a generic class, or with keyword-only parameters, such a generator is given the base's return type instead.

A `-> None` override of a method or getter returning `T | None` is such a narrowing too: its C++ `void` method takes
a hidden slot, and the forwarder runs it and returns the base slot's None. Outside the scope above, over a base
returning a non-nullable type, or when a value-returning override replaces a `-> None` method, it is a compile error
(`override 'C.m' returns None where 'A.m' returns 'int'`), where CPython accepts any result.

## 5d. Overrides with more or wider parameters

An override may take more than the method it overrides: further parameters with a default, `*args`, `**kwargs`,
keyword-only parameters, a default for a parameter of the base, or a wider type (`x: float` over `x: int`, `x: object`,
`x: T | None`). C++ would see an unrelated method that hides the base's, so such a method takes a slot of its own under
the hidden name of §5c, and its class overrides each inherited slot with a forwarder that binds the arguments as CPython
would and fills the rest from the override's defaults:

```python
class A:
    def f(self, x: int) -> str: ...

class B(A):
    def f(self, x: int, y: int = 2) -> str: ...
```

```cpp
class B : public A {
    virtual Ref<str> f_covariant1(int64_t x, int64_t y = 2);
    virtual Ref<str> f(int64_t x) override;  // { return f_covariant1(x, 2); }
};
```

A call through an `A` costs the forwarder's extra call; one through a `B`, a bound method and `super().f()` name the
hidden slot. An override whose C++ signature is the base's is emitted as a plain `override`. The same holds for property
setters, abstract methods, generators, generic classes and several bases (every slot of the name gets its forwarder).
`sema/override_binding.h` decides the binding for both the check and the forwarder; `covariant_slot` (emit_header.cpp)
finds the slots.

A dunder keeps its C++ name, by which operators and the runtime call it: the forwarder is an overload beside it, and the
first parameter the base lacks has no C++ default there, so a call that omits it takes the forwarder.

An override that some call through the base could not reach is a compile error, where CPython raises `TypeError` when
that call happens: it drops or renames a keyword-only parameter, has fewer positional ones, requires one the base does
not have or lets a call omit, narrows a type, or adds a parameter that an entry of the base's own `*args` / `**kwargs`
could fill (`'B.f' overrides 'A.f' and takes no parameter for 'y': a call through 'A' could not reach it`). A dunder
cannot change the keyword-only parameters of the one it overrides without adding positional ones. Positional parameters
bind by position: one that is renamed keeps its place.

A private method (`__helper`, not ending in `__`) overrides nothing: CPython mangles its name with its class's. It is no
C++ virtual, so each class's own methods call their own.

## 5e. What only a subclass defines

Some of Python's dynamic dispatch would cost every class a virtual call or a test for something few hierarchies do. The
compiler emits it only where a class of the program needs it: `sema/redefinitions.h` collects, once every module is
resolved, which of these methods some proper subclass of each class declares. A library's consumers are unknown when it is
compiled, so there every class that may be subclassed counts (`@final` opts out).

**Static and class methods.** `a.kind()` and `self.kind()` run the method of the object's own class. Where a subclass
redefines `kind`, its class gets a virtual function beside the static one, `kind__natpy_dyn_A`, which each redefining class
overrides with a call of its own `kind` (binding the arguments as §5d does); calls and bound-method values through an
instance name it. Everywhere else, and for `A.kind()`, the call is the direct static one. A redefinition need not take the
arguments or return the type of its base's: calling it through an instance of the base raises `TypeError`. An
`@abstractmethod` that is static or a class method raises `NotImplementedError` when called through its own class. A call through a
`type[A]` value of a method that is redefined below `A` is a compile error, and so is one through an instance when the
method is overloaded or has type parameters of its own.

**Truth values.** `if a:` on a class with neither `__bool__` nor `__len__` is a non-null test, unless a subclass declares
one: the class then carries `NATPY_BELOW_TRUTH` in its `natpy_redefined_below` mask (`natpy_rt/type_id.h`), and `natpy_truthy` asks the object's own class (`natpy_dynamic_truthy`),
as do `any`, `all` and every other template over it.

**Comparisons.** The mask also names each comparison dunder a subclass declares (not one a dataclass synthesizes, which
answers only for its own class). The `Ref<T>` comparison operators then test whether the right operand's class derives
from the left one's and ask it first, through its class's `NatpyDynOps::compare`
([operators-dunders.md §8](../03-semantics/operators-dunders.md)).

**Arithmetic.** `a + b` asks `b.__radd__` first when `b`'s class derives from `a`'s and redefines `__radd__`. Where some
subclass of the class `L` that declares `__add__` declares `__radd__`, `L` gets an operator entry (`__add____natpy_op`)
that makes the test, and two virtual functions the subclass overrides: which class declares the dunder
(`__radd____natpy_decl_L`), and the dunder called with an `L` on the left (`__radd____natpy_from_L`). Every other `+` calls
`__add__` directly. The reflected dunder must return what `L.__add__` does, or a subclass of it (a compile error
otherwise). It may have further parameters with defaults or be overloaded, when the first signature that takes an `L`
runs; one that takes no `L`, or has type parameters of its own, is not asked. A class of another library keeps the operators it was
compiled with. `a += b` where only a subclass declares `__iadd__` is a compile error at the assignment.

## 5b. Compiler-native interfaces: `Iterable[T]`/`Sequence[T]`/`Mapping[K,V]`

There exist a taxonomy of classes around collections and iterables. However, those classes are not part of the
NatPy compiler's core type system. Instead, they are implemented as regular interfaces
provided by [StdLib Builtins](../05-stdlib/builtins.md).
Note that the compiler will allow for loop iteration over any type that implements the `__iter__` method irrespective
of whether it implements the `Iterable[T]` interface or not.
The compiler will also allow for indexing into any type that implements the `__getitem__` method irrespective of
whether it implements the `Sequence[T]` or `Mapping[K,V]` interfaces or not.

## 6. Boxing value types into the `object` hierarchy

Value types do not inherit from `object` directly, but they can be *boxed*
into a reference-counted `Boxed<T>` (which does inherit from `object`) so they
remain reachable from any `object`-typed slot — a `list[object]`, a parameter
typed `o: object`, an interface request, etc. This preserves Python's OOP
"everything is an object" guarantee without burdening every value type with a
vtable. See [value-vs-reference.md §6](value-vs-reference.md) and
[memory-model.md §5](memory-model.md) for the runtime `Boxed<T>`, `box`, and
`unbox` machinery.

## 7. Properties (`@property`)

NatPy supports Python's `@property` decorator family for turning a computed
attribute into read/write/delete accessors, with two additions for an
object-oriented flavor: a **property descriptor** object reachable at
class level (`MyClass.age`) and a **class descriptor** returned by
`type(instance)` / `instance.__class__` (`type(c)`). The full lowering is:

> **`@property` on a `@value_type`.** A getter-only `@property` also works on
> a `@value_type` struct (`@dataclass(frozen=True)` + `@value_type`). The
> getter lowers to a plain `const` member function and bare `v.year` (no
> call) invokes it directly — `v.__natpy_get_year()` on the struct by value,
> with no `Ref<>` indirection. A `@value_type` is frozen, so a `@property`
> **setter** or **deleter** on one is a compile error (mirroring the
> reference-class getter-only write/delete diagnostics). The per-property
> `_Property<I, V, S>` descriptor object and the static class-attribute form
> (`type(v).year` / `T.year.fget(v)`) assume `I` is a `Ref<>` to an `object`
> subclass and are **not** emitted for value types — read the property on an
> instance. Used by the stdlib `datetime` (`d.year`, `td.days`, ...) and
> `uuid` (`u.hex`, `u.urn`, `u.version`, `u.variant`).

| Python source | Transpiled C++ |
|---|---|
| `@property def age(self) -> int: ...` | renamed to `__natpy_get_age()` (a real C++ member) |
| `@age.setter def age(self, value: int) -> None: ...` | renamed to `__natpy_set_age(int64_t value)` |
| `@age.deleter def age(self) -> None: ...` | renamed to `__natpy_del_age()` |
| property descriptor singleton | one `_Property<Ref<MyClass>, int64_t, int64_t>` instance per property (no per-property class; the last two arguments are the getter's and the setter's value types), built on first use by `MyClass::type_npy7`'s accessor `template <typename __natpy_D = void> Ref<...> __prop_<name>()` (one per process through the registry; only a translation unit that reads `MyClass.age` instantiates the descriptor) |
| per-class type descriptor | nested `MyClass::type_npy7` (virtually inherits its compiled bases' `type_npy7`, else `NatPy::rt::type` directly -- the runtime library, not `natpy_stdlib/builtins.py`); it records the class it describes in `natpy_described` (runtime-type-info.md §6) and is on NTI's primary chain exactly when `MyClass` is. A generic class or an interface whose descriptor would carry nothing of its own has none: `using type_npy7 = NatPy::rt::generic_type;` (see "Erased descriptors of generic classes and interfaces" below) |
| `MyClass.age` (class-level) | `NatPy::<module>::MyClass::s__class__()->template __prop_age<>()` |
| `type(x)` / `x.__class__` on a reference class | `NatPy::rt::natpy_cast_object<Ref<C::type_npy7>>(NatPy::rt::natpy_dynamic_class(x))` (C = `x`'s static type; `natpy_dynamic_class(x)` is `x->__class__()`, dispatched through the object's class's `NatpyDynOps`, runtime-type-info.md §3a, then a sound NTI downcast of the descriptor); on an interface-typed or `object`-typed `x`, the flat `NatPy::rt::natpy_dynamic_class(x)` |
| `type(x).age` / `x.__class__.age` | same expression as above, then `->template __prop_age<>()` |
| `type(x)` on a value type | `NatPy::<module>::MyValue::s__class__()` (already concrete, no downcast) |
| `type(x)` otherwise (unknown / abstract) | `NatPy::rt::__type()` (builtin `type` singleton, object.h) |
| `MyClass` used as a value (`x = MyClass`, `MyClass == MyClass`) | `NatPy::<module>::MyClass::s__class__()` |
| `MyClass::s__class__()` | `static Ref<MyClass::type_npy7>`, lazily `natpy_make_ref<MyClass::type_npy7>()` (an erased class's: `natpy_generic_class_of(natpy_type_info<Box<T>>(), "Box", "<module>")`); a reference class's instances reach it through `object`'s non-virtual `Ref<NatPy::rt::type> __class__()`, the `cls` entry of the most-derived class's `NatpyDynOps` (still flat -- the *caller* downcasts, see above) |
| `type`-typed value's `__class__` | `NatPy::rt::__type()` (the self-referential singleton) |
| `type_value.__name__` / `type_value.__module__` | `->__name__` / `->__module__` on the type value (a fresh `Ref<str>` wrapping the field -- see below) |
| `obj.age` (read) | `obj->__natpy_get_age()` |
| `obj.age = v` (write) | `obj->__natpy_set_age(v)` (setter-arg passing per `S`'s `ParamPassing`; `v` checked against the setter's value type) |
| `obj.age += v` (augmented) | `obj->__natpy_set_age(obj->__natpy_get_age() + v)`, with a non-trivial `obj` evaluated once into a local |
| `del obj.age` (delete) | `obj->__natpy_del_age()` |
| `property(...)` / `Property(...)` / 3-arg `type(...)` | compile error — use the decorator |

### The decorated methods

`@property`, `@<name>.setter`, and `@<name>.deleter` (each decorating a
method whose own name is `<name>`) are detected at S2 outlining
([pipeline.md](../04-compiler-internals/pipeline.md)) and their signatures
are **renamed** to `__natpy_get_<name>` / `__natpy_set_<name>` /
`__natpy_del_<name>` (outline.cpp's `extract_function_sig`). These stay
ordinary C++ members of the class — codegen emits them exactly as any other
method, so on a reference class a getter takes a mutable `this` like every
other method: it may call other (overridable) methods on `self` and cache
into its own fields, exactly as in Python (only a frozen `@value_type`'s
methods, getters included, are `const`) — and are grouped, by their original
name, into `ClassDecl::properties` (indexing into the class's own `methods`).
S4 resolution re-groups them into `PropertyInfo` entries (getter/setter/deleter
method indexes, plus the property's two value types — the getter's return
type and the setter's value parameter type), validating that a setter takes a
value parameter and that a setter/deleter only attaches to a real getter.

**Asymmetric properties.** As in mypy, the setter's value type need not equal
the getter's return type (a `T | None` getter over a `T` setter, a `list[T]`
getter over an `Iterable[T]` setter, ...). A read (`obj.p`) is typed by the
getter's return; a write (`obj.p = v`, and a tuple-unpacking target) is
checked against the setter's parameter — so `obj.p = None` is rejected when
the setter's parameter isn't nullable even if the getter's return is. An
augmented assignment (`obj.p += v`) reads through the getter and writes the
operator's result back through the setter, so that result is checked against
the setter's value type too, and a getter-only property rejects it like a
plain write.

### Getters are `noexcept` by default

A getter is C++ `noexcept` whenever the getter of the class that first declares
the property (its *root*) provably cannot raise
([noexcept-inference.md](../04-compiler-internals/noexcept-inference.md) §4) —
on any class, overridable or not, so a read through a base-typed handle needs no
exception path. The root fixes the contract for the whole override family:
under a `noexcept` root every override is emitted `noexcept`, and an override
that may raise is a compile error naming the base. A root that may raise stays
non-`noexcept` and leaves its overrides free. `@__noexcept__(False)` on the root
lifts the contract deliberately — the way to let subclasses raise from a getter
whose base version cannot — and is rejected on an override; an abstract root is
`noexcept` only with an explicit `@__noexcept__`. Setters and deleters are not
covered: they follow the ordinary rule (marked only when no subclass can
override them).

```python
from natpy import __noexcept__

class Shape:
    @property
    def width(self) -> int:          # noexcept: cannot raise
        return self._w

    @property
    @__noexcept__(False)
    def label(self) -> str:          # not noexcept: subclasses may raise
        return "shape"
```

### No per-property descriptor class

There is no synthesized per-property C++ class. `_Property[I, V, S]`
(`natpy_stdlib/builtins.py`) is itself **concrete** — `fget`/`fset`/`fdel`
are plain `Callable`-typed fields, set once in `__init__` (`V` is the
getter's value type, `S` the setter's):

```python
class _Property[I, V, S](property):
    fget: Callable[[I], V]
    fset: Callable[[I, S], None]
    fdel: Callable[[I], None]

    def __init__(self, fget: Callable[[I], V], fset: Callable[[I, S], None],
                 fdel: Callable[[I], None]) -> None:
        self.fget = fget
        self.fset = fset
        self.fdel = fdel
```

Each property becomes a single, direct instantiation of this generic class —
`_Property<Ref<MyClass>, int64_t, int64_t>` — constructed once by its accessor function
(below) from bare pointer-to-member-function expressions
(`&MyClass::__natpy_get_<name>` / `&MyClass::__natpy_set_<name>` /
`&MyClass::__natpy_del_<name>`, falling back to a generic no-op lambda
`[](auto&&...) {}` when the user declared no setter/deleter) — `_Property<I,
V, S>`'s `fget`/`fset`/`fdel` fields stay `Callable[[I],V]`-shaped
(`NatPy::rt::Function<V(I)>` in C++), and a pointer-to-member-function converts
into that implicitly via `std::invoke`'s pointer-like dispatch rule
(`Ref<T>::operator*()` supplies the `T&` a raw pmf call needs), still
dispatching virtually. Codegen
(`emit_header.cpp`/`emit_source.cpp`) builds the accessor body directly as
raw C++ text, the same way it builds any other constructor-call
expression.

Calling a `Callable`-typed *field* like `fget`/`fset`/`fdel` (as opposed to a
method) is itself an ordinary, general checker capability, not a
`Property`-specific special case: when an attribute-call's callee resolves to
no method, the checker (`sema/checker.cpp`'s `type_of_callable_field_call`)
falls back to a `Callable`-typed field of that name, substituting its
declared argument/return types through the receiver's concrete generic
instantiation exactly like an ordinary generic method call would. This is
what makes both `Property.__get__`'s `self.fget(cast(I, instance))` and a
direct user call like `type(a).v.fset(a, x)` (`property_class_descriptor.py`)
type-check correctly.

The per-class **type** descriptor lives fully in codegen, not as a synthesized
AST class. Every NatPy-compiled class (value
types and reference classes alike; stdlib builtins included) emits a nested
`MyClass::type_npy7` class carrying its `__name__`/`__module__` values (inherited
from `NatPy::rt::type`, object.h -- `type` itself is a runtime-library class,
not a `natpy_stdlib/builtins.py` one, so `object.__class__` can name it
without depending on the stdlib layer at all; its `__name__`/`__module__`
fields are `std::string_view`, not `str`, for the same reason -- always
compile-time constants) and its own declared/overridden properties (as
`__prop_<name>()` accessors — see "`type[C]`" below for the full shape,
including base-chaining and the `s__class__()`/`__class__()` return-type
split). Generics work naturally: a class template's members are the nested
`A<T>::type_npy7`, `A<T>::s__class__()` -- where `A<T>::type_npy7` is the runtime's
shared `generic_type` unless `A` needs a descriptor of its own (next section).

Your user code never names `_Property<I, V, S>`'s template arguments directly; it
reaches a property's descriptor through the nested `type_npy7` class's own
accessor, described next.

### No free accessor functions

There is no module-scope accessor function for a property's `_Property<I, V, S>`
singleton — every property-descriptor read (`MyClass.age`, `A[int].age`, a
`type[C]`-typed variable's `.age`, and `type(x).age`/`x.__class__.age` too)
lowers to a plain, statically-typed C++ call of the nested `type` class's own
`__prop_age()` accessor. This holds cross-module too: `OtherModule::MyClass::
s__class__()->template __prop_age<>()` is reachable wherever `MyClass`'s header
is included, so no separate declaration is needed for cross-module access.

The accessor is an inline member template whose body depends on its parameter,
and it builds the descriptor on its first call. A translation unit that never
reads `MyClass.age` therefore never instantiates `_Property<I, V, S>` or the
three `Callable`s it holds. The descriptor is one per process, found through
the owner's registry under a key mixing the class's dotted name, the property
name and the type arguments' ids, so `MyClass.age is MyClass.age` holds across
shared-library images too (shared-libraries.md I2).

`type(x)`/`x.__class__` recover the concrete type via a runtime downcast
(see "`type[C]`" below), so no free accessor function is needed to give
`type(x).age` something to route through.

### Generic classes with properties

`@property` (and `@<name>.setter` / `@<name>.deleter`) works inside a generic
class exactly as in a concrete class: the accessor methods
`__natpy_get_<name>` / `__natpy_set_<name>` are ordinary members of the class
template, so each concrete instantiation carries its own
`_Property<Ref<Class<T>>, V, S>` singleton. A property whose value type is the
class's own type parameter (`@property def value(self) -> T`) round-trips the
concrete `T` through the getter/setter at that instantiation. Properties are
inherited and overridden across generic subclasses (`class Sub[T](Base[T])`)
by the ordinary method-not-overridden / method-overridden rules, and the
getter/setter — like any virtual member — vtable-dispatch through a base-class
reference to the most-derived override. A generic class's nested `type_npy7` (and
its `__prop_<name>` members) is itself, like any other member of a class
template, defined **entirely inline in the header** (like any generic
definition, generics.md §4), so an importing module can reach `A[int].prop`
— and its `__get__`/`__set__`/`fget`/`fset` — cross-module with a concrete
instantiation; the `.cpp` emits no out-of-line definition for it. This is
exercised cross-module in the `type_wide` fixture (`boxes.Crate[T]`,
`boxes.Tagged[T]` + its subclasses, and the generic 3-level
`GenShape[T]`/`GenCollider[T]`/`GenCircle[T]` hierarchy).

### Erased descriptors of generic classes and interfaces

A generic class's descriptor is a member of a class template, so every translation unit that instantiates `Box[int]`
would compile one descriptor class per instantiation -- constructor, vtable, NTI accessors, its bases' descriptors --
for an object that, unless the class has properties, holds nothing but `__name__`, `__module__` and the TypeInfo it
describes. Such a class has no descriptor class at all: `Box<T>::type_npy7` is an alias of the runtime class
`NatPy::rt::generic_type` (`natpy_rt/object.h`), and `Box<T>::s__class__()` returns
`natpy_generic_class_of(natpy_type_info<Box<T>>(), "Box", "<module>")`, a non-template function the `builtins` owner
defines once. It makes one `generic_type` per instantiation per process, in the process registry under the id the
descriptor class would have had, and caches the handle in the instantiation's TypeInfo
([runtime-type-info.md §7](runtime-type-info.md)). `type(x)`, `x.__class__`, `Box[int]` as a value, `__name__`,
`repr`, identity, `isinstance(x, t)` and `issubclass` behave as with a descriptor class: they read the name, the
module and the described TypeInfo (`natpy_described`), never the descriptor's own C++ class.

A non-generic interface's descriptor is erased the same way (`Sized::type_npy7` is `generic_type`, its
`s__class__()` the same call), so that a generic class implementing it still converts: a descriptor class can derive
from an interface's descriptor, an alias of one shared class cannot. The rule (sema's `class_descriptor_is_erased`)
is: a reference class that is generic or an interface, has no property of its own, and whose compiled bases are all
erased too. Every compiled ancestor of an erased class is therefore erased, and every descriptor class whose class
derives from an erased one derives (virtually) from `generic_type`, once however many erased bases it has -- so
`type[C]` converts to the `type[...]` of every ancestor exactly as with descriptor classes: `t: type[Sized] =
list[int]`, `type[Box[int]]` from `type[Sub[int]]`, `type[Iface]` from a concrete class's. A class with a property,
or with a non-erased base (a generic class with a property, `IO`, `array`, or any non-interface, non-generic class),
keeps its descriptor class. An erased descriptor's own type says nothing about which class it describes, which is
sound because no lowering downcasts to it to learn that: `type(x)` of an interface-typed value is the flat `type`
([runtime-type-info.md §5a](runtime-type-info.md)), and of a generic-typed value one `generic_type` (the object's
class object derives from it). A `type[T]` parameter recovers `T` from its descriptor's `natpy_instance`, which
`generic_type` does not have, so a call binding `T` to an erased class, or forwarding an enclosing `type[U]`
parameter, spells both template arguments (`f<Box<int64_t>::type_npy7, Ref<Box<int64_t>>>(...)`).

A class whose fields or signatures name `type[C]` is defined after `C`, whose nested `type_npy7` the C++ type is; a class
may name its own. Where `C` needs that class first in turn (it derives from it, or names its `type[...]`), no order works
and the program is rejected: declare the slot as a bare `type`, or as the `type[...]` of a common base.

### `type(x)` / `x.__class__` / bare class name

> **Deliberate divergence from CPython (property descriptor through a
> non-root class).** A property's getter/setter are ordinary (virtual) members,
> and the descriptor's `fget`/`fset` are pointer-to-member-function
> expressions targeting `instance->__natpy_get_<name>()` / `__natpy_set_<name>()`
> (see "The decorated methods" above). So a *base-class descriptor* also dispatches
> virtually: `Shape.name.__get__(circle)` runs the most-derived `Circle`
> getter ("shape:..."), whereas CPython's inherited `Shape.name` descriptor
> carries the base's `fget` and returns the base value. Instance access and
> the *most-derived* descriptor (`Circle.name.__get__(c)`) agree with CPython
> in both models; the divergence is observable only when explicitly invoking
> the descriptor protocol through an intermediate-class descriptor name. The
> differential `type_wide` fixture therefore asserts only the instance-access
> and most-derived-descriptor forms (which agree) and exercises
> virtual-property-dispatch through a middle-class *reference*.

`type(x)` with a single argument is the introspective call, and
`x.__class__` is the equivalent attribute form. Both resolve to the receiver's
class as the concrete `type[C]` value (C = `x`'s own resolved static type —
see "`type[C]`" below for what that means and why it's sound): a
reference-class instance via `x->__class__()` (dispatched to the most-derived
class through its `NatpyDynOps` table,
[runtime-type-info.md §3a](runtime-type-info.md)) downcast to `Ref<C::type_npy7>`, a value type via
`MyValue::s__class__()` (already concrete, no downcast needed), and a
`type`-typed receiver via itself. Unknown/abstract receivers fall back to the
builtin `NatPy::rt::__type()` singleton (`NatPy::rt::type`, object.h -- the
runtime library, not `natpy_stdlib/builtins.py`, so `object.__class__` and
every other class's own `type` can name it with no stdlib dependency; its
`__name__`/`__module__` are `"type"`/`"builtins"`).

A bare **class name used as a value** (`x = MyClass`, `MyClass == MyClass`,
`MyClass.__name__`) resolves to `MyClass::s__class__()` — so two same-class
references are pointer-identical (`==` compares reference identity over the
shared singleton), `MyClass != OtherClass` holds, and `MyClass` is assignable
to a `type`-typed variable.

`__module__` on any receiver (a type value, or an instance via its class)
maps onto the type value's own `__module__` field (`std::string_view`,
object.h) — read through a fresh `Ref<str>` wrapping that field, since
`__module__` is checked as ordinary `str` (CPython's own type) even though
the underlying storage is a bare view, not a `str`. CPython resolves
`instance.__module__` by walking through to the instance's class, and
NatPy's checker matches that.

**`__name__` does not follow the same rule.** In real CPython `__name__` is
a `type`-level (metaclass) attribute — `SomeClass.__name__` works, but a
plain instance's `__name__` is a genuine `AttributeError`
(`class A: pass; A().__name__` raises; `A().__module__` does not). NatPy's
checker (`sema/checker.cpp`'s `type_of_attribute`) enforces the same split:
`__name__` resolves (through the same `Ref<str>`-wrapping field read as
`__module__`) only on a type value — a bare class name, `type(x)`,
`x.__class__`, or any other `type[C]`-typed (or flat, unparametrized `type`)
expression — or on a directly-named function (below); a plain instance
receiver is a compile-time error. A 0-arg or 2+-arg `type(...)`
call is a misuse and hits the constructor-rejection diagnostic below.

#### `fn.__name__` on a directly-named function

The one other shape `__name__` accepts: `fn.__name__` where `fn` is a bare
identifier that resolves directly to a real function declaration (a
module-level `def`), not a variable/parameter holding a `Callable` value —
e.g. `registry.add_test_method(test_foo, test_foo.__name__)`
(`tests/cases/test_registry.py`'s `ITestRegistry` pattern,
[testing.md §5.1](../04-compiler-internals/testing.md)). This resolves
purely at compile time to a string constant (`sema/checker.cpp`'s
`type_of_attribute` recognizes the `Attribute(value=Name, attr="__name__")`
shape against the module's own function table before falling through to the
type-value handling above), since NatPy functions are lowered to plain
callables/closures with no runtime name metadata to read at all — there is
no function-object type to carry a `__name__` field the way `type` does.
Consequently, `some_var.__name__` where `some_var: Callable[...]` holds a
function value (rather than being a direct reference to the function's own
name) is also a compile-time error, for the same reason a plain instance is:
neither has anything for `__name__` to read.

### `type[C]` — the concrete, parametrized class-value type

A class value is read, compared and tested (`issubclass`, `isinstance(x, t)`, its class-level attributes), but
never called: `t()` on a `type`/`type[C]` value is a compile error, since a class is constructed by its name
(`C(...)`, or `cls(...)` inside a classmethod, which names its class statically). A class with no compiled
descriptor (`int`, `float`, `bool`, `object`, a runtime exception) makes `type[C]` the flat `type`
([runtime-type-info.md §5a](runtime-type-info.md)).

`isinstance(x, t)` with `t: type[C]` narrows `x` to `C` where the test holds (whatever class `t` holds at run
time is `C` or a subclass), and with `t: type[T]` -- a type parameter -- to `T`; a flat `type` proves nothing.

`type[C]` is a genuine, assignable, attribute-accessible static type,
parametrized like `list[T]` — unlike the flat, unparametrized `type`, which
carries no memory of *which* class a value denotes (still used as the
fallback whenever `C` can't be resolved to a real class at all — an
`object`-typed receiver, say). Every form below carries the concrete
`type[C]`:

- A bare, unshadowed class name used as a value (`x = MyClass`) types as
  `type[MyClass]`.
- A fully-subscripted generic class name used as a value (`Box[int]`, when
  not immediately followed by `.attr`) types as `type[Box[int]]`.
- `type(x)` and `x.__class__` type as `type[C]`, where `C` is `x`'s own
  resolved static type (not necessarily `x`'s exact runtime class, which
  could be a subclass — see the soundness note below).
- Any other expression statically annotated `type[C]` (a variable, a
  parameter, a return type) carries that same concrete type.

`type[Derived]` is assignable to a `type[Base]`-typed variable, mirroring
ordinary instance-reference covariance (`Ref<Derived>` → `Ref<Base>`).
Comparing two differently-parametrized `type[A]`/`type[B]` values (even for
statically-unrelated `A`/`B`) stays legal, exactly like comparing two flat
`type` values — the parametrization is a purely static refinement, not a
runtime distinction.

**Recovering `type[C]` from `type(x)`/`x.__class__` needs a runtime
downcast, not a covariant return type — and that downcast is provably
sound.** `x->__class__()` reaches the most-derived class through one
`NatpyDynOps` entry whose signature is the same for every class
([runtime-type-info.md §3a](runtime-type-info.md)), so it returns the flat,
erased `Ref<NatPy::rt::type>` — there is no per-class return type to be
covariant in (a C++ virtual could not have offered one either:
`Ref<Derived::type_npy7>` cannot override `Ref<Base::type_npy7>` the way a raw
pointer/reference return could). But the *caller*, which knows `x`'s static type `C` at the call
site, downcasts that result with `NatPy::rt::natpy_cast_object<Ref<C::type_npy7>>(...)`
(the same NTI-backed helper `isinstance()`-narrowing already uses,
[runtime-type-info.md §5](runtime-type-info.md)) immediately after the call. This
is sound, not just legal: `x`'s runtime object is guaranteed to be
`C`-or-a-subclass (that's what "static type is `C`" means), so its `.type_npy7`
object is guaranteed to be `C::type_npy7`-or-a-subclass too. The downcast can
never actually fail. It is a lookup only because C++ has no *unchecked*
downcast through a virtual base: descriptors inherit their bases' descriptors
virtually, so the descriptor subobject's offset is the concrete descriptor's,
read from its TypeInfo in O(1).

`X.name` attribute resolution (the property-descriptor read documented above)
is keyed on this: whenever an expression's static type is `type[C]` for some
concrete `C`, `.name` on it resolves against `C`'s own property, exactly like
`MyClass.name` already did — so a `type[C]`-typed variable, or now `type(x)`/
`x.__class__` directly, all reach the same descriptors a bare class name
does, with no free accessor function involved at all (see "No free accessor
functions" above):

```python
sq_typ: type[Square] = Square
assert sq_typ.area.fget(Square(6)) == 36
assert type(Square(6)).area.fget(Square(6)) == 36  # the type(x) form
```

Codegen realizes this by giving the generated nested `type_npy7` class one
accessor per declared or overridden property (`__prop_<name>()`, prefixed to
avoid colliding with `NatPy::rt::type`'s own inherited `__name__`/
`__module__` identity fields — a Python property is free to be named
`__name__` or `__module__`), which returns the process-wide descriptor built
on first use. Each class's nested `type_npy7` virtually inherits its own
compiled bases' `type_npy7` (`generic_type` for an erased one; so an
inherited-but-not-overridden property is exposed automatically via ordinary
C++ member inheritance, and `Derived.age is Base.age`, as in CPython), and `s__class__()`'s declared return type is the
concrete `Ref<type_npy7>` rather than the flat `Ref<NatPy::rt::type>` — this is
what lets a bare class name or a `type[C]`-typed variable carry the concrete
C++ type all the way through.

> Property descriptors are reached through non-virtual C++ **member functions**, so *which* `Property`
> object a `type[Base]`-typed handle reaches is resolved statically (`Base`'s
> own member, even when the handle is holding a widened `type[Derived]` value
> at runtime, via the covariant assignment above). But that object's `fget`/
> `fset` still target the instance's *virtual*
> `__natpy_get_<name>`/`__natpy_set_<name>` — the same mechanism the
> divergence note above describes — so invoking `.fget`/`.fset` (or
> `.__get__`/`.__set__`) on `Base`'s own property object with a `Derived`
> instance runs `Derived`'s override, not `Base`'s. The only thing
> that differs between reaching the property through `Base`'s object versus
> `Derived`'s is the C++ template instantiation identity
> (`Property<Ref<Base>, V>` vs. `Property<Ref<Derived>, V>`), never the
> observable getter/setter *result* — so this is not a separate divergence
> from the one above. Exercised by `tests/cases/value_types_dataclasses.py`.

### `property(...)` constructor rejection

The `property` / `Property` classes are declared in `natpy_stdlib/builtins.py`
(see [builtins.md §3b](../05-stdlib/builtins.md)); `type` is a runtime-library
class instead (`NatPy::rt::type`, object.h — see this section's own note
above). All three name a real type, but their **constructor forms are
rejected at type-check** when the callee
resolves to the builtin by identity (module + name): 3-arg `type(...)`, and
any `property(...)`/`Property(...)` constructor call, all produce the
diagnostic

```
property(...) constructor syntax is not supported; use the @property decorator
```

The decorator (and the descriptor/class synthesis above) is the only
supported way to obtain a property or describe a class. A user class named
`property` in a *different* module is unaffected — the check is by identity,
not spelling.

### The interface-classification rule that enables this

`_Property[I, V, S]` subclasses the abstract `property` while adding **concrete**
wrapper bodies for `__get__`/`__set__`/`__delete__` (`self.fget(cast(I, instance))`,
etc. — real `typing.cast(type, value)`, type-first) plus real
`fget`/`fset`/`fdel` fields set in `__init__`. The interface
classifier (`sema/types.cpp`) treats a fieldless class that
inherits an interface as **itself an interface only when none of its own
methods are concrete**. A class that adds a real method body to an interface
base (like `_Property[I, V, S]` overriding `property.__get__`) is a
**Reference** class that *implements* the interface, so `_Property[I, V, S]` is
a concrete, directly-instantiable class rather than a shape-only interface.

`del` (`del obj.age`) — see
[control-flow.md](../03-semantics/control-flow.md) for the statement-level details. It is
deliberately minimal (attribute and name targets only).

## Open design questions

- **`del` is limited to attribute + name targets.** The delete statement
  supports `del obj.attr` and `del name`; subscript/`del x[i]` deletion is
  not implemented.

## See also

- [../03-semantics/dunder-methods.md](../03-semantics/dunder-methods.md) —
  why arbitrary user-defined descriptors (`__get__`/`__set__`/`__delete__`/
  `__set_name__` outside the `@property` mechanism §7 covers) and dynamic
  attribute hooks (`__getattr__`/`__setattr__`/`__getattribute__`/`__dir__`)
  are permanently out of scope for NatPy's statically-resolved attribute
  model.
- [memory-model.md](memory-model.md) — `object` and the canonical `Ref<T>`,
  plus the `Boxed<T>` boxing definitions.
- [value-vs-reference.md](value-vs-reference.md) — `@value_type` dataclasses and
  the boxing story end-to-end.
- [nullability.md](nullability.md) — `NullableRef<T>`.
