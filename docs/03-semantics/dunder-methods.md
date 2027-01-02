# Special ("Dunder") Methods

> The complete specification for every dunder method CPython recognizes,
> organized by category. This document is the normative source for dunders
> not specified elsewhere (`__bool__`, the bitwise/`__pos__`/
> `__abs__` operators, `__delitem__`, generic `__len__`/`__contains__`
> dispatch, `__reversed__`, `with`/`__enter__`/`__exit__`, `__del__`, and the
> numeric-conversion family) and an index into the canonical section for
> dunders already specified elsewhere. A final section lists the dunders
> **excluded from the language** — each with the specific design conflict
> that rules it out, not merely "not built yet" — and a second points to those of
> async and pattern matching.

Two rules cut across nearly every category below:

- **No `NotImplemented` sentinel.** Undefined binary-operator combinations
  are compile-time errors, not a runtime fallback protocol — see
  [operators-dunders.md](operators-dunders.md)'s introduction.
- **In-place dunders (`__iadd__` etc.) are a compile-time error on immutable
  types** (`int`, `float`, `bool`, `str`, `tuple`, frozen `@value_type`
  dataclasses) — see [operators-dunders.md §4](operators-dunders.md).

## 1. Construction and lifecycle

`__init__` is an ordinary, non-virtual method, not the C++ constructor: a
reference class gets a compiler-generated trivial constructor that only builds
storage, and `natpy_make_init<T>(args...)` runs `__init__` on the object afterwards
([classes-inheritance.md §4a](../01-type-system/classes-inheritance.md)). It is
not separately callable from Python-level code — `obj.__init__(...)` is a
compile error; `super().__init__(...)` is the
one spelling that reaches it, anywhere in a constructor body. See
[functions-and-calls.md](functions-and-calls.md) for the full parameter/
dataclass-generation rules.

`__new__` is excluded: NatPy has exactly one construction path per type — a
dataclass-derived or hand-written `__init__`, run on an object the trivial
constructor already built. There is no separate
allocation-control step and no metaclass machinery to redirect construction
(to a cached singleton, a different subtype, etc.) — `__new__`'s actual use
cases in CPython — so there is no slot in NatPy's static object model for it
to occupy, and defining it is a compile error (§11).

`__del__(self)` follows CPython's finalizer semantics on both memory-model
backends:

1. **One automatic run.** `__del__` on a reference class is an ordinary virtual
   method, so `obj.__del__()` and `super().__del__()` are ordinary calls. What
   runs automatically when the object dies is the single `__del__` found by
   normal attribute lookup on the object's most-derived class (a subclass
   without one inherits its parent's). A base class's `__del__` runs only
   when the derived one calls `super().__del__()` — there is no implicit
   derived-to-base chaining.
2. **`self` is the fully-formed object.** Virtual dispatch inside any `__del__`
   body (including a base's, reached through `super().__del__()`) resolves to
   the object's dynamic type, and every field is intact — reference fields
   included, even ones whose own class has a `__del__`.
3. **At most once.** The automatic run happens once per object; explicit
   `obj.__del__()` / `super().__del__()` calls run the body every time they
   are executed, and do not suppress the automatic run.
4. **Exceptions are contained.** An exception escaping the automatic run is not
   propagated: `Exception ignored while calling deallocator <function
   X.__del__>:` and the exception's type and message go to stderr, and the
   program continues.
5. **Resurrection.** A finalizer that stores `self` somewhere that keeps it
   alive (a global list, another object's field) keeps the object alive; its
   `__del__` does not run automatically a second time.

Mechanism (the same in both backends, so the emitted C++ is identical): the
topmost class of a `__del__` hierarchy — the one whose compiled ancestors
define no `__del__` — carries one once-only guard `natpy_del_done_` and a
virtual `natpy_finalize() noexcept` that runs the guard, calls the virtual
`__del__()` inside a `try`, and reports anything that escapes. A derived class
adds nothing: virtual dispatch through `natpy_finalize()` reaches its own
`__del__`. One with two such bases runs the first one's `natpy_finalize()`, and
inherits the first one's `__del__` as it does any other method. Something must call `natpy_finalize()` while the object is still
complete: SGCL's collector calls it on every unreachable object before it
clears any field or runs any destructor; under `--no-gc`, `object::release()`
calls it when the count reaches zero, before `delete` starts the destructor
chain (the count is pinned at 1 across the call so `self` can be retained and
released inside the body, and the object is kept if it is still referenced
afterwards). The topmost class's guard initializer arms the object
(`natpy_arm_finalizer()`), so an object of a class with no `__del__` pays one
always-false byte test when it dies. Because construction is two-phase, the
automatic run also happens on a partially-initialized object when `__init__`
raises, exactly as CPython's does (classes-inheritance.md §4a).

A `@value_type` is different: it is a flat struct with no base chain, no
virtual dispatch and no GC, so its `__del__` is simply its C++ destructor body,
and (having no method form) `value.__del__()` is a compile error.

The timing contract is the memory-model's ([memory-model.md
§4](../01-type-system/memory-model.md), "Object lifetime"): the automatic run may come at any moment after the object's
last use, on either backend. Under `--no-gc` it is synchronous with the release that drops the count to
zero (memory-model.md §4b has the one exception), but the compiler is free to make that release earlier than CPython
would; under the default SGCL backend it runs on the collector's background thread at a later time. A program that needs teardown at a precise point (closing a
file handle, releasing a lock) uses `with`, on a class with `__enter__` and `__exit__`. Module-level
objects are not finalized when the process exits (in either backend), unlike
CPython's interpreter shutdown.

**Which thread runs it.** Under `--no-gc`, `__del__` runs on the thread that drops the last reference. Under the default
SGCL backend it runs on the collector's thread, *while the program runs*, even in a program that starts no thread. What a
`__del__` shares with the program is then state shared between two threads, and the rule of
[concurrency.md §3](concurrency.md) holds: both sides guard it with a lock. Without one it is a data race, and as in any
other the program may read a wrong value or memory already freed: the compiler borrows `holder.part` without counting a
reference where no statement it sees stores `part`. A destructor of a `@value_type` held by an object is no different.

```python
class Watcher:
    def __del__(self) -> None:
        with holder.lock:              # an RLock
            holder.part = Part(0)

def use() -> int:
    with holder.lock:
        part = holder.part             # owned: no borrow of a field outlasts a lock
    return part.check()
```

- The lock is an `RLock`: under `--no-gc` the `__del__` may run on a thread that holds it already, where a `Lock` would
  wait for itself.
- A thread that holds the lock must not call `gc.collect()`, which waits for the `__del__` that waits for the lock.
- A `__del__` that only touches `self`, and objects nothing else reaches, needs no lock.

## 2. Representation

`__repr__` / `__str__` are what `object`'s stringification dispatch
(`natpy_dynamic_repr_utf8`/`natpy_dynamic_str_utf8`, through the most-derived
class's `NatpyDynOps`) reaches for an `object`-typed value;
see [memory-model.md §5](../01-type-system/memory-model.md),
[runtime-type-info.md §3a](../01-type-system/runtime-type-info.md) and
[value-vs-reference.md](../01-type-system/value-vs-reference.md).

`__bytes__(self) -> bytes` follows the identical shape: `bytes(obj)`
dispatches to it exactly the way `str(obj)` dispatches to `__str__`, as a
second stringification-family hook on `object` returning `bytes`
instead of `str`.

`__format__(self, spec: str) -> str` is supported: `format(x, spec)`,
`f"{x:spec}"`, `f"{x}"` (called with `""`, as in CPython) and `str.format()`
fields all call it, statically for a known class and through `object`'s
`natpy_dynamic_format_utf8` dispatch (the most-derived class's `NatpyDynOps`
entry) otherwise
([strings.md §8](../02-runtime-library/strings.md#8-formatting-format-strformat-f-string-specs-)).
A class without one accepts only an empty spec, like CPython's default
`object.__format__`.

`__fspath__` is supported, as an ordinary interface method rather than a
compiler-recognized dunder: `builtins.PathLike` (re-exported as
`os.PathLike`) declares `@abstractmethod def __fspath__(self) -> str`,
`str` and `os.DirEntry` implement it, and `os.fspath(x)` is a plain stdlib
function (`return x.__fspath__()`) -- no dunder dispatch wiring in the
compiler at all, the same shape as `Iterator.__value__`. See
`runtime/python/natpy_stdlib/os.py`.

## 3. Type conversion

### `__bool__`

`bool(obj)` and the condition position of `if`/`while` dispatch to a
reference or value type's `__bool__(self) -> bool` through the same virtual
(reference types) or direct (value types) hook shape `__repr__`/`__str__`
already use ([memory-model.md §5](../01-type-system/memory-model.md)), just
returning `bool`. A class with no `__bool__` of its own falls back to its `__len__`, as in CPython:
truthy iff `__len__() != 0`; a class with neither is `true` for a non-null
reference (`object`'s default). `None`/a null `NullableRef<T>` is `false`. The
choice among the three is made at compile time (`if constexpr` on which dunder the
class declares), so a class pays for the one call it needs and nothing else.
The fallback applies to a truth test through any static type that can hold the class: the class itself, an
ABC/Protocol-typed variable, a type parameter, and the builtin `Sequence`/`Collection`/`Mapping` interfaces
(an empty `list` held as `Sequence[int]` is falsy). An operand typed `object` asks the value it holds
(`natpy_dynamic_truthy`, [runtime-type-info.md §3a](../01-type-system/runtime-type-info.md)): an `object` holding `0`,
`""` or `[]` is falsy. So does one typed as a class with no `__bool__` whose subclass declares it, or `__len__` where
the class has none ([classes-inheritance.md §5e](../01-type-system/classes-inheritance.md)); where no subclass does, a
truth test of a class with neither is the handle's non-null test.

```python
# Python (NatPy source)
class Bucket:
    count: int

    def __bool__(self) -> bool:
        return self.count > 0

b = Bucket(0)
if b:
    pass  # not entered
```

```cpp
// C++ (emitted)
class Bucket : public object {
public:
    int64_t count;
    Bucket(int64_t c) : count(c) {}

    virtual bool __bool__() const { return count > 0; }
};

// if (b) { ... }  ->  if (b->__bool__()) { ... }   (null-checked like any
// other virtual dispatch through Ref<T>)
```

**`and`/`or` in a condition.** A chain evaluated only for its truth value --
an `if`/`while`/`assert`/ternary/comprehension-`if` test, the operand of
`not`, or the argument of `bool(...)` -- is the short-circuit conjunction/disjunction of each operand's own
truthiness (`if xs and self.focus:` tests `xs`'s length, then `focus`'s
None-ness and `__bool__`), each operand's `__bool__` running once, and it
narrows exactly like the `is not None` spelling (nullability.md §4). Only an
`and`/`or` whose *value* is used (`y = a or b`) is the value-preserving join of
its operands (operators-dunders.md §10).

### `__int__` / `__float__`

`int(obj)` / `float(obj)` dispatch to a user-defined `__int__(self) -> int` /
`__float__(self) -> float` the same way `bool(obj)` dispatches to `__bool__`
above, when `obj`'s static type isn't already a primitive. Primitive-to-
primitive casts (`int(3.5)`, `float(2)`) are unaffected — they stay direct
`static_cast`s, no dunder dispatch involved.

A non-nullable `str` argument is a third case, neither a primitive cast nor
a dunder dispatch: `int(s)` / `float(s)` parse the string the same way
CPython's own `int(str)` / `float(str)` do (leading/trailing whitespace,
optional sign, PEP 515 digit-group underscores, `"inf"`/`"infinity"`/
`"nan"` case-insensitively for `float`), raising `ValueError` on malformed
input — a leaf runtime intrinsic (`natpy_rt/numeric.h`'s
`natpy_parse_int`/`natpy_parse_float`), not a `str.__int__`/`str.__float__`
method (`str` declares neither). `bool(s)` on a `str` is *not* a parse —
it's the same generic truthiness every other `bool(x)` uses, dispatched
through `str.__bool__` like any other class-with-`__bool__` argument: any
non-empty string is `True` (even `"False"`), only `""` is `False`. The same
generic dispatch covers every stdlib class that declares `__bool__` (`list`,
`dict`, `set`, `bytes`, `bytearray`, ...): the condition lowering keys on the
declared dunder, not on a list of builtin names.

### `__complex__`

Excluded: NatPy has no `complex` numeric type at all, so there is nothing
for `__complex__`'s result to be.

### `__index__`

Deferred, for a concrete reason: `__getitem__`/slicing already take a
concretely-typed `int` parameter directly (operators-dunders.md §6), with no
implicit-coercion step anywhere in that path. Adding `__index__` would mean
threading an "or anything implementing `__index__`" alternative through
every one of those call sites, in tension with the direct-typed-parameter
design that keeps subscripting a zero-overhead, non-virtual call in the
common case. Not adopted until a concrete use case justifies that cost.

### `__round__` / `__trunc__` / `__floor__` / `__ceil__`

Each dispatches to the correspondingly-named method by plain (non-operator)
call, the same way `__abs__` does (§6 below) — `round(obj)` calls
`obj->__round__()`, `math.trunc(obj)` calls `obj->__trunc__()`, and so on.
`round()`/`abs()` on numeric primitives (`int`/`float`) remain the existing
compiler intrinsics ([operators-dunders.md §5](operators-dunders.md)); this
dispatch only applies when the operand's static type is a user-defined class
declaring the method.

## 4. Comparisons

`__eq__` / `__ne__` / `__lt__` / `__le__` / `__gt__` / `__ge__` — see
[operators-dunders.md §8](operators-dunders.md) and
[classes-inheritance.md §5a](../01-type-system/classes-inheritance.md)
(`@dataclass`'s synthesized `__eq__`/`__hash__`/ordering).

## 5. Hashing

`__hash__` — see [collections.md §6](../02-runtime-library/collections.md).
Deliberate divergence: overriding `__eq__` without `__hash__` does **not**
make a class unhashable, unlike CPython (AGENTS.md's divergence list).

## 6. Arithmetic, reflected, in-place, unary

`__add__`/`__sub__`/`__mul__`/`__truediv__`/`__floordiv__`/`__mod__`/
`__divmod__`/`__pow__` and `__and__`/`__or__`/`__xor__`/`__lshift__`/
`__rshift__` map to their C++ binary-operator counterparts; the full
reflected (`__r*__`) and in-place (`__i*__`, compile-time-rejected on
immutable types) families follow the same shape uniformly. `__neg__` /
`__pos__` / `__invert__` map to the corresponding C++ unary operator.
`__abs__` has no C++ operator token to bind to, so it lowers to a plain
method kept as `__abs__` (not renamed), dispatched by name from the `abs()`
builtin the same way `__len__`/`__contains__` are (§7 below). A binary
operator dunder (and `__divmod__`) that accepts several operand types with
different results is declared with `typing.overload`
([functions-and-calls.md §11](functions-and-calls.md)).

`__matmul__` / `__rmatmul__` / `__imatmul__` are excluded: C++ has no `@`
operator token, and no numeric-array stdlib type exists yet that would need
one. If a future array/matrix type needs it, the shape is the same
by-name-method pattern `__abs__` uses (kept as `__matmul__`), not an
invented operator token.

Full detail, C++ examples, and the value-type/reference-type code-generation
split: [operators-dunders.md §1–§5a](operators-dunders.md).

## 7. Containers

`__getitem__` / `__setitem__` — [operators-dunders.md §6](operators-dunders.md).

A subscript's key is the dunder's own first argument and must fit its declared
parameter -- slice syntax builds a real `slice`
([collections.md §4](../02-runtime-library/collections.md)), so a dunder that
only declares an `int` key rejects `obj[a:b]` by name rather than failing in
the emitted C++. The builtin containers are final, so their own subscripts
always lower to native storage access (collections.md §4a).

`__delitem__`: `del obj[key]` lowers to `obj->__delitem__(key)` for a
reference type that declares `__delitem__`, following the same minimal
shape `del obj.attr` / `del name` already use
([classes-inheritance.md](../01-type-system/classes-inheritance.md)).
Subscript deletion is legal only where `__delitem__` is declared — there is
no default per-container removal behavior synthesized for types that don't
declare one (mirroring `__getitem__`/`__setitem__`, which are likewise
opt-in per class). A `del x[k]` on a type without it (`str`, `set`, `range`,
`bytes`, a `cython.libcpp` container, an unbounded type parameter, a user class) is a compile error (`cannot delete subscript: class 'X'
does not define '__delitem__'`), never a silent no-op; likewise a store
`x[k] = v` / `x[k] op= v` on a type without `__setitem__` is `'X' object does
not support item assignment`.

`__len__` / `__contains__`: `len(obj)` and `x in obj` dispatch to a
user-defined `__len__`/`__contains__` through the same virtual-dispatch
(reference types) / direct-call (value types) split `__getitem__` already
uses, keeping the dunder's own name as the C++ member name (`__len__`,
`__contains__` — not `len_impl`/`contains_impl`). This is the fallback path
only: every compiler-known builtin type (`list`/`dict`/`set`/`frozenset`/
`str`/`range`) keeps its existing direct, non-virtual, per-type lowering
([operators-dunders.md §5b](operators-dunders.md)) rather than routing
through this generic dispatch — that direct path is measurably cheaper (no
vtable indirection) for the types the compiler already knows how to handle,
and remains the preferred lowering whenever the operand's static type is one
of them.

`__length_hint__` is excluded: it exists to advise `operator.length_hint`,
and NatPy has no `operator` module.

`__missing__` is excluded: it's a `dict`-subclass hook, and NatPy's `dict[K,
V]` is a `natpy_stdlib`-compiled concrete class with no subclassing model
that would give a subclass's `__missing__` override anywhere to attach.

## 8. Iteration

`__iter__` / `__next__` — implemented with a **deliberate design divergence
from CPython**: `Iterator[T].__next__(self) -> bool` advances and reports
whether a value followed (read via a separate accessor), rather than
CPython's "return the value or raise `StopIteration`". This trades a
CPython-identical protocol for avoiding exception-based control flow on the
single most common loop shape in the language — a real performance decision,
not an oversight. See [control-flow.md §1, §3](control-flow.md) for the full
protocol shape and the generator (`yield`) lowering built on it. A class defining `__next__` with no
`__value__` is a compile error, and so is an `__iter__` that returns no iterator (`-> None`, `-> Iterable[T]`,
`-> list[T]`) or that has a parameter without a default, which no loop could give.

**The one place `StopIteration` is still raised: `next(it)` with no default.** The divergence above is about the
*protocol*: a `for` loop, a comprehension, `list(it)` and every other consumer advance with `__next__() -> bool` and
never construct or catch a `StopIteration`, and a generator never raises one either (control-flow.md §3). The builtin
`next()` keeps CPython's signature, not a different one: `next(it, default)` returns `default` once `it` is exhausted
and cannot raise; `next(it)` with no default on an exhausted iterator raises `StopIteration`, as in CPython, because
there is no value to hand back. That is an exceptional situation (a *requested* element that does not exist), not the
end-of-iteration signal a loop relies on, and it is lowered at the call (`__iter__()`, `__next__()`, `__value__()`, else
`natpy_raise`) rather than through the protocol. Code that wants a non-throwing "first element" uses
`next(it, None)` or a `for` loop with an early `return`/`break`. `noexcept` inference treats `next(it, default)` as
non-throwing when `it` is a builtin collection, `iter(<one>)`, a generator that cannot throw or a local bound once to
either; every other iterator, and the one-argument form, count as throwing (noexcept-inference.md §6, Iteration).

`__reversed__(self) -> Iterator[T]`: `reversed(obj)` dispatches to a declared
`__reversed__` first (real `isinstance(items, Reversible[T])`-narrowed
dispatch) and otherwise falls back to the existing generic `Iterable[T]`-based
reversal (eagerly materializes a reversed `list`, then returns its iterator)
already specified in [builtins.md §3](../05-stdlib/builtins.md) — either way
`reversed(obj)` itself returns a lazy `Iterator[T]`, not a `list`.

## 9. Context managers (`with`)

`with expr as name: body` lowers to:

1. Evaluate `expr`, call `__enter__()` on the result, bind its return value
   to `name`. Neither sits inside the `try`: a manager that was never
   entered is never exited.
2. Run `body` inside a `try` block whose `finally` calls
   `__exit__(None, None, None)` unless the exception path already called
   `__exit__` -- so leaving `body` normally, or through `return`, `break` or
   `continue`, exits the manager exactly once (PEP 343).
3. On an exception propagating out of `body`, call
   `__exit__(exc_type, exc_value, traceback)` from a `catch` block. An
   `__exit__ -> bool` that returns `true` suppresses the exception (CPython's
   suppression rule); otherwise it's rethrown after the call. An
   `__exit__ -> None` can never suppress: it is called and the exception is
   always rethrown.

This is the same `try`/`except`/`finally` substrate the language already
lowers ([exceptions.md](../02-runtime-library/exceptions.md)), so no new
exception-propagation mechanism is needed: `with` is rewritten at the AST
level (`src/frontend/desugar_with.cpp`) before checking, into

```python
__with_cm_N = EXPR
NAME = __with_cm_N.__enter__()
__with_hit_N = False
try:
    BODY
except BaseException as __with_exc_N:
    __with_hit_N = True
    if not __with_cm_N.__exit__(type(__with_exc_N), __with_exc_N, None):
        raise
finally:
    if not __with_hit_N:
        __with_cm_N.__exit__(None, None, None)
```

```python
# Python (NatPy source)
with open_file("data.txt") as f:
    process(f)
```

```cpp
// C++ (emitted, simplified; the `finally` lowering is exceptions.md's)
auto __with_cm_0 = open_file(natpy_make_ref<builtins::str>("data.txt"));
auto f = __with_cm_0->__enter__();
bool __with_hit_1 = false;
{
    std::exception_ptr __natpy_fin_exc0;
    try {
        try {
            process(f);
        } catch (Exception& __with_exc_2) {
            __with_hit_1 = true;
            if (!__with_cm_0->__exit__(/* type/value of __with_exc_2 */, nullptr)) throw;
        }
    } catch (...) { __natpy_fin_exc0 = std::current_exception(); }
    if (!__with_hit_1) __with_cm_0->__exit__(nullptr, nullptr, nullptr);
    if (__natpy_fin_exc0) std::rethrow_exception(__natpy_fin_exc0);
}
```

Multiple context managers in one statement (`with a() as x, b() as y:`)
desugar to nested single-context-manager blocks in source order, the same
way CPython itself defines it: a later `__enter__` that raises exits the
earlier managers with that exception, and they exit innermost first.

The handler names `BaseException` (an alias of the root `Exception`, exceptions.md
§1), so in a generator it also sees the generator being closed while
suspended in the body: `__exit__` then receives `GeneratorExit` and a fresh
`GeneratorExit()` as CPython passes them, and the close goes on unless
`__exit__` swallows it (control-flow.md §3a).

The conventional signature compiles as written:
`def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None`
(`types.TracebackType` is `object` there: the traceback is always `None`, below). A variadic
`*args: object` does not: `None` is not an `object` in NatPy's non-nullable
typing, so the three `None`s of a clean exit are rejected at the `with`
statement (`cannot assign None to a value of type 'object'`); write
`*args: object | None`.

**Deliberate divergence: `traceback` is always `None`.** NatPy has no
runtime traceback/stack-frame type at all — building one is out of scope for
v1 — so the third argument `__exit__` receives is always the `None`/
`nullptr` literal, on both the clean-completion path (where CPython also
passes `None`) *and* the exception-propagation path (where real CPython
passes a genuine traceback object). `exc_type`/`exc_value` are still real,
non-`None` values on the exception path (derived from the caught exception,
exactly as CPython's own `sys.exc_info()`-shaped triple would provide) —
only the third slot is unconditionally erased. A `with` block whose
`__exit__` inspects `exc_type`/`exc_value` behaves identically to CPython;
one that relies on the actual traceback object (walking frames, re-raising
with `.with_traceback(...)`, etc.) is out of scope and will observe `None`
instead.

**`__exit__`'s return type decides whether it can swallow.** As in pyright, an
`__exit__` declared `-> bool` may suppress the exception, while one declared
`-> None` (or unannotated) never does. The definite-assignment analysis
([control-flow.md §5](control-flow.md)) relies on this: a name bound in the
`with` body is definitely assigned after the statement only for a
`-> None` `__exit__`, which the emitter lowers to a call followed by an
unconditional re-raise. The stdlib context managers (`IOBase`, `ZipFile`,
`threading.Lock`/`RLock`) still declare `-> bool`, so a name bound in their
body is possibly unbound afterwards, and a function returning from inside one
needs a `return` after the statement too (control-flow.md §5, "Missing
return").

## 10. Callables

`__call__` lowers to C++ `operator()` —
[functions-and-calls.md §7](functions-and-calls.md).

## 11. Descriptors, attribute access, and class-creation hooks — excluded

These share one root cause: NatPy resolves every attribute access, method
call, and class relationship **statically**, to a fixed C++ member offset or
vtable slot, at compile time. There is no `__dict__`, no dynamic attribute
lookup chain, and no metaclass/class-creation pipeline for any of these
protocols to hook into — each is excluded by that same static-resolution
design, not by oversight. A class defining `__new__` (§1), `__init_subclass__`, `__set_name__`,
`__getattr__`, `__getattribute__`, `__setattr__`, `__delattr__`, `__dir__`,
`__class_getitem__` or `__mro_entries__` -- or one of §12's pickle hooks
(`__reduce__`, `__reduce_ex__`, `__getnewargs__`, `__getnewargs_ex__`,
`__getstate__`, `__setstate__`) -- is rejected (`would never be called`):
CPython calls them implicitly, NatPy never would, and silently ignoring the
definition would change the program's behavior:

| Dunder | Design conflict |
|---|---|
| `__get__` / `__set__` / `__delete__` / `__set_name__` (arbitrary user descriptors) | NatPy has exactly one blessed descriptor: the compiler-synthesized `_Property[I, V, S]` behind `@property`/`@x.setter`/`@x.deleter` ([classes-inheritance.md §7](../01-type-system/classes-inheritance.md)). A *user-authored* descriptor class reused across unrelated owner classes needs a dynamic `obj.attr` → "look up a descriptor, call `__get__`" indirection that NatPy's static attribute resolution structurally doesn't have. |
| `__getattribute__` / `__getattr__` | No interception point exists for "attribute not found on the static type" — every attribute access resolves to a real, existing C++ member at compile time, or is a compile error. |
| `__setattr__` / `__delattr__` | Same reasoning; `obj.attr = v` / `del obj.attr` already lower directly to a fixed member write / the minimal `del` support, with no hook in between. |
| `__dir__` | No runtime reflection/introspection layer exists to enumerate attributes. |
| `__init_subclass__` | No dynamic class-creation hook — subclassing is resolved entirely at compile time, with no running class-body/metaclass step to call into. |
| `__class_getitem__` (on an ordinary, non-generic user class) | PEP 695 generics (`class Box[T]`) already cover `Box[int]`'s actual use case as real C++ templates ([generics.md](../01-type-system/generics.md)). An *arbitrary* class defining its own `__class_getitem__` for custom, non-generic `MyClass[X]` meaning is a dynamic-dispatch pattern with no template-instantiation equivalent. |
| `__mro_entries__` | Inheritance is single + static interfaces, resolved entirely at compile time; there is no dynamic MRO computation step to redirect. |

## 12. Pickle and copy protocol — excluded

`__reduce__`, `__reduce_ex__`, `__getnewargs__`, `__getnewargs_ex__`,
`__getstate__`, `__setstate__`, `__copy__`, `__deepcopy__` all depend on
enumerating an object's state dynamically (CPython's default `__reduce_ex__`
walks `__dict__`) — a capability NatPy's static, `__dict__`-less object
layout structurally doesn't have, the same conflict as §11. There is also no
`pickle`/`copy` module to be the caller. Revisit only alongside a decision to
add one, with a from-scratch serialization design (declared field lists,
presumably, rather than dynamic introspection).

## 13. Generics-introspection dunders — not supported

By explicit design decision, distinct from the exclusions above: PEP 695
generics themselves **are** supported, as real C++ templates
([generics.md](../01-type-system/generics.md)). `__orig_bases__` and
`__parameters__` are the *runtime introspection* `typing` maintains on top
of that (for `get_origin`/`get_args`) — NatPy erases generic parameters to
concrete C++ types at compile time, so there is no runtime object left for
either to describe. Not planned.

## 14. Async and pattern matching

**Async/await.** `__await__`, `__aenter__`/`__aexit__`, `__aiter__`/`__anext__` are supported, as `await`, `async with` and
`async for` use them ([async.md](async.md) §4, §6, §7).

**Pattern matching.** `__match_args__` is supported: a tuple of attribute names written in the class body, or derived by
`@dataclass`, that the compiler reads when a class pattern has positions
([pattern-matching.md §6](pattern-matching.md)). It is no attribute at run time.

## See also

- [operators-dunders.md](operators-dunders.md) — the full arithmetic/
  comparison/subscript/hashing operator mapping this document indexes into.
- [control-flow.md](control-flow.md) — `__iter__`/`__next__`/generator
  protocol.
- [classes-inheritance.md](../01-type-system/classes-inheritance.md) —
  `@property`, `del`, dataclass-generated dunders.
- [memory-model.md](../01-type-system/memory-model.md) — `__repr__`/`__str__`
  dispatch, destructor timing under SGCL vs. `--no-gc`.
- [exceptions.md](../02-runtime-library/exceptions.md) — the `try`/`catch`
  substrate `with` (§9) lowers onto.
- [pattern-matching.md](pattern-matching.md) — `__match_args__`.
