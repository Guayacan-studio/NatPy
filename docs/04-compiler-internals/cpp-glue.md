# C++-glue compiler primitives

This document specifies six compiler-recognized, dunder-spelled primitives
that let NatPy-Python code reach hand-written C++ when ordinary lowering is
not enough. They are a narrow escape hatch for include wiring, raw storage
access, and function-signature modifiers at the stdlib/runtime boundary. It
also specifies the two branch-prediction hints, `likely()` and `unlikely()`,
which come from the same module but are ordinary-looking functions that any
program may use.

## Mandatory import

All six primitives below, plus `value_type` (documented in
[value-vs-reference.md](../01-type-system/value-vs-reference.md)) and the
`likely`/`unlikely` branch hints, are real exports of the `natpy` module
(`runtime/python/natpy/__init__.py`, the CPython-oracle compatibility shim) --
and **only** those nine names. They are
not ambient/builtin-like: using any of `__cpp_include__`,
`__emit_cpp__`, `__inline__`, `__noexcept__`, `__opaque_body__` or `__instantiate__` in a file
without a preceding

```python
from natpy import __cpp_include__, __emit_cpp__, __inline__, __noexcept__, __opaque_body__, __instantiate__
```

(import only the subset a given file actually uses) is a NatPy compile-time
error, exactly like referencing any other undefined cross-module symbol.
This is what makes `mypy`/IDEs resolve these names instead of flagging every
use as undefined.

- `natpy` is on the `dataclasses`/`types`/`copy`-style whitelist in
  `src/frontend/outline.cpp`'s `is_recognized_external_module` -- the
  import itself carries no NatPy semantics (no graph edge, no
  translation unit); `from natpy import <name>` is the *only* thing that
  puts `<name>` in scope as one of these primitives. Importing any other
  name from `natpy` (there is nothing else to import) is itself a compile
  error.
- The decorators follow their import like every compiler-recognized decorator
  ([function-decorators.md §2](../03-semantics/function-decorators.md)): `from natpy import __inline__ as inl`
  and `import natpy` + `@natpy.__inline__` work. The branch hints are ordinary call sites resolved through the
  import too (`from natpy import unlikely as cold`).
- The `__emit_cpp__` and module-level `__cpp_include__` *calls* are matched by their literal spelling: import
  them under their real names; `natpy.__emit_cpp__(...)` is not recognized.
- Enforced where each primitive is recognized:
  `src/frontend/canonical_markers.cpp` (decorators),
  `src/frontend/outline.cpp`'s `validate_natpy_glue_imports` (class-body
  `__emit_cpp__`, right after outline extraction) and `src/sema/checker.cpp`'s `BodyChecker` (method-body
  `__emit_cpp__`, both the statement and `[T]` expression forms below).
  Both read the same `ModuleOutline::natpy_symbol_imports` map, populated by
  `extract_import_from` when it sees `from natpy import ...` (a side-channel
  purely for this enforcement -- it is *not* a real `ImportDecl`/import-graph
  edge).

## Primitives

### `@__cpp_include__("header.h"[, undef_capture={"SYMBOL": type, ...}][, cpp_only=True])`

Class decorator, or a bare statement at module top level. Adds a `#include`
to the generated header for the module. If the string is written as
`"<...>"`, the output is an angle-bracket include; otherwise it is a quoted
include.

- One include is emitted per unique string value.
- Duplicate includes in the same module are deduplicated.
- A class may stack several `@__cpp_include__(...)` decorators, one per
  header.
- A module-level `__cpp_include__("header.h", ...)` statement takes the same
  arguments and needs no class to hang on; its headers (and its
  `undef_capture` symbols) come before every class's. Like the decorator, it
  needs `from natpy import __cpp_include__`.
- The arguments must be literals of the shapes described here: a computed
  header name, another keyword or an `undef_capture` entry of another type is
  an outline-stage error, in the decorator and in the statement.
- This is typically used for RT storage headers such as
  `<natpy_rt/collections.h>`.

Example:

```python
@__cpp_include__("<natpy_rt/collections.h>")
class list[T](Sequence[T], Container[T]):
    ...

__cpp_include__("<natpy_rt/random.h>", cpp_only=False)  # a module's own glue header

def random() -> float:
    ...
```

#### `cpp_only` -- keeping a header out of the module's public `.h`

`cpp_only` is an optional keyword argument, `bool`, defaulting to `True`.
When `True`, the header is `#include`d only in the module's generated
`.cpp` (emit_source.cpp), never in its `.h` (emit_header.cpp skips it
there entirely) -- so a heavy or leaky external header never gets forced
onto everything that transitively imports this module. Set it to `False`
only when a symbol from that header genuinely renders into the generated
`.h`: a class-body raw field or base, or -- the easy one to miss -- any
symbol named inside a **generic** class's or function's body, since a
template's definition must live in the header (generics.md §4).

An `undef_capture` bracket is *not* a reason to set `cpp_only=False`. The
`#pragma push_macro` / `#undef` / `pop_macro` bracket is emitted into the
`.h` for every capturing spec regardless of this flag, because all three
directives are well-defined on a macro that is not currently defined, and
what the bracket protects is this header's own declarations against a
macro some *earlier* header in the translation unit made live. This is
what lets `os`, `io`, and `signal` declare module-level constants named
`O_RDONLY` / `SEEK_SET` / `SIGINT` in their headers while `<fcntl.h>`,
`<cstdio>`, and `<csignal>` stay confined to their own `.cpp`.

A capture accessor is always a *function*, never a constant: `errno`
expands to a per-call expression, so `natpy_captured_errno()` must
re-evaluate the live macro on every call. Only where that function is
*defined* varies -- in the `.h` for a `cpp_only=False` spec, in the `.cpp`
for a `cpp_only=True` one, in both cases while the macro is still live.

It is the declaring class's author's responsibility to never name a
symbol from a `cpp_only` header anywhere that renders into the header
itself: a base class, a field/property type, a parameter/return type, or
a generic function body (templates are emitted inline in the header).
Doing so anyway is a backend (S7) compile error in the generated code --
the header simply won't have the `#include` a header-visible declaration
silently assumed was there -- not something S2-S5 can catch, since the
checker never inspects raw `__emit_cpp__` text. Confine `cpp_only`-backed
symbols to method bodies (`__emit_cpp__`/`__emit_cpp__[T]`) and to
class-body raw `__emit_cpp__` field/constructor payloads whose types are
otherwise ordinary NatPy types.

A `cpp_only` spec's own `undef_capture` entries (if any) are handled
entirely within the `.cpp`: the accessor function and the permanent
`#undef` both happen there, right after the header's own `#include`, since
emit_header.cpp never sees a `cpp_only` header at all.

Example -- `std::labs` needed only inside one method body, never in a
field/parameter type:

```python
@__cpp_include__("<cstdlib>", cpp_only=True)
class AbsBox:
    __emit_cpp__("protected: int64_t _value;\n\npublic: explicit AbsBox(int64_t v) : _value(v) {}")

    def abs_value(self) -> int:
        return __emit_cpp__[int]("std::labs(this->_value)")
```

#### `undef_capture` -- rescuing an identifier from a leaking macro

Some standard headers define **object-like macros** whose names collide
with ordinary identifiers -- `<cerrno>`'s `errno` is the canonical case
(it rewrites *any* field/parameter/local anywhere it's still visible,
literally spelled `errno`, into something like `(*__errno_location())`
before the C++ compiler ever sees it). `builtins.py`'s `OSError.errno`
field is exactly such a collision.

`undef_capture` is an optional keyword argument: a dict literal mapping
each macro name (as it's spelled in the header) to either `int`, `float`,
or `bool` (capture its current value through a tiny accessor), or `None`
(no accessor -- for a symbol whose only purpose is to be `#undef`'d,
never read).

Every symbol captured by any class in a module is genuinely undefined
for the rest of that module -- not just skipped, and not just for the
one declaring class -- so any later declaration in that module (an
`extern` variable, a field, a parameter) can freely reuse the bare name.
This is the point of the feature: a field literally named `errno` is only
safe once `<cerrno>`'s macro is `#undef`'d for the rest of the module, so
leaving the macro live and only adding an accessor would not protect that
declaration at all.

Codegen (emit_header.cpp) collects every capture across every class in
the module and applies it in two places, each scoped correctly for its
own file:

**In the module's header**, right after the namespace opens, every
accessor is emitted first (while every macro is still live), the
namespace is closed, then every captured symbol is wrapped in one shared,
*reversible* bracket around the rest of the header's own namespace-scoped
declarations:

```cpp
namespace NatPy { namespace io {

// synthetic captures
inline int64_t natpy_captured_SYMBOL() { return static_cast<int64_t>(SYMBOL); }
// ... one per captured symbol ...

}}  // namespace NatPy::io

// protection begin
#pragma push_macro("SYMBOL")
// ... one push per captured symbol ...

#undef SYMBOL
// ... one undef per captured symbol ...

namespace NatPy { namespace io {

// the rest of this header's declarations (classes, extern variables,
// function signatures, ...) -- SYMBOL is safely reusable as a bare
// identifier here

}}  // namespace NatPy::io

// protection end - restore macros
#pragma pop_macro("SYMBOL")
// ... one pop per captured symbol, in reverse push order ...
```

The bracket is scoped to just this header, and is fully reversible via
`pop_macro`, because a header -- unlike a `.cpp` -- can be `#include`d
from many different contexts (any other module that imports this one):
it must leave the preprocessor state exactly as it found it once its own
declarations are done, so whatever `#include`s it next sees every macro
back to normal.

**In the module's own generated `.cpp`**, which `#include`s this header
first (so its own accessor-capture-restore cycle has already run),
`undef_capture`'s symbols are `#undef`'d again -- this time permanently,
with no `push_macro`/`pop_macro` at all -- right after this `.cpp`'s own
standard-library includes and right before its own namespace-scoped body:

```cpp
#include "__init__.h"

#include <cmath>
// ... other standard includes ...

// ensure the protection of preprocessor macros
#undef SYMBOL
// ... one per captured symbol ...

namespace NatPy { namespace io {

// this module's own function/variable definitions -- SYMBOL is safely
// reusable as a bare identifier here too, e.g. an out-of-line
// module-level constant definition literally named SYMBOL

}}
```

No `push_macro`/`pop_macro` is needed here: nothing else ever `#include`s
a `.cpp` file, so there is no caller state to restore once this
translation unit ends. The split -- reversible in the `.h`, unscoped in
the `.cpp` -- is required because a module's generated `.cpp`
unconditionally `#include`s several standard headers *before* its own body,
and a standard header may reference a captured identifier internally (MSVC's
use the bare `errno`): the header must restore its own capture before it
closes, and the `.cpp` must re-`#undef` only after all of its own standard
includes are done, so they still see the real macro.

**This is deliberately a live accessor *function*, never a frozen
constant.** A naive `const int64_t X = SYMBOL;` evaluates the macro
exactly once, at that variable's static-initialization time -- correct
for a genuine compile-time constant (`SEEK_SET`), but silently wrong for
a *stateful* macro like `errno`, which changes after every libc call: it
would freeze whatever value happened to be there at program startup,
forever. An accessor function's body still re-evaluates the macro's real
expansion on every call, so it is correct for both cases uniformly -- a
true constant just gets trivially folded by the compiler, at no real
cost -- and it stays correct even after the `#undef`, since only the
macro *name* is gone at that point, not what it expanded to (the
accessor's body was already compiled against the live expansion).

The generated accessor (`natpy_captured_SYMBOL`) lives in the requesting
module's own namespace -- reach it from that module's own `.py` source
via `__emit_cpp__[int]("natpy_captured_SYMBOL()")` (or `float`/`bool` to
match the requested type). Two real, motivating uses in `io.py`:
`errno` (from `<cerrno>`, the number `OSError(errno, ...)` is built from) and `SEEK_SET`/`SEEK_CUR`/`SEEK_END` (from
`<cstdio>`, exposed as real `io.SEEK_SET`/`SEEK_CUR`/`SEEK_END` module
constants; `<cstdio>` is already ambient in every generated TU via
`natpy_rt`'s own headers).

**Known limitation:** there is no way to express "capture this symbol
only if the platform actually defines it" -- referencing an absent macro
in the generated accessor body is a hard compile error, not a graceful
fallback. A macro that isn't guaranteed to exist everywhere (`io.py`'s
own `EISDIR`/`ENOTDIR`, POSIX-only, absent from MSVC's UCRT) still needs
a hand-written `__emit_cpp__` accessor with its own `#ifdef` guard instead
(see `io.py`'s `_c_errno_eisdir`/`_c_errno_enotdir` for the pattern).

Status: implemented in `src/frontend/outline.cpp` (decorator parsing,
`CppIncludeSpec`/`CppIncludeCapture`) and `src/codegen/emit_header.cpp`
(include + accessor/undef emission).

### `__emit_cpp__("raw C++ text")` / `__emit_cpp__[T]("raw C++ expr")`

`__emit_cpp__` has two call shapes, both spliced into the generated C++
output verbatim, trusting the source completely (no validation of the raw
text beyond "it's a string literal" -- if it doesn't compile as the C++ this
call shape expects, the backend compile step (S7) fails, same as any other
hand-written C++ mistake).

Both shapes take exactly one positional argument (a string literal), and
optionally the values the C++ reads and two promises about it, by keyword
([below](#arguments-and-options)); the
call must be a bare `Name` (`__emit_cpp__`, not an attribute or shadowed
symbol) matching the real, imported primitive (see "Mandatory import"
above).

**Parameters as the glue sees them.** Raw text names a function's parameters
by their C++ spelling, which the type alone decides: a fixed tuple or a
`@value_type` parameter is always a `const T&`
([value-vs-reference.md §4a](../01-type-system/value-vs-reference.md)), so glue
may read it but not modify or move from it (`std::move` of a `const T&`
copies); glue that needs a mutable one copies it into a local first. The
shadow copy NatPy gives a parameter the Python body writes is invisible to raw
text, which reads the parameter itself.

**Shared libraries.** A module header marks every declaration whose definition its `.cpp` holds with its library's
`NATPY_API_<lib>` macro ([shared-libraries.md §3a](shared-libraries.md)), so another image can call it. Raw C++ placed
in a header follows the same rule: a non-inline function or static data member it declares there and defines in the
`.cpp` carries `NATPY_API_<lib>` (`NATPY_API_natpy_stdlib` in the stdlib), and a mutable static it defines in the
header -- one object per image -- goes through `natpy_process_static` instead (`natpy_rt/process.h`). No stdlib
header text needs either today: everything it declares there is inline, and its only function-local statics are
constants.

#### Statement form -- `__emit_cpp__("raw C++ text")`

The original, unsubscripted form. A bare expression statement: `text` is
spliced in verbatim as one or more C++ *statements*, in place of normal
statement codegen. Its NatPy-visible value is `None` -- it produces no
expression this static-checker or `mypy` can see a value flow out of. This
is still the right shape for raw storage/constructors and for any raw C++
that doesn't produce a single value (an `#if`/`#endif` block, several
statements in a row, a `this->x = v;` mutation, ...).

Example:

```python
def append(self, item: T) -> None:
    __emit_cpp__("this->_storage.push_back(item);")
```

Class-body form is also recognized. It is used for raw fields and raw
constructors in stdlib classes.

```python
class list[T](Sequence[T], Container[T]):
    __emit_cpp__("protected: ListStorage<T> _storage;")
    __emit_cpp__("public: explicit list(std::initializer_list<T> init) : _storage(init) {}")
```

#### Generic expression form -- `__emit_cpp__[T]("raw C++ expr")`

The **preferred** shape for producing a real NatPy-visible value: an
explicit type argument `T` is applied at the call site (`__emit_cpp__[T]`),
and `cpp` is spliced in as a single C++ *expression* (wrapped in parens),
typed as `T` at that position -- usable directly in a `return`, an
assignment, or as any other sub-expression:

```python
def get(self) -> int:
    return __emit_cpp__[int]("this->_value")

def sin(x: float) -> float:
    return __emit_cpp__[float]("std::sin(x)")
```

NatPy trusts the explicit `T` completely -- exactly the same spirit as
`typing.cast(T, x)`: there is no way for the checker to verify the raw C++
expression's real type, so a mismatched `T` is caught only when the backend
C++ compiler (S7) rejects the generated code, or (worse) silently miscompiles
if the mismatch happens to still be a valid conversion. Get `T` right.

This shape exists specifically to fix a static-analysis gap the statement
form has: `__emit_cpp__("return some_cpp_expr;")` hides a `return` inside an
opaque string, so this checker's (and `mypy`'s, and any IDE's) control-flow/
return-completeness analysis can't see that a `return` happened there --
every function ending in a bare `__emit_cpp__(...)` statement call has to be
treated as "might not return", the checker's own most permissive fallback.
`return __emit_cpp__[T](...)` is an ordinary, visible `return` statement
whose value happens to come from raw C++ -- flow analysis needs no special
case for it at all.

**Design note on why this isn't a general call-site-generics feature.**
NatPy does not have a general `f[T](...)` explicit-type-argument-application
mechanism for arbitrary user-defined generic functions (only generic
*definitions*, `def choice[T](seq: Sequence[T]) -> T`, plus the unrelated
`Box[int](5)` directly-subscripted-constructor-call shape for a generic
*class*). Rather than build that general feature for this one primitive,
`__emit_cpp__[T](...)` is special-cased directly in the checker's call-typing
logic (`type_of_call`'s `Subscript`-callee branch in `src/sema/checker.cpp`),
the same bespoke-bare-name-intrinsic treatment `typing.cast`/`cython.cast`
already get there. This keeps the change small and contained to the one
primitive that needs it; a real general call-site-generics feature (if NatPy
ever wants `choice[int](seq)` to work) is a separate, larger design exercise
this document does not attempt.

#### Arguments and options

```python
__emit_cpp__(
    "foo_set_name(reinterpret_cast<Foo*>(foo), reinterpret_cast<const char*>(name));",
    foo=self._foo,
    name=encode_c_string(name),
    stores=False,
    nothrow=True,
)
```

Every keyword but `stores` and `nothrow` is a value, of any expression, that the text reads under that name. Prefer
this over text that names the function's locals: the compiler then sees what the C++ uses, not a word in a string.

- **Order.** Arguments are evaluated once, as written, before the text runs. They are read-only.
- **What the text reads.** A number is its C++ type (`int` is `int64_t`). An object is a `const Ref<T>&`
  (`NullableRef<T>` when it may be `None`); `self` may be passed too. A `@value_type` or a tuple is a `const T&`.
- **Buffers.** A `bytes`, `bytearray`, `list[T]` or `array` argument is the pointer to its first element: `const uint8_t*`,
  `uint8_t*`, the element type's `T*` and `void*` (an `array`'s element depends on its typecode). It is unspecified for
  an empty one. It is no C string unless the bytes end in a NUL. A `list[bool]`, and one that may be `None`, are errors.
- **Lifetime.** What an argument holds, a temporary included, stays alive until the text has run, even if the text
  replaces the field it was read from. A buffer's address is good only for that long, and only while nothing resizes the
  buffer: C++ that keeps the pointer needs an owner of its own.
- **Names.** The text of a call with arguments names no other local variable of the function: that is an error, which
  a C++ local spelled the same also gets. A member (`p.x`, `Foo::x`), a comment and a string literal are not looked at. A
  C++ keyword or reserved macro is no argument name.

| Option | Default | Meaning |
|---|---|---|
| `stores` | `True` | `False` promises that the C++ assigns no field, module variable or container element that holds an object, releases no object of the program, runs no code that does (a callback included), and takes or releases no lock. The compiler then keeps borrowing fields across it ([store-effects.md](store-effects.md)). Writing numbers into a buffer is no store. |
| `nothrow` | `False` | `True` promises that no exception leaves the C++, so the function around it may be `noexcept` ([noexcept-inference.md](noexcept-inference.md)). Text that visibly throws is an error. |

Both take a literal `True` or `False`, also in a call without arguments, whose text names locals as before. They are trusted:
a wrong `stores=False` lets the program use a released object, and a wrong `nothrow=True` ends it (`std::terminate`).

The statement form becomes a C++ block with a local per argument, the expression form a lambda called where it is written,
which returns `T`. In both, an argument that is the variable of its own name (`n=n`) needs no copy. A `return` in the
text of a statement leaves the function as it does without arguments. A class body's `__emit_cpp__` takes neither, and a
parameter's default value cannot pass arguments.

#### Common rules (both forms)

- class-body `__emit_cpp__` is captured during outline extraction
  (`ClassDecl::emit_cpp`); only the statement form is meaningful there (a
  class body is a declaration list, not a sequence of `return`-producing
  statements)
- method-body `__emit_cpp__` becomes typed IR and is spliced during source
  emission -- `TypedNodeKind::EmitCpp` (statement form) or
  `TypedNodeKind::EmitCppExpr` (generic expression form)
- multiple calls are allowed and are emitted in source order
- CPython treats every call shape as a no-op in the compatibility shim
  (`runtime/python/natpy/__init__.py`) -- see that file's own docstring for
  why `__emit_cpp__` is a small `Generic`-based callable object rather than
  a plain function with PEP 696 `def __emit_cpp__[T = None](cpp: str) -> T:`
  syntax (short version: that syntax type-checks fine but a plain function
  object is not subscriptable at runtime under real CPython, which would
  crash the differential-testing oracle the moment a fixture used
  `__emit_cpp__[int](...)`)

Class-body payloads are placed immediately after the generated `public:`
label, before NatPy-declared members.

### `@__inline__`

No-argument function/method decorator. The definition is emitted in the module's
**header**, as a C++ `inline` definition, instead of in its `.cpp`: a caller in
another module -- or in another library bundle, which compiles against the
bundle's header -- gets the body and can inline it. Without it a non-generic
member is defined in its module's `.cpp` and every other module calls it out of
line, which costs a call. A `@value_type` accessor over a column address, called
in a loop from another module at `-Os`, measured about 4.4 ns per call out of
line against about 1.1 ns inlined (LLVM-mingw; the same loop written in C++ is
about 1.1 ns), and about 5.6 ns against about 3.4-4.5 ns with MSVC and no LTO.

```python
@__inline__
def normalize_index(index: int, size: int) -> int:
    ...

@value_type
@dataclass(frozen=True)
class Column:
    base: int
    count: int

    @__inline__
    def at(self, i: int) -> int:
        return __emit_cpp__[int]("reinterpret_cast<const int64_t*>(this->base)[i]")
```

What is emitted. The declaration stays where it was -- a free function's among
the module's function declarations, a member's in the class body -- spelled
`inline`, without the `NATPY_API_<lib>` export macro (an inline function is
compiled into every image that calls it, [shared-libraries.md
§3a](shared-libraries.md)). The definition follows every declaration of the
header, just before the namespace closes: `inline R f(...) { ... }` for a free
function and `inline R C::m(...) { ... }` for a member of a non-generic class,
so a body sees every class, function and module variable of its module however
late it is declared, and an imported class it uses keeps its module's header
included whole (`header_deps.cpp`: the header audit treats an `@__inline__` body
like a generic one, [pipeline.md](pipeline.md)). The module's `.cpp` emits no
definition for it. It applies to free functions, methods, `@property` getters
and setters, `@staticmethod`/`@classmethod`, dunders and a reference class's
`__init__`, of `@value_type` and ordinary classes alike; `__emit_cpp__` bodies
included. A hoisted mutable parameter default used in such a body keeps one
object per process, not one per image
([shared-libraries.md](shared-libraries.md), I2). On a
generic class or function the decorator changes nothing: those are header-only
already.

An overloaded function -- an explicit `@overload` set or one with union-typed
parameters ([unions.md](../01-type-system/unions.md)) -- is one C++ definition per
signature, and `@__inline__` on its implementation makes every one of them
`inline` in the header (`inline float sqrt(float x)`, `inline double
sqrt__natpy_overload_1(double x)` and `inline double sqrt(double x)` for
`math.sqrt`'s `cython.float`, `cython.double` and `float` overloads); the
decorator goes on the implementation, not on a stub, and covers an overload
with a body of its own too ([functions-and-calls.md
§11a](../03-semantics/functions-and-calls.md)).

What is rejected, each a compile error rather than a build that fails to link:

- a function the `.cpp` must own: an `@lru_cache` function, a generator, a
  function wrapped by a user decorator, an abstract method, an enum member, and a
  `@value_type`'s `__init__` and `__del__`, which are its C++ constructor and
  destructor; and `@__inline__` on an `@overload` stub, even one with a body of its own (the
  implementation's makes every overload inline);
- an `__emit_cpp__` body in a module where the module or any of its classes
  declares a `__cpp_include__` left `cpp_only` (the default). Any such include
  blocks `@__inline__` glue in that module, because those headers reach the
  `.cpp` and not the header the body is compiled into, and the compiler cannot
  tell which headers the glue needs; the error names them all. Pass
  `cpp_only=False` for the includes the glue needs, or drop `@__inline__`. A
  generic class's own methods are not checked: they are header-only already.

A parameter typed `X | None` or `Optional[X]` is a nullable parameter, not a
union, and is allowed; only a union of two or more non-`None` types is rejected.

A body that is compiled into every includer must be valid wherever it lands:
raw `__emit_cpp__` text is trusted verbatim and may use only what the header
includes (the runtime prelude, the module's imports and its `cpp_only=False`
includes). Editing the body of an `@__inline__` member changes the header, so
every module that includes it, in the same build or through a bundle,
recompiles.

A bundle's consumer compiles the body from the bundle's header, so the body is
part of the bundle's ABI the way a generic body is
([library-bundles.md](library-bundles.md)): a consumer built against an older
bundle keeps the old body until it is rebuilt.

A `raise` in an inline body works like anywhere else: it lowers to a call of
the runtime's out-of-line raise helper (`natpy_raise_new`), so
the cold path costs the caller one call instruction behind a branch. Guard it
with `unlikely()` (below) so the compiler lays the hot path out straight. The
stdlib's `math` wrappers are written this way -- the guard is the `float`
overload's, CPython's; the native overloads have bodies of their own that are
the bare `<cmath>` call, `noexcept` ([functions-and-calls.md
§11a](../03-semantics/functions-and-calls.md)). A message that has to be built
(CPython 3.14's "expected a nonnegative input, got -2.0" carries the argument)
goes to an ordinary out-of-line `-> NoReturn` function, so the inlined cold
path is still one call:

```python
@overload
@__noexcept__
def sqrt(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::sqrt(x)")
@overload
@__noexcept__
def sqrt(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::sqrt(x)")
@overload
def sqrt(x: float) -> float: ...
@__inline__
def sqrt(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    if unlikely(x < 0):
        _domain_error(_EXPECT_NONNEGATIVE, x)   # -> NoReturn, raises ValueError(... + repr(x))
    return __emit_cpp__[float]("std::sqrt(x)")
```

```cpp
// math/__init__.h
inline double sqrt(double x) {
    if (x < INT64_C(0)) [[unlikely]] {
        NatPy::math::_domain_error(_EXPECT_NONNEGATIVE, x);
    }
    return (std::sqrt(x));
}
inline double sqrt__natpy_overload_1(double x) noexcept {
    return (std::sqrt(x));
}
```

A caller's loop then holds the bare instruction (`fsqrt` on arm64) behind one
compare -- or behind none at all for a `cython.double`/`cython.float` argument --
with no LTO and whatever flavor the stdlib bundle was built with.

### `likely(cond)` / `unlikely(cond)`

Branch-prediction hints, imported like the primitives (`from natpy import
likely, unlikely`). Under CPython each returns its argument, so a program that
uses them still runs there unchanged. The argument is exactly one positional
`bool` (or `cython.bint`); anything else -- an `int`, a container, a missing,
extra or keyword argument -- is a compile error, because a truthiness
conversion would make the hint differ from the identity CPython runs.

When the call is the whole test of an `if` or `elif`, the branch gets the
standard C++20 attribute, which GCC, Clang and MSVC all honor:

```python
if unlikely(x < 0):
    raise ValueError("negative input")
```

```cpp
if (x < INT64_C(0)) [[unlikely]] {
    ...
}
```

Anywhere else (a `while` test, an operand of `and`/`or`, an assignment) it is an
expression and lowers like `cython.likely`/`cython.unlikely`
([primitives.md §4.1](../01-type-system/primitives.md)):
`static_cast<bool>(NATPY_BUILTIN_EXPECT(cond, 0))`, a `__builtin_expect` hint
that MSVC drops. The two spellings share one lowering, the `if` attribute
included. A hinted test narrows exactly as its condition does, so `if
unlikely(node is None): return` leaves `node` non-`None` after it. The checker
records the call as a native call of its single child (`cython_native_call`),
so noexcept inference and the store-effect pass see through it.

The hint changes code layout, never behavior: mark a branch only when it is
genuinely rare (a domain error, a cache miss), since a wrong hint moves the hot
path out of line.

### `@__noexcept__`

Function/method decorator. `@__noexcept__` (or `@__noexcept__(True)`) adds
`noexcept` to both the header declaration and the out-of-line definition;
`@__noexcept__(False)` forbids it, overriding noexcept inference and lifting a
property getter's noexcept-by-default contract
([noexcept-inference.md](noexcept-inference.md) §4). Any other argument is an
error.

```python
@__inline__
@__noexcept__
def __len__(self) -> int:
    return __emit_cpp__[int]("this->_storage.size()")
```

The compiler trusts it only for `__emit_cpp__` glue, which it cannot see into:
everything else the body evaluates must be provably nothrow by the rules of
[noexcept-inference.md §6](noexcept-inference.md), or the function is a
compile error (`'f' is declared @__noexcept__ but may raise (subscript at line
12)`), checked even under `-fno-noexcept-inference`. Codegen also checks the
emitted body, glue included, for a `throw` outside a `try` (noexcept-inference.md
§8). An exception that still reaches the boundary from inside glue terminates
the process.

Every signature the function gets carries it -- the header declaration and the
definition, an `@lru_cache` function's hidden `__natpy_lru_impl`, a decorated
function's public wrapper, a value type's `__init__` constructor, an abstract
method's pure virtual -- as does every synthesized override of its slot (a
generator adapter, a widening forwarder, a variance view). C++ requires an
override of a `noexcept` virtual to be `noexcept` too, so an override of a
`@__noexcept__` method is emitted `noexcept`: one with a body must be provably
nothrow (S5.7 rejects it otherwise), an abstract one must say `@__noexcept__`
itself, none may say `@__noexcept__(False)`, and a `@dataclass` cannot
synthesize `__eq__`/`__hash__`/`__repr__` over one (validate.cpp
`check_noexcept_overrides`, noexcept-inference.md §4).

Noexcept inference ([noexcept-inference.md](noexcept-inference.md)) cannot see
into an `__emit_cpp__` body, so a glue function counts as "may throw" unless it
says `@__noexcept__` -- which is what lets a caller of `list.append` or
`str.__len__` be marked. The audit rule for adding it to the stdlib: the C++
may fail only by running out of memory (fatal anyway); it calls no user code
(no element `==`/hash, no `__del__` outside the runtime's own unraisable
wrapper); it raises no NatPy exception and calls no checked accessor
(`.at()`, `.value()`, `unwrap()`); and it sits on a final class or is a free
function, so no override has to follow it.

### `@__opaque_body__`

No-argument function/method decorator. Leaves a generic body unchecked
against its own type parameters: every member, operator and comparison on a
`T` is accepted here and judged by the C++ compiler at each instantiation,
which is how every generic body used to be checked
([generics.md §3](../01-type-system/generics.md)).

```python
@__opaque_body__
def in_byte_range[T](value: T) -> bool:
    return value >= 0 and value <= 255   # "a T comparable with an int literal"
```

A last resort. A constraint that *can* be stated should be: a nominal bound,
a constraint set, or a structural `Protocol` bound
([generics.md §3](../01-type-system/generics.md)) -- `builtins.min`/`max` use
the last of those and `array[T]` a constraint set, so no stdlib module needs
this today. Every use is a place the type system is too weak, not a place
checking is unwanted, so a new one needs the same justification a new
`__emit_cpp__` does. Exercised by `tests/cases/opaque_generic_body.py`.

### `@__instantiate__("args", ...)`

Class decorator for a generic class. Each string is one raw C++
template-argument list, fully qualified as in `__emit_cpp__`, trusted
verbatim. The module's `.cpp` explicitly instantiates the class with each
list (`template class NATPY_API_<lib> NS::C<args>;`) and its header declares
the same instantiations `extern template`, after everything else in it, so a
translation unit that includes the header emits no out-of-line copy of them
(an optimized build may still inline a member, which is defined in the class
body). A shared library exports them with the rest of its surface
([shared-libraries.md §3a](shared-libraries.md)). Where the export attribute
goes differs per toolchain: MSVC rejects `dllexport` on an `extern template`
(C4910) and takes it on the definition, MinGW ignores it on a definition that
follows a plain `extern template` and takes it on the declaration, and ELF and
Mach-O keep default visibility on both; the emitted `NATPY_EXTERN_API` and
`NATPY_INSTANTIATE_API` macros encode that. On Windows, exporting a class
template specialization also exports its base specializations.

```python
@final
@__instantiate__("NatPy::rt::Ref<NatPy::builtins::str>", "int64_t", "double")
class list[T](_MutableSequence[T]):
    ...
```

An explicit instantiation compiles every member, so each one must be valid
C++ for each listed argument list; an `__emit_cpp__` member that only makes
sense for some element types is a constrained member template instead
(`template <typename U = T> requires ...`, for instance for handle elements only). A `requires` clause on a plain member is not enough, because
Clang still compiles every member of a `dllexport` explicit instantiation
declaration on MinGW. A raw field needs a
default member initializer, since the class's synthesized storage constructor
does not know about it. On ELF and Mach-O, base class specializations are not
instantiated by it: list them too when their own code dominates. The decorator is for instantiations most
programs use -- the stdlib's `list`/`_list_iterator` of `str`, `int` and
`float`, their abstract bases (`_MutableSequence` down to `_Iterable`) and
`_Generator` of the same three, which were compiled into most translation
units of every program --
and anything else stays per translation unit, the default for templates.
A non-generic class or an argument that is not a non-empty string literal is
an outline error.

## Current design

The supported pattern is:

- inherit only ordinary NatPy-resolvable bases such as `Sequence[T]` and
  `Container[T]`
- declare raw storage and raw constructors with class-body `__emit_cpp__`
- keep method logic in ordinary Python, using method-body `__emit_cpp__` only
  for small storage-touching operations

A class cannot inherit from an opaque C++ base with no NatPy `ClassDecl`.

The destructor of hand-written storage must not call compiled Python: on `--no-gc` it may run later than the last use,
inside another allocation or on another thread ([memory-model.md §4b](../01-type-system/memory-model.md)).

`typing.Sequence[T]`, `Iterable[T]`, `Mapping[K, V]`, and similar interfaces
remain ordinary compiler-builtin interfaces.

## References

| Concern                                          | File(s)                                                                    |
|---------------------------------------------------|----------------------------------------------------------------------------|
| Class outline capture                            | `src/frontend/outline.cpp`, `src/frontend/outline.h`                       |
| Mandatory-import enforcement (decorators, class-body `__emit_cpp__`) | `src/frontend/outline.cpp`'s `validate_natpy_glue_imports`/`require_natpy_symbol`/`is_natpy_glue_symbol` |
| Mandatory-import enforcement (method-body `__emit_cpp__`, both forms) | `src/sema/checker.cpp`'s `BodyChecker` (the `Expr`-statement special case and `type_of_call`'s `Subscript`-callee branch) |
| `__emit_cpp__[T]` generic-expression-form typing  | `src/sema/checker.cpp`'s `type_of_call` (`Subscript`-callee branch)        |
| `TypedNodeKind::EmitCpp` / `EmitCppExpr`          | `src/ir/typed_ir.h`                                                        |
| Interface propagation                            | `src/sema/interface.cpp`, `src/sema/interface.h`                           |
| Header emission                                  | `src/codegen/emit_header.cpp`                                              |
| Source emission (both `__emit_cpp__` shapes)     | `src/codegen/emit_source.cpp` (`TypedNodeKind::EmitCpp`/`EmitCppExpr` cases) |
| CPython shim                                     | `runtime/python/natpy/__init__.py`                                         |
| `likely`/`unlikely` typing and narrowing          | `src/sema/checker.cpp` (`natpy_branch_hint_name`, `type_of_natpy_branch_hint`, `condition_facts`) |
| `[[likely]]`/`[[unlikely]]` emission              | `src/codegen/emit_source.cpp` (`emit_if`, `emit_cython_native_call`)        |
| Smoke tests                                      | `tests/cases/cpp_glue.py`, `tests/cases/dunder_protocols.py`, `tests/cases/branch_hints.py`, `tests/errors/err_branch_hint_args.py` |
