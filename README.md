# NatPy

[![Coverage](https://raw.githubusercontent.com/Guayacan-studio/NatPy/main/tests/coverage/badge.svg)](https://github.com/Guayacan-studio/NatPy/blob/main/tests/coverage/README.md)

An ahead-of-time compiler that transpiles statically-typed Python modules into idiomatic, native C++.

## Quick start

You need [`uv`](https://docs.astral.sh/uv/getting-started/installation/) and a C++20 compiler, which NatPy hands the generated C++ to:

| | Compiler |
|---|---|
| macOS | `xcode-select --install` |
| Windows | `winget install MartinStorsjo.LLVM-MinGW.UCRT`, and a new Git Bash to run the commands below |
| Linux x86_64 | Ubuntu 24.04: `sudo apt install clang-19 lld-19`, then `export PATH=/usr/lib/llvm-19/bin:$PATH`. Debian 13: `sudo apt install clang lld`. Fedora 41 or later: `sudo dnf install clang lld`. Elsewhere: Clang 19 or later with `ld.lld`, and glibc 2.39 or later |

Then, in an empty directory:

```bash
mkdir -p src
cat <<'EOF' > pyproject.toml
[project]
name = "hello"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["natpy-compiler"]

[[tool.uv.index]]
name = "natpy"
url = "https://pypi.guayacan.studio/simple/"
EOF
cat <<'EOF' > src/hello.py
def fib(n: int) -> int:
    return n if n < 2 else fib(n - 1) + fib(n - 2)


def __main__() -> int:          # the program starts here; the result is its exit code
    print("Hello from NatPy!")
    print(f"fib(35) = {fib(35)}")
    return 0
EOF
uv sync
uv run natpy -O3 -flto -I src --main hello -o hello src/hello.py
./hello
```

`hello` is a native executable: it needs neither Python nor NatPy to run. The next steps -- type-checking, projects described in
`pyproject.toml`, libraries -- are in the [user manual](docs/user-manual.md).

## Goals

### Features

* 🚀 **Maximum performance**: Born to make Python as fast as low-level languages like Rust, C, C++.
* 💡 **No learning curve**: CPython 3.14 syntax compatible.
* 💻 **Multi-platform support**: Windows, Linux, macOS, Xbox, PS5, Android (any target with a C++20 compiler).
* 🔋 **Runtime**: Zero dependency on CPython at all. Bring your binaries wherever you have a C++ compiler. Unfortunately it means some Python libraries won't work out of the box, like numpy. But we will implement ours soon.
* 📈 **Optimizations**: No-GIL, No-JIT, real multi-threading, refcount elision, automatic borrowing, optional no-GC mode, zero-cost abstractions, generics programming, binary library distributions.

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
recipe = "natpy-stdlib:android-arm64-v8a"   # published with the stdlib; reads the NDK's programs from ${NDK_BIN}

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
published variants and `${SDK}`-driven templates for the consoles, for their owners to complete.
Consuming a bundle uses the same recipe, from the same variant:

```bash
natpy --variant ps5             # imports the bundles `uv sync --extra ps5` installed for the target
```

Per-target sketches (the SDK environment — `INCLUDE`/`LIB`, NDK, SDK roots — is yours to provide):

- **Xbox (GDK, clang-cl)**: nothing for the consoles is published. With the GDK installed, build the stdlib payload yourself (`natpy --project runtime/python/natpy_stdlib --variant xbox-series-o0 --emit wheel`) and copy the `xbox-*` recipes of `runtime/python/natpy_stdlib/pyproject.toml` into your project; see [`project-config.md`](docs/04-compiler-internals/project-config.md) section 11.3.
- **Windows ARM64**: `target = "windows-arm64-msvc"` with `cxx = ...\Hostx64\arm64\cl.exe` (MSVC), or `target = "windows-arm64-gnu"` with `cxx = "aarch64-w64-mingw32-clang++"` and `ar = "aarch64-w64-mingw32-llvm-ar"` (LLVM-mingw).
- **PlayStation (clang)**: `target = "ps5"`, `cxx = <SDK>/bin/<vendor>-clang++`, `ar = <SDK>/bin/<vendor>-ar`, `ccflags = ["--sysroot=..."]`.
- **Android (NDK)**: `recipe = "natpy-stdlib:android-arm64-v8a"`, or `android-x86_64` for the emulator (published), with `NDK_BIN` naming the `bin` directory of the NDK's Clang; `emit = "shared"` builds the one `.so` an app loads. See [`project-config.md`](docs/04-compiler-internals/project-config.md) section 11.2.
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
