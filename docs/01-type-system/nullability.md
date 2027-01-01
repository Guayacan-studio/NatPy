# Nullability — Non-Nullable by Default

> How `None` is represented and how nullable types (`T | None`) work, including
> control-flow type narrowing.

NatPy is **non-nullable by default**. A reference of type `T` is guaranteed to
point to a valid instance; `None` is only reachable through an explicit
`T | None` (nullable) type. This moves null-pointer checks out of runtime code
and into compile-time typing rules.

## 1. The native representation of `None`

## 1a. Value `None`

In C++, `None` maps to a structural null pointer. The compiler emits an explicit
constant alias for its code-generation backend:

```cpp
// Emit a representation for None.
constexpr std::nullptr_t None = nullptr;
```

## 1b. Type `None`

Note that `None` keyword is used as type in other contexts (e.g., `T | None` or `def f() -> None:`).
Here examples of the equivalent C++ code emitted by the compiler exercising the `None` keyword.

```python
def f(val: int | None, ref: MyClass | None) -> None:
    pass
```

```cpp
void f(std::optional<int64_t> val, NullableRef<MyClass> ref) {
}
```

## 2. The two handle variants

To enforce non-nullable semantics, the compiler generates **two** handle types:

- `Ref<T>` — mandatory, non-nullable. Disallows the default constructor and
  blocks initialization from `nullptr` (the single exception is the tag-gated
  `Ref<T>(NatPy::rt::LateInit)`, which no ordinary conversion can reach: the
  compiler-generated trivial constructor starts every field in its storage
  type's empty state, and `__init__` assigns it afterwards —
  [classes-inheritance.md §4a](classes-inheritance.md)). The compiler rejects code at transpile
  time if a developer tries to assign `None` to it. The canonical definition
  lives in [memory-model.md §2](memory-model.md); it includes the deleted
  default/nullptr constructors, the copy/move constructors, and the upcasting
  converting constructor used to widen `Ref<Derived>` into `Ref<Base>` /
  `Ref<Interface>` / `Ref<object>`.
- `NullableRef<T>` — explicitly nullable (from `T | None`). Permits default
  initialization to `nullptr` and requires explicit checking before it can be
  turned back into a non-nullable `Ref<T>`. Defined below.

### `NullableRef<T>` — nullable

When a developer writes `a: A | None`, the compiler maps it to
`NullableRef<A>`. This permits default initialization (`nullptr`) and forces
explicit checking before turning back into a `Ref<T>`.

```cpp
template <typename T>
class NullableRef {
private:
    T* ptr_ = nullptr;
    template <typename U> friend class NullableRef;
    template <typename U> friend class Ref;

public:
    // Safe initialization states.
    NullableRef() noexcept : ptr_(nullptr) {}
    NullableRef(std::nullptr_t) noexcept : ptr_(nullptr) {}

    // Implicit conversion: a non-nullable Ref<T> can ALWAYS safely feed a NullableRef<T>.
    NullableRef(const Ref<T>& non_null) noexcept : ptr_(non_null.ptr_) {
        if (ptr_) ptr_->retain();
    }

    ~NullableRef() { if (ptr_) ptr_->release(); }

    // Explicit unwrap: translates to checking `if obj is not None`.
    Ref<T> unwrap() const {
        if (!ptr_) natpy_raise(natpy_make_ref<NullPointerException>("Attempted to unwrap None."));
        // The raw-pointer Ref<T> constructor takes ownership WITHOUT retaining
        // (it is used by natpy_make_ref on a freshly-owned pointer). Here the
        // NullableRef keeps its own reference, so the returned Ref needs its
        // own count — otherwise both destructors release the same reference
        // and the object is freed one release too early.
        ptr_->retain();
        return Ref<T>(ptr_);
    }

    // Checking states.
    bool is_none() const noexcept { return ptr_ == nullptr; }
    explicit operator bool() const noexcept { return ptr_ != nullptr; }

    // Pointer accessors are omitted or strictly controlled to force explicit checking.
    T* operator->() const noexcept { return ptr_; }
};
```

## 3. The primitive/value-type route — `std::optional<T>`

Nullable *value* types (`int | None`, `Point2D | None`) do **not** use
`NullableRef`. Because value types aren't heap-allocated refcounted objects
(they don't inherit from `object`; see
[value-vs-reference.md](value-vs-reference.md)), they map to `std::optional<T>`
directly. The compiler routes a `T | None` declaration into one of two code
paths based on a compile-time flag (`is_primitive`):

```
            Variable declaration: T | None
                          │
            Is T a Primitive / Value Type (int/float/value_type)?
                  /                        \
                YES                        NO
                /                            \
   Emitted as: std::optional<T>      Emitted as: NullableRef<T>
```

| User source | Transpiled C++ | Allocation strategy |
|---|---|---|
| `x: int = 10` | `Int_t x = 10;` | Pure stack. |
| `x: int \| None = None` | `std::optional<Int_t> x = std::nullopt;` | Pure stack (no heap overhead). |
| `obj: A = A()` | `Ref<A> obj = natpy_make_ref<A>();` | Heap object + stack reference. |
| `obj: A \| None = None` | `NullableRef<A> obj = None;` | Empty pointer on stack. |

## 4. Control-flow type narrowing

A *narrowing key* — a name, or an attribute chain rooted in one (`x`, `self._parent`,
`node.owner.box`) — can have, at a given point in a function, a static type narrower than the one
its declaration gives it: its `None` arm removed, and/or the class an `isinstance()` check proved.
NatPy's model is mypy's: the checker tracks the facts in force at each statement, conditions say
what their being true or false proves, and statements that rebind a key drop its facts.

**Where a read gets its narrowed type.** Every read of a narrowed key is type-checked at the
narrowed type, and codegen converts the key's storage to that type *at the read itself* —
`.unwrap()`/`.value()` for a removed `None` arm, `natpy_downcast_ref`/`natpy_downcast_nullable_ref` for an
`isinstance()` target class, `natpy_unbox<T>` for a boxed value type. A narrowed read therefore always
observes the key's *current* value, which is what
makes narrowing an attribute chain sound to the same degree mypy's own (deliberately unsound
across calls) rule is: a field the guarded code itself rewrites — directly, or through a call —
reads back as whatever it now holds, and a conversion whose claim no longer holds raises rather
than reinterpreting the value.
When nothing that could run user code or store — a call, a dunder, a property
accessor, a `yield`, an assignment — lies between the condition that established a
narrowed attribute or global and its read, the checker marks the read clean
(`TypedAnnotations::narrow_read_clean`): its conversion cannot fail, which noexcept
inference relies on ([noexcept-inference.md](../04-compiler-internals/noexcept-inference.md) §6).

```python
# Python (NatPy source)
def process(a: A | None, b: Base) -> None:
    assert a is not None
    a.mtd(1.0)              # narrowed for the rest of the block

    if isinstance(b, Derived) and b.flag:   # narrowed for the later conjunct...
        b.derived_only()                    # ...and for the body
```

```cpp
// C++ (emitted)
void process(NullableRef<A> a, Ref<Base> b) {
    if (a.is_none()) { natpy_raise(natpy_make_ref<AssertionError>(natpy_exception_args())); }
    a.unwrap()->mtd(1.0);

    if (NatPy::rt::natpy_isa<Derived>(b.get()) && natpy_downcast_ref<Derived>(b)->flag) {
        natpy_downcast_ref<Derived>(b)->derived_only();
    }
}
```

### 4.1 What a condition proves

| Test | True branch | False branch |
|---|---|---|
| `x` (truthy) | `x` is not `None` | — |
| `x is None` | — | `x` is not `None` |
| `x is not None` | `x` is not `None` | — |
| `isinstance(x, C)` | `x` is `C` (meet, see below) | — |
| `isinstance(x, (A, B))` | `x` is the join of the members' meets (see below) | — |
| `type(x) is C`, `type(x) == C` | `x` is `C` (meet, see below) | — |
| `type(x) is not C`, `type(x) != C` | — | `x` is `C` |
| `not <test>` | `<test>`'s false branch | `<test>`'s true branch |
| `a and b` | both operands' true branches | whichever operand came out false, with every earlier one true |
| `a or b` | whichever operand came out true, with every earlier one false | both operands' false branches |
| `(x := v)` | as the operand above, for the walrus target | as above |

An `and`/`or` chain narrows *within itself*: each operand is checked under what the operands
before it proved, since that is the only way it runs at all. Where two paths merge, a key stays
narrowed only if every path narrowed it, at the least type covering all of them.

`isinstance(x, C)` narrows `x` to the *meet* of its current type and `C`: to `C` when `C` derives
from `x`'s class (or `x` is `object`), to `x`'s own class with `None` removed when `x`'s class
already derives from `C`. Two classes with no subtype relation at all meet in mypy's ad-hoc intersection type
(`<subclass of A and B>`), which this type system cannot spell: `x` keeps its own class, and an attribute or a method that
class does not declare is looked up on `C` and reached with a downcast (`read_as_tested_class`, checker.cpp), until `x` is
rebound. `x` is still no `C` where a slot asks for one: assign it to an `object` variable first and test that.
Such a test still runs: it folds to
`False` at compile time only when the two classes cannot meet in one class -- both stateful, either
`@final`, or value types ([classes-inheritance.md §1a](classes-inheritance.md)); an interface or a
field-less mixin can be combined with the other class by a subclass.

`isinstance(x, (A, B, ...))` is true when `x` is an instance of any member, so the true branch
narrows `x` to the nearest common class of the members' individual meets: `Animal` for
`isinstance(a, (Dog, Cat))` when both derive from `Animal`, `object` for `(int, str)`. An `object`
tested against `(int, float)` stays the `object` it is, so an int still prints as one, and counts as a
`float` in arithmetic, a comparison or a `float` slot (`ResolvedType::is_number`). Only the
members' common members are available inside the branch; to use a member-specific attribute,
test the classes one at a time. For the same reason a display of ints and floats kept in a variable with no annotation is a
`list[object]` (`x = [1.5, 2]` prints as CPython's does): arithmetic on its items is a compile error, and
`x: list[float] = [1.5, 2]` makes them floats. Every member of the tuple must be a class (a `*` entry is rejected); a member
with no meet with `x`'s type (for example a bare `list`) leaves `x` un-narrowed. The false
branch narrows nothing.

### 4.2 Where the facts flow

- `if` / `else`: the branches see the condition's two outcomes. After the statement, a branch that
  always leaves the block (`return`/`raise`/`break`/`continue`, or an exhaustive `if`/`else` of
  those) contributes nothing — which is what makes a guard clause (`if x is None: return`) narrow
  the rest of the block, and `if x is None: x = A()` leave `x` non-null afterwards.
- `while`: the body sees the condition's true outcome (re-proven every iteration); the code after
  the loop sees its false outcome, unless the body can `break` out of it. Neither relies on a fact
  about a key the body rebinds.
- `for`: the body sees the facts before the loop, minus every key the body or the target rebinds.
- `try`: a handler sees the facts before the `try`, minus every key its body may have rebound
  before raising; `finally` sees that same conservative set, since it also runs on exceptional
  paths. Whether a *name* is even
  bound in a `finally` is the separate definite-assignment check
  ([control-flow.md §5](../03-semantics/control-flow.md)): a local first bound in the `try`
  body is possibly unbound there, while one bound in the `finally` itself is an ordinary
  function-scoped local afterwards.
- `match`: each case is the `if` or `elif` it means ([pattern-matching.md §7](../03-semantics/pattern-matching.md)): the
  subject, and the chain it was read from, is narrowed in the case and after a case without a guard.
- `assert <test>`: the rest of the block sees the test's true outcome.
- A conditional expression narrows each arm, a comprehension's `if` clause narrows the clauses
  after it and the result expression, and a nested `def`/`lambda` inherits the plain-local facts
  in force where it is created (closures capture by value, control-flow.md §2).
- Assigning to a key drops its facts and those of every chain rooted in it; assigning a value
  whose type has no `None` arm to a key declared `T | None` proves it non-null from there on
  (mypy's assignment narrowing). Calls do not drop facts, matching mypy.

### 4a. A local first bound to `None`

An unannotated local whose first binding is a bare `name = None` takes its
type from the first non-`None` value later assigned to it in the same function
body, as mypy's *partial `None` type* does: after

```python
val = None
for x in xs:
    if x > 0.0:
        val = x      # completes `val` to `float | None`
```

`val` is `float | None` for the whole function -- including the reads between
the two assignments -- so `assert val is not None; return val` narrows it as
usual. The checker (`walk_function_body_stmts`) re-walks the body once the
completing assignment is found, with the completed type declared from the
first binding on; a local nothing completes stays `None`-typed. Only a
function's own locals are completed this way, not a nested `def`'s or a
comprehension's.

### Nullable values into non-nullable slots

Passing a `T | None` value to a parameter declared as non-nullable `T` —
positional, keyword, or collected into `*args: T` / `**kwargs: T` — or
assigning one to a non-nullable name, attribute, or subscript slot, is a
compile-time error. (A narrowed read is already typed at its narrowed,
non-nullable type -- §4 -- so it is not one of these.) A slot typed by a bare type parameter `T` is exempt (its type
argument may itself be nullable); one substituted from a receiver
(`list[int].append`) keeps its argument's nullability and is checked. A
`None` literal bound to a bare `T` slot lowers to `NatPy::rt::natpy_none`,
which converts to whichever nullable storage the slot turns out to be.

The same rule covers a `-> None` callable's result. A `-> None` function,
lambda or `Callable` value converts to `Callable[[...], R | None]` and is
adapted at the slot to return `None` after running (`natpy_returning`,
`object.h`, or the `Callable`-to-`Callable` conversion in `detail/variance.h`);
into `Callable[[...], object]` or any other non-nullable result it is a
compile-time error (`a '-> None' result is None, which the non-nullable 'object'
cannot hold`), where CPython and mypy accept it, because no non-nullable type
holds `None`. A bare type-parameter result is the `_NoneType` case of
[generics.md §7a](generics.md).

The value of a `-> None` *call* is `None`, wherever it is read: `y = g()`,
`print(g())`, `[g(), None]`, `return g()` from an `object | None` function. The call
runs first and the expression is an always-null `object | None`
(`(g(), NullableRef<object>())`), the same storage a value whose only type is `None`
gets (`x = None` with nothing else assigned, `None or None`). An expression statement,
a `return g()` from a `-> None` function and a `-> None` lambda's body keep the bare
C++ `void` call. A `-> None` property getter (`a.p`) reads the same way.

Into a typed slot it is checked like the literal `None` (checker.cpp's `place_none_values`, from the one funnel
every slot goes through): a nullable slot — `x: int | None = g()`, an `int | None` argument or return, a branch of
`return g() if c else 3`, a dict entry, a field, a tuple slot, a generic receiver's `T` (`list[int | None].append`),
a name bound only to such a value — takes it as its own None (the call runs, then `NatPy::rt::natpy_none`, or the
slot's own None spelling in a tuple display, converts to the slot's `std::optional<T>` or `NullableRef<T>`); a
non-nullable one — `int`, `object`, which holds no None in NatPy, and a type parameter nothing makes nullable, such
as a generic class's constructor parameter — is the literal's own error (`cannot assign None to a value of type
'object'`), where CPython would store None.

### Dereferencing a nullable value

A `T | None` value must be narrowed (§4) before anything dereferences it; compiled as-is, a `None`
would crash the program instead of raising. The checker rejects, on an un-narrowed nullable
operand: attribute read or write, method call, subscript, iteration (`for`/comprehension), `len()`,
calling it (a nullable `Callable`), unary arithmetic, and the left operand of a binary or augmented
operator and of an ordering comparison. The right operand is checked only when the left is a
builtin (`1 + x`, `"a" + s`), since a user class's dunder declares what its parameter accepts, and
`str % None` is valid. Operations that accept `None` stay legal: `==`/`!=`/`is`/`is not`, truthiness
(`if x:`, `x or default`, `not x`), `None` as the left side of `in`, and passing it to a nullable
parameter. Fixtures: `tests/errors/err_nullable_dereference.py`,
`tests/cases/nullable_narrowed_dereference.py`.

### Type parameters

A `T | None` slot inside a generic body stores `NatPy::rt::Nullable<T>`, and
its nullability *unions* with the type argument's own rather than nesting —
`T | None` with `T = int | None` is `int | None`, matching Python's
`Optional[Optional[int]] is Optional[int]`. `NatPy::rt::natpy_is_none(x)` and
`NatPy::rt::natpy_unwrap(x)` are the storage-agnostic test and narrowing-unwrap that
a still-generic body uses in place of `.is_none()`/`.unwrap()` and
`.has_value()`/`.value()`. See [generics.md §7](generics.md#7-nullability-and-type-parameters-t--none).


## 5. Full pipeline example

```python
# Python (NatPy source)
obj_a: A = A()             # non-nullable, instantiated immediately
maybe_a: A | None = None   # nullable, initialized to None
maybe_a = obj_a            # permitted: safe implicit upcast

if maybe_a is not None:
    maybe_a.mtd(3.14)
```

```cpp
// C++ (emitted)
// 1. obj_a: A = A()
Ref<A> obj_a = natpy_make_ref<A>();

// 2. maybe_a: A | None = None
NullableRef<A> maybe_a = None;

// 3. maybe_a = obj_a (compiles via implicit constructor)
maybe_a = obj_a;

// 4. Narrowed read (§4): the check, then the unwrap at the read itself.
if (!maybe_a.is_none()) {
    maybe_a.unwrap()->mtd(3.14);
}
```

## Open design questions

(none remaining in this document)

## See also

- [memory-model.md](memory-model.md) — `object` and the canonical `Ref<T>`.
- [value-vs-reference.md](value-vs-reference.md) — `std::optional<T>` for
  nullable value types, and the `Boxed<T>` boxing story for `object`-typed
  slots.
- [collections.md](../02-runtime-library/collections.md) — `list[A | None]` as a
  flat array of nullable pointers (documented in the runtime-library section).
