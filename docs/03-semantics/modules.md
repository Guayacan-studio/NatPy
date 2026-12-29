# Modules, Imports, and Value-Type Inheritance

> `import` → `#include`, the rules values types must obey, and the compiler's
> structural validation pipeline.

Choosing standard C++ `#include` for module imports (rather than C++20 modules),
restricting value types to layout-only single inheritance, and flattening
`classmethod` / `staticmethod` into native C++ `static` member functions keeps
NatPy's semantic validation simple and straightforward.

## 1. Module namespaces

Every NatPy module is emitted inside a C++ namespace that mirrors the Python
package layout, prefixed with `NatPy::`. A module `a.b.c` produces a header
`a/b/c.h` whose entire public surface lives in `namespace NatPy::a::b::c`. This
mirrors the Python dotted name, eliminates the need for name mangling in
multi-module builds (two modules can each define `class Token` and never
collide), and isolates user symbols from the C++ standard library and the
NatPy runtime library.

**Root-level exception:** a module with no dots in its dotted name (`string`,
`main`, any top-level `.py`) is emitted wrapped in its own directory —
`<name>/__init__.h` / `.cpp` — rather than a bare `<name>.h` sitting directly
in the output directory. The namespace is unaffected (`string` is still
`namespace NatPy::string`); only the file path changes. This exists because
root-level names are exactly where a real collision with a C standard header
can happen — NatPy's own stdlib module names (`string`, `math`, `types`, ...)
are root-level — and once no file literally named `string.h` exists anywhere
in a project's output tree, that whole tree can safely go on a plain
`-I`/`/I` include path for cross-module resolution on every backend
uniformly, MSVC included (whose `/I` has no quote-only mode the way Clang/
GCC's `-iquote` does). Nested modules never had that collision risk
(arbitrary user-chosen dotted names), so they keep the plain `a/b/c.h` form.

Import statements translate to `#include` plus, for `from ... import`, a per-
symbol type alias. The compiler never emits a bare `using namespace NatPy::...`.

Stdlib modules ([docs/05-stdlib](../05-stdlib/overview.md)) use this exact
same namespacing scheme — no special-casing. A stdlib module such as
`os.path` lands in `namespace NatPy::os::path`, resolved via the implicit
stdlib library bundle described in
[05-stdlib/module-resolution.md](../05-stdlib/module-resolution.md), exactly
like any other bundled module.

- `import a.b.c` emits only `#include "a/b/c.h"`. Symbols of `a.b.c` are
  referenced with their fully-qualified name (`NatPy::a::b::c::Simbolo`) at
  the use sites in the importer module.
- **A generated `.h` does not necessarily include what its module imports.**
  Every header used to `#include` the complete header of each module it
  imports, so editing a private field of one module's header recompiled every
  transitive includer. Now an imported class that the header only *refers to*
  is forward-declared (`namespace NatPy::a { class X; }`) instead, and the
  module's `.cpp` includes the headers its code needs (§2). A header
  forward-declares class `X` of module `M` -- the module that *declares* `X`,
  not one re-exporting it (§1a) -- only when every mention of `M` in the
  header is a non-generic reference class (not a value type, enum, dataclass,
  exception or builtin) appearing as the direct argument of `Ref<>` /
  `NullableRef<>` in a field, a function or method signature, or a module
  variable's `extern`. A base class, a generic argument (`list[X]`,
  `Box[X]`), `type[X]`, a default argument, a generic or `@__inline__` body, a
  value/enum/dataclass member or an `@__cpp_include__` anywhere in the header
  keeps `M`'s header included whole. A `Ref<T>` copy or destructor reaches
  `T`'s virtual `object` base, so `T` must be complete wherever one is
  instantiated; that is why a class with a field of a forward-declared
  class gets its trivial constructor and destructor **out of line** (declared
  in the header, defined in its `.cpp`; classes-inheritance.md §4a). After the
  header text is emitted the compiler audits it and demotes any module with a
  mention it cannot prove declaration-only to a plain include, so a case the
  rules above miss costs an include, never a C++ error.
  `-fno-forward-decl-imports` restores the include-everything behavior
  ([cli.md](../04-compiler-internals/cli.md)).
- `from a.b.c import Simbolo` emits the include and one alias per imported
  symbol:
  ```cpp
  #include "a/b/c.h"
  using Simbolo = NatPy::a::b::c::Simbolo;
  ```
  This brings `Simbolo` into the importer's namespace unambiguously, without
  pulling in every name from the imported module. A symbol whose name the
  module itself binds at top level -- a variable, function or class of the
  same name, which wins in CPython -- gets no alias: `list: int = 3` next to the
  implicit `from builtins import list` keeps the bare `list` for the module's
  own variable, and every list type the module spells is written
  `NatPy::builtins::list<...>` instead
  (`tests/cases/module_names_shadow_builtins.py`).
- The module's own `.h` and `.cpp` wrap all declarations and definitions in
  `namespace NatPy::<this_module> { ... }`. Code inside the module therefore
  refers to its own symbols unqualified; cross-module references are always
  qualified (or aliased through `from ... import`).

```cpp
// Skeleton of a module `mypkg.shapes` (file: mypkg/shapes.h):
namespace NatPy::mypkg::shapes {

class Triangle : public object { /* ... */ };

}  // namespace NatPy::mypkg::shapes
```

### Worked examples

A module `core_math` defining `class Token`:

```cpp
// core_math.h
namespace NatPy::core_math {
    class Token : public object { /* ... */ };
}
```

A different module `auth` also defining `class Token`:

```cpp
// auth.h
namespace NatPy::auth {
    class Token : public object { /* ... */ };
}
```

A third module that imports both, mixing the two `Token`s via namespaces and
aliases:

```python
# Python (NatPy source) -- say, auditing.pipeline
import core_math
from auth import Token as AuthToken

def authorize(math_token: core_math.Token, user_token: AuthToken) -> bool:
    return math_token.id == user_token.id
```

```cpp
// C++ (emitted) -- auditing/pipeline.cpp
#include "core_math/__init__.h"
#include "auth/__init__.h"
using AuthToken = NatPy::auth::Token;

namespace NatPy::auditing::pipeline {

bool authorize(Ref<NatPy::core_math::Token> math_token,
               Ref<AuthToken> user_token) {
    return math_token->id == user_token->id;
}

}  // namespace NatPy::auditing::pipeline
```

`Token` and `AuthToken` are reference types (`class Token : public object`), so
per the argument-passing rule in
[value-vs-reference.md §4](../01-type-system/value-vs-reference.md), each
parameter is emitted as `Ref<T>` by value (an 8-byte handle that bumps the
intrusive refcount) — never as a bare `T&`. Member access at use sites therefore
goes through the `Ref<T>` handle (`math_token->id`), not the `.` operator.

The two unrelated `Token` classes never collide, even though the importer
mentions both in the same function signature. There is no mangling at the C++
level; only the `NatPy::`-prefixed namespace path disambiguates.

### 1a. Implicit re-export

A `from X import Y [as Z]` at a module's top level makes `Y` part of *that*
module's own importable surface, exactly as in Python: a third module may
write `from this-module import Y` and get the same symbol. This chains
through any number of hops.

```python
# origin.py
class Widget: ...

# middle.py
from origin import Widget          # re-exported from `middle`

# app.py
from middle import Widget          # resolves to origin.Widget
w: Widget = Widget()
```

- Resolution always lands on the **canonical origin** (`origin.Widget`), not
  the intermediate module. `ResolvedInterface::reexports` records the
  local-name → origin mapping (chased through every hop) and is folded into
  the interface fingerprint.
- A **local declaration of the same name always wins** over a re-exported
  one (the [type-aliases.md §4](type-aliases.md) shadowing rule,
  generalized): the `from` line is silently ignored for that name in the
  declaring module.
- The compiler-intrinsic functions of `copy` and `dataclasses` (`deepcopy`,
  `asdict`, `astuple`, `replace`, `is_dataclass`), which never enter a module's
  import list, are re-exported the same way: `from facade import deepcopy` and
  `facade.deepcopy(...)` resolve to `copy.deepcopy` by identity
  (`runtime/python/natpy_stdlib/copy.py`), and an importer emits no
  alias for them because the call is lowered inline.
- The implicit `from builtins import ...` every module gets (S2.5) is **not**
  a re-export — those names are already in scope everywhere.
- Codegen: the importing module's `.cpp` alias block spells the re-export
  through its canonical-origin namespace (`using`-declaration for a class or
  no-`as` symbol, `using Z = ...` for a renamed type, `inline auto& Z = ...`
  for a renamed value, and a variadic forwarding template for a renamed
  *generic* function, which a reference cannot bind). Generated **headers**
  still emit no aliases of any kind; a consumer reaches a re-export through
  the intermediate header's transitive `#include` of the origin.
- `os.PathLike` is the canonical stdlib case: it is declared in `builtins.py`
  (as `_PathLike`, to avoid an `os` ↔ `builtins` cycle) and re-exported from
  `os`, so user code writes `from os import PathLike`.

## 2. Transpiling module imports to `#include`

When the compiler processes an `import` or `from ... import` statement, it translates it
to an explicit path lookup, checks the module's target symbols, and emits
standard C++ header inclusions plus the aliases described in section 1.

```python
# Python (NatPy source)
import core_math
from security.auth import TokenManager
```

```cpp
// C++ (emitted)
#include "core_math/__init__.h"
#include "security/auth.h"
using TokenManager = NatPy::security::auth::TokenManager;
```

Note that `from security.auth import TokenManager` includes the whole module
header (`security/auth.h`, one file per module, not one per symbol);
`TokenManager` becomes usable unqualified via the alias.

That is what the module's **`.cpp`** includes. After its own header it
includes the header of every module it imports directly (their
`__natpy_init_module__` calls need them), plus the *type closure* of what it
does: the module of every type in its typed IR (recursing into generic
arguments), the signature types of the classes those types name (and of their
ancestors) and of the functions it imports, and of its own classes and
functions, and any module whose namespace the emitted code spells -- sorted
and deduplicated. Those headers are what a forward-declaring `.h` (§1) leaves
out, and a call that passes `None` to a `Ref<a.X>`-typed parameter needs `a.X`
complete in the `.cpp` even though the call never spells `a`.
(`-fno-forward-decl-imports`: the `.cpp` includes only its own header, which
includes every import.)

The mapping follows the directory layout of the project: a nested module
`security.auth` becomes the path `security/auth.h` and the namespace
`NatPy::security::auth`; a root-level module like `core_math` becomes
`core_math/__init__.h` (§1's root-level exception) under the namespace
`NatPy::core_math`. See [architecture.md](../00-overview/architecture.md)
for the module output shape.

## 2a. Reaching a nested module

A module nested under another (`os.path`, `shapes.util.maths`) is reachable the way CPython
reaches it:

```python
import os                   # os.path.join(...)   -- `os.path` is a module
import shapes.util.maths    # shapes.util.maths.triple(2)
import os as o              # o.path.join(...)
import os.path as osp       # osp.join(...)
from os import path         # path.join(...)      -- a submodule, not a symbol of `os`
```

Before the import graph is built (`src/graph/module_refs.cpp`), an attribute chain whose prefix
names a module is rewritten to a single `Name` spelling the dotted module (`os.path`), and the
import is added when the source did not write it, so the checker and codegen resolve it like any
other import binding and emit `NatPy::os::path::join(...)`. `from a import b` where `a.b` is a
module becomes `import a.b as b`. A symbol a module imports under the same name (`from .tool import
tool` in a package) always wins over a submodule. One it declares itself wins too, but is a compile error when any module
of the program imports the submodule, since the submodule's namespace and the symbol would be one C++ name. Deviation from CPython: `import os` followed by `os.path` works whenever the module
`os.path` exists, even for a package that does not import its own submodule (CPython would raise
`AttributeError`). Intermediate packages need not be modules (`shapes` and `shapes.util` here are
plain directories). A package with an `__init__.py` is the module of the package's name (`shapes/__init__.py`
is `shapes`), imported like any other. Deviation from CPython: importing `shapes.util.maths` alone neither
compiles nor initializes `shapes` for it; only a module that imports `shapes` itself does.

A relative import (`from .b import f`, `from . import b`, `from ..c import g`) is rewritten at the start of S2 to the
absolute one it means: `.` is the package itself in an `__init__.py` and the parent package in any other module. One
that leaves the top-level package is a compile error.

Imports and classes are module-level only: an `import` or a `class` inside a function (or an
`import` in a class body) is a compile error (`src/frontend/unsupported_syntax.cpp`).

## 2b. Module-qualified references

`m.X` names the symbol `X` of the imported module `m`, whatever `X` is and wherever it is declared:

- **Annotations** resolve like the from-imported name, including a generic (`m.Box[int]`,
  `typing.Sequence[int]`, `collections.abc.Iterable[int]`) and a name `m` only re-exports
  (`os.PathLike`, which `os` takes from `builtins`).
- **Expressions** work for every symbol kind: `m.Box[int](5)`, `m.Cls.make()`, `m.Color.RED`,
  `f = m.helper`, `class D(m.Base)`, `except m.Err`, `isinstance(x, m.Base)`, `m.CONST`.

`m.X` where `m` binds no `X` is a check error, `module 'm' has no attribute 'X'` (CPython's
`AttributeError`). `m` binds its own declarations, the names it imports explicitly and its submodules;
a name `m` sees only through the implicit `builtins` import (`m.print`) is not one of them. Dunders
(`m.__name__`) are outside this rule.

`m.x = v` and `m.x += v` are check errors: only the module that declares a variable rebinds it (through
`global x`), where CPython lets any importer do it.

A module imported with `import m` never reaches C++ as a runtime value, so the checker and codegen
resolve each reference at compile time. `src/graph/module_refs.cpp` normalizes the spellings those two
stages do not take directly, per module, right before its interface is resolved (every import is
in an earlier wave, so the interfaces it consults are already available):

- a re-exported `m.X` is retargeted at the declaring module (`os.PathLike` becomes
  `builtins._PathLike`, imported under the alias `@builtins`, which no identifier can collide with);
- a class, wherever it is named, and a function used as a value (`f = m.helper`, `apply(os.getcwd)`)
  become a bare name, spelled `m.X`, which no identifier can collide with. A synthesized implicit
  `from m import X` binds it and never joins the module's own surface (§1a), so a class of this module
  that is also called `X` stays another one. The generated C++ writes it `m::X`.

The compiler intrinsics (`copy.deepcopy`, `dataclasses.asdict`, `array.array`, ...) and decorators keep
their qualified spelling, and so do a called function and a variable, since those already resolve. A local variable or parameter named like an imported module is the local, as in Python.

## 3. Value-type inheritance (data-only appending)

Because `@value_type` dataclasses can only inherit from other value types and
**cannot override methods**, they map perfectly to standard C++ structs. This
completely avoids the need for a virtual table pointer, allowing the compiler to
lay out fields sequentially in contiguous memory blocks.

```python
# Python (NatPy source)
@dataclass(frozen=True)
@value_type
class BaseRecord:
    id: int
    flags: int

    def print_base(self) -> None:
        pass

@dataclass(frozen=True)
@value_type
class ExtendedRecord(BaseRecord):
    timestamp: float
    # Method overrides are blocked by NatPy's semantic analyzer.
```

```cpp
// C++ (emitted)
struct BaseRecord {
    int64_t id;
    int64_t flags;

    BaseRecord(int64_t i, int64_t f) : id(i), flags(f) {}

    // Non-virtual method: directly bound at compile time, zero layout overhead.
    void print_base() const { }
};

// Sequential structural data appending in memory.
struct ExtendedRecord : public BaseRecord {
    double timestamp;

    // Generated constructor feeding parameters straight back up to base fields.
    ExtendedRecord(int64_t i, int64_t f, double ts)
        : BaseRecord(i, f), timestamp(ts) {}
};

// Compile-time sanity assertions.
static_assert(sizeof(ExtendedRecord) == 24, "Unexpected structure layout bloating!");
static_assert(!std::is_polymorphic_v<ExtendedRecord>,
              "Polymorphism detected on a value type!");
```

The memory footprint is exactly 24 contiguous bytes on the stack:

```
[ ExtendedRecord Stack Size: 24 Bytes ]
├── Offset 0:  [ 64-bit int id       ] (inherited)
├── Offset 8:  [ 64-bit int flags    ] (inherited)
└── Offset 16: [ 64-bit double timestamp ] (appended payload)
```

## 4. Merging `classmethod` and `staticmethod`

Because NatPy does not need dynamic class-bound routing or method overriding for
these decorators, they merge elegantly into native C++ `static` methods. The
parser strips the implicit `cls` argument from `@classmethod` signatures,
transforming them into pure static functions encapsulated within the class
namespace.

```python
# Python (NatPy source)
class NetworkClient:
    timeout: int

    @staticmethod
    def ping() -> bool:
        return True

    @classmethod
    def create_default(cls) -> NetworkClient:
        return NetworkClient(30)
```

```cpp
// C++ (emitted) — inside namespace NatPy::<module> { ... }.
class NetworkClient : public object {
public:
    int64_t timeout;

    NetworkClient(int64_t t) : timeout(t) {}

    // 1. staticmethod → native static function.
    static bool ping() {
        return true;
    }

    // 2. classmethod drops 'cls' and behaves as a static class factory.
    static Ref<NetworkClient> create_default() {
        return natpy_make_ref<NetworkClient>(30);
    }
};
```

Usage emitted directly:

```cpp
// from: if NetworkClient.ping():
if (NetworkClient::ping()) {
    // from: client = NetworkClient.create_default()
    Ref<NetworkClient> client = NetworkClient::create_default();
}
```

## 5. Compiler structural validation rules

To ensure type-safety, the semantic validation pass enforces three rules before
generating code:

```
            User Syntax Parser Definition Checking Node
                          │
          ┌───────────────────────┬───────────────────────┐
          ▼                       ▼                       ▼
  [ Rule A Validation ]   [ Rule B Validation ]   [ Rule C Validation ]
  Value-type inheritance  Method override is      Static method override
  only permits another     checked against all     is blocked universally
  value-type parent.       target value types     across class spaces.
                          (rejected).             (rejected).
```

Rule A holds the other way too: a class that is not a `@value_type` cannot inherit from one, whose struct is no `object`
and has no identity to share.

## 6. Module top level is declarations-only; lazily-initialized module variables, `__main__()`, and the bootstrap TU

Unlike CPython, **importing a NatPy module never runs arbitrary code.**
Module top level accepts only *declarations* — `import` / `from … import`
and compile-time conditional import blocks (§9) (which must precede every
other top-level statement; no late or lazy imports), `class` definitions, `def` / `async def` free functions, `type X
= ...` aliases, and annotated module-level variable declarations (`x: T =
v` — a bare, unannotated `x = v` is not a declaration and is rejected the
same as any other disallowed statement). A single leading bare
string-literal expression (a module docstring) is also permitted but the
compiler emits no code for it at all. Every other statement kind — bare
expression statements (`print(...)`, free function calls), `while` /
`for` / `try` / `raise` / `assert` / `del` / augmented assignment, and any
`if` that is not a conditional import block (`if __name__ == "__main__":`
included: `__main__()` is the program's start) — is a compile-time error at
module scope (S2, `Stage::Outline`).

A module's only executable top-level content, then, is its own
module-level variables' initializer expressions — and because module top
level is declarations-only, each one is a single, self-contained
`AnnAssign`. NatPy lowers each into a namespace-scope C++ *reference*, bound
to a raw aligned byte buffer, and constructs it lazily — via placement new,
in source order — inside a generated per-module function,
`void __natpy_init_module__()` (§6.4 below), rather than directly at its own
namespace-scope declaration. `__natpy_init_module__()` first calls every one
of the module's own direct imports' `__natpy_init_module__()`, then
placement-news this module's own variables — a static "already
initialized" guard makes a repeated or diamond-shaped call a no-op. This
guarantees a module-level initializer that reads another module's global
always observes it fully constructed, matching CPython's own "every import
finishes before the importer's own top-level code runs" guarantee, instead
of leaning on C++'s *intra*-translation-unit-only static-initialization-order
guarantee (which says nothing about the order two different modules'
translation units initialize in). Program *behavior* lives in a separate,
required free function, `__main__() -> int`, declared in the `--main` entry
module — the C-`main`-style program body, whose return value becomes the
process exit code (§6.3 below). A small **bootstrap translation unit**'s
`int main()` starts the runtime, calls the entry module's
`__natpy_init_module__()` (which transitively initializes every module
reachable from `--main`, in dependency order) and then its `__main__()`, and
ends the runtime.

### 6.1. Per-module lowering

For every module, the body-check + lowering stage (S5) walks the module's
top-level statements into a single typed block, the **ModuleOutline's
top-level variable-declaration initializers** ([pipeline.md §4 —
S5](../04-compiler-internals/pipeline.md) body lowering). Declarations are
kept separate from this block:

- Top-level `class` definitions lower to namespace-scope C++ class
  declarations / definitions in `<module>.h` (S6a) — they are *declarations*,
  not executable statements.
- Top-level `def` / `async def` free functions lower to namespace-scope C++
  function declarations (S6a) and definitions (S6b) — again declarations,
  not init-time code.
- `import` / `from … import` statements lower to `#include` plus per-symbol
  aliases at the top of `<module>.h` (see §1–2 above); they are *compile-time*
  directives.
- A leading module-docstring expression is dropped entirely (S2 never
  outlines it, and S5's `walk_block_stmts` mirrors that same skip) — it
  never reaches any generated code.

Only annotated module-level variable declarations produce runtime code, each
lowering to a namespace-scope reference bound to lazily-constructed storage,
placement-new'd from inside `__natpy_init_module__()` in source order
(§6.2). Formally, S5's
`walk_block_stmts` at `is_module_top = true` filters out `Import` /
`ImportFrom` / `ClassDef` / `FunctionDef` / `AsyncFunctionDef` (handled as
declarations by separate walks) and the leading docstring, and keeps every
remaining `AnnAssign` in source order — since S2 already rejects any other
statement kind at module scope before S5 ever runs, nothing else can appear
here.

`<module>.h` declares each module variable's lazy storage plus a bound
reference, `extern`, once, inside the module's namespace — alongside the
module's own `__natpy_init_module__()` declaration ([pipeline.md §4 —
S6a](../04-compiler-internals/pipeline.md)):

```cpp
// a/b.h
namespace NatPy::a::b {

void __natpy_init_module__();

class C : public object { /* ... */ };
Ref<builtins::str> greet();
extern Ref<builtins::str>& who;

}  // namespace NatPy::a::b
```

`<module>.cpp` defines each one, after the namespace-scope class and
free-function definitions, and defines `__natpy_init_module__()` itself,
which placement-news the initializer into the storage ([pipeline.md §4 —
S6b](../04-compiler-internals/pipeline.md) source emission):

```cpp
// a/b.cpp
#include "a/b.h"
/* … runtime includes … */

namespace NatPy::a::b {

Ref<builtins::str> greet() { /* … */ }

// Module-level variable: a reference bound to raw storage (binding computes
// only an address, so this is well-defined ahead of the placement-new call
// below -- see basic.life). __natpy_init_module__ constructs the real value
// into that same storage, in source order, once every direct import's own
// init has completed.
alignas(Ref<builtins::str>) static unsigned char __natpy_storage_who[sizeof(Ref<builtins::str>)];
Ref<builtins::str>& who = *reinterpret_cast<Ref<builtins::str>*>(__natpy_storage_who);

void __natpy_init_module__() {
    static bool __natpy_module_initialized = false;
    if (__natpy_module_initialized) return;
    __natpy_module_initialized = true;
    // <each direct import's own __natpy_init_module__() call goes here>
    new (__natpy_storage_who) Ref<builtins::str>(natpy_make_ref<builtins::str>("world"));
}

}  // namespace NatPy::a::b
```

### 6.2. Module-level variables and class definitions

A NatPy module-level `who: str = "world"` lowers to a namespace-scope C++
reference bound to lazily-constructed storage, placement-new'd from
`__natpy_init_module__()` with the initializer expression, in source order
(`src/codegen/emit_source.cpp`'s `render()`) — uniformly for every storage
type (a primitive, `str`, an ordinary class, a `@value_type` dataclass, and
a non-default-constructible `Ref<T>` all get exactly this shape; there is no
default-constructible/non-default-constructible split, since a placement-new
call needs no default constructor for the storage type). A `Final[T]`-
annotated module variable (below) gets the same shape with no C++ `const` —
write-once is enforced purely at the semantic layer (checker.cpp), the same
way a `Final` class field already is (real `const` would need the value at
the declaration itself, defeating the point of deferring construction).
Class types (`class C`) are declared at namespace scope and their
definition is "free" — unlike CPython, NatPy has no runtime "class object
registration" side effect to reproduce at import time (dispatch is resolved
statically in S4 / S5 and never dispatches through a class object), so the
only import-time observable behavior left is each module-level variable's
own initializer expression. The *user-observable* contract is: a
module-level variable's initializer runs in source order, exactly like
Python, and — unlike direct namespace-scope initialization — is guaranteed
to observe every module it (transitively) imports fully initialized first,
also exactly like Python. Unlike Python, nothing *else* can run merely by
importing the module: no `print`, no function call, no loop. See §6 above
for the full list of what module top level accepts.

### 6.3. `__main__() -> int` and the bootstrap translation unit (`--emit binary`, the default)

Since module top level accepts only declarations, the `--main` entry
module must declare a free function `def __main__() -> int:` — this is the
program body; its return value becomes the process exit code,
C-`main`-style. The driver validates this signature (exactly zero
parameters, `-> int`) before bootstrap emission and rejects the build
otherwise (`cli.md`'s exit-code 2, usage error).

For a full build (`--emit binary`, the default), natpy additionally emits a
bootstrap translation unit — conventionally `main.cpp` — that `#include`s the
`--main` entry module's `<main>.h` (everything it needs comes in
transitively through that header) and defines
`int main(int argc, char** argv)`. The body of `main()` is one process
lifecycle ([shared-libraries.md I6](../04-compiler-internals/shared-libraries.md)):
`natpy_rt_process_init` records argv for `sys.argv`; the entry module's
`NatPy::<dotted>::__natpy_init_module__()` runs under the import lock
(`natpy_rt_import_lock()`, which every module's plain init guard relies on);
then its `__main__()`, whose result `main()` returns; and last
`natpy_rt_process_shutdown`, which drains executor pools, waits for
non-daemon threads, runs the `atexit` callbacks and stops the collector.
`__natpy_init_module__()` recursively initializes every module reachable
from `--main`, in dependency order (§6.4), before `__main__()` — the
program body — ever runs; a module never reached from `--main` has its
`__natpy_init_module__()` never called, so its variables are never
constructed, matching CPython's import semantics for an unreached module.

The emitted shape is exactly:

```cpp
// main.cpp (the bootstrap TU) -- generated by natpy. Do not edit by hand.
#include "main.h"
#include "natpy_rt/traceback_native.h"
/* … no other includes: the entry module's header pulls in its imports … */

int main(int argc, char** argv) {
    NatPy::rt::natpy_rt_process_init(argc, argv);   // argv for sys.argv
    int __natpy_rc = 1;                              // CPython's status for an escaping exception
    try {
        {
            std::lock_guard<std::recursive_mutex> __natpy_import(NatPy::rt::natpy_rt_import_lock());
            NatPy::main::__natpy_init_module__();
        }
        __natpy_rc = NatPy::main::__main__();   // the --main entry module's program body
    } catch (NatPy::rt::NatpyThrown& __natpy_thrown) {
        if (auto* __natpy_exit = NatPy::rt::natpy_try_cast<NatPy::builtins::SystemExit>(__natpy_thrown.exc.get())) {
            __natpy_rc = static_cast<int>(__natpy_exit->code);
        } else {
            NatPy::rt::natpy_rt_report_uncaught("");   // the chain and `Type: message` on stderr
        }
    } catch (...) {
        NatPy::rt::natpy_rt_report_uncaught("");       // a foreign C++ exception, translated
    }
    NatPy::rt::natpy_rt_process_shutdown();   // pools, non-daemon threads, atexit, collector
    return __natpy_rc;
}
```

**The entry function's name.** `--entry-name <name>` (the `entry-name`
project key, [project-config.md §4.1](../04-compiler-internals/project-config.md#41-identity-layout-and-outputs))
renames the C symbol: the same body is then emitted as
`extern "C" int <name>(int argc, char** argv)`, and the program's real `main`
lives elsewhere — a native source of the project (`--extra-source`, `sources`)
or a platform layer that supplies its own `main` and calls the entry. This is
for programs whose process entry belongs to another component; without the
option the bootstrap is the text shown above, byte for byte. `extern "C"`
appears only on a renamed entry, because C++ gives `main` no linkage
specification. `--main` and `entry-name` are different things: `--main` names the
entry *module* whose `__main__()` runs, `--entry-name` the C *symbol*
that calls it. The name must be a C identifier that is neither a C++20
keyword, nor reserved for the implementation (`__*`, `_` followed by an
uppercase letter), nor another Windows entry point (`wmain`, `WinMain`,
`wWinMain`, `DllMain`, `_tmain`); it is checked where it is written. natpy
emits no `/ENTRY` or subsystem option, so no other part of the build assumes
that the symbol is `main`: a link that finds neither `main` nor a caller of the
renamed entry fails in the linker. Only `--emit binary`, and a shared library
given `--main`, have an entry function (§6.6). The entry runs a whole process
lifecycle, so a host calls it once: after it returned, the runtime has shut
down, and calling it again aborts -- unless the host holds a start of its own
through a shared library's `natpy_<lib>_init`, which keeps the runtime alive.

The `--main <module>` flag selects the entry module; it is required for
`--emit binary` unless exactly one input module qualifies (see
[cli.md](../04-compiler-internals/cli.md)). See
[architecture.md "Module output shape"](../00-overview/architecture.md) for how
this file sits alongside each module's `.h` / `.cpp` pair in the output tree.

### 6.4. Per-module initialization (`__natpy_init_module__`)

Earlier revisions of this design initialized every module-level variable
directly at its own namespace-scope declaration, relying on C++'s
intra-translation-unit static-initialization-order guarantee. That gives an
exact ordering guarantee only **within a single module's own translation
unit**, not across modules: the C++ standard does not guarantee that module
`a`'s globals finish constructing before module `b`'s, even when `b`
imports `a` — the "static initialization order fiasco." This was a real,
user-hit failure mode, not a theoretical one: a binary would crash with
SIGSEGV immediately at startup, before `__main__()` ran and before even the
entry module's first `print()` executed — no compile error, no runtime
diagnostic pointing at the cause. The concrete shape that triggered it: a
module-level `Final`/annotated-variable initializer that transitively called
into another module's function or classmethod which itself read *that other
module's* own module-level constant, and the reader's translation unit
happened to construct first.

Every module-level variable now constructs lazily instead: it is a
namespace-scope C++ reference (declared in the header, defined in the `.cpp`
— §6.1's code samples) bound to raw aligned storage private to the `.cpp`,
and a generated
per-module function, `void __natpy_init_module__()`, placement-news the real
value into that storage. `__natpy_init_module__()`'s body is:

```cpp
void __natpy_init_module__() {
    static bool __natpy_module_initialized = false;
    if (__natpy_module_initialized) return;
    __natpy_module_initialized = true;
    <every direct import's own NatPy::<imported>::__natpy_init_module__();>
    <this module's own variables, placement-new'd in source order>
}
```

The static guard makes a repeated or diamond-shaped call a no-op (it also
breaks infinite recursion on an import cycle — see below). It is a plain flag,
not an atomic: every caller holds `natpy_rt_import_lock()` (the bootstrap
`main()`, or a library's host, §6.6), so no two threads initialize modules at
once. Calling every
direct import's init function *before* this module's own variables
construct is exactly CPython's own import guarantee ("every import finishes
initializing before the importer's own top-level code runs," recursively),
and is what makes a module-level initializer that reads another module's
global safe: by the time it runs, that other module — and everything it
transitively imports — is already fully constructed. The bootstrap TU's
`main()` calls the `--main` entry module's `__natpy_init_module__()` first
(§6.3), which transitively initializes the entire reachable import graph in
dependency order before `__main__()` (the program body) ever runs.

This also resolves the other gap the old direct-initialization design left
open: **a module not reachable from `--main` now runs no code**, matching
CPython (which never initializes a module not reached from the entry
point). Under direct initialization, any module whose translation unit
happened to be linked into the binary had its globals constructed
unconditionally at program startup, whether or not `--main`'s import graph
actually reached it; under explicit per-module initialization, a module's
`__natpy_init_module__()` is only ever called by something that imports it
(transitively from `--main`), so an unreached module's variables are simply
never constructed.

**Known remaining limitation: import cycles.** If module `a` imports `b`
and `b` imports `a` (whether or not the checker currently permits this to
compile at all), `a::__natpy_init_module__()` sets its own guard, calls
`b::__natpy_init_module__()`, which calls back into
`a::__natpy_init_module__()` — already guarded, so it returns immediately —
and then `b` proceeds to initialize its own variables, possibly reading one
of `a`'s not-yet-constructed globals. This is not a new NatPy-specific
failure mode: CPython has the identical partial-initialization hazard for a
circular import whose top-level code cross-reads the other module before
both have finished running. Not otherwise addressed here.

### 6.5. `-c` / `--emit cpp`

`-c` (or its long form `--emit cpp`) emits the per-module `.h` / `.cpp` for
every module and stops there: natpy does **not** invoke an external C++
compiler, and it does **not** write the bootstrap TU either, because the
bootstrap is generated by the backend stage (S7) of a full build, which `-c`
never reaches (and so `--entry-name` has no effect on it). A downstream build
system that compiles the emitted C++ itself therefore supplies its own entry
function, written as in §6.3: initialize with
`NatPy::<main>::__natpy_init_module__()`, then return
`NatPy::<main>::__main__()`. See [cli.md](../04-compiler-internals/cli.md)
(`-c`, `--emit`).

### 6.6. `--emit static` / `--emit shared` (library output)

For library output (`--emit static`, `--emit shared` or `--emit library`) no
bootstrap translation unit is generated at all, so there is no `int main()`.
A static library has no entry function for `--entry-name` to rename, and
ignores one with a warning; a shared library has one only with `--main`
(below). A static library has no program body of its own,
so the C++ host that links it runs the process lifecycle the bootstrap would
([shared-libraries.md I6](../04-compiler-internals/shared-libraries.md)):
`NatPy::rt::natpy_rt_process_init(argc, argv)` first (`argv` may be null);
then, holding `NatPy::rt::natpy_rt_import_lock()`, the
`NatPy::<dotted>::__natpy_init_module__()` of each module it uses (§6.4: module
variables are constructed there, never by C++ static initialization); and
`NatPy::rt::natpy_rt_process_shutdown()` before it exits, which waits for
executors and non-daemon threads, runs the `atexit` callbacks and stops the
collector. A host that skips the shutdown cuts those off at exit. It includes
the module headers from the library's `--out-dir`, and compiles and links with
the archive followed by what `natpy --host-flags` prints for the same backend
and `--lib`s: the runtime's include directories, the stdlib and the other
bundles, none of which the archive holds, but for the modules of a bundle this
build compiled from its embedded sources. A shared
library runs that sequence itself: its C entry points `natpy_<lib>_init` and
`natpy_<lib>_shutdown`, declared in `natpy_<lib>.h`, are all a C or C++ host
calls ([shared-libraries.md §3b](../04-compiler-internals/shared-libraries.md)).

A shared library given `--main <module>` also exports an entry function,
`extern "C" int natpy_<lib>_main(int argc, char** argv)`, which `--entry-name`
renames: the body of §6.3's `main`, run by a host that wants the module as a
program -- one whole start, `__main__()` and its end, returning the exit status
(or 1 once a module initialization failed, or when `__main__()` raises, which it
prints: no exception escapes to a C caller) ([shared-libraries.md §3d](../04-compiler-internals/shared-libraries.md)).
`--main` is validated as for a binary: one of the inputs, with `__main__() -> int`.
`--entry-name` refuses `main` there, since the host has a `main` of its own, and
the library's other entry points.

The further refinement this leaves open — a manifest pairing the archive
with serialized type/interface metadata so a *different NatPy project* can
`import` it and link against it without the producer's `.py` source or a
re-emitted C++ tree — is now specified in
[../04-compiler-internals/library-bundles.md](../04-compiler-internals/library-bundles.md)
(`--emit library`, the `.natpylib` format). `--emit static`/`--emit shared`
themselves are unchanged by that document; they remain the bare-archive
output described above.

### 6.4a. Constant `Final`s are `inline constexpr`, not lazily initialized

The lazy scheme above exists for a value that must be *constructed*. A
module-level `Final` whose initializer is a compile-time constant needs none of
it, and is emitted as a header-defined `inline constexpr` instead — no storage
buffer, no placement-new in `__natpy_init_module__`, nothing in the `.cpp`
(`codegen/type_mapping.cpp`'s `constexpr_final_module_decls`, shared by the
header emitter, the `.cpp` emitter and the driver so they cannot disagree):

- **A scalar** (`int`/`float`/`bool`) initialized from literals, unary
  `+ - ~ not`, `+ - * << >> | & ^`, an `int` `**`, an earlier such constant of the
  same module, or the `len` of a `Final` tuple (below). natpy computes the value too, and an operation
  that leaves the type or raises (`2 ** 63`, `1 << -1`, a `float` overflow) is not a constant: it runs at
  import, like any other initializer, with the result or the exception it has there.
- **A fixed tuple** of such scalars, or of nested such tuples
  (`tuple[tuple[float, float], ...]`), initialized from a tuple display of
  constant leaves. It renders with its element
  types spelled out, so a `1` in a `float` slot cannot change the type:
  `inline constexpr std::tuple<std::tuple<double, double>, std::tuple<double, double>> _STATIONS = ...{...}`.
- **`len(NAME)`** of a `Final` fixed tuple declared in this module, imported
  (`from m import T`) or reached as `m.T` (`import m`) folds to its arity,
  `INT64_C(n)`, only where `len` is the builtin (no module-level `len` of
  the module's own, no import shadowing it). So `VERTS: Final = len(A) * len(B)`
  and `LAST: Final = len(A) - 1` are literal-valued constants, and a loop over
  `range(VERTS)` or an index into a `constexpr` array sees a constant.

- **A homogeneous tuple's array companion.** A tuple constant whose slots all spell one C++ type also gets
  `inline constexpr std::array<E, N> <name>__natpy_arr` right after it, which a runtime-indexed `T[i]` reads
  instead of the tuple's per-slot accessors (tuple.md §4); an importer (`from m import T`, `m.T`) spells it
  through the declaring module's namespace, so it resolves wherever `T` itself does. A heterogeneous tuple
  (`(1, 2.5, True)`) has none.

Everything not provably constant (a `str`, a class instance, a call, a tuple of
`str`, a name read from another module, `/ // %`) keeps the lazy path
above unchanged. A constant's rendered text is also recorded in the module's
interface (`ResolvedInterface::constexpr_final_var_text`, already part of the
`.ntpi`), with the value in place of each other constant it names, so another module's omitted argument defaulting to the constant
(`def f(p: tuple[float, float] = ORIGIN)`) renders the same text, not a name that
only resolves in the defining module.

## 7. String formatting (f-strings)

An f-string lowers to its pieces concatenated into one `std::string` by
`NatPy::rt::natpy_str_concat({...})` (`format_spec.h`: a braced list of
`std::string_view`s, so the pieces evaluate left to right and the result is
sized once), which is wrapped in `natpy_make_ref<NatPy::builtins::str>(...)`
the same way any other string literal is. A literal piece carries its length,
so an embedded NUL survives; an all-literal f-string is a single
`std::string`. A plain `{expr}` (no spec, no conversion) becomes
`std::to_string(x)` for an `int` (raw `int64_t`, whose decimal form is
Python's `str()`) and `std::string(x->bytes())` for a `str`; every other
value — `float` and `bool`, a user class instance, a bare class/type object
([classes-inheritance.md](../01-type-system/classes-inheritance.md)'s
`type(x)`/`x.__class__` row), a container, a nullable/boxed value — goes
through `NatPy::rt::natpy_format_utf8(x, "")`, which is `str(x)` unless `x`
has `__format__`. A segment with a format spec or a `!r`/`!s`/`!a`
conversion (`{x:.2f}`, `{x:{w}}`, `{x!r:>8}`) calls the runtime's
Python-exact format-spec implementation, `natpy_format_utf8(x, spec)`
([strings.md §8](../02-runtime-library/strings.md#8-formatting-format-strformat-f-string-specs-));
a spec is itself concatenated the same way, so a nested `{expr}` inside it
joins the spec string at runtime. `std::format` is never used: its mini-language differs from
Python's (`,`/`_` grouping, `%`, `=`, an `int` under a float type), and its
machinery would be instantiated in every translation unit that holds an
f-string, generic stdlib bodies included.

```python
# Python (NatPy source)
name: str = "World"
count: int = 3
greeting: str = f"Hello, {name}! ({count:03d})"
```

```cpp
// C++ (emitted)
NatPy::rt::Ref<NatPy::builtins::str> name = NatPy::rt::natpy_make_ref<NatPy::builtins::str>("World");
int64_t count = 3;
NatPy::rt::Ref<NatPy::builtins::str> greeting = NatPy::rt::natpy_make_ref<NatPy::builtins::str>(
    NatPy::rt::natpy_str_concat({std::string_view("Hello, ", 7), std::string_view(std::string(name->bytes())),
        std::string_view("! (", 3),
        std::string_view(NatPy::rt::natpy_format_utf8(count, std::string(std::string_view("03d", 3)))),
        std::string_view(")", 1)}));
```

## 8. `Final` constants

`typing.Final[T]` marks a module-level or function-local variable as
write-once. Unlike CPython (where `Final` is a type-checker-only hint with
no runtime effect), NatPy enforces it as a genuine compile-time guarantee.
A **local** variable backs this with a real C++ `const`:

| Declaration | Category | Generated C++ |
|---|---|---|
| `x: Final[int] = 3` (local) | value/primitive | `const int64_t x = 3;` |
| `x: Final[float \| None] = None` (local) | nullable value | `const std::optional<double> x = std::nullopt;` |
| `x: Final[MyClass] = MyClass()` (local) | reference | `const NatPy::rt::Ref<MyClass> x = ...;` |

A reference-typed local `Final` becomes `const Ref<T>` — this locks the
**handle** (no rebinding `x = other`), not the pointee (`x.some_field = ...`
through the handle is still legal), which is exactly CPython's own `Final`
semantics for a mutable value (`x: Final[list[int]] = []; x.append(1)` is
legal; `x = other_list` is not).

A **module-level** `Final` gets no C++ `const` — unless its initializer is a
compile-time constant, in which case it is an `inline constexpr` (§6.4a) — it
is otherwise enforced purely at the semantic layer, the same sema-only contract a `Final` class field
already uses (below), for the same underlying reason: §6.4's
`__natpy_init_module__` defers a module var's actual construction to a
placement-new call inside a generated function, past its own namespace-scope
declaration, and a real C++ `const` must be initialized exactly where it's
declared — incompatible with deferring construction. The declared C++ type
is unaffected (a `Final` module var still uses the same category-driven
storage type as a non-`Final` one); only the `const` qualifier is dropped.

Rules:

- **An initializer is mandatory at the declaration itself** — `x: Final[T]`
  alone, with the value supplied later, is a compile-time error: nothing
  else may ever write to a `Final` name, matching Python's own single-
  assignment intent (a local's C++ `const` also structurally requires this;
  a module var's does not since it carries no `const`, but the same rule is
  enforced anyway for uniformity with locals and with CPython's own
  expectation that `Final` is assigned where declared).
- **A bare, unsubscripted `Final` takes its initializer's type**, as in
  mypy: `ZERO: Final = Size(0, 0)` declares `ZERO` a `Final[Size]`. A local's
  type is the initializer's static type (S5); a module variable's and a
  class-body constant's are inferred at interface resolution (S4, before any
  importer needs them) by typing the initializer at module scope against the
  interface resolved so far (`checker.h`'s `infer_final_initializer_type`),
  so the initializer is folded into the module's `FP_out`. An initializer
  that gives no declarable type — `None` alone, an empty `[]`/`{}` or bare
  `list()` still waiting for its element type — is a compile-time error
  pointing at `Final[T]`; so is a bare `Final` with no initializer, and a
  bare `Final` anywhere else (a parameter, a return type).
- **Reassignment is a compile-time error** — a later `Assign`, `AugAssign`
  (`x += 1`), or repeated `AnnAssign` targeting a `Final` name is rejected
  (`sema/checker.cpp`'s `check_assign`/`check_ann_assign`/`check_aug_assign`),
  and so is a walrus or a `for` target, also on a module variable through `global`.
  `Final` belongs to the name, not to its value: `n = LIMIT` declares an
  ordinary `n`.
  For a module var this is additionally structural: module top level only
  ever allows one `AnnAssign` per name to begin with.
- **A `Final` module var of any storage type** (primitive, `str`, an
  ordinary class, a `@value_type` dataclass, a non-default-constructible
  `Ref<T>`) works uniformly, since §6.4's placement-new scheme needs no
  default constructor for any of them.
- **A `Final` module var of `int`/`float`/`bool` or of a fixed tuple of those,
  with a constant initializer** (a literal, arithmetic over literals and
  earlier constants, a tuple display of literals, `len` of a `Final` tuple) is
  a real C++ `constexpr` (§6.4a): the C++ compiler folds it and can unroll a
  loop over it.
- **A `Final` / `Final[int]` / `Final[bool]` module var with a direct
  `int`/`bool` literal initializer is a compile-time constant** that another
  module's conditional import may read (§9).

`Final` on a **class-body field** (`x: Final[int]` inside a `class`) uses
the same sema-only contract with no `const` emitted, for an analogous
reason: a field reaches its real value in `__init__`, which is an ordinary
method running after the object already exists
([classes-inheritance.md §4a](../01-type-system/classes-inheritance.md)), so a
C++ `const` member — assignable only from a constructor's own
member-initializer list — could never be written at all. Instead, a `Final` field may
be written at most once, only from within `__init__`
(`sema/validate.cpp`'s `check_final_fields_not_violated`); a later write
anywhere else, or a second write inside `__init__`, is a compile-time
error. This check is conservative — it flags every *syntactic* occurrence
of a second write rather than doing control-flow-sensitive "exactly one
path assigns" analysis (an `if`/`else` where only one arm assigns a `Final`
field is still flagged as two writes), and a `Final` field that no method
ever assigns is not currently flagged as a gap (mirrors PEP 591's own
leniency — it requires *at most* one assignment, not that one occurs).

## 9. Conditional imports

A module-level `if` / `elif` / `else` whose arms hold only imports is a
**compile-time import selection**, the equivalent of a C `#if`: the
condition is evaluated by the compiler from constants declared in other
modules, exactly one arm is kept, and the others are discarded before the
import graph exists.

```python
from my_project.config import FLAG_MY_FEATURE
if FLAG_MY_FEATURE:
    from my_project.nice_feature import MyFeatureFactory as FeatFact
    from my_project.nice_feature.util import UtilClass
else:
    from my_project.stub_feature import StubMock as FeatFact
    from my_project.stub_feature import UtilClass
```

**Placement and shape.** A conditional import block belongs to the import
prologue: like a plain import it must precede every other module-level
statement (otherwise `late import`). Each arm may contain only `import` /
`from … import` statements and nested conditional import blocks; any other
statement is a compile-time error. `from natpy import …` is not allowed
inside a block, because the cpp-glue primitives' mandatory-import check
([cpp-glue.md](../04-compiler-internals/cpp-glue.md)) runs in S2, before
selection.

**Condition grammar.** A condition may use only:

- `int` / `bool` literals (`3`, `-1`, `True`, `False`);
- a constant name bound by an earlier unconditional (or already selected)
  `from m import X [as Y]`, or `alias.X` / `a.b.X` for an earlier
  `import m [as alias]`;
- comparisons `==`, `!=`, `<`, `<=`, `>`, `>=` (chains included:
  `0 < LEVEL <= 2`);
- `and`, `or`, `not`, and a bare constant (`if FLAG:`).

Calls, arithmetic, `is` / `in`, strings, floats, and names bound any other
way are rejected. Evaluation follows Python exactly: `bool` is an `int`
(`True == 1`), `and`/`or` short-circuit, and the arm is chosen by
truthiness.

**Constants.** A name read by a condition must reach, possibly through a
chain of `from … import` re-exports (§1a, including re-exports that are
themselves conditional), a module variable in its defining module that is
declared `Final`, `Final[int]` or `Final[bool]` (§8) **and** initialized
with a direct `int`/`bool` literal — `X: Final = True`,
`LEVEL: Final[int] = 2`, `NEG: Final = -3`. `LEVEL: Final = 1 + 1`, a
non-`Final` variable, or a `float`/`str` constant is a compile-time error.
For a precompiled library-bundle module the values come from its `.ntpi`
interface
([library-bundles.md](../04-compiler-internals/library-bundles.md)).

**Dead arms.** Untaken arms are removed completely: they contribute no
import-graph edge, no `#include`, no `using` alias and no
`__natpy_init_module__` call, and the modules they name need not exist in
the build. Only their syntax is validated. The selected arm's imports
behave exactly as if they had been written unconditionally, including
§1a re-export, so a symbol bound under the same name in several arms
(`FeatFact` above) resolves to whichever arm was taken. Because CPython
evaluates the same `if` at import time and picks the same arm, fixtures stay
oracle-compatible.

**Pipeline.** S2 validates the block's shape and records each literal
`Final` value on its `ModuleVar`. Selection is its own stage, S2.6
([pipeline.md](../04-compiler-internals/pipeline.md)): after every outline
exists and before the implicit builtins import (S2.5) and the import graph
(S3), each block's condition is evaluated against other modules' outlines,
and the chosen arm's import statements are spliced into the module's AST in
place of the `if` and appended to `ModuleOutline::imports`. From S2.5 on no
stage ever sees the `if`. A condition that needs the selection of a module
still being selected (two modules whose conditions depend on each other's
conditional re-exports) is reported as a cyclic conditional import.

## Open design questions

- **Import cycles and `__natpy_init_module__`** (§6.4) — a circular import
  where both modules' top-level code cross-reads the other before both have
  finished initializing can still observe a partially-initialized module,
  the same hazard CPython itself has for a circular import under the
  equivalent conditions. Not addressed here; see §6.4 for the mechanism.
- **A `Final` field with no assignment anywhere in `__init__`** (§8) is not
  flagged — matches PEP 591's own leniency but is worth revisiting if it
  proves confusing in practice.

Collection-backend layout decisions (`OrderedDict`, `set`, `frozenset`,
`tuple`) live in [collections.md](../02-runtime-library/collections.md)
(core `set`/`frozenset` backing in §7) and
[tuple.md](../02-runtime-library/tuple.md) (core `tuple` backing) for their
runtime-library primitives, and in
[05-stdlib/tuple.md](../05-stdlib/tuple.md) for their stdlib-layer methods —
these remain the canonical homes for those unrelated open questions.

## See also

- [architecture.md](../00-overview/architecture.md) — module output shape and the
  `import` → `#include` path resolution.
- [pipeline.md](../04-compiler-internals/pipeline.md) — the per-module stages
  (S5 body lowering, S6a/S6b emission, S3 import waves) that produce and order
  each module's variable declarations; see §6 above.
- [cli.md](../04-compiler-internals/cli.md) — `-c` / `--emit binary|static|shared|cpp`
  and the `--main` entry module.
- [value-vs-reference.md](../01-type-system/value-vs-reference.md) — `@value_type`
  dataclasses.
- [classes-inheritance.md](../01-type-system/classes-inheritance.md) —
  `staticmethod` / `classmethod` specifics.
