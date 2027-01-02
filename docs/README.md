# NatPy — Engineering Documentation

NatPy is a compiler that transpiles statically-typed Python (`.py` modules) into
idiomatic, high-performance C++ (`.h` / `.cpp` pairs). It drops runtime
compatibility with CPython in exchange for native, ahead-of-time compiled code,
while keeping Python's expression semantics wherever they are observable.

This directory is the authoritative engineering specification for the language
and the compiler.

## How to read this documentation

- **Just driving the compiler?** Start with
  [`user-manual.md`](user-manual.md) ([español](user-manual-es.md)) — a short
  how-to for Python programmers: install, build, projects (`pyproject.toml`),
  the rules that differ from plain Python, exit codes, and what does not work
  yet.
- **New to NatPy?** Read [`user-manual.md`](user-manual.md) for the user
  surface, then [`00-overview/design-goals.md`](00-overview/design-goals.md),
  then [`00-overview/architecture.md`](00-overview/architecture.md) for the
  design thesis and pipeline.
- **Implementing the compiler?** Read the type-system and runtime-library
  sections top to bottom — they define the memory and code-generation contracts.
- **Need a quick lookup?** Jump to [`99-codegen-reference/mapping-tables.md`](99-codegen-reference/mapping-tables.md),
  which consolidates every Python → C++ mapping into reference tables.

## Document map

### Quick start — User guide
| Document | Purpose |
|---|---|
| [user-manual.md](user-manual.md), [user-manual-es.md](user-manual-es.md) | Short end-user manual (English / neutral Spanish): install, build commands, projects (`pyproject.toml`, variants, `uv`), what differs from plain Python, what is not supported yet, exit codes, and a diagnostics cheat-sheet. |

### 00 — Overview
| Document | Purpose |
|---|---|
| [design-goals.md](00-overview/design-goals.md) | Mission, Python→C++ philosophy, what is dropped, performance thesis. |
| [architecture.md](00-overview/architecture.md) | Compiler pipeline and reuse of the CPython 3.14 AST. |

### 01 — Type System
| Document | Purpose |
|---|---|
| [memory-model.md](01-type-system/memory-model.md) | `object`, `Ref<T>` handle, `natpy_make_ref`, `Boxed<T>` boxing — SGCL-backed garbage collection by default, intrusive atomic refcounting via `--no-gc`. |
| [classes-inheritance.md](01-type-system/classes-inheritance.md) | One stateful (primary) base plus virtual stateless bases (interfaces, mixins), `@dataclass`, class/staticmethod. |
| [runtime-type-info.md](01-type-system/runtime-type-info.md) | NTI: RTTI-free runtime type metadata — constexpr 64-bit type ids, a per-class `TypeInfo` with a primary-chain display and a hashed interface table, O(1) `isinstance`/narrowing/`cast`/unbox/`type(x)`, lazy binding, `-fno-rtti`. |
| [generics.md](01-type-system/generics.md) | PEP 695 `class Box[T]` / generic functions as real C++ templates. |
| [nullability.md](01-type-system/nullability.md) | Non-nullable by default, `NullableRef<T>`, control-flow type narrowing, `None`. |
| [primitives.md](01-type-system/primitives.md) | Cython-style escape hatch: `cython.*`/`cython.libcpp.*` C++ primitive and `std::` container types mapped straight to raw C++ with no wrapper. |
| [unions.md](01-type-system/unions.md) | `A \| B` unions as pure compile-time overload sugar: legal only in a parameter annotation, cartesian expansion into one C++ overload per arm combination, `None` propagation, first-match call-site selection, `SupportsIndex`, `@overload`, and Callable capture of an overload set. |
| [value-vs-reference.md](01-type-system/value-vs-reference.md) | Value vs reference types, `@value_type` dataclasses, `std::optional`, argument passing, boxing to `object`. |
| [dataclasses.md](01-type-system/dataclasses.md) | The `dataclasses` functions beyond `@dataclass` itself (`is_dataclass`, `astuple`, `asdict`, `replace`), the shared field-order walk, and field defaults (`dataclasses.field(...)`). |

### 02 — Runtime Library
| Document | Purpose |
|---|---|
| [strings.md](02-runtime-library/strings.md) | `str` as a real stdlib-compiled class over the UTF-8 `StringStorage` core, structural equality, concatenation; §8 formatting (`format()`, `str.format()`, f-string specs, `%`), §9 t-strings. |
| [collections.md](02-runtime-library/collections.md) | `list` / `dict` / `OrderedDict`, negative indexing, slicing, hashing, iteration; §7 the `set`/`frozenset` `std::unordered_set<T, PythonHasher, PythonEquator>` core; §10 container displays (evaluation order, `self` elements, PEP 448 `*`/`**` unpacking). |
| [tuple.md](02-runtime-library/tuple.md) | `tuple`'s core: `std::tuple<T0,...,Tn>` backing, per-shape codegen synthesis, immutability, structural equality, hashing, and the indexing/`len`/iteration primitives — on the same runtime-library footing as `list`/`dict`/`str`; §6 variable-length `tuple[T, ...]`. |
| [exceptions.md](02-runtime-library/exceptions.md) | `try/except` → `try/catch`, the exception hierarchy, `KeyError`/`IndexError`. |

### 03 — Semantics
| Document | Purpose |
|---|---|
| [operators-dunders.md](03-semantics/operators-dunders.md) | Dunder → C++ operator matrix, reflected operators, augmented assignment, division, subscripting. |
| [dunder-methods.md](03-semantics/dunder-methods.md) | Full dunder-method specification for every category CPython recognizes — construction/lifecycle, representation, conversion, comparisons, hashing, operators, containers, iteration, `with`/context managers, callables — plus the dunders excluded from the language (with the specific design conflict each one hits) and where those of async and pattern matching are specified. |
| [control-flow.md](03-semantics/control-flow.md) | Loops → range-based `for`, by-value-only lambda/closure capture (mutate-after-capture and self-recursive nested closures are compile errors — deliberate deviations from Python), nested `def`, list/dict/set comprehensions (§4), and function-scoped locals, the walrus and loop/`try` `else:` clauses (§5). |
| [async.md](03-semantics/async.md) | `async def`, `await`, `async with`, `async for`, async generators and comprehensions as C++20 coroutines, and `asyncio`: the two functions of an `async def`, the driver, the event loop and its order, `gather`, cancellation, threads, and a loop that a user interface or a browser page drives. |
| [concurrency.md](03-semantics/concurrency.md) | Native OS threads: `threading.Thread` → `std::thread`, `Lock`/`RLock`/`Event`/`Condition`/`Semaphore`/`Barrier` → the matching C++ primitives, `concurrent.futures.ThreadPoolExecutor` over a native worker pool. No GIL (Python code runs in parallel — a deviation from CPython), GC/refcount thread-safety, daemon-thread process-exit semantics, what parallelises well, and what is excluded. |
| [modules.md](03-semantics/modules.md) | `import` → `#include`, module namespaces (`NatPy::<module>`), value-type inheritance rules, validation pipeline, direct-initialized module variables + bootstrap-TU module initialization contract, `typing.Final` constants, and §9 compile-time conditional imports. |
| [functions-and-calls.md](03-semantics/functions-and-calls.md) | Signature emission; positional + keyword call-site argument binding; native C++ default arguments for Python param defaults; `self`/`cls`/`@staticmethod`/`@classmethod` dispatch; `functools.partial` as a call-site closure (§12). |
| [function-decorators.md](03-semantics/function-decorators.md) | User-defined `@decorator` functions as compile-time, statically-validated transformations: the two canonical decorator shapes, mandatory `functools.wraps`, generic-in-`R` wrapper-template emission, and per-application adapter re-binding of boxed `*args`/`**kwargs`. |
| [literal-string.md](03-semantics/literal-string.md) | `typing.LiteralString` (PEP 675) as a compile-time-only call-site check: what counts as literal-string, where it is checked, and the scope cut (no dataflow-wide literal-ness). |
| [type-aliases.md](03-semantics/type-aliases.md) | PEP 695 `type X = ...` as a pure compile-time substitution: no runtime type object, alias-of-alias chains, same-module-only scope. |
| [pattern-matching.md](03-semantics/pattern-matching.md) | `match`/`case` as the `if`/`elif` chain it means: every pattern of Python 3.14, `__match_args__`, narrowing, captures as function locals, exhaustiveness and `typing.assert_never`, and what each pattern costs. |
| [generic-variance.md](03-semantics/generic-variance.md) | Declaration-site generic variance, inferred (not declared) from usage, mirroring real mypy's PEP 695 inference: `Iterable`/`Iterator`/`Sequence`/`Mapping` infer covariant/contravariant/mixed (`in K, out V`) with a real runtime view-adapter coercion; `list`/`dict`/every other genuinely mutable generic stays invariant. |

### 04 — Compiler Internals
| Document | Purpose |
|---|---|
| [pipeline.md](04-compiler-internals/pipeline.md) | The compiler's general algorithm: per-module stages with explicit inputs/outputs, module outlines and resolved interfaces, fingerprint-based caching, and the parallel task queue over the import graph. |
| [cli.md](04-compiler-internals/cli.md) | The `natpy` command-line interface: options (`-c`, `-o`, `--check`, `--emit`, native sources, library search, project mode, …), exit codes, the JSON diagnostic schema, environment variables, and how flags select pipeline stages. |
| [project-config.md](04-compiler-internals/project-config.md) | Project mode: `pyproject.toml` with `[project]`, `[tool.natpy]` and per-target `[tool.natpy.variants.<name>]` recipes — activation and discovery, the key reference, layers and interpolation, the build environment, lowering to classic invocations, native sources (C, C++, Objective-C, Objective-C++), the `docs`/`assets` shipped in the wheels, `--list-variants`, virtual-environment checks, and worked examples (desktop, Android, Xbox GDK, PlayStation, macOS). |
| [wheel-distribution.md](04-compiler-internals/wheel-distribution.md) | Distributing compiled libraries, the stdlib and the compiler as Python wheels on a `uv`-compatible registry: `py3-none-any` payload and umbrella wheels with per-target extras (and why not platform tags or fat wheels), the wheel and virtual-environment layouts, manifest additions, consumer discovery, uv/Forgejo setup and the Jenkins flow. |
| [local-wheels.md](04-compiler-internals/local-wheels.md) | Trying a compiler, stdlib or library change in a consuming project without a release: build the wheels locally (`tools/local_wheels.py`), install them over the registry's into the project's environment, run with `uv run --no-sync`; the chain compiler → library → program, and the caveats. |
| [visual-studio.md](04-compiler-internals/visual-studio.md) | `--emit-vcxproj`: a Visual Studio 2022/2026 project (`.vcxproj`, filters, `.sln`) instead of a build — how the MSVC command line maps onto MSBuild, toolset and GDK platforms, one configuration per MSVC variant, debugging the `.py` sources through `#line`, and regeneration before every build. |
| [project-layout.md](04-compiler-internals/project-layout.md) | Map of the compiler source and configuration, and the cross-platform build (macOS Apple Clang, Windows LLVM-mingw, Linux clang); how `natpy` finds its own files, including when installed in a virtual environment. |
| [packaging.md](04-compiler-internals/packaging.md) | Turning a tagged release into a Windows zip, a signed macOS `.dmg` and the compiler and stdlib wheels, and publishing them. |
| [testing.md](04-compiler-internals/testing.md) | The test battery and harness: fixture directives, expectation stages, differential testing against CPython, the library-bundle and project-mode end-to-end scripts, and the C++ unit tests. |
| [library-bundles.md](04-compiler-internals/library-bundles.md) | The `.natpylib` precompiled library bundle format: the directory format (manifest v2, flavors and compatibility rules) that the stdlib itself and any third-party library ship in, so one project can ship type-checked, precompiled output for another to `import`/link without re-emitting C++ or needing the producer's `.py` source; searching installed bundles and their link order. |
| [shared-libraries.md](04-compiler-internals/shared-libraries.md) | Shared libraries (`.so`/`.dylib`/`.dll`): the invariants that keep one runtime across images (one owner of runtime state, identity without loader coalescing, exception typeinfo across images, one linkage per link, no unloading, an explicit process lifecycle), what each toolchain guarantees, building and linking shared libraries and the shared stdlib, deploying them, C and C++ hosts (`natpy_<lib>_init`, `--host-flags`), iOS frameworks and Xbox DLLs, and the implementation status. |
| [refcount-elision.md](04-compiler-internals/refcount-elision.md) | The S5.5 ownership/borrow analysis: `std::move` at last use, non-owning `T&`/`T*` parameters, and handle-free borrowed local aliases — CFG + pruned SSA + liveness + escape analysis, `-f[no-]refcount-opt`. |
| [conversion-ir.md](04-compiler-internals/conversion-ir.md) | The conversions of the typed IR: the explicit chain of steps that takes each value to the type of its slot, who decides it, the check that every chain ends at its slot (`NATPY_VERIFY_IR`), and what still decides outside it. |
| [operator-ir.md](04-compiler-internals/operator-ir.md) | How each operator computes and compares: the one rule the checker records for it, which the analyses judge and codegen spells; what an `int` can hold (S5.10), which decides between `+` and a wrapping call. |
| [ownership-ir.md](04-compiler-internals/ownership-ir.md) | Who owns a value in the typed IR: the facts for moves, borrows, pins, operand uses and temporaries, which phase decides each, how S6 spells them, their check (`NATPY_VERIFY_IR`), and why the owner of an address must stay alive. |
| [store-effects.md](04-compiler-internals/store-effects.md) | The S5.8 store-effects pass: per-function summaries of the fields and module variables a call may store, and the field / module-variable reads it pins through an owning copy because their own expression may release them (`self.part.merge(self.take(b))`). |
| [class-cycles.md](04-compiler-internals/class-cycles.md) | Which classes' instances can be part of a reference cycle, decided from their field types: what a verdict means across modules, and the report `--verbose` prints. |
| [noexcept-inference.md](04-compiler-internals/noexcept-inference.md) | The S5.7 noexcept inference: C++ `noexcept` on every non-overridable function proven unable to raise, the noexcept-by-default getter contract, and the per-node facts S5.5's exception edges read — `-f[no-]noexcept-inference`. |
| [cpp-glue.md](04-compiler-internals/cpp-glue.md) | The C++-glue primitives stdlib Python uses to reach hand-written C++: `@__cpp_include__`, `__emit_cpp__` (statement and `[T]` expression forms), `@__inline__`, `@__noexcept__`, `@__opaque_body__` and `@__instantiate__`, the `likely()`/`unlikely()` branch hints, and their mandatory `from natpy import ...`. |
| [known-gaps.md](04-compiler-internals/known-gaps.md) | Living list of real, currently-true static-typing/codegen gaps (not yet fixed), each with a failing-code sample and its workaround. |

### 05 — Standard Library
| Document | Purpose |
|---|---|
| [overview.md](05-stdlib/overview.md) | Why NatPy has a self-hosted Python stdlib layer distinct from the hand-written C++ runtime library, and the rubric for when a new type needs a compiler-native exception. |
| [module-resolution.md](05-stdlib/module-resolution.md) | The stdlib as a `.natpylib` library bundle: the implicit lowest-priority library root, where it is found (search directories, a virtual environment, the fixed directory), flavor selection and the version check, interface-only runs and `--no-stdlib`. |
| [scope-triage.md](05-stdlib/scope-triage.md) | What of CPython's builtins and `Lib/` NatPy provides, what it leaves out and why, and what to use instead. |
| [tuple.md](05-stdlib/tuple.md) | `tuple`'s stdlib-layer methods (`count`/`index`), written as ordinary stdlib Python over the core specified in [02-runtime-library/tuple.md](02-runtime-library/tuple.md). |
| [builtins.md](05-stdlib/builtins.md) | The `builtins` module: the implicit-import mechanism (S2.5), the self-hosted exception subclass hierarchy, and the eleven `Sequence[T]`-based sequence-consuming functions (`sorted`/`enumerate`/`zip`/`map`/`filter`/`sum`/`min`/`max`/`any`/`all`/`reversed`). |

### 99 — Codegen Reference
| Document | Purpose |
|---|---|
| [mapping-tables.md](99-codegen-reference/mapping-tables.md) | Consolidated quick-reference tables for every Python → C++ transform. |

## Conventions used in these docs

- **Language:** All prose, code, and comments are in English.
- **Code blocks:** `# Python (NatPy source)` and `// C++ (emitted)` blocks always
  appear in pairs to show the transform.
- **Normative statements:** Sentences worded as rules ("NatPy *must*…") are
  requirements the compiler enforces; sentences worded as observations describe
  the emitted C++ behavior.
- **Open design questions:** Each document that has unresolved design points
  ends with an **Open design questions** section. These are tracked but not yet
  decided.
