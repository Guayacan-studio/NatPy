# Command-Line Interface — `natpy`

> The command-line contract of the NatPy compiler executable (`natpy` on
> Unix, `natpy.exe` on Windows): its invocation form, options, exit codes,
> diagnostic formats, and how flags map onto the pipeline stages in
> [pipeline.md](pipeline.md). Every option below is parsed by
> `src/cli/args.cpp`; an option not listed here is rejected as a usage error
> (exit 2).

## 1. Synopsis

```
natpy [options] <inputs...>                    classic mode
natpy [options] @response-file
natpy [options]                                project mode: no inputs, a pyproject.toml found
natpy [options] --project <pyproject.toml|dir> [--variant <name>]
```

`<inputs...>` are NatPy source files (`.py`), dotted module names, or
directories. **The inputs alone decide which modules are compiled**: a
directory is walked recursively for every `.py` under it, a file is one
module, a dotted name is resolved against the `-I` roots. `-I` only tells
`natpy` how a file path maps to a dotted module name (`-I src` makes
`src/a/b.py` the module `a.b`); it does **not** pull in modules by itself, so
an imported module that is not among the inputs is an `unknown module` error.
The usual invocation is therefore `natpy -I src src`.

When several files have the same dotted name, one is compiled and the others are
ignored, chosen as `sys.path` chooses: the file under the **earliest `-I`** root
wins (a file under no root ranks after all of them, in input order), and within one
root the package `a/b/__init__.py` wins over the module `a/b.py`. The order of the
inputs under `-I` roots and of the entries of a directory never matters, so an overlay
goes first: `natpy -I overlay -I src overlay src`. The choice is made per module:
unlike CPython, where the first root with a package hides that package in the others,
`overlay/pkg/a.py` and `src/pkg/b.py` are both compiled. A package's `__init__.py` is the module
`a.b` itself ([modules.md §2a](../03-semantics/modules.md)).

**Project mode.** Instead of inputs and flags, a project can describe its
builds in `pyproject.toml` (`[tool.natpy]` and per-target
`[tool.natpy.variants.<name>]` tables) and run `natpy` with no inputs. The mode
is selected by `--project`, by any of `--variant`, `--list-variants`,
`--emit wheel` and `--emit umbrella-wheel`, or by an invocation with no inputs
(and no `--bundle-merge`) that finds a `pyproject.toml` with a `[tool.natpy]`
table at or above the current directory; the first `pyproject.toml` found
decides. `--help` and `--version` are answered before any project file is read.
Project mode lowers a variant to the classic invocations described below, one
child `natpy` per memory-model backend, so every flag in §2 keeps its meaning
there. See [project-config.md](project-config.md).

Any argument spelled `@<path>` is a **response file**: `natpy` reads
`<path>` as UTF-8 text (like every argument, [project-layout.md §4](project-layout.md#4-cross-platform-build),
"Text encoding"), splits its contents on whitespace/newlines (honoring `"..."` /
`'...'` quoting for entries containing spaces, one logical argument per
token), and substitutes the result in place of the `@<path>` argument before
the rest of argv parsing proceeds — the same convention `clang`/`gcc`/`link.exe`
use. It exists for very large module sets hitting Windows' ~32K command-line
limit, and project mode writes one per child build
([project-config.md §6.2](project-config.md#62-the-build-loop)). `@` is
recognized only as the first character of an argument; multiple `@file`
arguments are expanded left to right; response files may not nest (an
unquoted `@file` token found inside a response file is a usage error, exit 2,
while a quoted token is an ordinary argument even when it starts with `@`).

By default `natpy` runs the **full build**: it emits C++ for every module and
invokes the external C++ compiler to produce the final artifact. `-c` stops
after emitting C++; `--check` stops after type-checking.

## 2. Options

Arguments are always spaced (`-I src`, `-j 4`, `-O 2`) except where a glued
form is listed explicitly (`-O2`, `-DNAME[=V]`, `-fsanitize=`, `--lto-cache=`,
`--ast-bridge=`). A repeatable option that takes a list of flags has a plural
form that splits its value on whitespace (`--cxxflags "-Wall -Wextra"`) and a
singular form that takes exactly one argument and never splits it
(`--cxxflag -Wall`); project mode renders only the singular forms.

### Output and mode

| Option | Argument | Meaning |
|---|---|---|
| `-o`, `--output` | `<path>` | Final artifact path. For a full build: the binary / library. For `--emit library` and `--bundle-merge`: the **parent directory** the `<name>-<version>+<flavor>.natpylib` bundle directory is created in. Under `--emit wheel` / `--emit umbrella-wheel` (project mode): the directory the wheel is written to. Ignored by `-c`. Default: `a.out` (`a.exe` on Windows); for `--emit shared`, the library's own name (`lib<lib>.so`, `lib<lib>.dylib`, `<lib>.dll` for MSVC, `lib<lib>.dll` for MinGW; with a `_no_gc` suffix under `--no-gc`, [shared-libraries.md §3b](shared-libraries.md)), next to which the C header `natpy_<lib>.h` and the deployed run-time files are written; for `--emit static`, `lib<lib>.a` (`<lib>.lib` for MSVC names). |
| `-c`, `--compile-only` | — | **Emit C++ only** (run stages S0–S6) for the project's own modules; do not invoke the external C++ compiler. The bootstrap TU is a step of the full build (S7) and is *not* written, so neither is the entry function `--entry-name` renames ([modules.md §6.5](../03-semantics/modules.md#65--c----emit-cpp)). |
| `--check` | — | Type-check only: run S0–S5, write **no** files. Fastest way to validate a program. Exit 0 iff it type-checks. |
| `--emit` | `binary\|static\|shared\|library\|cpp\|wheel\|umbrella-wheel` | What to produce. `binary` (default) is an executable; `cpp` is the long form of `-c`; `shared` builds a shared object (no `main`; implies `--linkage shared` and requires `--lib-name`, which names its export macro and its C entry points; with `--main`, it also exports an entry function, [shared-libraries.md §3d](shared-libraries.md)); `library` builds a precompiled, redistributable `.natpylib` bundle another NatPy project consumes via `--lib` (requires `--lib-name`, see [library-bundles.md](library-bundles.md)). `static` archives the objects of the build, its native sources and `.o` link inputs included, into one static library for a C++ program to link ([modules.md §6.6](../03-semantics/modules.md)); it needs `-o` or `--lib-name`, and refuses a link input that is no object, which the program links itself. `wheel` and `umbrella-wheel` exist in project mode only: `wheel` builds the selected library variant and packs its payload wheel, `umbrella-wheel` packs the metadata-only umbrella wheel ([wheel-distribution.md](wheel-distribution.md)). A later `--emit` always replaces an earlier `-c`/`--emit`: `-c --emit binary` is a full build. |
| `--out-dir` | `<dir>` | Directory for the generated `.h` / `.cpp` tree (mirrors the module package layout) and, for a full binary build, the bootstrap TU. Default: `./natpy-out`, for full builds and `-c` alike. |
| `--main` | `<module>` | The entry module, which must declare `def __main__() -> int:` (module top level is declarations-only — [modules.md §6](../03-semantics/modules.md)); its return value is the process exit code. Required for `--emit binary` when more than one input module is compiled; optional with exactly one. A shared library (`--emit shared`, or `--emit library --linkage shared`) given one exports an entry function running it ([modules.md §6.6](../03-semantics/modules.md)). |
| `--entry-name` | `<name>` | The C symbol of the generated entry function (`--emit binary`, and a shared library given `--main`, whose default is `natpy_<lib>_main` and which refuses `main`). Default: `main`. With a name, the bootstrap TU defines `extern "C" int <name>(int argc, char** argv)` with the usual body instead of `main`, and a native source of the program (`--extra-source`) or a platform layer calls it ([modules.md §6.3](../03-semantics/modules.md#63-__main__---int-and-the-bootstrap-translation-unit---emit-binary-the-default)). It names a function, where `--main` names the entry *module*. The name must be a C identifier, not a C++20 keyword, not reserved (`__*`, `_` plus an uppercase letter), not `wmain`, `WinMain`, `wWinMain`, `DllMain` or `_tmain`; anything else, and an empty value, is a usage error (exit 2). Ignored with a warning by the other emits, and by a shared library without `--main`. |

### Visual Studio project

| Option | Argument | Meaning |
|---|---|---|
| `--emit-vcxproj` | `<dir>` | Run S0–S6, then write a Visual Studio 2022/2026 project (`.vcxproj`, `.vcxproj.filters`, `.sln`) carrying the MSVC build this run would perform, instead of building. Needs `--windows-toolchain msvc` (any host). In project mode: one configuration per MSVC variant. See [visual-studio.md](visual-studio.md). |
| `--vs-project-name`, `--vs-config-name` | `<name>` | Project/solution name and the configuration this run writes (configurations accumulate in `<dir>`). |
| `--vs-version` | `2022\|2026\|auto` | `PlatformToolset` `v143`/`v145`; `auto` (default) asks `vswhere`. |
| `--vs-platform` | `<name>` | MSBuild platform; default from `--target` (`Gaming.Xbox.Scarlett.x64` for `xbox-series`, ..., `x64` otherwise). |
| `--vs-debug-dir`, `--vs-debug-args`, `--vs-debug-env` | `<dir>`, `<args>`, `NAME=VALUE` | The debugger's working directory, arguments and environment (`--vs-debug-env` repeatable; `INCLUDE`/`LIB`/`PATH` also become MSBuild's search paths). |
| `--vs-game-config`, `--vs-gdk-edition` | `<file>`, `<edition>` | `MicrosoftGame.config` and `XdkEditionTarget` of a GDK (`Gaming.*`) configuration. |
| `--vs-backend` | `gc\|no_gc` | Project mode only: regenerate the configuration of one backend (the regeneration command a project writes uses it). |
| `--vs-regen` | `<rsp>` | The response file the configuration's regeneration step runs (`natpy @<rsp>`) instead of the run's own command line. Project mode passes it to each child run (its `<config>.regen.rsp`, [visual-studio.md §6](visual-studio.md)); not meant to be given by hand. |

### Lock consistency

| Option | Argument | Meaning |
|---|---|---|
| `--check-lock` | — | A distinct mode: checks that the NatPy distributions locked in a `uv.lock` agree with this compiler, and exits. `natpy`, `natpy-stdlib` and every `natpy-stdlib-*` payload must be at the compiler's own PEP 440 version (compared as versions, so `1.10` equals `1.10.0`), in every resolution fork that locks them; an umbrella's payloads (`mylib-<extra>-<flavor>`, listed in its `optional-dependencies`) must be at the umbrella's version. Each offending entry is one `resolve`-stage error at the line of its `version` (`uv.lock:1234: natpy-stdlib-ios-arm64-os is 1.8.0 but the compiler is 1.10.0`; in the `--error-format json` form `file` and `line` carry the same). A development compiler (version `0+…` or with a local segment such as `.dirty`) is no reference: the entries are compared with the locked `natpy` instead, and a note says so. Exit 0 consistent, 1 inconsistent, 2 no usable lock (missing, unreadable, not TOML) or a mix with a build (an input, `--project`, `--variant`, `--list-variants`, `--bundle-merge`, `--check`, `--clean`, `-c`/`--emit`). It is an option rather than a subcommand because the CLI has none (positionals are modules), the compiler wheel ships no Python tooling to host one, and the binary already links the TOML reader and the PEP 440 comparison. See [wheel-distribution.md §7](wheel-distribution.md#7-consumer-setup-with-uv). |
| `--lock` | `<uv.lock>` | (With `--check-lock`) the lock to check. Default: `./uv.lock`, else the `uv.lock` beside the `pyproject.toml` found above the working directory. |

### Module resolution

| Option | Argument | Meaning |
|---|---|---|
| `-I`, `--source-path` | `<dir>` | Add a root to the module search path (repeatable). Maps file paths and dotted names per [modules.md §1](../03-semantics/modules.md); see §1 for what it does *not* do. |
| `--no-stdlib` | — | Do not auto-register the stdlib bundle (see below). Mirrors `-nostdinc`; needed to build the stdlib itself, or to supply a custom stdlib bundle via `--lib`. Combining it with `--stdlib-flavor` is a usage error. |
| `--stdlib-flavor` | `<id>` | Override the stdlib bundle flavor id otherwise derived from `-O`/`-flto`/`-fsanitize=` (library-bundles.md §4a.1), e.g. `o0`, `o3-lto`. |
| `--lib` | `<bundle.natpylib>` | Register a precompiled library bundle (a directory) as a module search root (repeatable; earlier `--lib` wins over later, all win over searched bundles and the implicit stdlib bundle). Resolves without re-parsing the producer's `.py` source — see [library-bundles.md](library-bundles.md). |
| `--lib-search` | `<dir>` | Register every `*.natpylib` bundle directly inside `<dir>` (repeatable). The bundles come after the explicit `--lib` ones and before the stdlib, sorted by the `dependencies` of their manifests, dependents first; one whose name was given with `--lib` is skipped, and two versions of one name are an error. See [library-bundles.md §5.2](library-bundles.md#52-consuming-a-bundle). |
| `--venv` | `<dir>` | A virtual environment holding installed bundles: shorthand for `--lib-search <dir>/lib/natpy/bundles/<effective target>`, where the effective target is `--target` or the host triple ([wheel-distribution.md](wheel-distribution.md)). |
| `--lib-flavor` | `[<lib>=]<id>` | The flavor to pick for searched bundles, for the bundle named `<lib>` or (without `<lib>=`) for every searched bundle that has no override of its own. Default: the build's own flavor. Repeatable; a later entry for the same `<lib>` wins. |
| `--lib-name` | `<name>` | (`--emit library`; required) The bundle's name; the bundle directory is `<name>-<version>+<flavor>.natpylib`. |
| `--lib-version` | `<version>` | (`--emit library`) The bundle's version. Default: `0.0.0`. The word `git` takes it from the work tree: `git describe --tags --always --dirty` run in the working directory (the project directory in project mode) and mapped to PEP 440 by the mapping natpy's own version uses ([wheel-distribution.md §3](wheel-distribution.md#3-names-and-versions)): `1.1` on a clean tag `v1.1`, `1.1.post3+g<hash>` three commits later, `…dirty` with a modified tracked file, `0+g<hash>` with a warning when no tag is reachable (shallow clones: fetch the tags). It needs `git` on `PATH` and a work tree git accepts (a usage error otherwise, git's own message included); a tag that is not a PEP 440 version is an error too. A monorepo describes the whole repository, and a `-dirty` on CI usually means generated files. Project mode reads the same through `version-source = "git"` ([project-config.md §3.2](project-config.md#32-the-project-table)). |
| `--require-tag` | `<tag>` | (`--emit library`; CLI only) The release gate: after the version is resolved from any source (`--lib-version`, `git`, the project file), it must be public and PEP 440-equal to the version the tag names (`1.1.0` against `v1.1` passes), or the run is a usage error that names both strings (`version '1.1.post88+geb61997' is not the release 'v1.1': 88 commits past the tag, dirty working tree`). The tag must itself be a release tag: one that maps to a version with a describe suffix, a `.post`, a local segment or `dirty` is refused, and so is an empty value, because a gate that accepts everything would silently disable itself. Not knowing the version is an error as well. Only a library that produces a bundle has a version to check: in project mode applications and `--check`/`-c` runs are not gated; classic mode refuses `--require-tag` without `--emit library`. |
| `--lib-distribution` | `<dist>` | (`--emit library`) The manifest's `distribution`: the PEP 503 name of the umbrella wheel that carries the bundle. |
| `--linkage` | `static\|shared` | How the build links NatPy libraries, the stdlib included ([shared-libraries.md](shared-libraries.md)). `shared` gives the `-shared` flavor ([library-bundles.md §4a.1](library-bundles.md)) and requires every bundle of the link to be shared (I4). With `--emit library` it links a shared library (against its dependencies' shared slots) and ships it in the bundle's slot with its C entry header `natpy_<lib>.h`; it compiles position-independent code on ELF and, on Windows, defines `NATPY_BUILDING_<lib>` (and `NATPY_RT_BUILDING` in a build of `builtins`). A program links each shared library by full path, gets its own directory as a run-time search path and its dynamic symbols exported, and the libraries' run-time files are deployed next to it ([shared-libraries.md §3c](shared-libraries.md)). Refused for `ps4`/`ps5`/`switch`/`android*` targets, with `--embed-source` and with `--emit-vcxproj`; a shared library's `--lib-name` must be an identifier; `--emit shared --linkage static` is a usage error, except for `android*` targets, whose shared library is self-contained and links the static bundles ([shared-libraries.md §3f](shared-libraries.md)). Default: `static`. |
| `--no-deploy` | — | With `--linkage shared`: do not copy the linked shared libraries' run-time and debug files next to the output ([shared-libraries.md §3c](shared-libraries.md)). |
| `--target` | `<triple>` | Free-form platform label. In every build kind it names the `lib/<triple>/` slot: with `--emit library`, the triple recorded in the bundle's `lib/` tree and manifest; otherwise the slot of each bundle to link. The compiler and flags for that platform come from the recipe — `--cxx`/`--ar`/`--ccflags`/`--ldflags` on the command line, or a variant of the project file ([project-config.md](project-config.md), [README](../../README.md#building-for-other-targets-consoles-arm64-android-)). A static library build loads the bundles it depends on interface-only, so it needs no slot of them for the target; a shared one links them. Default: the host triple. See [library-bundles.md §5.1](library-bundles.md#51-producing-a-bundle). |
| `--embed-source` | — | (`--emit library` only) Additionally copy every bundled module's emitted `.cpp` into the bundle's `src/` tree and mark it `embeds_source: true`, so a consumer targeting a platform this bundle has no precompiled slot for falls back to compiling that source instead of failing outright. Incompatible with `--extra-source` and `--link-input` (usage error). See [library-bundles.md §5.5](library-bundles.md#55-embedded-source-for-unreachable-targets). |
| `--bundle-merge` | — | A distinct mode: merges the platform/backend slots of the bundles named as positional inputs (same name/version/flavor/compat/distribution/dependencies) into `<parent>/<name>-<version>+<flavor>.natpylib`, with `-o <parent>`, instead of running the compiler pipeline; bundles of different flavors are refused. Not available in project mode (a library variant runs it itself). See [library-bundles.md §5.4a](library-bundles.md#54a-natpy---bundle-merge). |

Unless `--no-stdlib` is given, `natpy` implicitly registers the stdlib
`.natpylib` bundle as the lowest-priority library root — after every explicit
`-I`, `--lib` bundle and searched bundle — so a project module or another
bundle can shadow a stdlib module name on purpose. The bundle's flavor is
derived from `-O`/`-flto`/`-fsanitize=` (or `--stdlib-flavor`). It is taken
from a `natpy_stdlib` bundle among the searched directories, else from
`<prefix>/lib/natpy/bundles/<target>/` when natpy is installed in a virtual
environment, else from a fixed directory next to the executable; a missing
flavor is a hard error listing the available ones, except for interface-only
runs — `--check`, `-c` and `--emit library`, which link none of their
dependencies — that use the exact flavor if present, else any available one. A
searched or virtual-environment stdlib whose version differs from the
compiler's is an error. See
[05-stdlib/module-resolution.md](../05-stdlib/module-resolution.md).

### Native sources and C/C++ build inputs

Flags for code written in C, C++, Objective-C and Objective-C++ that is built
with a NatPy program. Native sources and libraries are specified in
[project-config.md §7](project-config.md#7-native-sources).

| Option | Argument | Meaning |
|---|---|---|
| `-D`, `--define` | `NAME[=V]` | Define a macro for the emitted C++, the extra sources and the PCH. Repeatable; the glued `-DNAME[=V]` is also accepted. A later definition of the same name replaces the value and keeps the first position. Spelled `-D` for every toolchain (`cl` accepts it). |
| `--include-dir` | `<dir>` | Add a C/C++ include directory after natpy's own (repeatable; `-I` stays the NatPy source root). A header in it at the same relative path as one natpy generates for a module of the build (`render/engine_shaders.h` for `render/engine_shaders.py`) is an error: the generated one comes first and would shadow it. |
| `--extra-source` | `<file>` | Compile this file with the build's toolchain and link it (a binary) or archive it (a library). The language comes from the extension, compared without regard to case: `.cpp` `.cc` `.cxx` `.c++` C++, `.c` C, `.m` Objective-C, `.mm` Objective-C++; any other extension is a usage error, and so is a file that does not exist (unless the run stops before the backend: `--check`, `-c`). `.m`/`.mm` need a Clang or GCC toolchain: a build that would use `cl.exe` (`--windows-toolchain msvc`, or `--cxx cl`) refuses them with exit 2. No extra source uses the PCH. |
| `--link-input` | `<file>` | A prebuilt binary for the link. In a binary: passed to the link. In a library: a `.a`/`.lib` is copied into the slot and listed in the manifest's `link`, a `.o`/`.obj` is added to the bundle's archive, a shared library (`.so`, `.dylib`, `.dll`, `.tbd`) is a usage error that points at `--export-ldflag`, and so is any other kind of file or two archives of one file name. |
| `--runtime-file` | `<file>` | A file the output loads at run time without natpy linking it in: a third-party `.dll` whose import library is a `--link-input`, or a `.so`/`.dylib`. A program or a shared library (`--emit shared`) gets it deployed beside itself like the NatPy libraries' own run-time files (content-compared, recorded for `--clean`, skipped by `--no-deploy`; [shared-libraries.md §3c](shared-libraries.md)); `--emit library --linkage shared` ships it in the slot's `runtime`, so every consumer deploys it. A static library refuses it, and so do two of one file name (repeatable). |
| `--lib-bundle-id` | `<id>` | The bundle identifier in the `Info.plist` of an iOS, tvOS, watchOS or visionOS shared library's framework ([shared-libraries.md §3e](shared-libraries.md)). Default: `org.natpy.<lib-name>` with underscores turned into hyphens. Letters, digits, `-` and `.` only; anything else is a usage error. |
| `--native-archive` | `<file>` | The original spelling of `--link-input`, kept as an alias (repeatable): the file is handled exactly like a link input. The SCons stdlib build ships its vendored miniz archive this way. |
| `--export-ldflags`, `--export-ldflag` | `<flags>` / `<flag>` | (`--emit library`) Linker flags stored unexpanded as the slot's `ldflags` in the manifest and added to the **consumer's** link after the bundle's archives; `${NAME}`, `${NAME:-default}` and `$$` expand from the consumer's environment (an undefined variable or a malformed `${` is a usage error naming the bundle; the rules are in [project-config.md §7](project-config.md#7-native-sources)). A shared library (`--linkage shared`) also applies them to its own link, expanded from its own build's environment: that link is where its code is linked ([shared-libraries.md §3e](shared-libraries.md)). |
| `--export-ccflags`, `--export-ccflag` | `<flags>` / `<flag>` | (`--emit library`) Compiler flags stored unexpanded as the slot's `ccflags`; every **consumer** applies them to its compiles of C++ and extra sources (C, Objective-C too), its precompiled header and the link command, after the exports of the bundles it builds on and before its own `--ccflags`. `${NAME}`, `${NAME:-default}` and `$$` expand from the consumer's environment (an undefined variable is a usage error naming the bundle). `-fsanitize` is rejected as for `--ccflags`. See [project-config.md §7](project-config.md#7-native-sources). |
| `--export-define` | `NAME[=VALUE]` | (`--emit library`) A macro every consumer defines for those compiles, stored as the slot's `defines` (repeatable; a later definition of `NAME` replaces the earlier one in place, exactly as `-D`). A dependent library's definition replaces its dependency's, and the consumer's own `-D` wins over all. |
| `--export-include-dir` | `<dir>` | (`--emit library`) An include directory every consumer adds, stored unexpanded as the slot's `include_dirs`: after every bundle's `include/` directory, before the consumer's `--include-dir`. Write it `${NAME}/include`: a relative directory with no variable is a usage error (it would be resolved against the consumer's working directory). |
| `--strict-exports` | — | (`--emit library`) An exported setting that spells an absolute path of this machine (`-I/opt/sdk/include`, `C:\sdk`) is an error instead of a warning. |
| `--cc` | `<path>` | C compiler for `.c` and `.m` extra sources. Default: the `--cxx` driver with `-x c` / `-x objective-c`. |
| `--ccflags`, `--ccflag` | `<flags>` / `<flag>` | Flags for every C, C++, Objective-C and Objective-C++ compile, the PCH and the link (`--target=…`, a sysroot, `-arch`). `-fsanitize` is rejected here as for `--cxxflags`. |
| `--cflags`, `--cflag` | `<flags>` / `<flag>` | Flags for C and Objective-C (`.m`) compiles. |
| `--objcflags`, `--objcflag` | `<flags>` / `<flag>` | Flags for Objective-C and Objective-C++ (`.m`, `.mm`) compiles only (for example `-fobjc-arc`). |

The Objective-C runtime and frameworks are not added implicitly: pass them in
`--ldflag` (applications) or `--export-ldflag` (libraries), for example
`-framework`, `Foundation`, plus `-ObjC` for a library bundle that defines
categories.

### File groups

Settings for the files a glob selects (docs: [project-config.md §4.8](project-config.md#48-file-groups)). A group is
opened by `--file-group` and filled by the `--group-*` options that follow it; each applies to the group opened last,
and using one with no group opened is a usage error.

| Option | Argument | Meaning |
|---|---|---|
| `--file-group` | `<glob>` | Open a group of the source files `<glob>` selects: an emitted module's `.py` file or an extra native source. `*` and `?` match inside one path segment, `**` a whole segment for any number of directories; a relative glob is relative to the working directory. A glob that selects no source file of the build is a `config` error (exit 2). Repeatable. |
| `--group-glob` | `<glob>` | Another glob of the group. |
| `--group-optimize` | `0\|1\|2\|3\|s\|z` | The group's `-O`. |
| `--group-lto`, `--group-no-lto` | — | The group's link-time optimization. `--group-lto` needs `-flto` on the build (exit 2 otherwise). |
| `--group-flags`, `--group-flag` | `<flags>` / `<flag>` | Flags added to every compile of the group after the build's own (same splitting rules as `--cxxflags`; `-fsanitize` is rejected). |
| `--group-replace-flags` | — | The build's `--ccflags`, `--cxxflags`, `--cflags` and `--objcflags` do not apply to the group's files. The `-D` defines, the memory model's flags and the sanitizer flag always do. |

Groups apply in order, so a later group wins per setting for a file several select. A file in a group is compiled
without the precompiled header. The groups are not part of the flavor id.

### Parser backend (stage S1)

| Option | Argument | Meaning |
|---|---|---|
| `--ast-bridge` | `native\|python` | Which parser bridge drives stage S1. `native` (the default; glued `--ast-bridge=native` also accepted) parses in-process by linking the curated CPython 3.14.6 parser/AST subset (`natpy_cpython_ast`); `python` shells out to a host `python3`'s (`python`'s on Windows) `ast` module via `tools/natpy_ast_dump.py`, found next to the install or at `tools/` relative to the working directory. See [architecture.md](../00-overview/architecture.md). |

### Backend (external C++ compilation, stage S7)

| Option | Argument | Meaning |
|---|---|---|
| `--cxx` | `<path>` | C++ compiler to invoke. A basename of `cl`/`cl.exe` selects the MSVC argv shape; any other compiler is probed with `--version` and treated as Clang/GCC. Default: autodetected — Apple Clang on macOS, `clang++` on Linux, the LLVM-mingw `clang++` on Windows (see [project-layout.md](project-layout.md) §4). |
| `--ar` | `<path>` | Archiver used to produce a static archive, a `.natpylib` bundle's (`--emit library`) or `--emit static`'s own. Default: autodetected via `PATH` (`ar` on POSIX/macOS, `llvm-ar`/`lib.exe` on Windows depending on `--windows-toolchain`); with `--windows-toolchain clang-cl`, the `llvm-ar.exe` next to the compiler, so both come from one LLVM. Needed whenever the archiver isn't a bare name on `PATH` (e.g. a cross toolchain's `<triple>-llvm-ar`). |
| `--windows-toolchain` | `mingw\|msvc\|clang-cl` | Windows-only (ignored elsewhere): which toolchain family to autodetect for the backend stage. Default: `mingw` (LLVM-mingw `clang++`/`llvm-ar`). `clang-cl` is LLVM for the MSVC ABI: Visual Studio's own Clang driven through its GNU-style driver (`clang++ --target=x86_64-pc-windows-msvc -fms-runtime-lib=dll`, linking with `-fuse-ld=lld`, archiving with the sibling `llvm-ar`), so it shares the LLVM-mingw argv (Clang's `-include-pch` PCH, `-MD -MF` depfiles, ThinLTO, `-fsanitize=`, ccache) while its objects use the MSVC STL and the `/MD` CRT and its files MSVC's names (`.lib`, `.dll` + `.lib` + `.pdb`); bundles go under `windows-x86_64-clangcl`. It needs no Developer Command Prompt: the compiler is `%VCINSTALLDIR%Tools\Llvm\x64\bin\clang++.exe` when a Visual Studio environment is active, else that of the newest Visual Studio whose vswhere entry has the `Microsoft.VisualStudio.Component.VC.Llvm.Clang` component ("C++ Clang Compiler for Windows"), never a `clang++` from `PATH` (usually LLVM-mingw's); its driver finds the MSVC libraries and the Windows SDK itself, and honors `INCLUDE`/`LIB` when they are set. An explicit `--cxx` naming a Clang is used as given; one naming `clang-cl.exe` (the `cl`-syntax driver) is a usage error (exit 2) suggesting the `clang++.exe` beside it. Sanitizers: `address` and `undefined`, as with LLVM-mingw; `thread` is refused (no ThreadSanitizer exists for the MSVC target). `msvc` selects native `cl.exe`/`link.exe`/`lib.exe` — a different argv shape (`/std:`, `/O`, `/Fo`/`/Fe`, a two-sided `/Yc`+`/Yu` PCH model, bundles under the `windows-x86_64-msvc` triple rather than `windows-x86_64-gnu`) — and requires `INCLUDE`/`LIB`/`LIBPATH` already set in the environment (a "Developer Command Prompt"; in project mode the `vcvars` and `env-script` keys set it for the child builds, [project-config.md §5.4](project-config.md#54-the-build-environment)). No effect on an explicit `--cxx`, which is classified by its own basename. See [project-layout.md](project-layout.md) §4. |
| `--cxxflags`, `--cxxflag` | `<flags>` / `<flag>` | Extra flags forwarded verbatim to the C++ compiler (repeatable). `--cxxflags` splits each value on whitespace; `--cxxflag` passes exactly one argument, never split. `-fsanitize` is rejected here — use `-fsanitize=`. |
| `--ldflags`, `--ldflag` | `<flags>` / `<flag>` | Extra linker flags forwarded verbatim (same splitting rules). They follow the bundles' archives and export flags on the link line. |
| `--rebuild-pch` | — | Force regeneration of the precompiled header. A content fingerprint recorded beside the PCH (the wrapper with its flag fingerprint, the compiler and every runtime and SGCL header) is compared on each run, so it is regenerated automatically when a header's content, the compiler, or `-O`/`-g`/`-flto`/`--no-gc`/`-D`/`--include-dir`/`--ccflags`/`--cxxflags`/`--windows-toolchain` change; timestamps are never consulted. |
| `--no-pch` | — | Skip the precompiled header; every translation unit compiles standalone. |
| `--no-section-gc` | — | Do not compile with per-function sections or link with dead-section removal (see `-O`). For a compiler driver whose linker is not the one the host implies, such as a cross SDK's Clang driven from a Mac. |
| `-O` | `0\|1\|2\|3\|s\|z` | Optimization level, forwarded to the backend. Default: `0`. The glued form (`-O3`, `-Os`, `-Oz`, …) is accepted alongside the spaced form. `s` and `z` optimize for size: `-Os`/`-Oz` for Clang and GCC, `/O1 /Os` for `cl.exe`. The level is part of the flavor id (`o0`…`oz`) that selects the stdlib bundle ([library-bundles.md §4a](library-bundles.md#4a-flavors)). From `1` up (`s` and `z` included), an LLVM-mingw or Apple Clang build also compiles every object with `-ffunction-sections -fdata-sections` and links with `-Wl,--gc-sections -Wl,--icf=all` (lld) or `-Wl,-dead_strip` (Apple ld, which folds identical code by default and has no `-icf`; `-Wl,-no_deduplicate` is added when folding is withheld), so the code nothing references leaves the binary; identical-code folding is left out of a link that carries a sanitizer, and `--no-section-gc` turns the whole feature off. `cl.exe` gets `/Gy /Gw` on every object and `/OPT:REF /OPT:ICF` on the link, placed before `--ldflags` so `/OPT:NOREF` there still wins; `/OPT:ICF` is left out of a `-g` link (a `/DEBUG` link would default both off, and folded functions make stepping misleading) nor of one with a sanitizer. GCC gets none of it (GNU ld has no `--icf`). The precompiled header is built with the same `-O` flags (and on MSVC `/Gy /Gw`) as the objects that use it (one flag list serves both on MSVC; Clang and GCC reject a PCH built with another `-O` and check no section option): `cl.exe` compares a `/Yu` compile's optimization with the `/Yc` one's and, on a mismatch, warns C4653 and compiles the unit *unoptimized*, so every `/Yu` compile also promotes C4653 (and, best effort, C4605) to errors (`/we4653 /we4605`); a Visual Studio project from `--emit-vcxproj` passes neither. |
| `-g`, `-g0` | — | `-g` emits debug info (forwarded to the backend); `-g0` clears it again, so a command line can override a recipe that sets it. Not part of the flavor id. |
| `-fsanitize=` | `address\|undefined\|thread[,...]` | Enable the listed sanitizers: forwarded to the backend and folded into the flavor id (`asan`/`ubsan`/`tsan`); a consumer's sanitizer set must equal a bundle's. With `--windows-toolchain msvc` only `address` is accepted and it is passed to `cl.exe` as `/fsanitize=address` (the Visual Studio AddressSanitizer component must be installed; the ASan runtime DLL must be on `PATH` at run time). With `--windows-toolchain clang-cl` `thread` is refused; the runtimes are the ones under the compiler's `lib/clang/<major>/lib/windows`, whose DLLs must be on `PATH` at run time. Visual Studio's `undefined` runtime alone does not link (its `clang_rt.ubsan_standalone` needs symbols only the ASan runtime defines): use `undefined` together with `address`, or add `-fsanitize-trap=undefined` to `--cxxflags`. |
| `-f[no-]refcount-opt` | — | The ownership/borrow analysis (S5.5, [refcount-elision.md](refcount-elision.md)): `std::move` at a value's last use, non-owning `T*` parameters where a callee only reads its argument, and bare `T*` aliases for locals that only borrow a longer-lived value. **On by default** at every `-O` level (semantics-preserving). `-fno-refcount-opt` emits literal handle traffic — useful for diffing generated code or stepping in a debugger. Changes emitted `.cpp`/`.h`. |
| `-f[no-]forward-decl-imports` | — | A generated header forward-declares an imported class it only holds references to (a `Ref<>`/`NullableRef<>` field, parameter, result or module variable) instead of including the whole header of the module declaring it, and a class with such a field gets its constructor and destructor out of line ([modules.md §1](../03-semantics/modules.md), [classes-inheritance.md §4a](../01-type-system/classes-inheritance.md)); the module's `.cpp` includes what its code needs. **On by default**: a private edit to one header no longer recompiles every transitive includer. `-fno-forward-decl-imports` includes every import in every header, as before. Changes emitted `.cpp`/`.h`; part of the incremental config key; `forward-decl-imports = false` in a `pyproject.toml` build settings table. |
| `-f[no-]store-effect-pins` | — | The S5.8 store-effects pins ([store-effects.md](store-effects.md)): `NatPy::rt::natpy_copy(...)` on a field / module-variable read, receiver, borrowed argument or stored `Callable` that a later call in the same expression may replace. **On by default.** `-fno-store-effect-pins` drops the copies (about 1-2% of the run time of an object-heavy frame loop) and is **unsafe**: a program that relies on one gets the use-after-free of [store-effects.md](store-effects.md) §1 back. Only for code known not to need them. The value-first order of `x[k] = v` stays. Changes emitted `.cpp`; no `.ntpi`. |
| `-f[no-]native-numbers` | — | The modules this build emits compute `/`, `//`, `%`, `**`, `pow`, `divmod` and the stdlib `math` functions on their Python `float`s and `int`s as on `cython.double` / `cython.longlong` ([primitives.md §5](../01-type-system/primitives.md)): IEEE results (`inf`, `nan`) instead of `ZeroDivisionError`, `ValueError` and `OverflowError` on floats, a wrapping integer `**`. **Off by default**; a deviation from Python. Types, interfaces (`.ntpi`), the ABI and the flavor id are unchanged, so a bundle built with it links into a program built without it and the reverse. Changes emitted `.cpp`/`.h`; part of the incremental config key; project key `native-numbers`. |
| `-f[no-]noexcept-inference` | — | Noexcept inference (S5.7, [noexcept-inference.md](noexcept-inference.md)): C++ `noexcept` on every non-overridable function proven unable to raise. **On by default** (semantics-preserving: a proven function cannot raise). `-fno-noexcept-inference` keeps only `@__noexcept__` and the getter contract (classes-inheritance.md §7), which is language semantics and stays on. Changes emitted `.cpp`/`.h`. |
| `-f[no-]rtti` | — | C++ RTTI for the extra C++ and Objective-C++ sources; **off** unless `-frtti`. NatPy never uses it: every NatPy TU (emitted modules, the PCH, the bootstrap) compiles without it (`-fno-rtti`, `/GR-` on MSVC) whatever this flag says, and the runtime classifies C++ library exceptions through the C++ ABI ([runtime-type-info.md §8](../01-type-system/runtime-type-info.md)). `-frtti` is for native code that uses `typeid`/`dynamic_cast` on its own types, or that catches C++ library exceptions by class where libc++ compares typeinfo by address (Apple, Android): without RTTI there such a `catch` misses what the C++ library throws. A source with RTTI cannot instantiate a polymorphic NatPy class template, whose bases have no typeinfo. Part of the incremental build's config key; the project key is `rtti`. |
| `-flto`, `-fno-lto` | — | `-flto` enables link-time optimization. Forwarded as `-flto=thin` to Clang and `-flto` to GCC. Adds `-lto` to the flavor id, so the stdlib's `…-lto` bundle is selected; a bundle built with LTO requires it (library-bundles.md §4a.3). `-fno-lto` clears it. |
| `--lto-cache`, `--no-lto-cache` | `<dir>` | Directory for the ThinLTO / incremental-LTO cache used at link time (glued `--lto-cache=<dir>` also accepted). Clang: `-Wl,-cache_path_lto,<dir>` on macOS ld64, on ELF `-Wl,--thinlto-cache-dir=<dir>` when the link runs ld.lld and `-Wl,-plugin-opt,cache-dir=<dir>` (the LLVMgold plugin's) when it runs GNU ld or gold, natpy asking Clang (`-###`) which one it runs, `/lldltocache:<dir>` on Windows lld-link; GCC: `-flto-incremental=<dir>`. Default: `<cache-dir>/lto`. Only meaningful with `-flto`. The flag is spelled for the machine running natpy, so a cross target's linker may not understand it: `--no-lto-cache` omits it. |
| `--no-gc` | — | Select the intrusive-refcounting memory-model backend instead of the default SGCL-backed garbage collector. Adds `-DNATPY_RT_NO_GC` to the backend compile and skips the `-pthread` link SGCL's collector thread otherwise needs on Linux. Generated `.h`/`.cpp` are byte-identical either way. See [memory-model.md](../01-type-system/memory-model.md). |
| `--no-line-directives` | — | Disable `#line <n> "<file>.py"` directive emission in generated `.cpp`/`.h` (S6). Emitted by **default** so a debugger (`lldb`/`gdb`) and any `__FILE__`/`__LINE__` diagnostic step through and attribute to the Python source. A directive is written only where the compiler's own line count would be wrong, and names its file only when that changes. Pass this flag to debug the generated C++ itself. |

### Build execution and cache

| Option | Argument | Meaning |
|---|---|---|
| `-j`, `--jobs` | `<N>` | Worker-pool size for the internal task queue. Default (or `0`/`-1`): `NATPY_JOBS` when set, else hardware concurrency. `-j 1` forces serial execution. Only the spaced form is accepted (`-j4` is an unknown option). |
| `--compile-cache` | `<dir>` | A compile cache shared by builds ([pipeline.md §7b](pipeline.md#7b-the-compile-cache---compile-cache)): every object compiled is stored there with the content of each file its compile read, and a later compile with the same command (in portable form), compiler and source reuses it when those files still have that content, in any out-dir, checkout or machine, and with another version of natpy or of a library bundle. With Clang the PCH is shared through it too. Default: `NATPY_COMPILE_CACHE`, else none. Not part of the incremental build's options. While it is on, ccache is not used. |
| `--unity-build` | `<n>` | Compile the emitted modules about `<n>` to a translation unit ([pipeline.md §7c](pipeline.md#7c-unity-builds---unity-build)); `0` or `1` (the default) keeps one per module. Ignored with file groups and `--emit-vcxproj`. |
| `--cache-dir` | `<dir>` | Where `natpy` keeps its cache. Default: `.natpy-cache`. It holds the ThinLTO cache (`<cache-dir>/lto`). The build state an incremental build reuses work from lives in the out-dir instead (`<out-dir>/natpy-state/`, [pipeline.md §7](pipeline.md)). |
| `--clean` | — | Deletes every file and directory the last recorded build of this out-dir wrote (emitted `.h`/`.cpp`, objects, depfiles, the PCH and its fingerprint, the bootstrap TU, the linked output or library bundle) and the build state, then builds from scratch. Nothing natpy did not write is touched, so other files in the out-dir survive. |
| `--no-incremental` | — | Builds from scratch: reuses no recorded object or link, and records no build state. Without it, a build reuses the front end (S4–S6) of every module whose source and reachable interfaces are unchanged, and every object, link and library bundle whose inputs' content is unchanged, since the last successful build of the same out-dir under the same options (other than `-o`, `-v`, `-j`, `--error-format`, `--check`), natpy executable and compiler-relevant environment variables; decisions compare content, never file times ([pipeline.md §7](pipeline.md)). |

### Project mode

| Option | Argument | Meaning |
|---|---|---|
| `--project` | `<pyproject.toml\|dir>` | Run in project mode on this file, or on the `pyproject.toml` in this directory, instead of discovering one upward from the current directory. |
| `--variant` | `<name>` | Build this `[tool.natpy.variants.<name>]` recipe. Default: the project's `default-variant`, else its only variant; several variants and neither is a usage error. |
| `--list-variants` | — | Print the project's variants as JSON on stdout and exit 0. Nothing is interpolated, so it works without the console SDKs a variant names ([project-config.md §8](project-config.md#8-listing-variants)). It does read the recipe files of other distributions a variant's `recipe` names, from the virtual environment, so it exits 1 when one is not installed ([project-config.md §9](project-config.md#9-virtual-environment-discovery-and-dependency-checks)). |
| `--list-docs` | — | A distinct mode: lists the docs and assets of NatPy itself and of every installed NatPy library, umbrella and payloads ([wheel-distribution.md §7.1](wheel-distribution.md#71-a-librarys-docs-and-assets)), one line per distribution and payload with its directory and file counts, then one indented line per file, on stdout. The environment is found as for a build ([project-config.md §9](project-config.md#9-virtual-environment-discovery-and-dependency-checks)): `--venv`, the `venv` key of the project selected by `--project` or found above the working directory, `UV_PROJECT_ENVIRONMENT`, `.venv`, `VIRTUAL_ENV`, the one natpy is installed in; NatPy's own docs also come from natpy's install prefix. Exit 0, or 2 when neither an environment nor NatPy's own docs exist, or for a mix with a build (an input, `--variant`, `--list-variants`, `--check-lock`, `--bundle-merge`, `--check`, `--clean`, `-c`/`--emit`). |
| `--list-docs-json` | — | `--list-docs` as one JSON object: `{"schema_version":1,"venv":<path or null>,"distributions":[{"dist","version" (null without a marker),"docs_dir","docs":[...],"assets_dir","assets":[...],"payloads":[{"dist","target","flavor","docs_dir","docs","assets_dir","assets"}]}]}`, NatPy (`"dist":"natpy"`) first, then by name; a directory that is absent is `null`, file lists are sorted relative paths. |
| `--host-flags` | — | A distinct mode: prints what a C++ host of the bundles the other options select (`--lib`, `--lib-search`, `--venv`, the stdlib) needs, for the build `--target`, `--no-gc`, `--linkage`, `--windows-toolchain`, `-D`, `--ccflags`, `--cxxflags`, `--include-dir` and `--ldflags` describe, and builds nothing ([shared-libraries.md §3d](shared-libraries.md)): three lines on stdout, `compile: ...` (the language flags, defines and include directories), `link: ...` (the libraries and link flags; MSVC's go after `/link`) and `runtime: ...` (with `--linkage shared`, the files to place beside the host), each argument quoted for the host's shell when it would split or expand it (POSIX single quotes; on Windows the C runtime's double quotes). Diagnostics go to stderr. Exit 0, 1 when a bundle cannot be found, loaded or linked (one without a compiled slot for the target included), 2 for a mix with a build (an input, `--emit`/`-c`, `--check`, `--clean`, `--bundle-merge`, `--check-lock`, project mode, `--list-docs`) or with `--host-flags-json`. |
| `--host-flags-json` | — | `--host-flags` as one JSON object on stdout: `{"compile": [...], "link": [...], "runtime": [...]}`, each an array of arguments. |
| `--emit wheel`, `--emit umbrella-wheel` | — | Build the selected library variant (with a `wheel-group`, every variant of its group) and write its payload wheel, or write the metadata-only umbrella wheel, into the directory given by `-o` (default the project's `wheel-dir`). See [wheel-distribution.md](wheel-distribution.md). |

In project mode every other option overrides the recipe as the last layer (so
`natpy --variant ps5-release -O 0 -g` builds that recipe unoptimized, and
`-fno-lto`, `-g0` and `--no-lto-cache` switch off what it enables). Positional
inputs and `--bundle-merge` are usage errors; `--check` and `-c`
run one child build and write no wheel. Rules and merge order:
[project-config.md §5.2](project-config.md#52-layers-and-merge-rules).

### Diagnostics and information

| Option | Argument | Meaning |
|---|---|---|
| `--error-format` | `human\|json\|msvc` | Diagnostic format. `human` (default) prints `file:line:col: severity: message [stage]` lines to stderr; `json` prints one JSON object per diagnostic to stdout — see §4a; `msvc` prints MSBuild's canonical `file(line,col): error NP000<n>: message [stage]` (absolute file; `<n>` numbers the stage from parse = 1) to stderr, for the regeneration step of a Visual Studio project ([visual-studio.md §6](visual-studio.md#6-regeneration)). |
| `--color` | `auto\|off\|on` | Color and emoji in the human output on stderr: diagnostics (bold `file:line:col:`, then an icon and the colored severity, the stage dimmed), the `-v` log (an icon per stage: 📄 discovery/parse, 🔗 import graph, 🔍 interfaces and checking, 🧹 refcount elision, ✍️ emission, 🔨 compile, 📦 link/archive/bundle, ⏭️ up to date, ❌ failed, ✅ complete), the `[timer]` line and the `natpy:` status lines. Only the decoration changes: the text is the same, and `file:line:col:` stays first. `auto` (default) styles when stderr is a terminal, unless `NO_COLOR` is set non-empty or `TERM=dumb`, and also styles a pipe when `CLICOLOR_FORCE` or `FORCE_COLOR` is set to anything but empty or `0` (§5); `on`/`off` override the environment, and a usage error already honors a `--color` given before it. With `--error-format json\|msvc` the whole run is plain, stderr included; what natpy prints on stdout (`--list-variants`, `--list-docs`, `--help`, `--version`, JSON) never is styled. Project mode passes an explicit `--color` to its child builds on their command line, not in the replayable `natpy.rsp`, and a Visual Studio project's regeneration command never carries it. On a Windows console natpy turns on VT processing for the run when styling (a console without VT support stays plain under `auto`) and restores it on exit; the UTF-8 output code page is set and restored whatever the style (project-layout.md §4). `--color` changes no build artifact, so an incremental build reuses its state across it. |
| `-v`, `--verbose` | — | Verbose logging to stderr: each stage, each discovered module, which classes can form reference cycles ([class-cycles.md](class-cycles.md)), and every external command (`[natpy] running: ...`, including the `<compiler> --version` probe and the PCH/compile/link commands) so a build can be replayed by hand; human diagnostics also show the surrounding source lines; a `[timer]` line reports parse/compile/link milliseconds. In project mode it also prints each child `natpy` command line and the environment variables it overrides, and passes `-v` on to the child. Not repeatable (`-vv` is an unknown option). |
| `--version` | — | Print the compiler version and the AST bridge in use, then exit. |
| `-h`, `--help` | — | Print usage and exit. |

## 3. How flags select pipeline stages

The mode flags pick the last pipeline stage that runs (stages defined in
[pipeline.md §2](pipeline.md)):

```
  --check       ──► stop after S5 (type check),     emit nothing
  -c / --emit cpp ─► stop after S6 (emit .h/.cpp),  do not build
  --emit-vcxproj ──► run S7's planning, write a Visual Studio project instead of building
  (default)     ──► run S7 (invoke the C++ compiler) → final artifact
```

`-j`, `--cache-dir`, and `--error-format` govern *how* the task queue
(pipeline §6) runs regardless of the stop stage. In project mode the same flags
select the stage of each child build; the project-level steps (merging a
library's backends, packing wheels) run after the children succeed.

## 4. Exit codes

| Code | Meaning |
|---|---|
| `0` | Success (build completed, or `--check` type-checked cleanly). |
| `1` | Compilation error — a NatPy diagnostic was emitted (parse, resolve, or type error; unknown module; rejected import cycle), the stdlib bundle for the requested flavor was not found, or a library bundle could not be resolved (a stale install with two versions of one library, a missing flavor or dependency, a dependency cycle, a stdlib that is not this compiler's version). In project mode also a NatPy library that is not installed for the variant's target, and a recipe another distribution published that cannot be read from the virtual environment — not installed, no recipes, a damaged file, `natpy-stdlib`'s recipes written by another natpy ([project-config.md §9](project-config.md#9-virtual-environment-discovery-and-dependency-checks), [§12.3](project-config.md#123-using-a-recipe-another-distribution-published)). |
| `2` | Usage error — bad flags, missing required option (`--main` with several modules, `--lib-name` with `--emit library`), no `__main__`; an incompatible combination (positional inputs in project mode, an `.m` source with MSVC, a shared library as a library link input, `--embed-source` with native sources); an extra source or link input that does not exist, or two library link inputs of one file name; an undefined variable or a malformed `${` in a bundle's export flags; an invalid `pyproject.toml` (a `config`-stage diagnostic, [project-config.md §10](project-config.md#10-errors)); `--check-lock` with no readable lock or mixed with a build; an undefined variable in a bundle's exported compile settings; an exported relative include directory, or an absolute one under `--strict-exports`; or a version that cannot be had or fails the release gate: `--lib-version git` without `git` or outside a work tree, `--require-tag` against a version that is not that release (classic mode reports it as a plain `natpy: …` line, project mode as a `config` diagnostic). |
| `3` | Backend error — the external C++ compiler or linker (S7) failed on emitted code. Per [AGENTS.md](../../AGENTS.md) this is always a NatPy bug, never a user error. |
| `4` | Internal compiler error (a NatPy assertion failed). |

In project mode a failing child build stops the run, and `natpy` exits with the
child's own exit code (so a type error is `1` and a backend failure `3`, as in a
classic run).

A usage error reaches the user in one of two shapes. The option parser rejects an
unknown option or a missing argument with a plain `natpy: …` line on stderr. The
driver finds the others after parsing — a missing `--lib-name`, an
`--extra-source` or `--link-input` that cannot be used, `--embed-source` with
native inputs, `--stdlib-flavor` with `--no-stdlib` — and reports them as
ordinary diagnostics of the stage `internal` (`error: … [internal]`, one JSON
object with `"stage":"internal"`), still with exit 2.

The exit code of a **compiled program** is whatever its `__main__()` returns.

## 4a. Diagnostic JSON schema (`--error-format json`)

Each diagnostic is one JSON object per line on stdout (newline-delimited, so a
consumer can start processing before the build finishes), in UTF-8:

```json
{"schema_version":1,"severity":"error","stage":"resolve","message":"parameter 'x' has no type annotation; ...","file":"bad.py","line":1,"col":6,"end_line":1,"end_col":7}
```

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | integer | `1`. A breaking change bumps it; additive fields do not. |
| `severity` | `"error"\|"warning"\|"note"` | |
| `stage` | string | Which pipeline stage raised it: `parse`, `outline`, `graph`, `resolve`, `check`, `codegen`, `backend`, `internal`, or `config` (a problem in `pyproject.toml`, whose `file`, `line` and `col` point into that file). |
| `message` | string | Human-readable text; not stable across compiler versions. |
| `file` | string | Path relative to the matching source root, or the absolute path of a file under no source root. Omitted for diagnostics with no location. |
| `line`, `col` | integer | Start of the primary span, when known (an error about a whole file, such as an unknown source encoding, has neither). |
| `end_line`, `end_col` | integer | End of the primary span, when the diagnostic has a range. |

After the diagnostics of a classic run, JSON mode always prints one timing
record: `{"type":"timing","parse_ms":…,"compile_ms":…,"link_ms":…}`. Consumers
should skip objects that have a `"type"` key and no `"severity"`.

In project mode each child build prints its own diagnostics and timing record
(a variant with two backends prints two); `natpy` itself prints no timing
record. It adds one `{"type":"artifact","kind":"bundle|wheel|binary|project","path":"…"}`
object on stdout for every file it writes (a bundle, a wheel, a binary, a Visual Studio project); in
human mode the same files are reported on stderr as `natpy: wrote <path>`. Its
own diagnostics — warnings, an installation problem, the `note` that gives the
replay command of a failed child — follow the children's lines. The
`--list-variants` document is a single JSON object on stdout, and its warnings go
to stderr even with `--error-format json`
([project-config.md §8](project-config.md#8-listing-variants)).

## 5. Environment variables

| Variable | Effect |
|---|---|
| `NATPY_PREFIX`, `NATPY_INSTALL_PREFIX` | Directory holding `include/natpy_rt/` and the stdlib bundles, tried before the paths relative to the executable. |
| `NATPY_CACHE_DIR` | Overrides the per-user cache root where a packaged install unpacks its runtime on first use ([packaging.md](packaging.md)); never used for an install inside a virtual environment. |
| `INCLUDE`, `LIB`, `LIBPATH` | Required by `--windows-toolchain msvc` (set by a Developer Command Prompt, or by the `vcvars` / `env-script` keys in project mode). Optional with `--windows-toolchain clang-cl`, whose driver locates Visual Studio and the Windows SDK itself and uses `INCLUDE`/`LIB` instead when they are set. |
| `VCINSTALLDIR` | With `--windows-toolchain clang-cl`, the Visual Studio whose `Tools\Llvm\x64\bin\clang++.exe` is used before asking vswhere. |
| `SOURCE_DATE_EPOCH` | The timestamp, in seconds since the Unix epoch (a non-negative integer; anything else is ignored), stored in every entry of the wheels project mode writes (default `1980-01-01`), so identical inputs give identical wheels ([wheel-distribution.md §5](wheel-distribution.md#5-wheel-contents-and-determinism)). |
| `NATPY_JOBS` | The worker-pool size when no `-j` is given (a positive number; anything else is ignored): how a harness that runs several builds at once gives each its share of the CPUs. |
| `NATPY_COMPILE_CACHE` | The compile cache when no `--compile-cache` is given. |
| `NATPY_ARCHIVE_SPLIT_BYTES` | Test-only: the most object bytes one part of the archive `--emit library` writes may hold, for every archiver (a positive decimal number; anything else is ignored). Without it only a `lib.exe` archive is split, at 1.5 GiB ([library-bundles.md §5.1](library-bundles.md#51-producing-a-bundle)). |
| `NATPY_VERIFY_IR` | Debugging only: check after S5 that every value's conversions end at its slot's type ([conversion-ir.md §4](conversion-ir.md)), after S5.9 that its moves, borrows and uses agree, and in S6 that each temporary is written as planned ([ownership-ir.md §7](ownership-ir.md); set to anything but empty or `0`). A failure is an `internal error` diagnostic, a natpy bug. |
| `NATPY_DUMP_REFCOUNT`, `NATPY_DUMP_NOEXCEPT` | Debugging only: print the S5.5 analysis facts ([refcount-elision.md](refcount-elision.md)) or each function's S5.7 verdict ([noexcept-inference.md](noexcept-inference.md)) to stderr, when set at all. |
| `NO_COLOR` | Set non-empty, `--color auto` prints plain text even to a terminal ([no-color.org](https://no-color.org)). |
| `CLICOLOR_FORCE`, `FORCE_COLOR` | Set to anything but empty or `0`, `--color auto` styles output that is not a terminal too (a CI log viewer that renders ANSI). `NO_COLOR` wins over both. |
| `TERM` | `dumb` makes `--color auto` plain. |
| `UV_PROJECT_ENVIRONMENT`, `VIRTUAL_ENV` | Project mode's virtual-environment discovery: `UV_PROJECT_ENVIRONMENT` comes after `--venv` and the `venv` key, `VIRTUAL_ENV` after `<project>/.venv` ([project-config.md §9](project-config.md#9-virtual-environment-discovery-and-dependency-checks)). |

Other variables are read only where a configuration names them: `${NAME}` in a
`pyproject.toml` string reads the process environment
([project-config.md §5.3](project-config.md#53-interpolation)), and a bundle's
export flags expand `${NAME}` from the consumer's environment at the link.

## 6. Examples

```bash
# Type-check the whole project fast (no output written).
natpy --check -I src src

# Transpile to C++ only, into ./out.
natpy -c --out-dir out -I src src

# Full build to a native binary with optimizations (stdlib flavor o3-lto).
natpy -O3 -flto -o build/myapp --main myapp.entry -I src src

# Machine-readable diagnostics for an editor / the test harness.
natpy --check --error-format json -I src src

# Replay-friendly: print every external command natpy runs.
natpy -v -I src src

# Large module sets: put the arguments in a response file.
natpy @modules.rsp

# Compiler-development bootstrap: do not auto-register the stdlib bundle.
natpy --no-stdlib --check -I src src/module.py

# Build the stdlib itself as a bundle (parent dir out/).
natpy --emit library --no-stdlib --lib-name natpy_stdlib --lib-version <natpy version> \
  -I runtime/python/natpy_stdlib runtime/python/natpy_stdlib -o out

# A cross-target build spelled out as classic flags (what a project variant lowers to):
# the target's compiler, sysroot and defines, native sources and an export flag.
natpy --target ps5 --cxx "$SDK/bin/clang++" --ccflag --sysroot="$SDK/target" -D NDEBUG \
  --include-dir native/include --extra-source native/glue.c --link-input vendor/libsdkwrap.a \
  --no-lto-cache -O3 -flto -I src --main game.main -o build/game src

# Build a library bundle with a distribution name and an export flag.
natpy --emit library --lib-name mylib --lib-version 1.2.0 --lib-distribution mylib \
  --export-ldflag -lSceVideoOut_stub_weak -I src src -o out

# Consume bundles installed in a virtual environment, without listing each with --lib.
natpy --venv .venv --target ps5 -O3 -flto -I src --main game.main -o build/game src

# Project mode: build the project in the current directory (no inputs) ...
natpy
# ... one recipe of a multi-target project, and what exists.
natpy --variant ps5-release
natpy --list-variants
# ... a library variant as a wheel, then the umbrella wheel (last).
natpy --variant ps5-release --emit wheel -o dist
natpy --emit umbrella-wheel -o dist
```

## Open design questions

- **A shared content-addressed store** (pipeline.md §7, §7a): today's build
  state belongs to one out-dir; reusing artifacts across out-dirs or
  machines, and skipping S1–S3 of unchanged modules, are not built.
- **Which tags `git describe` may see.** `--lib-version git` uses every tag
  (`--tags`); a repository that tags things other than releases (`nightly`,
  per-component tags) would need `git describe --match 'v[0-9]*'`. Whether that
  becomes an option or a project key is undecided.
- **Watch mode** (`--watch`): keep the process resident and rebuild on file
  change. Deferred — no v1 design commitment.
- **Language-server mode** reusing S1–S5 incrementally behind an LSP front
  end. Deferred.

## See also

- [pipeline.md](pipeline.md) — the stages the mode flags stop at.
- [project-layout.md](project-layout.md) — the backend autodetection
  (Apple Clang / LLVM-mingw) and where the executable and its runtime live.
- [testing.md](testing.md) — how the harness drives `natpy` (notably
  `--check`, `-c`, and `--error-format json`).
- [architecture.md](../00-overview/architecture.md) — why NatPy stops at C++
  (the backend is external).
- [modules.md](../03-semantics/modules.md) — dotted-name ↔ path resolution the
  `-I` source paths feed.
- [../05-stdlib/module-resolution.md](../05-stdlib/module-resolution.md) —
  the implicit stdlib bundle, `--stdlib-flavor` and `--no-stdlib`.
- [library-bundles.md](library-bundles.md) — `--emit library`, `--lib`,
  `--lib-search`/`--venv`, `--lib-name`/`--lib-version`/`--lib-distribution`/
  `--link-input`/`--target`, flavors, and the `.natpylib` precompiled bundle
  format.
- [project-config.md](project-config.md) — project mode: `pyproject.toml`
  `[tool.natpy]` settings and variants, how they lower to the flags above, the
  `config` diagnostics and `--list-variants`.
- [wheel-distribution.md](wheel-distribution.md) — `--emit wheel` and
  `--emit umbrella-wheel`: bundles, the stdlib and the compiler as wheels on a
  `uv`-compatible registry.
