# Exceptions

> NatPy's `raise` throws one C++ carrier type and its `except` clauses are NTI
> tests after a native C++ `catch`, over a Pythonic exception hierarchy in the
> runtime library.

By mapping exception handling straight onto C++ exceptions, the compiler
completely bypasses the overhead of a virtual-machine interpreter loop.
Out-of-bounds validation, slice updates, and reverse traversals live inside the
core collection library layer, keeping the code-generation pipeline clean.

## 1. The exception hierarchy

The runtime library defines a root `Exception` class inheriting **virtually**
from `object` (see
[classes-inheritance.md §1](../01-type-system/classes-inheritance.md) for why
reference-counted bases are virtual), plus Pythonic specific exceptions. An
exception is an ordinary `Ref<T>`-managed object and is never thrown itself
(§2), so it has no copy constructor and no `std::exception` base. Every standard exception NatPy raises internally
(`LookupError`, `KeyError`, `TypeError`, `IndexError`, `ValueError`, `AssertionError`,
`NullPointerException`) is emitted as its own named C++ type, each an
ordinary `Exception` subclass in CPython's hierarchy (`KeyError` and `IndexError` derive from `LookupError`,
so `except LookupError:` catches a missing dict key) — **no bare std:: exception type stands in
for any of them.** `except IndexError:` (or any of the others) catches a
real, precise, subclassable NatPy type, on exactly the same footing as
`except KeyError:` — there is no special "some exceptions are just a
catch-spelling over a std:: type" carve-out.

```cpp
#include <exception>
#include <string>
#include <stdexcept>

// Root class for all language-level exceptions: an ordinary Ref<T>-managed
// reference class, raised through the NatpyThrown carrier (§2).
class Exception : virtual public object {
protected:
    std::string message_;
public:
    explicit Exception(std::string msg) : message_(std::move(msg)) {}
    const std::string& message() const noexcept { return message_; }
};

// Pythonic specific exceptions -- every one an ordinary Exception subclass,
// constructed the same way, catchable/subclassable the same way.
class LookupError : public Exception {
public:
    explicit LookupError(const std::string& msg) : Exception(msg) {}
};

// str(KeyError(k)) is repr(k) for a single argument.
class KeyError : public LookupError {
public:
    explicit KeyError(const std::string& key) : LookupError(key) {}
    bool natpy_message_is_str() const override { return false; }
};

class TypeError : public Exception {
public:
    explicit TypeError(const std::string& msg) : Exception(msg) {}
};

class IndexError : public LookupError {
public:
    explicit IndexError(const std::string& msg) : LookupError(msg) {}
};

class ValueError : public Exception {
public:
    explicit ValueError(const std::string& msg) : Exception(msg) {}
};

class AssertionError : public Exception {
public:
    explicit AssertionError(const std::string& msg) : Exception(msg) {}
};

class NullPointerException : public ValueError {
public:
    explicit NullPointerException(const std::string& msg) : ValueError(msg) {}
};
```

### Mapping of standard exceptions

| NatPy exception | C++ type | Raised by |
|---|---|---|
| `Exception` | `Exception` (inherits `object` virtually) | User-raised base. |
| `LookupError` | `LookupError` | Unknown codec or error handler; base of `KeyError` and `IndexError`. |
| `KeyError` | `KeyError` (inherits `LookupError`) | `dict[key]` on a missing key. |
| `IndexError` | `IndexError` (inherits `LookupError`) | Out-of-bounds sequence access (`natpy_normalize_and_check_index`). |
| `ValueError` | `ValueError` | Invalid slice step, size-mismatched slice assignment, `typing.cast(T, o)` / `natpy_unbox<T>(o)` / a narrowing downcast whose operand is not a `T`, etc. |
| `TypeError` | `TypeError` | Unsupported operand types and the other run-time type mismatches CPython reports as `TypeError` (`%`-formatting, a non-empty format spec on a type without `__format__`, ...). |
| `AssertionError` | `AssertionError` | Failed `assert` (e.g., `assert x is not None`). |
| `NullPointerException` | `NullPointerException` | Unwrapping a `None`, comparing a `None` handle, etc. |

All eight are hand-written runtime-library primitives (this is the one
`05-stdlib/`-vs-`02-runtime-library/` split that applies to exceptions):
they live here, not as self-hosted `natpy_stdlib` Python, because the
runtime library itself raises them from C++ code (`natpy_normalize_and_check_index`,
`natpy_normalize_slice`, `Ref<T>::unwrap`, compiler-emitted `assert` lowering) that
cannot depend on compiled `natpy_stdlib` output. See
[05-stdlib/overview.md §2](../05-stdlib/overview.md) for the general rubric
this is an instance of. Every *other* standard exception (`ArithmeticError`,
`ZeroDivisionError`, `AttributeError`, `RuntimeError`, ...) is
an ordinary self-hosted `natpy_stdlib/builtins.py` class inheriting one of
these, implicitly imported into every module the same as any other
`builtins` symbol — see
[05-stdlib/builtins.md §2](../05-stdlib/builtins.md).

Because the eight have no compiled class interface, the checker knows them by
their fixed place in this hierarchy: a value typed as one of them has only
`args`, `__cause__`/`__context__` (§6) and the members every object has, is
assignable to its own ancestors (and `object`) only, satisfies no `Protocol`
(it has no structural view to convert through), and is never narrowed by
an `isinstance` test against an unrelated class such as a field-less mixin
([nullability.md §4.1](../01-type-system/nullability.md)). Anything else is a
compile-time error, as on any other fully-known class.

> **`BaseException`.** NatPy has no separate `BaseException` class: in an
> `except BaseException [as e]` clause, as the class of an `isinstance` test and in a type annotation
> (`v: BaseException | None`, `t: type[BaseException] | None`, the conventional
> `__exit__` signature) the name is an alias for the runtime root `Exception`,
> so the bound `e` is an ordinary caught exception (`type(e)`, `str(e)`,
> `isinstance(e, ...)` all work). As a value it is a compile-time error
> (`print(BaseException)`, `issubclass(E, BaseException)`): there is no class it
> could denote. A foreign C++ exception reaches it translated into a NatPy one
> (§7). Inside a generator, `except BaseException` also sees the generator being
> closed, binding a `GeneratorExit()`, while `except Exception` does not
> ([control-flow.md §3a](../03-semantics/control-flow.md)). That is why noexcept
> inference counts an `except Exception`/`except BaseException` as absorbing
> everything a block throws outside a generator
> ([noexcept-inference.md](../04-compiler-internals/noexcept-inference.md) §6).

> **`CancelledError`.** In CPython `asyncio.CancelledError` is a `BaseException`, so that `except Exception` does not stop a
> cancellation. Here it derives from `Exception`, and an `except Exception` of a module that uses async lets it pass
> ([async.md §11](../03-semantics/async.md)).

## 2. Transpiling `try` / `except`

Every NatPy exception is thrown as **one** C++ type, the carrier `NatpyThrown` (`exceptions.h`), which holds the raised
`Ref<Exception>`. `raise E(...)` is `NatPy::rt::natpy_raise(...)`. The carrier has no vtable and so no key function:
every translation unit, with or without C++ RTTI, emits the same weak typeinfo for it, and `catch (NatpyThrown&)`
matches across TUs and shared-library images on every C++ runtime
([runtime-type-info.md §8](../01-type-system/runtime-type-info.md), [shared-libraries.md](../04-compiler-internals/shared-libraries.md) I3).
It is thrown in one place only, `natpy_throw_carrier`, which the `builtins` owner defines outside every precompiled
header: on the MSVC ABI the C++ runtime copies an exception it stores in a `std::exception_ptr` (the `finally`
lowering below) through the copy constructor recorded at the throw site, and Clang leaves that record out of a throw
it reads from a PCH, which would copy the carrier's `Ref` bitwise. A handler copies the exception and never moves it: a
`std::exception_ptr` (a future's `result()`, native code) throws the same carrier again, possibly on several threads.

```python
# Python (NatPy source)
try:
    val = my_dict["missing_key"]
except KeyError:
    print("Key not found")
except ValueError as e:
    log(e)
```

```cpp
// C++ (emitted)
NatPy::rt::NullableRef<NatPy::rt::Exception> __natpy_exc0;
try {
    Ref<builtins::str> val = my_dict->__getitem__(/* "missing_key" */);
} catch (NatPy::rt::NatpyThrown& __natpy_thrown) {
    __natpy_exc0 = __natpy_thrown.exc;   // a copy: the carrier may be thrown again
} catch (...) {
    __natpy_exc0 = NatPy::rt::natpy_translate_foreign();   // §7
}
if (__natpy_exc0) {
    NatPy::rt::NatpyHandlingScope __natpy_handling0(__natpy_exc0);
    if (NatPy::rt::natpy_isa<NatPy::rt::KeyError>(__natpy_exc0.get())) {
        print(/* "Key not found" */);
    } else if (NatPy::rt::natpy_isa<NatPy::rt::ValueError>(__natpy_exc0.get())) {
        auto e = NatPy::rt::natpy_caught<NatPy::rt::ValueError>(__natpy_exc0);
        log(e);
    } else {
        NatPy::rt::natpy_reraise(__natpy_exc0);
    }
}
```

The C++ handlers only collect the exception; the Python handlers run after them, as NTI tests
([runtime-type-info.md](../01-type-system/runtime-type-info.md)) in source order, so the first clause whose class
matches wins. A clause that names `Exception`/`BaseException`, and a bare `except:`, match everything and end the
chain (later clauses are unreachable, as in Python); otherwise a miss re-raises the same object. No handler depends on
C++ exception matching or RTTI, and a `try` costs one catch and one rethrow per level an exception crosses.

- **A name is the module's own first.** `except ValueError` in a module that declares or imports a `class ValueError`
  names that class, as every other use of the name does; the runtime's `ValueError` then passes it by.
- **`e` is the raised object.** `except E as e` binds a `Ref<E>` to the object `raise` threw, so `e` keeps its
  identity: a bare `raise`, `raise e` and a missed handler pass the same object on, and `e` may be stored, passed to a
  function taking `Exception` or compared with `is` like any other reference (§5).
- **Bare `raise`** in a handler is `natpy_reraise(<the handled exception>)`: the same object, its `__context__`
  untouched. Outside every handler of its function it re-raises the exception a caller is handling (below), and
  raises `RuntimeError("No active exception to reraise")` when there is none, as in CPython.
- **The handled exception.** The dispatch runs inside a `NatpyHandlingScope`: a per-thread stack, owned by the
  `builtins` runtime owner, of the exceptions being handled. A handler body and every function it calls see the
  innermost one: `traceback.format_exc()` renders it, and a `raise` chains it as `__context__` (§6). A thread starts
  with none.
- **Generators.** A bare `except:` in a generator also catches the close signal (`GeneratorExitSignal`,
  [control-flow.md §3a](../03-semantics/control-flow.md)), which no other handler sees -- `except Exception` there
  tests that a NatPy exception is handled instead of matching unconditionally: the dispatch then has no NatPy
  exception, and a bare `raise` there rethrows the signal.

**A generic exception class.** `except CycleError [as e]:` with `class CycleError[N](Exception)` catches every
instantiation, as in CPython: each `CycleError<N>` also derives from the empty `NatpyExceptionFamily<...>` of its class
(`exceptions.h`), which is what the clause tests for. Which `N` was raised is only known at run time, so `e` has the
nearest base class without type parameters (`Exception` here); `isinstance(e, CycleError[str])` narrows it to one.

**A tuple of classes.** `except (A, B) [as e]:` catches an exception that is an instance of any
member: its test is `natpy_isa<A>(...) || natpy_isa<B>(...)`, and its body is emitted once. Each member must name a
class that derives from an exception (a bare name or a qualified one); a class that is not an exception, a non-class,
and the empty tuple `except ():` (which catches nothing, and would leave a `try` with no handler) are compile errors
(`an 'except' tuple may only name exception classes`, `an empty 'except ()' tuple catches nothing`).

The bound `e` has the members' nearest common class (`AppError` for `(DiskError, NetError)`,
`Exception` when they only share the root), so the body may use exactly what every member offers;
`type(e)`, `e.__class__` and `isinstance(e, ...)` inside the body see the class that was raised, as in
CPython, not the class the clause names: `except (Base, Other) as e` catching a `Derived` instance
has `type(e) is Derived`.

A `try` statement's `else:` clause runs only when the body completes
normally (no exception, no `return`/`break`/`continue` out of it) — see
[control-flow.md §5](../03-semantics/control-flow.md). A local first
assigned inside the `try` body or a handler and read after the statement is
declared ahead of the `try` (same section).

**`finally`.** The body (or the whole try/except/else core) is wrapped in a
catch-all that saves the in-flight exception; the `finally` block is emitted
inline after it, in function scope, and then re-dispatches:

```cpp
{
  std::exception_ptr __natpy_fin_exc3;
  int __natpy_fin_jump3 = 0;                 // only when a jump leaves the region
  try { /* body, or the try/except/else core */ }
  catch (...) { __natpy_fin_exc3 = std::current_exception(); }
__natpy_fin_label3:;
  { /* FINALLY */ }
  if (__natpy_fin_exc3) std::rethrow_exception(__natpy_fin_exc3);
  if (__natpy_fin_jump3 == 1) { return __natpy_ret.take(); }   // if-chain, never switch
  if (__natpy_fin_jump3 == 2) { /* break */ }
  if (__natpy_fin_jump3 == 3) { /* continue */ }
}
```

A destructor-based guard is not used: a throw from a destructor during
unwinding is `std::terminate`, whereas Python replaces the in-flight
exception. Here a `raise` inside the `finally` simply propagates out of the
inline block, replacing the saved exception.

- **`return` / `break` / `continue` through a `finally`** evaluate their value
  first, record a jump code and `goto` the wrapper's label; the dispatch above
  performs the real statement after the finally ran (nested finallys chain
  outward). A returned value is copied into a `NatPy::rt::ReturnSlot<R>
  __natpy_ret` (`return_slot.h`, `void` specialization included) declared at
  the top of the function, so the value is the one computed before the
  `finally` (no implicit move, and a `finally` that reassigns the returned
  local does not change it). Only functions with such a return get a slot.
- **Bare `raise` inside a `finally`** re-raises the saved exception when there
  is one (`std::rethrow_exception`); on the normal path it re-raises the
  enclosing handler's exception, else a caller's (§2), or raises
  `RuntimeError("No active exception to reraise")` when none is active.
- **`return` / `break` / `continue` that would leave a `finally`** is a compile
  error (`'return' inside 'finally' is not allowed (it would discard an
  in-flight exception; PEP 765)`); a loop or `def` nested inside the `finally`
  may use them freely.
- **`except*`** (exception groups) is rejected at compile time.
- **`yield`/`yield from` inside `except:`/`finally:`** of the same `try` is a
  compile error (`'yield' is not allowed inside 'except:'/'finally:' (NatPy
  generators cannot be resumed with a value or exception injected by the
  consumer)`) -- NatPy never supports `.throw()`/`.send()`, so a suspension
  point there could never be resumed meaningfully. `yield`/`yield from` stays
  legal in the `try:` body and in `else:`; a nested `def`/lambda inside
  `except:`/`finally:` may still yield freely in its own body. How a suspended
  generator runs its `finally` on destruction is
  [control-flow.md §3a](../03-semantics/control-flow.md).

## 3. Index-range errors

Out-of-bounds sequence access throws a real `IndexError` from
`natpy_normalize_and_check_index` (see [collections.md](collections.md)).

```python
# Python (NatPy source)
items: list[int] = list()
items.append(10)
items.append(20)

try:
    broken: int = items[-5]   # triggers automatic out-of-range exception
except IndexError:
    print("Caught safely!")
```

```cpp
// C++ (emitted)
List<int64_t> items = natpy_make_ref<ListCollection<int64_t>>();
items->append(10);
items->append(20);

try {
    // natpy_normalize_and_check_index(-5, 2) raises a real IndexError.
    int64_t broken = items->getitem(-5);
} catch (NatPy::rt::NatpyThrown& __natpy_thrown) { /* ... the dispatch of §2 ... */ }
// if (natpy_isa<IndexError>(...)) { std::cout << "Caught safely!\n"; }
```

## 4. Slice / value errors

Operations that violate Python value rules (a zero slice step, or a slice
assignment whose replacement size does not match an extended slice) raise a
real `ValueError`.

## 5. User-defined exceptions

A user class inheriting `Exception` (directly or transitively) is an
**ordinary NatPy reference-type class** — no special-cased codegen. It follows
the same single-inheritance rule as any other class
([classes-inheritance.md](../01-type-system/classes-inheritance.md)), is
constructed via `natpy_make_ref<T>(...)`, and is raised/caught by reference the same
way built-in exceptions are. `Exception` and its direct runtime-library
subclasses (`LookupError`/`KeyError`/`TypeError`/`IndexError`/`ValueError`/
`AssertionError`/`NullPointerException`, `exceptions.h`) take a plain
`std::string` message, not `Ref<str>`, so a `super().__init__(msg)` call whose
direct base is one of these converts a `str`-typed argument via `->utf8()`
(`StringStorage::utf8()`, [strings.md](../02-runtime-library/strings.md) §1) —
a user-defined non-exception base's `__init__`, by contrast, already expects
NatPy's normal `Ref<str>` spelling and needs no such conversion.

```python
# Python (NatPy source)
class ValidationError(Exception):
    field: str

    def __init__(self, field: str, msg: str) -> None:
        super().__init__(msg)
        self.field = field
```

```cpp
// C++ (emitted)
class ValidationError : public Exception {
public:
    Ref<builtins::str> field;

    ValidationError(Ref<builtins::str> field_, Ref<builtins::str> msg)
        : Exception(msg->utf8()), field(std::move(field_)) {}
};

// raise ValidationError("age", "must be positive")
//   ->  NatPy::rt::natpy_raise(natpy_make_init<ValidationError>(field, msg));
// except ValidationError as e:
//   ->  if (natpy_isa<ValidationError>(...)) { Ref<ValidationError> e = ...; ... }   (§2)
```

**A caught exception is the raised object.** The handler's `e` is an ordinary `Ref<E>` local bound to the object the
`raise` threw -- the carrier holds a `Ref`, never a copy -- so it is used like any other reference: its fields can be
written and its methods called, it can be stored, returned, passed to a function taking `Exception`, used as `from e`,
and `e is stored` holds afterwards, as in CPython.

### Constructor arguments, `str(e)` / `repr(e)`

A builtin exception — and any class that inherits its constructor from one,
i.e. whose method resolution order has no `__init__` ahead of that builtin base's (`class E(ValueError, Mixin)`, where
the mixin's stands behind it, too; it gets a forwarding `NatpyExceptionArgs` constructor) — takes CPython's `*args`: the
call lowers to `natpy_make_ref<E>(natpy_exception_args(a))` for one argument and to a chained
`NatpyExceptionArgsBuilder{}.add(a).add(b)...finish()` for two or more (a chain evaluates the
arguments left to right on every compiler; the arguments of one function call have no defined order
and MSVC evaluates them right to left), which renders each argument's `repr()` once. `str(e)` is then `""`, `str(arg)`, or the
argument tuple's repr for 0, 1 or N arguments, and `repr(e)` is
`ClassName(<args>)` — `ValueError()` and `ValueError('')` stay distinct. A
caught exception (`E&`), a `Ref<E>`, and an `object`-typed value
holding one all stringify this way: for an `Exception` subclass with no
`__repr__`/`__str__` of its own, the repr/str entries of its class's `NatpyDynOps`
table, which `object`'s dynamic repr/str dispatch calls
([runtime-type-info.md §3a](../01-type-system/runtime-type-info.md)), are
`natpy_exception_repr_utf8`/`natpy_exception_str_utf8`. `e.args` is the arguments themselves, as a
`tuple[object | None, ...]` ([tuple.md §6](tuple.md)): each argument is kept
boxed alongside its rendered text, and a runtime-raised exception (a message
only) reports `(message,)`. `raise E(*seq)` spreads a sequence into the
arguments. A compiled subclass with its own `__str__`/`__repr__` uses that
instead; one that defines only `__repr__` keeps `BaseException`'s `__str__`, as in CPython. A
`super().__str__()` or `super().__repr__()` that no class above declares is that text too
(`natpy_super_str_utf8`/`natpy_super_repr_utf8`; for a class that is no exception, `object`'s own).

A class with an `__init__` of its own (a `@dataclass`'s synthesized one included) is built by
`natpy_make_exception<E, N>(args...)`: when that `__init__` never reached the builtin one,
`e.args` is the call's `N` positional arguments, which CPython's `BaseException.__new__` stores before
`__init__` runs. `e.args` cannot be assigned. Two limits: inside such an `__init__` itself `self.args` is not filled in yet, and a class whose
`__init__` takes a `Callable` records nothing (a callable has no `object` form for `args` to hold).

`OSError(errno, strerror[, filename])` builds the subclass the errno names
(`FileNotFoundError`, `FileExistsError`, `PermissionError`, `IsADirectoryError`, `NotADirectoryError`, `TimeoutError`),
as in CPython: a construction of `OSError` itself with two or more arguments is a call of `builtins._new_os_error`,
which asks `natpy_os_error_class_name` (`natpy_rt/os_error.h`). `e.args` is `(errno, strerror)`; the subclasses CPython
has and NatPy does not (`ConnectionError`, ...) come out as plain `OSError`.

`KeyError` follows CPython's special case: `str(KeyError(k))` is
`repr(k)`; a container lookup miss (`d[k]`, `del d[k]`, `set.remove(k)`)
raises `KeyError(key)` with the missing key itself, so `str(e)` is
`'missing'` / `5` and `e.args == (key,)` exactly as in CPython.

**Raise lowering.** A raise is a cold path, so it stays out of line. `raise E(args...)` and `assert c, msg`, where `E` is a
builtin exception (or inherits its constructor), lower to a call of one `[[noreturn]] NATPY_RT_COLD_NOINLINE`
helper (`export.h`: `__declspec(noinline)` on MSVC, `[[gnu::noinline, gnu::cold]]` elsewhere), each performing exactly the
former `natpy_raise(natpy_make_ref<E>(natpy_exception_args(args...)))`:

- `natpy_raise_new<E>(a, b, ...)` when every argument is a name or a literal -- the caller evaluates them;
- `natpy_raise_built<E>([&]() { return natpy_exception_args(...); })` for every other argument list (concatenation,
  f-strings, calls, a `*spread`): the lambda is invoked inside the cold function, so the formatting code is emitted
  once there, not at the raise site. Arguments are still evaluated left to right, exactly once, and an exception they
  throw propagates from the raise as before;
- `natpy_raise_from<E>(make_args, cause)` for `raise E(...) from Y`: it builds `E`, then evaluates `cause()`, stores it as
  `cause` with `suppress_context`, and raises (the order of the old inline form).

The decision is **structural**, made on the typed node and never on rendered text: the raise operand is a `Call` whose
callee names a non-generic exception class whose constructor is a builtin one (`exception_ctor_is_builtin`) and that
carries no conversion annotation. A user exception class with its own `__init__`, a function returning an exception,
`raise E` (class form), `raise e` of a variable and `from` with such operands keep the generic
`natpy_raise(<expr>)` form. The runtime's own `const char*` helpers (`natpy_throw_index_error(const char*)` and the
value/type/null-pointer ones, declared in `detail/exception_fwd.h`) are cold out-of-line too, so
`natpy_normalize_and_check_index` builds no `std::string` at its inlined sites. Noexcept inference and the emitted-C++
check recognize all of `natpy_raise`, `natpy_raise_new`, `natpy_raise_lit`, `natpy_raise_built` and `natpy_raise_from`
as raises ([noexcept-inference.md](../04-compiler-internals/noexcept-inference.md)).

`IndexError` messages are CPython's per-type text: `list index out of
range`, `list assignment index out of range`, `pop index out of range` /
`pop from empty list`, `string index out of range`, `bytearray index out of
range`, and `index out of range` for `bytes`.

## 6. Exception chaining (`__cause__` / `__context__`)

`Exception` carries two `NullableRef<Exception>` fields, `cause` and
`context`, mirroring Python's `__cause__` / `__context__`:

- `raise X from Y` sets `X.cause` to `Y` explicitly and, as CPython's `__suppress_context__`, the
  `suppress_context` flag, even for `from None`: a printed chain (`traceback`, an escaping exception) shows `cause`
  when it is set and `context` only when neither is.
- Both are writable as in CPython (`e.__cause__ = other`, `e.__context__ =
  None`): the store lowers to the `cause`/`context` field, and storing `__cause__` sets `suppress_context` too.
  `e.__suppress_context__` reads and writes that flag (a `bool`).
- **Implicit chaining.** Every raise while an exception is being handled -- a `raise` in a handler body, with or
  without a bound name, in a function the handler calls, a runtime-raised `KeyError`/`IndexError`, a foreign C++
  exception translated there (§7), and `raise X from Y` too -- sets the new exception's `context` to the handled one
  (§2's per-thread stack), as CPython does. `natpy_raise` does it (`natpy_chain_context`): re-raising the handled
  exception itself changes nothing, and a link of the handled exception's own context chain that would close a cycle
  through the new one is cut first, as CPython cuts it. A bare `raise` and a missed handler re-raise without
  chaining.

```python
# Python (NatPy source)
try:
    parse(data)
except ValueError as e:
    raise ValidationError("data", "parse failed") from e
```

```cpp
// C++ (emitted), the handler body of §2's dispatch
NatPy::rt::Ref<NatPy::rt::ValueError> e = /* the handled exception */;
{ auto __exc = NatPy::rt::natpy_make_init<ValidationError>(/* "data" */, /* "parse failed" */);
  __exc->cause = e; NatPy::rt::natpy_raise(std::move(__exc)); }   // natpy_raise also sets context = e
```

**Deviation: no implicit `__context__` from a `finally`.** An exception raised
inside a `finally` block replaces the in-flight one, but is not linked to it
through `context` (CPython would set `__context__` to the replaced
exception): a `finally` is no handler, so the in-flight exception is not on the
handled-exception stack. Chaining works inside `except` handlers as described above.

**An exception that escapes the program** -- a binary's `__main__`, a module's initialization, a library's C entry
point -- is reported on stderr the way CPython reports it, without frames (the chain and the `Type: message` line,
`traceback_native.h`), and the exit status is 1; `sys.exit(n)` (`SystemExit`) exits with `n` unreported
([modules.md §6](../03-semantics/modules.md)).

## 7. Foreign C++ exceptions

Native code reached through `__emit_cpp__` glue or the runtime may throw a C++
exception that is not a NatPy one: `std::out_of_range` from `.at()`, a
`std::filesystem::filesystem_error`, `std::bad_optional_access` from an
`std::optional` unwrap, `std::bad_alloc` from `operator new`. Every `try` with
handlers translates it in its `catch (...)` (§2), so `except IndexError`,
`except OSError` and `except Exception` see the exception CPython would raise
for the same failure: `natpy_translate_foreign()` (declared in `exceptions.h`,
defined by the `builtins` owner) returns a carrier's exception as it is,
rethrows the generator close signal, and maps the rest:

| C++ exception | Raised as |
|---|---|
| `std::bad_alloc` | `MemoryError` |
| `std::system_error` (`std::filesystem::filesystem_error` included) | `OSError`, or the subclass its POSIX error condition names (`FileNotFoundError`, `FileExistsError`, `PermissionError`, `IsADirectoryError`, `NotADirectoryError`, `TimeoutError`); `errno` and `strerror` come from a POSIX condition, a Windows-only code reads `[WinError N]`, and `filename` is a filesystem error's first path |
| `std::out_of_range` | `IndexError` |
| `std::bad_optional_access` | `NullPointerException` |
| `std::overflow_error` / `std::underflow_error` | `OverflowError` / `ArithmeticError` |
| `std::invalid_argument`, `std::domain_error`, `std::length_error`, `std::range_error`, `std::format_error` | `ValueError` |
| `std::bad_function_call`, `std::bad_cast`, `std::bad_typeid`, `std::bad_variant_access` | `TypeError` |
| any other `std::exception` | `RuntimeError(what())` |
| anything else | `RuntimeError("unknown C++ exception")` |

**Where the C++ classes are told apart.** The `builtins` owner constructs the NatPy class; which one is decided by
`natpy_classify_foreign` (`natpy_rt/detail/foreign.h`, defined by `foreign_impl.h`, which the owner's `.cpp` includes),
the **only** code that looks at a C++ library exception's class. It needs no C++ RTTI
([runtime-type-info.md §8](../01-type-system/runtime-type-info.md)). Where libc++ is the C++ library a typed `catch` of a
C++ library class is unreliable: where typeinfo compares by address, every TU without RTTI that instantiates an inline
library throw (vector growth, `optional::value`, `string::at`) emits a hidden copy of that class's typeinfo, the linker
binds the image's references to those copies, and an exception the C++ library throws from its own shared library
(`operator new`'s `std::bad_alloc`, `std::stoi`'s `std::invalid_argument`, a `filesystem_error`) then matches none of
them. So there the classifier reads the in-flight exception's typeinfo (`__cxa_current_exception_type`) and object
(`std::current_exception()`, whose libc++ `exception_ptr` is that object's address) and walks its base classes through the Itanium C++ ABI's typeinfo layout, comparing
mangled names, which every copy shares: a typeinfo object's kind comes from the typeinfo slot of its vtable (the C++ ABI
library's own classes, emitted with RTTI), each target class's mangled name from a sample thrown once, and the base's
offset gives the subobject `what()`, `code()` or `path1()` is read from. With MSVC and libstdc++, which compare typeinfo
by name, an ordinary typed `catch` decides. A glue snippet or runtime header must not catch a C++ library class itself
(`catch (...)` then `natpy_translate_foreign()` instead); `tests/harness/test_no_rtti_lint_e2e.py` rejects a typed
`catch` of anything but the carrier and the close signal outside the classifier.

A `finally` needs no translation: it rethrows the exception unchanged, to be translated by whichever handler catches
it next. Because every exception a handler sees is a NatPy one, `except Exception` catches everything a block can
throw outside a generator, which noexcept inference relies on
([noexcept-inference.md §6](../04-compiler-internals/noexcept-inference.md)).

## Open design questions

(none remaining in this document)

## See also

- [collections.md](collections.md) — where `IndexError` / `KeyError` /
  `ValueError` originate.
- [nullability.md](../01-type-system/nullability.md) — `NullPointerException`
  from unwrapping `None`.
