# Project Configuration — `pyproject.toml` and Variants

> How a NatPy project describes its builds in the standard `pyproject.toml`:
> `[project]` (PEP 621) for metadata, `[tool.natpy]` for the NatPy settings,
> and `[tool.natpy.variants.<name>]` for one complete per-target recipe each
> (Windows with LLVM-mingw or MSVC, macOS, Linux, Android, Xbox GDK,
> PlayStation, ...). `natpy` run from the project directory, or
> `natpy --variant <name>`, lowers a recipe to the classic command-line
> invocations of [cli.md](cli.md) — one child `natpy` process per
> memory-model backend — and can pack the result into wheels
> ([wheel-distribution.md](wheel-distribution.md)). A *target recipe*
> (`[tool.natpy.recipes.<name>]`, §4.9) holds what is true of a target whatever
> the program is — toolchain, SDK environment, defines, flags — and a variant
> names one with `recipe = "..."`. The classic command line is
> unchanged: it is what every variant lowers to.

*Status: implemented. The model is `src/project/pyproject.{h,cpp}` and the
build loop `src/project/project_mode.{h,cpp}`, with the children's environment in
`build_environment.{h,cpp}` and the wheels in `project_wheels.{h,cpp}`; the bundle side is
[library-bundles.md §5](library-bundles.md#5-pipeline-integration) and what
tests them is in [testing.md §8](testing.md#8-library-bundle-round-trip).*

## 1. Why a project file

A NatPy *target* is a free-form label plus a *recipe*: the compiler, archiver,
flags, defines, libraries and SDK environment that build code for it
([library-bundles.md §3](library-bundles.md#3-the-natpylib-bundle-format)).
NatPy has no per-platform code paths, so a console, an Android ABI and a
desktop differ only in their recipe. On the classic command line a recipe is a
long list of flags, which in practice meant one wrapper script per target.
Project mode moves the recipe into the project:

- **One standard file.** `pyproject.toml` already holds a Python project's
  metadata and every tool's settings under `[tool.<name>]`. `[project]` carries
  the name, version and dependencies; `[tool.natpy]` the build settings;
  `[tool.natpy.variants.<name>]` one complete recipe for one target. Because
  dependencies are the ordinary `[project].dependencies`, a library that imports
  another NatPy library depends on it the way any Python package depends on
  another, and `uv` resolves, locks and installs the compiled bundles
  ([wheel-distribution.md](wheel-distribution.md)).
- **Lowered, not interpreted.** Every setting lowers to a classic flag (§6.1).
  The classic command line stays the one implementation of a build — and what
  the test harness and SCons keep using. A variant adds no capability a command
  line lacks, except the environment it builds in (§5.4).
- **Merged as data.** The layers (§5.2) are merged as typed data, never as
  pasted flag strings: command-line flags do not merge like settings (scalars
  are last-wins but lists accumulate, `-fsanitize=` unions, and apart from a few
  negations — `-g0`, `-fno-lto`, `--no-lto-cache`, `-fno-refcount-opt` — no flag
  removes what an earlier layer added). The merged recipe is rendered back into
  an argument list by `cli::to_argv`, which round-trips through `parse_args`
  (§6.2).
- **One process per backend.** The driver runs one build per process (the
  embedded CPython parser is initialized once per process), and a recipe's
  environment must never leak into natpy's own process, so project mode spawns
  natpy itself as sequential child processes through response files.

## 2. Activation and discovery

| Invocation | Mode |
|---|---|
| `natpy --project <file or dir> ...` | project, on that file (or the `pyproject.toml` in that directory) |
| any of `--list-variants`, `--variant <name>`, `--emit wheel`, `--emit umbrella-wheel` | project (the file is discovered unless `--project` is given) |
| no positional inputs, not `--bundle-merge`, and a project is found | project |
| `natpy [options] <inputs...>` | classic |
| `natpy --help`, `natpy --version` | answered before any `pyproject.toml` is read |

**Discovery** walks up from the current directory. The **first**
`pyproject.toml` found decides, whatever it contains: with a `[tool.natpy]`
table it is the project; without one the run stays classic. With no inputs it
then ends with the usual "no input modules found" error, preceded on stderr by
a note naming that file (`natpy: note: <file> declares no [tool.natpy] table, so
it is not a NatPy project; pass the modules to compile, or add a [tool.natpy]
table`). Only the project file is searched upward, as `uv` does; every
resource lookup stays fixed ([project-layout.md §4a](project-layout.md#4a-resource-layout--how-natpy-finds-its-own-files)).
The test harness and SCons always pass inputs, so they never trigger discovery.
A first `pyproject.toml` that is not valid TOML is not a NatPy project either:
an implicit discovery stays classic and the note carries the parser's message
and position. A project-only flag (`--variant`, `--list-variants`, a wheel emit)
that finds no `pyproject.toml`, or a first one without a `[tool.natpy]` table, is
a usage error naming the directory or the file.

**Usage errors** (exit 2) of project mode:

- positional inputs (the project's `inputs` key names the modules);
- `--bundle-merge` together with project mode (a discovered
  project included);
- `--emit wheel` or `--emit umbrella-wheel` without a project; `--emit wheel`
  on a variant that is not a library; `--emit umbrella-wheel` in a project with
  no library variant;
- a `--variant` that names no variant, and several variants with no
  `default-variant` and no `--variant` (reported as `config`-stage diagnostics
  without a position, §10);
- `--embed-source` together with native sources or link inputs (§7);
- a project-only flag (`--project`, `--variant`, `--list-variants`, a wheel
  emit) in an invocation that stays classic, such as `--variant` together with
  `--bundle-merge`.

A `pyproject.toml` named with `--project` that has no `[tool.natpy]` table, or
that is not valid TOML, is a configuration error (§10).

## 3. The project file

### 3.1 A minimal project

```toml
# pyproject.toml
[project]
name = "hello"
version = "0.1.0"

[tool.natpy]
main = "hello"       # the entry module: it declares __main__()
target = "host"      # build for the machine natpy runs on
optimize = 3
lto = true
```

With `src/hello.py` next to it, `natpy` builds `build/natpy/default/hello`
(`hello.exe` on Windows). `source-paths` defaults to `["src"]` and `inputs` to
the same list, so every module under `src/` is compiled. The classic
equivalent of what the child process runs (apart from the per-backend
`--out-dir` and `--cache-dir`, §6.2) is

```bash
natpy -O 3 -flto --main hello --target <host triple> -I src -o build/natpy/default/hello src
```

A project with several targets adds one `[tool.natpy.variants.<name>]` table per
recipe and builds one with `natpy --variant <name>` (§5.1, §11).

### 3.2 The `[project]` table

`[project]` follows PEP 621 and is required (the wheel and library names derive
from `name`). The accepted keys:

| Key | Notes |
|---|---|
| `name` | Required. The umbrella distribution is its PEP 503 normalization (`My_Lib.Core` → `my-lib-core`). |
| `version` | PEP 440 (any spelling; the canonical form is used). May instead be listed in `dynamic` (below); an application may declare none. |
| `description`, `keywords`, `classifiers`, `urls` | Copied into the wheels' metadata. `description` is one line, a `keywords` or `classifiers` entry a non-empty single line (a keyword has no comma), `urls` a table of `label = "url"` (a label has no comma, an address is one non-empty line). |
| `readme` | A path, or `{ file = "...", content-type = "..." }`, to a file inside the project directory: the umbrella wheel's long description. The content type is inferred from `.md`/`.markdown` (`text/markdown`), `.rst` (`text/x-rst`) or `.txt` (`text/plain`), and an extension that gives none needs an explicit one, which must be one of those three; an inline `text` is rejected. |
| `license` | An SPDX expression string, or `{ text = "..." }`. `{ file = "..." }` is rejected: use `license-files`. |
| `license-files` | Globs relative to, and inside, the project root, each matching at least one file; shipped under `.dist-info/licenses/`. |
| `authors`, `maintainers` | PEP 621 tables (`name`, `email`): an entry has a name or an email, each one line; an email holds an `@` and no space, `<`, `>` or comma. |
| `requires-python` | Accepted for `uv`'s resolver; never copied into wheels. |
| `dependencies` | PEP 508 requirement strings; the library's NatPy and plain Python dependencies. URL requirements (`name @ url`) are rejected. |
| `optional-dependencies` | Extras (two keys that normalize alike are an error). A key equal to a variant's normalized target is the *per-target dependency selection* of this project: `uv sync --extra <target>` installs the matching bundles (§8 `uv_sync_args`, [wheel-distribution.md §7](wheel-distribution.md#7-consumer-setup-with-uv)); a key equal to `<target>-<flavor>` selects one flavor of the target, and is refused when a published library variant of this project generates that flavor extra (§5.5). |
| `dynamic` | Only `"version"` is accepted. |

Rules:

- `scripts`, `gui-scripts` and `entry-points` are errors: a NatPy project
  ships bundles, not Python entry points.
- A `[build-system]` table is a warning: NatPy projects are not Python packages
  and set `[tool.uv] package = false`.
- `version-source = "compiler"` (a `[tool.natpy]` key) requires
  `dynamic = ["version"]` and gives the library natpy's own PEP 440 version —
  the stdlib project uses it. `version-source = "git"` requires it too and takes
  the version from the work tree: `git describe --tags --always --dirty` run in
  the project directory, mapped to PEP 440 by the same mapping as natpy's own
  version ([wheel-distribution.md §3](wheel-distribution.md#3-names-and-versions)),
  which is what `--lib-version git` does from the command line — so the CI
  template, identical in every project, needs no extra flag. The key sits in
  `[tool.natpy]` only and replaces; `--lib-version` beats it. With the default
  `version-source = "project"`, a dynamic version requires `--lib-version` on the
  command line. A library without any version is an error when it produces a
  bundle; `--check` and `-c` do not need one. A git error (no `git` on `PATH`, no
  work tree, a tag that is no PEP 440 version) is a `config` error at the
  `version-source` value; no reachable tag gives `0+g<hash>` and a warning. The
  command line's `--require-tag <tag>` gates whichever version results: it must
  be the public release the tag names, or the library's resolution fails
  ([cli.md §2](cli.md#2-options)). A monorepo describes the whole repository
  (every tag and every tracked file of it count), and a `-dirty` on CI usually
  means a step generated or modified a tracked file.
- A published version is a public PEP 440 version: no local segment
  (`1.2.0+dirty` is not one). A static `[project].version` with a local segment
  is an error whenever a library variant is published (`publish = true`). A
  local version that arrives otherwise (`--lib-version`, or
  `version-source = "compiler"` on an untagged tree) is fine for local builds
  and draws a warning when it is packed for publishing — `--emit wheel` of a
  published variant, `--emit umbrella-wheel` — because the tag check of the CI
  template is the release gate
  ([wheel-distribution.md §10](wheel-distribution.md#10-the-jenkins-flow)).
- A library dependency that names one of the library's *own* target extras
  (`dependencies = ["otherlib[ps5]"]` while a variant targets `ps5`) is a
  warning: it would force that payload on every consumer. Target extras are
  propagated to the dependencies automatically (§4.1 `plain-dependencies`,
  [wheel-distribution.md §4.2](wheel-distribution.md#42-the-umbrella-wheel)).
- A virtual environment inside one of the `inputs` directories is an error
  (natpy would compile the environment's Python files). The environment named
  by `--venv` or `venv` is checked even when it does not exist yet;
  `UV_PROJECT_ENVIRONMENT`, `<root>/.venv` and `VIRTUAL_ENV` only when they
  exist. `--list-variants` does not check.

## 4. The `[tool.natpy]` reference

Scope: **B** — only in `[tool.natpy]`; **V** — only in a variant table;
**BV** — in either, with the variant's value merged over the base's (§5.2).
*Merge* is how layers combine when several set the key: **replace** (the later
layer wins), **append** (lists concatenate in layer order), **per key** (tables
merge key by key). Paths are relative to the project root (the directory of
`pyproject.toml`) unless absolute; `cxx`, `cc` and `ar` resolve against the
root only when they contain a path separator, otherwise they are looked up on
`PATH`. **Unknown keys are errors**, reported at the key's line and column, and
so is a key written in a scope that does not accept it.

### 4.1 Identity, layout and outputs

| Key | Type | Default | Scope | Merge |
|---|---|---|---|---|
| `emit` | `"binary"`, `"library"`, `"static"`, `"shared"` | `"binary"` if `main` is set, else `"library"` | BV | replace |
| `main` | dotted module name | none | BV | replace |
| `entry-name` | C identifier | `""` (the entry function is `main`) | BV | replace |
| `lib-name` | identifier (`[A-Za-z_][A-Za-z0-9_]*`) | normalized `[project].name` with `-` replaced by `_` | B | — |
| `version-source` | `"project"`, `"compiler"`, `"git"` | `"project"` | B | — |
| `source-paths` | paths | `["src"]` (the directory must exist) | BV | append |
| `inputs` | paths or dotted names | the `source-paths` | BV | append |
| `output` | path | binary: `<out-dir>/<variant>/<name>`; shared: `<out-dir>/<variant>/` and the library's own file name (`lib<name>.so`, ...; the `no_gc` backend's with `_no_gc`); library: `<out-dir>/<variant>` | BV | replace |
| `linkage` | `"static"`, `"shared"` | `"static"`; `emit = "shared"` is shared whatever it says | BV | replace |
| `deploy` | bool | `true` | BV | replace |
| `bundle-id` | bundle identifier | `org.natpy.<lib-name>` | BV | replace |
| `out-dir` | path | `build/natpy` | B | — |
| `wheel-dir` | path | `dist` | B | — |
| `venv` | path; expanded from the process environment alone (§5.3) | discovered (§9) | B | — |
| `default-variant` | variant name | the only variant, if there is exactly one | B | — |
| `plain-dependencies` | distribution names | `[]` | B | — |

`<name>` in the binary default is the `lib-name` (the normalized project name),
with `.exe` appended when the emit is `binary` and the target builds COFF programs, which Windows and the Xbox
consoles run only from a file named `*.exe` (a label that names `windows`, `msvc`, `mingw` or `gdk` or starts with
`xbox`: `windows-x86_64-gnu`, `gdk-x64`, `xbox-series`); any other label, `ps5` for one, gets no suffix, and an
explicit `output` replaces the whole default.
`<variant>` is the variant's name, or `default` when the base recipe is built. A
`binary` variant without `main` is an error, and a library ignores `main`.

`main` names the entry *module*; `entry-name` names the C symbol of the entry
function the generated bootstrap defines — `main` by default, or
`extern "C" int <entry-name>(int argc, char** argv)` when it is set, for a
program whose own `main` (a `sources` file, a platform layer) calls it
([modules.md §6.3](../03-semantics/modules.md#63-__main__---int-and-the-bootstrap-translation-unit---emit-binary-the-default)).
The name must be a C identifier that is not a C++20 keyword, not reserved
(`__*`, `_` plus an uppercase letter) and not `wmain`, `WinMain`, `wWinMain`,
`DllMain` or `_tmain`; it is checked where it is written (a config error at the
value) and is never interpolated. An empty string goes back to `main`, which is
how a variant undoes the base recipe's choice. Only `binary` variants, and
`shared` variants with a `main` (whose entry function defaults to
`natpy_<lib>_main`, [modules.md §6.6](../03-semantics/modules.md)), have an
entry function -- a `library` variant, whose shared bundle could carry one, never
gets `main`, so a library with an entry function is an `emit = "shared"` variant: for the other emits the key is ignored and a warning names it
(`--list-variants` and the wheel emits stay quiet).

`plain-dependencies` lists the `[project].dependencies` that are plain Python
packages: they get no per-target extra in the umbrella wheel, because
`numpy[ps5]` makes no sense
([wheel-distribution.md §4.2](wheel-distribution.md#42-the-umbrella-wheel)); a
NatPy library dependency is *not* listed here.

`inputs` entries are files, directories (walked recursively) or dotted module
names, and the inputs alone decide which modules are compiled, as on the classic
command line: an imported module that is not among them is an `unknown module`
error ([cli.md §1](cli.md#1-synopsis)). An entry that names an existing path
(relative to the project root) is that path, any other entry must be a dotted
module name, and a source path that is not a directory is an error.

The order of `source-paths` is a precedence: when several roots have a module of the
same dotted name, the earliest root's is compiled ([cli.md §1](cli.md#1-synopsis)), whatever
the order of `inputs`. A variant that replaces some modules lists its overlay directory first
(`source-paths = ["overlay", "src"]`).

### 4.2 Target and toolchain

| Key | Type | Default | Scope | Merge |
|---|---|---|---|---|
| `target` | label `[A-Za-z0-9._-]+`, or `"host"` | **required**, in the base or in every variant | BV | replace |
| `windows-toolchain` | `"mingw"`, `"msvc"`, `"clang-cl"` | `"mingw"` | BV | replace |
| `cxx`, `cc`, `ar` | string | autodetected as on the classic command line | BV | replace |
| `env-script` | `[script, args...]` | none | BV | replace |
| `vcvars` | Visual Studio architecture (`"x64"`, `"x64_arm64"`, ...) | none | BV | replace |
| `env` | table `NAME = "string"` | `{}` | BV | per key |
| `visual-studio` | table: `version`, `platform`, `working-dir`, `args`, `env`, `game-config`, `gdk-edition` | `{}` | BV | per key |

`target` is the platform-triple slot label ([library-bundles.md §3](library-bundles.md#3-the-natpylib-bundle-format));
`"host"` resolves to the host triple after the layers are merged — with the
merged `windows-toolchain`, so it gives `windows-x86_64-msvc`, `windows-x86_64-clangcl` or
`windows-x86_64-gnu` on Windows, `macos-universal` on macOS and
`linux-x86_64` or `linux-arm64` on Linux, after the architecture natpy runs on — and exists for local variants only (§5.2). `env-script`,
`vcvars` and `env` are described in §5.4; `vcvars` applies on Windows only and
draws a warning elsewhere. `"clang-cl"` needs no `vcvars`: like LLVM-mingw it
finds its own environment ([cli.md](cli.md), `--windows-toolchain`). `visual-studio` configures the project
`natpy --project . --emit-vcxproj <dir>` writes for the MSVC variants
([visual-studio.md §1](visual-studio.md#1-command-line-and-project-key)); it has no effect on a build.

### 4.3 Code generation and build behavior

| Key | Type | Default | Scope | Merge |
|---|---|---|---|---|
| `optimize` | `"0"` to `"3"`, `"s"`, `"z"`, or the integer 0 to 3 | `"0"` | BV | replace |
| `lto` | bool | `false` | BV | replace |
| `debug` | bool | `false` | BV | replace |
| `embed-source` | bool | `false` | BV | replace |
| `no-stdlib` | bool | `false` | BV | replace |
| `refcount-opt` | bool | `true` | BV | replace |
| `store-effect-pins` | bool | `true` | BV | replace |
| `native-numbers` | bool | `false` | BV | replace |
| `noexcept-inference` | bool | `true` | BV | replace |
| `forward-decl-imports` | bool | `true` | BV | replace |
| `rtti` | bool | `false` | BV | replace |
| `line-directives` | bool | `true` | BV | replace |
| `pch` | bool | `true` | BV | replace |
| `section-gc` | bool | `true` | BV | replace |
| `sanitize` | list of `"address"`, `"undefined"`, `"thread"` | `[]` | BV | replace |
| `backends` | list of `"gc"`, `"no_gc"` | libraries: `["gc", "no_gc"]`; every other emit: `["gc"]` | BV | replace |
| `stdlib-flavor` | flavor id | derived from `optimize`, `lto`, `sanitize` | BV | replace |
| `lto-cache` | path, or `false` | `<cache-dir>/lto` | BV | replace |
| `jobs` | integer, -1 or more (`0` and `-1` mean hardware concurrency) | hardware concurrency | BV | replace |

`optimize = "s"` (size) and `"z"` are the levels of a size-optimized project: `-Os`/`-Oz` for Clang and
GCC, `/O1 /Os` for `cl.exe`. At every level but `0`, an LLVM-mingw, Apple Clang or MSVC build also compiles with
per-function and per-data sections (`-ffunction-sections -fdata-sections`, `/Gy /Gw`) and links with dead-section
removal and identical-code folding ([cli.md §2](cli.md#2-options), `-O`; none for a `-g` MSVC link); `section-gc = false` (`--no-section-gc`) turns that off, for a cross
compiler whose linker is not the host's (a PlayStation or Android SDK driven from a Mac, say).

`optimize`, `lto` and `sanitize` determine the *flavor* of a library variant
(`o3-lto`, `o0-asan`, ... — [library-bundles.md §4a.1](library-bundles.md#4a1-flavor-id-and-bundle-naming));
`debug` is not part of the flavor. A library builds both memory-model backends
by default because a consumer picks one at its own build (`gc` or `--no-gc`);
the other emits build one backend, and naming both for them is an error.
`backends` must name each backend at most once. `lto-cache = false` omits the
host-spelled LTO-cache link flag, which a cross target's linker does not
understand (`--no-lto-cache`); `lto-cache = true` is rejected, since the
default directory is what omitting the key gives.

### 4.4 Native sources and flags

| Key | Type | Default | Scope | Merge |
|---|---|---|---|---|
| `sources` | paths of `.c`, `.cpp`, `.cc`, `.cxx`, `.c++`, `.m`, `.mm` files, with `*`, `**` and `?` globs | `[]` | BV | append |
| `include-dirs` | paths | `[]` | BV | append |
| `link-inputs` | paths | `[]` | BV | append |
| `runtime-files` | paths | `[]` | BV | append |
| `defines` | table `NAME = string, integer, true or false` | `{}` | BV | per key |
| `cflags` | one argument per element | `[]` | BV | append |
| `cxxflags` | one argument per element | `[]` | BV | append |
| `ccflags` | one argument per element | `[]` | BV | append |
| `objcflags` | one argument per element | `[]` | BV | append |
| `ldflags` | one argument per element | `[]` | BV | append |
| `binary-ldflags` | one argument per element | `[]` | BV | append |
| `export-ldflags` | strings, **not** interpolated at load | `[]` | BV | append |
| `export-ccflags` | strings, **not** interpolated at load | `[]` | BV | append |
| `export-defines` | table `NAME = string, integer, true or false`, **not** interpolated at load | `{}` | BV | per key |
| `export-include-dirs` | strings, **not** interpolated at load and never made absolute | `[]` | BV | append |
| `strict-exports` | bool | `false` | BV | replace |
| `extra-args` | one argument per element | `[]` | BV | append |

Flag lists are lists of *arguments*: an element is never split on whitespace
(`["-framework", "Foundation"]`, not `["-framework Foundation"]`), and an empty
element is an error. `cxxflags` and `ccflags` refuse a `-fsanitize…` argument,
also one that only appears once a variable is expanded: the stdlib flavor follows
the sanitizers, so a recipe says `sanitize = [...]` instead. `sources` globs
(`*` and `?` inside one path segment, `**` as a whole segment for any number of
directories, matched case-sensitively on every host) are expanded relative to
the project root; the matches of each pattern are sorted, so the order does not
depend on the host, and a file matched twice is used once. An expression that
matches nothing — or a plain path that names no file — is an error; each match
becomes one `--extra-source` (§7). The extension of a `sources` entry is checked
when the file is loaded, unless its last path segment holds a variable.
`defines` names are macro identifiers and their values strings or integers
(`NAME=value`); `true` defines `NAME` alone; `false` *removes* a definition made
by an earlier layer. A later layer's definition of a name replaces the value and
keeps the name's first position. The defines, include directories and `ccflags`
apply to the emitted C++, to the extra sources and to the precompiled header.
`export-ldflags` is stored
verbatim in the library's manifest and expanded at the *consumer's* link (§7;
[library-bundles.md §4](library-bundles.md#4-natpylib-manifestjson)).
`export-ccflags`, `export-defines` and `export-include-dirs` do the same for the
consumer's *compiles*: they are the library's `ccflags`, `defines` and
`include-dirs` that every consumer applies to its own C++ and C code (§7), stored
unexpanded and expanded in the consumer's environment; `strict-exports` turns the
absolute-path warning of §7 into an error. A library that needs a define for
itself and for its consumers sets both `defines` and `export-defines`; a binary
ignores all four, like `export-ldflags`.
`extra-args` is an escape hatch: its elements are appended verbatim after the
rendered child arguments.

### 4.5 Libraries

| Key | Type | Default | Scope | Merge |
|---|---|---|---|---|
| `libs` | bundle directories | `[]` (`--lib`) | BV | append |
| `lib-search` | directories of `*.natpylib` | `[]` | BV | append |
| `lib-flavor` | flavor id, or table `{ lib = flavor }` | none | BV | per key |

Libraries installed with `uv` need none of these: the discovered virtual
environment is searched automatically (§9). `libs` and `lib-search` are for
bundles that are not wheels; explicit `libs` precede searched bundles in the
library order ([library-bundles.md §5.2](library-bundles.md#52-consuming-a-bundle)).
`lib-flavor = "o0"` overrides the flavor for every searched bundle;
`lib-flavor = { otherlib = "o0" }` for one bundle.

### 4.6 Variant-only keys

| Key | Type | Default | Scope | Merge |
|---|---|---|---|---|
| `inherits` | variant name | none | V | — |
| `recipe` | recipe reference (§4.9): `"name"` or `"dist:name"`; `""` clears | none | V | — |
| `ci-label` | Jenkins label | `[tool.natpy.ci] default-label` | V | — |
| `publish` | bool | `true` | V | — |
| `wheel-group` | part of a distribution name, or `""` | none: a payload wheel per flavor | V | — |
| `file-groups` | array of tables (§4.8) | `[]` | V | append along `inherits` |

`publish = false` keeps a variant out of the umbrella wheel's extras, out of
the `(target, flavor)` uniqueness check and out of the CI publish step; console
templates and local-only variants use it (§11).

`wheel-group` packs several flavors of a target in one payload wheel, which keeps the number of distributions a
registry has to create small. The published library variants of one target with the same group and the same linkage
share the payload `<dist>-<extra>[-<group>][-shared]`: `""` names it after the target alone, and the shared twins are
always a wheel of their own. `--emit wheel` on any of them builds the whole group and writes that wheel, so a grouped
wheel never lacks a flavor. `--emit library` still builds one; it is also how to override a flavor or the target from
the command line, because on a grouped wheel such an option applies to every variant and is an error once two of them
coincide. An unpublished variant ignores the key and keeps a wheel of its own flavor. The
umbrella's extras stay the same, but a flavor extra then installs every flavor of the group. Two payloads that would
get one name without being one group are an error, and so are `docs` or `assets` on a grouped variant (§4.10): they
install under the payload's name.

`publish`, `wheel-group`, `ci-label` and `recipe` describe the variant's role rather than a build option,
so they are inherited along the `inherits` chain, the nearest one winning: a
variant derived from an unpublished or console-bound one stays so, and a variant derived
from one that names a recipe builds on that recipe too (`recipe = ""` drops it). A variant that
sets no `ci-label` anywhere on its chain takes `[tool.natpy.ci] default-label`,
else an empty label (the CI template then uses its plan agent).

### 4.7 `[tool.natpy.ci]`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `default-label` | Jenkins label | none | The `ci-label` of variants that set none. |
| `natpy-group` | dependency-group name | `"natpy"` | The `[dependency-groups]` entry that pins the compiler; the Jenkins template syncs it for the build and publish steps (its plan step always syncs `natpy`, since the plan is what reports this key). |
| `index-url` | URL | the template's constant | Overrides the registry's simple-index URL in the template. |
| `publish-url` | URL | the template's constant | Overrides the registry's upload URL in the template. |

Every value is a non-empty string; none is interpolated.

### 4.8 File groups

A project built for size (`optimize = "s"`) usually has a few files that must be fast. A *file group*
gives the files its globs select their own optimization level, LTO setting and compile flags, in a variant:

```toml
[tool.natpy.variants.release]
target = "windows-x86_64-gnu"
optimize = "s"
lto = true

[[tool.natpy.variants.release.file-groups]]
globs = ["src/engine/hot/**/*.py", "native/simd_*.c"]
optimize = 3                             # -O3 for these files, -Os for the rest
flags = ["-ffast-math"]                  # added after every flag of the variant

[[tool.natpy.variants.release.file-groups]]
globs = ["src/engine/legacy.py"]
lto = false                              # compiled to a native object even in an LTO build
override-flags = ["-DLEGACY=1"]          # the variant's ccflags/cxxflags/cflags/objcflags do not apply here
```

| Key | Type | Meaning |
|---|---|---|
| `globs` | non-empty list of patterns | Required. Relative to the project root; `*` and `?` inside one path segment, `**` as a whole segment (§4.4). |
| `optimize` | `"0"` to `"3"`, `"s"`, `"z"`, or the integer 0 to 3 | The group's `-O`. |
| `lto` | bool | The group's link-time optimization. |
| `flags` | one argument per element | Added to every language's compile flags *after* the variant's own. |
| `override-flags` | one argument per element | The variant's `ccflags`, `cxxflags`, `cflags` and `objcflags` do not apply to the group's files; these arguments take their place (and `flags` follow them). |

A group sets at least one of the last four keys; an unknown key is an error with a "did you mean". A group is a
*variant* key: `[tool.natpy]` has none, and a variant that `inherits` another gets the groups of its chain, root
first, before its own.

**Which files.** A group applies to the files its globs select among the sources the variant compiles: the `.py`
file of each module it emits and each `sources` file (`.c`, `.cpp`, `.m`, ...). Every glob must select at least one
such file, and a pattern that does not is an error at its line (a file group never silently does nothing). A
module a library bundle supplies is not compiled by the project and cannot be selected. When several groups select
one file they apply in order: a later `optimize` or `lto` replaces an earlier one, `flags` accumulate, and an
`override-flags` drops the flags an earlier group added.

**What stays.** The `-D` defines, the memory model's flags and the sanitizer flag always apply: a file compiled
without `-DNATPY_RT_NO_GC` would not link with the rest. `debug` and `section-gc` are the variant's. A file in a
group is compiled without the precompiled header, which was built with the variant's flags and is only valid for
them (the file pays the runtime prelude's parse time, a few hundred milliseconds).

**LTO.** `lto = false` in an LTO variant is allowed: the object is native and links into the LTO result. `lto = true`
in a variant that is not LTO is an error, since a bitcode object would end up in a library archive the bundle records
as non-LTO ([library-bundles.md §4a.3](library-bundles.md#4a3-consumer-compatibility-rules)).

**Flavor.** Groups are not part of the flavor ([library-bundles.md §4a.1](library-bundles.md#4a1-flavor-id-and-bundle-naming)):
an `optimize = "s"` variant is the `os` flavor whatever its groups say, and so links the stdlib's `os` bundle (§4.3).

The classic command line spells a group as `--file-group <glob>` followed by the `--group-*` options that apply to
the group opened last ([cli.md §2](cli.md#2-options)); globs there are relative to the working directory.

### 4.9 Target recipes

A *target recipe* is the part of a variant that is a fact about the target — the
toolchain, the SDK environment, the defines and flags the platform needs — as
opposed to what the program is (its modules, sources, entry point) and how it
is optimized. It is written once, in a `[tool.natpy.recipes.<name>]` table, and a
variant builds on it with `recipe`:

```toml
[tool.natpy.recipes.xbox-series]
target = "xbox-series"
windows-toolchain = "msvc"
vcvars = "x64"
include-dirs = ["${GXDKLatest}gameKit/Include", "${GXDKLatest}gameKit/Include/Scarlett"]
defines = { _GAMING_XBOX = 1, _GAMING_XBOX_SCARLETT = 1 }
ccflags = ["/arch:AVX2", "/d2vzeroupper"]

[tool.natpy.variants.game-series]
recipe = "xbox-series"
main = "game.main"
```

A recipe name matches `[A-Za-z0-9_-]+` and lives in a namespace of its own (a
variant may have the same name). A recipe is a base for a family of
variants: the `inherits` chain of §5.1 still describes how variants derive from
each other, while the recipe is the independent axis — a Windows recipe shared by
the MSVC and the GNU variants, a console recipe shared by two consoles — that a
single parent per variant could not express. A variant has at most one recipe
(the nearest along its `inherits` chain), and a recipe has at most one parent.

**Keys.** A recipe table accepts only these build keys, plus `inherits` and
`publish`:

| Group | Keys |
|---|---|
| Target and toolchain | `target` (never `"host"` in a published recipe), `windows-toolchain`, `cxx`, `cc`, `ar` |
| Environment | `env-script`, `vcvars`, `env` |
| Compiles and link | `include-dirs`, `defines`, `cflags`, `cxxflags`, `ccflags`, `objcflags`, `ldflags` |
| Link behavior | `section-gc`, `lto-cache` (only `false`) |
| Producer-local | `export-ldflags`, `export-ccflags`, `export-defines`, `export-include-dirs` |

Every other key is an error at the key: `'sources' cannot be set in a recipe: a
recipe says how to build for a target, not what to build`, and for `optimize`,
`lto`, `sanitize`, `debug`, `backends`, `stdlib-flavor` and `lib-flavor` `the
flavor comes from the consumer's settings` — a recipe never carries a flavor, so
one recipe serves every flavor of a variant. The `export-*` keys are accepted
because a recipe is a convenient place for them, but they are *producer-local*:
they apply to the variants of the project that wrote the recipe and reach
consumers through the bundle manifest (§7), never through a published recipe
(§12).

**`inherits`** names the recipe's single parent: another recipe of the project
(`inherits = "base"`) or one a distribution published (`inherits =
"natpy-stdlib:windows-gnu"`, §12). A recipe cannot inherit a variant. **`publish`**
(default `true`) says whether the recipe is part of what the project's umbrella
wheel publishes (§12); `publish = false` makes a private helper that is only
flattened into the recipes that inherit it. Only a project with a library variant
(some variant, or the base recipe when there are none, emits a library) has an
umbrella to publish into; in any other project every recipe is local and `publish`
changes nothing, so the rules of §12.1 do not apply. In a library project a local
recipe that names a directory of the project, a program by path or `${PROJECT_ROOT}`
needs `publish = false` to be private.

**References.** A reference is `[<distribution> ":"] <name>`. A bare name is a
recipe of the same project (or, written inside a published recipe, of the same
distribution); with a distribution it names a recipe that distribution published,
and the distribution is compared by its PEP 503 normalization. A reference is
never interpolated, because the recipe decides the `target` and the target is
known before any variable is read. The extras of a distribution select payloads,
not recipes, so `natpy-stdlib[ios-arm64]:ios-arm64` is refused with the spelling that
works (`natpy-stdlib:ios-arm64`). A project may name only `natpy-stdlib`, which every
NatPy build can reach, or a distribution it declares in `[project].dependencies`,
`[project.optional-dependencies]` or `[dependency-groups]`; its own distribution is
written without the prefix.

**Order.** The layers of §5.2 gain one level: defaults, `[tool.natpy]`, the
variant's recipe chain (a parent before its child), the `inherits` chain, the
variant, the command line. Scalars replace, lists append and tables merge per
key, as everywhere, so a variant or the command line can always override what
its recipe says; a define set to `false` removes one, but a flag a recipe
appends to a list cannot be taken out of it. The strings of a recipe are
interpolated like any other when the variant is resolved (§5.3), in the variant's
own environment.

### 4.10 Docs and assets

A library ships Markdown documents and other files to the projects that use it through its wheels
([wheel-distribution.md §7.1](wheel-distribution.md#71-a-librarys-docs-and-assets)). `docs` is for documents
(guides, API notes, a changelog and the images they show), `assets` for any other file a consumer may want (shader
sources, sample data, fonts). The two keys have the same syntax and rules; they differ only in the directory they are
installed to.

| Key | Type | Default | Scope | Merge |
|---|---|---|---|---|
| `docs` | array of patterns and `{ from, include, exclude, to }` tables | `[]` (plus the readme) | BV | see below |
| `assets` | the same | `[]` | BV | see below |

```toml
[project]
name = "mygame"
readme = "README.md"                              # always shipped as docs/README.md

[tool.natpy]
emit = "library"
docs = [
  "CHANGELOG.md",                                 # -> CHANGELOG.md
  "docs/**/*.md",                                 # docs/guide/intro.md -> guide/intro.md
  { from = "docs/img", include = ["*.png", "*.svg"], to = "img" },
]
assets = [
  "shaders/**/*.glsl",                            # shaders/post/bloom.glsl -> post/bloom.glsl
  { from = "data", include = "**", exclude = ["**/*.tmp"], to = "data" },
]

[tool.natpy.variants.ps5-release]
target = "ps5"
docs = ["platform/ps5/*.md"]                      # only in this variant's payload wheel
```

**Where they ship.** The lists of `[tool.natpy]` go into the **umbrella** wheel: one copy per release, installed by
anyone who depends on the library, whatever extras it selects. A variant's lists go into **that variant's payload**
wheel only, for what is true of one target or flavor (a variant with a `wheel-group` has none: §4.6). The `[tool.natpy]` lists are therefore *not* merged into a
variant; a variant's own lists *append* along its `inherits` chain, root first. Neither key is a recipe key: a recipe
that sets one is an error. In a project with no library (no umbrella) or in a variant that builds none (no payload),
the keys are ignored with a warning. The `.natpylib` bundle never holds them, so a bundle stays what the build wrote.

**Entries.** A string is a pattern relative to the project root, with the globs of `sources` (§4.4): `*` and `?`
inside one path segment, `**` as a whole segment, case-sensitive on every host, symbolic links not followed under
`**`. A table names its base directory and patterns:

| Field | Meaning |
|---|---|
| `from` | the base directory, relative to the project root (default: the root) |
| `include` | a pattern or an array of patterns, relative to `from`; required |
| `exclude` | an array of patterns relative to `from`; a file one of them matches is left out |
| `to` | a prefix of the destination (default: none) |

**Destination.** A file lands at its path relative to the **literal base** of its pattern, under `to`. For a
string, the literal base is the pattern's leading directories up to the first segment with a wildcard, so
`docs/**/*.md` installs `docs/guide/intro.md` as `guide/intro.md` and a plain `notes/CHANGELOG.md` as
`CHANGELOG.md`; for a table it is `from`. The readme of `[project]` (§3.2) is always added to the umbrella's `docs`
under its file name; there is no way to leave it out.

**Rules.** Each is a `config`-stage error at the entry:

- a pattern, `from` or `to` is absolute, holds `:` or has a `..` component (a backslash separates directories, as `/` does);
- a pattern matches no file, `from` is not a directory, or a plain path names a directory (write `dir/**`);
- a pattern selects a file in `out-dir`, `wheel-dir` or the virtual environment (`venv`, else `.venv`), when they are
  written without variables: a `**` must not sweep build output into a wheel;
- a destination is not a valid wheel path (wheel-distribution.md §5), or a later entry puts another file where one
  already lands, also when the two places differ only in case (they are one file on a case-insensitive file system).
  The same file selected twice for the same place is kept once.

The patterns are never interpolated: like the other inputs of the umbrella wheel (§5.3), they mean the same on
every machine.

## 5. Variants, layers and interpolation

### 5.1 Variants and `inherits`

`[tool.natpy.variants.<name>]` is a complete recipe for one target. A name
matches `[A-Za-z0-9_-]+` and, since it becomes a directory of the build tree,
differs from every other name by more than case. A variant starts from the
`[tool.natpy]` table (its base recipe), so common settings are written once
there. `inherits = "<other>"` starts from another variant first; the chain is
single (a variant inherits from at most one other), is resolved root first, and
a cycle is an error; `publish`, `wheel-group` and `ci-label` travel down the chain too (§4.6).
The stdlib project declares its `{windows-gnu, windows-msvc, windows-clangcl, macos, xbox-one, xbox-series,
xbox-one-msvc, xbox-series-msvc, ios-arm64, ios-simulator-arm64, web, linux, android-arm64-v8a, android-x86_64, linux-arm64}-{o0, o3-lto, os, os-lto}`
variants (only `o0` and `os` for the unpublished MSVC templates, [library-bundles.md §4a](library-bundles.md)) this way:
the `-o0` variant of a platform names the platform's target recipe (§4.9) and the other flavors inherit it, so each
differs from its siblings only in `optimize` and `lto`. The Xbox recipes build on the private `xbox-common` recipe, which
adds the GXDK headers, defines and link line to the private clang-cl recipe `windows-clangcl`; the MSVC templates
`xbox-one-msvc` and `xbox-series-msvc` do the same on `xbox-msvc-common` and `windows-msvc`.

Without variants the base recipe is the only build (named `default`). With
variants, `natpy` builds the one named by `--variant`, else `default-variant`
(the only variant, when there is exactly one); neither given and more than one
variant is a usage error (§2). The base recipe of a project with variants is
not a build of its own.

### 5.2 Layers and merge rules

For one build, the settings merge in this order, later layers winning:

1. the built-in defaults of §4;
2. `[tool.natpy]`;
3. the variant's recipe chain (§4.9), root first;
4. the `inherits` chain, root first;
5. the selected variant;
6. the command-line options present in `ParsedArgs::given`, i.e. spelled on
   the command line (an option left at its default value never overrides a
   file).

Scalars *replace*, lists *append* in layer order, tables merge *per key*
(§4); file groups (§4.8) *append* along the `inherits` chain, and a group on the command line follows the
recipe's. `docs` and `assets` (§4.10) are the exception to the layers: the `[tool.natpy]` value belongs to the
umbrella wheel, and a variant's own lists *append* along its `inherits` chain into its payload wheel. The command line is the last layer under the same rules, with three
spelled-out cases: `--no-gc` means `backends = ["no_gc"]`; `-fsanitize=`
*replaces* the list (on a classic command line it unions); and `-o` sets
`output`, except under a wheel emit, where it is the wheel directory.
The negations `-g0`, `-fno-lto`, `--no-lto-cache` and `-fno-refcount-opt` exist
so a command line can turn off what a recipe turns on.

`target = "host"` resolves after the merge, with the merged
`windows-toolchain`. It is for local variants only: the wheel emits and
`--list-variants` reject `"host"` on a library variant with `publish = true`,
since the agent that builds the payload and the agent that builds the umbrella
could disagree on what the host is.

### 5.3 Interpolation

Every string value is interpolated except `export-ldflags`, `export-ccflags`,
`export-defines` and `export-include-dirs` (expanded in the consumer's
environment instead, §7) and the settings that decide *what* a variant is
before any variable can be read: `emit`, `target`, `windows-toolchain`,
`optimize`, `sanitize`, `backends`, `ci-label`, `inherits`, `recipe` and `publish`,
and `entry-name`, which is validated where it is written. (The
booleans and `jobs` hold no strings; `lib-name`, `version-source`,
`default-variant`, `plain-dependencies`, `[project]` and `[tool.natpy.ci]` are
read as written.) The forms are

| Form | Meaning |
|---|---|
| `${NAME}` | the value of `NAME`; undefined is an error at that string's line and column. A variable set to the empty string is defined and gives the empty string |
| `${NAME:-default}` | the value of `NAME`, else `default` — when `NAME` is undefined **or empty**, as in a POSIX shell. The default may hold variables itself (nested up to 64 levels) |
| `$$` | a literal `$`; any other lone `$` is an ordinary character |

An unterminated `${`, or a name that is not an identifier (`${}`, `${a b}`), is
an error. (A bundle's export flags expand the same three forms with one
difference, §7.)

`NAME` is looked up in the variant's merged `env` table, then in the process
environment, then among the builtins `PROJECT_ROOT`, `VARIANT` and `TARGET`.
The `env` entries are themselves expanded, on demand and in any order; inside an
entry's own value its name means the inherited process variable, so
`PATH = "${SDK}/bin;${PATH}"` extends the PATH natpy was started with.

A value the file could not have written as the empty string — a path, a program,
a flag, `main`, a flavor id, the script of `env-script` — is an error when its
variables expand to nothing, instead of silently becoming the project directory
or an empty argument. A define's value, an `env` value and an argument of
`env-script` may expand to the empty string.

The strings of a recipe are stored as written and interpolated when the variant that
uses it is resolved, with that variant's merged `env` table, so one recipe reads
the SDK location of whoever builds on it.

The one exception to "the variant's merged `env`" is the `venv` key: the recipes of
other distributions are read from the virtual environment before a variant is
resolved (§9), so `venv` is expanded once for the whole project from the process
environment and `PROJECT_ROOT` alone. It has no `env` table, and `VARIANT` and
`TARGET` are undefined in it. A variable it cannot see is reported at the value as
`undefined variable 'VARIANT' in '.venv-${VARIANT}' (the 'venv' key is expanded before
any variant is resolved, so it sees only the process environment and ${PROJECT_ROOT},
not the env table, ${VARIANT} or ${TARGET}; define it in the environment, or write
${VARIANT:-default})`, not with the generic advice that mentions the `env` table.

Only the variant being built is interpolated, and `--list-variants` and the
umbrella wheel interpolate nothing (their strings stay as written), so a project
lists and publishes its metadata on a machine that has none of its console SDKs.
Interpolation runs when the variant is resolved, before any script: `${NAME}`
never sees a variable that `env-script` or `vcvars` defines.

### 5.4 The build environment

A recipe may need an environment that natpy's own process does not have: the
Visual Studio `INCLUDE`/`LIB`/`PATH`, a console SDK's variables. Three keys
build it for the child processes only (natpy's own environment is never
modified; changing the environment of a multithreaded process is unsafe), in
this order:

1. `vcvars = "<arch>"`, then `env-script = [script, args...]` — run first; the
   environment each leaves is imported, and the second runs with what the first
   imported.
   - `env-script`: on Windows natpy runs `cmd /d /s /c "chcp 65001 >nul & call
     <script> <args> >nul && set"` (the code page switch makes the text of `set`
     UTF-8 whatever the system's OEM code page is), on POSIX `sh -c 'script=$1;
     shift; . "$script" >/dev/null && env' natpy-env <script> <args...>` (the
     arguments are the shell's positional parameters, which the sourced script
     sees as `$1`..`$n` under dash and bash alike), and captures the result;
     only the variables the script added or changed are imported. The script
     path is made absolute against the project root when it holds a path
     separator or a file of that name exists there, and a bare name is looked up
     on `PATH`. On Windows an argument holding a double quote is refused, because
     `cmd` cannot be given one there.
   - `vcvars`: on Windows natpy finds `vcvarsall.bat` of the newest Visual Studio
     that has the C++ x86/x64 tools through `vswhere` (installed under
     `%ProgramFiles(x86)%\Microsoft Visual Studio\Installer`) and imports the
     environment of `vcvarsall.bat <arch>` (`x64`, `x64_arm64`, ...). It
     replaces opening a Developer Command Prompt before running natpy. On any
     other host it is ignored, with a warning.
2. `env` — the `NAME = "value"` entries are applied last, on top of the result.

The outcome is the environment of every child of the variant, the merge child of
a library included and the one that invokes the C++ compiler. A script that
cannot run, exits non-zero or prints no environment is an error at its key (exit
2) that carries the tail of what the script printed.

### 5.5 Validation

Besides the per-key rules of §4, loading the file checks:

- the file parses as TOML (the parser's message and position are reported);
- no unknown key (with a "did you mean" hint for a near miss), no key in the
  wrong scope, no value of the wrong type;
- variant names match `[A-Za-z0-9_-]+` and differ by more than case; `inherits`
  names an existing variant and forms no cycle; `default-variant` names a
  variant;
- every recipe table holds only the keys of §4.9; `inherits` and `recipe` name a
  recipe that exists, or one of a distribution the project declares; recipes form
  no cycle; a published recipe obeys the path rules of §12.1;
- `[project]` obeys §3.2 (rejected tables, version rules); a static version with
  a local segment is rejected when a library variant is published;
  `version-source = "compiler"` or `"git"` needs `dynamic = ["version"]`.

Resolving a variant checks that it has a `target` and, for a library, a
`lib-name` that is an identifier and a version. The rules that span variants need
every variant resolved, so they run when the build matrix is built —
`--list-variants` and `--emit umbrella-wheel` — not on a plain
`natpy --variant <name>`:

- among *published* library variants, `(target, flavor)` is unique, and the
  normalized extras of different targets differ (`windows-x86_64-msvc` and
  `windows_x86_64.msvc` would collide);
- a published library variant does not use `target = "host"` (§5.2); an
  `--emit wheel` of such a variant is refused too;
- the umbrella wheel's extras share one namespace
  ([wheel-distribution.md §3](wheel-distribution.md#3-names-and-versions)): the
  target extras and the flavor extras (`<target>-<flavor>`) of the published
  library variants, and the keys of `[project.optional-dependencies]`. Two
  sources that normalize alike are an error naming both — a target spelled like
  another target's flavor extra (`ps5-o3-lto`), or a project group with a flavor
  extra's name (`ps5-o3-lto` in a project that publishes `ps5` at `o3-lto`).
  A group with a *target* extra's name is the exception: its requirements are
  merged into that extra.

Every problem is a diagnostic (§10).

## 6. Lowering a variant

### 6.1 Recipe table

Each setting lowers to a classic flag ([cli.md §2](cli.md#2-options)). The table
is also the answer to "what does this key do": it does what the flag does.

| Key | Classic flag |
|---|---|
| `emit` | `--emit` |
| `main` | `--main` |
| `entry-name` | `--entry-name` (binary variants, and shared variants with a `main`) |
| `source-paths` | `-I` |
| `inputs` | the positional inputs |
| `output` | `-o` |
| `target` | `--target` |
| `windows-toolchain` | `--windows-toolchain` |
| `cxx`, `cc`, `ar` | `--cxx`, `--cc`, `--ar` |
| `optimize` | `-O` |
| `lto` | `-flto`; `false` gives `-fno-lto` |
| `debug` | `-g`; `false` gives `-g0` |
| `embed-source = true` | `--embed-source` |
| `no-stdlib = true` | `--no-stdlib` |
| `refcount-opt` | `-frefcount-opt`; `false` gives `-fno-refcount-opt` |
| `store-effect-pins` | `-fstore-effect-pins`; `false` gives `-fno-store-effect-pins` (unsafe, store-effects.md) |
| `native-numbers` | `-fnative-numbers`; `false` gives `-fno-native-numbers` (primitives.md §5) |
| `noexcept-inference` | `-fnoexcept-inference`; `false` gives `-fno-noexcept-inference` |
| `forward-decl-imports` | `-fforward-decl-imports`; `false` gives `-fno-forward-decl-imports` |
| `rtti` | `-frtti`; `false` gives `-fno-rtti` |
| `line-directives = false` | `--no-line-directives` |
| `pch = false` | `--no-pch` |
| `section-gc = false` | `--no-section-gc` |
| `file-groups` | per group: `--file-group <glob>`, then `--group-glob`, `--group-optimize`, `--group-lto`/`--group-no-lto`, `--group-flag` (`override-flags` and `flags`, in that order) and `--group-replace-flags` (for `override-flags`); the globs absolute |
| `sanitize` | `-fsanitize=<list>` |
| `backends` | one child per backend, `--no-gc` for `no_gc` |
| `stdlib-flavor` | `--stdlib-flavor` |
| `lto-cache` | `--lto-cache <dir>`; `false` gives `--no-lto-cache` |
| `jobs` | `-j` |
| `sources` | `--extra-source`, one per match |
| `include-dirs` | `--include-dir` |
| `link-inputs` | `--link-input` |
| `runtime-files` | `--runtime-file` |
| `linkage` | `--linkage` |
| `deploy = false` | `--no-deploy` |
| `bundle-id` | `--lib-bundle-id` |
| `binary-ldflags` | `--ldflag`, after the `ldflags`, for a `binary` variant only |
| `defines` | `-D NAME[=value]` |
| `cflags`, `cxxflags`, `ccflags`, `objcflags`, `ldflags` | `--cflag`, `--cxxflag`, `--ccflag`, `--objcflag`, `--ldflag` |
| `export-ldflags` | `--export-ldflag` |
| `export-ccflags`, `export-include-dirs` | `--export-ccflag`, `--export-include-dir` (the directories as written, never made absolute) |
| `export-defines` | `--export-define NAME[=value]` |
| `strict-exports = true` | `--strict-exports` |
| `extra-args` | appended verbatim |
| `libs`, `lib-search`, `lib-flavor` | `--lib`, `--lib-search`, `--lib-flavor` (`<id>`, or `<lib>=<id>` for the table form) |
| the discovered or configured venv | `--venv` |
| `lib-name`, the version, `[project].name` | `--lib-name`, `--lib-version` (always the resolved PEP 440 version, never `git`), `--lib-distribution` |
| `env-script`, `vcvars`, `env`, `ci-label`, `publish`, ... | no flag: the build environment (§5.4) and CI metadata |
| `visual-studio` | `--vs-version`, `--vs-platform`, `--vs-debug-dir`, `--vs-debug-args`, `--vs-debug-env`, `--vs-game-config`, `--vs-gdk-edition`, only under `--emit-vcxproj` ([visual-studio.md](visual-studio.md)) |
| `recipe`, `[tool.natpy.recipes]` | no flag of their own: the recipe's keys are merged below the variant's (§4.9) and lower like any other |

### 6.2 The build loop

For one variant, in order:

1. **Resolve.** Load the project, merge the layers, interpolate, make paths
   absolute and expand globs (§5); find the virtual environment and check that
   the NatPy libraries the project depends on are installed in it for the
   variant's target (§9).
2. **Environment.** Run `vcvars`/`env-script`, import the result, apply `env`
   (§5.4).
3. **For each backend `b`** in `backends`:
   1. delete the stale bundles `<out-dir>/<V>/<b>/*.natpylib`;
   2. write the response file `<out-dir>/<V>/<b>/natpy.rsp`: the merged recipe
      rendered by `cli::to_argv`, plus `--no-gc` for `no_gc`,
      `--out-dir <out-dir>/<V>/<b>/out`, `--cache-dir <out-dir>/<V>/<b>/cache`,
      `-o` (a library: `<out-dir>/<V>/<b>`; a binary: the `output` path),
      `--target`, `--venv` (when an environment is found), and for a library
      also `--lib-name`, `--lib-version` (canonical PEP 440) and
      `--lib-distribution`;
   3. run `natpy @<out-dir>/<V>/<b>/natpy.rsp` — the same executable, working
      directory the project root, the variant's environment, standard streams
      inherited so the child's output appears as usual;
   4. a library: the backend's bundle is the one named from the response
      file's own arguments (`<lib-name>-<lib-version>+<flavor>.natpylib`, the
      name the child writes), never whatever `.natpylib` the directory holds,
      since another natpy may still be writing there (the child of an aborted
      build); a missing bundle is an `internal` error;
   5. on failure stop and exit with the child's exit code. In human mode natpy
      adds `natpy: variant V backend b failed (exit N); replay: natpy @<rsp>` on
      stderr; with `--error-format json` the same text is a `note` diagnostic of
      stage `internal`.
4. **Merge** (a library): delete the stale merged bundle and run
   `natpy --bundle-merge <the per-backend bundles> -o <output>` (with
   `--error-format json` and `-v` when the run has them, and the variant's
   environment). A single input is fine; the result is the same bundle layout.
   A failed merge ends the run with the merge's exit code.
5. **Pack** (`--emit wheel`): write the payload wheel into the wheel directory
   ([wheel-distribution.md §4.1](wheel-distribution.md#41-the-payload-wheel)), with the variant's
   own `docs` and `assets` (§4.10). A variant with a `wheel-group` (§4.6) runs steps 1 to 4 for every variant of its
   group, in flavor order, and packs all their bundles. `--emit umbrella-wheel` needs no build and writes only the
   umbrella, with the `[tool.natpy]` ones and the readme.
6. **Report** every file written: `natpy: wrote <path>` on stderr in human mode,
   one `{"type":"artifact","kind":"bundle|wheel|binary|shared","path":"..."}` object per
   file on stdout in JSON mode ([cli.md §4a](cli.md#4a-diagnostic-json-schema---error-format-json)).
   A library build reports its merged `bundle` and, with `--emit wheel`, its
   `wheel`; an application reports its `binary`; a `shared` variant reports each
   backend's library as `shared`; `--emit umbrella-wheel` reports
   a `wheel`. `--check` and `-c` report nothing.

`<V>` is the variant's name, `default` for the base recipe. The tree of a library
variant:

```
build/natpy/ps5-release/                    <out-dir>/<V>
├── gc/
│   ├── natpy.rsp                           replay: natpy @build/natpy/ps5-release/gc/natpy.rsp
│   ├── out/                                emitted C++, objects, the PCH, the build state (natpy-state/)
│   ├── cache/                              the LTO cache
│   └── mylib-1.2.0+o3-lto.natpylib/        this backend's single-slot bundle
├── no_gc/
│   └── ...                                 the same for the other backend
└── mylib-1.2.0+o3-lto.natpylib/            the merged bundle, inside the variant's `output` directory
```

A binary variant has no merge step; its executable is the `output` path (by
default next to the per-backend directories).

`--check` and `-c` build **one** child (the first backend), with no merge and no
wheel. `-v` prints each child command line, the directory it runs in and the
environment variables it overrides (`[natpy] running: ...`), the merge child's
included. The response file is plain text (one argument per line, quoted when
it holds whitespace or a quote, every `@`-leading argument quoted) so a failing
child can be replayed by hand with `natpy @<rsp>`; `extra-args` follow the
rendered arguments.

Equivalent classic invocation of one backend of the library variant above
(paths shortened):

```bash
natpy --emit library --lib-name mylib --lib-version 1.2.0 --lib-distribution mylib \
      --target ps5 --cxx "$SCE_PROSPERO_SDK_DIR/host_tools/bin/prospero-clang.exe" \
      -O 3 -flto -I src --venv .venv --no-gc \
      --out-dir build/natpy/ps5-release/no_gc/out \
      --cache-dir build/natpy/ps5-release/no_gc/cache \
      -o build/natpy/ps5-release/no_gc src
```

### 6.3 Command-line overrides

Options present on the command line override the recipe as the last layer
(§5.2): `natpy --variant ps5-release -O 0 -g` builds the PS5 recipe unoptimized
with debug info; `natpy -DEXTRA=1 --ccflag -Wall` adds a define and a flag.
These options also pass through to every child untouched: `-v`,
`--error-format`, `-j`, `--ast-bridge`, `--no-pch`, `--rebuild-pch`,
`--check`, `-c`, `-f[no-]refcount-opt` and `--no-line-directives`. Paths given
on the command line are relative to where natpy was started, those of the file to
the project root (the children run there).

Project mode owns the places a build writes to. `--out-dir` names the root of the
build tree (the key `out-dir`, default `build/natpy`) rather than a child's
emitted-C++ directory, `-o` is the `output` of the build (the wheel directory
under a wheel emit), and `--cache-dir` is not used: each backend keeps its cache
in `<out-dir>/<V>/<b>/cache`. `--target`, `--windows-toolchain`, `--main`,
`--lib-name`, `--lib-version`, `--lib-distribution` and `--venv` replace the
matching setting.

The project-only options are `--project`, `--variant`, `--list-variants`,
`--emit wheel` and `--emit umbrella-wheel` ([cli.md §2](cli.md#project-mode)).

## 7. Native sources

A NatPy module reaches a vendor SDK wrapper or a platform API through the
[cpp-glue](cpp-glue.md) primitives and a small C, C++, Objective-C or
Objective-C++ file compiled with the variant's own toolchain. `sources`
(`--extra-source`) names such files; the language is chosen by extension:

| Extension | Language | Driver | Language flag (Clang/GCC) | Flags applied | MSVC |
|---|---|---|---|---|---|
| `.cpp` `.cc` `.cxx` `.c++` | C++ | `--cxx` | C++20 standard | `ccflags`, defines, `cxxflags`, the memory model's flags | as for the emitted C++ |
| `.c` | C | `--cc`, else the `--cxx` driver | `-x c`, no C++ standard | `ccflags`, defines, `cflags` | `/TC`, no C++-only flags |
| `.m` | Objective-C | `--cc`, else the `--cxx` driver | `-x objective-c`, no C++ standard | `ccflags`, defines, `cflags`, `objcflags` | usage error (exit 2): "Objective-C sources need a Clang or GCC toolchain" |
| `.mm` | Objective-C++ | `--cxx` | `-x objective-c++`, C++20 standard | `ccflags`, defines, `cxxflags`, `objcflags`, the memory model's flags | the same usage error |

Extensions are matched without regard to case. In every list `ccflags` and the
defines come first. The memory model's flags are `-DNATPY_RT_NO_GC` for the
`no_gc` backend and, for the default one on a Linux host, `-pthread`: a C++ or
Objective-C++ source can include the runtime headers and needs them, a C or
Objective-C source cannot and gets none. A sanitizer selection
(`-fsanitize=<kinds>`, `/fsanitize=address` on MSVC), which natpy adds to the
C++ flags itself, is added to the C and Objective-C compiles explicitly, so every
object of a bundle is instrumented.

C++ RTTI is off (`-fno-rtti`, `/GR-`) in every NatPy TU (emitted modules, the PCH,
the bootstrap), because NatPy uses none: its type tests are NTI's, it throws only
the RTTI-free exception carrier, and it classifies C++ library exceptions through the
C++ ABI ([runtime-type-info.md §8](../01-type-system/runtime-type-info.md)).
`rtti = true` (`-frtti`) gives it to the extra C++ and Objective-C++ sources, which
otherwise have none either: native code that applies `typeid` or `dynamic_cast` to
its own types needs it, and so does native code that catches C++ library exceptions
by class where libc++ compares typeinfo by address (Apple, Android). An extra source
with RTTI cannot instantiate a polymorphic NatPy class template, whose bases have no
typeinfo.

Include directories (`include-dirs`) apply to every language and are searched
after natpy's own (the runtime, the emitted output and every bundle's
`include/`), so no program header can shadow one of those. No extra source uses
the precompiled header. Any other extension is a usage error, and so is a source
that does not exist (a run that only type-checks or emits C++ reads none of
them). Each source compiles, in the same parallel batch as the modules, to
`<out-dir>/<V>/<b>/out/__natpy_extra__/<i>_<stem>.o`; in a binary the objects
are linked, in a library they are archived into the bundle's archive exactly
like the compiled NatPy modules (`.m` and `.mm` objects too).

**Link inputs** (`link-inputs`, `--link-input`) are prebuilt binaries. In a
binary or a shared library they are passed to the link. In a static library, a
`.a` or `.lib` is copied into the slot and listed in the manifest's `link`, and
a `.o` or `.obj` is added to the bundle's archive; `emit = "static"` takes only the latter. A shared library (`.dll`,
`.so`, `.so.<n>`, `.dylib`, `.tbd`) is a usage error there that points at
`linkage = "shared"` and `export-ldflags`, since a static bundle has no way to
deploy it; any other kind of file is a usage error too, and so are two
archives with the same file name from different directories (a slot holds one
file per name). `--native-archive` is an alias of `--link-input`.

**Run-time files** (`runtime-files`, `--runtime-file`) are what the output
loads at run time without linking them itself -- a third-party DLL whose
import library is a link input, or a `.so`/`.dylib`. A program or a shared
library gets them beside itself, as it gets the NatPy libraries' own
([shared-libraries.md §3c](shared-libraries.md)); a shared library bundle
ships them in its slot's `runtime`, so its consumers deploy them too. A static
library refuses them, and two of one file name are a usage error. A file
loaded from its own directory must be found there under the name its library
records: an ELF soname, an `@rpath/` install name.

**Linkage** (`linkage`, `--linkage`) is how the variant builds and links NatPy
libraries, the stdlib included ([shared-libraries.md](shared-libraries.md)):
`"shared"` gives it the `-shared` flavor, so its payload wheel is
`<dist>-<target>-<flavor>-shared` (`<dist>-<target>[-<group>]-shared` with a `wheel-group`), and a binary variant gets the libraries
deployed beside it unless `deploy = false`. `emit = "shared"` is a shared
library by definition. **`binary-ldflags`** are link options only a program
takes -- an entry point, a subsystem -- added after the `ldflags` of a `binary`
variant and ignored by the other emits, so a recipe that serves both programs
and shared libraries keeps them out of a library's link.

**Export flags** (`export-ldflags`, `--export-ldflag`; libraries only) travel
with the bundle as `targets[].ldflags` and are added to the consumer's link
right after that bundle's archives, expanded from the *consumer's* environment.
A shared library (`linkage = "shared"`) also applies them to its own link,
where its code is linked, expanded from its own build's environment, so a
variable only consumers define fails that build
([shared-libraries.md §3e](shared-libraries.md)).
The expansion reads `${NAME}`, `${NAME:-default}` and `$$`:

- `${NAME}` is the value of `NAME`; a variable that is not defined is a usage
  error naming the bundle and the variable (a `backend`-stage diagnostic that
  ends the run with exit 2, found when the link line is assembled, before the
  first C++ compile). A variable defined as the empty string counts as defined
  and expands to nothing.
- `${NAME:-default}` is the value of `NAME`, else `default` when `NAME` is
  undefined **or empty** — the same meaning as in a `pyproject.toml` string
  (§5.3). The default is taken verbatim up to the first `}`, so, unlike there,
  defaults do not nest.
- `$$` is a literal `$`, and any other `$` stays as it is (`-Wl,-rpath,$ORIGIN`
  needs no escape). An unterminated `${`, or a name that is not an identifier,
  is a usage error.

The result is one argument, never split on whitespace, and a flag that expands
to nothing is dropped.

**Exported compile settings** (`export-ccflags`, `export-defines`,
`export-include-dirs`; `--export-ccflag(s)`, `--export-define`,
`--export-include-dir`; libraries only) are opt-in per library and travel with the
bundle as `targets[].ccflags`, `defines` and `include_dirs`, unexpanded. A
consumer applies the ones of every bundle it links to **its own compiles**: the
emitted modules and the bootstrap TU, the precompiled header, the compiled
sources of embedded-source bundles (library-bundles.md §5.6) and every extra
source, whatever its language (C, C++, Objective-C, Objective-C++) — the same
lists that its own `ccflags`, `defines` and `include-dirs` reach — and the link
command, which carries the C++ flags. `--check` and `-c` compile nothing. A
library build that loads a dependency interface-only still applies the
dependency's settings to its own compiles, which include the dependency's
headers. Values expand like export flags, from the *consumer's* environment
(`${NAME}`, `${NAME:-default}`, `$$`; the rules above), so a published wheel never
bakes a build machine's path into a consumer: `export-ccflags = ["-isysroot",
"${IOS_SDK}"]` asks each consumer for its own `IOS_SDK`. An undefined variable is
the same usage error as for an export flag (exit 2, naming the bundle and the
variable, before the first compile), and an expansion that is empty is dropped.

- **Order.** Bundles apply dependencies first (the reverse of library order),
  then the consumer's own settings, so a consumer can always override: the
  exported `ccflags` come before the consumer's `ccflags`; a list identical to
  one already applied (two bundles exporting the same `-isysroot <sdk>` pair) is
  applied once — single tokens are never de-duplicated, flags come in pairs;
  exported `defines` merge by name with a dependent replacing its dependency in
  place, and the consumer's own `defines` win over all of them; exported include
  directories come after every bundle's `include/` directory and before the
  consumer's `include-dirs`, exact duplicates removed.
- **File groups.** `--group-replace-flags` removes the consumer's
  `ccflags`/`cxxflags`/`cflags`/`objcflags` from a group's files, but never the
  exported settings: the library's headers need them there as everywhere.
- **The precompiled header.** The exported flags and directories are part of the
  C++ flags and the include path that the PCH's flag fingerprint hashes, so a
  changed exported value (another `${SDK}`) regenerates it
  ([AGENTS.md](../../AGENTS.md), "S7 build optimizations").
- **Absolute paths.** Where a library is configured (a build, and `--check`
  too), a value that spells a machine's absolute path literally — `X:\` or `X:/`,
  `\\server\`, or a rooted path of at least two segments (`/usr/include`), alone,
  after `-I`, `-isystem`, `-iquote`, `-isysroot`, `--sysroot=`, `-F`, `-L`, `/I`,
  `/imsvc` or `/LIBPATH:`, or after a `NAME=` — is a warning naming the library,
  the setting and the value; with `strict-exports` it is an error (exit 2).
  Flags such as `/W4` and `/Zc:wchar_t` are not paths, and neither is anything
  that begins with `${...}`, including a `${NAME:-/default/path}` default. An
  exported include directory that is relative and holds no `${...}` is an error
  regardless: the consumer would resolve it against its own working directory.
  Exported macro names must be identifiers.

**The link line** is, in this order: the module objects (the bootstrap's
included), the extra-source objects, the link inputs (`--native-archive` entries
first), then for every bundle in library order its archives followed by its
export flags, then the user's `ldflags`, then the memory model's. A GNU-style
toolchain names a bundle's `lib<name>.a` as `-L<slot> -l<name>`; every other
archive, and every archive on MSVC, is passed by its full path.

**Objective-C.** The Objective-C runtime and the frameworks are not added
implicitly. An application passes them in `ldflags`, a library in
`export-ldflags`:

```toml
ldflags = ["-framework", "Foundation"]            # application
export-ldflags = ["-framework", "Foundation", "-ObjC"]   # library
```

A library that defines Objective-C *categories* in an archived bundle also
needs `-ObjC` in `export-ldflags`: without it the consumer's linker does not
load archive members that only add categories. Compile options such as
`-fobjc-arc` go in `objcflags`, which applies to `.m` and `.mm` only.

**Constraints.** `--embed-source` is incompatible with native sources and link
inputs (the embedded-source fallback recompiles only the emitted `.cpp`
files). A `.m` or `.mm` source is refused up front, with a usage error and
before any compile, when the build uses MSVC's `cl.exe` — `windows-toolchain =
"msvc"` on Windows, or a `cxx`/`cc` that is `cl`; `--windows-toolchain` means
nothing on other hosts. `-pthread` and the LTO-cache link flag follow the
machine running natpy, not the target: pass `-pthread` in `ccflags` when a
target needs it, and set `lto-cache = false` for a cross target.

Reaching native code from NatPy source, for a `.c` file with a C header on
`include-dirs`:

```c
/* native/include/glue.h */
#ifdef __cplusplus
extern "C" {
#endif
int natpy_glue_answer(void);
#ifdef __cplusplus
}
#endif
```

```python
# src/glue_use.py
from natpy import __cpp_include__, __emit_cpp__

@__cpp_include__("glue.h", cpp_only=True)
class Native:
    def answer(self) -> int:
        return __emit_cpp__[int]("natpy_glue_answer()")
```

## 8. Listing variants

`natpy --project . --list-variants` (or `natpy --list-variants` from any
directory below the project) prints the project's build matrix as JSON on
stdout and exits 0. Nothing is interpolated, so it works on a machine without
the console SDKs, and it is the single source the CI template reads
([wheel-distribution.md §10](wheel-distribution.md#10-the-jenkins-flow)). Stdout
holds the document and nothing else: the warnings found on the way go to stderr,
whatever `--error-format` says. The rules that span variants (§5.5) are checked
while the matrix is built.

```json
{"schema_version":1,"natpy_version":"1.2.0",
 "project":{"root":"","file":"","name":"","dist":"","version":"","emit":"library","lib_name":"",
            "default_variant":null,"umbrella_wheel":"x-1.2.0-py3-none-any.whl","extras":["ps5"],
            "flavor_extras":["ps5-o3-lto"],"recipes":["ps5"]},
 "ci":{"default_label":"","natpy_group":"natpy","index_url":null,"publish_url":null},
 "variants":[{"name":"","target":"","extra":"","emit":"","flavor":"o3-lto","linkage":"static",
   "backends":["gc","no_gc"],
   "ci_label":"","publish":true,"default":false,"flavor_extra":"ps5-o3-lto","dist":"x-ps5-o3-lto",
   "wheel":"x_ps5_o3_lto-1.2.0-py3-none-any.whl","output":"<relative>","uv_sync_args":["--extra","ps5"],
   "recipe":"ps5","recipes":[{"dist":"","name":"ps5","version":""}]}]}
```

| Field | Meaning |
|---|---|
| `schema_version` | `1`. A breaking change bumps it; additive fields do not. |
| `natpy_version` | natpy's PEP 440 version. |
| `project.root`, `project.file` | Absolute path of the project directory and of its `pyproject.toml`. |
| `project.name`, `project.dist` | `[project].name` as written; its PEP 503 normalization (the umbrella distribution). |
| `project.version` | The canonical PEP 440 version of the library (public unless a local version was passed with `--lib-version`); `""` for a project that declares none, such as an application. |
| `project.emit`, `project.lib_name` | The base recipe's `emit`; the bundle name. |
| `project.default_variant` | The default variant's name; `"default"` for a project without variants (its one build); `null` when there are several variants and none is the default. |
| `project.umbrella_wheel` | File name of the umbrella wheel `--emit umbrella-wheel` writes; `""` when the project has no library variant. |
| `project.extras` | The target extras the umbrella wheel provides: those of the published library variants, sorted. |
| `project.flavor_extras` | The flavor extras (`<extra>-<flavor>`, one per published library variant) the umbrella wheel provides, sorted. Additive: the schema stays at `1`. |
| `project.recipes` | The names of the target recipes the project publishes (§12), sorted; empty when no variant emits a library. Additive: the schema stays at `1`. |
| `ci` | `[tool.natpy.ci]`; `default_label` is `""` when unset, an unset URL is `null`. |
| `variants[].name` | The variant's name. The list is sorted by name. |
| `variants[].target`, `.extra` | The target label (`"host"` already replaced); its PEP 685 normalization. |
| `variants[].emit`, `.flavor`, `.linkage`, `.backends` | The merged `emit`; the flavor id; `"static"` or `"shared"` (shared-libraries.md); the backends in build order. |
| `variants[].ci_label`, `.publish`, `.default` | The label (the variant's, else the default; `""` when neither is set); `publish`; whether it is the default variant. |
| `variants[].dist`, `.wheel` | The payload distribution and wheel file name ([wheel-distribution.md §3](wheel-distribution.md#3-names-and-versions)); `""` for a variant that is not a library. |
| `variants[].output` | The `output` path with `/` separators, relative to the project root (absolute when it lies on another drive). |
| `variants[].flavor_extra` | The flavor extra that selects this variant's payload (`ps5-o3-lto`); `""` for a variant that is not a library. |
| `variants[].recipe` | The recipe the variant builds on, as written but with the distribution normalized (`"natpy-stdlib:ios-arm64"`), `""` for none. Additive. |
| `variants[].recipes` | The recipe chain that was merged, root first: `[{"dist","name","version"}]`; `dist` and `version` are `""` for the project's own recipes. Additive. |
| `variants[].uv_sync_args` | `["--extra", "<extra>-<flavor>"]` when that is a key of `[project.optional-dependencies]`, else `["--extra", "<extra>"]` when the target's extra is, otherwise `[]`: the arguments that install this variant's dependencies for its target (and flavor). |

## 9. Virtual environment discovery and dependency checks

A variant that is built against the compiled bundles of its dependencies finds
them in a virtual environment populated by `uv sync`. The environment is, in
priority order:

1. `--venv <dir>`;
2. `[tool.natpy] venv`;
3. `UV_PROJECT_ENVIRONMENT` (relative paths resolve against the project root);
4. `<root>/.venv`;
5. `VIRTUAL_ENV`;
6. the virtual environment natpy itself is installed in (counted only when its
   prefix holds a `pyvenv.cfg`).

The first candidate that exists as a directory is used. An explicitly named one
(`--venv`, `venv`) that does not exist draws a warning and the search goes on;
when nothing exists the build proceeds without an environment, which a project
with no NatPy dependency does not need.

The chosen directory reaches every child as `--venv <dir>`, which means
`--lib-search <dir>/lib/natpy/bundles/<effective target>` (the effective target
is `--target` or the host triple;
[library-bundles.md §5.2](library-bundles.md#52-consuming-a-bundle)). Each
installed library, and the stdlib, puts its bundles there as
`<name>-<version>+<flavor>.natpylib` directories
([wheel-distribution.md §4.4](wheel-distribution.md#44-the-consumers-virtual-environment)).

Before the first child starts, for each dependency `D` of
`[project].dependencies` that is not listed in `plain-dependencies`:

- no environment was found, or there is no `<venv>/lib/natpy/dists/<D>.json`
  (the umbrella wheel's marker): error "D is not installed (or not a NatPy
  library): run `uv sync`, or list it in `plain-dependencies`";
- the marker cannot be read: error asking to reinstall `D`;
- the marker exists but does not list the variant's target: error naming
  `D[<extra>]` and the targets `D` publishes (read from the marker);
- the marker lists the target but no bundle of `D` is in
  `<venv>/lib/natpy/bundles/<target>/` (a bundle counts when its manifest's
  `distribution` is `D` or its name is the marker's `lib_name`): error naming
  that directory and the command that installs it (`uv sync --extra <extra>`
  when the project lists that extra, else adding `D[<extra>]` to the
  dependencies).

A dependency whose marker lists the target but not the flavor this build links
is refused the same way, before any child starts: the flavor is the variant's, or
the `--lib-flavor` that names the library (or all of them), or, for the stdlib,
`--stdlib-flavor`. The message names the flavors it does publish
(`otherlib[ps5] is not available at flavor 'os': otherlib 2.3.0 publishes 'ps5'
at o0, o3-lto, but not os`); this is what a missing flavor extra on the umbrella
(wheel-distribution.md §4.2, "The dependency rule") turns into.

The same check covers the stdlib as `natpy-stdlib`, with the hint `natpy-compiler[<extra>]`
since the compiler's per-target extras pull `natpy-stdlib[<extra>]`
([wheel-distribution.md §9](wheel-distribution.md#9-natpy-itself-as-wheels)). It
applies only when the environment holds the `natpy-stdlib` marker, the variant
uses the stdlib (no `no-stdlib`), the target is not the host's — the stdlib that
ships with the compiler serves the host — and no `natpy_stdlib` bundle for the
target is already installed in the environment or in a `lib-search` directory.

**Recipes of other distributions.** A project whose variants or recipes name
`dist:name` (§4.9) reads those recipes from the same environment, before the first
variant is resolved. `--list-variants` and `--emit umbrella-wheel` look at every
variant, so they read every recipe the project names. A build — also with `--check`
or `-c` — reads only the recipes of the variant it builds (the default variant when
`--variant` is not given): the nearest `recipe` along its `inherits` chain (a variant
that sets its own, or clears it with `recipe = ""`, hides the one it inherits) and,
when that is a recipe of the project, the external recipe where the chain of its
`inherits` ends. A recipe that no built variant uses never needs its distribution, so
`natpy --variant a` builds while the distribution that variant `b` takes its recipe
from is not installed (an extra declares it, and `uv sync` ran without the extra);
building `b` reports it at `b`'s `recipe`. For each distribution `D` it needs (and, in
turn, the distributions the recipes in use build on; an unused recipe of a file that
is read does not bring its parent's distribution in):

- no environment was found: `resolve` error at the `recipe` value, "run `uv sync`"
  (`uv sync --group natpy` for `natpy-stdlib`, whose recipes the compiler's own
  dependency group brings);
- there is no marker `<venv>/lib/natpy/dists/D.json`: "D is not installed";
- the marker lists no recipes: "D 2.0 publishes no recipes (it may predate NatPy 1.12
  or define none): upgrade it, or choose a library that publishes them" — reinstalling
  cannot help, since the installed release has none;
- the marker lists recipes but `<venv>/lib/natpy/recipes/D.toml` is missing, is
  not valid TOML, has another schema version, holds a key a recipe may not carry, or
  breaks the rules of §12.1: the file's own errors are reported at their line and
  column *in that file*, followed by an error at the `recipe` value to reinstall `D`
  (`uv sync --reinstall-package D`);
- the file was written by another natpy: an error for `natpy-stdlib` ("align the
  natpy and natpy-stdlib pins"), a warning for any other distribution (§12.4);
- the file is fine but `D` publishes no recipe of that name: a `config` error
  (exit 2) at the value, with a "did you mean" and the installed version and names.

A distribution the project does not declare, an extra in the reference, and a
reference to the project's own distribution are configuration errors found when
the project is loaded (§4.9), with no environment needed.

The warning about a library dependency that names one of the library's own target
extras (§3.2) needs the target of every recipe the project names, so it is reported
once all of them were read (`--list-variants`, the umbrella, or a build of every
variant that uses an external recipe), not by a build that read only some.

A lock that holds mismatched NatPy versions is caught earlier and without a
build by `natpy --check-lock`
([wheel-distribution.md §7](wheel-distribution.md#7-consumer-setup-with-uv)).

These errors are `resolve`-stage diagnostics pointing into `pyproject.toml` (at
the dependency's line, for a library) and end the run with exit 1 before any
child is started: the project file is fine, the installation is not. `--check`
and `-c` run the same checks, and so does the lookup of recipes (§9 above).

## 10. Errors

Configuration problems are ordinary diagnostics with the stage `config`
(`"stage":"config"` in JSON, `[config]` in human output) whose span is a
position in the project file: `pyproject.toml:7:1`. They exit with code **2**,
like other usage errors ([cli.md §4](cli.md#4-exit-codes)). Human mode:

```
pyproject.toml:12:1: error: unknown key 'optmize' in [tool.natpy.variants.ps5] (did you mean 'optimize'?) [config]
```

An error inside a recipe file another distribution published points at the file,
`<venv>/lib/natpy/recipes/<dist>.toml:12:5` (the JSON diagnostic's `file`), and is
followed by a note at the `recipe` value of the project that brought the recipe
in (`the recipe 'mylib:xbox-one' is inherited by variant 'game'`). An
undefined variable in a recipe — `${GXDKLatest}` on a machine without the GDK — is
a configuration error (exit 2) found when the variant is resolved, before any child
starts. A recipe that cannot be read at all is an installation problem (exit 1,
§9).

A version that cannot be resolved is a configuration error too: `--lib-version
git` or `version-source = "git"` without `git` on `PATH`, outside a work tree or
on a tag that is not a PEP 440 version, and a version that fails the
`--require-tag` gate.

A `docs` or `assets` entry (§4.10) that matches no file, names a directory, selects
build output or puts two files at one place is reported at the entry when the project
is loaded, before any variant is resolved.

A child natpy that fails keeps its own exit code (1 for a program error, 3 for
a backend error, 2 for a usage error such as an undefined variable in a bundle's
export flags, ...): project mode reports the child's diagnostics as the child
printed them and adds the replay line (§6.2). An installation problem (§9) is a
`resolve`-stage error with exit 1; a failure of project mode itself is an
`internal`-stage error, with exit 1 when a file cannot be written or a child
produced no bundle, and 4 when the child natpy cannot be started or an exception
escapes.

Warnings (a `[build-system]` table, a library dependency naming the library's own
target extra, `docs` or `assets` where no wheel carries them (§4.10), `vcvars` on a host that is not Windows, a local version about to be
published, an explicitly named virtual environment that does not exist) never
change the exit code; they are printed once the run ends, to stderr (or as
`warning` diagnostics with `--error-format json`). Message text is not stable
across compiler versions.

## 11. Worked examples

The console examples show the shape of a recipe; the SDK variable names, file
names, macros and libraries come from the vendor's documentation and the
agent's installation. Variants that depend on an SDK this repository cannot
ship are marked `publish = false` until the owner completes them.

### 11.1 Desktop library: LLVM-mingw and MSVC, two flavors

```toml
[project]
name = "mylib"
version = "1.2.0"
description = "Geometry helpers for NatPy"
dependencies = ["otherlib>=2"]

[tool.natpy]
emit = "library"
default-variant = "windows-gnu"
optimize = 3
lto = true

[tool.natpy.variants.windows-gnu]
target = "windows-x86_64-gnu"          # LLVM-mingw clang++ (autodetected)

[tool.natpy.variants.windows-gnu-o0]
inherits = "windows-gnu"
optimize = 0                           # a second flavor of the same target: o0
lto = false

[tool.natpy.variants.windows-msvc]
target = "windows-x86_64-msvc"
windows-toolchain = "msvc"             # cl.exe / link.exe / lib.exe
vcvars = "x64"                         # no Developer Command Prompt needed
ci-label = "windows11"
```

`natpy` builds `windows-gnu`; `natpy --variant windows-msvc` the MSVC bundle. A
`windows-toolchain = "clang-cl"` variant with `target = "windows-x86_64-clangcl"`
needs neither `vcvars` nor a Developer Command Prompt.
`windows-gnu` and `windows-msvc` publish `o3-lto` payloads, `windows-gnu-o0` an
`o0` one.

### 11.2 Android (NDK)

The stdlib publishes a recipe and its payloads per ABI, `android-arm64-v8a` for devices and `android-x86_64` for the
emulator (§12.3). An app loads a library:

```toml
[project]
name = "game"
version = "0.1.0"

[project.optional-dependencies]
android-arm64-v8a = ["natpy-stdlib[android-arm64-v8a]"]

[dependency-groups]
natpy = ["natpy-compiler"]

[tool.natpy.variants.android]
recipe = "natpy-stdlib:android-arm64-v8a"
emit = "shared"                         # one libgame.so, the stdlib inside (shared-libraries.md section 3f)
sources = ["android/jni.cpp"]
ldflags = ["-llog"]                     # what jni.cpp uses
optimize = 3
lto = true
```

```bash
export NDK_BIN=$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/linux-x86_64/bin   # darwin-x86_64, windows-x86_64
uv sync --group natpy --extra android-arm64-v8a
uv run --no-sync natpy --variant android       # build/natpy/android/libgame.so, for app/src/main/jniLibs/arm64-v8a/
```

`android/jni.cpp` starts the library and calls into it:

```cpp
#include <jni.h>
#include "natpy_game.h"

extern "C" JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM*, void*) {
    return natpy_game_init(0, nullptr) == 0 ? JNI_VERSION_1_6 : JNI_ERR;
}
```

The NDK is r30, which the payloads are built with, or a later one: a program links its libc++, and an LTO flavor's bitcode
needs its LLVM. The app's `minSdk` is 29 or higher. An app's standard output goes nowhere: print through `liblog`. It has no
directory for temporary files either, until it sets `TMPDIR` to its `getCacheDir()`. `sys.platform` is `"android"`.

Without `emit = "shared"` the variant builds an executable, which runs from `adb shell` in `/data/local/tmp`.

### 11.3 Xbox (GDK, MSVC `cl.exe`)

```toml
[tool.natpy.variants.gdk-x64]
target = "gdk-x64"
publish = false
windows-toolchain = "msvc"
env-script = ["${GDK_ENV_SCRIPT}"]      # the SDK's environment script: INCLUDE, LIB, PATH
defines = { WINAPI_FAMILY = "${GDK_WINAPI_FAMILY}" }
include-dirs = ["${GDK_ROOT}/include"]
ldflags = ["/LIBPATH:${GDK_ROOT}/lib/x64"]
```

`${GDK_ENV_SCRIPT}` is read when the variant is resolved (from the machine's
environment), so it names the script, not something the script defines.

For the consoles themselves (Xbox One and Series) NatPy publishes neither recipes nor
stdlib payloads. The stdlib project has both as `publish = false` tables
(`runtime/python/natpy_stdlib/pyproject.toml`), for a team that has the GDK: copy the
recipes `windows-clangcl`, `xbox-common` and `xbox-one` or `xbox-series` into the game's
`[tool.natpy.recipes]`, build the payload with `natpy --project runtime/python/natpy_stdlib
--variant xbox-series-o0 --emit wheel` from the checkout of the compiler's own version,
install that wheel in the game's environment, and define `GXDKLatest` (the GXDK root with a
trailing separator; the GDK installer sets it). Those recipes compile with clang-cl, so
besides the GDK the game needs only Visual Studio's "C++ Clang Compiler for Windows"
component, and no Visual Studio environment. To debug such a variant in Visual Studio, `natpy --project . --emit-vcxproj vs` writes a project whose
`Gaming.Xbox.Scarlett.x64` configuration deploys with the game's
`visual-studio.game-config = "MicrosoftGame.config"` ([visual-studio.md](visual-studio.md)).

### 11.4 PlayStation (Clang-based SDK)

```toml
[tool.natpy.variants.ps5]
target = "ps5"
publish = false
cxx = "${SCE_PROSPERO_SDK_DIR}/host_tools/bin/prospero-clang.exe"
ar = "${SCE_PROSPERO_SDK_DIR}/host_tools/bin/prospero-llvm-ar.exe"
optimize = 3
lto = true
lto-cache = false
link-inputs = ["vendor/libsdkwrap.a"]           # shipped in the bundle's slot
export-ldflags = ["-lSceVideoOut_stub_weak"]    # added to the consumer's link
ci-label = "ps5"
```

### 11.5 macOS with Objective-C and Objective-C++ sources

```toml
[project]
name = "mac-app"
version = "0.1.0"

[tool.natpy]
main = "app.main"
target = "host"

[tool.natpy.variants.macos]
sources = ["native/*.m", "native/*.mm"]
include-dirs = ["native/include"]
ccflags = ["-arch", "x86_64", "-arch", "arm64"]
objcflags = ["-fobjc-arc"]
ldflags = ["-framework", "Foundation"]
```

The same sources in a *library* variant move the frameworks to
`export-ldflags = ["-framework", "Foundation", "-ObjC"]`, so every consumer links
them (§7).

### 11.6 A target recipe shared by two variants

```toml
[tool.natpy.recipes.windows-msvc]
target = "windows-x86_64-msvc"
windows-toolchain = "msvc"
vcvars = "x64"
ldflags = ["/SUBSYSTEM:CONSOLE"]

[tool.natpy.variants.app-o0]
main = "app.main"
recipe = "windows-msvc"

[tool.natpy.variants.app-o3]
inherits = "app-o0"          # the recipe comes along; only the flavor changes
optimize = 3
lto = true
```

### 11.7 The browser (Emscripten)

```toml
[tool.natpy.variants.web]
recipe = "natpy-stdlib:web"          # em++ and emar come from PATH: activate an emsdk first (emsdk_env)
main = "app.main"
backends = ["no_gc"]                 # the stdlib's browser payloads hold no gc backend
optimize = "s"
output = "build/web/index.html"      # em++ writes index.html, index.js and index.wasm side by side
binary-ldflags = ["-sALLOW_MEMORY_GROWTH=1"]
```

The stdlib payload comes with the `web-wasm32` extra (`natpy-compiler[web-wasm32]`). The recipe compiles and links with
`-fwasm-exceptions`, so a C or C++ library the program links (built with CMake or a makefile, outside natpy) has to be
compiled with the same flag, or the link fails on its `setjmp`/`longjmp` or exception symbols. The page's event loop
owns the only thread: a `__main__` that loops forever freezes the tab, so a program with a frame loop hands the frame
to `emscripten_set_main_loop` (through `__emit_cpp__`) and returns. An `asyncio` program starts its loop with
`loop.run_hosted()` instead of `asyncio.run`, which would have to wait ([async.md §14](../03-semantics/async.md)). What Emscripten offers the link line -- a preloaded
file system, a page template, exported runtime methods -- goes in `binary-ldflags`.

## 12. Published recipes

A recipe can be published so that other projects build on it: the NatPy stdlib
publishes the recipes of the targets it has payloads for, and any NatPy library can do the
same. A consumer then writes `recipe = "natpy-stdlib:ios-arm64"` instead of
repeating the toolchain, SDK paths, defines and flags of that target.

### 12.1 What a published recipe may say

A published recipe is flattened along its local `inherits` chain (a parent that
is another distribution's recipe stays a reference) and carries only the keys of
the table in §4.9, minus the producer-local `export-*` keys. Because a recipe
ships no files and the producer's machine is not the consumer's, a published
recipe obeys these rules, checked when the project is loaded in a project where some
variant emits a library, published or not (the umbrella is written either way); a
project with no library variant publishes no recipes and its recipes are not checked:

- `target` is never `"host"`: the consumer's host is not the producer's;
- every `include-dirs` entry starts with `${` (the directory comes from a
  variable the consumer defines, such as `${GXDKLatest}`);
- `cxx`, `cc`, `ar` and the program of `env-script` are bare program names looked
  up on `PATH`, or start with `${`;
- `${PROJECT_ROOT}` is not used anywhere, with or without a default: it names the
  producer's tree (the escape `$${PROJECT_ROOT}` is the literal text and is allowed);
- a recipe that is only inherited by published recipes (`publish = false`) is
  checked through each of them, and an error names the published recipe it
  affects.

### 12.2 The recipe file

`--emit umbrella-wheel` writes the published recipes into the umbrella wheel as
`<esc>-<version>.data/data/lib/natpy/recipes/<dist>.toml`, and the marker
(`lib/natpy/dists/<dist>.json`, [wheel-distribution.md §3](wheel-distribution.md#3-names-and-versions))
lists their names in `recipes`. The umbrella is the right carrier: it is independent
of the target, small, and always installed (the compiler requires the stdlib's
umbrella, so `uv sync --group natpy` already brings the stdlib's recipes), whereas
a recipe in a payload would only be readable once the payload for a target is
installed, and `--list-variants` needs the recipe to learn that target.
Payloads and `.natpylib` manifests are unchanged
([library-bundles.md](library-bundles.md)).

The file is written deterministically — LF line endings, recipes sorted by name,
keys in the order of the table in §4.9, a defines or env table after the other
keys, every array one element per line so a diagnostic about an element points at
it — and each recipe is preceded by a comment naming the recipes it was flattened
from:

```toml
# Written by natpy for the recipes of mylib; a consumer reads it, nobody edits it.
[natpy-recipes]
schema-version = 1
dist = "mylib"
version = "2.0.0"
natpy-version = "1.12.0"

# xbox-one, flattened from: xbox-one, xbox-common, windows-clangcl
[recipes.xbox-one]
target = "xbox-one"
windows-toolchain = "clang-cl"
include-dirs = [
    "${GXDKLatest}gameKit/Include",
]

[recipes.xbox-one.defines]
_USE_GDK = "1"
```

A published recipe is the recipe flattened along its local `inherits` chain
(scalars replace, lists append, tables merge per key, exactly as for variants), so a
`publish = false` helper appears only inside the recipes that inherit it. When the
chain ends at another distribution's recipe, the file keeps it as `inherits =
"<dist>:<name>"` and the consumer resolves it in its own environment. Strings are
stored as written, unexpanded; the producer's `export-*` keys are not written.
Defines set to `false` are removed by flattening, except where an external parent
could define the same name. Recipe names live in their own namespace
(`[A-Za-z0-9_-]+`), separate from variants.

The umbrella of a project that publishes no recipe carries no recipe file and an
empty `recipes` list.

### 12.3 Using a recipe another distribution published

```toml
[project]
dependencies = ["mygame>=1.2"]

[tool.natpy.variants.game-windows]
recipe = "mygame:windows-gnu"       # recipes: mygame's umbrella wheel
main = "game.main"
optimize = 3
lto = true
```

The reference is resolved in the project's virtual environment (§9). The recipe's
settings are merged below the variant's own (§4.9, §5.2), their strings are
expanded in the consumer's environment (§5.3), and two checks keep a recipe from
naming the consumer's tree: after expansion every `include-dirs` entry and every
`cxx`, `cc`, `ar` and `env-script` program that contains a directory separator must
be absolute (otherwise a configuration error at the recipe's own string), and
nothing in a recipe can set the sources, the entry point or the flavor.

`natpy -v` prints one `[natpy] recipe <dist>:<name> <version> from <file>` line per
recipe of the variant, then each program it runs, so what the recipe contributed
can be audited; `--list-variants` reports the chain in `variants[].recipes` (§8).
`uv_sync_args` is still derived from the variant's resolved target, which can now
come from a recipe.

**Trust.** A recipe has the trust of the library it comes from: it is an explicit,
hash-locked dependency of the project whose compiled code and `export-ldflags`
already reach the consumer's link. A recipe may run a program (`env-script`) under
the path rule of §12.1, so the file is plain text that `-v` prints. It cannot carry
`extra-args`, `libs`, `lib-search`, `link-inputs`, `inputs`, `source-paths`,
`sources` or `output`, so it cannot add inputs or arbitrary command-line flags. No
option turns the lookup off: a project that does not want a library's recipes does
not name them.

**The stdlib's recipes.** `natpy-stdlib` publishes one recipe per platform it builds a payload for, and builds
those payloads on the same recipes: `windows-gnu`, `macos`, `linux`, `ios-arm64`, `ios-simulator-arm64`,
`android-arm64-v8a`, `android-x86_64` and `web`. A recipe reads its SDK from an environment variable the consumer defines:

| Variable | Used by | Meaning |
|---|---|---|
| `IOS_SDK` | `ios-arm64` | The iPhoneOS SDK (`xcrun --sdk iphoneos --show-sdk-path`); Xcode's default path when unset. |
| `IOS_SIMULATOR_SDK` | `ios-simulator-arm64` | The iPhoneSimulator SDK; Xcode's default path when unset. |
| `NDK_BIN` | `android-arm64-v8a`, `android-x86_64` | The directory of the NDK's `clang++` and `llvm-ar`, `<NDK>/toolchains/llvm/prebuilt/<host>/bin`. |

NatPy defines none of them; the names are the contract. Every other recipe of the stdlib project is private
(`publish = false`): `windows-clangcl`, `xbox-common`, `xbox-one` and `xbox-series` (clang-cl), `windows-msvc`,
`xbox-msvc-common`, `xbox-one-msvc` and `xbox-series-msvc` (`cl.exe`), and `linux-arm64`, `ps4`, `ps5`,
`windows-gdk-x64` and `windows-gdk-x64-clang` (§11). No payload of theirs is published either.

The Xbox recipes compile with clang-cl (`windows-toolchain = "clang-cl"`), so they need no Visual Studio environment:
only Visual Studio's "C++ Clang Compiler for Windows" component and the GDK. They set the GUI subsystem and the C
runtime's entry point (`-Wl,/SUBSYSTEM:WINDOWS,/ENTRY:mainCRTStartup`) as `binary-ldflags`, which only a program's link
line reads. The libraries the console needs (`-l<lib>`), the `/NODEFAULTLIB` set and the GXDK library directories
(`-L<dir>`) are `export-ldflags` of the stdlib bundle built with them, which every consumer's link line gets. Each
console's CPU is named with `-march` (`btver2` for Xbox One, `znver2` for Xbox Series).

`web` builds for the browser with Emscripten (`target = "web-wasm32"`, §11.7) and reads no variable: `em++` and
`emar` are bare names, so an activated emsdk has to be on `PATH`. It compiles and links with `-fwasm-exceptions`,
which every object of a link has to share, asks for no threads (a page has one unless it is served with
cross-origin isolation), and turns `section-gc` and the LTO cache off: `wasm-ld` drops what nothing references by
default and has no `--icf`. Its payloads hold the `no_gc` backend only, because the collector of the `gc` backend
runs on threads of its own, so a consumer sets `backends = ["no_gc"]`; and there are no shared twins, since a
page loads one module.

### 12.4 Versions and compatibility

A recipe file records the version of natpy that wrote it. In a consistent lock the
producer's natpy equals the consumer's (`natpy` requires `natpy-stdlib==<its
version>`, and a library's umbrella requires the same stdlib), so a mismatch means
the pins disagree: for `natpy-stdlib` it is an error asking to align them, for any
other distribution a warning, since its recipes were built on a different natpy
that may know other settings. A `schema-version` other than the one this natpy reads
is an error asking to reinstall.

A recipe's list settings (flags, include directories) append to the consumer's and
cannot be removed by it; a consumer overrides scalars, replaces a define's value
or removes it with `NAME = false`.

## Open design questions

- **uv workspaces and monorepos.** Several NatPy projects in one repository
  sharing a lock file and a virtual environment (`[tool.uv.workspace]`). The
  discovery rule ("the first `pyproject.toml` decides") stops at a workspace
  member, not at the workspace root, and the venv and dependency checks (§9)
  assume one project per environment.
- **`natpy init`.** A command that scaffolds `pyproject.toml`, `src/` and the
  CI file for a new project, instead of copying
  [`pyproject.toml.example`](../../pyproject.toml.example).
- **Per-variant CI test commands.** A way for a variant to declare how the
  Jenkins template tests its output (the binary may be a cross-built console
  executable the agent cannot run, or need a device).
- **Removing a flag a recipe appends.** A consumer can replace a scalar and
  remove a define, but a flag or an include directory a recipe adds to a list stays
  (§4.9). A syntax to drop one (or a second, independent recipe axis, or several
  recipes per variant) is left until a project needs it.
- **Recipes without a library, and a fixed-directory fallback.** Only an
  umbrella wheel carries recipes today, so a project publishes them with a library
  (§12.2) and a consumer finds them in a virtual environment; the zip and `.dmg`
  installs of natpy have no environment to read from.
- **Recording the effective recipe in the manifest.** A bundle records the
  triple label, toolchain family, LTO, sanitizers, C++ standard and MSVC CRT,
  not the flags, so a consumer must use a compatible recipe by convention.
  Storing the recipe (or a digest of it) would allow a consumer to warn when
  it differs.
- **An untracked override for NDA-sensitive flags.** SDK paths and flags that
  an NDA keeps out of the repository reach a variant today through `${SDK}`
  environment variables. A gitignored local file merged under the project file
  (as an extra layer between the variant and the command line) would keep them
  out of `pyproject.toml` without environment plumbing.

## See also

- [cli.md](cli.md) — every flag a variant lowers to, exit codes, the
  diagnostic JSON schema and the environment variables.
- [wheel-distribution.md](wheel-distribution.md) — the payload and umbrella
  wheels `--emit wheel` writes, `uv` and the registry, and the CI flow that
  consumes `--list-variants`.
- [library-bundles.md](library-bundles.md) — the `.natpylib` format, flavors,
  the manifest fields project mode fills and the library search order.
- [project-layout.md](project-layout.md) — the source layout of
  `src/project/`, `src/package/` and `src/backend/process.*`, and where natpy
  finds its own resources.
- [cpp-glue.md](cpp-glue.md) — the primitives that reach native sources.
- [../05-stdlib/module-resolution.md](../05-stdlib/module-resolution.md) —
  stdlib precedence between the fixed directory, the virtual environment and
  `--lib-search`.
- [`pyproject.toml.example`](../../pyproject.toml.example) — a commented
  starting point.
