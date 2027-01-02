# Noexcept Inference (S5.7)

> How NatPy decides which emitted C++ functions carry `noexcept`: a pass that
> proves a function cannot exit through an exception — it raises nothing,
> evaluates nothing that may raise, and calls nothing that may throw — and
> marks it, plus the noexcept-by-default contract property getters follow.
> The emitted `.h`/`.cpp` stay byte-identical across both memory-model
> backends ([memory-model.md](../01-type-system/memory-model.md)).

Enabled by default. `-fno-noexcept-inference` keeps only what the source says
(`@__noexcept__`, [cpp-glue.md](cpp-glue.md)), the getter contract and the
overrides a `noexcept` slot forces (§4), which are language semantics. The flag is folded into the global configuration
hash ([pipeline.md §3](pipeline.md)) with a `NATPY_NOEXCEPT_INFER_VER`
constant bumped whenever the pass proves something different.

## 1. Where it runs

Stage **S5.7**, after S5.4b (definite assignment) and before S5.5
([refcount-elision.md](refcount-elision.md)), over every module's Typed IR and
the whole build's `ResolvedInterface`s, module by module in import-wave order.
It runs under `--check` too, because the getter contract is checked here.
Every module a wave imports is final when the wave runs — an earlier wave, a
module reused by an incremental build, or a library bundle (the stdlib
included) — and is read from its recorded interface facts.

The pass first drops from each body the statements that can never run: those after a `return`, `raise`, `break` or
`continue`, or after an `if` or `try` whose every arm leaves. No analysis visits them, so none decides how they read a
local, and they are not emitted. A `yield` among them keeps them, because it is what makes the function a generator.

## 2. Soundness bar

`noexcept` is a promise C++ enforces with `std::terminate`. A function is
marked only when no execution can reach its boundary with an exception, so on
a correct program the mark changes nothing observable. Two things are
deliberately outside the analysis:

- **Allocation failure is fatal.** The SGCL backend already aborts on out of
  memory (memory-model.md §4); a `std::bad_alloc` (a `str`/`bytes` buffer, or
  any allocation under `--no-gc`) inside a function NatPy emitted `noexcept`
  terminates instead of reaching a bare `except:`. This is what keeps the
  emitted code identical across backends.
- **Data races.** A check that cannot fail in a single thread (a narrowed
  read, a loop's index within bounds) is assumed not to fail, as nullability.md
  §4 already does.

## 3. Facts

Each fact lives on the interface, crosses module boundaries in `.ntpi`
(format 28+) and is folded into `FP_iface`, so a body edit that flips one
rebuilds the importers (pipeline.md §7):

| Fact | Meaning |
|---|---|
| `ResolvedFunction::noexcept_spec` | What `@__noexcept__` says: `Default`, `On` (`@__noexcept__`, `@__noexcept__(True)`; trusted), `Off` (`@__noexcept__(False)`). |
| `ResolvedFunction::nothrow` | A call of exactly this implementation, arguments already evaluated, cannot propagate: prologue (hoisted and keyword-only defaults), stub body and body. For a generator, creating it. `On` implies it. |
| `ResolvedFunction::gen_body_nothrow` | A generator's body cannot throw, so iterating it cannot either. |
| `ResolvedFunction::defaults_nothrow` | Every native C++ default argument — evaluated at the call site — cannot throw. |
| `ResolvedFunction::noexcept_inferred` | Emit `noexcept` (§4). |
| `ClassInterface::field_defaults_nothrow` | Every dataclass field default or `default_factory`, ancestors' included, cannot throw: a synthesized constructor evaluates them at the call site. |

An `@overload` set has these facts per overload, each judged on the body that overload compiles: its copy of the
implementation's body under the implementation's `@__noexcept__`, or -- for an overload with a body of its own
([functions-and-calls.md §11a](../03-semantics/functions-and-calls.md)) -- that body under the stub's own
`@__noexcept__`. That is how `math.sqrt`'s `cython.double` overload is `noexcept` while its `float` one, which raises
CPython's `ValueError`, is not.

`nothrow` is computed for every function, overridable ones included: a call
whose target is known exactly (`super().m()`, an inherited method called on a
final or value receiver) uses it even when the function itself cannot be
marked. Codegen reads one predicate, `emits_noexcept(f)` (`On` or
`noexcept_inferred`), at every signature it prints for the function and at
every synthesized override of its slot.

## 4. Which functions are marked

`noexcept_inferred` holds for a function with a body, `nothrow`, spec
`Default`, not `@lru_cache`, not abstract, that no subclass can override:

- a free function, `@staticmethod`, `@classmethod` (a C++ `static`; `cls.m()`
  dispatches statically) or `__init__` (non-virtual);
- a method of a final class, a `@final` method, a `@value_type` or enum method;
- a generator's creating function (its body starts suspended, generator.h);
- under the same rule, property accessors and `<name>_generator_impl` bodies.

An overridable method is never inferred: a subclass in any importing module
or bundle consumer may override it and raise, and C++ requires an override of
a `noexcept` virtual to be `noexcept`.

**Getters are the exception: noexcept by default.** A property getter on any
class, overridable or not, is `noexcept` when the getter of the class that
first declares the property (the *root*) is provably `nothrow`; a root whose
body may raise silently stays non-`noexcept`, and `@__noexcept__(False)` on
the root lifts the contract. An abstract root is `noexcept` only with an
explicit `@__noexcept__`. Overrides follow the root's slot: under a
`noexcept` slot an override is emitted `noexcept`, and one whose body may
raise is a compile error naming the base (as is `@__noexcept__(False)` on the
override); under a non-`noexcept` slot an override stays non-`noexcept` unless
explicit or ordinarily eligible. Setters and deleters follow the ordinary
rule. A getter read through a virtual receiver under a `noexcept` slot cannot
throw, which is what callers gain. See classes-inheritance.md §7.

**Overrides of an explicit `@__noexcept__` method or setter** follow the same
shape: C++ requires them to be `noexcept`, so one with a body is emitted
`noexcept` when it is provably nothrow and is a compile error otherwise; an
abstract one must say `@__noexcept__`, and `@__noexcept__(False)` on one is an
error (cpp-glue.md). Such an override is itself a `noexcept` slot for the
classes below it and for callers, whatever order a module's methods are
decided in (`is_noexcept_slot`, interface.h).

**An explicit `@__noexcept__` is verified.** Its `__emit_cpp__` glue is
trusted only after a lint: a `throw`, a `natpy_throw_*` helper, a checked
accessor (`.at()`, `.value()`, `.unwrap()`), a checked conversion
(`natpy_unbox`, `natpy_cast_object`, `natpy_normalize_and_check_index`) or a
`std::sto*` parse in the glue, outside a `try` statement, is a compile error
(`noexcept_glue_violation`, noexcept_check.h). Every other source in its body,
and every function it calls, must be provably nothrow. Like the getter
contract this runs even under `-fno-noexcept-inference`.

Excluded: nested defs and lambdas (stored in a `NatPy::rt::Function`, whose `std::function` erases
`noexcept`; §5 still uses their facts), decorated public wrappers (no body of
their own; the `__natpy_impl_0` they forward to is eligible), virtual
generator adapters, `__natpy_init_module__` and `main`.

## 5. Callee identity

The checker records what each call, operator, subscript and attribute access
reaches (`TypedAnnotations::callee`: the declaring function's key and whether
dispatch to it is exact); the pass never re-derives it, because a wrong guess
is unsound where a missing one is only conservative. Dispatch is exact for
static calls, `super()` calls, non-overridable methods and receivers whose
static class is final or a value type. A non-exact call cannot throw only when
its slot `emits_noexcept`. A nested `def` or a lambda bound to a local that
the enclosing function binds once is called exactly (closures capture by
value; a non-empty `Function` cannot throw `bad_function_call`): its
name must have no other binding in the function's scope -- parameters,
comprehension targets, `except ... as`, imports included -- and the closure
must be undecorated. A `Callable` parameter or value may throw.

## 6. What may throw

The classifier is a whitelist: a node may throw unless a rule below proves it
cannot, and the rules mirror codegen's lowering.

- **Never nothrow:** `raise`; a bare `raise`; `__emit_cpp__` not declared `nothrow=True`
  ([cpp-glue.md](cpp-glue.md)); `assert` (unless its test is literally `True`); a stub
  body of a value-returning function (`NotImplementedError`); `next(it)` with **no default** (it raises
  `StopIteration` on an exhausted iterator; a caller that must stay `noexcept` writes the first element as `next(it,
  default)` or as a `for` loop with an early `return`/`break`, see the Iteration bullet); sequence indexing and `d[k]`; `%`-formatting; a call through a `Callable`.
- **Arithmetic:** Python `int` `+ - * **` and shifts are raw C++ (overflow is
  undefined, never raised) and cannot throw; `/ // %` on Python `int`/`float`
  and native integer `// %` raise `ZeroDivisionError` unless the divisor is a
  nonzero literal; native integer shifts raise unless the count is a
  non-negative literal; native float arithmetic and native integer `/` cannot.
- **Equality and hashing:** a container display, an `in` test or a dict store
  cannot throw when the element/key's `==` and hash cannot: primitives, `str`,
  `bytes`, `None`, enums, fixed tuples of these, value dataclasses without their
  own `__eq__`/`__hash__` whose fields qualify, and *final* reference classes
  with neither dunder declared nor synthesized by a dataclass anywhere in their
  chain (a reference class's `==` and hash dispatch dynamically to the
  receiver's own dunders, so a subclass could raise). The same rule covers the
  `set`/`dict` methods whose stdlib bodies only hash, compare and store the key
  (`hashed_container_method_nothrow`): `s.add(x)`, `s.discard(x)`, `d.get(k[, default])`,
  `d.pop(k, default)` and `d.setdefault(k, default)` on a builtin `set`/`dict` receiver.
  Still throwing: `s.remove(x)`, `s.pop()`, `d.pop(k)` with no default and `del d[k]`
  (`KeyError` on a missing key), `d.popitem()`, an `OrderedDict` or a `_Mapping`/`_MutableMapping`
  receiver (their `get`/`pop` dispatch to a `__contains__` the receiver may override), and any
  call whose key type fails the rule.
- **Spreads and augmented properties:** `f(*src)` iterates `src`; `obj.p += v`
  runs the setter as well as the getter.
- **Iteration:** a `range`, `list`, `tuple`, `dict`, `set`, `str`, `bytes` or
  enum loop cannot throw by itself; a generator called directly in the loop
  header follows its `gen_body_nothrow`; any other iterator may throw.
  `next(x, default)` is the same rule applied to one advance: its lowering is `__iter__()`, `__next__()`,
  `__value__()`, else the default, so it cannot raise (no `StopIteration`) exactly when iterating `x` cannot. `x` is
  judged as a loop header is (a builtin container or text, a `range(...)` call, a generator called directly), or is
  `iter(y)` for such a `y`, or is a local bound exactly once (no other binding in the function)
  to `iter(y)` or to a direct generator call, which is how `it = iter(xs)` followed by `next(it, None)` is proven. The
  builtin `iter(y)` call itself is nothrow under the same condition on `y` (it is `y.__iter__()`: an iterator
  allocation, which, like a container display, the classifier does not count as throwing); otherwise it stays the generic
  stdlib call. `x` and the default contribute their own effects as always. A parameter, a user-defined iterator, an
  `Iterator[T]`, `csv.reader`, a dict view (`d.values()`, a generator-backed iterator the loop rule does not accept
  either) and a `range`-typed variable (not a `range(...)` call) stay throwing, like the one-argument form.
- **Narrowed reads:** a narrowed parameter or local cannot throw; a narrowed
  attribute chain or global may (it is re-checked at the read,
  nullability.md §4) unless no call, `yield`, `await` or store to the same
  field or global can run between the narrowing and the read.
- **Generics:** an operation that dispatches on a type-parameter operand
  (`==`, `<`, `hash`, truthiness, `str`, arithmetic, a protocol call) may
  throw for some instantiation, so it counts as throwing; copying, storing and
  passing a `T` cannot.
- **`try`:** a bare `except:` and `except Exception`/`except BaseException`
  absorb everything the block may throw (a foreign C++ exception reaches every
  handler translated into a NatPy one, exceptions.md §7; the generator close
  signal, the one thing `except Exception` lets by, arises only in a generator,
  which is never `noexcept`); other typed handlers absorb nothing. Handlers,
  `else` and `finally` count unprotected.

S5.7 also stamps `TypedAnnotations::may_throw` on every node it classifies;
S5.5's CFG adds an exception edge only for a statement whose bit says it may
throw (or that has none), so a call that cannot throw blocks no move.

## 7. Fixpoint

Facts are the nodes of a per-module greatest fixpoint (import cycles are
rejected, so every recursion lies inside one module): every analyzed function
starts optimistic and loses `nothrow` as soon as its body has a throwing node
or an edge to a fact that does not hold. Recursion that raises nowhere stays
`nothrow`. `@lru_cache` functions, abstract methods and functions without a
body are pinned to may-throw; `@__noexcept__` is pinned to `nothrow` and then
verified (§4).

## 8. Testing

`tests/harness/test_noexcept_inference_e2e.py` asserts, per function, the
verdict (`NATPY_DUMP_NOEXCEPT=1` prints `module::qname nothrow= eligible=
reason=`) and the presence or absence of `noexcept` in the emitted `.h` and
`.cpp`. `tests/cases/noexcept_inference.py` is the behavioural guard: every
function at risk of a wrong `noexcept` raises and its caller catches the
exception, so a wrong mark aborts the run.

Codegen checks every definition it emits `noexcept`, inferred or explicit, on
every build: a `throw`, `std::rethrow_exception`, `natpy_raise` or one of its out-of-line forms
(`natpy_raise_new`/`_lit`/`_built`/`_from`, exceptions.md §5), a `natpy_throw_*`
helper, or a dividing or shifting runtime helper whose divisor or count is not a
literal ruling the raise out, anywhere outside a `try` statement and a lambda
body, is an internal compiler error (exit code 4, cli.md §4) rather than C++ that
would `std::terminate`. A `try` statement is skipped whole because whether its
handlers run depends on what its block throws, which this pass already judged:
its `except` dispatch re-raising what a handler captured from the block
(`natpy_reraise`, exceptions.md §2) is not a violation;
a lambda body is judged where the closure is called. Generators and the bodies of `async def`s are exempt:
their body raises into the coroutine promise, not out of the creating call. An `await` may always raise
([async.md §15](../03-semantics/async.md)).

## Open design questions

- **Exception-class summaries.** A set of classes per fact instead of one bit
  would let a typed handler (`try: d[k] except KeyError:`) absorb its sources.
- **Conditional `noexcept` for generics.** A fact "nothrow provided `T`'s
  `==`/hash/... are" would be checked per instantiation at call sites and
  emitted as `noexcept(trait<T>)`; it must share one rule table with the
  runtime traits.
- **Effect-typed `Callable`.** A `Callable` parameter may throw; a
  `noexcept`-carrying callable type would need a language feature.
- **Whole-program class-hierarchy analysis.** In a binary build the override
  set of a program's own classes is known, so a whole slot could be marked;
  rejected for now because a subclass in an importing module would rewrite
  the imported module's header, inverting incremental builds.
- **Not pursued:** `__natpy_init_module__` runs once and an initialization
  failure must stay reportable through `main` and the library entry points.
