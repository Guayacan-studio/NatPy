# Project Layout — Code, Configuration, and Cross-Platform Build

> The map of the NatPy repository once implementation begins: where the
> compiler source lives, how it is organized around the pipeline stages, the
> configuration files that drive the build, and how the same codebase builds
> and runs on macOS (Apple Clang), Windows (LLVM-mingw / clang), and Linux
> (clang).

This document describes the target structure the implementation is built
into, aligned 1:1 with the pipeline stages in [pipeline.md](pipeline.md); the
`src/` tree below now exists and is actively developed against this layout.

## 1. Implementation language and toolchain

- **The compiler is written in C++20.** It parses in-process by linking a
  hand-curated subset of CPython's parser/AST C files into the `natpy`
  executable (see the "CPython 3.14 AST dependency" revision in
  [architecture.md](../00-overview/architecture.md)); the `python3`-based
  out-of-process bridge is the `--ast-bridge python` fallback. It emits C++;
  a C++20 compiler is the one toolchain guaranteed available on every target.
  The compiler targets the same three toolchains it asks users to use, so it
  is self-hostable in spirit. C++20 is required: coroutines for
  generators, concepts and `requires` throughout the runtime, and a defaulted
  `operator<=>` for compiled enums — see
  [control-flow.md §3](../03-semantics/control-flow.md) and
  [value-vs-reference.md §7](../01-type-system/value-vs-reference.md).
- **Build system: SCons**, driven by a root `SConstruct` (a one-liner
  calling `builder.scons_main.main()`) and the `builder/` package —
  `model.py` (`BuildMode`/`HostPlatform`/`TargetPlatform`/`ToolchainKind`,
  `BuildRequest`), `scons_main.py` (orchestration: environment
  construction, compiler selection, object/program declarations),
  `cpython_ast_support.py`, `mingw_support.py`,
  `stdlib_support.py`, `packaging_support.py`, `wheel_support.py` (the
  compiler wheel, [wheel-distribution.md §9](wheel-distribution.md#9-natpy-itself-as-wheels)),
  and the design doc `BUILDER.md`. SCons is the portable common denominator across Apple
  Clang, LLVM-mingw, MSVC, and Linux clang, and uses content-hash-based
  change detection (`env.Decider("content")`) rather than CMake/Ninja's
  mtime-based one — see `builder/BUILDER.md`'s "Why" section. There is no
  CPython submodule to sub-build; instead a curated subset of CPython's
  parser/AST C files is fetched at build time (`builder/cpython_ast_support.py`)
  and compiled into the `natpy_cpython_ast` static library that `natpy`
  links (with a `python3`-subprocess fallback behind `--ast-bridge
  python`). Build with `scons -j8`, selecting `mode=`
  (`local_debug`/`testing`/`retail`), `target_platform=`
  (`windows-desktop`/`macos-desktop`/`linux-desktop`), and `toolchain=`
  (`clang`/`mingw`/`msvc`) as SCons `ARGUMENTS` rather than a `cmake
  --preset` name; see §4 below.
- **No compiler-specific extensions** in either the compiler or the emitted
  runtime — standard C++20 and the standard library only, matching the
  contract emitted code already obeys ([AGENTS.md](../../AGENTS.md) rule 2).

## 2. Repository tree

```
NatPy/
├── AGENTS.md                    # agent/contributor guide (exists)
├── README.md                    # project readme (exists)
├── LICENSE                      # exists
├── .gitignore                   # exists — build/, .idea/, .natpy-cache/, .venv/
├── .clang-format                # code style for the C++ sources (exists)
├── .clang-tidy                  # lint rules (exists)
│
├── SConstruct                    # SCons entry point: `from builder.scons_main import
│                                 #   main; main()` (exists)
├── pyproject.toml.example       # commented sample NatPy project (project-config.md); copy it to
│                                 #   `pyproject.toml` in a project. The repository root itself has no
│                                 #   pyproject.toml (§3)
│
├── docs/                        # authoritative spec (exists)
│   ├── 00-overview/ … 03-semantics/
│   ├── 04-compiler-internals/   # pipeline.md, cli.md, project-layout.md, testing.md,
│   │                            #   project-config.md, wheel-distribution.md, packaging.md, …
│   ├── 05-stdlib/               # overview.md, module-resolution.md, scope-triage.md, tuple.md
│   └── 99-codegen-reference/
│
├── builder/                      # SCons build logic (exists) -- see §1 above
│   ├── model.py                 #   BuildMode/HostPlatform/TargetPlatform/ToolchainKind,
│                                 #     BuildRequest, cache_key(), NativeBuildDirectories
│   ├── scons_main.py             #   orchestration: env construction, compiler
│                                 #     selection, object/program/library declarations
│   ├── cpython_ast_support.py    #   build-time fetch+extract of the CPython 3.14.6
│                                 #     source into ~/.cache/natpy/cpython-3.14.6/ (a
│                                 #     local per-user cache, not the workspace tree),
│                                 #     then scons_main.py compiles the curated
│                                 #     parser/AST subset into the natpy_cpython_ast
│                                 #     static library. NATPY_CPYTHON_SOURCE_DIR /
│                                 #     NATPY_SKIP_CPYTHON_FETCH environment variables
│                                 #     override/skip the fetch.
│   ├── fetch_support.py          #   every download of the build, checked against a pinned SHA-256
│   ├── mingw_support.py          #   downloads/caches the LLVM-mingw toolchain
│   ├── stdlib_support.py         #   builds the stdlib as a .natpylib bundle per backend
│                                 #     (natpy --emit library) and merges them (--bundle-merge)
│   ├── packaging_support.py      #   `scons package` staging/archive logic (packaging.md)
│   ├── wheel_support.py          #   the compiler wheel (stdlib-only Python) and the
│   │                             #     git-describe → PEP 440 mapping (wheel-distribution.md §9)
│   └── BUILDER.md                #   the SCons build's own design doc (authoritative)
│
├── src/                         # the compiler — one directory per pipeline concern
│   ├── main.cpp                 # process entry: parse argv → Driver
│   ├── natpy.rc, natpy.manifest # Windows resources of natpy.exe and the C++ unit tests: UTF-8 as
│   │                            #   the active code page (§4, "Text encoding")
│   ├── cli/                     # S0 front door
│   │   ├── args.{h,cpp}         #   flag parsing (cli.md §2); `to_argv` / `format_response_file`
│   │   │                        #   render a merged recipe back into a child's response file
│   │   ├── config.{h,cpp}       #   effective config
│   │   └── terminal.{h,cpp}     #   `--color`: terminal detection, NO_COLOR/FORCE_COLOR, Windows VT and
│   │                            #   UTF-8 console setup, the colored/emoji decoration of human output
│   ├── driver/                  # orchestration (pipeline §6)
│   │   ├── driver.{h,cpp}       #   owns the run: discovery, the front end (cold or incremental), S6
│   │   ├── request_checks.{h,cpp} # what a command line cannot ask for, before any work
│   │   ├── install_layout.{h,cpp} # where the runtime, the stdlib and the caches are (§4a)
│   │   ├── backend_build.{h,cpp} #  S7: PCH, compiles, archive or link, the bundle
│   │   ├── backend_settings.{h,cpp} # the settings every compile and link of a build shares
│   │   ├── library_bundle.{h,cpp}, bundle_manifest.{h,cpp}, bundle_files.h
│   │   │                        #   loading a `.natpylib`; its manifest, read and written in one place
│   │   ├── bundle_writer.{h,cpp}, bundle_merge.{h,cpp}
│   │   │                        #   `--emit library`; `--bundle-merge` (library-bundles.md §5.4a)
│   │   ├── deployment.{h,cpp}   #   the run-time files of shared libraries beside the output
│   │   ├── host_flags.{h,cpp}   #   `--host-flags`
│   │   ├── vs_project.{h,cpp}   #   the Visual Studio configuration of a build (visual-studio.md)
│   │   ├── compile_cache.{h,cpp} #  `--compile-cache` (pipeline.md §7b)
│   │   ├── atomic_file.h        #   header-only: files and trees that appear whole or not at all
│   │   ├── json_member.h, log.h #   header-only: reading natpy's own JSON; the `-v` log
│   │   ├── thread_pool.h        #   worker pool behind the `-j` fan-out (`parallel_for`;
│   │   │                        #   thread_pool_impl.h)
│   │   ├── incremental.{h,cpp}  #   the build state an incremental build reuses work from (pipeline.md §7)
│   │   ├── file_groups.h, glob.h #  header-only: what a file group selects and compiles with; path globbing
│   │   ├── flavor.{h,cpp}       #   flavor ids, `host_triple`, a bundle's `compat`/`traits`
│   │   ├── bundle_search.{h,cpp} #  `--lib-search`/`--venv` scanning, per-bundle flavor choice,
│   │   │                        #   stdlib precedence and dependency order (library-bundles.md §5.2)
│   │   ├── native_build.h       #   header-only decisions of the native-build features: compile flags per
│   │   │                        #   source language, export-flag expansion, a bundle's share of the link line, the compile
│   │   │                        #   settings bundles export and their absolute-path scan
│   │   ├── pch_freshness.h      #   header-only: when a PCH built earlier can be reused -- a content
│   │   │                        #   fingerprint of the wrapper, the compiler and every runtime and SGCL
│   │   │                        #   header the prelude includes, recorded beside the PCH; never mtime (S7)
│   │   └── long_path.h          #   `extended_path`: Windows extended-length paths, idempotent; used
│   │                            #   by bundle loading and search, project mode and the wheel writer
│   ├── project/                 # project mode (project-config.md)
│   │   ├── pyproject.{h,cpp}    #   pyproject.toml model: find/load, variants, recipes, layers,
│   │   │                        #   interpolation (reads TOML through third_party/tomlplusplus)
│   │   ├── recipe_file.{h,cpp}  #   the recipe file an umbrella wheel publishes (project-config.md §12)
│   │   ├── build_environment.{h,cpp} # what `vcvars`, `env-script` and `env` give a variant's children
│   │   ├── umbrella_marker.{h,cpp} # `lib/natpy/dists/<dist>.json`, written and read
│   │   ├── project_wheels.{h,cpp} # the contents of the payload and umbrella wheels
│   │   ├── files.h              #   header-only: the file and environment queries the directory shares
│   │   ├── git_version.{h,cpp}  #   `--lib-version git` / `version-source = "git"`: `git describe` in the
│   │   │                        #   project directory, mapped to PEP 440 (pep.cpp)
│   │   ├── installed_docs.{h,cpp} # the docs and assets NatPy wheels install, `--list-docs`
│   │   ├── lock_check.{h,cpp}   #   `--check-lock`: the NatPy distributions of a uv.lock against the
│   │   │                        #   compiler's version (wheel-distribution.md §7)
│   │   └── project_mode.{h,cpp} #   `--project`/`--variant`/`--list-variants`/`--emit wheel`:
│   │                            #   child builds, library merge, venv checks, wheels
│   ├── package/                 # wheels (wheel-distribution.md)
│   │   ├── pep.{h,cpp}          #   PEP 440/503/508/685 names, versions, requirements; git describe, release gate
│   │   ├── sha256.{h,cpp}       #   SHA-256 and URL-safe base64 for RECORD
│   │   ├── zip_writer.{h,cpp}   #   deterministic, streaming ZIP over miniz; digests what it stores
│   │   └── wheel.{h,cpp}        #   METADATA/WHEEL/RECORD, payload and umbrella wheels
│   ├── discovery/               # S0
│   │   └── module_map.{h,cpp}   #   dotted name ↔ path, source hashing
│   ├── frontend/                # S1 + S2
│   │   ├── parser_native.{h,cpp} #   native in-process parse (default) — links the
│   │   │                         #   natpy_cpython_ast static lib, walks mod_ty→JSON
│   │   │                         #   (dump_ast_json_native; S1)
│   │   ├── cpython_glue/         #   curated CPython bootstrap included in
│   │   │                         #   natpy_cpython_ast: pyconfig.h, stubs.c
│   │   │                         #   (natpy_cpython_bootstrap), linktest.c
│   │   ├── parser_subprocess.{h,cpp} # exists — python-fallback bridge, shells out
│   │   │                         #   to tools/natpy_ast_dump.py (--ast-bridge python)
│   │   ├── parser.{h,cpp}       #   dispatch on AstBridge {Native, Python}, JSON → AST (S1)
│   │   ├── json.{h,cpp}         #   the JSON reader of the AST dump
│   │   ├── ast.{h,cpp}          #   thin views over the resulting AST
│   │   ├── unsupported_syntax.{h,cpp} # rejects syntax NatPy has no lowering for (right after S1)
│   │   ├── desugar_async.{h,cpp} #  `async def`, `async for` and `async with` in plain terms (async.md §2)
│   │   ├── desugar_del / desugar_enum_cls / desugar_literal / desugar_method_alias / desugar_tstring / desugar_with / desugar_yield_from.{h,cpp}
│   │   │                        #   AST-level lowerings of t-strings, `with` and `yield from`
│   │   ├── canonical_markers.{h,cpp} # compiler decorators and dataclasses.field resolved through the imports
│   │   ├── ast_build.h          #   the nodes the lowerings write
│   │   ├── glue_call.{h,cpp}    #   the shape of an `__emit_cpp__` call
│   │   └── outline.{h,cpp}      #   ModuleOutline extraction
│   ├── graph/                   # S2.6 + S3
│   │   ├── conditional_imports.{h,cpp} # S2.6 conditional-import selection (modules.md §9)
│   │   ├── module_refs.{h,cpp}  #   module-qualified references to submodules (modules.md §2a)
│   │   └── import_graph.{h,cpp} #   edges, SCC/cycle check, topo waves
│   ├── sema/                    # S4 + S5
│   │   ├── interface.{h,cpp}    #   ResolvedInterface + FP_iface (S4)
│   │   ├── interface_io.{h,cpp} #   .ntpi serialize/deserialize (library-bundles.md)
│   │   ├── types.{h,cpp}        #   TypeId, value/reference/interface categorization
│   │   ├── validate.{h,cpp}     #   modules.md §5 structural rules
│   │   ├── checker.{h,cpp}      #   body type-check, narrowing, overloads (S5)
│   │   ├── match_lowering.{h,cpp} # `match` as the `if` chain it means, between S4 and S5 (pattern-matching.md §1)
│   │   ├── binding.{h,cpp}      #   call-site argument binding (functions-and-calls.md)
│   │   ├── decorators.{h,cpp}   #   the shape of a user decorator definition (function-decorators.md)
│   │   ├── settle_conversions.{h,cpp} # the slots of a display's elements (conversion-ir.md §3)
│   │   ├── operator_rules.{h,cpp} # how each operator computes and compares (operator-ir.md)
│   │   ├── protocol_tests.cpp     # isinstance against a @runtime_checkable Protocol (runtime-type-info.md)
│   │   ├── generic_dispatch.{h,cpp} # generic methods that subclasses override (generics.md §4a)
│   │   ├── override_binding.{h,cpp} # how a call with a base method's signature binds the override (classes-inheritance.md §5d)
│   │   ├── redefinitions.{h,cpp} # what the subclasses of a class redefine, program-wide (classes-inheritance.md §5e)
│   │   ├── instantiation_growth.{h,cpp} # generics reaching themselves at ever larger type arguments (generics.md §2a)
│   │   └── variance.{h,cpp}     #   the variance lattice, type walker and conversion planner
│   │                            #   (generic-variance.md)
│   ├── analysis/                # S5 flow analyses over the typed IR
│   │   ├── class_cycles.{h,cpp} # which classes can form reference cycles (class-cycles.md)
│   │   ├── shape_verify.{h,cpp} #   every typed node has the children its kind promises (pipeline.md S5.4)
│   │   ├── definite_assign / definite_init.{h,cpp} # definite assignment of locals (control-flow.md §5)
│   │   │                        #   and of fields in `__init__` (classes-inheritance.md §4a)
│   │   ├── cfg / ssa / liveness / escape.{h,cpp}
│   │   │                        #   the S5.5 refcount-elision machinery (refcount-elision.md)
│   │   ├── refcount_elision.{h,cpp} # S5.5
│   │   ├── pattern_locals.h # the locals that hold what a pattern reads, for S5.5 to S6
│   │   ├── conversion_verify.{h,cpp} # every value reaches its slot's type (conversion-ir.md §4)
│   │   ├── operand_use.{h,cpp}  #   S5.9, what an expression does with its operands (ownership-ir.md)
│   │   ├── local_ints.{h,cpp}   #   S5.10, what int locals hold where they are read (operator-ir.md §4)
│   │   ├── ownership_verify.{h,cpp} # moves, borrows and uses agree (ownership-ir.md §7)
│   │   └── noexcept_inference.{h,cpp} # S5.7 (noexcept-inference.md)
│   ├── ir/                      # typed IR (S5 output, S6 input)
│   │   ├── conversion.{h,cpp}   #   the conversion chain of a value (conversion-ir.md)
│   │   └── typed_ir.h
│   ├── codegen/                 # S6
│   │   ├── type_mapping.{h,cpp} #   NatPy type → C++ spelling, header paths, reserved-name mangling
│   │   ├── emit_header.{h,cpp}  #   .h from ResolvedInterface (S6a)
│   │   ├── emit_source.{h,cpp}  #   .cpp from Typed IR (S6b)
│   │   ├── local_decl_plan.{h,cpp} # where S6b declares each local (control-flow.md §5)
│   │   ├── evaluation_order.{h,cpp} # operands and statements that run ahead of an expression (control-flow.md §5)
│   │   ├── int_range.{h,cpp} # the values an int expression can take: plain `+` or a wrapping one
│   │   ├── invariants.h             # what S5 settled for every program: one test each, an internal error when broken
│   │   ├── noexcept_check.{h,cpp} # the `throw` check of an emitted `noexcept` body (noexcept-inference.md §8)
│   │   ├── cpp_text.{h,cpp}     #   scans over rendered C++: blanking literals, capture-defaults a default argument drops
│   │   ├── emit_bootstrap.{h,cpp} # the bootstrap TU's `main()` (modules.md §6.4)
│   │   ├── emit_library_entry.{h,cpp} # a shared library's entry TU (shared-libraries.md)
│   │   ├── emit_runtime_owner.{h,cpp} # the text that ends `builtins`' .cpp (shared-libraries.md §3)
│   │   └── writer.{h,cpp}       #   compare-and-swap file writes
│   ├── backend/                 # S7
│   │   ├── cxx_invoke.{h,cpp}   #   detect toolchain, invoke clang / cl.exe; per-language
│   │   │                        #   argv (C++, C, Objective-C, Objective-C++; project-config.md §7)
│   │   ├── section_gc.h         #   linker section GC flags at `-O1` and above
│   │   ├── vcxproj.{h,cpp}      #   `--emit-vcxproj` (visual-studio.md)
│   │   └── process.{h,cpp}      #   the one process-spawning helper: `run_process` (env, cwd,
│   │                            #   captured or inherited output), `current_executable_path`
│   └── diagnostics/             # cross-cutting
│       ├── diagnostic.h         #   diagnostic model, source spans
│       └── render.{h,cpp}       #   human + json renderers (cli.md §2)
│
├── runtime/                     # the NatPy runtime library (docs/02-runtime-library)
│   ├── include/natpy_rt/         # exists
│   │   ├── object.h             # macro selector: detail/object_gc.h (default) or
│   │   │                         #   detail/object_refcount.h (--no-gc) -- see
│   │   │                         #   memory-model.md. Both define the same public
│   │   │                         #   surface: object, Ref<T>, NullableRef<T>,
│   │   │                         #   natpy_make_ref, natpy_downcast_ref, Boxed<T>/box/unbox.
│   │   ├── detail/
│   │   │   ├── object_gc.h      # default backend: Ref<T> wraps sgcl::tracked_ptr<T>
│   │   │   ├── object_refcount.h # --no-gc backend: original intrusive refcounting
│   │   │   ├── late_init.h      # LateInit tag + natpy_late_init_value<T>(): the empty
│   │   │   │                     #   state a late-initialized field starts in
│   │   │   │                     #   (classes-inheritance.md §4a)
│   │   │   ├── ref_list_storage.h # --no-gc storage of a list of handles: one untyped
│   │   │   │                     #   vector (collections.md)
│   │   │   ├── small_alloc.h    # --no-gc allocator of small blocks (memory-model.md §4a)
│   │   │   ├── block_pool.h     # its lock-free shared pools, for state_impl.h alone
│   │   │   ├── release.h        # --no-gc bounded release (memory-model.md §4b);
│   │   │   │                     #   release_impl.h, for state_impl.h alone
│   │   │   ├── state_impl.h     # the runtime's process-wide state, defined by `builtins`
│   │   │   │                     #   (shared-libraries.md §3)
│   │   │   └── gc_set_adapter.h # sgcl::unordered_map-based set/frozenset adapter
│   │   │                         #   (SGCL has no unordered_set equivalent)
│   │   ├── type_id.h, type_info.h # NTI: type ids and TypeInfo (runtime-type-info.md)
│   │   ├── string.h             # StringStorage, UTF-8
│   │   │                         #   boundary helpers
│   │   ├── collections.h        # ListStorage, MapStorage, SetStorage, Slice,
│   │   │                         #   hashers -- storage backing is macro-gated per
│   │   │                         #   memory-model backend, see collections.md
│   │   ├── os_error.h           # the OSError subclass an errno names (exceptions.md §5)
│   │   ├── copy.h               # deepcopy's memo, the exact-class check of the dataclass functions
│   │   ├── keyword.h            # Keyword<T>: a keyword-only argument with a default, given or not
│   │   ├── fold.h               # what a fused sum/min/max/join accumulates into (control-flow.md §4a)
│   │   ├── exceptions.h         # Exception hierarchy
│   │   └── natpy.h              # umbrella header emitted code includes
│   ├── tests/                   # exists — hand-written assert-based unit tests
│   │   └── runtime_tests.cpp    #   one self-checking main(), built as two SCons
│   │                             #   env.Program() executables
│   │                             #   (natpy_runtime_tests_gc/_no_gc, run via the
│   │                             #   `test_cpp` alias) so both memory-model backends
│   │                             #   run the same test source
│   ├── python/
│   │   ├── natpy/__init__.py     # CPython compatibility shim (value_type, cpp-glue primitives) so
│   │   │                         #   fixtures run under CPython for differential
│   │   │                         #   testing (testing.md §4.1) — NOT the C++ runtime
│   │   └── natpy_stdlib/         # the self-hosted Python stdlib (docs/05-stdlib) —
│   │                             #   compiled by natpy itself, unlike the shim above;
│   │                             #   built into a .natpylib bundle registered as the
│   │                             #   implicit, lowest-priority library root (cli.md,
│   │                             #   05-stdlib/module-resolution.md). Its own
│   │                             #   pyproject.toml declares the per-target variants
│   │                             #   and wheels (wheel-distribution.md §9)
│   # (runtime/include/ is a header-only CPPPATH entry for the SCons build --
│   #  no library target of its own)
│
├── third_party/
│   ├── sgcl/                     # git submodule: github.com/guayacan-studio/sgcl -- the default
│   │                             #   memory-model backend's collector (see below and
│   │                             #   memory-model.md). Header-only; unused when
│   │                             #   --no-gc is passed, but still added to every
│   │                             #   backend compile's -I search path (harmless
│   │                             #   unused header candidate in that mode).
│   ├── tomlplusplus/             # git submodule: github.com/marzer/tomlplusplus (v3.4.0) --
│   │                             #   the header-only TOML 1.0 parser project mode reads
│   │                             #   pyproject.toml with (src/project/pyproject.cpp).
│   ├── cpython-3.14.6/           # NOT a submodule — CPython 3.14.6 source, fetched +
│   │                             #   extracted at build time into this gitignored dir by
│   │                             #   builder/cpython_ast_support.py, then a curated
│   │                             #   subset of its parser/AST C files is compiled into
│   │                             #   the natpy_cpython_ast static library. Never built
│   │                             #   as CPython.
│   └── miniz/                    # vendored (not a submodule, not build-time-fetched) —
│                                 #   miniz.c/miniz.h, a small single-file zlib-API-
│                                 #   compatible DEFLATE/CRC-32 implementation, backing
│                                 #   the `zlib` stdlib module's C++ glue
│                                 #   (runtime/include/natpy_rt/zlib.h). This SCons build
│                                 #   compiles miniz.c directly as a plain vendored-C
│                                 #   source (not via third_party/miniz's own
│                                 #   CMakeLists.txt, which only matters to miniz's own
│                                 #   standalone/vendored build) into the small
│                                 #   `natpy_miniz` static library, packaged alongside
│                                 #   the stdlib bundle's slot (see
│                                 #   `runtime/python/natpy_stdlib/zlib.py` and
│                                 #   third_party/miniz/README.md). A second object of
│                                 #   miniz.c is linked into `natpy` itself: the wheel
│                                 #   writer's ZIP backend (src/package/zip_writer.cpp).
│
├── tests/                       # the test battery + harness (testing.md)
│   ├── cases/  errors/  multi/  harness/  unit/  coverage/  README.md
│
├── bench/                       # programs measured against CPython (testing.md §10)
├── tools/                       # dev utilities
│   ├── build_natpy_wasm.py      # natpy itself as WebAssembly (§4, "In a browser")
│   ├── check_installed_wheels.py # installs a release's wheels and builds with them (release.yml)
│   ├── coverage_gate.py         # judges the platforms' union against tests/coverage/, writes the badge (testing.md §11)
│   ├── coverage_measure.py      #   from the profiles of a coverage=1 build to what this platform covered
│   ├── coverage_source.py       #   code Clang has no counters for; emitted C++ back to its .py
│   ├── gen_reserved_macros.py   # refreshes src/codegen/reserved_macros.inc from a toolchain's prelude
│   └── natpy_ast_dump.py        # exists — stdlib-only ast.parse()→JSON dump script,
│                                 #   the python-fallback bridge's script, invoked as a
│                                 #   subprocess by parser_subprocess (--ast-bridge python)
│
└── .github/                     # CI and the release: workflows/ci.yml, workflows/release.yml,
                                 #   actions/setup, the hash-locked requirements-build.txt
                                 #   (builder/BUILDER.md, "CI and releases")
```

## 3. Configuration files

| File | Purpose |
|---|---|
| `SConstruct` | Root SCons entry point — a one-liner calling `builder.scons_main.main()`. This is the single command surface for all three platforms: `scons -j8 [mode=...] [target_platform=...] [toolchain=...]`. |
| `builder/model.py` | `BuildMode`/`HostPlatform`/`TargetPlatform`/`ToolchainKind` enums, `BuildRequest.create()` (converts SCons `ARGUMENTS` into a resolved request), `default_toolchain()` (Windows defaults to LLVM-mingw, not MSVC), and `cache_key()` (`"<mode>-<target_platform>-<toolchain>"`, e.g. `local_debug-macos-desktop-clang`) partitioning `build/scons/<cache_key>/`. |
| `builder/scons_main.py` | Orchestration: the `natpy` executable target, the `natpy_cpython_ast` static-library target (the curated CPython parser/AST subset the native bridge links), the per-backend stdlib bundle builds (`natpy --emit library --no-stdlib`) merged into one bundle per flavor, the `libnatpy_miniz.a` archive, and the `test_harness`/`test_cpp`/`test`/`test_shared`/`stdlib`/`package`/`stdlib_wheels`/`stdlib_umbrella_wheel` aliases (the last two run the built `natpy` in project mode on the stdlib's own project, [wheel-distribution.md §9](wheel-distribution.md#9-natpy-itself-as-wheels)). The native parse is in-process; `tools/natpy_ast_dump.py` is only the `--ast-bridge python` fallback (invoked as a subprocess, not built by this SCons build) — see the "CPython 3.14 AST dependency" revision in [architecture.md](../00-overview/architecture.md). |
| `builder/cpython_ast_support.py` | Build-time fetch of the CPython 3.14.6 source (idempotent download+extract of python.org's release tarball, checked against a pinned SHA-256 by `builder/fetch_support.py`) into a local per-user cache, `~/.cache/natpy/cpython-3.14.6/` by default, outside the repo checkout — some CI workers run their workspace off a network-mounted share that has been observed to corrupt writes under CPython's ~5700-file extract. `NATPY_CPYTHON_SOURCE_DIR` overrides the cache location; `NATPY_SKIP_CPYTHON_FETCH=1` forces the fetch to fail instead of reaching the network. `scons_main.py` then compiles the curated parser/AST subset into the `natpy_cpython_ast` static library; there is currently no build-time switch to skip that compile (see [architecture.md](../00-overview/architecture.md)). |
| `pyproject.toml` | End-user **project** configuration consumed by `natpy` in project mode: `[project]` metadata, `[tool.natpy]` settings and per-target `[tool.natpy.variants.<name>]` recipes ([project-config.md](project-config.md)); `uv` reads the same file for the compiler pin, the dependencies and the registry ([wheel-distribution.md](wheel-distribution.md)). Distinct from SCons, which builds the compiler itself. The repository root has **no** `pyproject.toml` on purpose: `uv run scons` in CI would treat the checkout as a Python project. `pyproject.toml.example` is the commented starting point, and `runtime/python/natpy_stdlib/pyproject.toml` is the stdlib's own project. |
| `.clang-format`, `.clang-tidy` | Style/lint for the compiler's own C++ sources. |
| `.gitignore` | Excludes `build/` (`build/scons/<cache_key>/...`, `build/natpy-stdlib/`), `dist/` (the wheels), `.idea/`, `.venv/` (the environment `uv sync` creates in a NatPy project), `.natpy-cache/`, `natpy-out/`, and `third_party/cpython-3.14.6/` (only relevant if `NATPY_CPYTHON_SOURCE_DIR` is overridden back under the repo — the default fetch target, `~/.cache/natpy/`, is outside the repo entirely). |
| `.gitmodules` | Two entries, the repo's only genuine git submodules: `third_party/sgcl` → `github.com/guayacan-studio/sgcl` (the collector: a snapshot of upstream `github.com/pebal/sgcl` carrying NatPy's changes, narrowed to the surface its own `SPEC.md` specifies -- the finalize hook named through `SGCL_FINALIZE_HOOK`, the one process-wide state of [shared-libraries.md §2](shared-libraries.md), exception-safe containers) and `third_party/tomlplusplus` → `github.com/marzer/tomlplusplus` (v3.4.0, shallow; the TOML parser behind project mode) — a plain submodule suffices for a header-only library with no build step of its own (no `FetchContent`/vendoring). Clone with `git clone --recurse-submodules`, or `git submodule update --init` after a plain clone. Unlike these, the CPython source is **not** a submodule — it is a build-time download to a local cache outside the repo (see `builder/cpython_ast_support.py`). `third_party/miniz/` is a third pattern: a small, rarely-changing single-file library checked directly into the repo (no submodule indirection, no build-time fetch) — see `third_party/miniz/README.md`. |
| `runtime/python/natpy/__init__.py` | The CPython compatibility shim the test oracle imports (`value_type` and the cpp-glue primitives; `cast` comes from real `typing`). Kept beside the C++ runtime because it is the Python-side mirror of the same runtime contract; put on `PYTHONPATH` by the harness. |
| `runtime/python/natpy_stdlib/` | The self-hosted standard library ([docs/05-stdlib](../05-stdlib/overview.md)) — genuinely compiled by `natpy` (unlike the shim above), once, into a `.natpylib` bundle that every consuming build registers as the implicit lowest-priority library root. The SCons `stdlib` alias (`scons stdlib`) runs `natpy --emit library --no-stdlib` per memory-model backend and merges the results with `natpy --bundle-merge` into `build/scons/<cache_key>/stdlib/bundles/natpy_stdlib-<natpy version>+<flavor>.natpylib`, one flavor per build mode (see [library-bundles.md](library-bundles.md) §4a, [05-stdlib/module-resolution.md](../05-stdlib/module-resolution.md)); `libnatpy_miniz.a` ships inside the bundle's slot. |

## 4. Cross-platform build

The compiler and the code it emits build with clang on macOS, Linux, and the
default Windows toolchain (LLVM-mingw); Windows additionally has a second,
native-MSVC toolchain (`cl.exe`/`link.exe`/`lib.exe`) as an explicit opt-in.
Per-platform variation is mostly confined to `builder/model.py`'s
`ToolchainKind`/`default_toolchain()` resolution and the `toolchain=`/
`target_platform=` SCons `ARGUMENTS`, plus (for the two Windows toolchain
families) `--windows-toolchain` at `natpy` runtime.

### macOS — Apple Clang

```bash
scons -j8
```

Uses the system Apple Clang (`/usr/bin/clang++`) — the SCons build's default
toolchain on a macOS host. The compiler autodetects the same for the backend
stage (`--cxx` default). It is also the compiler of the iOS stdlib payloads, which cross-compile
with `-target arm64-apple-ios16.3[-simulator]` against the iPhoneOS or iPhoneSimulator SDK; their
link line gets `-Wl,-dead_strip` at `-O1` and above like a macOS one. This is the one toolchain verified working
end-to-end on this project's current CI.

### Windows — LLVM-mingw (clang), default

```bash
scons -j8 target_platform=windows-desktop
```

Uses the **LLVM-mingw** distribution's `clang++` (target triple
`x86_64-w64-mingw32` or `aarch64-w64-mingw32`), downloaded/cached by
`builder/mingw_support.py`. LLVM-mingw was chosen as the *default* Windows
toolchain (`default_toolchain()` in `builder/model.py`) so the whole matrix
is a single compiler family (clang) by default, which keeps both the
compiler's own code and the emitted C++ on one dialect and one
standard-library behaviour surface. The produced executable is
`natpy.exe`; the emitted-code backend defaults to the same LLVM-mingw
`clang++` unless `--windows-toolchain msvc` is given (below). At `-O1` and above its
objects get `-ffunction-sections -fdata-sections` and its link `--gc-sections --icf=all`
(lld's GNU spelling; [cli.md §2](cli.md#2-options), `-O`); the MSVC backend's `/Gy /Gw` and `/OPT:REF /OPT:ICF` are the
equivalent.

### Windows — native MSVC (cl.exe/link.exe/lib.exe), opt-in

```bash
scons -j8 target_platform=windows-desktop toolchain=msvc
```

Requires a Visual Studio Build Tools install with the "Desktop development
with C++" workload already present on the machine (there is no
silently-vendorable zip of `cl.exe` the way `builder/mingw_support.py`
fetches LLVM-mingw). `builder/scons_main.py` constructs the environment as
`Environment(tools=["msvc", "mslink", "mslib"], MSVC_VERSION="14.5")`,
relying on SCons's own MSVC auto-detection to find `cl.exe`/`link.exe`/
`lib.exe` rather than hardcoding a compiler path; see
[`builder/BUILDER.md`](../../builder/BUILDER.md), "MSVC".

For the *backend* stage (S7, compiling/linking NatPy-emitted C++, as opposed
to the compiler's own C++ sources this SCons build compiles above), pass
`--windows-toolchain msvc` to `natpy` (default: `mingw`, so existing
LLVM-mingw workflows are unaffected) — this selects `cl.exe`/`link.exe`/
`lib.exe` instead of LLVM-mingw's `clang++`/`llvm-ar` for every subsequent
compile/link/archive step, including `.natpylib` bundle production/
consumption (library-bundles.md's `windows-x86_64-msvc` triple, distinct
from LLVM-mingw's `windows-x86_64-gnu` — the two Windows toolchain families
are not ABI-compatible with each other). See [cli.md](cli.md) for
`--windows-toolchain`'s full flag reference and
[library-bundles.md](library-bundles.md) §3/§6 for the triple-naming and
ABI-epoch implications of a second Windows ABI family.

### Windows — clang-cl (LLVM for the MSVC ABI), backend only

```bash
scons -j8 target_platform=windows-desktop toolchain=mingw backend=clang-cl
```

A Windows program is linked with an 8 MiB stack (`-Wl,--stack,8388608`, `/STACK:8388608`), what macOS and Linux give a
main thread, instead of the PE default of 1 MiB; its threads take it as their default. A `--ldflags` value wins.

`--windows-toolchain clang-cl` is a third backend toolchain for the emitted C++
(natpy itself is still built by `toolchain=`): the Clang that Visual Studio
ships with its "C++ Clang Compiler for Windows" component
(`VC\Tools\Llvm\x64\bin`), invoked through its GNU-style driver as
`clang++ --target=x86_64-pc-windows-msvc -fms-runtime-lib=dll`, linking with
lld-link (`-fuse-ld=lld`) and archiving with the `llvm-ar` beside it. It is
LLVM-mingw's code path in `build_cxx_argv` with the MSVC ABI underneath:
the same `-std=`/`-fno-rtti`/`-ffp-contract=`/`-O`/`-MD -MF`/Clang PCH (`-include-pch`,
`-fpch-validate-input-files-content`)/ThinLTO/`-fsanitize=`/ccache handling,
and MSVC's STL, `/MD` CRT, COFF file names (`.lib`, `.dll` + `.lib` + `.pdb`)
and `windows-x86_64-clangcl` bundles. Section GC is lld-link's
`-Wl,/OPT:REF` and `-Wl,/OPT:ICF` (both spelled either way, since lld-link
has link.exe's defaults), with `-ffunction-sections -fdata-sections` on the
objects. No Developer Command Prompt is needed: the driver finds Visual
Studio and the Windows SDK itself, as LLVM-mingw needs no environment
(cli.md, `--windows-toolchain`). Two predicates in `src/backend/cxx_invoke.h`
keep the families apart: `uses_cl_syntax` (cl.exe's argv) and
`uses_msvc_abi` (cl.exe or clang-cl: file names, CRT, the STL compat rule).

`backend=clang-cl` makes the SCons build tree (`build/scons/<key>-clangcl/`,
whose natpy is linked from the objects of `build/scons/<key>/obj`: the backend
does not change natpy) build its stdlib bundles and run the harness with `--windows-toolchain
clang-cl` and no `--cxx`/`--ar`, which exercises the autodetection; the
sanitizer runtimes under the compiler's `lib/clang/<major>/lib/windows` are put
on the harness's `PATH`. The stdlib's Xbox recipes (`xbox-one`,
`xbox-series`) are clang-cl's: `-march=btver2`/`-march=znver2`, through which
Clang also decides `vzeroupper`, and the console libraries passed as `-L`/`-l`;
neither they nor their MSVC templates (`xbox-one-msvc`, `xbox-series-msvc`,
`/arch:AVX`/`/arch:AVX2`) are published (`runtime/python/natpy_stdlib/pyproject.toml`).

### Linux — clang

```bash
scons -j8 target_platform=linux-desktop
```

Uses clang from `PATH`. `natpy` needs glibc 2.29 or newer (2019: Debian 11, Ubuntu 20.04, RHEL 9), whose
`posix_spawn_file_actions_addchdir_np` starts a child in another directory without a `fork`; a program it compiles does
not. `mode=retail` builds and runs on Debian trixie (clang 19,
libstdc++, arm64), and that `natpy` builds the `web-*` stdlib variants and
WebAssembly programs with emsdk; the fixture battery, `test_cpp` and the
end-to-end scripts pass there. CI runs them on Ubuntu x86_64 with clang 19 (§5), and a retail build links with lld and its own libstdc++ for the compiler wheel. A source tree without git
metadata (a container build's copy) passes `version=<v>` to stamp the version
`git describe` would otherwise provide. Only the `test_*` aliases need the
oracle's Python 3.14; building `natpy` and the stdlib does not.

### In a browser — natpy as WebAssembly

`scons web_compiler` builds natpy itself with Emscripten (`tools/build_natpy_wasm.py`) into
`build/natpy-wasm/natpy.mjs` and `natpy.wasm`, for a page that compiles without a server. No release publishes it.

- The page creates the module, writes the sources, `runtime/include/` and a `web-wasm32` stdlib bundle into its
  in-memory file system, and calls `callMain` with natpy's arguments. `--check` and `-c` need nothing else.
- A browser has no processes, so `run_process` (`src/backend/process.cpp`) calls
  `Module.natpyRunProcess(argv, {cwd, env, unset})`, which runs the tool synchronously over the same files and returns
  `{code, output}`, or `{error}` when it cannot. A page that supplies a C++ compiler this way gets full builds; without
  the function natpy reports that it cannot run the compiler.
- The host triple is `web-wasm32`. The parser's CPython sources are configured for 32 bits, without `mmap`, `dlopen` or
  `fork`, at the end of `src/frontend/cpython_glue/pyconfig.h`.
- natpy runs on one thread there: pass `-j 1`.

`tests/web/compiler.mjs` checks this under Node with a stand-in for the C++ compiler; natpy's own test does not run a
Clang built as WebAssembly.

### Portability rules the source obeys

- **Paths:** all filesystem work goes through `std::filesystem`; module
  paths are normalized to `/`-separated dotted names internally regardless of
  the host separator (the `a.b.c ⇔ a/b/c.py` mapping in
  [modules.md §1](../03-semantics/modules.md) is host-independent).
- **Executable name:** `natpy` / `natpy.exe`; docs refer to `natpy.exe` when
  discussing Windows specifically.
- **Text encoding:** every narrow string natpy holds — arguments, paths,
  environment values, diagnostics, JSON — is UTF-8. On Windows `natpy.exe` and
  the C++ unit tests embed `src/natpy.manifest` (through `src/natpy.rc`, linked
  by `builder/scons_main.py` for both toolchains), which makes UTF-8 their
  active code page: `main`'s argv, `getenv`, the C runtime's narrow file
  functions and `std::filesystem`'s conversions of narrow strings are then
  UTF-8 as well, with LLVM-mingw's libc++ and MSVC's STL alike, so a path
  naming characters outside the system's ANSI code page reaches natpy intact.
  Windows honors the setting from Windows 10 version 1903; an older Windows
  keeps the ANSI code page, and natpy then handles only paths that code page
  can spell. Process spawning converts explicitly: `run_process` passes a
  UTF-16 command line and environment, and writes the response file of a long
  command line as UTF-8 for a GNU-style tool and as UTF-16LE after a byte
  order mark for an MSVC-style one (`cl`, `link`, `lib`), which reads a file
  without one in its own ANSI code page. The file holds one argument per
  line, except that `cl`'s `/link` and every linker option after it share one
  line, the only layout in which `cl` passes them to the linker. A `ccache` before 4.12 gets its
  arguments in that code page too and fails on a non-ASCII one, so a compile
  with a non-ASCII argument runs the compiler without it. `cl.exe` reads
  natpy's own sources in the ANSI code page, so a non-ASCII string literal
  there is a `u8` literal spelled with `\U0000XXXX` escapes (the emoji of
  `src/cli/terminal.cpp`). When stderr or stdout is a console, natpy sets its
  output code page to UTF-8 for the run and restores it on exit, so a console
  shows the same UTF-8 the harness and every other reader of a pipe get. The programs natpy builds do not embed the manifest (see Open design
  questions).
- **Process spawning** goes through one small platform-abstracted helper,
  `src/backend/process.{h,cpp}` (`run_process`): the backend (S7) compiler and
  archiver, the `env-script`/`vcvars` environment capture and project mode's
  child `natpy` runs all use it, with an explicit per-child environment and
  working directory. Everything else is standard C++20.
- **Line endings and hashing:** `SrcHash` (pipeline §3) is computed over raw
  bytes, so a file's hash is identical across platforms only if its bytes are
  identical — the repo enforces LF via `.gitattributes` so caches are portable
  across a mixed team.
- **Runtime headers** are pure standard C++20 and carry the `object`-name
  guard for `<windows.h>` already noted in
  [memory-model.md](../01-type-system/memory-model.md).

## 4a. Resource layout — how `natpy` finds its own files

`natpy` compiles **no absolute path into the binary**. Every resource is
located at a fixed offset from the running executable, so the same binary
works wherever it is copied, and two machines compiling identical source
produce identical objects (a baked-in path would land on the compile command
line and stop any `ccache` entry from ever being shared).

There is one contract, and the build tree deliberately mirrors the installed
layout so a single set of offsets serves both.

**Packaged** (`bin/`, `include/`, `lib/`, `share/`, produced by `scons
package` — see [packaging.md](packaging.md)). On Windows this flat tree *is*
the staged directory zipped up directly, executable at `<stage>/bin/natpy.exe`:

```
<stage>/bin/natpy.exe
<stage>/include/{natpy_rt/, sgcl/, miniz.h}
<stage>/lib/natpy/stdlib/natpy_stdlib-<version>+<flavor>.natpylib/
```

On macOS the same tree is staged one level deeper, under a real `NatPy.app`
bundle (`packaging.md` §2), the executable moved to `Contents/MacOS/natpy`:

```
NatPy.app/Contents/MacOS/natpy
NatPy.app/Contents/Info.plist
NatPy.app/Contents/Resources/include/{natpy_rt/, sgcl/, miniz.h}
NatPy.app/Contents/Resources/lib/natpy/stdlib/natpy_stdlib-<version>+<flavor>.natpylib/
```

Narrower than the old CMake `cmake --install` tree in one remaining way: no
`share/natpy/tools/natpy_ast_dump.py` copy (see packaging.md §1). The
stdlib's `.py` sources are not shipped at all — the stdlib is a bundle of
headers, serialized interfaces and archives — and there is no
`include/natpy_stdlib/` or umbrella header.

`resolve_install_prefix()` in `src/driver/install_layout.cpp` identifies an install/package
prefix by probing candidate directories for `include/natpy_rt/object.h`
(including a `Contents/Resources` fallback for the macOS bundle layout
above), then locates the stdlib bundles at the fixed
`<prefix>/lib/natpy/stdlib/`.

**Build tree**, the executable at `build/scons/<cache_key>/bin/natpy`
(`<cache_key>` = `"<mode>-<target_platform>-<toolchain>"`, e.g.
`local_debug-macos-desktop-clang` — see `builder/model.py`'s `cache_key()`):

```
build/scons/<cache_key>/bin/natpy
build/scons/<cache_key>/obj/...
build/scons/<cache_key>/stdlib/bundles/natpy_stdlib-<natpy version>+<flavor>.natpylib/
```

The build tree nests the executable two levels deep (`<cache_key>/bin/`) and
keeps the stdlib bundles in a sibling `stdlib/bundles/` directory, which is
why `stdlib_locations()` (`install_layout.cpp`) includes the fixed
`<exe>/../stdlib/bundles/` candidate next to the install-prefix one
(`<prefix>/lib/natpy/stdlib/`, plus executable-relative `lib/natpy/stdlib`
offsets). A build tree holds the flavor of its own mode (`o0` for
`local_debug`/`testing`, `o3-lto` for `retail`); other flavors are built by
invoking `natpy --emit library` directly (or through a variant,
[project-config.md](project-config.md)). No environment variable locates the
stdlib: `NATPY_PREFIX` / `NATPY_INSTALL_PREFIX` (the install prefix) and
`NATPY_CACHE_DIR` are the only resource-location overrides.

An LTO stdlib carries the bitcode of the compiler that built it, and natpy
refuses one from another compiler version, so `-flto` against a released
`o3-lto` bundle fails on a machine with a newer Apple Clang. `scons -j8
mode=retail stdlib` rebuilds it with the local compiler, into
`build/scons/retail-<target>-<toolchain>/stdlib/bundles/`, where that build's
`bin/natpy` finds it. Another flavor goes beside it with the same two steps the
build runs, once per backend and then merged (here `o3`, what a plain `-O3`
asks for; `R` is the build tree, `V` its natpy version as `natpy --version`
prints it, `W` any scratch directory):

```sh
for be in gc no_gc; do
  $R/bin/natpy --emit library --no-stdlib --linkage static --lib-name natpy_stdlib --lib-version $V -O 3 \
      $([ $be = no_gc ] && echo --no-gc) --native-archive $R/stdlib/lib/libnatpy_miniz.a \
      -I runtime/python/natpy_stdlib --out-dir $W/$be/out --cache-dir $W/$be/cache -o $W/$be \
      --cxx clang++ --ar ar runtime/python/natpy_stdlib
done
$R/bin/natpy --bundle-merge $W/gc/natpy_stdlib-$V+o3.natpylib $W/no_gc/natpy_stdlib-$V+o3.natpylib \
    -o $R/stdlib/bundles
```

**Installed in a virtual environment** — the compiler wheel that `uv` installs
([wheel-distribution.md §4.3](wheel-distribution.md#43-the-compiler-wheel)).
The wheel's `.data/scripts/` lands in the environment's `Scripts/` (`bin/` on
POSIX) and its `.data/data/` over the environment's root, so the packaged tree
reappears relative to `<venv>/`, with the executable one level below it, and
the payload wheels of libraries and of `natpy-stdlib` add per-target bundles:

```
<venv>/Scripts/natpy.exe                 (<venv>/bin/natpy on POSIX)
<venv>/include/{natpy_rt/, sgcl/, miniz.h}
<venv>/lib/natpy/stdlib/natpy_stdlib-<version>+<flavor>.natpylib/       # the host stdlib
<venv>/lib/natpy/bundles/<target>/<name>-<version>+<flavor>.natpylib/   # libraries and natpy-stdlib, per target
<venv>/lib/natpy/dists/<dist>.json                                      # umbrella markers
<venv>/lib/natpy/recipes/<dist>.toml                                    # published target recipes (project-config.md section 12)
<venv>/pyvenv.cfg
```

`resolve_install_prefix()` recognizes `<venv>` through the `<exe dir>/..`
candidate, since `include/natpy_rt/object.h` is there, and the bundles under
`lib/natpy/bundles/<target>/` take part in the stdlib precedence of
[05-stdlib/module-resolution.md §2.1](../05-stdlib/module-resolution.md#21-where-the-bundle-is-found-and-which-flavor-is-used).

**The running executable.** Every offset above derives from the *real* path of
the running executable, not from `argv[0]`: `backend::current_executable_path`
(`src/backend/process.{h,cpp}`) asks the operating system
(`GetModuleFileNameW`, `_NSGetExecutablePath` followed by `realpath`,
`/proc/self/exe`) and falls back to `argv[0]`, searched on `PATH` when it has
no directory part. An `argv[0]` made absolute against the working directory
would be wrong for a natpy launched through `PATH`, through a virtual
environment's script directory or through a symlink; the real path is right for
all three.

**No bootstrap copy for a virtual environment.** `home_prefix`
([packaging.md §1](packaging.md#first-run-bootstrap-into-home)) copies an
installed prefix into a per-user cache so a read-only install tree is usable. A
prefix that holds a `pyvenv.cfg` is a virtual environment and is never copied:
the copy would read `site-packages` and every installed bundle. For any other
prefix the copy is limited to natpy's own subtrees: `include/natpy_rt`,
`include/sgcl`, `include/miniz.h`, `lib/natpy/stdlib` and `share/natpy`.

Resolution is **fixed and deterministic — never a filesystem search**: the
override variable (`NATPY_PREFIX`/`NATPY_INSTALL_PREFIX`), then the
install/package prefix if `resolve_install_prefix()` found one, then a set of
fixed executable-relative offsets. Nothing walks parent directories looking
for a match, so a layout that does not hold fails visibly (the "stdlib flavor
… not found in <dir>" / no-bundle-root diagnostic lists every directory
tried) rather than resolving to something unintended. Two things look like
exceptions and are not: a directory the user passes (`--lib-search`, `--venv`,
or the environment project mode discovers) is *listed*, not searched upward,
and the one upward walk natpy performs is for the project's `pyproject.toml`
([project-config.md §2](project-config.md#2-activation-and-discovery)) — the
project is the user's input, not one of the compiler's own resources.

No PCH appears in either layout. A PCH is only valid for a translation unit
compiled with a matching target and flags, so one built by whoever built
`natpy` cannot be trusted on a consumer's machine; S7 compiles its own from
the runtime prelude into the project's output directory instead.

## 5. Continuous integration

GitHub Actions runs `scons` directly on hosted runners (`.github/workflows/ci.yml` and `release.yml`):

| Job | Runner | Toolchain | `scons test` arguments | Compiled besides |
|---|---|---|---|---|
| Windows x64 | `windows-2025` | LLVM-mingw clang | `target_platform=windows-desktop toolchain=mingw coverage=1` | `web_smoke web_compiler`: the browser payload, a program run under Node, and natpy itself as WebAssembly |
| macOS arm64 | `macos-15` | Apple Clang | `target_platform=macos-desktop toolchain=clang coverage=1` | the `ios-*-o0` stdlib bundles |
| Linux x64 | `ubuntu-24.04` | Clang 19 | `target_platform=linux-desktop coverage=1` | - |

Each platform's battery runs in three parts, on a machine each (`test_part=K/3`, [testing.md §9](testing.md)). A last job joins
what all of them measured and runs the coverage gate ([testing.md §11](testing.md#11-coverage)).

Every job builds with `mode=testing` for the host architecture alone; only the release's macOS package passes
`universal=1`, because a universal compile takes about twice as long per translation unit. `scons test` is the
`test_harness` + `test_cpp` alias ([testing.md](testing.md)). No job passes `-j`: SCons and the harness size their
parallelism by the machine's CPUs and available memory. No job builds with MSVC or clang-cl, and none builds
anything for a console: `toolchain=msvc`, `backend=clang-cl` and the Xbox recipes stay supported for whoever has the
toolchains. A tag builds and publishes the wheels ([packaging.md §5](packaging.md#5-wheels)). Triggers, caches and
the release are described in [`builder/BUILDER.md`](../../builder/BUILDER.md), "CI and releases".

## Open design questions

- **The code page of the programs natpy builds on Windows.** natpy itself runs
  with UTF-8 as its active code page (§4, "Text encoding"); a program it links
  does not, so the runtime's narrow `argv` and file functions take a NatPy
  `str` (UTF-8) in the system's ANSI code page. Embedding the same manifest in
  every linked program, or moving the runtime to the wide Win32 functions, is
  undecided.
- **Which LLVM clang-cl builds with.** `--windows-toolchain clang-cl` uses the
  Clang of the Visual Studio installation, whose LLVM major version moves with
  Visual Studio updates; a ThinLTO bundle is refused by a consumer of another
  major (`compat.toolchain`), so a team that shares such bundles has to hold its Visual Studio at
  one version. Fetching a pinned official LLVM (as `builder/mingw_support.py`
  fetches LLVM-mingw) and pairing it with Visual Studio's STL and the Windows
  SDK would decouple the two; it is not done.
- **lld-link for console titles.** The clang-cl Xbox recipes link with
  lld-link; MSBuild's `ClangCL` toolset links with link.exe by default, and
  whether the GDK supports lld-link for a submitted title is unconfirmed (the
  binaries link and import only console-legal DLLs).

## See also

- [pipeline.md](pipeline.md) — the stages each `src/` directory implements.
- [cli.md](cli.md) — the command-line options (`--cxx`, `--emit`, …) this
  layout serves.
- [testing.md](testing.md) — the `tests/` tree and the CI harness.
- [architecture.md](../00-overview/architecture.md) — the CPython AST-dump
  mechanism and runtime-library packaging decision.
- [packaging.md](packaging.md) — turning `scons package`'s staged tree this
  document describes into a portable Windows `.zip` and an unsigned macOS
  `.dmg` (packaging the `natpy` compiler itself — distinct from
  library-bundles.md, which packages a *project's* compiled output).
- [library-bundles.md](library-bundles.md) — `interface_io.{h,cpp}` above,
  and `natpy --bundle-merge`'s multi-slot `.natpylib` assembly.
- [project-config.md](project-config.md) — `src/project/`: the
  `pyproject.toml` model and project mode.
- [wheel-distribution.md](wheel-distribution.md) — `src/package/` and
  `builder/wheel_support.py`: the wheels, and the virtual-environment layout
  §4a recognizes.
