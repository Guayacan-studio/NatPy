# Architecture

> The NatPy compiler pipeline, its output shape, and its dependency on the
> CPython 3.14 AST.

## High-level pipeline

NatPy compiles one or more `.py` modules into C++ in a single pass with the
following stages:

```
  .py source ──► [1. Parse] ──► AST ──► [2. Semantic analysis]
                                          │
                                          ▼
                              [3. Type checking] ──► typed AST
                                          │
                                          ▼
                              [4. Code generation] ──► C++ (.h + .cpp)
                                          │
                                          ▼
                            [5. (External) C++ compiler] ──► native binary
```

This is the conceptual view. The executable algorithm — how these stages are
split into per-module tasks with explicit inputs/outputs, cached and
fingerprinted so unchanged files cost nothing on rebuild, and scheduled in
parallel over the import graph — is specified in
[pipeline.md](../04-compiler-internals/pipeline.md).

### 1. Parse

NatPy parses each `.py` module into a Python Abstract Syntax Tree. Rather than
maintaining its own parser grammar, **NatPy reuses CPython 3.14's parser and
`ast` module** — by default **in-process**, by linking a hand-curated subset
of CPython's own parser/AST C files into the `natpy` binary (the "native
bridge", see [CPython 3.14 AST dependency](#cpython-314-ast-dependency)
below). A `python3`-based **out-of-process fallback** bridge remains available
via `--ast-bridge python`. Either way NatPy accepts exactly the Python 3.14
surface syntax, including the latest pattern-matching, PEP 695 type
parameters, and `match`/`case`.

### 2. Semantic analysis

The AST is walked to build module-level symbol tables, resolve imports, and
attach type annotations to declarations. Decorators (`@dataclass`,
`@value_type`, `@staticmethod`, `@classmethod`, `@overload`) are interpreted
here and folded into the symbol metadata.

### 3. Type checking

Strict static typing is enforced. The checker validates:

- Every variable, parameter, field, and return type is known.
- `None` may only flow through an explicitly nullable type (`T | None`).
- Operations match their dunder signatures (e.g., `__add__(self, other: int)`).
- Value types only inherit from other value types (see
  [modules.md](../03-semantics/modules.md)).

Control-flow type narrowing (`isinstance()`, `is not None`, and the boolean
operators over them) is computed here, typing each narrowed read at its
narrowed type -- see [nullability.md](../01-type-system/nullability.md) §4.

### 4. Code generation

The typed AST is lowered to C++. Each NatPy module becomes a **header / source
pair**:

```
  my_module.py  ──►  my_module.h   (declarations)
              ──►  my_module.cpp   (definitions)
```

Emission follows the contracts documented throughout `docs/`:

- Reference types become `class T : public object` accessed via
  `Ref<T>`.
- Value types become plain `struct T`.
- `import` statements become `#include` directives (see
  [modules.md](../03-semantics/modules.md)).
- Dunder methods become C++ operator overloads (see
  [operators-dunders.md](../03-semantics/operators-dunders.md)).
- Function signatures lower with native C++ default arguments for defaulted
  parameters; the compiler binds positional + keyword arguments into a
  positional C++ call at each call site (see
  [functions-and-calls.md](../03-semantics/functions-and-calls.md)).

### 5. External C++ compilation

NatPy itself stops at producing C++. The resulting `.h` / `.cpp` files are
compiled by an external, standard C++ compiler (e.g. clang, gcc). NatPy emits
C++ that targets the C++ standard library only — no compiler-specific extensions
are required.

## Runtime library

Generated code depends on a small **NatPy runtime library** that provides the
shared infrastructure every program needs:

- `object`, `Ref<T>`, `NullableRef<T>`, `natpy_make_ref` — see
  [memory-model.md](../01-type-system/memory-model.md).
- `StringStorage` — see
  [strings.md](../02-runtime-library/strings.md).
- `ListStorage`/`MapStorage`/`SetStorage`, `Slice`, `natpy_normalize_and_check_index`,
  `PythonHasher`, `PythonEquator` — see
  [collections.md](../02-runtime-library/collections.md).
- The exception hierarchy — see [exceptions.md](../02-runtime-library/exceptions.md).

These reference implementations are documented in full in the runtime-library
section; the generated code is written against them.

<a id="cpython-314-ast-dependency"></a>

## CPython 3.14 AST dependency

NatPy reuses CPython's parser and `ast`
module by default through a **native, in-process bridge**. `natpy` links a
hand-curated subset of CPython 3.14.6's parser/AST C files directly (via an
SCons static library, `natpy_cpython_ast`, built by `builder/scons_main.py`)
and parses in-process; the out-of-process `python3` bridge is retained only
as the `--ast-bridge python` fallback.

**How the native bridge works.** At build time, SCons fetches and extracts the
CPython 3.14.6 source (via
[`builder/cpython_ast_support.py`](https://github.com/guayacan-studio/natpy/blob/main/builder/cpython_ast_support.py), an
idempotent download+extract of python.org's 3.14.6 release tarball, checked against a pinned SHA-256
and invoked from `builder/scons_main.py`) into a per-user local cache,
`~/.cache/natpy/cpython-3.14.6/` by default (override with the
`NATPY_CPYTHON_SOURCE_DIR` environment variable) — deliberately outside the
repo checkout, since a network-mounted CI workspace can silently corrupt
writes under CPython's ~5700-file extract. It is **not** built as CPython —
only a curated subset of its C files is compiled into the
`natpy_cpython_ast` static library, which the `natpy` executable links.
Escape hatch: the `NATPY_SKIP_CPYTHON_FETCH=1` environment variable forces
the fetch to fail instead of reaching the network (useful for an
offline/repo-only build once the source is already cached). The SCons build
does not yet expose a build-time switch to compile only the `python3`
fallback bridge (the `NATPY_NATIVE_AST` compile define is currently
unconditional in `builder/scons_main.py`).

At runtime, the frontend (`src/frontend/parser_native.{h,cpp}`) calls
`natpy_cpython_bootstrap()` (from `src/frontend/cpython_glue/stubs.c`), a lean
interpreter bootstrap — allocator + interned globals + main interpreter +
tstate, deliberately **not** a full CPython/libpython embed — then
`_PyArena_New()` + `_PyParser_ASTFromString()` to obtain a `mod_ty`, and walks
it into the exact same JSON shape the old python bridge emitted.
`natpy::frontend::dump_ast_json_native()` produces that JSON text (both the
success AST JSON and the `{"error":"SyntaxError",...}` shape).
`src/frontend/parser.{h,cpp}` dispatches on an `enum class AstBridge
{ Native, Python }`; the driver passes `config.ast_bridge`.

**Text the native bridge decodes.** Its interpreters run without CPython's
import system, so CPython never gives them a codec state (its
`_PyCodec_InitRegistry()` ends by importing the `encodings` package);
`natpy_cpython_init_interpreter()` (`stubs.c`) installs one in each: the built-in
error handlers and a codec search function that knows no codec. Malformed
source text — bytes that are not UTF-8, a truncated `\x` escape — is a parse
error with CPython's own message, and an encoding declaration (PEP 263) is
honored for the codecs CPython decodes without a lookup: UTF-8
(the default), Latin-1, ASCII, UTF-16 and UTF-32. Any other declared encoding
is a parse error (`unknown encoding: cp1252 (natpy's parser decodes source only
as UTF-8, Latin-1 or ASCII)`), with no line, where CPython would decode it;
the `--ast-bridge python` fallback accepts every codec of the host `python3`.
The file name the parser quotes in messages is decoded from natpy's UTF-8 path
with replacement characters, so no file name can fail it, and `str` values
reach the JSON as their code points, as `json.dump`'s `ensure_ascii` writes
them — a lone surrogate included.

**Warnings and other exceptions.** A source CPython parses with a warning (an
invalid escape such as `"\d"`, `0x1for x in y`) parses: both bridges ignore
warnings, since neither has a place to show one. An exception that is no
`SyntaxError` (`MemoryError` for source nested too deep) is reported as a parse
error by its type and text.

**The `python3` fallback bridge.** When `--ast-bridge python` is selected (or
when built with `-DNATPY_NATIVE_AST=OFF`), `natpy` shells out to a `python3`
interpreter on the host, running a small stdlib-only script
(`tools/natpy_ast_dump.py`) that calls `ast.parse()` and serializes the tree to
JSON on stdout; `src/frontend/parser_subprocess.{h,cpp}` reads that JSON back
in-process. This is the fallback path.

In both cases NatPy does not link against `libpython`, does not embed the
CPython interpreter loop, and does not ship a Python VM. The native bridge is
the default precisely because it removes the dependence on a host `python3`
for parsing and pins the version (CPython 3.14.6) rather than whatever
interpreter happens to be on `PATH`.

Vendoring the entire CPython 3.14 source tree and compiling it is not viable:
CPython's AST nodes are `PyObject`-based (identifiers/strings are interned
`PyUnicodeObject`s, node arenas are allocated through `PyArena`/`obmalloc`),
and `Parser/pegen.c` / `Python/ast.c` call `_PyThreadState_GET()` /
`_PyInterpreterState_GET()` directly in the parsing hot path — the parser is
not separable from a live, initialized CPython object system. The native
bridge links only the curated parser/AST subset and provides just enough
interpreter bootstrap (`natpy_cpython_bootstrap()`) to make that subset work,
without pulling in the full interpreter loop or `libpython`.

Rationale:

- Python's grammar evolves; reusing CPython's own parser/`ast` means NatPy
  never has to reimplement or chase language syntax changes.
- The `ast` node shape is stable, well-documented, and complete.
- The native bridge pins the exact CPython version (3.14.6) and drops the
  host-`python3` parsing dependency.
- No static/dynamic linkage to `libpython`, no in-process interpreter loop
  beyond the curated parser bootstrap.

Trade-off: the `natpy` binary embeds a
fixed CPython-3.14.6-derived parser, so the accepted syntax is locked to that
version until the vendored subset is upgraded. The `--ast-bridge python`
fallback exists for cases where an in-process parse is undesirable, at the
cost of reintroducing the host-`python3` dependency for that invocation. An identifier with characters outside ASCII
needs it too: CPython normalizes such a name with `unicodedata`, which the vendored subset leaves out, so the native
bridge rejects it with a diagnostic that says so.

## Module output shape

```
project/
├── core_math.py        ─► core_math.h,  core_math.cpp
├── security/
│   └── auth.py         ─► security/auth.h, security/auth.cpp
└── main.py             ─► main.h,  main.cpp
```

Each generated `.h` / `.cpp` pair wraps its entire content in
`namespace NatPy::<module> { ... }` (so a module `security.auth` lives in
`NatPy::security::auth`). Imports translate to standard `#include` of the
target module header, plus per-symbol type aliases for `from ... import`
(never `using namespace`). For example, `import core_math` and
`from security.auth import TokenManager` in a module become:

```cpp
#include "core_math.h"
#include "security/auth.h"
using TokenManager = NatPy::security::auth::TokenManager;
```

See [modules.md](../03-semantics/modules.md) for the full import / namespace
mapping.

## Open design questions

(none remaining in this document)

## See also

- [design-goals.md](design-goals.md)
- [modules.md](../03-semantics/modules.md)
- [pipeline.md](../04-compiler-internals/pipeline.md) — the incremental,
  parallel, cached execution of this pipeline.
