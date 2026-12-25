# NatPy

[![Coverage](https://raw.githubusercontent.com/Guayacan-studio/NatPy/main/tests/coverage/badge.svg)](https://github.com/Guayacan-studio/NatPy/blob/main/tests/coverage/README.md)

An ahead-of-time compiler that transpiles statically-typed Python modules into idiomatic, native C++.

## Status

NatPy is under active implementation. The engineering specification is complete and lives in [`docs/`](docs/README.md); the compiler itself is being built incrementally.

## Documentation

- **User manual:** Start with [`docs/user-manual.md`](docs/user-manual.md) ([español](docs/user-manual-es.md)) — a short how-to: install, build, what differs from plain Python, and what is not supported yet.
- **Engineering spec:** See [`docs/README.md`](docs/README.md) for the authoritative specification, including type system, runtime library, and language semantics.
- **Contributor conventions:** See [`AGENTS.md`](AGENTS.md) for agent and contributor guidelines.

## Building

```bash
scons
```

`target_platform=<windows-desktop|macos-desktop|linux-desktop>` and
`toolchain=<clang|mingw|msvc>` select cross-target/cross-toolchain builds;
`mode=<local_debug|testing|retail>` selects the optimization/LTO/debug-info
flavor (default `local_debug`). See [`builder/BUILDER.md`](builder/BUILDER.md)
for the full `ARGUMENTS` reference.

`scons -c` (with the same arguments and aliases used to build) removes the
build outputs; deleting `build/scons` wipes every tree.

## Building for other targets (consoles, ARM64, Android, ...)

NatPy has no per-platform code paths. A *target* is just a **label** plus a
**recipe** — the compiler, archiver, flags, defines and libraries that build for it.
A project writes each recipe once, as a **variant** in its `pyproject.toml`, and builds it by name:

```toml
# pyproject.toml
[project]
name = "mylib"
version = "1.2.0"

[tool.natpy]
emit = "library"
optimize = 3
lto = true

[tool.natpy.variants.android-arm64]
target = "android-arm64-v8a"
cxx = "${NDK_BIN}/aarch64-linux-android24-clang++"
ar = "${NDK_BIN}/llvm-ar"
lto-cache = false                 # the LTO-cache link flag is spelled for the host

[tool.natpy.variants.android-arm64.env]
NDK_BIN = "${ANDROID_NDK_HOME}/toolchains/llvm/prebuilt/${NDK_HOST_TAG:-linux-x86_64}/bin"

[tool.natpy.variants.ps5]
target = "ps5"
publish = false                   # a template: the SDK is not in this repository
cxx = "${SCE_PROSPERO_SDK_DIR}/host_tools/bin/prospero-clang.exe"
```

```bash
natpy --list-variants           # what the project builds (JSON)
natpy --variant android-arm64   # builds that recipe: one bundle per memory-model backend, merged
```

`natpy` with no inputs reads the first `pyproject.toml` it finds from the current directory upward
(it must have a `[tool.natpy]` table); the settings, layers, `${VAR}` interpolation, the build environment (`vcvars`, `env-script`) and worked
examples for Android, Xbox GDK, PlayStation and macOS (including Objective-C sources) are in
[`docs/04-compiler-internals/project-config.md`](docs/04-compiler-internals/project-config.md).
Libraries built this way ship as Python wheels that `uv` installs per target
([`docs/04-compiler-internals/wheel-distribution.md`](docs/04-compiler-internals/wheel-distribution.md)).

A variant lowers to the classic command line, which stays the contract (and what the test
harness uses). The same flags build a library bundle (including the stdlib) and consume it:

| Flag | Role in a recipe |
|---|---|
| `--cxx <path>` | Target compiler. A basename of `cl`/`cl.exe` selects the MSVC argv shape; anything else is probed with `--version` and treated as Clang/GCC. |
| `--cc <path>` | C compiler for `.c` and `.m` extra sources (default: the `--cxx` driver). |
| `--ar <path>` | Archiver (`lib.exe`, `llvm-ar`, a vendor `ar`). |
| `--ccflags` / `--cxxflags` / `--ldflags` | Flags for every compile / the C++ compile / the link: `--target=`/`-march=`, sysroot, libraries. The singular `--ccflag`/`--cxxflag`/`--ldflag` take one argument, never split. |
| `-D NAME[=V]` / `--include-dir <dir>` | Defines and include directories for the emitted C++, the extra sources and the PCH. |
| `--target <label>` | Names the `lib/<label>/<backend>/` slot a bundle is written to / linked from. Free-form (`gdk-x64`, `ps5`, `windows-arm64-msvc`, `android-arm64-v8a`). |
| `--extra-source <file>` / `--link-input <file>` | Native C, C++, Objective-C and Objective-C++ sources to build with the program, and prebuilt archives to ship in the slot or link (`--native-archive` is the old spelling). |
| `--export-ldflag <flag>` | Linker flags a library hands to its consumers' link. |
| `--lib-search <dir>` / `--venv <dir>` | Directories of installed `*.natpylib` bundles, instead of one `--lib` per bundle. |

The stdlib is built for a target the same way: it is a project of its own, so
`natpy --project runtime/python/natpy_stdlib --variant <variant>` builds both memory-model
backends and merges them, as `scons stdlib_bundle` does for the host. Its `pyproject.toml` lists the
host variants and `${SDK}`-driven templates for the consoles and Android, for their owners to complete.
Consuming a bundle uses the same recipe, from the same variant:

```bash
natpy --variant ps5             # imports the bundles `uv sync --extra ps5` installed for the target
```

Per-target sketches (the SDK environment — `INCLUDE`/`LIB`, NDK, SDK roots — is yours to provide):

- **Xbox (GDK, clang-cl)**: nothing for the consoles is published. With the GDK installed, build the stdlib payload yourself (`natpy --project runtime/python/natpy_stdlib --variant xbox-series-o0 --emit wheel`) and copy the `xbox-*` recipes of `runtime/python/natpy_stdlib/pyproject.toml` into your project; see [`project-config.md`](docs/04-compiler-internals/project-config.md) section 11.3.
- **Windows ARM64**: `target = "windows-arm64-msvc"` with `cxx = ...\Hostx64\arm64\cl.exe` (MSVC), or `target = "windows-arm64-gnu"` with `cxx = "aarch64-w64-mingw32-clang++"` and `ar = "aarch64-w64-mingw32-llvm-ar"` (LLVM-mingw).
- **PlayStation (clang)**: `target = "ps5"`, `cxx = <SDK>/bin/<vendor>-clang++`, `ar = <SDK>/bin/<vendor>-ar`, `ccflags = ["--sysroot=..."]`.
- **Android (NDK)**: `target = "android-arm64-v8a"`, `cxx = $NDK/.../bin/aarch64-linux-android24-clang++`, `ar = $NDK/.../bin/llvm-ar`.
- **Browser (Emscripten)**: `recipe = "natpy-stdlib:web"` (published: `target = "web-wasm32"`, `em++` and `emar` from `PATH`, WebAssembly exceptions) with `backends = ["no_gc"]` and an `output` ending in `.html`.

Verified by building the full stdlib under a made-up triple with custom defines and linking an
app against it; a consumer asking for a triple the bundle lacks gets a hard error. Caveats:

- The recipe is not stored in the bundle: only the triple label, toolchain family, LTO, sanitizers,
  C++ standard and MSVC CRT are checked. Consume with the same variant (or the same flags).
- For Clang with the MSVC ABI use `--windows-toolchain clang-cl` (Visual Studio's `clang++.exe`, GNU-style flags);
  `--cxx clang-cl.exe` itself, the `cl`-syntax driver, is refused.
- `scons` itself only knows desktop targets for building `natpy` and the host stdlib; other targets
  are built with variants (or the classic flags). Cross-built binaries can't be run by the test harness.
- `-pthread` is added based on the machine running `natpy`, not the target; pass it via `ccflags`/
  `ldflags` (`--ccflag`/`--ldflag`) if your target needs it. The LTO-cache link flag is spelled for
  the host too: set `lto-cache = false` (`--no-lto-cache`) for a cross target.

## Distribution

Portable Windows/macOS release archives are built by `scons package
mode=retail`; see
[`docs/04-compiler-internals/packaging.md`](docs/04-compiler-internals/packaging.md)
for the archive layout and how to build one locally. Releases ship as Python wheels in NatPy's own package index, <https://pypi.guayacan.studio/simple/>
(`natpy-compiler` for the compiler, `natpy-stdlib` for the standard library) that `uv` installs into a
project's virtual environment together with its NatPy libraries; see
[`docs/04-compiler-internals/wheel-distribution.md`](docs/04-compiler-internals/wheel-distribution.md).
To try a compiler, stdlib or library change in a project before it is released, build the wheels locally and
install them into the project's environment: [`docs/04-compiler-internals/local-wheels.md`](docs/04-compiler-internals/local-wheels.md).

## Testing

Run the CPython reference oracle (no compiler needed):
```bash
python tests/harness/run_tests.py --oracle-only
```

Run the differential test suite against a compiled natpy binary:
```bash
python tests/harness/run_tests.py --natpy build/scons/<cache_key>/bin/natpy
```

## License

MIT — see [`LICENSE`](LICENSE).
