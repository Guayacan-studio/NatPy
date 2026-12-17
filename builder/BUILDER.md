# NatPy SCons build

SCons builds the `natpy` compiler, the stdlib bundle (for both the GC and
no-GC memory-model backends), the test suite (fixture harness + C++ unit
tests) and the distributable package. Only macOS arm64 (Apple Clang) is
verified end to end; see "Verification status".

## Why SCons

A mtime-based up-to-date check is unreliable on a network-mounted (SMB)
workspace: a checkout or the SMB client itself can leave a source file's
mtime older than a build output that is stale relative to it, so the build
silently skips a rebuild it should have done. SCons supports content-hash
change detection natively (`env.Decider("content")`): a source's bytes, not
its timestamp, decide staleness. It also needs no symlink tricks, so it works
from a plain checkout, including on shared/mounted workspaces.

This build covers NatPy's own compiler, not the generated-code build for
compiled `.py` projects (that is `natpy`'s own driver, see
`docs/04-compiler-internals/pipeline.md`).

## Structure

`SConstruct` at the repo root is a one-liner calling
`builder.scons_main.main()`.

- `builder/model.py` -- the build vocabulary: `BuildMode`/`HostPlatform`/
  `TargetPlatform`/`ToolchainKind` as `StrEnum`s; a frozen
  `dataclasses.dataclass` `BuildRequest` whose `.create()` classmethod
  resolves policy once from raw CLI-ish inputs; `cache_key()`;
  `NativeBuildPlan`/`NativeBuildDirectories` describing resolved output
  paths; `REQUEST_ENV_KEY`/`BUILD_PLAN` env keys for stashing resolved state
  on the SCons `Environment`.
- `builder/scons_main.py` -- parses `ARGUMENTS`, builds the `Environment`
  (compiler selection, `env.Decider("content")`), fetches/prepares the
  CPython AST bridge source and (for a mingw-toolchain build) the llvm-mingw
  toolchain, declares the `natpy_cpython_ast` and `natpy` object compiles,
  links `natpy`, declares the stdlib/test/package aliases, sets
  `env.Default(...)`.
- `builder/cpython_ast_support.py` -- fetches/extracts the native AST
  bridge's pinned CPython 3.14.6 source tree into
  `~/.cache/natpy/cpython-3.14.6/`, idempotently. Skips if `Python/ast.c` is
  already present; `NATPY_CPYTHON_SOURCE_DIR` points at an already-extracted
  tree; `NATPY_SKIP_CPYTHON_FETCH=1` forces an offline failure instead of
  reaching out to GitHub. Falls back to `curl` when the host Python's TLS
  trust store cannot verify GitHub's certificate.
- `builder/mingw_support.py` -- downloads/caches the project-hosted
  llvm-mingw archive (UCRT x86_64), extracts it under
  `~/.cache/natpy/llvm-mingw/`, and resolves CC/CXX/AR/RANLIB/LINK plus the
  PATH overlay SCons needs. Only called for `ToolchainKind.MINGW`.
- `builder/emscripten_support.py` -- provides the Emscripten SDK that builds the
  stdlib's browser payloads (`web-wasm32`): the one `EMSDK` names, or emsdk at a
  pinned version installed once under `~/.cache/natpy/emsdk/`, plus the PATH
  overlay and the Node a child process needs. Only called when a leg builds a
  variant of a `wheel_support.EMSCRIPTEN_TARGETS` target or runs `scons web_smoke`.
- `builder/stdlib_support.py` -- the stdlib bundle build (see below).
- `builder/packaging_support.py` -- staging and archive logic for
  `scons package`, and the stdlib wheel commands (see below).
- `builder/wheel_support.py` -- the compiler wheel and the release checks, in
  standard-library Python only (no SCons import), so it also runs as a script:
  the `git describe` -> PEP 440 mapping, the deterministic wheel writer, the
  Mach-O minimum-OS reader behind the macOS platform tag, the `check-release`
  gate of the Jenkinsfile and its self-test (see "Wheels").
- `builder/BUILDER.md` -- this file.

`env.Decider("content")` is applied to the whole build. `.sconsign.dblite`
(SCons's signature database) is gitignored; deleting it forces a full
content re-hash on the next build.

Not part of the build: an `install` step, a PCH (the PCH is
`natpy`'s own per-project concern, `docs/04-compiler-internals/pipeline.md`
§3), a compiler-cache wrapper around SCons's compiler invocations, and
warning/strict flags for NatPy's own sources. (`natpy`'s C++ backend does
auto-detect a `ccache` on `PATH` for the code it emits, in
`src/backend/cxx_invoke.cpp::find_cache_tool()`; that is separate from this
build.)

## Usage

```sh
# one-time: any scons on PATH works; no other pinned dependency mechanism
pip install scons

# build natpy; the first run also fetches the CPython AST bridge source.
# Without -j, SCons runs as many jobs as the CPUs and the available memory hold.
scons

# resulting binary
./build/scons/local_debug-macos-desktop-clang/bin/natpy --help
```

Supported `ARGUMENTS`:

| Argument | Meaning |
|---|---|
| `mode` | `local_debug` (default), `testing`, `retail` -- see "Build flavors" |
| `toolchain` | `clang`, `mingw` or `msvc`; wins over the platform default |
| `backend=clang-cl` | Windows desktop only: the tree's stdlib bundles and the harness use `--windows-toolchain clang-cl` (see "Toolchains"); natpy itself is still built by `toolchain`. The cache key gets `-clangcl`; natpy's objects stay in the tree without it (`compiler_key()`), so after a plain build only natpy's link runs |
| `target_platform` | `windows-desktop`, `macos-desktop` or `linux-desktop` |
| `universal=1` | macOS arm64+x86_64 fat build, deployment target macOS 13.3 (macOS + clang only) |
| `version` | explicit package version (see "Packaging") |
| `wheel=1` | `scons package` also writes the compiler wheel (see "Wheels") |

Besides `natpy`, `stdlib`, `package` and the test aliases, `stdlib_wheels` and
`stdlib_umbrella_wheel` build the stdlib's wheels (see "Wheels").

The mode, toolchain and platform (plus `-universal`/`-tsan` suffixes) are
folded into `BuildRequest.cache_key()`, so each combination gets its own
`build/scons/<cache_key>/{bin,obj,...}/` tree, e.g.
`build/scons/local_debug-macos-desktop-clang/`.

`scons -c <same arguments and aliases>` removes a tree's outputs, including
the whole stdlib bundle directories and the harness work directory of the
requested aliases; deleting `build/scons` wipes every tree.

## Build flavors (`mode=`)

`BuildMode` is the single axis controlling optimization level, LTO and
debug-info emission for the `natpy` binary, the CPython AST bridge, and the
stdlib bundle built for the test harness. The mode also names the stdlib
flavor the tree holds: `local_debug` and `testing` -> `o0`, `retail` ->
`o3-lto`.

| `mode=` | Optimization | LTO | Debug info | Used by |
|---|---|---|---|---|
| `local_debug` (default) | none (`-O0`/`/Od`) | no | yes (`-g`/`/Z7`) | local edit/compile/debug cycles |
| `testing` | none (`-O0`/`/Od`) | no | no | CI Build/Test stages (see Jenkinsfile) |
| `retail` | full (`-O3`/`/O2`) | yes (`-flto`/`/GL`+`/LTCG`) | no | `scons package` |

`testing` is deliberately unoptimized: CI only needs correctness, and `-O3`
makes MSVC's optimizer dominate the run time (applied both to `natpy` and to
every fixture's own compile, see `run_tests.py`'s `_MODE_FLAGS`).

MSVC debug info is always `/Z7` (embedded in each object), never `/Zi`: a
shared `vcNNN.pdb` written by parallel `cl.exe` processes fails with `C1041`.
This holds both for SCons's own compiles and for everything `natpy` compiles
(`src/backend/cxx_invoke.cpp`, which covers the stdlib bundle and every
fixture).

## Stdlib bundle

The stdlib is an ordinary `.natpylib` library bundle
(`docs/04-compiler-internals/library-bundles.md`,
`docs/05-stdlib/module-resolution.md`). `builder/stdlib_support.py` and the
corresponding block in `scons_main.py`'s `main()` build it.

For each memory-model backend (`gc`, `no_gc`; `--no-gc` selects the
intrusive-refcounting arm of the `runtime/include/natpy_rt/*.h` backend
`#ifdef`s), SCons runs the just-built `natpy` once:

```
natpy --emit library --no-stdlib --lib-name natpy_stdlib --lib-version <natpy version> \
      [flavor flags] [--no-gc] --native-archive <libnatpy_miniz.a> \
      -I runtime/python/natpy_stdlib runtime/python/natpy_stdlib -o <parent dir>
```

then merges the per-backend bundles with
`natpy --bundle-merge <gc bundle> <no_gc bundle> -o <bundles dir>` into one
bundle per flavor:
`build/scons/<cache_key>/stdlib/bundles/natpy_stdlib-<natpy version>+<flavor>.natpylib`.

`natpy` discovers and compiles the whole stdlib itself from the one source
directory; there is no per-module output list and no stdlib `.py` source is
copied into the build tree. The vendored miniz static library
(`libnatpy_miniz.a`, needed by the `zlib` module; plain C built once from
`third_party/miniz/miniz.c`) is passed as `--native-archive`, so it ships
inside the bundle's slot and is linked through the manifest's `link` list.

**One flavor per build mode.** `local_debug` (`-O 0 -g`) -> `o0`; `testing`
(`-O 0 --no-line-directives`) -> `o0`; `retail` (`-O 3 -flto`) -> `o3-lto`.
The flavor id is derived from the flags by `flavor_id()`
(`src/driver/flavor.{h,cpp}`; `-g` is not part of it). The `os`/`os-lto` flavors (`-O s`) are
published for every published target, the Xbox consoles included, by the `stdlib_wheels` variants; any other flavor
(`-fsanitize=address`, ...) is produced by invoking
`natpy --emit library` directly with those flags and `-o` pointing at a
bundles directory; it is not an SCons target. A consumer whose flags derive a
flavor the build tree lacks gets a hard error listing the available flavors
(`--stdlib-flavor` overrides).

The aliases `stdlib` and `stdlib_bundle` build the bundle and the miniz
archive. `env.Depends()` ties the bundle to the `natpy` executable, to every
`runtime/python/natpy_stdlib/` source and to the runtime headers under
`runtime/include/` -- coarser than a per-file scan, but always correct.

The built `natpy` finds the bundle at the fixed `<exe>/../stdlib/bundles/`
(`resolve_stdlib_bundle_root()` in `driver.cpp`); no environment variable is
involved. `third_party/sgcl` is header-only from this build's point of view:
an include path consumed only by the GC backend, with nothing of it compiled
separately.

## Tests

### Fixture harness (`scons test_harness`)

Runs `python3 tests/harness/run_tests.py --natpy <built-natpy>
--cxx <cxx> --shared-subset` (with no `-j`: the harness schedules its jobs over
every CPU and the memory available, `docs/04-compiler-internals/testing.md`
section 9; in `o0` trees also `--stdlib-bundle` with the tree's static stdlib
bundle, for `test_stdlib_bundle_e2e`; plus `--windows-toolchain msvc` when the toolchain is MSVC; with
`backend=clang-cl`, `--windows-toolchain clang-cl` and no `--cxx`/`--ar`, with the
Clang sanitizer runtimes of Visual Studio on `PATH`).
The harness differential-tests every fixture under both the `gc` and `no-gc`
backends (`docs/04-compiler-internals/testing.md`) by invoking the built
`natpy` once per backend; each invocation implicitly registers this tree's
stdlib bundle (flavor `o0`, derived from the harness's `-O 0` flags), so a
fixture only ever emits and compiles its own project modules.

It depends on the built `natpy`, the stdlib bundle, and an explicit
(non-glob) walk of every file under `tests/cases/`, `tests/errors/` and
`tests/multi/`, done once in Python at graph-construction time
(`_enumerate_test_fixture_files()`). It is marked `env.AlwaysBuild()` so a
test run re-executes on request instead of a stale stamp standing in.

### C++ unit tests (`scons test_cpp`)

Executables from the hand-written sources under `tests/unit/` and
`runtime/tests/`. Each `tests/unit/<name>.cpp` is linked with fresh compiles
of the `src/` translation units its subject can call (a unit-test
environment cloned from natpy's own, so the same include paths and defines),
and `src/` units shared by several tests are compiled once:

- `natpy_interface_io_roundtrip_test` -- `src/sema/interface_io.cpp`.
- `natpy_cxx_invoke_msvc_test` -- `src/backend/cxx_invoke.cpp` and
  `src/backend/process.cpp`.
- `natpy_json_test` -- `src/frontend/json.cpp`.
- `natpy_cli_args_test` -- `src/cli/{args,config}.cpp`.
- `natpy_backend_process_test` -- `src/backend/{process,cxx_invoke}.cpp`.
- `natpy_package_test` -- `src/package/*.cpp` and the natpy-only miniz
  object (`third_party/miniz/miniz.c` compiled in natpy's environment,
  with `MINIZ_NO_ZLIB_COMPATIBLE_NAMES`, and also linked into `natpy`).
- `natpy_pyproject_test` -- `src/project/pyproject.cpp` (which compiles the
  header-only `third_party/tomlplusplus`), `src/package/*.cpp`, the CLI,
  `src/driver/flavor.cpp` and the miniz object.
- `natpy_bundle_search_test` -- `src/driver/bundle_search.cpp`,
  `src/package/pep.cpp`, `src/frontend/json.cpp`, `src/driver/flavor.cpp`; it
  also covers the header-only `src/driver/native_build.h` and
  `src/driver/pch_freshness.h`, which have no executable of their own.
- `natpy_runtime_tests_gc` -- `runtime/tests/runtime_tests.cpp`, compiled
  against `runtime/include`/`third_party/sgcl`.
- `natpy_runtime_tests_no_gc` -- the same source compiled with
  `-DNATPY_RT_NO_GC` and no SGCL include path.
- `natpy_string_storage_test_gc`, `natpy_string_storage_test_no_gc` --
  `tests/unit/string_storage_test.cpp` (through `test_check.h`) against
  `runtime/include`, one build per memory model like the runtime tests.
- `natpy_wheel_support_test` -- not a C++ test: it runs
  `python builder/wheel_support.py` (the standard-library self-test of the
  wheel support) with the Python that runs `scons`. It checks the PEP 440
  mapping against `tests/unit/data/pep440_git_describe_vectors.txt` (the file
  `src/package/pep.cpp` is tested against too), the compiler-wheel writer
  (layout, RECORD hashes, determinism, execute bits, the recursive DLL
  selection), the macOS platform tag on synthetic Mach-O files, the release
  gate (including the recipe file and the marker of the `natpy-stdlib` umbrella),
  and `runtime/python/natpy_stdlib/pyproject.toml` (every key and scope, the
  recipes the umbrella publishes, the recipe each variant names and the path
  rules of a published recipe). It needs no build output, so it passes on any host.

The `tests/unit/` tests check through `tests/unit/test_check.h`
(`NATPY_CHECK`, `NATPY_CHECK_EQ`, `NATPY_REQUIRE`, ending `main` with
`natpy::test::finish`) rather than `assert`: `mode=testing` and
`mode=retail` define `NDEBUG`, which turns `assert` into nothing.

`runtime/include/` is header-only, so "two backends" means two compiles of
one source file with a different definition. Each executable is built with
`env.Program()` and run via an `env.Alias()` whose action returns the
subprocess's exit code (non-zero fails the build). All of them are
`env.AlwaysBuild()`.

### Runtime DLLs on Windows (LLVM-mingw)

A program the LLVM-mingw toolchain built imports its runtime DLLs
(`libc++.dll`, `libunwind.dll`, `libwinpthread-1.dll`) by bare name, and Windows
takes the first copy on `PATH` when none sits next to the executable. Another
llvm-mingw earlier on the agent's `PATH` holds older copies of the same names,
and a program built against the newer headers then dies with
`STATUS_ENTRYPOINT_NOT_FOUND` (0xC0000139). So the C++ test runner and the
harness runner put the toolchain's own runtime directories first on `PATH`
(`mingw_support.resolve_llvm_mingw_runtime_dirs`: the toolchain's host `bin/`
and its `<triple>/bin/`; the harness runner puts the directory of the built
`natpy.exe` ahead of them), and a stale llvm-mingw elsewhere on `PATH` cannot
shadow them. The other toolchains have no runtime directories to add.

### Aliases

`scons test` depends on both `test_harness` and `test_cpp`. `scons test_shared`
runs the fixture harness again with `--linkage shared` against the tree's
`-shared` stdlib twin, in `test-work-shared/` (it skips the grammar fuzzer and
the end-to-end scripts of `--no-library-bundle-e2e`, which `test_harness`
already runs). CI does not run it: `test_harness` builds and runs every program
once more against the shared stdlib, under the default backend. None of the test aliases, nor `stdlib`/`stdlib_bundle`, nor
`package`, nor `stdlib_wheels`/`stdlib_umbrella_wheel`, is part of
`env.Default(...)`: the default target is exactly `natpy`.

## Version stamping (`src/cli/config.cpp`)

`src/cli/config.cpp` reads a `NATPY_VERSION` macro (defaulting to `"unknown"`
via its own `#ifndef` guard) into `Config::version`. It identifies the whole
`natpy` build: it is printed by `natpy --version`, folded into
`global_config_hash`, and keys the installed-tree bootstrap cache directory
in `driver.cpp`'s `bootstrap_home_prefix()`.

`scons_main.py`'s `_resolve_config_cpp_stamped_version()` computes it once, as
a plain Python `subprocess` call at graph-construction time (it is metadata
about the checkout, not a build action). The format is `git describe --tags`
(no `--always`), plus a `-dirty` suffix whenever `git status --porcelain`
reports anything outstanding, tracked or untracked. Every failure mode (not a
git repo, no reachable tag, git missing) resolves to the literal `"unknown"`
rather than failing the build.

**Scoped to one translation unit.** The value changes on nearly every commit
and on any dirty tree. A compiler cache keys on the full command line,
`-D` flags included, so a project-wide define would defeat per-TU caching on
every change. Instead `main()` gives `src/cli/config.cpp` its own
`config_cpp_env = natpy_env.Clone()` carrying the one extra `NATPY_VERSION`
define; the `NATPY_SOURCES` loop builds that source through it and every
other source through `natpy_env`. A version change therefore recompiles
exactly `config.o` plus the `natpy` link. The same clone-and-override shape
scopes `Py_BUILD_CORE` to `parser_native_env`.

**Quoting.** The value is a C string literal, so it must reach the compiler
with its quotes. The `CPPDEFINES` tuple carries backslash-escaped quotes
(`f'\\"{value}\\"'`) so they survive SCons's value-quoting; the CPython
bridge's `SOABI` define uses the same convention
(`("SOABI", '\\"cpython-314-darwin\\"')`).

## Toolchains

| Toolchain | Selection | Notes |
|---|---|---|
| Clang | default on macOS/Linux | `/usr/bin/clang`/`clang++` on macOS, `clang`/`clang++` from `PATH` on Linux |
| LLVM-mingw | default on Windows | acquired by `mingw_support.py` |
| MSVC | explicit: `toolchain=msvc` | see below |
| clang-cl (backend only) | explicit: `backend=clang-cl` | Visual Studio's Clang for the MSVC ABI, autodetected by natpy (`VCINSTALLDIR`, else vswhere's `Microsoft.VisualStudio.Component.VC.Llvm.Clang`); compiles the stdlib bundles and the fixtures, not natpy. No Developer Command Prompt needed |

`toolchain=<clang|mingw|msvc>` wins over `default_toolchain()`'s
platform-based pick. A plain `target_platform=windows-desktop` build resolves
to mingw; MSVC is only used when `toolchain=msvc` is passed. The Jenkinsfile
selects the toolchain explicitly for every leg (`toolchain=mingw|clang`, plus `backend=clang-cl` on the clang-cl
leg); no leg builds with MSVC.

Windows builds link `pathcch`/`bcrypt` and swap `dynload_shlib.c` for
`dynload_win.c` (plus `PC/invalid_parameter_handler.c`), for both Windows
toolchains. The vendored CPython C sources are compiled with `/w` under MSVC.

On Windows `natpy.exe` and every `tests/unit/` executable link the resource
`src/natpy.rc`, which embeds `src/natpy.manifest`: UTF-8 as the process's
active code page, the encoding of natpy's narrow strings
(`docs/04-compiler-internals/project-layout.md` §4, "Text encoding"). SCons's
`RES` builder compiles it with `rc.exe` under MSVC and with llvm-mingw's
`<triple>-windres` (`RC`, set by `mingw_support.py`) under LLVM-mingw, with
none of the C/C++ defines or include directories. The runtime tests do not
link it: they stand for the programs natpy builds, which have no manifest.

### MSVC

MSVC (`cl.exe`/`link.exe`/`lib.exe`, not clang-cl) is configured as part of
`Environment` construction. `_msvc_environment_arguments()` asks vswhere for the
newest Visual Studio 2026 (version 18) install that has the x86/x64 C++ tools
(Visual Studio and Build Tools alike) and hands its `vcvarsall.bat` to SCons:

```python
env = Environment(ENV=dict(os.environ), tools=["msvc", "mslink", "mslib"],
                  MSVC_USE_SCRIPT=r"...\18\BuildTools\VC\Auxiliary\Build\vcvarsall.bat", MSVC_USE_SCRIPT_ARGS="x64")
```

Without vswhere, or without such an install, it falls back to
`MSVC_VERSION="14.5"` and SCons's own registry/vswhere-based detection.

`tools` is passed explicitly so tool selection does not depend on SCons's
default tool-group ordering (which tries a GCC-shaped compiler before MSVC on
Windows). This populates `CC`/`CXX` with the discovered `cl.exe` and sets up
the `INCLUDE`/`LIB`/`PATH` a real compile needs. The 14.5 toolset is Visual
Studio 2026 (version 18); `"14.3"` is Visual Studio 2022. If a build reports "MSVC
version not found", that agent has no usable Visual Studio 2026 install (check
`vswhere -all -products *` and that the C++ x86/x64 tools component is present).

Flags layered on top of SCons's minimal `msvc` Tool defaults, all on the base
`Environment` so every later `.Clone()` inherits one profile:

- `/std:c++20`, `/EHsc`, `/GR`.
- Runtime linkage via `CCFLAGS` (it affects C and C++ alike): `/MDd` for
  `local_debug`, `/MD` otherwise.
- `local_debug`: `/Z7` + `/Ob0` + `/Od`, plus `/DEBUG` at link time.
  `testing`: `/Od` + `NDEBUG`, no debug info. `retail`: `/O2` + `/Ob2` +
  `NDEBUG`, with `/GL` + `/LTCG`.
- `/bigobj` is not added to SCons's own compiles of `natpy`; add it if one
  hits `C1128`. Code that `natpy` itself compiles (the stdlib bundle and every
  fixture) always gets `/bigobj`, `/Z7` when debug info is on, and `/MD`
  from `src/backend/cxx_invoke.cpp`; no `/RTC1` is used anywhere.

`mingw_support.prepare_llvm_mingw_toolchain()` is gated on
`request.toolchain == ToolchainKind.MINGW`, so an MSVC build skips the
llvm-mingw acquisition entirely.

## Packaging

`scons package` produces a distributable artifact from this build's own
outputs. It is an opt-in `env.Alias` depending on the built `natpy`
executable and the stdlib bundle(s) (which carry the headers, serialized
interfaces and per-backend archives, miniz included).
`builder/packaging_support.py` holds the staging/archive logic. The staged
`include/` is the runtime headers + vendored `sgcl/` + `miniz.h`; the bundles
land under `lib/natpy/stdlib/`. No stdlib Python sources, no
`include/natpy_stdlib/` and no umbrella header are shipped, and neither is
`tools/natpy_ast_dump.py` (the `--ast-bridge python` fallback helper).

`stage_package_contents()` stages natively against `NativeBuildPlan`
(`NativeBuildDirectories.executable_file`, the bundles directory and the
runtime/sgcl/miniz header trees). The Windows runtime-DLL bundling and zip
writing are reused from `tools/packaging/package_windows.py`
(`find_runtime_dll_dir()`, whose `mingw_bin_dir` override takes this build's
own `mingw_support.resolve_llvm_mingw_bin_dir()`, and `zip_stage_dir()`).

### Per platform

- **Windows** (`windows-desktop`): a portable `.zip`
  (`dist/natpy-<version>-windows-x86_64.zip`) with `natpy.exe`, the runtime
  headers and the stdlib bundle(s), flat, no installer. A mingw build also
  bundles `libc++.dll`/`libunwind.dll` next to `natpy.exe`; an MSVC build
  skips DLL bundling and assumes the VC++ Redistributable is installed.
- **macOS** (`macos-desktop`): a `.dmg`
  (`dist/natpy-<version>-macos-<arch>.dmg`, `macos-universal` for a universal
  build) wrapping a real `NatPy.app` bundle: `bin/`+`include/`+`lib/`+`share/`
  staged under `Contents/Resources/`, the executable at
  `Contents/MacOS/natpy`, plus `Contents/Info.plist`
  (`build_macos_app_bundle()`). `hdiutil create -volname <name> -srcfolder
  <NatPy.app> -ov -format UDZO <out>.dmg` wraps the (optionally signed and
  notarized) bundle; there is no styled Finder layout.
- **Linux**: no packaging format is defined. `scons target_platform=linux-desktop
  package` prints `[package] no packaging format defined for
  target_platform=linux-desktop; skipping` and writes a `skipped` stamp file.

### macOS codesigning, notarization and universal builds

Signing is driven by environment variables, matching the Jenkins credential
bindings of the `Package` stage of the `MacOS` leg (the credentials are bound
there and nowhere else, so a change-request build never sees them and never
signs or notarizes: `scons package` is an opt-in alias that only a tag runs):

- `SIGNING_IDENTITY` (a `Developer ID Application: ...` identity) signs the
  bundle with the hardened runtime (`codesign --deep --options runtime`).
  When also set, `APPLE_NOTARY_USR`/`APPLE_NOTARY_PSW`/`APPLE_NOTARY_ID`
  submit it to Apple's notary service (`xcrun notarytool submit --wait`) and
  staple the ticket (`xcrun stapler staple`). Anything unset degrades
  gracefully: no `SIGNING_IDENTITY` -> unsigned bundle (local/dev use);
  signed but missing notary credentials (or `NATPY_SKIP_NOTARIZE=1`) ->
  signed, not notarized. The decision table is in
  `packaging_support.build_macos_dmg()`'s docstring.
- `universal=1` builds a fat arm64+x86_64 binary. It is gated to
  `target_platform=macos-desktop toolchain=clang` in `main()` (`SystemExit`
  otherwise). `env.Append(CCFLAGS=["-arch", "x86_64", "-arch", "arm64",
  "-mmacosx-version-min=13.3"])` and the matching `LINKFLAGS` land on the base
  `env` before any `.Clone()`, so Apple Clang folds both architectures into
  one fat file at the compile and link steps with no separate `lipo` pass;
  macOS `ar`/`ranlib` already understand fat `.o` members, so the stdlib
  archives and the miniz archive come out fat too.
  `packaging_support.stage_name()` labels the package `macos-universal`,
  otherwise `macos-<platform.machine()>`. The deployment target
  (`packaging_support.MACOS_MIN_VERSION`, 13.3, the first macOS whose libc++ has
  floating-point `std::to_chars`, which the runtime headers use) is also exported to every
  command as `MACOSX_DEPLOYMENT_TARGET`: the flag covers SCons's own compiles,
  the variable the compiles `natpy` drives (the stdlib bundle), so the
  executable and the stdlib archives it ships share one floor, and the compiler
  wheel's `macosx_13_0_universal2` tag (wheel tags are major-granular) is true of both.
- **Install-prefix probe.** `driver.cpp`'s `resolve_install_prefix()` uses
  `include/natpy_rt/object.h` as the marker that a directory is a natpy
  install (with a `Contents/Resources` fallback for the app bundle), so a
  packaged `natpy` finds its runtime headers and then the stdlib bundle
  directory `<prefix>/lib/natpy/stdlib/` with no marker file or environment
  variable.

### Version string

`resolve_version()` in `packaging_support.py`: an explicit `version=`
argument wins (the Jenkinsfile feeds `env.TAG_NAME`); otherwise
`git describe --tags --always --dirty`; finally the literal `"dev"` when git
is unavailable, so `scons package` still works from a throwaway or shallow
checkout. This names the zip and the dmg only; the wheels take their version
from the `NATPY_VERSION` stamped into the binary (see "Wheels").

### Wheels

A tagged release also ships as Python wheels on the Forgejo PyPI registry
(`docs/04-compiler-internals/packaging.md` section 5; layouts in
`docs/04-compiler-internals/wheel-distribution.md`). Three SCons commands
produce them, all under `dist/`:

- **`scons package wheel=1`** also writes the compiler wheel
  `dist/natpy-<V>-py3-none-<platform>.whl` next to the zip or the dmg.
  `packaging_support.build_compiler_wheel()` stages the tree of the zip
  (`stage_package_contents()`, into `build/scons/<cache_key>/wheel-stage/`)
  and `wheel_support.build_compiler_wheel()` packs it: `bin/` becomes
  `.data/scripts/` (the environment's `Scripts/`, `bin/` on POSIX), `include/`
  and `lib/natpy/stdlib/` become `.data/data/` (over the environment's root).
  - `V` is the PEP 440 form of the `NATPY_VERSION` stamped into the binary,
    mapped by `wheel_support.version_from_git_describe` (the mapping of
    `src/package/pep.cpp`, both tested against
    `tests/unit/data/pep440_git_describe_vectors.txt`). An untagged or dirty
    tree gives a local version such as `1.1.post98+ge74ab12.dirty`: fine to
    build and install locally, refused by the release gate.
  - The platform tag is `win_amd64` on Windows and, on macOS, read from the
    executable's `LC_BUILD_VERSION` (`wheel_support.macos_platform_tag`):
    `macosx_13_0_universal2` for a `universal=1` build, the highest minimum OS
    among the slices otherwise. Linux has no compiler wheel.
  - A mingw build bundles the runtime DLLs `natpy.exe` really imports: a
    recursive `llvm-objdump -p` scan (the toolchain's own) intersected with
    `mingw_support.LLVM_MINGW_RUNTIME_DLLS`; every one of them when no objdump
    is found. The zip ships only `libc++.dll` and `libunwind.dll`.
  - The wheel requires `natpy-stdlib==V` and provides one extra per target the
    stdlib publishes, read from `natpy --project runtime/python/natpy_stdlib
    --list-variants` (so `natpy[ps5]` brings `natpy-stdlib[ps5]`).
- **`scons stdlib_wheels`** builds the stdlib's payload wheels. The stdlib is a
  NatPy library project of its own, `runtime/python/natpy_stdlib/pyproject.toml`
  (`{windows-gnu, windows-clangcl, windows-msvc, macos, ios-arm64, ios-simulator-arm64, web, xbox-one, xbox-series, xbox-one-msvc, xbox-series-msvc, linux-x86_64, linux-arm64}-{o0, o3-lto, os, os-lto}`
  variants, only `o0` and `os` for the MSVC ones, plus `publish = false` console and Android templates; the MSVC,
  `windows-clangcl` and Linux variants are `publish = false` too). For each published variant whose
  `target` is this toolchain's host triple (`windows-x86_64-gnu`, `macos-universal`) -- and, with
  `backend=clang-cl`, only the `xbox-one` and `xbox-series` payloads, compiled by Visual Studio's Clang against the
  GXDK headers (`GXDKLatest`; `wheel_support.STDLIB_LEG_ALIASES`), so that agent needs the GDK and Visual Studio's
  Clang component, and on macOS the `ios-arm64` and
  `ios-simulator-arm64` payloads, compiled by the same Apple Clang against the Xcode SDKs, and on LLVM-mingw the
  `web-wasm32` ones -- it runs the `natpy` this build produced:

  ```
  natpy --project runtime/python/natpy_stdlib --variant <v> --emit wheel \
        -o dist/natpy-stdlib --cxx <scons CXX> --ar <scons AR>
  ```

  with `env["ENV"]` as the process environment. A `backend=clang-cl` build passes neither `--cxx` nor `--ar`:
  its recipes say `windows-toolchain = "clang-cl"`, which natpy autodetects. The variants come from `--list-variants`, so the
  graph needs no knowledge of them. The result is
  `natpy_stdlib_<target>_<flavor>-<V>-py3-none-any.whl` per variant.
  A browser variant (`wheel_support.EMSCRIPTEN_TARGETS`) is the exception to that command line: it gets neither
  `--cxx` nor `--ar`, because its recipe names `em++` and `emar`, and its environment has the Emscripten SDK on
  `PATH`. `emscripten_support.py` provides the SDK the way `mingw_support.py` provides llvm-mingw: the one `EMSDK`
  names when it is set, otherwise emsdk `EMSDK_VERSION` downloaded (`NATPY_EMSDK_URL` overrides the archive),
  installed and activated once under `~/.cache/natpy/emsdk/`.
- **`scons web_smoke`** builds the `web-o0` payload, compiles `tests/web/smoke.py` against it with the settings of
  the stdlib's `web` recipe and runs the program under the SDK's Node; it fails unless the program ends with its
  sentinel line. It is the only check that executes WebAssembly (the fixture battery runs host binaries).
- **`scons stdlib_umbrella_wheel`** writes the metadata-only `natpy-stdlib`
  wheel (`natpy --project runtime/python/natpy_stdlib --emit umbrella-wheel -o
  dist/natpy-stdlib`), whose extras name every published target and which carries
  the stdlib's target recipes (`lib/natpy/recipes/natpy-stdlib.toml`, listed in
  the marker) that projects use as `recipe = "natpy-stdlib:<name>"`.

`wheel=1` only applies to the `package` alias; the other two are aliases of
their own. All three depend on the `natpy` executable node and are
`env.AlwaysBuild()`. The umbrella and the payloads share `dist/natpy-stdlib/`;
a payload's file name starts `natpy_stdlib_`, the umbrella's `natpy_stdlib-`.
Locally:

```sh
scons package wheel=1 stdlib_wheels stdlib_umbrella_wheel mode=retail
uv venv t
uv pip install --python t --no-index --find-links dist --find-links dist/natpy-stdlib natpy
```

To use these wheels in another project without a release, `tools/local_wheels.py` builds and installs them
([local-wheels.md](../docs/04-compiler-internals/local-wheels.md)).

`python builder/wheel_support.py` has more commands than its self-test:
`version <git describe>` prints the PEP 440 version of a string;
`stdlib-plan [--natpy <natpy>]` prints the stdlib project's variants (each with
the recipe it names) and the recipes it publishes as read from its
`pyproject.toml` and, with `--natpy`, compares them with what that
`natpy --list-variants` reports (exit 1 on a difference; the build itself takes
its variants and extras from natpy, so this is the independent check);
`check-release <tag> --compiler <glob> --umbrella <glob> --published <glob>` is
the gate of "Publishing the wheels".

## Jenkinsfile / CI

NatPy's CI pipeline invokes this SCons build. Its `Jenkinsfile` is maintained
outside this public repository; this section documents what it runs, so another
CI system can reproduce it.

### Triggers

- **PR** (`changeRequest target: 'main'`): on the LLVM-mingw and macOS legs,
  build (`scons ...`), then test (`scons test ...`, the `test_harness` +
  `test_cpp` alias: the fixture battery, the programs it builds once more
  against the shared stdlib (`--shared-subset`), the end-to-end scripts and the
  C++ unit tests). No stage passes `-j`: SCons runs as many jobs as the agent's
  CPUs and available memory hold, and the harness schedules its jobs over both
  (`docs/04-compiler-internals/testing.md` section 9). The test stage empties
  its harness work directory (`test-work`) before it runs and after it passes:
  stale fixture directories would otherwise grow a workspace by tens of GB.
  What carries over between runs is the agent's compile cache
  (`~/.cache/natpy/compile-cache`, or `NATPY_COMPILE_CACHE`;
  `docs/04-compiler-internals/pipeline.md` section 7b), keyed by content, so a
  run recompiles only what changed. Each leg also builds, never runs, the
  `o0` stdlib payloads of the targets no fixture runs on, with the wheels
  thrown away (`scons stdlib_wheels stdlib_variants=...`; `stdlib_variants` is
  a comma-separated list of fnmatch patterns over the variant names, and one
  matching no variant fails the build): the macOS leg `ios-*-o0` (device and
  simulator); the LLVM-mingw leg `web-o0` (the browser, with the Emscripten
  SDK the build fetches) and `xbox-series-o0,xbox-one-o0`, compiled by
  clang-cl through the `backend=clang-cl` tree, which shares natpy's objects
  with the leg's own tree, so natpy is only linked there, never compiled
  again. The clang-cl leg runs only on a tag. No packaging. Jenkins builds a
  change request merged with `main`, so the build and test of the merged result
  is what `main` would get: the `main`/`master` branch runs neither again. The
  whole battery against the shared stdlib (`scons test_shared`) and `scons
  web_smoke` (a browser program run under Node) are left to a run by hand;
  every other stdlib flavor of those targets to the tag build, which builds
  them all.
- **Tag** (`tag 'v*'`): package only; there is no build or test stage. A tag is
  expected to be cut from a commit that already went through a green PR run,
  which the pipeline does not re-verify at tag time. Each leg's `Package` stage
  builds `natpy` in retail mode itself (the LLVM-mingw one, with the browser's
  stdlib wheels besides its own; the clang-cl one, with the Xbox stdlib wheels;
  the macOS one, with the iOS ones). A final stage
  publishes the wheels (see "Publishing the wheels").

### Bootstrap

SCons manages the llvm-mingw toolchain (`mingw_support.py`), the Emscripten SDK
of the browser payloads (`emscripten_support.py`), the CPython
AST bridge source (`cpython_ast_support.py`) and the two git submodules it
compiles against (`submodule_support.py`) itself, so the pipeline has no
bootstrap step for any of them -- a tag build, which runs only the `Package`
stages, relies on that. `third_party/sgcl` and `third_party/tomlplusplus` are
real dependencies: header-only `CPPPATH` entries, sgcl's for the GC-backend
stdlib build and `natpy_runtime_tests_gc`, toml++'s for `natpy` itself (it
reads `pyproject.toml`) and the tests that compile `src/project/pyproject.cpp`.
`ensure_submodules` checks a sentinel header of each and runs `git submodule
update --init -- <path>` for one that is missing (a stat per
submodule otherwise); `NATPY_SKIP_SUBMODULE_UPDATE=1` turns that into an error
naming the submodule, for an offline machine. The Jenkinsfile's own
`git submodule update` in `prepare_workspace` is therefore redundant and kept
only as a cheap early step of the `Build` stages.
Building the Xbox payloads (the LLVM-mingw leg of a change request, the clang-cl leg of a tag) needs no Visual Studio
environment: natpy finds Visual Studio's Clang, the MSVC STL and the Windows SDK itself; a `windows11` agent has them
and the GDK. Its Visual Studio version is the oldest a console team can consume the Xbox wheels with
(`docs/04-compiler-internals/wheel-distribution.md` section 9).

### `CLEAN_BUILD` parameter

Wipes `build/scons`, the root of every `<cache_key>` subdirectory
(`builder/model.py`'s `build_plan_for_request()`), and `build/natpy-stdlib`,
where the stdlib wheels' project-mode builds keep their per-variant trees. The
whole tree is wiped rather than one subdirectory because one Windows leg uses
two: its own and the `-clangcl` one of the Xbox payloads, which keeps natpy's
objects in the first (`compiler_key()`).

### Test and package stages

`scons test <args>` runs both kinds of test per platform. `--natpy`,
`--cxx` and `--windows-toolchain msvc` are resolved inside `scons_main.py`
(the harness step reads the same `cxx` the build's `Environment` resolved),
so the Jenkinsfile passes none of them.

`scons package` receives `env.TAG_NAME` as `version=`. The Forgejo
`publish_package()` upload globs the output names listed under "Packaging"
(`.zip` for Windows, `.dmg` for macOS). The Apple signing environment
variables and the `security unlock-keychain` step are bound on the macOS
agent.

### Publishing the wheels

On a tag the legs also build and publish the wheels of "Wheels". Each leg
wipes `dist/` first, so a reused workspace never contributes the wheels of an
older tag, and then runs:

| Leg | Command (after `target_platform=... toolchain=... mode=retail`) | Publishes from its agent | Stashes for the last stage |
|---|---|---|---|
| Windows (LLVM-mingw) | `scons package wheel=1 stdlib_wheels stdlib_umbrella_wheel` | the `windows-gnu` payloads | the compiler wheel, the umbrella, the list of payloads it published |
| Windows (clang-cl) | `scons stdlib_wheels backend=clang-cl` (no `package`) | the `xbox-one` and `xbox-series` payloads | the list of payloads it published |
| macOS | `scons package wheel=1 stdlib_wheels` (`universal=1`) | the `macos` payloads | the compiler wheel, the list of payloads it published |

Payloads are hundreds of megabytes, so each leg runs `uv publish
--publish-url https://forgejo.example.org/api/packages/my-org/pypi
--check-url https://forgejo.example.org/api/packages/my-org/pypi/simple
dist/natpy-stdlib/natpy_stdlib_*.whl` itself, with the
registry's service-account credential bound as
`UV_PUBLISH_USERNAME`/`UV_PUBLISH_PASSWORD`; only the small wheels travel
through the controller as stashes. `--check-url` makes `uv publish` skip a file
the registry already holds, so re-running a tag build is safe (a rebuilt wheel
has different bytes, which the registry refuses under an existing file name:
see `docs/04-compiler-internals/wheel-distribution.md` section 8). The glob
`natpy_stdlib_*` matches the payloads and not the umbrella, whose name has a
hyphen after `natpy_stdlib`.

The final `Publish wheels` stage (agent `windows11`, tags only) unstashes the
three stashes and runs `python builder/wheel_support.py check-release <tag>`.
The gate fails the build unless every wheel's version, in its file name and its
METADATA, is the PEP 440 version of the tag (a leading `v` removed) and public,
every compiler wheel requires `natpy-stdlib==<that version>` and provides
exactly the extras the umbrella provides (Python writes the one and natpy the
other, so the targets must agree), and every payload the umbrella requires was
published by some leg (it is listed in a leg's published-payloads file), and the
umbrella carries `lib/natpy/recipes/natpy-stdlib.toml` for this release (written by
this version of natpy) while its marker lists exactly the recipes the stdlib project
publishes. Only then does it `uv publish` the `natpy-stdlib`
umbrella and, last, the compiler wheels: each requires `natpy-stdlib==V`, and no
consumer can resolve an umbrella whose payloads are missing. A published stdlib
variant that no leg builds -- a non-host target with `publish = true` -- makes
the gate fail instead of shipping an umbrella that points at a missing payload.

The generic pipeline for other NatPy projects
(`docs/04-compiler-internals/wheel-distribution.md` section 10, maintained
outside this repository) reads the build
matrix from `natpy --list-variants` and publishes the same way (payloads from
their agents, the umbrella last).

## Verification status

Verified on macOS arm64 with Apple Clang: `scons -j8` and `natpy --help`;
`scons test_cpp`; `scons test_harness`; the unsigned `scons package`
(including `universal=1`, whose `bin/natpy` and stdlib archives report
`x86_64 arm64` under `lipo -info`, and a mounted `.dmg` whose bundled
`natpy` compiles and runs a one-file program from outside the repo); and the
config.cpp stamping scoping (a version change recompiles `config.o` only).

Verified on Windows x64 with MSVC (`toolchain=msvc
target_platform=windows-desktop mode=testing`): SCons graph construction with
the Visual Studio 2026 environment from its `vcvarsall.bat`; the `natpy.exe` build and link (including the CPython
AST bridge with `dynload_win.c` and `pathcch`/`bcrypt`); `natpy --version`
carrying the stamped `NATPY_VERSION`, so the `/D` quoting works; the `stdlib`
alias for both backends merged into one `o0` bundle; the `test_cpp` runtime
unit tests for both backends; and `scons test_harness` (390 runs over 338
fixtures, 0 failed, about 15 minutes).

Verified on Windows x64 for the wheels: `python builder/wheel_support.py` (also
through `scons natpy_wheel_support_test`); the graph of `package wheel=1
stdlib_wheels stdlib_umbrella_wheel` with `scons -n` for mingw, and the
`universal=1` flags for a macOS request; a compiler wheel built from a staged
copy of a really built `natpy.exe` installs with `uv pip install` into a fresh
virtual environment, where `Scripts/natpy.exe --version` runs and `include/`
and `lib/natpy/stdlib/` land over the environment's root; the recursive DLL
scan against an llvm-mingw executable with both `llvm-objdump` and GNU
`objdump`; and the Groovy syntax of the CI pipelines plus a run of their
helper functions against stubbed steps.

Not verified:

- `scons package wheel=1 stdlib_wheels stdlib_umbrella_wheel` in
  `mode=retail`, the macOS platform tag on a real fat executable, and
  `uv publish --check-url` against the live Forgejo registry. The same
  pipeline is verified in `mode=testing` on Windows LLVM-mingw (including the
  `o3-lto` stdlib variant): its compiler wheel, installed with uv into a venv
  together with the stdlib payloads, builds a program outside the repository
  without `NATPY_PREFIX`, and `uv publish` was exercised only against a local
  registry; the live publishing flow is first exercised by a tagged Jenkins
  build.
- `mode=local_debug` and `mode=retail` on MSVC (`/Z7`+`/DEBUG`, `/O2`+`/GL`+
  `/LTCG`), and whether the `mode=retail` Windows zip runs standalone.
- Linux in CI: on Linux arm64 in a container (Debian, clang 19, libstdc++, GNU ld) the fixture battery
  passes against both stdlib linkages, with `test_cpp` and every end-to-end script, but no Jenkins leg
  runs Linux, and `package` defines no Linux format.
- The signed/notarized macOS path (needs a Developer ID certificate and a
  notary API key; first exercised by a tagged Jenkins release build), and a
  clean (non-dirty) resolved version against a real tagged checkout.
