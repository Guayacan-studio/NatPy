# Function Decorators (user-defined)

> How a user-defined function decorator (`@mi_decorator`) is recognized,
> validated, and lowered. NatPy has no runtime function-object layer, so a
> decorator is a **compile-time, statically-validated transformation**: the
> compiler recognizes two canonical decorator-definition shapes, checks them
> against a fixed contract, and rewrites the decorated function into a chain
> of invocations of a generated, generic wrapper.

This document is the normative home for the feature. The motivating example
(free functions and instance methods, both no-argument and configurable
decorator forms) is mirrored in `tests/cases/decorators_callable.py`; the
negative space lives in `tests/errors/err_decorator_*.py`.

## 1. Status and scope

**Status: implemented for** free functions with the two decorator-definition
shapes of §3, mandatory `functools.wraps`, compile-time-constant custom
arguments, and cross-module imports/re-exports. Stacked decorators, `-> None`
functions, configurable decorators, and decorated targets with defaults,
keyword-only parameters, `*args`, and `**kwargs` are all included. Decorated
*methods* are rejected (see below).

**Out of scope in v1** (each a compile-time error, never a silent
miscompile):

- Decorators on **methods** (`@staticmethod` / `@classmethod` included), on
  `@property` getters/setters/deleters, `__init__` / `__del__`, abstract
  methods, generic functions, and generators.
- Non-constant custom decorator arguments (variables, function calls, etc.).
  Only literals and other compile-time constants are allowed; see §7.
- Using a decorator as an ordinary runtime value (`d = mi_decorator;
  mi_decorator(f)`); the decorator name is erased and has no runtime
  representation.
- Decorators that change the decorated function's signature; §8.

These restrictions are what make the transform deterministic at compile time.
Any code that compiles under NatPy's decorator rules also runs identically
under CPython (the decorator is ordinary Python there); the reverse is not
attempted.

## 2. Relationship to the existing compiler-recognized decorators

The compiler already recognizes a fixed set of decorator names and folds them
into declaration metadata (`@staticmethod`, `@classmethod`, `@property`,
`@overload`, `@abstractmethod`, `@final`, `@__inline__`, `@__noexcept__`,
`@dataclass`, `@value_type`, ...). Those are *annotations*, not runtime
wrappers: they change the emitted declaration shape directly.

A **custom decorator** is anything else — a name resolving (in the same
module) to a function definition matching the §3 contract. It does not change
the decorated function's declaration shape; it changes *where the function's
body goes* (§9). The two families do not interact in v1: combining a custom
decorator with a recognized one on the same function is a compile-time error,
and the recognized decorators above are not applicable inside a wrapper body.

A recognized decorator is the object it is imported as, not a spelling: `@dataclasses.dataclass`,
`@abc.abstractmethod`, `from typing import final as sealed` and `import functools as ft` + `@ft.cache` all mean
the bare name (`src/frontend/canonical_markers.cpp` rewrites them at the start of S2). A function of the program
called like one (`def final(cls)`) is not one, and decorating with it is an error. So is decorating with a name that
only one arm of a conditional import ([modules.md §9](modules.md)) binds to a recognized decorator.

No decorator is ignored. Each of these is a compile-time error:

- a class decorator outside the supported set
  ([classes-inheritance.md §5](../01-type-system/classes-inheritance.md));
- a function or method decorator that is neither recognized nor a plain name (`f`, `m.f`, called or not) that a
  custom decorator may have: a lambda, a subscript, an attribute of something not imported;
- any decorator on a nested `def`, except `@functools.wraps(...)` on a decorator's wrapper;
- `@size.setter` on a method not called `size`, which in CPython defines a second property.

## 3. The two accepted decorator-definition shapes

NatPy recognizes exactly two shapes of decorator *definition*. Shape A is the
no-argument form; shape B is the configurable (decorator-factory) form.

```python
# Python (NatPy source) -- Shape A: no custom arguments
from typing import Callable
from functools import wraps

def mi_decorador[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        # arbitrary run-time computation over args/kwargs is allowed here
        resultado = func(*args, **kwargs)
        return resultado

    return wrapper
```

```python
# Python (NatPy source) -- Shape B: configurable (decorator factory)
def trazar[**P, R](func: Callable[P, R] | None = None, *, prefijo: str = "DEBUG") -> Callable[P, R]:
    def decorador(actual_func: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual_func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            print(f"[{prefijo}] Ejecutando {actual_func.__name__}")
            return actual_func(*args, **kwargs)
        return wrapper

    # bare `@trazar` (no parentheses): func holds the function immediately
    if func is not None:
        return decorador(func)

    # `@trazar(...)`: return the decorator to apply to the function
    return decorador
```

The shared, normative constraints (both shapes, all enforced at compile time
with a diagnostic rather than ignored):

1. The decorator must declare **PEP 695 type parameters** containing exactly
   one `ParamSpec` (spelled `**P`) and one `TypeVar` (spelled `R`), in the
   `Callable[P, R]` contract of §3 rule 6. This is the only place NatPy
   accepts a `ParamSpec` type parameter (generics.md's scope note, extended
   narrowly for decorator templates); the `**P` is erased at the C++ level —
   the generated wrapper template (§5) is generic over `R` alone.
2. The decorator's **top-level body** (shape A) may contain *only* the nested
   `def wrapper` and a final `return wrapper`. No other statement — no
   assignment, no `if`, no `print` — is permitted there.
3. The decorator's **top-level body** (shape B) may contain *only* the nested
   `def decorador`, a single `if func is not None: return decorador(func)`
   guard matching the example's exact structure (test the first parameter
   against `None`; return the *inner* decorator applied), and a final
   `return decorador`. Nothing else.
4. The **inner** function (`wrapper` / `decorador`) is a plain, fully
   annotated nested function whose own body is unrestricted — any NatPy
   statement, with one exception: the only permitted use of the `Callable[P,
   R]` parameter is the forwarding call `func(*args, **kwargs)` (and the
   metadata reads of §10). See §6.
5. `@wraps(<the callable parameter>)` must decorate the innermost wrapper
   (`wrapper`), and `wraps` must resolve to `functools.wraps` (mandatory
   import). `wraps` is a compiler-recognized marker here, not a runtime call;
   see §10.
6. The wrapper's parameters must be exactly `(*args: P.args, **kwargs:
   P.kwargs)` and its return annotation exactly `R`.
7. The first parameter of the decorator (`func` / `actual_func`) is annotated
   `Callable[P, R]`; the decorator's return annotation is `Callable[P, R]`.
   Shape B's first parameter additionally carries `| None` and a `= None`
   default, and the extra keyword-only parameters are the decorator's custom
   arguments.

A decorator definition that violates any of the above is a compile-time error
naming the violated rule. An *application* of a decorator whose definition
does not exist in the module (or does not match a shape) is likewise a
compile-time error — v1 never silently ignores an unrecognized decorator.

## 4. `**P` / `R` type parameters

A decorator template is the one construct that declares a `ParamSpec` type
parameter: `def mi_decorador[**P, R](...)`. Both `**P` and `R` are
**compile-time only**:

- `**P` is erased from the emitted C++ entirely. It exists purely so the
  wrapper can spell `*args: P.args` / `**kwargs: P.kwargs`; it is never a C++
  template parameter, never a runtime value.
- `R` becomes the generated wrapper template's only type parameter
  (`template<typename R>`, §5).
- Neither name is usable anywhere else — not as a module variable, not in any
  other function's annotations, not at a call site. A `ParamSpec` type
  parameter on any non-decorator function is a compile-time error (generics.md
  stays "PEP 695 only", with no general parameter-pack support).

Inside a wrapper body, `P` has no runtime meaning: `P.args` and `P.kwargs`
are not types in the ordinary sense but spell the wrapper's variadic
parameters (see §6), and the wrapper's `-> R` return type is the opaque
return-type parameter of the generated wrapper template (§5).

## 5. Lowering overview

For each decorated function the compiler emits:

1. **The hidden implementation function** `<name>__natpy_impl_<k>` carrying the
   original (decorated) body. For a single decorator this is the original body
   verbatim; for a stack of `n` decorators there are `n+1` impl functions, one
   per layer (see §9).
2. **One generated adapter per application layer** — a plain C++ function that
   re-binds a boxed `list` of positional arguments and a `dict[str, V]` of
   keyword arguments back to the impl function's concrete signature. This is
   the *only* new binding machinery the feature needs; it is compiler-
   generated, per application, and reuses NatPy's existing
   `list[object | None]` / `dict[str, object | None]` types and its
   boxing/unboxing primitives. No new runtime storage types.
3. **The public function** under the original name and original signature,
   whose body is replaced by a chain of invocations of the generic wrappers
   (§9). Calls to the public name behave exactly as calls to the undecorated
   function would — the same binding, defaults, keyword-only struct, and
   `__name__` rules.
4. **The wrapper template**, emitted once per decorator *definition* in the
   decorator's module header: a C++ template over the return type only
   (`template<typename R> ...`). Custom arguments are ordinary parameters of
   this template (bound to compile-time constants at each application site),
   *not* C++ non-type template parameters.

Conceptually the emitted C++ for the design's running example is:

```python
# Python (NatPy source)
@trazar(prefijo="PROD")
def restar(a: int, b: int) -> int:
    return a - b
```

```cpp
// C++ (emitted) -- module NatPy::<m>, namespace abbreviated below.
// 1. Hidden impl: the original body, under a synthetic name.
int64_t restar__natpy_impl_0(int64_t a, int64_t b) {
    return (a - b);
}

// 2. Adapter: re-binds the boxed collections to the impl's concrete
//    signature. Generated per application; shape depends on the signature.
int64_t restar__natpy_adapter(const Ref<list<Ref<object>>>& __args,
                              const Ref<dict<Ref<str>, Ref<object>>>& __kwargs) {
    int64_t a = natpy_unbox_check<int64_t>(__args, 0);
    int64_t b = natpy_unbox_check<int64_t>(__args, 1);
    return restar__natpy_impl_0(a, b);
}

// 3. Public function: the decorated body is the wrapper invocation. The
//    concrete params are collected into the wrapper's *args (boxed) and
//    **kwargs (empty) slots by ordinary call-site variadic collection.
int64_t restar(int64_t a, int64_t b) {
    return trazar__natpy_wrapper<int64_t>(
        restar__natpy_adapter,
        natpy_make_ref<str>(StaticStr{"PROD", 4, 4}),
        natpy_make_ref<list<Ref<object>>>(std::initializer_list<Ref<object>>{natpy_box(a), natpy_box(b)}),
        natpy_make_ref<dict<Ref<str>, Ref<object>>>(std::initializer_list<...>{}));
}
```

The wrapper template itself (emitted once, in the decorator's module header):

```cpp
// C++ (emitted) -- from the Shape B definition of `trazar`, module-level.
template <typename R>
R trazar__natpy_wrapper(NatPy::rt::Function<R(const Ref<list<Ref<object>>>&,
                                               const Ref<dict<Ref<str>, Ref<object>>>&)> actual_func,
                        Ref<str> prefijo,
                        const Ref<list<Ref<object>>>& __args,
                        const Ref<dict<Ref<str>, Ref<object>>>& __kwargs) {
    // body of the user's `wrapper`, with the forwarding call lowered to
    // `actual_func(__args, __kwargs)` and metadata reads lowered to hidden
    // parameters -- see §6 and §10.
    ...
    return actual_func(__args, __kwargs);
}
```

The wrapper body is the user's own `wrapper` body, type-checked once against
the §6 typing rules and emitted inside the template. `R` is deduced from the
adapter's `NatPy::rt::Function` value at each call site (a user-defined conversion
C++ does consider for a non-generic parameter).

## 6. Typing the wrapper body

Inside a wrapper body, the compiler establishes a restricted scope:

- The `Callable[P, R]` parameter (`func` / `actual_func`) is *not* a general
  callable value. Its only legal uses are:
  - `func(*args, **kwargs)` — the forwarding call. Its value is `R`. This is
    the **only** call form; `func(x)`, `func(a=1)`, binding `func` to a
    variable, passing it onward, or storing it are compile-time errors.
  - The metadata attribute reads of §10 (`func.__name__`, ...), which type as
    `str` and lower to hidden parameters.
- `args` (`*args: P.args`) is an ordinary `list[object | None]` local — the
  wrapper author may `len`, index, slice, append, remove, reorder, rebuild,
  or ignore it, exactly as any NatPy `list`. `kwargs` (`**kwargs:
  P.kwargs`) is an ordinary `dict[str, object | None]` local with the same
  freedom. This is the existing NatPy variadic surface
  (functions-and-calls.md §8), not a new mechanism: at each *application* the
  compiler collects the decorated function's concrete arguments into these
  collections with ordinary call-site collection and boxing.
- `R` behaves as an opaque type parameter (generics.md §3's deferral): the
  wrapper body may not apply operations to `R`-typed values beyond returning
  them (and comparing against `None`), and a type error inside the wrapper
  body surfaces at each concrete instantiation as a C++ diagnostic — exactly
  like a generic function body today.
- Custom arguments (shape B) are typed by their declared annotations; their
  *values* at each application must be compile-time constants (§7).

The forwarding call `func(*args, **kwargs)` lowers to a plain two-argument
call `func(__args, __kwargs)` through the `actual_func` parameter — the boxed
collections *are* the two arguments of the adapter. NatPy's ordinary
callable-value call path then applies.

## 7. Custom decorator arguments

Only literals and other compile-time constants are supported as decorator
custom arguments:

- `bool`, `int`, `float`, `str` literals;
- `None`;
- `-`/unary-constant combinations of the above;
- any expression the compiler can fold to a constant (e.g. an arithmetic
  constant expression) — no names, no function calls, no list/dict literals,
  no attribute reads.

A non-constant custom argument is a compile-time error: the transform is
statically deterministic per decorated function, and a runtime-computed
argument would require generating code dynamically. The constants are bound as
ordinary arguments at each wrapper invocation (`prefijo="PROD"` above) — they
are **not** C++ non-type template parameters, and they need no special
representation beyond their already-supported literal rendering.

## 8. Signature preservation

A decorator can never change the decorated function's public signature. The
public function keeps the source parameters, defaults, keyword-only struct,
and return type; the compiler validates that the §3 pattern's `Callable[P, R]`
bookkeeping is consistent and then erases it. Consequently:

- Call sites keep full compile-time binding diagnostics (unknown keyword,
  missing required, too many positional, ...) exactly as if the function were
  undecorated (functions-and-calls.md §3).
- `fn.__name__` on a directly-named decorated function still resolves to the
  function's own name at compile time (functions-and-calls.md §9).
- A `-> None` decorated function is supported: the impl and the public
  function lower to `void`, and the wrapper template instantiates with
  `R = void`. The wrapper template's body is emitted void-safe: a canonical
  `x = func(*args, **kwargs); return x;` (or a bare `return func(...)`)
  forward is wrapped in `if constexpr (std::is_void_v<R>)` so the same shared
  template serves both value-returning and `void` instantiations. A result
  stored or used in any other way goes through `natpy_stored_result`, which
  gives None for a `void` call, and is held as `natpy_stored_result_t<R>`;
  returning it is `static_cast<R>(...)`.
- Decorated targets with **defaults, keyword-only parameters, `*args`, and
  `**kwargs` are fully supported**. The generated public body collects the
  caller's arguments into the boxed collections (§6) — positional-or-keyword
  parameters (with C++ defaults already applied) into `args` in declaration
  order, keyword-only parameters that were actually supplied plus the `**kwargs` entries into `kwargs` by name.
  The per-application adapter decodes them back into the impl's concrete
  signature: by index for positionals, by key for keyword-only (re-applying
  the impl's own default when a wrapper dropped the entry), and by leftover
  key for `**kwargs`. When a wrapper mutates the collections into a shape
  that can no longer satisfy the impl's signature, the adapter raises a
  runtime `TypeError` with CPython's own message wording ("missing required
  positional argument: 'x'", "missing required keyword-only argument: 'x'",
  "too many positional arguments", "unexpected keyword argument") — never a
  silent miscompile.
- **Boxed `*args` is a `list[object | None]`, not CPython's tuple.** A
  wrapper that rewrites `args` must use list-safe operations: slice
  reassignment (`args = args[1:]`) is differential-safe, whereas `.pop()` /
  in-place `del` are not and should be avoided in differential fixtures.
  `**kwargs` is an unordered map, so a wrapper must never rely on its
  iteration order; read by explicit key.

## 9. Application and stacking

Decorators apply **bottom-up**, exactly like CPython: for `@a` above `@b`
above `def f`, the value bound to `f` is `a(b(f_orig))`.

For a stack of `n` decorators, NatPy emits `n+1` impl functions (layer 0 is
the original body) and one adapter per layer:

```text
f__natpy_impl_0  -- original body
f__natpy_impl_1  -- body: b's wrapper invoked over b's adapter + b's custom args
f__natpy_impl_2  -- body: a's wrapper invoked over a's adapter + a's custom args
f                -- the public name, = f__natpy_impl_n
```

Layer `i`'s adapter re-binds the boxed collections to `f__natpy_impl_i`'s
concrete signature, and layer `i+1`'s body invokes decorator `i`'s wrapper
with that adapter. A single decorator is the `n == 1` case.

The original body appears exactly once (in `f__natpy_impl_0`); every other
layer is synthesized. The synthetic names are deterministic and derived from
the qualified function name plus the layer index, so they are stable across
rebuilds and across backends.

### 9a. Methods

Method decoration is a v1 **compile-time error** (function-decorators.md §1),
reported at the interface stage — the S6 method path (receiver threading
through the adapter, `@staticmethod`/`@classmethod` receiver stripping, and
method-name metadata) is the next extension after free functions. The design
sketch below is what that extension will follow, not current behavior:

- The hidden impl is a real member (`R C::f__natpy_impl_0(Ta a)`), so the
  original body keeps `this`.
- The adapter is a member too, and re-binds `(this, *args, **kwargs)` to the
  impl's member call.
- The public method's body invokes the wrapper passing a small generated
  `NatPy::rt::Function` adapter closure capturing `this`, so the shared wrapper
  template stays receiver-agnostic.

`@staticmethod` and `@classmethod` decoration has the extra wrinkle that their
receiver stripping would make the wrapper's `*args` differ from CPython's
observable behavior; it is not yet designed.

## 10. `functools.wraps`

`@wraps(<param>)` on the innermost wrapper is mandatory. NatPy has no runtime
function-object type, so `wraps` is a compiler-recognized marker, not a
runtime call (this is a deliberate, documented carve-out of
scope-triage.md's exclusion — the marker enables *compile-time* metadata, not
descriptor/MRO behavior, which remains excluded).

`wraps` must be imported from `functools` (`from functools import wraps`, or `import functools` and
`@functools.wraps`), and
its argument must be the decorator's `Callable[P, R]` parameter. Inside the
wrapper body, the metadata attribute reads are recognized and lowered to
**hidden parameters** of the wrapper template, bound to the decorated
function's own metadata at each application site:

| Attribute | Value bound at each application | Notes |
|---|---|---|
| `func.__name__` | the decorated function's source name | works for methods too (the method's name) |
| `func.__qualname__` | `QualName`-style dotted name | v1: the module-qualified function name |
| `func.__module__` | the decorated function's module dotted name | |
| `func.__doc__` | the decorated function's docstring, or `""` | v1 |
| `func.__wrapped__` | not supported — compile-time error | no runtime function object exists |
| any other `func.<attr>` | compile-time error | see §6 |

Hidden parameters are appended to the wrapper template's signature after the
custom arguments. They are invisible to the wrapper author (the source reads
`func.__name__`), and each application binds the constant metadata of the
decorated function. Because the wrapper template is shared, this is what makes
`[PROD] Ejecutando restar` print `restar`, not `wrapper`, for every decorated
function.

## 11. Interaction with the rest of the language

- **Module scope.** A decorator definition is an ordinary module-level
  `FunctionDef`; it is exported as an AST-free decorator contract, not as a
  runtime callable symbol. The defining module emits the generic wrapper
  template in its header. An importer consumes the contract and calls that
  already-emitted template with the defining module's qualified name.
  Decorated functions are ordinary members of the module interface under their
  public names and signatures — importers see no trace of the decoration.
- **Outline fingerprinting.** The decorator applications (decorator name,
  custom-argument constants, order) are part of the module outline and of
  `FP_out`; the decorator *definitions* are part of the outline too. Adding,
  removing, or editing a decorator or its arguments invalidates the affected
  functions' fingerprints. Stage versions (`OUTLINE_VER`, `RESOLVE_VER`,
  `TYPECK_VER`, `HGEN_VER`, `CPPGEN_VER`) are bumped when the transform
  changes.
- **Refcount elision.** The impl functions and public functions are ordinary
  functions; the generated adapters forward arguments by value/ownership
  under the same S5.5 rules as any other function. The wrapper template's
  boxed collections are ordinary owning `list`/`dict` values.
- **Nested `def`.** A nested `def` (any depth) may *apply* a custom decorator,
  but a *definition* of a custom decorator may only appear at module top
  level.
- **Calls through `Callable`.** Inside a wrapper body, the forwarding call is
  the one exception to "calls through callable values have no binding plan":
  it is recognized syntactically and lowered by the compiler. Outside wrapper
  bodies, call-site `*expr`/`**expr` unpacking remains unsupported
  (binding.h's documented gap).

## 12. Known gaps and future work

- Cross-module decorators are implemented through an AST-free decorator
  contract in `ResolvedInterface` and `.ntpi`. The contract carries the
  defining module/origin, custom-argument names and scalar defaults, factory
  shape, and metadata reads. The wrapper body is intentionally not serialized:
  it remains in the defining module's generated generic header.
- **Method decoration** (free functions only in v1) — the §9a receiver-
  threading design, plus `@staticmethod` / `@classmethod` receiver stripping,
  and `ClassName.method` `__qualname__` spelling.
- Decoration of generators / generic functions / `__init__` / `__del__` /
  abstract methods.
- Richer `wraps` metadata (`__wrapped__`, annotations) and arbitrary function
  attributes.
- Non-literal custom arguments (requires runtime computation of the
  arguments; currently a hard error by design).

## Open design questions

- **Wrapper-body type errors.** Deferred to C++ instantiation (generics-style)
  in v1: the shared wrapper template is checked once against the opaque `R`,
  and a concrete mis-use only surfaces as a C++ diagnostic at a specific
  instantiation. One is told by NatPy: a wrapper with a `return` without a value
  (`DecoratorSchema::bare_return`) cannot decorate a function that returns one, and
  the error is at the application. Whether a diagnostic pass over the wrapper body
  for other mistakes is worth adding is open.
- **`__qualname__` spelling.** v1 binds the free function's own name; CPython's
  spelling for a method is `ClassName.method`. Methods are out of scope in v1,
  so the spelling is settled by the method extension.

## See also

- [functions-and-calls.md](functions-and-calls.md) — signatures, call-site
  binding (§3), variadic parameters (§8), `fn.__name__` (§9).
- [generics.md](../01-type-system/generics.md) — PEP 695 generics and the
  body-check deferral the wrapper template reuses; §1's scope note on
  old-style `TypeVar`/`ParamSpec` stays in force — decorator templates use
  PEP 695 `[**P, R]` syntax, with `ParamSpec` accepted only in this one
  construct (§4 here).
- [control-flow.md](control-flow.md) — nested `def` and closure capture rules
  (the wrapper is a nested def; its body obeys the same restrictions).
- [../05-stdlib/scope-triage.md](../05-stdlib/scope-triage.md) — the `wraps`
  exclusion, carved out by §10 here.
- [../04-compiler-internals/pipeline.md](../04-compiler-internals/pipeline.md)
  — the outline/interface/fingerprint stages this feature feeds.
- [../99-codegen-reference/mapping-tables.md](../99-codegen-reference/mapping-tables.md)
  — consolidated transform tables.
