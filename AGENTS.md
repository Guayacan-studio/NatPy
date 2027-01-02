# AGENTS.md

Instructions for AI coding agents (and human contributors) working on the
**NatPy** compiler.

## What this project is

**NatPy** is a C++ compiler that transpiles statically-typed Python modules
(`.py`) into idiomatic C++ (`.h` + `.cpp`) pairs, targeting native performance
via an intrusive reference-counting memory model.

- Mission: keep Python's *observable* expression semantics while replacing the
  dynamic runtime with a strictly-typed, hardware-direct C++ runtime.
- Trade-off: drops runtime compatibility with CPython in exchange for
  ahead-of-time compiled code. No, it is **not** CPython; it does **not** link
  against `libpython`; it does **not** ship a Python VM.
- Stdlib: `runtime/python/natpy_stdlib/` is compiled by `natpy` itself, once,
  into an ordinary `.natpylib` library bundle (one per build flavor) that every
  build implicitly registers as its lowest-priority library root — see
  [module-resolution.md](docs/05-stdlib/module-resolution.md) and
  [library-bundles.md](docs/04-compiler-internals/library-bundles.md) §4a.
- Source-level dependency: `natpy` parses `.py` source **in-process** by
  linking a hand-curated subset of CPython 3.14.6's parser/AST C files (the
  "native bridge", see [architecture.md](docs/00-overview/architecture.md#cpython-314-ast-dependency)).
  The CPython source is fetched at build time from python.org, checked against a pinned SHA-256 like every
  other download of the build (`builder/fetch_support.py`), into a local per-user cache
  (`~/.cache/natpy/cpython-3.14.6/`, override via `NATPY_CPYTHON_SOURCE_DIR`
  — kept off the repo checkout because some CI workers run their workspace
  off a network-mounted share that corrupts writes under CPython's ~5700-file
  extract, see `builder/cpython_ast_support.py`) and compiled into the
  `natpy_cpython_ast` static library that `natpy` links; it is **not** built as CPython and NatPy
  does not link against `libpython` or ship a Python VM. An out-of-process
  host `python3` `ast` module bridge (`tools/natpy_ast_dump.py`) remains as
  the `--ast-bridge python` fallback (and the test oracle still runs a host
  `python3`). Because parsing is in-process, a `python3` install is **not
  required** on a machine running `natpy` for parsing — a host `python3` is
  used only by the `--ast-bridge python` fallback and by the test oracle.
- Projects and distribution: a NatPy project is configured in the standard
  `pyproject.toml` (`[tool.natpy]` plus one `[tool.natpy.variants.<name>]`
  recipe per target) — see [project-config.md](docs/04-compiler-internals/project-config.md);
  the classic command line stays what every variant lowers to. Compiled
  libraries, the stdlib and the compiler ship as Python wheels fetched with
  `uv` — see [wheel-distribution.md](docs/04-compiler-internals/wheel-distribution.md);
  a library's `docs`/`assets` (and NatPy's own manual and spec) install as
  `<venv>/lib/natpy/{docs,assets}/<dist>/`, listed by `natpy --list-docs`.
  `pyproject.toml` is read through the `third_party/tomlplusplus` submodule.
  The repository root has no `pyproject.toml` of its own, on purpose.
- Individual tests are time-consuming, so always gather multiple tests in single 
  fixture sharing concept, topic or feature under test.

## Repository layout

```
NatPy/
├── docs/           # Authoritative engineering specification (read this first)
├── src/            # the compiler, one directory per pipeline concern (see project-layout.md)
├── runtime/        # the NatPy runtime library + Python stdlib layer + CPython compat shim
├── third_party/    # vendored dependencies -- the sgcl/ and tomlplusplus/ git submodules
│                   #   + the build-time-fetched, gitignored cpython-3.14.6/ source
├── tests/          # the fixture battery + harness (see testing.md)
├── bench/          # programs measured against CPython (testing.md §10)
├── tools/          # dev utilities (natpy_ast_dump.py -- the python-fallback bridge script)
├── builder/        # the SCons build system (model.py/scons_main.py + toolchain/stdlib/packaging support)
└── .git/           # git metadata
```

`docs/` is authoritative — when code and spec disagree, fix whichever one is
wrong rather than assuming the code is the source of truth.

## Authoritative documentation: `docs/`

If you (or any agent) are making non-trivial changes, **read `docs/` first** —
it is the contract/spec. Thus, if you are making changes that affect the behavior or structure of
the system, ensure they align with the specifications in `docs/`.

The document map:

### Overview
- [`docs/00-overview/design-goals.md`](docs/00-overview/design-goals.md) —
  mission, what is kept / dropped from Python, performance thesis.
- [`docs/00-overview/architecture.md`](docs/00-overview/architecture.md) —
  compiler pipeline (parse → AST → type-check → codegen → C++ output) and the
  CPython 3.14 AST submodule.

### Type system
- [`docs/01-type-system/memory-model.md`](docs/01-type-system/memory-model.md) —
  `object`, `Ref<T>`, `natpy_make_ref`, `Boxed<T>` boxing — SGCL-backed garbage
  collection by default, intrusive atomic refcounting via `--no-gc`.
- [`docs/01-type-system/value-vs-reference.md`](docs/01-type-system/value-vs-reference.md) —
  value types vs reference types, `@value_type` dataclasses, `std::optional`, boxing to `object`, argument-passing rules.
- [`docs/01-type-system/nullability.md`](docs/01-type-system/nullability.md) —
  non-nullable by default, `NullableRef<T>`, control-flow type narrowing,
  `None`.
- [`docs/01-type-system/classes-inheritance.md`](docs/01-type-system/classes-inheritance.md) —
  one stateful (primary) base inherited non-virtually plus any number of
  stateless bases (interfaces, field-less mixins) inherited virtually (§1a),
  virtual inheritance of `object`, `@dataclass`, `@classmethod`, `@staticmethod`.
- [`docs/01-type-system/runtime-type-info.md`](docs/01-type-system/runtime-type-info.md) —
  NTI, the RTTI-free runtime type metadata behind `isinstance`, narrowing,
  `cast`, unboxing and `type(x)`: constexpr 64-bit type ids, a per-class
  `TypeInfo` (primary-chain display + slot-hashed interface table, deltas bound
  lazily from a complete object), O(1) lookups against immediates, uint64
  process-registry keys, `-fno-rtti` in every NatPy TU on every C++ runtime.
- [`docs/01-type-system/unions.md`](docs/01-type-system/unions.md) —
  `A | B` unions as compile-time overload sugar: legal only in a parameter
  annotation, cartesian expansion into C++ overloads, `None` propagation,
  first-match call-site selection, `SupportsIndex`, `@overload`, Callable
  capture of an overload set.
- [`docs/01-type-system/generics.md`](docs/01-type-system/generics.md) —
  PEP 695 `class Box[T]` / generic functions as real C++ templates; §3 what a
  generic body may do with its own type parameters (unbounded = object-like,
  nominal and structural `Protocol` bounds, constraint sets) and §7 the
  `T | None` nullability algebra (`Nullable<T>`, collapse).
- [`docs/01-type-system/dataclasses.md`](docs/01-type-system/dataclasses.md) —
  the `dataclasses` functions beyond `@dataclass` itself (`is_dataclass`,
  `astuple`, `asdict`, `replace`), the shared field-order walk, field
  defaults (`dataclasses.field(...)`), `__post_init__` and `init=False` fields.
- [`docs/01-type-system/primitives.md`](docs/01-type-system/primitives.md) —
  the Cython-style escape hatch: `cython.*`/`cython.libcpp.*` types mapped
  straight to raw C++ primitives and `std::` containers, with no wrapper.

### Runtime library
- [`docs/02-runtime-library/strings.md`](docs/02-runtime-library/strings.md) —
  `str` as a real stdlib-compiled class (`builtins::str`) over the UTF-8
  `StringStorage` core, structural equality, concatenation.
- [`docs/02-runtime-library/collections.md`](docs/02-runtime-library/collections.md) —
  `list` / `dict` / `OrderedDict`, negative indexing, slicing, hashing,
  iteration; §7 the `set` / `frozenset` `std::unordered_set` core; §10
  container displays (evaluation order, `self` elements, PEP 448 unpacking).
- [`docs/02-runtime-library/tuple.md`](docs/02-runtime-library/tuple.md) —
  `tuple`'s core: `std::tuple<T0,...,Tn>` backing, per-shape codegen
  synthesis, immutability, structural equality, hashing, and the
  indexing/`len`/iteration primitives — as fundamental to the language as
  `list`/`dict`/`str`; §6 the homogeneous variable-length `tuple[T, ...]`
  (stdlib `_VarTuple[T]`, converted to from fixed tuples at typed slots).
- [`docs/02-runtime-library/exceptions.md`](docs/02-runtime-library/exceptions.md) —
  `try` / `except` / `finally` → `try` / `catch` (catch-all wrapper + jump
  dispatch for `finally`), exception hierarchy.

### Semantics
- [`docs/03-semantics/operators-dunders.md`](docs/03-semantics/operators-dunders.md) —
  dunder → C++ operator matrix, reflected operators, augmented assignment,
  division, subscripting, dataclass equality.
- [`docs/03-semantics/dunder-methods.md`](docs/03-semantics/dunder-methods.md) —
  the full dunder-method specification for every category CPython recognizes
  (construction/lifecycle, conversion, containers, iteration, `with`/context
  managers, callables, ...), including dunders with no prior spec home
  (`__bool__`, `__delitem__`, generic `__len__`/`__contains__` dispatch,
  `with`/`__enter__`/`__exit__`), the dunders excluded from the language
  because they need dynamic/reflective behavior NatPy's static model can't
  provide (descriptors, `__getattr__`/`__setattr__`, pickle/copy, generics
  introspection), and where those of async and pattern matching are specified.
- [`docs/03-semantics/control-flow.md`](docs/03-semantics/control-flow.md) —
  range-based `for` loops, by-value-only lambda/closure capture (mutate-
  after-capture and self-recursive nested closures are compile errors),
  nested `def`, list/dict/set comprehensions, and function-scoped locals,
  the walrus and loop/`try` `else:` clauses across C++ block scopes.
- [`docs/03-semantics/async.md`](docs/03-semantics/async.md) —
  `async`/`await` and `asyncio`: the rewriting before S2 (`src/frontend/desugar_async.cpp`), the two C++ functions of an
  `async def` (`src/codegen/coroutine_bodies.h`), the coroutines and their driver (`natpy_rt/async.h`, outside
  `natpy.h` and the PCH), async generators, the event loop in CPython's order, `gather` typed by its arguments, cancellation,
  threads, and `loop.run_hosted` for user interfaces and the browser.
- [`docs/03-semantics/concurrency.md`](docs/03-semantics/concurrency.md) —
  native OS threads (`threading.Thread` → `std::thread`; `Lock`/`RLock`/
  `Event`/`Condition`/`Semaphore`/`Barrier` → the matching C++ primitives),
  `concurrent.futures.ThreadPoolExecutor` over a native worker pool, no GIL
  (a deviation from CPython), GC/refcount thread-safety, daemon-thread exit
  semantics, and what parallelises well (§7).
- [`docs/03-semantics/modules.md`](docs/03-semantics/modules.md) —
  `import` → `#include`, value-type inheritance rules; §9 compile-time
  conditional imports (`if`/`else` import blocks selected from imported
  int/bool `Final` literal constants).
- [`docs/03-semantics/functions-and-calls.md`](docs/03-semantics/functions-and-calls.md) —
  signature emission; positional + keyword call-site argument binding; native
  C++ default arguments for Python param defaults; `self`/`cls`/`@staticmethod`/
  `@classmethod` dispatch; `functools.partial` lowered to a call-site closure.
- [`docs/03-semantics/function-decorators.md`](docs/03-semantics/function-decorators.md) —
  user-defined `@decorator` functions as compile-time, statically-validated
  transformations: the two accepted decorator shapes, mandatory
  `functools.wraps`, generic wrapper-template emission.
- [`docs/03-semantics/literal-string.md`](docs/03-semantics/literal-string.md) —
  `typing.LiteralString` (PEP 675) as a compile-time-only call-site check.
- [`docs/03-semantics/type-aliases.md`](docs/03-semantics/type-aliases.md) —
  PEP 695 `type X = ...` as a pure compile-time substitution (no runtime type
  object), alias-of-alias chains, same-module-only scope.
- [`docs/03-semantics/pattern-matching.md`](docs/03-semantics/pattern-matching.md) —
  `match`/`case` as the `if`/`elif` chain it means, written between S4 and S5
  (`src/sema/match_lowering.cpp`): every pattern of Python 3.14, `__match_args__`, narrowing, captures as function
  locals (§8), exhaustiveness and `typing.assert_never` (§9), what it costs (§10).
- [`docs/03-semantics/generic-variance.md`](docs/03-semantics/generic-variance.md) —
  declaration-site generic variance, inferred (never declared) from how a
  class's own body uses its type parameters, mirroring real mypy's PEP 695
  inference; `Iterable`/`Iterator`/`Sequence`/`Mapping` infer non-invariant
  and get a fully automatic, compiler-synthesized runtime view for the
  coercion (no hand-written adapter or naming convention), `list`/`dict`/
  every mutable pre-existing generic stays invariant. Also covers genuine
  contravariance (`Sink[T]`, `io.Writer[T]`) and mixed `in K, out V`
  contracts (`Mapping[K, V]`, a user `Lookup[K, V]`) inferred and
  view-synthesized by the identical mechanism, plus join/meet type
  reconciliation, `Callable`-to-`Callable` variance, and the static-only
  `cast`/`isinstance` rule (§10, "Deliberate deviations" below).

### Compiler internals
- [`docs/04-compiler-internals/pipeline.md`](docs/04-compiler-internals/pipeline.md) —
  the compiler's general algorithm: per-module stages (parse → outline →
  import graph → interface resolution → body check → emission), the
  ModuleOutline / ResolvedInterface artifacts, fingerprint-based caching with
  early cutoff, and the parallel task queue. Import cycles are rejected in v1.
- [`docs/04-compiler-internals/cli.md`](docs/04-compiler-internals/cli.md) —
  the `natpy` CLI: `-c` (emit C++ only), `-o`, `--check`, `--emit`,
  `--emit-vcxproj`, `-j`, cache flags, native-source and library-search flags,
  project mode (`--project`/`--variant`/`--list-variants`), exit codes,
  environment variables, and the JSON diagnostic schema.
- [`docs/04-compiler-internals/project-config.md`](docs/04-compiler-internals/project-config.md) —
  project mode: `pyproject.toml` `[project]` + `[tool.natpy]` + per-target
  `[tool.natpy.variants.<name>]` recipes (key reference, layers and
  interpolation, `env-script`/`vcvars`/`env`), published and inheritable
  target recipes (`[tool.natpy.recipes]`, `recipe = "natpy-stdlib:ios-arm64"`),
  their lowering to classic child invocations, native sources
  (C/C++/Objective-C/Objective-C++), `--list-variants`, virtual-environment
  checks, `config`-stage errors.
- [`docs/04-compiler-internals/visual-studio.md`](docs/04-compiler-internals/visual-studio.md) —
  `--emit-vcxproj`: a Visual Studio 2022/2026 project instead of a build, carrying the MSVC
  command line as MSBuild properties (one configuration per MSVC variant, GDK `Gaming.*`
  platforms, `#line`-mapped `.py` debugging, regeneration before every build).
- [`docs/04-compiler-internals/wheel-distribution.md`](docs/04-compiler-internals/wheel-distribution.md) —
  libraries, the stdlib and the compiler as Python wheels on a `uv`
  registry: `py3-none-any` payload + umbrella wheels with per-target extras
  (not platform tags, fat wheels or per-target indexes), naming/versions,
  wheel and venv layouts, uv and registry setup, the CI flow.
- [`docs/04-compiler-internals/local-wheels.md`](docs/04-compiler-internals/local-wheels.md) —
  trying a compiler/stdlib/library change in a consuming project before any
  release: `tools/local_wheels.py` builds the wheels here and installs them over
  the registry's in the project's venv (`uv run --no-sync`).
- [`docs/04-compiler-internals/project-layout.md`](docs/04-compiler-internals/project-layout.md) —
  the compiler source/config tree and the cross-platform build (macOS Apple
  Clang, Windows LLVM-mingw clang/MSVC, Linux clang) via SCons (`builder/`).
- [`docs/04-compiler-internals/testing.md`](docs/04-compiler-internals/testing.md) —
  the `tests/` battery and harness: fixtures are self-checking (`assert`) and
  differential-tested against CPython (they import `value_type` from the
  `runtime/python/natpy` shim, `cast` from real `typing`, and use `-> None`,
  never `void`); the C++ unit tests check through the always-on
  `NATPY_CHECK` macros of `tests/unit/test_check.h`, never `assert`; §11 the coverage gate, its figure
  and badge, and the rule for unreachable code.
- [`docs/04-compiler-internals/library-bundles.md`](docs/04-compiler-internals/library-bundles.md) —
  the `.natpylib` precompiled library bundle format (a directory named
  `<name>-<version>+<flavor>.natpylib`; manifest v2, derived flavor ids,
  link-time compatibility rules) that the stdlib itself and any NatPy
  project ship in — headers, serialized interface metadata and
  per-target/per-backend archives — for another project to `import` and
  link without the producer's `.py` source or re-emitting C++; searching
  installed bundles (`--lib-search`/`--venv`) and their link order.
- [`docs/04-compiler-internals/shared-libraries.md`](docs/04-compiler-internals/shared-libraries.md) —
  shared libraries (`.so`/`.dylib`/`.dll`) and the shared stdlib flavors: the invariants that keep one
  runtime across images (the `builtins` owner holds all runtime/SGCL state, registry-backed identity
  under 64-bit keys, exception typeinfo across images, one linkage per link, no unloading, explicit process init/shutdown), the per-toolchain
  guarantees the cross-image probe checks, `--linkage shared` builds and their deployment, the
  C entry points and `--host-flags` for C/C++ hosts, iOS frameworks and Xbox DLLs.
- [`docs/04-compiler-internals/packaging.md`](docs/04-compiler-internals/packaging.md) —
  turning a tagged release into the Windows zip, the macOS `.dmg` and the
  compiler/stdlib wheels.
- [`docs/04-compiler-internals/noexcept-inference.md`](docs/04-compiler-internals/noexcept-inference.md) —
  the S5.7 pass that proves which functions cannot exit through an exception and emits C++
  `noexcept` on the non-overridable ones, the noexcept-by-default getter contract, the
  per-node facts S5.5's exception edges read, `-f[no-]noexcept-inference`.
- [`docs/04-compiler-internals/conversion-ir.md`](docs/04-compiler-internals/conversion-ir.md) —
  the typed IR's explicit conversion chain from a value's type to its slot's, decided by the checker and only
  spelled by codegen, and the check that every chain ends at its slot (`NATPY_VERIFY_IR`, on in the harness).
- [`docs/04-compiler-internals/operator-ir.md`](docs/04-compiler-internals/operator-ir.md) —
  how each operator computes and compares: one rule decided in `src/sema/operator_rules.cpp`, judged by the analyses and
  only spelled by codegen. §4: what an `int` local can hold where it is read
  (S5.10), by which `a + b` is emitted for the wrapping `natpy_iadd(a, b)`.
- [`docs/04-compiler-internals/ownership-ir.md`](docs/04-compiler-internals/ownership-ir.md) —
  who owns a value in the typed IR: moves, borrows, pins, what an expression does with its operands (S5.9) and the form
  of every temporary, decided before S6 writes and never from emitted text, plus their check.
- [`docs/04-compiler-internals/refcount-elision.md`](docs/04-compiler-internals/refcount-elision.md) —
  the S5.5 ownership/borrow analysis: `std::move` at last use, non-owning
  parameters and borrowed local aliases, `-f[no-]refcount-opt`.
- [`docs/04-compiler-internals/store-effects.md`](docs/04-compiler-internals/store-effects.md) —
  the S5.8 pass: which fields / module variables a call may store, and the field and module-variable
  reads held through an owning copy because their own expression may release them.
- [`docs/04-compiler-internals/class-cycles.md`](docs/04-compiler-internals/class-cycles.md) —
  which classes' instances can be part of a reference cycle, from their field types, in a program and in a library whose
  classes others extend; reported by `--verbose`, used by nothing yet.
- [`docs/04-compiler-internals/known-gaps.md`](docs/04-compiler-internals/known-gaps.md) —
  living list of what NatPy gets wrong and has no fix yet, each with a failing
  sample and its workaround (not normative).
- [`docs/04-compiler-internals/cpp-glue.md`](docs/04-compiler-internals/cpp-glue.md) —
  the `@__cpp_include__`/`__emit_cpp__`/`@__inline__`/`@__noexcept__`/
  `@__opaque_body__`/`@__instantiate__` compiler primitives that let stdlib Python code bridge into hand-written
  C++ (RT storage classes, `noexcept`/`inline`), and the `likely()`/`unlikely()` branch hints
  (`if unlikely(x < 0):` -> C++20 `[[unlikely]]`, the identity under CPython) — the mechanism behind
  keeping `runtime/include/natpy_rt/` a thin generic layer and
  `runtime/python/natpy_stdlib/` the source of Python-shaped type behavior.
  Deliberately meant to stay rare; its "Current design" section says what is
  still unsupported (no opaque C++ base classes).

### Standard library
- [`docs/05-stdlib/overview.md`](docs/05-stdlib/overview.md) — why a
  self-hosted Python stdlib layer exists distinct from the hand-written C++
  runtime library, and the "NatPy-Python first, C++ primitive only when
  justified" rubric.
- [`docs/05-stdlib/module-resolution.md`](docs/05-stdlib/module-resolution.md) —
  the stdlib as a `.natpylib` library bundle: the implicit, lowest-priority
  library root, where it is found (search directories, a virtual
  environment, the fixed directory), derived flavor selection and the
  version check, interface-only runs, `--no-stdlib`.
- [`docs/05-stdlib/scope-triage.md`](docs/05-stdlib/scope-triage.md) — what
  of CPython's builtins and `Lib/` NatPy provides, what it leaves out and why, and what to use instead. A module's own docstring says what it covers and where it differs.
- [`docs/05-stdlib/tuple.md`](docs/05-stdlib/tuple.md) — `tuple`'s
  stdlib-layer methods (`count`/`index`), written as ordinary stdlib Python
  over the core specified in
  [`docs/02-runtime-library/tuple.md`](docs/02-runtime-library/tuple.md).
- [`docs/05-stdlib/builtins.md`](docs/05-stdlib/builtins.md) — the
  `builtins` module: the implicit-import mechanism, the self-hosted
  exception subclass hierarchy built on the eight runtime-library
  primitives, and the eleven `Sequence[T]`-based sequence-consuming
  functions.

### Codegen reference
- [`docs/99-codegen-reference/mapping-tables.md`](docs/99-codegen-reference/mapping-tables.md) —
  consolidated quick-reference tables for every Python → C++ transform.

For a quick lookup while implementing, jump to `99-codegen-reference/mapping-tables.md`.

## Conventions for agents working here

1. **Read the spec.** Do not invent language semantics; every Python → C++
   transform is documented under `docs/`. The C++ reference implementations
   inside those documents are the runtime-library contract — use them
   verbatim or with documented deviations.
2. **Generate C++20+ that targets the C++ standard library only.** No
   compiler-specific extensions required. (Raised from an original C++17
   baseline: coroutines for generators, concepts, and a defaulted
   `operator<=>` for compiled enums all require C++20.)
3. **Preserve observability rules:** `str ==` compares content; mutable class
   instances compare by identity; `==` + `!=` short-circuit on pointer
   identity; collections dispatch via `PythonHasher` / `PythonEquator`.
4. **Strict static typing.** No implicit `None`. `T | None` is required to
   accept `None`. Control-flow narrowing produces shadow `Ref<T>` variables.
5. **Out-of-bounds subscripts throw a real `IndexError`** (surfaced through
   `natpy_normalize_and_check_index`, an ordinary `Exception` subclass — no bare
   std:: exception type stands in for it).
6. **Slicing uses the `Slice` value type** with `std::optional<int64_t>`
   fields; never raw pointer arithmetic.
7. **Modules emit `#include "path/to/ModuleName.h"`** and wrap their content in
   `namespace NatPy::<module> { ... }`. The directory layout matches the Python
   package layout, with one wrinkle: a root-level module (no dots in its
   dotted name, e.g. `string`, `main`) is emitted as `<name>/__init__.h` /
   `.cpp` — wrapped in its own directory — rather than a bare `<name>.h`
   sitting directly in `out_dir`; a nested module (`a.b.c`) stays a plain
   leaf file at `a/b/c.h` (see `module_header_relpath()`,
   `src/codegen/type_mapping.cpp`). This keeps every root-level name —
   where a real C-standard-header-name collision could happen, since
   that's where NatPy's own stdlib module names live (`string`, `math`,
   `types`, ...) — out of any directory that could ever appear on an
   angle-bracket search path, which is what lets a cross-module import
   resolve via a plain `-I`/`/I` (backend_settings.cpp) on every
   backend uniformly, MSVC included (MSVC's `/I` has no quote-only mode,
   unlike Clang/GCC's `-iquote`). `import m` emits only the include;
   `from m import S` emits the include plus a per-symbol alias
   `using S = NatPy::m::S;`. The compiler never emits a bare
   `using namespace NatPy::...`. A generated header may instead
   *forward-declare* an imported class it only refers to (`Ref<>`/
   `NullableRef<>` in a field, signature or module variable) and leave its
   header out, the class's constructor and destructor then living in the
   `.cpp` (`-f[no-]forward-decl-imports`, `src/codegen/header_deps.cpp`,
   modules.md §1): every `.cpp` includes what its typed IR needs itself, so
   never rely on a header's transitive includes.
8. **Every C++ compiler error on emitted code is a NatPy bug.** An ill-typed
   program must be rejected by the checker (S5) with a NatPy diagnostic, and a
   well-typed one must emit valid C++ -- a backend error is never an
   acceptable way to reject a program, and never something to work around in
   a test fixture (pipeline.md S5).
9. **Every doc with unresolved questions ends with an `Open design questions`
   section.** When making a change that would affect one of those questions,
   either resolve it explicitly in the doc or call it out in the change
   description.
10. **Runtime free functions/function templates in `NatPy::rt` are `natpy_`-prefixed.**
   Emitted template bodies call user functions unqualified, so any unprefixed runtime
   helper found by argument-dependent lookup (`unwrap`, `box`, `make_ref`, ...) could
   outrank a user function of the same name. Member functions, types, concepts and
   operators keep their names.
11. **Never decide that something is stale by looking at mtime.** A checkout, a
   copy or a network share rewrites timestamps without changing a byte, and an
   edit can leave an older one behind. A freshness decision (the PCH, a cache
   entry, a bundle, a generated file) compares a fingerprint of the inputs'
   *content* recorded when the artifact was built with the current one; when a
   downstream tool validates by mtime itself, keep mtimes out of its check and
   rely on the fingerprint (Clang: a PCH built with `-fno-pch-timestamp`).
   Leaving a file untouched when its bytes are unchanged (`update_file`)
   is fine: it avoids touching, it does not decide anything.
12. **Narrow strings are UTF-8 on every platform** -- arguments, paths,
   environment values, diagnostics, JSON. On Windows `natpy.exe` and the C++
   unit tests embed `src/natpy.manifest` (UTF-8 as the active code page, from
   Windows 10 version 1903), so `main`'s argv, `getenv` and `std::filesystem`'s
   narrow conversions agree with that; never convert through the ANSI code
   page. Only `src/backend/process.cpp` turns strings into UTF-16 (command
   lines, environment blocks, MSVC-style response files). `cl.exe` reads
   natpy's own sources in the ANSI code page, so a non-ASCII string literal
   there is spelled with `\U0000XXXX` escapes
   (docs/04-compiler-internals/project-layout.md §4, "Text encoding").

## Build / runtime-library expectations

The compiler is expected to emit code that depends on a small **NatPy runtime
library** spelled out in `docs/`. The concrete names and signatures (carry
these into the implementation):

- The memory-model backend is selected by the `--no-gc` CLI flag, not by
  codegen: the default is SGCL (a concurrent mark-and-sweep collector,
  vendored as the `third_party/sgcl` git submodule); `--no-gc` selects the
  original intrusive-refcounting design instead. Both expose the identical
  names/signatures below — see `docs/01-type-system/memory-model.md`.
  SGCL's own contract is `third_party/sgcl/SPEC.md`; the runtime uses nothing
  outside its surface.

- The **refcount-elision pass** (S5.5,
  `docs/04-compiler-internals/refcount-elision.md`, on by default,
  `-fno-refcount-opt` to disable) lowers away most handle traffic
  statically: `std::move` at a value's last use, non-owning `T*` parameters
  where a free function or `@staticmethod` only reads its argument, and bare
  `T*` aliases for locals that only borrow a longer-lived value (a parameter,
  or a list element read inside a loop that cannot change any list, whose
  storage and length are then read once and whose provably in-range indices
  skip the bounds check). Such a frozen region (a `for` or a `while`) also
  hoists the `bytes`/`bytearray`/`array` locals and field-chain sequences it
  indexes, dispatches an `array` on its typecode once, proves an affine index
  (`d[i*12 + k]`) with one guard at entry, and may call loop-safe functions
  (`ResolvedFunction::loop_safe`, `.ntpi` format 35). CFG + pruned
  SSA + liveness + escape analysis in `src/analysis/`; the `.ntpi`
  carries `ParamOwnership` and `fp_iface` folds it in. Emitted `.h`/`.cpp`
  stay byte-identical across backends; soundness is judged at the `--no-gc`
  bar.

- **Noexcept inference** (S5.7, `docs/04-compiler-internals/noexcept-inference.md`, on by
  default, `-fno-noexcept-inference` to disable) runs before S5.5: a whitelist classifier over
  each typed body (anything unproven may throw) plus a per-module greatest fixpoint over call
  facts the checker records (`TypedAnnotations::callee`). Non-overridable functions proven
  nothrow get C++ `noexcept`; `ResolvedFunction::nothrow` and friends cross modules in `.ntpi`
  format 28+. It also stamps `TypedAnnotations::may_throw` for S5.5's exception edges and checks
  the getter contract. Allocation failure is fatal, so the output is backend-independent.

- **NTI, no C++ RTTI** (`docs/01-type-system/runtime-type-info.md`): generated
  code, the runtime and the stdlib never use `dynamic_cast`, `typeid` or
  `std::type_index`, and every NatPy TU compiles with `-fno-rtti` / `/GR-`;
  `-f[no-]rtti` decides only the extra native sources. A `raise` throws only the
  RTTI-free `NatpyThrown` carrier, and an `except` is an NTI test after
  `catch (NatpyThrown&)` / `catch (...)` (`docs/02-runtime-library/exceptions.md`
  §2). C++ library exceptions are classified by the `builtins` owner
  (`natpy_rt/detail/foreign_impl.h`): on libc++ it walks the thrown type's bases
  by mangled name through the C++ ABI, since no-RTTI TUs where typeinfo compares
  by address hide the library's exception typeinfo behind local copies
  (exceptions.md §7). Only it may look at a C++ library class; everything else
  catches `...` and calls `natpy_translate_foreign()`.
  The no-RTTI builds and `test_no_rtti_lint_e2e.py` enforce it. Every class body declares its NTI identity
  (`NATPY_RT_TYPE_INFO(C)` or `NATPY_RT_TYPE_SELF(C)`, `natpy_type_id`,
  `natpy_primary`, `natpy_bases`, `natpy_qualname`); a hand-written runtime class
  that derives from `object` must do the same, or `natpy_type_id_v` refuses it at
  compile time. `Callable[...]` is
  `NatPy::rt::Function<Sig>` (`natpy_rt/function.h`), never a bare
  `std::function`: it records the identity `==`/`hash`/`atexit.unregister` use,
  which a `std::function` could only reveal through RTTI (`target<T>()`).

### S7 build optimizations (PCH + ccache)

*Precompiled header (PCH).* The driver builds one backend-specific PCH per
project (`.pch` for Clang, `.gch` for GCC) from a wrapper that includes
`natpy_rt/natpy.h` — the runtime prelude, and deliberately *not* every
stdlib module header (no umbrella header exists): a PCH is deserialized in
full by every TU using it, so precompiling all stdlib modules made a module
that imports only `builtins` pay for all of them, measurably slower than
using no PCH at all. Clang is passed `-include-pch <path>` explicitly; it
does not auto-discover a `.pch`/`.gch` sibling from `-include <header>` the
way GCC does. No PCH is shipped or reused across machines — a PCH is only
valid for a TU built with a matching target and flags. The wrapper embeds a
compile-flag fingerprint (`// flags: <hash>`). Whether a PCH built earlier is
reused is decided by content, never by mtime (`pch_fingerprint`,
`src/driver/pch_freshness.h`): a hash of the wrapper text, the compiler and
every runtime (`natpy_rt/`) and SGCL header is recorded next to the PCH
(`<pch>.fingerprint`) and compared on the next run, and Clang's PCH is
built with `-Xclang -fno-pch-timestamp`, because a checkout that rewrites unchanged
headers changes their mtimes; Clang then compares sizes only, so the fingerprint is the
one guard against an edit that keeps a header's size. The natpy version
is not an input (the wrapper does not name it; the PCH's command line is
fingerprinted instead), so a release that compiles the same PCH reuses it. The PCH
therefore regenerates when a header's content, the compiler or
`-O`/`-g`/`-flto`/`--no-gc`/`-D`/`--include-dir`/`--ccflags`/`--cxxflags`/`--windows-toolchain`
or a compile setting a linked library bundle exports (its `ccflags`, `defines` or `include_dirs`
after expansion from the environment) change; `--rebuild-pch` forces it.

*The stdlib is a library bundle, not recompiled per project.* The stdlib is
built once (`natpy --emit library --no-stdlib --lib-name natpy_stdlib …`,
driven by SCons per backend and merged with `natpy --bundle-merge`) into an
ordinary `.natpylib`, one per **flavor** (`o0`, `o3-lto`, `os`, `os-lto`, …; id derived from
`-O`/`-flto`/`-fsanitize=`/`--linkage`, `-g` excluded; a release publishes the four named ones in NatPy's package index for Windows (LLVM-mingw), macOS, Linux x86_64, iOS, Android and the browser; no console, clang-cl or MSVC flavor is published, their recipes are templates a team with the SDK builds itself;
[library-bundles.md §4a](docs/04-compiler-internals/library-bundles.md)).
natpy implicitly registers it as the lowest-priority library root, so a
consuming build deserializes stdlib interfaces from `.ntpi` files (no S1/S2/S4
for stdlib modules), emits and compiles only the project's own modules, and
links the archives the bundle manifest names. A build tree holds the flavor of
its own mode (`local_debug`/`testing` -> `o0`, `retail` -> `o3-lto`); other
flavors come from invoking natpy directly (or through a project variant). The
bundle is found in a fixed directory (`<prefix>/lib/natpy/stdlib/` or
`<exe>/../stdlib/bundles/`), unless a `natpy_stdlib` bundle sits among the
`--lib-search`/`--venv` directories or natpy is installed in a virtual
environment, whose `<prefix>/lib/natpy/bundles/<target>/` comes first; a
missing flavor is a hard error listing the available ones (`--stdlib-flavor`
overrides the derived id), except for interface-only runs (`--check`,
`-c`/`--emit cpp` and `--emit library`, which links none of its
dependencies), which use any available flavor. `-c` emits only project
modules. `--no-stdlib` disables the implicit registration (needed to build
the stdlib itself). Bundle headers are found on the plain include path
(`-I`); root-level module headers live in `<name>/__init__.h`, so no bare
`string.h`/`math.h` can shadow a C header. `--linkage shared` builds and links
NatPy libraries, the stdlib's `-shared` twin included (a build tree ships both),
as shared libraries deployed beside the program; `scons test_shared` runs the
fixtures that way (docs/04-compiler-internals/shared-libraries.md). See
`docs/05-stdlib/module-resolution.md` and
`docs/04-compiler-internals/pipeline.md` §3.

*Two-phase construction.* A Python `__init__` is **not** the C++ constructor
(classes-inheritance.md §4a): every reference class gets a trivial
compiler-generated constructor that only builds storage (bases
default-construct, fields reach `natpy_late_init_value<T>()`), and the translated
body becomes a plain non-virtual `void __init__(...)` method. A construction
site is `NatPy::rt::natpy_make_init<T>(args)`, and `super().__init__(...)` is an
ordinary qualified `Base::__init__(...)` call emitted wherever it was written
-- so it may sit in a branch or a loop, or run twice. `__del__` on a reference
class is an ordinary virtual method run once through a `natpy_finalize()` hook
(dunder-methods.md §1); only a `@value_type`'s is its destructor. `@value_type` structs
and a `@dataclass`'s synthesized field constructor keep real C++ constructors.

*Per-module initialization.* Every module-level variable declaration lowers
to a namespace-scope C++ reference bound to lazily-constructed storage,
placement-new'd from a generated `void __natpy_init_module__()`, in source
order. That function first calls each of the module's own direct imports'
`__natpy_init_module__()`, then constructs its own variables — guaranteeing
cross-module initialization order (matching CPython's own import
guarantee), unlike the direct-namespace-scope-initialization design this
replaced. The generated bootstrap TU's `main()` is one process lifecycle:
`natpy_rt_process_init`, the `--main` entry module's `__natpy_init_module__()`
under the import lock, its `__main__()`, then `natpy_rt_process_shutdown`,
which drains executors, waits for non-daemon threads, runs `atexit`
callbacks and stops the collector, in CPython's order (modules.md §6; §6.4
covers the mechanism and its one remaining known limitation, import cycles).
The runtime's process-wide state -- class descriptors, `sys.argv`, the
`atexit` and threading registries, SGCL's collector -- is defined once, at
the end of module `builtins`' `.cpp` (`natpy_rt/detail/state_impl.h`,
shared-libraries.md §3), so every image of a process shares it. `--entry-name` / the `entry-name` project key renames that
function's C symbol (`extern "C" int <name>(int, char**)`, same body) for a
program whose `main` lives in another component; it names a symbol where
`--main` names the entry module, and only a full binary build has one (`-c`
writes no bootstrap).

*Incremental builds.* A successful build records `<out-dir>/natpy-state/`: per translation unit, a key over its
compile command, compiler identity, PCH and the content of every file its depfile lists (`-MD -MF`, MSVC
`/sourceDependencies`), plus its object's content hash; likewise for the link and an `--emit library` bundle. The next
build of the same out-dir skips each compile, the link and the bundle rewrite whose key and output content are
unchanged. The state is valid only under a config key hashing the natpy executable's bytes, the run's options and the
compiler-relevant environment variables.
A module whose source and reachable interfaces (`fp_own`, its span-free `.ntpi` content) are unchanged reloads its saved
interface and skips S4-S6; a body-only edit leaves its importers clean (early cutoff). A front-end diagnostic or a
changed address-taken set reruns the front end cold, so output always equals a cold build's. Everything is decided by
content, never by file times (rule 11). `--no-incremental` opts out; `--clean` deletes what the recorded build wrote
(pipeline.md §7).

*Compile cache.* `--compile-cache <dir>` (or `NATPY_COMPILE_CACHE`) stores every
object natpy compiles, keyed by its command in portable form (the out-dir, the
runtime and each library bundle named, a bundle's version dropped), the
compiler's content identity and the source's content, with the content of every
file its depfile lists; it serves any out-dir, checkout or natpy/bundle version
whose files have that content, and with Clang it shares one PCH, compiled with
the runtime's include directories only (docs/04-compiler-internals/pipeline.md
§7b). The test harness uses one in `~/.cache/natpy/compile-cache` by default.
`--unity-build <n>` compiles the emitted modules a few to a translation unit
(§7c; the harness's `cases_aggregate` uses 8). Without a compile cache, `ccache`
4.8+ on `PATH` wraps the compiler, configured to decide by content only
(`compiler_check=content`, `inode_cache=false`, the mtime/ctime sloppiness,
`depend_mode` with a depfile).

*LTO flags.* `-flto` forwards to `-flto=thin` (Clang) / `-flto` (GCC); the
ThinLTO/incremental-LTO cache dir defaults to `<cache-dir>/lto` and is
overridable via `--lto-cache <dir>` (emitted as `-Wl,-cache_path_lto,<dir>`
on macOS ld64, `-Wl,--thinlto-cache-dir=<dir>` with ELF ld.lld or
`-Wl,-plugin-opt,cache-dir=<dir>` with GNU ld/gold (natpy asks Clang which), `/lldltocache:<dir>`
on Windows, `-flto-incremental=<dir>` for GCC). The flag is spelled for the
machine running natpy, so `--no-lto-cache` omits it for a cross target.

Note: Validated on macOS (Apple Clang) and on Windows (LLVM-mingw clang, MSVC `cl.exe` and, for the emitted
code, Visual Studio's clang-cl (`backend=clang-cl`); full harness and end-to-end scripts). Linux (clang, libstdc++, GNU ld) passes the fixture
battery against both the static and the shared stdlib, the C++ unit tests and every end-to-end script in a Debian
container on arm64, and on x86_64 in CI, where it gates like the other two (`.github/workflows/ci.yml`). Android (arm64-v8a, x86_64)
is cross-compiled with the NDK and checked by `scons android_smoke`.

### Testing

**Always run the full test harness** to verify changes don't break existing
functionality:

```bash
# Build the compiler and run the full test harness (both GC and no-GC
# backends, and every built program once more against the shared stdlib)
# plus the hand-written C++ unit tests in one step; SCons and the harness
# use every CPU the available memory holds:
scons test

# Or drive the harness directly against an already-built natpy:
python3 tests/harness/run_tests.py --natpy ./build/scons/<cache_key>/bin/natpy
```

The test harness (`tests/harness/run_tests.py`) runs all fixtures in
`tests/cases/` (positive single-module), `tests/errors/` (negative), and
`tests/multi/` (multi-module projects). Each fixture is:
1. Differential-tested against CPython (oracle run for expected behavior)
2. Compiled with NatPy under both `--no-gc` and default (SGCL) backends
3. Executed, with stdout/exit-code compared against the oracle

Every fixture run, end-to-end script and the fuzzer is a job of one scheduler
with a CPU and a memory budget (testing.md §9). The `tests/cases/` aggregate
runs as 8 shards in parallel (`NATPY_TEST_SHARD`), so **a test must not depend
on another test** (a file, a module variable another test set up): each builds
what it reads.

The harness reads natpy through pipes, where `--color auto` never styles output, and clears the variables that would
force it (`CLICOLOR_FORCE`, `FORCE_COLOR`; run_tests.py, bundle_e2e_common.py); a script that matches human output
must not pass `--color on` (cli.md `--color`).

See [`docs/04-compiler-internals/testing.md`](docs/04-compiler-internals/testing.md)
for the full harness specification.

CI's `Coverage` job fails a change that leaves a file of `src/`, `runtime/include/natpy_rt/` or
`runtime/python/natpy_stdlib/` with more untested lines, or more conditions never seen both true and false, than
`tests/coverage/baseline.txt`, over macOS, Windows and Linux together, and names them: add a fixture that reaches them,
delete the code if nothing can, or commit the higher baseline when the rise is deliberate. A generic that no test
instantiates counts as untested. `scons coverage mode=testing coverage=1` reproduces it for this machine's platform,
`scons coverage_baseline mode=testing coverage=1` records it, and `tests/coverage/unreachable.txt` is for code that
cannot run by design, under the rule of testing.md §11.2. The README's badge is written with the baseline.

The hand-written C++ unit tests (`tests/unit/*_test.cpp`, run by `scons
test_cpp`) check through the always-on `NATPY_CHECK` / `NATPY_CHECK_EQ` /
`NATPY_REQUIRE` macros of `tests/unit/test_check.h` and end `main` with
`natpy::test::finish`; never use `assert` there, because `mode=testing` and
`mode=retail` define `NDEBUG` and a test written with it checks nothing in CI.

### Runtime library primitives

The compiler emits code depending on a small NatPy runtime library. Key types:

- `object`, `Ref<T>`, `NullableRef<T>`, `natpy_make_ref<T>(...)`
- `TypeInfo`, `natpy_try_cast<T>()`, `natpy_isa<T>()`, `natpy_exact_is<T>()`, `natpy_downcast_ref<T>()` — NTI type tests
- `Boxed<T>`, `natpy_box()`, `natpy_unbox<T>()`
- `StringStorage` — RT string primitive (Python-visible `str` is stdlib-compiled)
- `ListStorage<T>`, `MapStorage<K,V>`, `SetStorage<T>` — thin storage aliases (Python-visible containers are stdlib-compiled)
- `Slice`, `NormalizedRange`, `natpy_normalize_and_check_index()`, `natpy_normalize_slice()`
- `std::tuple<T0, ..., Tn>` — backing for `tuple[T0, ..., Tn]`; `tuple[T, ...]` is the stdlib `_VarTuple<T>`
- `PythonHasher`, `PythonEquator` — for `unordered_map`/`unordered_set`
- `Function<R(A...)>`, `NatpyCallableIdentity` — the `Callable` representation (`natpy_rt/function.h`)
- `Exception`, `LookupError`, `KeyError`, `TypeError`, `IndexError`, `ValueError`, `AssertionError`, `NullPointerException`

See [`docs/02-runtime-library/`](docs/02-runtime-library/) for full specifications.

**Architecture:** `runtime/include/natpy_rt/` is thin generic storage. `runtime/python/natpy_stdlib/` provides the Python-visible surface (genuinely-compiled Python) bridging into RT storage via [`docs/04-compiler-internals/cpp-glue.md`](docs/04-compiler-internals/cpp-glue.md) primitives.

**Not provided:** see [`docs/05-stdlib/scope-triage.md`](docs/05-stdlib/scope-triage.md).

## Editing rules for this repo

- **English only** in prose, code, and comments (the user writes ad-hoc
  prompts in Spanish; do not translate the docs or comments back into
  Spanish). Do not write Spanish in source files.
- **Do not** regenerate `docs/` from scratch — they were intentionally
  consolidated from earlier scattered raw specs; preserve the cross-links.
- When updating `docs/`, keep the table-of-contents cross-links accurate so
  `docs/README.md` still maps cleanly.
- Original spec sources (raw HTML, ZIP files) have been **removed** by design.
  Do not reintroduce them.
- **Source comments explain current-state WHY, not history.** A comment
  should state an invariant, a non-obvious constraint, a contract between
  functions, or a cross-reference to the relevant `docs/*.md` section in 
  the most short way possible — never a changelog ("this used to be X", "surfaced by fixture Z", "a
  regression found that...", "before this migration", "discovered when...").
  That narrative belongs in the commit message or `docs/`, not in a comment
  that has to keep being true as the code around it changes. If you're
  fixing a bug or reworking a decision that has a comment explaining the
  *old* behavior, rewrite the comment to describe the *new* invariant rather
  than appending "used to do X, now does Y" on top of it — the file's own
  git history already records the old behavior. This does not mean
  comments should be short: a genuinely non-obvious invariant can (and in
  this codebase often should) take several lines to state correctly; the
  rule is about content (why the code is shaped this way *now*), not length.

## Open design questions (carried from the spec)

These are unresolved in the spec and need a decision before or during the
corresponding implementation phases. They are repeated in the relevant `docs/`
files; this list exists so agents can spot them quickly:

- Watch mode (`--watch`) and language-server mode (canonical home: cli.md) —
  deferred, no v1 design commitment.

**Deliberate deviations from Python semantics** (see full details in the docs):

- **A pattern that no value of the subject's static type can match is a compile error** (`case "a"` on an `int`, `case None`
  on a type without `None`), except in the body of one arm of a union or overload, where it is dead code
  (pattern-matching.md §2)
- **A sequence or mapping pattern needs a subject whose static type says that it is one, and a generic class pattern
  (`case Box(v)`) one that says its type arguments** -- on an `object` both are compile errors; test it with
  `isinstance(x, list[int])` / `isinstance(x, Box[int])` first (pattern-matching.md §4 to §6)
- **`__match_args__` is read at compile time** -- a tuple of string literals in the class body, and no attribute at run time
  (pattern-matching.md §6)
- **`typing.assert_never(x)` that can run is a compile error** naming what the `match` leaves, where CPython raises when it runs
  (pattern-matching.md §9)
- **A class pattern reads its attributes one by one, as its tests reach them**, and a captured one after those tests -- CPython
  reads all of them first; only a property or an `__eq__` with an effect can show it (pattern-matching.md §11)
- **An `int` stored in a `float` slot is a `float`, and a `bool` stored in an `int` slot is an `int`** -- a parameter,
  field, element or variable of type `float` given `12` prints `12.0`, and one of type `int` given `True` prints `1`,
  where CPython keeps the object; an expression that is an int here and a float there (`n or 0.5`, an `object` tested
  with `isinstance(x, (int, float))`) keeps what it is as a value and is a `float` in arithmetic; an `object` narrowed by
  `isinstance(x, int)` is read as an `int` too (nullability.md §4.1)
- **An `IntEnum`/`StrEnum` member inside a container or an `object` prints as its plain `int`/`str`** -- `print([Level.LOW])`
  gives `[1]`, where CPython gives `[<Level.LOW: 1>]`; the member itself prints as in CPython (value-vs-reference.md §7)
- **`dataclasses.replace`/`asdict`/`astuple` and `copy.deepcopy` follow the static class** -- given an instance of a
  subclass they raise `TypeError`, where CPython follows the dynamic class; `isinstance` narrows it (dataclasses.md §7)
- **`str.format()` field access (`{0.x}`, `{0[1]}`) needs a literal
  template** — lowered to static accessors at compile time; a non-literal
  template raises `NotImplementedError` for it (strings.md §8)
- **A generic's hoisted mutable default exists once per instantiation** -- `Bag[int]().put(...)` and
  `Bag[str]().put(...)` each share their own `{}`, where CPython shares one object across every type argument
  (functions-and-calls.md §6)
- **A module's variable cannot be assigned through the module** (`m.x = 1`) -- a compile error; add a function to `m`
  that rebinds it (modules.md §2b)
- **A class value (`t: type[C]`) cannot be called** -- `t()` is a compile error; a class is constructed by name
  (classes-inheritance.md §7)
- **Under `-fnative-numbers` (project key `native-numbers`, off by default) a module's `float`s and `int`s compute as
  `cython.double` / `cython.longlong` do** -- `/`, `//`, `%`, `**`, `pow`, `divmod` and the stdlib `math` functions on
  a `float` give IEEE results (`1.0 / 0.0` is `inf`, `math.sqrt(-1.0)` is `nan`) instead of `ZeroDivisionError`,
  `ValueError` or `OverflowError`, and an integer `**` wraps; two `int`s keep `/`, `//` and `%` with
  `ZeroDivisionError`. Types, `.ntpi`, ABI and flavor are unchanged, so bundles built with and without it link
  together, each side computing as it was compiled (primitives.md §5)
- **`a * b + c` on floats is one fused operation where the CPU has one** (always on arm64) -- a single rounding, so the
  last bit may differ from CPython's and `x * x - x * x` may not be `0.0`; a seeded `random` keeps CPython's floats, and
  `-ffp-contract=off` in `ccflags` turns it off (operators-dunders.md §5, "Rounding")
- **`sum` of floats is a plain running sum** -- `sum([0.1] * 10)` is `0.9999999999999999`, where CPython compensates it;
  `math.fsum` is exact (operators-dunders.md §5, "Rounding")
- **`*args` is a `list`** -- `str(args)` prints `[1, 2]` and `args == (1, 2)` is a compile error; `tuple(args)` makes one, and
  its items have one static type (functions-and-calls.md §8)
- **A display of ints and floats in an unannotated variable is a `list[object]`** -- its ints print as ints, and arithmetic on
  an item is a compile error; annotate it `list[float]` (nullability.md §4.1)
- **A generator expression handed to a method is evaluated before the method starts** (`s.update(f(x) for x in xs)`)
  (control-flow.md §4)
- **A key's `__hash__`/`__eq__` must not change the dict or set it is looked up in** -- undefined behavior, where CPython starts the
  lookup again (collections.md §6a)
- **A stepped `range` whose stop is within one step of the 64-bit limits overflows its counter** (control-flow.md §3)
- **`keys()`, `values()` and `items()` of a variable typed `Mapping` are `Iterable`s** -- only those of a `dict` or an
  `OrderedDict` are known to be set-like views (collections.md §6)
- **`range(a, b, 0)` is an empty range instead of raising `ValueError`** -- a `for` over it and a stored
  `range` value alike have `len` 0, no members and zero iterations, and nothing raises, so `range` loops
  keep their callers `noexcept`; validate the step yourself if you need CPython's error (control-flow.md §3)
- **Closures capture by value only** — no cell promotion (control-flow.md §2)
- **Self-recursive nested `def`/lambda is a compile-time error** (control-flow.md §2a)
- **A call through a `Callable` value takes positional arguments only** (no keywords, no `*` spread); a
  nested `def` whose calls bind keywords or defaults through its name cannot also be rebound, one with a
  keyword-only parameter cannot be passed as a value, and `*args`/`**kwargs` on a nested `def` are rejected
  (control-flow.md §2a)
- **A class or a PEP 695 type parameter cannot be named like a C++ reserved word** (`class new`, `def f[auto]`)
  -- variables, functions and parameters are renamed instead (classes-inheritance.md §2)
- **A nested `def` cannot declare `global x` while an enclosing function also binds `x`** -- a compile-time
  error, where CPython reads and assigns the module variable (control-flow.md §2a)
- **No GIL** — `threading.Thread` is a real `std::thread` and Python code runs
  in genuine parallel, unlike CPython's GIL-serialized threads (concurrency.md)
- **A coroutine that is called and not awaited is a compile error** as a statement (`f()`) or a condition, where CPython
  warns when it runs (async.md §3)
- **`asyncio.gather` gives a tuple when its results have different types** (at most 8 awaitables), and a `list` when they
  have one; `return_exceptions=True` gives a `list[object | None]` and has to be a literal (async.md §10)
- **`asyncio.CancelledError` derives from `Exception`**, and an `except Exception` of a module that uses async lets it pass, as
  CPython's does; in a module without async it catches it (async.md §11)
- **`ExceptionGroup` is a plain class without `except*`** -- loop over `e.exceptions` (async.md §11)
- **The callables given to an event loop, `asyncio.to_thread` and `run_in_executor` take no arguments**, an exception handler
  is `handler(loop, message, exception)`, and `current_task()` / `all_tasks()` give tasks without their result type (async.md §9)
- **An async generator left half-way by an exception is closed when its event loop ends**, not when its last reference goes;
  `break` and `return` close it as CPython does, and `aclose()` at once (async.md §7)
- **Asynchronous generator expressions, nested async generators and decorators whose wrapper is an `async def` are compile
  errors** (async.md §3, §8)
- **`asyncio.run` raises `RuntimeError` in a browser page once it would have to wait** -- `loop.run_hosted()`, which CPython has
  not, runs the loop on the page (async.md §14)
- **`ThreadPoolExecutor.submit` takes a zero-argument callable and `map` a single
  iterable** -- bind arguments with a lambda or `functools.partial`, `zip` several
  iterables (concurrency.md §6)
- **`None` as a type argument (`Future[None]`, or a `-> None` callable's bound result) is
  `builtins._NoneType`**, a value type that prints and compares as `None` but is not a
  `T | None` (generics.md §7a)
- **`isinstance(x, Sequence[int])` works** (unlike CPython) (generics.md)
- **`isinstance(x, P)` of a `@runtime_checkable` Protocol finds the classes that derive from it** -- a class with
  exactly its methods, in the protocol's module or one that imports it, is made to; a test that any other class with its
  members would fail is a compile error (runtime-type-info.md §5b)
- **A slot typed as a Protocol without `@runtime_checkable` takes only classes that derive from it** -- a class that merely
  has its methods is a compile error there; as a type parameter's bound, having them is enough (generics.md §3)
- **A union type (`A | B`) is legal only in a parameter annotation** — pure
  compile-time overload sugar (cartesian expansion into one C++ overload per
  arm combination), never a runtime tag/`std::variant`/shared representation;
  dispatch at a call site is picked once, at compile time, from the
  argument's *static* type, not a runtime "which member is this" test
  (unions.md)
- **Overriding `__eq__` without `__hash__` doesn't make the class unhashable** (collections.md §6)
- **`list`, `dict`, `OrderedDict`, `set`, `frozenset`, `tuple`, `str`, `bytes`, `bytearray` and `array.array` cannot be
  subclassed** -- they are final (C++ `final`) so their methods devirtualize and inline; use composition or
  the abstract collection bases (`Sequence`, `MutableMapping`, ...) instead (collections.md §4a)
- **`dict`, `set` and `frozenset` do not iterate in insertion order** -- their hash-table
  bucket order is unspecified and differs between backends and runs (CPython's `dict` order is
  insertion order); use `sorted(...)`, a `list` or `OrderedDict` where order matters
  (collections.md, control-flow.md §1c)
- **`_` in a tuple/list unpacking or `for` target is a pure wildcard in a function that never reads
  `_`** -- it binds nothing, can repeat and take any type; a function that reads `_` anywhere gets
  CPython's ordinary variable (control-flow.md §1b)
- **`import os` makes `os.path` reachable** whenever the module `os.path` exists
  (CPython needs `os` itself to import it); the chain is rewritten to a module
  binding and the import edge added before the import graph is built
  (modules.md §2a)
- **A generic that needs itself at ever larger types is rejected** (`Tree[tuple[T, T]]` as a field of `Tree[T]`), and a
  method that names its own class at a larger instantiation is implicitly `@final` (generics.md §2a)
- **`except E as e` of a generic exception catches every instantiation** and binds `e` to the nearest base without type
  parameters; `isinstance(e, E[str])` narrows it (exceptions.md §2)
- **`self` cannot be rebound** (`self = x`, `self += x`) -- a compile error: it is the C++ object itself
  (classes-inheritance.md §2)
- **A static or class method cannot replace a base's instance method by name** (nor the reverse) -- a
  compile error, where CPython rebinds the name (classes-inheritance.md §5)
- **A call through a base that an override could not take is a compile error at the override** (fewer, renamed or newly
  required parameters), where CPython raises `TypeError` when such a call runs (classes-inheritance.md §5d)
- **A static or class method that a subclass redefines cannot be called through a `type[C]` value** -- a compile error; an
  instance of the subclass reaches its own (classes-inheritance.md §5e)
- **A comparison asks the right operand first only where its class redefines the dunder** -- CPython also swaps for a
  subclass that merely inherits it, which only an asymmetric `__eq__` or inconsistent `__lt__`/`__gt__` can show
  (operators-dunders.md §8)
- **An operand of `==` that is a `@value_type` has no identity**, so `v == v` compares its fields and runs their `__eq__`,
  and a synthesized dataclass `==` answers `False` for another class instead of asking the right operand; an `object`
  that holds a `nan` equals itself (operators-dunders.md §8)
- **`a and b or c` may test the truth of `a` twice** -- where its value is used; only a `__bool__` with an effect can show it
  (operators-dunders.md §10)
- **Two unrelated bases cannot both declare an attribute, or methods of the same parameters and different return types** --
  a compile error (classes-inheritance.md §1b)
- **A `-> None` callable is not a `Callable[..., object]`** -- its result is None, which only a nullable
  result (`Callable[..., object | None]`) holds; a non-nullable one is a compile error (nullability.md §4)
- **A `T | None` must be narrowed before it is dereferenced** -- attribute,
  method call, subscript, iteration, `len()`, calling it and arithmetic/ordering
  operators are compile errors on an un-narrowed nullable, where CPython raises
  at run time (nullability.md §4)
- **`array[T]` does not encode its typecode in the type** (`array[int]` covers every
  integer typecode, as in typeshed), so mixing typecodes in `+`/`extend`/slice stores is a
  runtime `TypeError`; `'l'`/`'L'` are `sizeof(long)` (8 on LP64, 4 on Windows) as in
  CPython, and `'Q'` cannot hold values above `2**63 - 1` (`runtime/python/natpy_stdlib/array.py`)
- **`bytes`/`bytearray` have `buffer_info() -> tuple[int, int]`** (`array.array`'s signature: `(address, length)`),
  which CPython's bytes types lack, so native code can reach their packed storage without copying; the address
  is valid only while the object is alive and not resized (collections.md §8)
- **`list` has `buffer_info() -> tuple[int, int]`** too (`(address, element count)`), so a `list` of
  `@value_type` records reaches native code as a contiguous C array; `list[bool]` raises `TypeError`
  (collections.md §1)
- **`typing.Final` is a real, enforced compile-time constraint** — unlike
  CPython (a type-checker-only hint with no runtime effect), NatPy rejects
  reassignment at compile time; a local variable backs this with a genuine
  C++ `const`, while a module var or class field is enforced purely at the
  semantic layer (no C++ `const`, since both defer construction past their
  own declaration — a module var into `__natpy_init_module__`, modules.md
  §6.4; a class field into `__init__`) (modules.md §8); a module-level `Final`
  with a constant initializer (an `int`/`float`/`bool`, a fixed tuple of them,
  `len` of such a tuple) is the exception: an `inline constexpr` in the header,
  no storage and no init (modules.md §6.4a)
- **Comparing two operands with no type relation at all** (two
  unrelated classes, `int == str`, a value type against a `str`) is a
  compile-time error rather than a permissive runtime `False`/`TypeError`;
  the ordering dunders that decide `<` are those of the operands' static classes;
  an `object` operand against a `str`/value compares with Python's dynamic
  `==` (operators-dunders.md §8)
- **`isinstance(x, Sink[Cat])`/`cast(Sink[Cat], x)` reasons about generic
  variance only from an operand whose *static* type already licenses the
  target** — real CPython rejects this call shape outright regardless
  (`TypeError: isinstance() argument 2 cannot be a parameterized generic`,
  which is why NatPy's own generic `isinstance`/`cast` support at all is
  already a documented deviation from CPython, generics.md); this is that
  deviation's own variance-specific refinement: from an `object`-typed or
  otherwise unrelated-static-type operand, it stays an exact-instantiation
  runtime check, never a C#-style runtime walk of the operand's actual
  generic instantiation (generic-variance.md §10.3)
- **A `@final` method's (or a method with its own type parameters') own
  parameter/return occurrences never contribute to a class's inferred
  variance** — real mypy counts every method equally regardless of
  `@final`. NatPy excludes them (`is_virtual_for_variance`, variance.h)
  because neither shape is a real C++ virtual-dispatch target a
  synthesized view could ever override, so no *different* instantiation of
  either one is ever reachable to be unsound relative to (generic-
  variance.md §3.1); `_Mapping.get`'s real, two-argument, `@final` shape is
  the motivating case (§9)
- **Reading a local that some path leaves unassigned is a compile error**
  — pyright-style definite assignment over every function body, so a
  `for` target or `while`-body local read after the loop, a name bound in
  only one `if` arm, or a `finally` read of a name bound in the `try` body
  is rejected (`possibly unbound` / `referenced before assignment`), where
  CPython only fails at runtime on the unlucky path; a `with` whose
  `__exit__` is `-> bool` may swallow, `-> None` may not (control-flow.md §5); a closure created before the
  local it captures is bound is rejected too
- **`return`/`break`/`continue` leaving a `finally` is a compile error**
  (PEP 765 direction; CPython 3.14 only warns) and **`except*` is rejected**
  (exceptions.md §2)
- **An exception raised inside a `finally` gets no implicit `__context__`**
  (exceptions.md §6)
- **Out of memory on the default (SGCL) backend aborts the process** -- a managed
  allocation or `list`/`dict`/`set` growth the system refuses prints `sgcl: fatal: out of memory`
  instead of raising `MemoryError`; `bytes`/`bytearray` buffers still raise it outside the stdlib's `noexcept`
  glue (`str`/`bytearray` concatenation, `repr`) (memory-model.md §4);
  on both backends, an allocation failure inside a function NatPy emitted `noexcept` terminates
  (noexcept-inference.md §2)
- **A property getter is `noexcept` by default** -- when the getter of the class that first
  declares the property cannot raise, every override must not raise either (a compile error
  otherwise); `@__noexcept__(False)` on that root getter lifts it (classes-inheritance.md §7,
  noexcept-inference.md §4)
- **When an object is destroyed is unspecified after its last use** -- on both
  backends, whatever its `__del__`; the optimizer moves, borrows and drops
  handles freely. A resource with a lifetime that matters is held with `with`
  (`__enter__`/`__exit__`), and no test may assert `__del__` timing beyond
  "once, and not before the last use" (memory-model.md §4)
- **By default `__del__` runs on the collector's thread while the program runs** -- what it shares with the program needs
  an `RLock`, where CPython runs it between two bytecodes of a program thread (dunder-methods.md §1)
- **A module-level object's `__del__` does not run at process exit** -- the
  collector's final cycles at shutdown finalize only objects nothing reaches,
  and a module variable is a root (memory-model.md §4)
- **A generator abandoned while suspended is closed on destruction** --
  `GeneratorExit` runs its `finally` blocks and bare `except:` only
  (`except BaseException` does not catch it); when that happens follows C++
  scope end / `Ref` death / SGCL collection, possibly on the collector
  thread (control-flow.md §3a)
- **NatPy generators never support `.throw()`/`.send()`** -- a consumer can
  never inject a value or an exception into a suspended generator, so
  `yield`/`yield from` lexically inside `except:`/`finally:` of the same
  `try` is a compile error (it could never be resumed meaningfully beyond the
  existing close-on-abandon mechanism); both stay legal in `try:`/`else:`.
  A top-level generator *called* from inside an `except:`/`finally:` is
  unaffected (control-flow.md §3a)
- **An encoding declaration (PEP 263) is honored only for the codecs CPython
  decodes without its codec registry** -- UTF-8, Latin-1, ASCII, UTF-16,
  UTF-32 -- by the default native AST bridge; declaring any other one
  (`cp1252`, ...) is a parse error rather than decoded source
  (architecture.md, "CPython 3.14 AST dependency")

See the individual docs for full rationale and implications.

## See also

- [`docs/README.md`](docs/README.md) — full doc index and conventions.

