# Functions and Calls — Signatures, Argument Binding, Defaults

> How function/method signatures are emitted to C++ and how a Python call site
> (positional arguments, keyword arguments, defaulted parameters) is lowered to
> an idiomatic, **positional** C++ call using native C++ default arguments.

NatPy keeps Python's observable call semantics — keyword reordering, default
substitution, "missing required argument" errors — while emitting C++ that has
no keyword syntax at all. The compiler performs argument **binding** at the call
site and emits every call as positional. Defaulted parameters lower to native
C++ default arguments, so a trailing suffix of omitted defaulted parameters
costs nothing: C++ applies the default itself.

## 1. Signature emission

The per-parameter C++ type is chosen from the table in
[value-vs-reference.md §4](../01-type-system/value-vs-reference.md) -- a fixed tuple
or `@value_type` is always `const T&`, from its type alone (§4a), with the callee
copying a parameter it writes and the caller copying an argument the call could
change. This document governs only *where* the parameter sits and *how* `self` /
`cls` are handled.

| NatPy kind      | Python source                                      | Emitted C++                                                  | Receiver slot                                    |
|-----------------|----------------------------------------------------|--------------------------------------------------------------|--------------------------------------------------|
| Free function   | `def fn(a, b=20) -> R`                             | `R fn(Ta a, Tb b = 20)` inside `namespace NatPy::<module>`   | —                                                |
| Instance method | `def m(self, a, b=20) -> R` inside `class C`       | `R C::m(Ta a, Tb b = 20)` (member)                           | `self` → implicit `this` (no explicit parameter) |
| `@staticmethod` | `@staticmethod def m(a) -> R` inside `class C`     | `static R C::m(Ta a)`                                        | no receiver                                      |
| `@classmethod`  | `@classmethod def m(cls, a) -> R` inside `class C` | `static R C::m(Ta a)` (the `cls` parameter is dropped)       | `cls` stripped                                   |

The instance-method and `@classmethod` / `@staticmethod` shapes reuse the rules
in [modules.md §4](modules.md); this document only adds the default-argument
spelling for the trailing defaulted parameters.

`self`/`cls` are **positional, not reserved names** — matching CPython: the
receiver is always a non-static method's *first* parameter, whatever it is
spelled (`def m(this, ...)` and `@classmethod def m(klass, ...)` both work
identically to the conventional spelling). The compiler strips/substitutes by
position, not by matching the literal strings `"self"`/`"cls"`.

Python requires defaulted parameters to form a **trailing suffix** of the
parameter list (after any required parameters). C++ default arguments obey the
same rule, so the emitted signature maps 1:1:

```python
# Python (NatPy source)
class C:
    def fn(self, a: int, b: int = 20, z: MC | None = None) -> int:
        ...
```

```cpp
// C++ (emitted) — inside namespace NatPy::<module> { ... }.
class MC : public object { /* ... */ };

class C : public object {
public:
    // self -> implicit this. a required; b and z defaulted.
    int64_t fn(int64_t a, int64_t b = 20, NullableRef<MC> z = nullptr) {
        /* ... */
    }
};
```

### Borrowed parameters (`+0` convention)

The S5.5 ownership analysis
([refcount-elision.md](../04-compiler-internals/refcount-elision.md), on by
default) rewrites a **free function**'s or **`@staticmethod`**'s reference
parameter to a non-owning `T*` when the body only ever dereferences it —
never stores, returns, containerises, captures, or passes it to an owning
slot. (A capture into a `key=` / predicate lambda for a synchronous stdlib
HOF — `sorted` / `min` / `max` / `map` / `filter` / `any` / `all` /
`reduce` / `list.sort` — does not count as a capture: that callable runs
inline.) The signature becomes `R f(MyClass* obj)`, and every call site
passes the pointer directly (`f(handle.get())`, `f(&local)`,
`f(this)`) with **no `retain`/`release` and no `std::move`**. A parameter
that escapes stays the owning `Ref<T>`; `-fno-refcount-opt` disables the
rewrite entirely. Instance methods, `@classmethod`s and constructors keep
the owning form in v1.

## 2. Default arguments

A Python parameter default is lowered to a native C++ default argument on the
emitted parameter. The default expression is type-checked against the
parameter's own annotated type exactly like a `return` value (checker.cpp's
`check_default_value`: literals, ternaries and constructor calls inside it
retarget to that type as at every other use site,
[generic-variance.md](generic-variance.md)), transpiled from that typed tree
exactly as the same expression would be anywhere else, then placed after `=` in
the signature. Only a bare number/`str`/`bool`/`None` literal is rendered from
its source text.

| Default shape               | Python source                            | Emitted C++ parameter                          |
|-----------------------------|------------------------------------------|------------------------------------------------|
| Primitive literal           | `b: int = 20`                            | `int64_t b = 20`                               |
| Nullable reference, `None`  | `z: MC \| None = None`                   | `NullableRef<MC> z = nullptr`                  |
| Nullable value, `None`      | `x: int \| None = None`                  | `std::optional<int64_t> x = std::nullopt`      |
| Nullable value, literal     | `x: int \| None = 7`                     | `std::optional<int64_t> x = 7`                 |
| Reference construction      | `z: MC = MC()`                           | `Ref<MC> z = natpy_make_ref<MC>()`                   |
| Value-type construction     | `p: Point = Point(1, 2)` (`@value_type`) | `const Point& p = Point(1, 2)`                 |
| Function call               | `n: int = compute()`                     | `int64_t n = compute()`                        |
| Container literal           | `xs: list[str] = ["a"]`                  | `natpy_make_ref<list<Ref<str>>>(std::initializer_list<Ref<str>>{natpy_make_ref<str>("a")})` |
| `object`-typed, box literal | `o: object = 0`                          | `Ref<object> o = natpy_box(static_cast<int64_t>(0))` |

A default that is not a bare literal is emitted from the typed tree the checker
built for it (`TypedModule::default_values`), so any expression works: a
constructor call with arguments (`p: P = P(1, 2)`), a container display with
non-literal elements (`xs: list[Base] = [Left()]`), a ternary (`[Left()] if
FLAG else []`, nested too), a comprehension, a call to a module function. Such
a default is evaluated once, when the `def` runs, into a cell its C++ default
argument reads (§6), so it may name anything the module declares; one that
depends on a type parameter is a function template there. A call that skips a
defaulted parameter -- a middle one before a later keyword, a keyword-only slot
left unset, a slot ahead of `*args`, a `super().__init__(...)` gap -- reads the
same cell from any module; a literal, `()`, a `Final` variable or a member of
the parameter's enum has none and is written again from its syntax, converted to
the slot it fills. A default that a call merely omits at the tail is a native C++
default argument.
A `lambda` parameter default (unless the lambda is called where it stands and the default is a literal,
control-flow.md §2) and a default containing `:=` are rejected with the same diagnostic prefix. A dataclass field's default follows the same
rules, rendered once into the class's `__natpy_default_<field>()` helper
(dataclasses.md §6).

The `= None` spelling follows [nullability.md §1](../01-type-system/nullability.md)
(`constexpr std::nullptr_t None = nullptr;`) and the per-type routing in
[nullability.md §3](../01-type-system/nullability.md): a nullable reference maps
to `nullptr`; a nullable value type maps to `std::nullopt`.

### `Ref<T>` defaults are rejectable

A non-nullable `Ref<T>` cannot bind to `nullptr` (the constructors are deleted,
see [memory-model.md](../01-type-system/memory-model.md)). Therefore:

- `def f(x: MC = None)` **does not type-check** for any `MC`, a reference type, a number or a value type:
  the parameter type is not nullable and `None` is rejected. The
  user must write `x: MC | None = None` to get a nullable default. This is the
  same rule enforced everywhere else in NatPy
  ([AGENTS.md](../../AGENTS.md) rule 4); it is restated here because defaults
  are a common place to be tripped by it.
- `def f(x: MC = MC())` is fine — its default is a constructed `Ref<MC>`, not
  `None`.

## 3. Call-site argument binding

The compiler binds arguments to parameters in the call expression itself and
emits a **positional** C++ call. The C++ side never sees keyword names. The
algorithm mirrors Python's:

```
                Call: fn(positional_args..., keyword=name=value...)
                              │
              ┌───────────────┴───────────────┐
              ▼                               ▼
   1. Fill positional slots       2. Fill remaining slots
      in declaration order           by keyword name
              │                               │
              └───────────────┬───────────────┘
                              ▼
            3. Reject duplicates (slot hit twice)
                              ▼
            4. Reject "too many positional"
                              ▼
            5. Reject "missing required"
                  (every non-defaulted param filled)
                              ▼
            6. Omit trailing defaulted params
               that received no value
                              ▼
            7. Emit positional C++ call
               (receiver obj-> / Class:: first, if a method)
```

Steps:

1. **Positional fill.** Leading positional arguments fill parameter slots in
   declaration order, starting at the slot *after* the receiver for methods
   (`self` / `cls` is supplied by the receiver expression itself, not by user
   arguments).
2. **Keyword fill.** Remaining unfilled slots are filled by keyword name. An
   unknown name is rejected (step 3 only fires on duplicates, so a typo'd name
   surfaces here as "unknown keyword argument").
3. **Duplicates.** A parameter filled by position **and** by keyword, or filled
   by keyword twice, is a transpile-time error.
4. **Too many positional.** More positional arguments than the count of
   *positionally fillable* parameters is a transpile-time error. A
   keyword-only parameter (§8's `*` marker) is never counted as positionally
   fillable — the bound is "positional count ≤ (posonly + positional-or-
   keyword parameter count)", excluding every keyword-only parameter and any
   `*args`/`**kwargs` collector. (Positional-only markers `/` remain **not**
   supported — a separate, still-unimplemented feature; see §8.)
5. **Missing required.** After binding, every parameter **without** a default
   must have a value; otherwise transpile-time error.
6. **Omit defaulted trailing.** Defaulted parameters that received no value are
   **not emitted** as arguments when they form a trailing run: C++ applies its
   native default. A keyword argument can fill a later slot past an unfilled
   defaulted one (`f(a, kw=v)`, `Event(tag=1, old_items=[x])`); C++ has no way
   to skip a positional argument, so such a middle slot is emitted with the
   very default the declaration carries (the rendered default value, a hoisted
   default's `nullptr` sentinel, or a dataclass field's
   `Class::__natpy_default_<field>()` helper). Where the callee has overloads
   (§11, a union parameter's included), the default is written as the slot's
   own type, `static_cast<int64_t>(...)`, which is what tells C++ which one is
   called. The one exception is a generic
   callee's `None`-defaulted parameter whose type mentions an otherwise
   undeduced type parameter (`sorted`'s `key`), which is passed as `{}` so C++
   template argument deduction skips it.
7. **Emit positional.** The call is emitted with arguments in parameter
   declaration order. For a method the receiver is the leftmost (`obj->fn(...)`);
   for a `@staticmethod` / `@classmethod` it is `Class::fn(...)`.

### 3.1 `super()` calls

`super()` — the zero-argument form, the only one NatPy supports — names one
of the enclosing class's **direct bases**, resolved statically from the
enclosing class's own C3 MRO, never `type(self)`'s: for `super().<name>`, the
first class after the enclosing one in that MRO that has `name` (a method, a
property, or a dataclass's synthesized `__init__`; a hand-written runtime base
such as `Exception` is assumed to have it), spelled through the direct base
whose MRO contains it, else the first base (`natpy::sema::super_base_index`,
shared by the checker and codegen; [classes-inheritance.md §1a](../01-type-system/classes-inheritance.md)):
in `class P(Mixin, Base)`, `super().__init__()` reaches `Base.__init__` when
`Mixin` declares none. CPython instead follows the MRO of the instance's
class, which differs only in a cooperative diamond: in `class D(B, C)` with
`B(A)` and `C(A)` both calling `super().who()`, CPython's call in `B` reaches
`C` for a `D` instance. A class whose MRO would send an ancestor's
`super().<name>` somewhere other than NatPy's static target is rejected
(S4's `super_call_mro_divergence`, using each class's recorded
`super_call_names`), never silently compiled to skip the sibling. A `super().<method>(...)` call binds its arguments
against **that base's own signature** using the identical algorithm above, so `*args` packing, `*expr`
spreading, omitted defaults, keyword arguments and the keyword-only bundle
(§8) all behave exactly as they do at any other call site. Only step 7's
emitted form differs: a statically base-qualified `Base::method(...)` on the
implicit `this`, **not** `this->method(...)`, which would re-enter through
virtual dispatch the very override the call exists to escape.

`super().__init__(...)` is no different from any other `super()` call:
`__init__` is an ordinary non-virtual method
([classes-inheritance.md §4a](../01-type-system/classes-inheritance.md)), so
the call binds and emits exactly as above, wherever in the body it was
written. A root class's reaches `object.__init__` and is dropped.

### 3.2 `Base.method(obj, ...)`: an instance method through its class

Calling an instance method through a class with the receiver spelled out runs
exactly that class's method on `obj`, whatever `obj`'s runtime class overrides
-- CPython's unbound-function call. It binds like §3.1's `super()` call (the
first positional argument is the receiver, the rest bind against `Base`'s
signature, defaults and keywords included) and emits the same statically
qualified, non-virtual call through `obj`: `(obj)->Base::method(...)`, or
`Base::method(...)` on the implicit `this` for `self`; a `@value_type`'s method
is called directly on the value. The checker requires the receiver to be an
instance of `Base` (checker.cpp's `type_of_unbound_method_call`).

`Base.__init__(self, ...)` is the explicit spelling of `super().__init__(...)`
naming the base, accepted on the enclosing method's own receiver;
`Base.__init__(other, ...)` would re-run a constructor over another live object,
which the language does not model (dunder-methods.md §1), and is rejected. Also
rejected: the call without a receiver, through a generic class (call it on the
instance, or through `super()`), of an abstract method, and `Base.__init__`
on a dataclass base (write `super().__init__(...)`).

## 4. Worked examples

Same signature throughout:

```python
# Python (NatPy source)
class MC: pass

class C:
    def fn(self, a: int, b: int = 20, z: MC | None = None) -> int:
        ...
```

```cpp
// C++ (emitted) — inside namespace NatPy::<module> { ... }.
class MC : public object { /* ... */ };
class C : public object {
public:
    int64_t fn(int64_t a, int64_t b = 20, NullableRef<MC> z = nullptr) {
        /* ... */
    }
};
```

### All positional

```python
# Python (NatPy source)
obj.fn(1, 2, None)
```

```cpp
// C++ (emitted)
obj->fn(1, 2, nullptr);
```

### Defaults taken

```python
# Python (NatPy source)
obj.fn(1)        # b and z omitted -> C++ native defaults
```

```cpp
// C++ (emitted) — b and z are not emitted; C++ applies 20 and nullptr.
obj->fn(1);
```

### Keyword-only reordering

```python
# Python (NatPy source)
obj.fn(b=10, a=2)          # keywords; a comes from kwarg, not position
```

```cpp
// C++ (emitted) — compiler reorders into declaration order; z omitted.
obj->fn(2, 10);
```

### Keywords + construction

```python
# Python (NatPy source)
obj.fn(b=10, a=3, z=MC())  # MC() default supplied explicitly
```

```cpp
// C++ (emitted) — MC() lowers to natpy_make_ref<MC>().
obj->fn(3, 10, natpy_make_ref<MC>());
```

### Free function (no receiver)

```python
# Python (NatPy source)
def free(a: int, b: int = 20) -> int: ...
free(b=5, a=1)
```

```cpp
// C++ (emitted)
int64_t free(int64_t a, int64_t b = 20) { /* ... */ }
free(1, 5);
```

### `@staticmethod` and `@classmethod` calls

```python
# Python (NatPy source)
class NetworkClient:
    timeout: int
    @staticmethod
    def ping() -> bool: ...
    @classmethod
    def create_default(cls, t: int = 30) -> NetworkClient: ...

NetworkClient.ping()
NetworkClient.create_default()        # t defaulted
NetworkClient.create_default(t=42)     # t from kwarg
```

```cpp
// C++ (emitted) — see modules.md §4 for the cls-stripping rule.
class NetworkClient : public object {
public:
    int64_t timeout;
    static bool ping() { /* ... */ }
    static Ref<NetworkClient> create_default(int64_t t = 30) { /* ... */ }
};

NetworkClient::ping();
NetworkClient::create_default();        // t omitted -> C++ default 30
NetworkClient::create_default(42);      // t from kwarg, reordered to positional
```

The class may also be reached through any other class value: a parametrized
generic class (`Box[int].wrap(5)` → `Box<int64_t>::wrap(5)`) or a `type[C]`
local (`t.create_default()` → `NetworkClient::create_default()`, the receiver
expression itself is not evaluated).

Read as a **value** through the class (`f: Callable[[int], NetworkClient] =
NetworkClient.create_default`), a `@staticmethod`/`@classmethod` is the plain
static-member address `&NetworkClient::create_default` — wrapped in the same
adapter a free-function value gets when a borrowed parameter or a nullable
`Callable` target needs it, and disambiguated by `static_cast` when overloaded
(§11). An instance method read through the class (`NetworkClient.connect`) is
a compile error: it has no bound receiver; read it from an instance instead.

## 5. Compile-time call-site validation

These failures surface during semantic checking, before code is emitted — they
are NatPy's equivalent of Python's `TypeError` at call time:

- **Unknown keyword argument** — a keyword name that does not match any
  parameter of the callable.
- **Duplicate argument** — the same parameter is supplied twice (position +
  keyword, or keyword twice).
- **Too many positional arguments** — more positional arguments than the
  parameter list accepts.
- **Missing required argument** — after binding, a parameter without a default
  has no value.
- **`Ref<T>` defaulted to `None`** — a non-nullable reference parameter has a
  `= None` default; rejected as a *signature* error (not a call-site error),
  see §2.
- **Argument-type mismatch** — an argument's static type does not convert to
  the parameter's declared type (enforced by the general type checker, not
  special-cased here; see [architecture.md §3](../00-overview/architecture.md)).

## 6. Default evaluation semantics

CPython evaluates each default **once, when the `def` statement runs**, and
every call that omits the argument receives that one value. A native C++
default argument, by contrast, is re-evaluated at every call site that omits
it. The two agree for the shapes every module can spell from their syntax, which stay
ordinary inline C++ default arguments (`default_is_spelled_inline`):

- a literal or `None`, a negated literal, `()` (`b: int = 20`, `z: MC | None = None`);
- a member of the enum the parameter takes (`c: Color = Color.RED`);
- a `Final` module constant (`n: int = _COUNT`), which no statement can rebind.

Every other default -- a call (`n: int = next_id()`, `p: MC = MC()`), a
container display or comprehension (`xs: list[int] = []`), a function, class or lambda
(`key: Callable[[int], int] = double`), an operator tree (`x: int = 2 * 3 + 1`), a class
constant, a plain module variable (`k: int = limit`, which a `global` statement may rebind
later), a module attribute -- gets a **once-evaluated cell** (S4's
`assign_default_cells`, `ResolvedParam::default_cell`):

```python
# Python (NatPy source)
def f(x: int, items: list[int] = [], n: int = next_id()) -> None:
    items.append(x)
```

```cpp
// C++ (emitted) -- header
NatPy::rt::Ref<NatPy::builtins::list<int64_t>>& __natpy_default_1f_5items();
int64_t& __natpy_default_1f_1n();
void f(int64_t x, NatPy::rt::Ref<NatPy::builtins::list<int64_t>> items = NatPy::m::__natpy_default_1f_5items(),
       int64_t n = NatPy::m::__natpy_default_1f_1n());

// C++ (emitted) -- source
int64_t& __natpy_default_1f_1n() {
    static int64_t value = NatPy::m::next_id();
    return value;
}
void __natpy_init_module__() {
    ...
    (void)__natpy_default_1f_5items();   // where `def f` stands among the module variables
    (void)__natpy_default_1f_1n();
}
```

- **One evaluation, at def time.** The accessor wraps a function-local static,
  and the module's `__natpy_init_module__` calls it at the position of the
  `def` (a method's: of its `def` in the class body) among the module
  variables' initializers, in source order -- exactly when CPython runs the
  `def`. A call that reaches the function before that point (a module variable
  initializer calling a function defined further down, a `NameError` in
  CPython) evaluates the default then instead of reading unconstructed storage.
- **Shared.** Every omitting call reads the same object, so a mutable default
  is shared across calls, its well-known gotcha included, and a `T | None`
  parameter with a mutable default still receives an explicit `None` (there is
  no `nullptr` sentinel to confuse it with).
- **Across modules.** The cell's name travels in the `.ntpi` (format 30), so a
  call in another module -- or a consumer of a `.natpylib` -- that skips a
  middle default or leaves a keyword-only one unset fills it by reading the
  same cell, whatever the default's shape.
- **Overloads.** An `@overload` set or a union-expanded function shares one
  cell per parameter, as CPython evaluates the implementation's default once;
  where they give the parameter different types, each type has a cell of its
  own. A default that CPython evaluates once (a call, a display) has no single
  type then and is rejected.

A default's expression cannot name a type parameter of its own function (`f: Callable[[T], str] = Box[T].twice` is a
compile error): it is evaluated outside the function's type parameters, and CPython raises `NameError`.

A default whose type or expression depends on a type parameter of the
function or its class has one value per C++ instantiation instead: it keeps the
**per-instantiation hoisting** (a `NullableRef<T>` parameter defaulting to
`nullptr`, swapped for a process-wide cell in the body's prologue,
`should_hoist_default`), so `Bag[int]().put(...)` and `Bag[str]().put(...)`
each share their own default where CPython shares one object across every type
argument. Because that sentinel is `nullptr`, such a default on a parameter
that also accepts `None` (`into: list[T] | None = []`) would swallow an
explicit `None`, and is rejected (`default it to None and build the object in
the body`). An empty tuple default of such a type (`xs: Iterable[T] = ()`) is hoisted too.
A fixed tuple or a `Callable` is held by value and has no `nullptr`, so a default of one that depends on a type parameter
and is evaluated once (`pair: tuple[list[T], int] = ([], 1)`) is rejected as well.

Any other default that depends on a type parameter -- a generic value type's construction (`p: Pair[T] = Pair(None, 7)`),
a function, a class or a static method (`f: Callable[[T], T] = identity`), an empty tuple where the parameter also accepts
`None` (`xs: Iterable[T] | None = ()`) -- has a cell that is a function template of the type parameters it depends on,
declared with the others and defined at the end of the header (`ResolvedParam::default_type_args`):

```cpp
template <typename T>
Pair<T> __natpy_default_3Box_1m_1p() {
    return Pair<T>(std::nullopt, 7);
}
```

The C++ default argument is a call of it, and a call that skips the parameter to pass a later one spells the same call with
the type arguments its receiver and its own binding give (`box->m(NatPy::m::__natpy_default_3Box_1m_1p<int64_t>(), 1)`), from
any module. The value is made anew by each call that omits it; it has no identity to share.

A class-body value (`x: T = value` in a class body) is evaluated the same way,
once, where the class body states it -- see
[classes-inheritance.md §4c](../01-type-system/classes-inheritance.md).

**Container display defaults.** A non-empty display default -- `xs: list[int] = [1, 2]`,
`p: tuple[int, str] = (3, "x")`, `d: dict[str, int] = {"a": 1}`, `names: Sequence[str] =
("a", "b")`, a dataclass field's `pos: tuple[int, int] = (0, 0)`, or one with non-literal
elements such as `[Left()]` -- is a typed expression like any other default, retargeted
to the parameter's own type: a `list[Base]` slot builds a `list[Base]` of `Left`
elements, and for an abstract view (`Sequence[T]`, `Iterable[T]`, `Mapping[K, V]`) the
display keeps its own concrete type, so `Sequence[str] = ("a", "b")` is a real
`tuple[str, ...]` as in CPython.

### 6a. Defaults of an overriding method

CPython takes an omitted argument's default from the method that actually
runs; a C++ default argument comes from the method the call names statically.
They agree as long as every override keeps the overridden method's default --
the same literal or `None`, or, for a value-category parameter (whose
default's identity is unobservable), the same expression. An override that
drops a default the base declares, changes it, or re-evaluates a
reference-typed one into an object of its own is rejected (`override
'Derived.scale' changes the default of 'factor' ...`): a call through a base
reference would silently take the base's default. Default such a parameter to
`None` and compute the value in the body instead. A keyword-only parameter is
free to change its default: the method that runs evaluates it (§8).

## 7. `__call__` callable objects

A user-defined class implementing `__call__` lowers its `__call__` method
directly to C++ `operator()`, so `instance(args)` in Python becomes
`instance(args)` in the emitted C++ — no separate named-method indirection.
This keeps a callable instance a drop-in fit anywhere C++ expects a callable
(`NatPy::rt::Function`, `std::function`, STL algorithms, etc.), consistent with how closures are
typed (see [control-flow.md §2](control-flow.md)).

```python
# Python (NatPy source)
class Multiplier:
    factor: int

    def __call__(self, x: int) -> int:
        return x * self.factor
```

```cpp
// C++ (emitted)
class Multiplier : public object {
public:
    int64_t factor;

    int64_t operator()(int64_t x) const {
        return x * factor;
    }
};

// Usage: Ref<Multiplier> triple = natpy_make_ref<Multiplier>(3);
//        int64_t nine = (*triple)(3);
```

The callee may also be an attribute: `obj.attr(x)` dispatches `__call__` when `attr` is a property or a
non-`Callable` field whose class defines `__call__`. And it may be any expression with a
value -- `table["max"](a, b)`, `make(1)(2)`, a property that returns a `Callable` -- which is evaluated before the
arguments (`TypedAnnotations::calls_value`) and called through its own `__call__` when it is an object.

## 8. Variadic parameters (`*args`, `**kwargs`) and markers (`*`, `/`)

- **`*args`** collects any excess positional arguments into a
  `ListCollection<T>` (`List<T>`) — or, when every call site's variadic
  arguments are statically known to share one type, that concrete `T`; a
  heterogeneous `*args` is typed `list[object]` and boxes non-`object`
  arguments per [value-vs-reference.md §6](../01-type-system/value-vs-reference.md). It
  is a list where CPython has a tuple, a deliberate deviation that lets the body index and iterate it as fast as any other
  `list`: `str(args)` prints `[1, 2]`, `args == (1, 2)` is a compile error and `isinstance(args, tuple)` is `False`;
  `tuple(args)` is a `tuple[T, ...]`. Its items have one static type: PEP 646's `def f[*Ts](*args: *Ts)` is rejected, since
  such a body could only forward its items or read them as `object`, which `*args: object` with `isinstance` does.
  The synthesized C++ parameter itself carries a native default of an empty
  collection (`NatPy::rt::natpy_make_ref<list<T>>()`, the same empty-literal
  construction an explicit `list[T]()` call emits) — mirroring the
  `**kwargs` default just below. An ordinary Python-source call never
  actually relies on it: call-site codegen (`render_vararg_collection`)
  always renders an explicit, possibly-empty collection argument, never an
  omitted one. The default exists for callers this compiler synthesizes
  itself without going through that call-site machinery — chiefly the
  trivial constructor's implicit default-construction of a base whose own
  constructor has a `*args` parameter, which requires that default to
  genuinely exist in C++.
- **`**kwargs`** collects any excess keyword arguments into a
  `dict[str, V]` (emitted as
  `NatPy::rt::Ref<NatPy::builtins::dict<NatPy::rt::Ref<NatPy::builtins::str>, V>>`),
  keyed by the keyword name, with the same native empty-collection default.
- **A call-site `*expr` spread** of a fixed tuple that can be read again (a name, a field of one, or a `(a, b)`
  display) passes its items as arguments of their own, each checked and converted like a written one: `three(*t)`
  is `three(t[0], t[1], t[2])` (`expand_tuple_spreads`, checker.cpp). Any other iterable can only be collected into
  `*args`, since its length is not known at compile time; `print(*src)` prints its items one by one, reading a
  source that is no list or tuple to its end first, and `max(*xs)`/`min(*xs)` are `max(xs)`/`min(xs)`. `range(*src)`
  and `slice(*src)` count their arguments at run time (`_range_of`/`_slice_of`, builtins.py) and raise CPython's
  `TypeError` for a wrong number; a loop over such a `range` is one over a stored `range` value (control-flow.md §3).
  Every other call that is given such a spread is a compile-time error ("cannot spread '*' argument"), the
  compiler-lowered builtins (`len`, `divmod`, `str`, ...) included.
- **A call-site `**expr` spread** (`f(**opts)`) is merged, entry by entry and in call-site order after the named
  keywords, into the callee's own `**kwargs` collection at run time (its keys are not known at compile time), so it
  needs a callee that declares `**kwargs`: `str.format(**kwargs)`, or one `**kwargs` function forwarding to another.
  A spread into a callee with no `**kwargs` parameter is a compile-time error ("cannot spread '**' argument"),
  never a silently dropped argument.
- **Positional-only markers (`/`)** are still **not supported** — a
  separate, unimplemented feature; unaffected by the keyword-only work
  below.
- **Keyword-only markers (`*`)** *are* supported: everything after a bare
  `*` in the parameter list is keyword-only (§5's "too many positional"
  bound already excludes them from positional fillability). Unlike an
  ordinary defaulted parameter, a keyword-only parameter is **not** lowered
  to a native C++ default argument — C++ requires defaults to form a
  trailing suffix, which cannot express CPython's own looser rule that a
  *required* keyword-only parameter may follow a *defaulted*
  positional-or-keyword one (`def f(a: int = 1, *, b: str) -> str`). NatPy
  sidesteps the ordering constraint entirely by bundling **every**
  keyword-only parameter of one signature into a single synthesized C++
  struct, passed as the function's trailing argument:

  - The struct has one field per keyword-only parameter, in declaration order: a required one's
    own type, and `rt::Keyword<T>` (`natpy_rt/keyword.h`) for one with a default, which is empty
    unless the call gives the argument.
  - **Naming**: `<name>__KwOnly` — a namespace-scope struct next to a free
    function's own declaration; a `public` struct *nested inside its own
    class* for a method (so C++'s ordinary class-scope lookup keeps two
    unrelated classes' same-named methods from colliding, with no manual
    name-mangling needed). The trailing struct-typed parameter itself is named `__kw`.
  - **Call site**: the call names the arguments it gives, `f(x, {.sort_keys = true})`, and leaves the
    bundle out when it gives none (`f(x)`): the parameter's default is the empty bundle. The struct's
    type is spelled where C++ needs it, for a template, an overloaded function or a constructor. The
    default expression is evaluated only by the callee, so a generic callee's default never has to name
    its type parameters at a call site where they are not in scope.
  - **Callee prologue**: at function entry, before the rest of the body
    runs, every keyword-only parameter is unpacked into an ordinary local
    binding of that same name: the given value, else the parameter's own default-value expression — the
    same rendering machinery (and, for a mutable/reference-typed default whose identity matters, the
    same once-per-def `static`-cell hoisting, §6) an ordinary defaulted
    parameter already uses. The rest of the function body then references
    the parameter by name exactly as it would any other local, unaware of
    whether the value came from the caller or a default.
  - Offered for a generic function/method, a method on a generic class, and
    `__init__` too, same as any other shape: the bundle struct is itself a
    C++ template whenever a *required* keyword-only parameter's type
    mentions the owning function's/method's own type parameter (never the
    enclosing class's — that one's always already in scope wherever the
    struct is referenced) — safe because a required parameter always
    carries a real, concretely-typed value at every call site for C++20
    aggregate CTAD to deduce that template argument from. `__init__` needs
    nothing special here: it is an ordinary method
    ([classes-inheritance.md §4a](../01-type-system/classes-inheritance.md)),
    so its unpack prologue runs before any of its own body, exactly as every
    other method's does. Two narrow shapes still fall back to the
    ordinary "keyword-only param is just a trailing default C++ parameter"
    lowering: an *optional* keyword-only parameter whose type mentions the
    owning function's/method's own type parameter (an omitting call site
    has no genuinely-typed value to deduce that template argument from),
    and a keyword-only parameter whose type mentions a *method's own* type
    parameter when that method's class is itself generic (a real C++20
    aggregate-CTAD limitation for a template nested inside a template,
    confirmed in at least one compiler this project targets). They take
    every call CPython does; only, adding a keyword-only parameter to one
    changes its C++ signature's arity instead of one struct's layout.
  - **Overrides share one struct per virtual slot**: the struct is part of
    the method's C++ signature, so a method overriding a base method that
    bundles does not declare a struct of its own -- its class gets
    `using <name>__KwOnly = Base<...>::<name>__KwOnly;` instead (through
    whichever ancestor first declares the method, with that ancestor's type
    arguments as the overriding class reaches it, across modules alike). An
    abstract method declares its struct too, so the slot it opens is the
    bundled one. An override whose keyword-only parameters differ (more of
    them, another order, a default where the base has none) declares its own
    struct, and the forwarder in the base's slot fills it from the base's
    ([classes-inheritance.md §5d](../01-type-system/classes-inheritance.md));
    one that drops or renames a keyword-only parameter is rejected.

```python
# Python (NatPy source)
def isclose(a: float, b: float, *, rel_tol: float = 1e-09, abs_tol: float = 0.0) -> bool:
    ...

isclose(1.0, 1.09, rel_tol=0.1)
```

```cpp
// C++ (emitted)
struct isclose__KwOnly {
    rt::Keyword<double> rel_tol;
    rt::Keyword<double> abs_tol;
};

bool isclose(double a, double b, isclose__KwOnly __kw = isclose__KwOnly{}) {
    double rel_tol = __kw.rel_tol ? *__kw.rel_tol : 1e-09;
    double abs_tol = __kw.abs_tol ? *__kw.abs_tol : 0.0;
    /* ... */
}

isclose(1.0, 1.09, {.rel_tol = 0.1});
```

```python
# Python (NatPy source)
def log(level: str, *args: object, **kwargs: object) -> None:
    ...
```

```cpp
// C++ (emitted)
void log(Ref<builtins::str> level, List<Ref<object>> args, Dict<Ref<builtins::str>, Ref<object>> kwargs) {
    /* ... */
}

// log("info", 1, "x", key=True)
//   -> log(natpy_make_ref<builtins::str>(NatPy::rt::StaticStr{"info", 4, 4}),
//           natpy_make_ref<ListCollection<Ref<object>>>({natpy_box(1), natpy_box(natpy_make_ref<builtins::str>(NatPy::rt::StaticStr{"x", 1, 1}))}),
//           natpy_make_ref<DictCollection<Ref<builtins::str>, Ref<object>>>(
//               {{natpy_make_ref<builtins::str>(NatPy::rt::StaticStr{"key", 3, 3}), natpy_box(true)}}));
```

## 9. `fn.__name__` on a directly-named function

`fn.__name__`, where `fn` is a bare identifier resolving directly to a
module-level `def` (not a variable/parameter holding a `Callable` value),
resolves at compile time to a string constant — the function's own name.
NatPy functions have no runtime function-object type to carry a `__name__`
field on (they lower to plain callables/closures), so this only works for a
literal, unshadowed reference to the function's own declaration; a
`Callable`-typed value's `.__name__` is a compile-time error, same as a
plain class instance's (see
[classes-inheritance.md's "`fn.__name__` on a directly-named function"
](../01-type-system/classes-inheritance.md) for the full rule, shared with
`type`-value `__name__`/`__module__`). The motivating use is
[testing.md §5.1](../04-compiler-internals/testing.md)'s `ITestRegistry`
pattern: `registry.add_test_method(test_foo, test_foo.__name__)`.

## 9a. A function as a `Callable` value

A bare reference to a plain function (`apply(f)`, `g: Callable[[int], int] = f`)
is judged by its signature like any `Callable` value: parameters contravariant,
result covariant (generic-variance.md). Where the slot's signature differs, the
value is converted at the slot -- a `takes_object(x: object)` passed for a
`Callable[[int], int]` boxes each argument -- and a slot that passes fewer
arguments than the function declares leaves the trailing ones to their
defaults (`add(a, b=1)` fits `Callable[[int], int]`), through an adapter whose
call uses the function's C++ default arguments. A function collecting
`*args`/`**kwargs` has no fixed signature and is a compile error as a value
(wrap it in a lambda). A `-> None` function's result is covered by
nullability.md §4.

A conditional expression whose arms are callables -- functions, staticmethods,
lambdas -- is one `Callable` value. In a `Callable` slot each arm converts into
the slot's type, and a lambda arm is typed against the slot as a lambda written
there would be. With no slot, the ternary is the `Callable` both arms are, as
Python's typing joins them: the same parameters, and the join of the results --
`Item` and `Item | None` give `Item | None`, a `-> None` arm makes the other
result nullable, two classes meet at their nearest common base -- and a lambda
arm takes its parameter types from the other arm. Arms whose parameters differ,
or whose results meet only at `object`, are a compile error that asks for an
annotation:

```python
def no_item() -> Item | None: ...

f = (lambda: Item(1)) if flag else no_item              # Callable[[], Item | None]
g = (lambda k: Item(k)) if flag else scaled_item        # k: int, from scaled_item(k: int)
h: Callable[[], Item | None] = Factory.seven if flag else (lambda: Item(4))
```

## 10. Compiler-intrinsic builtins as values

`len`, `abs`, `round`, `repr`, `hash`, `ord`, `chr`, `print`, and the
spellings that double as type names — `int`, `float`, `bool`, `str`, `type`
— have no declaration in `natpy_stdlib/builtins.py`
([builtins.md §4](../05-stdlib/builtins.md)). Each is recognized by name in
the checker and lowered inline at the call site, so there is no C++ symbol
for a *value* reference to name.

Referenced as a value, each one is instead lowered to an inline adapter
lambda over the argument type the target slot names:

```python
sorted(words, key=len)      # key=[](auto x) { return x->len(); }
list(map(int, ["1", "2"]))
f: Callable[[list[int]], int] = len
```

The adapter is built as a real `lambda p: <builtin>(p)` in the AST, so every
intrinsic keeps exactly the checking and lowering its direct-call form
already has — the adapted call is an ordinary call.

**A `Callable[[P], R]` slot is what makes a reference a callable**: a
parameter of the surrounding call bound to this argument, a target, field,
return or default declared `Callable[...]`, and the elements of a display or
the arms of a ternary that flows into one (`{"max": max}` for a `dict[str,
Callable[...]]`). A generic function (`max`, `all`, a user's `def first[T]`)
takes its signature from the slot the same way, over any number of
parameters; so does a method with type parameters of its own, read from its class
(`K.first`, static or class method) or from an object. This is the whole disambiguation for `int`/`float`/`bool`/`str`/
`type`, which in every *other* position still name a type — an annotation
(`x: int`), an `isinstance(x, int)` target, a `type[int]`/`list[str]` type
argument. Those positions never resolve a callable, so the type reading is
untouched.

Two consequences:

- The slot's argument type `P` must be concrete at the reference. For a
  generic callee (`sorted[T, U]`, `map[T, U]`) that means the *other*
  arguments must bind it, which is the ordinary case: `sorted(items,
  key=len)` binds `T` from `items`. The adapter's own resolved
  `Callable[[P], R]` type then binds the callee's remaining parameters, so
  the call site emits explicit C++ template arguments — a generic lambda
  cannot be deduced against a `NatPy::rt::Function<U(T)>` parameter.
- A reference with no slot at all (`f = len`, `fn = all if every else any`,
  with no annotation) is a compile-time error naming the forms that work. A
  lambda without parameters needs no slot in a display: `(lambda: 1, lambda:
  2)` holds `Callable[[], int]`s.

`isinstance`/`issubclass`/`cast` are never adaptable: their second argument
is a *type* reference, not a value, so no lambda over ordinary values stands
in for them.

### 10a. A class as a callable value

A method value whose last parameters have defaults the slot does not pass (`f: Callable[[str], int | None] = d.get`) is
lowered to such an adapter too. As the `key=` of `sorted`, `min`, `max` or `list.sort`, a dict's `get` is its `d[k]`: a key
must not be `None` there, so a missing one raises `KeyError`, where CPython raises `TypeError` once it compares it.

As in mypy, a class is a callable taking its constructor's parameters and
returning an instance: an expression that statically names a class — `C`,
`mod.C`, `Box[int]` — flowing into a `Callable[[P...], R]` slot is lowered to
the adapter `lambda p0, ...: C(p0, ...)`, built and checked exactly like an
intrinsic's (the body is an ordinary constructor call, so a dataclass's
synthesized `__init__`, a `@value_type`, a bare generic class's type-argument
inference and an arity mismatch all behave as for a direct call). The slots
are every place a value meets a declared type: a call argument, an annotated
or already-declared local, an attribute or item store, a `return`, a
parameter or field default, a ternary arm and an `or`/`and` operand
(checker.cpp's `retarget_value_to_target`):

```python
class D:
    f: Callable[[int], C]

    def __init__(self, g: Callable[[int], C] | None = None) -> None:
        self.f = C if g is None else g   # [=](auto p0) { return natpy_make_init<C>(p0); }
```

A class reference with no `Callable` slot stays the class object
(`type[C]`); a `type[C]`-typed *variable* is not adapted.

### 10b. An object with a `__call__`

An object whose class (or a base) defines `__call__` flows into a `Callable` slot, at the same places, as that method
bound to it: `run(Greeter("a"))` passes what `run(Greeter("a").__call__)` would. The callable keeps the object alive and
dispatches to a subclass's `__call__`; an overloaded one needs a signature equal to the slot's (§11).

## 11. `@overload`-declared functions and methods

`typing.overload` works as it does for mypy: the `@overload`-decorated stubs
are the signatures callers see, and the undecorated definition that follows
them is the one implementation that runs.

**A union parameter is implicit overload sugar** ([unions.md](../01-type-system/unions.md)):
a function/method with one or more `A | B`-typed parameters (never an
explicit `@overload` set of its own) expands, at compile time, into one
overload per combination of the union parameters' arms (cartesian product,
capped at 64 expansions) — exactly as if it had been written that many times
with explicit `@overload` stubs. Every rule below applies identically to
such an expansion; `ResolvedFunction::is_union_expansion` is the only thing
that distinguishes it from an explicitly-declared set, for diagnostics.

```python
@value_type
@dataclass(frozen=True)
class Span:
    us: int

    @overload
    def __truediv__(self, other: Span) -> float: ...
    @overload
    def __truediv__(self, other: int) -> Span: ...
    def __truediv__(self, other: Span | int) -> float | Span:
        if isinstance(other, Span):
            return self.us / other.us
        return Span(self.us // other)
```

**Call sites bind statically, to the first overload that accepts the
arguments** — mypy's rule, in declaration order. "Accepts" is ordinary
assignability: the same type, `int`/`bool` into `float` and `bool` into
`int`, a subclass into its base, anything into `object`, `T` into
`T | None`, an arm into a value union; a `[...]`/`{...}`/`{k: v}` display argument
is accepted when it retargets to the parameter's element type(s) -- the very rule
assignment and plain calls use ([collections.md §10](../02-runtime-library/collections.md)),
so `{"a": 1}` selects a `dict[str, float]` overload while a `list[int]` variable never
selects a `list[float]` one. The call's type is that overload's
return type (`Span(3) / Span(4)` is a `float`, `Span(8) / 2` a `Span`). No
overload accepting the arguments is a compile-time error. Binary operator
dunders resolve the same way, per operand: `a / b` tries `type(a)`'s
`__truediv__` overloads, then `type(b)`'s `__rtruediv__` overloads, exactly
like the single-signature lookup of [operators-dunders.md
§1](operators-dunders.md).

**Each overload is its own C++ overload, compiled from the implementation's
body.** The body is type-checked once per overload with the parameters
typed as *that* overload declares them, and emitted under the overload's
C++ signature — `double __truediv__(const Span&) const` and
`Span __truediv__(int64_t) const` above; the implementation's own
annotations (`Span | int`) are never emitted. An `isinstance()` the
parameter's static type decides becomes a constant in each copy, and a
branch it rules out is neither checked nor emitted (mypy does not check
unreachable code either): in the `int` copy above the first `return` is
dead, and in the `Span` copy everything after it. `checker.cpp`'s
`static_isinstance_outcome` decides such a test — true when the operand's
type is the target or derives from it, false when no value of that type can
be an instance (a numeric primitive or `@value_type` against an unrelated
target, a reference value against a value type) — and folds `not`/`and`/`or`
over it. Since C++ ranks conversions differently from Python (`int64_t`
converts to `double` and to `bool` equally well), an argument whose type
only promotes or upcasts to the selected overload's parameter is converted
to exactly that type at the call, so C++ always picks the overload the
checker selected.

Rules, each a compile-time error when broken:

- **An overload declares the implementation's parameters** — same names,
  kinds and order; only the annotations differ. A parameter the stub marks
  optional (`= ...`) takes the implementation's default.
- Two overloads may not declare the same parameter types (C++ tells them
  apart by parameter types alone), and keyword-only parameters are not
  supported in an overloaded signature. Two overloads whose *different*
  annotations are the same C++ type (`cython.double` and `float`) are §11a's.
- Supported on free functions, instance/static/class methods (a generic
  class's included), the binary operator dunders (`__add__` ...
  `__rshift__`, `__truediv__`, `__floordiv__`, `__mod__`, `__pow__`,
  `__matmul__`, `__divmod__` and their `__r*__` forms), and — lifted for the
  union-parameter redesign — `__getitem__`/`__setitem__`/`__delitem__`,
  `__init__`, and an abstract method (each C++ overload is `virtual`/pure
  virtual on its own). Every other dunder is reached through a protocol that
  binds one fixed signature (`len()`, `hash()`, `for`, construction outside
  `__init__`), and generators, functions/methods with type parameters of
  their own, and functions with a user-defined decorator still cannot be
  overloaded; a union member that is itself a type parameter, or a union
  parameter on a function/method that has its own type parameters or is a
  nested `def`, is rejected the same way.
- **A subscript read is typed by the `__getitem__` overload its key selects**
  (the first whose key parameter accepts the key's static type), so
  `seq[i]` is the element and `seq[a:b]` is the `slice` overload's result —
  not the first overload's.
- **An overloaded method may override, or be overridden by, another
  overloaded method when both declare the identical ordered set of
  signatures** — each C++ overload then overrides its twin one-for-one.
  Overriding with any other signature set keeps the pre-existing rejection
  (C++ name hiding would silently drop the overloads the other side does not
  redeclare). An overloaded dunder of a type parameter's bound (`def
  f[T: Span](a: T, b: T): return a / b`) cannot be reached through the type
  parameter either: the overload would only be chosen per C++ instantiation,
  so the generic body has no single result type to check against.
- **An overloaded function or method can be used as a value when the target
  type is a `Callable[[...], R]` naming one signature's exact parameter and
  return types** (nullability included) — an annotated assignment, a
  `Callable`-typed parameter (including a positional call argument), or the
  return of a `Callable`-typed function; see
  [unions.md §6](../01-type-system/unions.md) for the full selection rule,
  the emitted `static_cast`, and the "no signature matches" diagnostic. An
  unannotated `c = f` (no such target type in scope) still cannot be used as
  a value — annotate the target with the exact `Callable[...]` shape you
  mean, or wrap the call in a lambda.
- The stubs must be followed by their implementation.

## 11a. Native overloads: a body of their own, and a C++ name of their own

A native scalar computes as C++ does ([primitives.md §2.1](../01-type-system/primitives.md)), and an overload that
takes one should be able to as well: `math.sqrt` on a `cython.double` is `std::sqrt` -- NaN for a negative argument,
no comparison, no raise, `noexcept` -- while `math.sqrt` on a Python `float` keeps CPython's `ValueError`. Two rules
make that expressible in ordinary NatPy Python, for any overload set and not only the stdlib's.

**An `@overload` whose body is more than its placeholder is that overload's own body.** A stub's body is normally a
docstring and `...` (or `pass`); anything else makes it the code that runs for the calls bound to that overload, in
place of the implementation's body, checked against the stub's own annotations. Everything else of §11 holds: the
stub declares the implementation's parameters, takes the implementation's defaults, and the implementation's
`@__inline__` makes it inline too. Its `@__noexcept__` is its own (an overload without a body of its own takes the
implementation's), and noexcept inference judges its own body ([noexcept-inference.md](../04-compiler-internals/noexcept-inference.md)).

```python
@overload
@__noexcept__
def sqrt(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::sqrt(x)")
@overload
def sqrt(x: float) -> float: ...
@__inline__
def sqrt(x: cython.double | float) -> cython.double | float:
    if unlikely(x < 0):
        _domain_error(_EXPECT_NONNEGATIVE, x)   # "expected a nonnegative input, got -2.0", as CPython 3.14
    return __emit_cpp__[float]("std::sqrt(x)")
```

```cpp
inline double sqrt__natpy_overload_0(double x) noexcept { return (std::sqrt(x)); }
inline double sqrt(double x) {
    if (x < INT64_C(0)) [[unlikely]] { /* raise ValueError */ }
    return (std::sqrt(x));
}
```

Only an overload whose parameters name a `cython.*` type may have a body of its own. CPython runs the
implementation for every call and never an overload's body, so an overload a CPython program can call must run the
implementation's, or the program would compute something else compiled than interpreted; a value of a `cython.*` type
only exists in NatPy, so a module that can bind such an overload is NatPy-only already ([primitives.md §2.5](../01-type-system/primitives.md)). A body of its
own on any other overload, and `@__inline__` on a stub, are compile errors.

**Overloads whose parameters are the same C++ types get C++ names of their own.** `cython.double` and `float` are
different NatPy types -- a call binds one or the other exactly ([primitives.md §2.2](../01-type-system/primitives.md))
-- but both are C++ `double`, and C++ tells overloads apart by parameter types alone. When two overloads' parameter
types may be the same C++ types, the first of them that names no `cython.*` type (else the first) keeps the
function's name and every other is emitted as `<name>__natpy_overload_<index>` (`index` its position in the set); its
declaration, definition, every call and every address (`static_cast<double (*)(double)>(&sqrt__natpy_overload_0)` for
a `Callable[[cython.double], cython.double]` slot) spell it, and a library bundle carries it
([library-bundles.md §5.3](../04-compiler-internals/library-bundles.md)). "May be the same" is decided per family,
the same on every target so the emitted names do not depend on it: `float`/`cython.double`; `int`/`int64_t`/
`cython.longlong`/`cython.long`; `uint64_t`/`cython.ulonglong`/`cython.ulong`/`cython.size_t`; `cython.int`/`int32_t`;
`cython.short`/`int16_t`; `bool`/`cython.bint` -- also inside type arguments (`list[float]` and
`list[cython.double]`) and with nullability (`float | None` next to `cython.double | None`). A union parameter
over such types (`x: cython.double | float`) expands into overloads named the same way ([unions.md](../01-type-system/unions.md)).

This applies to free functions. A method's C++ overloads are reached through virtual overriding, member pointers and
C++ operators, none of which has a second name, so two overloads of a method whose parameters are the same C++ types
are a compile error -- with or without bodies of their own -- rather than C++'s `redefinition`.

The stdlib's `math` is the first user: each function with a float32 overload has a `cython.double` one too, and
both have bodies of their own that call `<cmath>` and nothing else (primitives.md §2.3). Fixtures:
`tests/cases/native_math_ieee.py` (the `math` overloads and a user set with a body of its own on a free function and
on a method), `tests/errors/err_overload_own_body.py`.

## 12. `functools.partial`

`partial(f, a, b, kw=c)` is recognized by the checker (a `functools.partial` imported with `from
functools import partial [as p]` or reached as `functools.partial`) and lowered at the call site to
a closure; it is not a call to the stdlib function. `f` may be

- a module function (own or imported, `mod.f` included) that is not generic, overloaded or a
  generator;
- a class, standing for its constructor (`__init__`, or the synthesized dataclass one) -- not a
  generic class;
- a bound method `obj.m` / `self.m` of a non-generic-overload method (not a `@staticmethod` or
  `@classmethod`);
- any `Callable[[P...], R]`-typed value (a local, field or module variable), whose parameters are
  positional-only.

A bound method's `Callable` value owns its receiver: a receiver the refcount-elision pass lowered to a borrowed
`Class*` (a parameter or a borrowing local) is converted to an owning handle first, and `self.m` holds
`natpy_self_ref(this)`, so the value may outlive the call. A `@value_type` receiver is copied. Only the `key=` of
`sorted`/`min`/`max`/`list.sort` holds the raw `this`: the call uses it before it returns.

The result has type `Callable[[remaining...], R]`: the callee's positional parameters after the
bound ones, up to the first one that has a default or is bound by keyword, and `R` is the callee's
return type (`None` included). Parameters with defaults that are not bound stay at their
defaults and are not part of the type -- a `Callable` has no optional parameters, so pass them by
binding them with `kw=value`. The binding rules mirror a call's (§3):

```python
def make_item(name: str, price: int, qty: int = 1, tag: str = "") -> Item: ...

sword = partial(make_item, "sword", price=10)    # Callable[[], Item]
with_tag = partial(make_item, "axe", 5, tag="x") # Callable[[], Item]
named = partial(make_item, "bow")                # Callable[[int], Item]
add3_1 = partial(add3, 1)                        # Callable[[int, int], int]
```

```cpp
// sword = partial(make_item, "sword", price=10)
NatPy::rt::Function<Ref<Item>()> sword = [=]() { return make_item(<"sword">, INT64_C(10)); };
// p = partial(add3, ids.next_id(), 0)
NatPy::rt::Function<int64_t(int64_t)> p = [=, __np_pb0 = ids->next_id()](auto __np_adapter_arg0) {
    return add3(__np_pb0, INT64_C(0), __np_adapter_arg0); };
```

Bound values are evaluated **once**, when `partial` is called, in argument order, and captured by
value: a constant, or a local variable name, is captured directly (the closure copies the local's
value at that moment, so a later rebinding of the local does not reach it, as in CPython);
anything else -- a call, an attribute, an arithmetic expression -- is evaluated into a synthesized
init-capture (`[__np_pb0 = <expr>]`), so `partial(f, ids.next_id())` calls `next_id` once, not once
per call of the result.

The target `f` is evaluated first, once, as well:

- a local name (of a `Callable`, or the receiver of a method), a module function and a class are
  captured as they are, since they denote the same thing at creation and at each call;
- the **receiver** of any other method is evaluated into a capture `__np_pr`: `partial(Counter().inc, 1)`
  constructs one `Counter` and every call of the result increments that one, and `self.m` captures an
  owning reference to the object (`natpy_self_ref(this)`), not the raw `this`, so the closure keeps it
  alive;
- any other target expression -- a call result `make_adder(1)`, a nested `partial(...)`, a `Callable`
  field `h.cb`, a module `Callable` variable -- is evaluated into a capture `__np_pt` whose value is
  then called: `partial(make_adder(1), 2)` calls `make_adder` once, and reassigning `h.cb` afterwards
  does not reach the result.

The target is evaluated before the bound values, which are evaluated in argument order, as in CPython.

Compile-time errors rather than silent miscompiles: more positional arguments than the callable
has, an unknown keyword, a parameter given both positionally and by keyword, a required parameter
that comes after a keyword-bound or defaulted one (it could not be passed positionally -- bind it by
keyword too), a required keyword-only parameter left unbound, a target with `*args`/`**kwargs`, a
generic function or class, an overloaded function, a generator, a static or class method, a `*`
or `**` spread among the bound arguments, and any bound value the callee's parameter does not accept
(the ordinary "incompatible type" diagnostic, at the bound argument). For a target outside this list
write the lambda yourself.

**The two-argument `Partial` form.** `partial(cb, x)`, where `cb` is a *variable* of type `Callable[[A,
B], R]` and exactly one positional argument is bound, still returns a `functools.Partial[A, B, R]` (a
class whose `__call__` lowers to `operator()`, `natpy_stdlib/functools.py`), so code written against
that class is unchanged. Every other form returns a plain `Callable`. A `Partial` is passed where a
`Callable[[B], R]` is expected through its own `__call__`, a `Callable` directly.

The lambda is a closure like any other (control-flow.md §2) and captures by value. The
refcount-elision pass treats everything the call names -- the target, its receiver and the bound
values -- as escaping the frame (the closure usually outlives it), so a reference parameter used only
as `partial(param.method, ...)` keeps the owning `Ref<T>` convention instead of becoming a borrowed
`T*`.

## Summary of related sections

- **`__call__` callable objects**: lowers to C++ `operator()`; see §7 above.
- **Variadic and marker parameters**: `*args` → `List<T>`, `**kwargs` →
  `Dict<str, V>`; `/` (positional-only) is unsupported; `*` (keyword-only)
  is supported via the synthesized presence-bitmask struct bundle — see §8
  above.
- **Mutable/reference-typed default hoisting**: hoisted to a once-per-def
  `static` cell; see §6 above.
- **Compiler-intrinsic builtins passed as values** (`key=len`, `map(int,
  xs)`): lowered to an adapter lambda over the target `Callable` slot's
  argument type — see §10 above.
- **`functools.partial(f, a, kw=c)`**: lowered to a closure over the remaining positional
  parameters, bound values evaluated once — see §12 above.
- **`@overload`**: static first-match binding, one C++ overload per stub
  compiled from the implementation's body — see §11 above; a native overload
  may have a body of its own, and overloads that are the same C++ types get
  C++ names of their own — §11a.
- **Multi-dimensional subscript** (`matrix[x, y]`) is a subscript-expression
  concern, not a general call concern — see
  [operators-dunders.md §6](operators-dunders.md).

## See also

- [value-vs-reference.md §4](../01-type-system/value-vs-reference.md) — the
  per-parameter C++ type choice (primitives, `Ref<T>`, `NullableRef<T>`,
  `const T&`, `std::optional<T>`); functions-and-calls builds on this.
- [nullability.md](../01-type-system/nullability.md) — `None` → `nullptr` /
  `std::nullopt` routing; the rule that `Ref<T>` rejects `nullptr` (§2).
- [memory-model.md](../01-type-system/memory-model.md) — `Ref<T>`, `natpy_make_ref`,
  and why a reference construction default lowers to `natpy_make_ref<T>(...)`.
- [classes-inheritance.md §5](../01-type-system/classes-inheritance.md) —
  `@dataclass` / `@classmethod` / `@staticmethod` declaration shapes.
- [modules.md §4](modules.md) — the `cls`-stripping rule reused here.
- [control-flow.md](control-flow.md) — lambdas / closures, the other call-shape
  (callable expressions) NatPy supports today.
- [function-decorators.md](function-decorators.md) — user-defined `@decorator`
  functions; the one place the `*args`/`**kwargs` variadic surface of §8 is
  used *inside* a function body (a wrapper) rather than only at call sites.
- [mapping-tables.md §9](../99-codegen-reference/mapping-tables.md) — the
  non-normative quick-reference table for function-call lowering.
