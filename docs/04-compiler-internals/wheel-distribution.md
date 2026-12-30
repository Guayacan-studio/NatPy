# Wheel Distribution — NatPy Libraries, the Stdlib and the Compiler as uv Packages

> How compiled NatPy output is distributed as Python wheels. A library's
> [`.natpylib` bundles](library-bundles.md) ship as `py3-none-any` *payload*
> wheels plus a metadata-only *umbrella* wheel in a package index
> (a Forgejo registry, for one); `uv` resolves, locks and installs them into the consumer's virtual
> environment, where `natpy` finds them without a single `--lib`. NatPy itself —
> the compiler per host platform and the stdlib per target — ships the same way,
> so a project pins its compiler, stdlib and libraries in one `uv.lock`. A
> wheel is only the transport: its payload is an ordinary bundle, byte for byte.

*Status: implemented. The payload and umbrella wheels are written by
`natpy --emit wheel` / `--emit umbrella-wheel` (`src/package/`,
`src/project/project_mode.cpp`), the compiler wheel by `builder/wheel_support.py`,
and published by the pipelines of §10; the project side (what
`--emit wheel` is asked to build) is [project-config.md](project-config.md).*

## 1. Overview

Three kinds of wheel carry NatPy output:

| Wheel | Distribution | Tag | Content |
|---|---|---|---|
| payload | `<dist>-<extra>-<flavor>` (`mylib-ps5-o3-lto`) | `py3-none-any` | one `.natpylib` bundle: one target, one flavor, both memory-model backends; or the bundles of several flavors of the target (`wheel-group`, §3) |
| umbrella | `<dist>` (`mylib`) | `py3-none-any` | metadata and a small marker file; **no bundle**. Its extras select the targets, and one flavor of a target |
| compiler | `natpy` | `py3-none-<platform>` (`win_amd64`, `macosx_13_0_universal2`) | the executable, the runtime headers and the host stdlib |

The flow:

1. the producer builds a variant (`natpy --variant ps5-release --emit wheel`),
   which writes the payload wheel, and builds the umbrella
   (`natpy --emit umbrella-wheel`) — [project-config.md §6.2](project-config.md#62-the-build-loop);
2. `uv publish` uploads them, payloads first and the umbrella last (§8);
3. a consumer lists the library in its `pyproject.toml`; `uv sync --extra ps5`
   installs the PS5 payloads, the PS5 stdlib and the same extra of every
   dependency into `<venv>/lib/natpy/bundles/ps5/` (§4.4, §7);
4. `natpy` discovers that directory and consumes the bundles exactly as if each
   had been named with `--lib` (§6).

*To use wheels built on this machine without publishing them, see [local-wheels.md](local-wheels.md).*

## 2. Why `py3-none-any` wheels, an umbrella and extras

### 2.1 What a tag would have to mean

A wheel tag (`python-abi-platform`) says where the wheel *runs*: which
interpreter, ABI and operating system can import its code. A `.natpylib` payload
is none of that. It holds C++ headers, serialized interfaces and static
archives that a *build* on the consumer's machine reads, and the platform the
archives are for — the NatPy target — is often not the platform of the machine
that installs them: a PS5 payload is installed on a Windows laptop, an Android
payload on a Mac. Nothing in a payload runs under a Python interpreter. Every
payload is therefore `py3-none-any`, and the target is carried where it can be
expressed: in the distribution name and in an extra.

### 2.2 Selecting a target with an extra

The library's umbrella wheel, `mylib`, declares one extra per target. Each
extra requires the payload wheels of that target (one per published flavor), the
stdlib payload of that target, and the same extra of every NatPy library the
library depends on. A consumer names exactly the targets it builds for:

```
mylib[ps5]                       the PS5 payloads of mylib, otherlib and the stdlib
mylib[ps5,windows-x86-64-msvc]   both targets in one environment
mylib[ps5-o3-lto]                one flavor of one target: only the o3-lto payload of mylib
```

A target extra installs every published flavor of the target. The **flavor
extra** `<target>-<flavor>` (`ps5-o3-lto`, `windows-x86-64-msvc-os`) installs
one: the single payload, the stdlib of that flavor and the same flavor extra of
every NatPy dependency — a game that links only `os` downloads only `os`.
Every published library variant has one, always. When the flavors of a target share a payload (`wheel-group`), a flavor
extra installs that payload, the other flavors in it included. A flavor extra needs every
dependency to publish that flavor for that target (the *dependency rule*, §4.2);
a consumer can always bypass the extras and name payload distributions directly
(`mylib-ps5-o3-lto==1.2.0`).

This is plain dependency resolution: versions are pinned in `uv.lock`, two
libraries that disagree on a version fail at resolution, not at link time, and
nothing is downloaded for a target nobody asked for.

### 2.3 Alternatives that were rejected

- **Platform tags.** Target labels are free-form and most consoles have no
  platform tag. An installer selects by the *host* platform, which is not the
  question, and one wheel file name cannot say "built on Windows for PS5".
- **A fat wheel with every target.** Every consumer would download every target
  and flavor. A real MSVC `o0` stdlib bundle is about 296 MB per variant, and a
  library multiplies that by its targets and flavors; a registry caps uploads,
  `uv` caches whole wheels, and a payload restricted by an NDA would ship to
  everyone. Per-(target, flavor) payloads download only what was selected.
- **A package index per target (the PyTorch model).** The index URL becomes the
  selector, so each consumer must point at the right index before resolving,
  producers publish to N registries with N credential sets, and one environment
  cannot hold two targets of one package name without further per-package index
  configuration. Extras keep one registry, one index URL and one lock file.

### 2.4 Why a separate umbrella

The umbrella is the name consumers depend on (`mylib>=1.2`) and the single place
that defines the extras and the dependency graph. Payloads are immutable data
selected by it. The umbrella is published **last**, so no consumer can resolve
an umbrella whose payloads are missing (§8).

## 3. Names and versions

| Item | Rule |
|---|---|
| distribution | PEP 503 normalization of `[project].name`: lowercase, every run of `-`, `_` and `.` replaced by one `-` |
| extra | PEP 685 normalization of the target label: `windows-x86_64-msvc` → `windows-x86-64-msvc`; two targets that normalize alike are an error |
| flavor extra | the normalization of `<extra>-<flavor>`, e.g. `ps5-o3-lto`; one per published library variant. It shares one namespace with the target extras and the project's own optional-dependency groups: two sources that normalize alike are an error (a project group with a target extra's name is merged into it; one with a flavor extra's name is refused) |
| payload distribution | the normalization of `<dist>-<extra>-<flavor>`, e.g. `mylib-ps5-o3-lto`; of `<dist>-<extra>[-<group>][-shared]` for the variants of a `wheel-group` ([project-config.md §4.6](project-config.md#46-variant-only-keys)), e.g. `natpy-stdlib-ios-arm64` |
| wheel file, `.dist-info`, `.data` | the normalized name with `-` replaced by `_`: `<esc>-<version>-py3-none-any.whl`, `<esc>-<version>.dist-info`, `<esc>-<version>.data` |
| payload content | `<esc>-<version>.data/data/lib/natpy/bundles/<raw target>/<lib>-<version>+<flavor>.natpylib/**` — the target label as written, not normalized |
| umbrella marker | `<esc>-<version>.data/data/lib/natpy/dists/<dist>.json` |
| recipe file | `<esc>-<version>.data/data/lib/natpy/recipes/<dist>.toml`, in the umbrella, only when the project publishes recipes ([project-config.md §12](project-config.md#12-published-recipes)) |
| docs, assets | `<esc>-<version>.data/data/lib/natpy/{docs,assets}/<dist>/<dest>` in the umbrella, `<pesc>-<version>.data/data/lib/natpy/{docs,assets}/<payload>/<dest>` in a payload: the directory is the wheel's own distribution, so no two installed wheels share a file ([project-config.md §4.10](project-config.md#410-docs-and-assets), §7.1) |

The marker is a small JSON document that lets `natpy` tell a missing
installation from a missing target ([project-config.md §9](project-config.md#9-virtual-environment-discovery-and-dependency-checks)):

```json
{"schema_version":1,"dist":"mylib","version":"1.2.0","lib_name":"mylib","natpy_version":"0.9.0",
 "targets":[{"target":"ps5","extra":"ps5","flavors":["o0","o3-lto"],"dists":["mylib-ps5-o0","mylib-ps5-o3-lto"]},
            {"target":"windows-x86_64-msvc","extra":"windows-x86-64-msvc","flavors":["o0","os"],
             "dists":["mylib-windows-x86-64-msvc-o0","mylib-windows-x86-64-msvc-os"]}],
 "recipes":["ps5"]}
```

`dists[i]` is the payload that holds `flavors[i]`; flavors of one `wheel-group` repeat it.
`recipes` lists the names of the target recipes the umbrella publishes (empty when
there are none); it is an additive field, the schema stays at `1`.

**Versions are PEP 440.** A published version has no local segment. The compiler
and the stdlib take theirs from `git describe` through one mapping
(`version_from_git_describe` in `src/package/pep.cpp` and
`builder/wheel_support.py`, both tested against
`tests/unit/data/pep440_git_describe_vectors.txt`):

- a trailing `-dirty` is stripped and adds the local segment `dirty`;
- `<tag>-<N>-g<hash>` is split; the tag loses a leading `v` or `V` and must be a
  PEP 440 version (otherwise an error), which is canonicalized;
- `N > 0` on a tag without a post or dev segment gives `<tag>.post<N>` with the
  local segment `g<hash>`; on a tag that has one it gives the local segment
  `d<N>.g<hash>`;
- `unknown` (no git metadata at build time) gives `0+unknown`; a bare
  abbreviated commit hash (7 to 40 lowercase hexadecimal digits, tested before
  the tag rules so an all-digit hash is never read as a version number, and also
  a shorter one of at least 4 digits that is no version) gives `0+g<hash>`.

| `git describe` | PEP 440 |
|---|---|
| `v1.1` | `1.1` |
| `v1.1-dirty` | `1.1+dirty` |
| `v1.1-88-geb61997` | `1.1.post88+geb61997` |
| `v1.1-88-geb61997-dirty` | `1.1.post88+geb61997.dirty` |
| `v1.2.0rc1-3-gabc1234` | `1.2.0rc1.post3+gabc1234` |
| `v1.2.0.post1-2-gabc1234` | `1.2.0.post1+d2.gabc1234` |
| `V1.0.0-RC1` | `1.0.0rc1` |

A library takes its version from the same mapping when the project asks for it:
`version-source = "git"` in `[tool.natpy]` (with `dynamic = ["version"]`) or
`--lib-version git` runs `git describe --tags --always --dirty` in the project
directory and maps its output; natpy's own version, the stdlib's and a library's
therefore agree on what a commit past a tag is. A tree without a reachable tag
gives `0+g<hash>` and a warning (fetch the tags: a shallow clone has none).
`--require-tag <tag>` is the release gate that goes with it
([cli.md §2](cli.md#2-options)).

A bundle directory is `<name>-<version>+<flavor>.natpylib`
([library-bundles.md §4a.1](library-bundles.md#4a1-flavor-id-and-bundle-naming));
because a local version holds a `+` of its own, a directory name is split at its
**last** `+` (the flavor), and the rest at its first `-` (the bundle name is an
identifier, the version may hold `-`). The manifest's `name`, `version` and
`flavor` win when the bundle is read.

## 4. Wheel layouts

The layouts below are the reference. The worked example is `mylib` 1.2.0 built by
natpy 0.9.0.

### 4.1 The payload wheel

The wheel of the variant `ps5-release` (`target = "ps5"`, flavor `o3-lto`, both
backends, one `link-inputs` archive `vendor/libsdkwrap.a`,
`export-ldflags = ["-lSceVideoOut_stub_weak"]`):

```
mylib_ps5_o3_lto-1.2.0-py3-none-any.whl
├── mylib_ps5_o3_lto-1.2.0.data/
│   └── data/                                    # uv installs this over the venv root
│       └── lib/natpy/bundles/ps5/
│           └── mylib-1.2.0+o3-lto.natpylib/     # an ordinary bundle, byte-for-byte
│               ├── natpylib-manifest.json       # distribution "mylib", dependencies [otherlib], targets[].ldflags
│               ├── include/mylib/geometry.h
│               ├── include/mylib/shapes.h
│               ├── interfaces/mylib/geometry.ntpi
│               ├── interfaces/mylib/shapes.ntpi
│               └── lib/ps5/
│                   ├── gc/libmylib.a            # modules + extra .c/.cpp/.m/.mm objects
│                   ├── gc/libsdkwrap.a          # link-inputs copied into the slot
│                   ├── no_gc/libmylib.a
│                   └── no_gc/libsdkwrap.a
│       └── lib/natpy/docs/mylib-ps5-o3-lto/     # the variant's own `docs` (and `assets/`), when it has any
│           └── platform-notes.md
└── mylib_ps5_o3_lto-1.2.0.dist-info/            # always last in the zip
    ├── METADATA                                 # Name: mylib-ps5-o3-lto, Version: 1.2.0, no Requires-Dist
    ├── WHEEL                                    # Root-Is-Purelib: true / Tag: py3-none-any
    └── RECORD
```

An MSVC-target slot holds `mylib.lib` instead of `libmylib.a`. A `RECORD` line
looks like

```
mylib_ps5_o3_lto-1.2.0.data/data/lib/natpy/bundles/ps5/mylib-1.2.0+o3-lto.natpylib/lib/ps5/gc/libmylib.a,sha256=3q2-7wE…,48211864
```

and the file ends with `mylib_ps5_o3_lto-1.2.0.dist-info/RECORD,,`. The payload
wheel's metadata is `Name`, `Version`, `Summary` and the license; it has no
`Requires-Dist`: the umbrella's extra pulls it in, and everything the bundle
needs is inside it. `Summary` is the project's `description`, else
`NatPy bundle of <dist> for <target> (<flavor>)`; a grouped wheel holds one bundle directory per flavor and names them
all there. The license is
`License-Expression` (or `License` for a `{ text = ... }`), and the files of
`license-files` are stored under `<dist-info>/licenses/`. Only the bundle's
regular files go into the wheel, each under its path in the bundle, so the
payload extracts to exactly the directory `natpy` wrote; beside the bundle sit
only the variant's own `docs` and `assets` (§7.1).

### 4.2 The umbrella wheel

Metadata, the marker, when the project publishes target recipes the recipe file
(project-config.md §12), and the project's `docs` and `assets` with its readme (§7.1):

```
mylib-1.2.0-py3-none-any.whl
├── mylib-1.2.0.data/data/lib/natpy/assets/mylib/…         # `assets` of [tool.natpy]
├── mylib-1.2.0.data/data/lib/natpy/dists/mylib.json
├── mylib-1.2.0.data/data/lib/natpy/docs/mylib/README.md   # the readme, always
├── mylib-1.2.0.data/data/lib/natpy/docs/mylib/…           # `docs` of [tool.natpy]
├── mylib-1.2.0.data/data/lib/natpy/recipes/mylib.toml     # only with published recipes
└── mylib-1.2.0.dist-info/
    ├── METADATA
    ├── WHEEL
    └── RECORD
```

```
Metadata-Version: 2.4
Name: mylib
Version: 1.2.0
Summary: Geometry helpers for NatPy
Author-email: ferris <ferris@example.org>
Requires-Dist: otherlib>=2
Requires-Dist: natpy-stdlib==0.9.0
Provides-Extra: ps5
Requires-Dist: mylib-ps5-o0==1.2.0; extra == "ps5"
Requires-Dist: mylib-ps5-o3-lto==1.2.0; extra == "ps5"
Requires-Dist: natpy-stdlib[ps5]==0.9.0; extra == "ps5"
Requires-Dist: otherlib[ps5]>=2; extra == "ps5"
Provides-Extra: ps5-o0
Requires-Dist: mylib-ps5-o0==1.2.0; extra == "ps5-o0"
Requires-Dist: natpy-stdlib[ps5-o0]==0.9.0; extra == "ps5-o0"
Requires-Dist: otherlib[ps5-o0]>=2; extra == "ps5-o0"
Provides-Extra: ps5-o3-lto
Requires-Dist: mylib-ps5-o3-lto==1.2.0; extra == "ps5-o3-lto"
Requires-Dist: natpy-stdlib[ps5-o3-lto]==0.9.0; extra == "ps5-o3-lto"
Requires-Dist: otherlib[ps5-o3-lto]>=2; extra == "ps5-o3-lto"
Provides-Extra: windows-x86-64-msvc
Requires-Dist: mylib-windows-x86-64-msvc-o0==1.2.0; extra == "windows-x86-64-msvc"
Requires-Dist: mylib-windows-x86-64-msvc-os==1.2.0; extra == "windows-x86-64-msvc"
Requires-Dist: natpy-stdlib[windows-x86-64-msvc]==0.9.0; extra == "windows-x86-64-msvc"
Requires-Dist: otherlib[windows-x86-64-msvc]>=2; extra == "windows-x86-64-msvc"
Provides-Extra: windows-x86-64-msvc-o0
Requires-Dist: mylib-windows-x86-64-msvc-o0==1.2.0; extra == "windows-x86-64-msvc-o0"
Requires-Dist: natpy-stdlib[windows-x86-64-msvc-o0]==0.9.0; extra == "windows-x86-64-msvc-o0"
Requires-Dist: otherlib[windows-x86-64-msvc-o0]>=2; extra == "windows-x86-64-msvc-o0"
Provides-Extra: windows-x86-64-msvc-os
Requires-Dist: mylib-windows-x86-64-msvc-os==1.2.0; extra == "windows-x86-64-msvc-os"
Requires-Dist: natpy-stdlib[windows-x86-64-msvc-os]==0.9.0; extra == "windows-x86-64-msvc-os"
Requires-Dist: otherlib[windows-x86-64-msvc-os]>=2; extra == "windows-x86-64-msvc-os"
Description-Content-Type: text/markdown

# mylib
…README body…
```

With `NV` the natpy version that built the umbrella, the requirements are:

- **unconditional:** every `[project].dependencies` entry, and
  `natpy-stdlib==NV` (unless the library variants build with `no-stdlib`);
- **per target extra `t`:** each published payload of `t`, `<payload>==V;
  extra == "t"` (in flavor order, each payload once); `natpy-stdlib[t]==NV; extra
  == "t"` (when a variant of `t` uses the stdlib); every dependency that is not
  in `plain-dependencies`,
  `<dep>[<its extras> + t]<specifier>; (<its marker>) and extra == "t"`; then
  the project's own `optional-dependencies.t`;
- **per flavor extra `t-f`** (one per published library variant, sorted by
  name next to its target extra): the single payload `<payload>==V; extra ==
  "t-f"`; `natpy-stdlib[t-f]==NV` (when that variant uses the stdlib); and every
  dependency that is not in `plain-dependencies`, `<dep>[<its extras> + t-f]
  <specifier>; (<its marker>) and extra == "t-f"`. The project's own
  `optional-dependencies` are *not* merged into a flavor extra, and a group that
  has its name is an error;
- **other optional-dependency groups** of the project pass through, under their
  normalized names.

**The dependency rule.** A flavor extra hands the same flavor extra to every
NatPy dependency, so the dependency must be a NatPy library that publishes that
flavor for that target (the stdlib included: the compiler publishes every flavor
for every target it supports, but no LTO flavor for an MSVC target). There is no silent fallback to another flavor,
because linking a bundle of another flavor is a different program. When a
dependency lacks the extra, `uv` warns that the package "does not have an extra
named …" and installs the dependency *without* its payload (checked with uv
0.12); the build then stops before compiling, because `natpy` compares the
variant's flavor (or the `--lib-flavor` / `--stdlib-flavor` it was given) with the
flavors the dependency's marker says it publishes for the target
([project-config.md §9](project-config.md#9-virtual-environment-discovery-and-dependency-checks)):
`mylib[ps5] is not available at flavor 'os': otherlib 2.3.0 publishes 'ps5' at
o0, o3-lto, but not os`. A consumer that cannot wait for the dependency can name
the payloads it does have directly, or select the flavors that exist.

The requirements go through a PEP 508 subset parser (name, extras, specifier,
marker) and are written back in a canonical form (`name[extras]specifier;
marker`, without the whitespace of the source): a dependency keeps its meaning,
not necessarily its spelling. A URL requirement (`name @ url`) is rejected
because a registry package cannot depend on a URL. A library dependency that
names one of the library's *own* target extras is warned about: it would force
that payload on every consumer, while the umbrella already propagates target
extras. The other metadata is the project's: `Summary` (the `description`),
`Keywords`, authors and maintainers, `License-Expression`, `License-File`
(stored under `<dist-info>/licenses/`), classifiers, `Project-URL` and the README
as the long description.

### 4.3 The compiler wheel

Built by `builder/wheel_support.py` (standard-library Python only), tagged for
its host platform, with `Root-Is-Purelib: false`:

```
natpy_compiler-0.9.0-py3-none-win_amd64.whl
├── natpy_compiler-0.9.0.data/
│   ├── scripts/                                 # → <venv>/Scripts (bin/ on POSIX)
│   │   ├── natpy.exe
│   │   └── *.dll                                # the mingw runtime DLLs natpy.exe imports (today libc++.dll and libunwind.dll)
│   └── data/                                    # → <venv>/
│       ├── include/natpy_rt/…  include/sgcl/…  include/miniz.h
│       ├── lib/natpy/docs/natpy/…               # NatPy's manual and spec (§7.1), as in the zip
│       └── lib/natpy/stdlib/natpy_stdlib-<V>+o3-lto.natpylib/…   # host stdlib, as in the zip
└── natpy_compiler-0.9.0.dist-info/
    ├── METADATA                                 # Requires-Dist: natpy-stdlib==0.9.0 (+ per-target extras)
    ├── WHEEL                                    # Tag: py3-none-win_amd64
    └── RECORD
```

The metadata is `Name: natpy-compiler`, a one-line `Summary`, `License-Expression: MIT`,
a `Project-URL` for the repository, `Requires-Dist: natpy-stdlib==V` and, for
every target extra `e` the stdlib project publishes (`project.extras` of its
`--list-variants`) and every flavor extra (`project.flavor_extras`),
`Provides-Extra: e` with `Requires-Dist: natpy-stdlib[e]==V; extra == "e"`: the
compiler wheel provides exactly the extras of the stdlib umbrella, which the
release gate (§10) checks. `V` is the PEP 440 form of the version
stamped into the binary. Scripts are stored with mode 0755 and everything else
with 0644, in entries marked as made on Unix, so the bits mean the same on every
build host. On Windows the DLLs bundled are those the executable imports, found
by a recursive `llvm-objdump -p` (or GNU `objdump -p`) scan and intersected with
the runtime DLLs LLVM-mingw ships (`builder/mingw_support.py`); when no objdump
is available every one of them is bundled.

The platform tag is `win_amd64` on Windows. On macOS it is read from the
executable's `LC_BUILD_VERSION`: `macosx_<major>_0_universal2` for a fat
x86_64 + arm64 binary — `macosx_13_0_universal2` for the universal builds, which
use `-mmacosx-version-min=13.3` — and `macosx_<major>_0_arm64` or `_x86_64` for
a thin one, with the highest minimum OS among the slices (`macosx_10_<minor>_…`
below macOS 11), so the tag never promises a macOS the binary does not run on.
The host `lib/natpy/stdlib/` it carries is the stdlib flavor of the packaged
build mode: `o3-lto` for the `mode=retail` build the release pipeline packages.

### 4.4 The consumer's virtual environment

After `uv sync --locked --group natpy --extra ps5` (Windows):

```
.venv/
├── Scripts/natpy.exe (+ DLLs)                   # compiler wheel; resolve_install_prefix() finds .venv/
├── include/natpy_rt/ …                          # compiler wheel
├── lib/natpy/stdlib/natpy_stdlib-…+o3-lto.natpylib/   # compiler wheel (host fallback)
├── lib/natpy/dists/{mylib,otherlib,natpy-stdlib}.json # umbrella markers (project-config.md §9 checks)
├── lib/natpy/recipes/{mylib,natpy-stdlib}.toml        # published target recipes (project-config.md §12)
├── lib/natpy/docs/natpy/…                             # compiler wheel: the manual and the spec (§7.1)
├── lib/natpy/docs/{mylib,mylib-ps5-o3-lto}/…          # umbrella and payload docs (§7.1)
├── lib/natpy/assets/mylib/…                           # umbrella assets
├── lib/natpy/bundles/ps5/
│   ├── mylib-1.2.0+o0.natpylib/
│   ├── mylib-1.2.0+o3-lto.natpylib/
│   ├── otherlib-2.3.0+o0.natpylib/   otherlib-2.3.0+o3-lto.natpylib/
│   └── natpy_stdlib-0.9.0+o0.natpylib/   natpy_stdlib-0.9.0+o3-lto.natpylib/
├── Lib/site-packages/*.dist-info                # uv's bookkeeping only
└── pyvenv.cfg                                   # makes home_prefix skip the copy
```

`natpy --variant ps5-release` then searches `.venv/lib/natpy/bundles/ps5/` (§6).
`uv` installs a wheel's `.data/data/` tree over the environment's root, which is
why a payload needs no installer of its own, and `.data/scripts/` into
`Scripts/` (`bin/` on POSIX). On Windows the environment's `Lib/` and the
`lib/` of the data tree are one directory, since the file system ignores case:
`lib/natpy/` sits beside `Lib/site-packages/`.

## 5. Wheel contents and determinism

**METADATA** is Core Metadata 2.4, UTF-8 with LF line endings and one line per
header. Headers appear in this order, and an empty field is omitted:
`Name`, `Version`, `Summary`, `Keywords` (comma-joined), `Author` and
`Author-email`, `Maintainer` and `Maintainer-email` (a person with an email goes
to the `-email` header as `Name <email>`, one with a name only to the plain
one), `License-Expression` (or `License` when no SPDX expression exists),
`License-File`\*, `Classifier`\*, `Project-URL: <label>, <url>`\*, the
unconditional `Requires-Dist`, then for each extra in sorted order
`Provides-Extra` followed by its `Requires-Dist` lines (each with `extra ==
"<extra>"` ANDed into its marker), `Description-Content-Type`, a blank line and
the README body (its line endings normalized to LF). `requires-python` is not
copied. License files live under `<dist-info>/licenses/`.

**WHEEL** is `Wheel-Version: 1.0`, `Generator: natpy <PEP 440 version>`,
`Root-Is-Purelib: true` (false for the compiler wheel) and `Tag`, one line per
member of a compound tag set (`py2.py3-none-any` gives two).

**RECORD** lists every entry as `path,sha256=<digest>,size`, the digest being
URL-safe base64 without padding (a path holding a comma or a quote is quoted as
in CSV), and ends with the line `RECORD,,` for itself.

**Determinism.** Identical inputs give identical bytes:

- entries are sorted by path, the `.dist-info/` files come last (METADATA, WHEEL,
  extra files, RECORD), and there are no directory entries; an entry path is
  relative and `/`-separated, with no `.` or `..` component, backslash, colon or
  control character, and appears once;
- every entry is deflate level 6 with one timestamp: `SOURCE_DATE_EPOCH` when it
  holds a non-negative integer (anything else is ignored), else 1980-01-01
  00:00:00, clamped to what a ZIP stores (1980-01-01 to 2107-12-31, two-second
  steps). The stored DOS time is that UTC wall clock in every time zone: the C++
  writer reaches it through `mktime`, which round-trips the zip library's
  local-time conversion, except that a wall-clock time inside a daylight-saving
  gap of the build machine's zone does not exist there and shifts by the gap;
  the Python writer of the compiler wheel formats the UTC time directly;
- each entry's local header already carries its final CRC and sizes, so no data
  descriptors are written (some streaming extractors cannot read them);
- the digest is that of the bytes as they are stored, taken while they are
  compressed, so RECORD cannot disagree with the wheel; large payloads are
  streamed, never loaded whole; a file that changes between the two passes fails
  the write;
- ZIP64 is used only when the entries hold 2 GiB or more, or number more than
  65535 (`zip64_required` decides, before the archive is opened, and the writer's
  `force_zip64` option applies it; the plain format would still hold up to 4 GiB,
  and the earlier cut-off keeps every offset inside what signed 32-bit readers
  handle);
- the archive is written through a callback into a stream opened from a
  `std::filesystem::path`, so Unicode and long Windows paths work, to
  `<wheel>.<hex>.partial` next to the final name and moved over it when complete
  (an existing wheel of the same name is replaced), so a failed write leaves no
  partial file.

The archives inside a payload are produced by the platform's archiver and are
not themselves reproducible (macOS `ar` records dates, MSVC without `/Brepro`
embeds timestamps), so the same *build* is reproducible but two builds are not
(§11).

## 6. The manifest and consumption

### 6.1 Manifest additions

Schema 2 gains optional fields ([library-bundles.md §4](library-bundles.md#4-natpylib-manifestjson));
a bundle without them is valid:

| Field | Meaning |
|---|---|
| `distribution` | the PEP 503 name of the umbrella wheel (`--lib-distribution`) |
| `dependencies` | `[{name, version}]`: the non-stdlib bundles whose modules the bundle's modules import, computed from the outline's imports mapped to the bundles that were loaded |
| `targets[].ldflags` | the raw export flags of the slot (`--export-ldflag`), stored unexpanded |
| `targets[].ccflags`, `.defines`, `.include_dirs` | the compile settings the library exports to its consumers (`--export-ccflag`, `--export-define`, `--export-include-dir`), stored unexpanded; a manifest that has any is `schema_version` 3 (the others stay 2) |
| `natpy_compiler_version` | natpy's PEP 440 version |

`natpy --bundle-merge` requires equal `distribution` and `dependencies` across
the inputs and keeps each slot's `ldflags` and compile exports. The compile
exports are the one thing in a wheel that a build machine's path could leak into:
write them as `${SDK}/...` ([project-config.md §7](project-config.md#7-native-sources)),
so the *consumer's* environment supplies the location; an absolute path is warned
about when the library is built (an error with `strict-exports`).

### 6.2 Library order

A build uses, in this order: every explicit `--lib` as given; then the searched
bundles (`--lib-search` directories, then the `--venv` directory), sorted
topologically by their `dependencies` — dependents first, which is the link
order — with ties broken by name and a cycle an error; then the stdlib. A
searched bundle whose name was given with `--lib` is skipped, and two versions of
one name are an error ("stale install; run `uv sync`"). The same name, version
and flavor in two search directories is one bundle: the first directory wins. A
directory entry whose manifest cannot be read is skipped with a warning.

The flavor of a searched bundle is, in order, its own `--lib-flavor <lib>=<id>`,
the global `--lib-flavor <id>`, then the build's own flavor. Interface-only runs
(`--check`, `-c`, `--emit library`) accept any flavor when the wanted one is
absent (the smallest flavor id, so the choice is stable); every other build
lists the flavors that exist. A dependency named by a manifest but not found is
an error that names it and points at `uv sync`. These search errors are
`resolve`-stage diagnostics and end the run with exit 1.

### 6.3 The stdlib

In precedence order: nothing with `--no-stdlib` (which also ignores a
`natpy_stdlib` bundle sitting in a search directory); a `natpy_stdlib` bundle
among the searched directories; `<prefix>/lib/natpy/bundles/<target>/` when natpy
is installed in a virtual environment; the fixed directory of an install or build
tree (`<prefix>/lib/natpy/stdlib/`, `<exe>/../stdlib/bundles/`). The first of
these that holds the wanted flavor supplies the stdlib. A stdlib found in the
first two places whose version, or whose recorded `natpy_compiler_version`,
differs from the compiler's PEP 440 version is an **error** ("align the `natpy`
and `natpy-stdlib` pins"), and so are two versions of it in one of them: the
stdlib and the compiler are released together. Another bundle's
`natpy_compiler_version` mismatch is only a warning; the hard gates are the
`.ntpi` format version (exact match) and `abi_epoch`
([library-bundles.md §5.2, §6](library-bundles.md#52-consuming-a-bundle)).
See also [../05-stdlib/module-resolution.md §2.1](../05-stdlib/module-resolution.md#21-where-the-bundle-is-found-and-which-flavor-is-used).

### 6.4 Link order and export flags

The compile exports of a bundle (`ccflags`, `defines`, `include_dirs`) are
expanded the same way, from the consumer's environment, before the first compile,
and applied to the consumer's compiles (not to the link line, except that the
link command carries the C++ flags): dependencies' first, then the consumer's own.

The link line is: the module objects, the extra-source objects, the link inputs,
then for each bundle in library order its archives followed by its **export
flags**, then the user's `--ldflags`, then the memory-model flags. Export flags
expand `${NAME}`, `${NAME:-default}` and `$$` from the *consumer's* environment
(an undefined variable, an unterminated `${` or a malformed name is a usage error,
exit 2, naming the bundle; the exact rules are
[project-config.md §7](project-config.md#7-native-sources)). An archive not named
`lib*.a` is linked by its full path. The slot a bundle is read from is `--target`
or the host triple in every build kind, and `--emit library` loads all its
dependencies, and the stdlib, interface-only: it needs no slot of the dependency,
no compatibility check and no particular flavor, so a library can be built for a
target the build machine is not.

## 7. Consumer setup with uv

A consumer `pyproject.toml` (also [`pyproject.toml.example`](../../pyproject.toml.example)):

```toml
[project]
name = "my-game"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["mylib>=1.2"]

[project.optional-dependencies]          # per-target selection: `uv sync --extra ps5`
ps5 = ["mylib[ps5]", "natpy-stdlib[ps5]"]
windows-x86-64-msvc = ["mylib[windows-x86-64-msvc]", "natpy-stdlib[windows-x86-64-msvc]"]

[dependency-groups]
natpy = ["natpy-compiler==0.9.0"]        # compiler pin; the group name is the CI convention

[tool.uv]
package = false
required-version = ">=0.6"
environments = ["sys_platform == 'win32'", "sys_platform == 'darwin'"]

[[tool.uv.index]]
name = "myregistry"
url = "https://forgejo.example.org/api/packages/my-org/pypi/simple"
publish-url = "https://forgejo.example.org/api/packages/my-org/pypi"

[[tool.uv.index]]                        # NatPy's own: the compiler and the stdlib
name = "natpy"
url = "https://pypi.guayacan.studio/simple/"

[tool.uv.sources]
mylib = { index = "myregistry" }
natpy-compiler = { index = "natpy" }
natpy-stdlib = { index = "natpy" }

[tool.natpy]
main = "game.main"

[tool.natpy.variants.ps5-release]
target = "ps5"
cxx = "${SCE_PROSPERO_SDK_DIR}/host_tools/bin/prospero-clang.exe"
optimize = 3
lto = true
ci-label = "ps5"
```

- `package = false` makes the project configuration, not an installable Python
  package; `environments` limits resolution to the hosts that have a compiler
  wheel.
- A consumer that links one flavor selects it with the flavor extra:
  `ps5-os = ["mylib[ps5-os]", "natpy-stdlib[ps5-os]"]` installs only the `os`
  payloads. A variant whose flavor is `os` then reports `["--extra", "ps5-os"]`
  as its `uv_sync_args` when the project declares that group (else the target's
  group, as before).
- The per-target extras are the consumer's own: `uv sync --extra ps5` installs
  `mylib`'s PS5 payloads and the PS5 stdlib, also for a `package = false`
  project (checked with uv 0.6.12). A compact alternative is
  `dependencies = ["mylib[ps5,windows-x86-64-msvc]>=1.2"]`, which installs every
  listed target.
- The compiler is a dependency group so it is installed by `uv sync --group
  natpy` and pinned in the lock like any other package.
- **Which index serves a NatPy distribution.** `[tool.uv.sources]` pins each
  distribution the project names itself — the compiler, `natpy-stdlib` and every
  library umbrella — to its index, so a same-named package on PyPI can never
  be chosen for it. The payload wheels (`mylib-ps5-o3-lto`,
  `natpy-stdlib-ios-arm64`, ...) are reached only through an umbrella's extra, and
  `uv` applies `sources` to the requirements a project names itself, not to its
  transitive ones; they are found because both indexes are searched before PyPI and
  `uv`'s default `index-strategy = "first-index"` takes a name an index
  serves from that index alone. Do not mark the index `explicit = true`: an
  explicit index is searched for pinned packages only, so the payload wheels
  would be looked up on PyPI and the resolution would fail ("not found in the
  package registry"; checked with uv 0.6.12). An explicit index can serve them
  only if every payload distribution is also listed as a constraint
  (`[tool.uv] constraint-dependencies`) with a `sources` entry of its own, which
  fixes the set of targets and flavors in the consumer — what the umbrella exists
  to avoid.
- **Credentials.** `uv` reads the index named `myregistry` through
  `UV_INDEX_MYREGISTRY_USERNAME` and `UV_INDEX_MYREGISTRY_PASSWORD`, and publishes with
  `UV_PUBLISH_USERNAME` and `UV_PUBLISH_PASSWORD`: a Forgejo user name and an
  access token with the package permission needed (read to consume, write to
  publish). They are never written to `pyproject.toml`.

Daily use:

```bash
uv lock                                   # once, and when pins change; commit uv.lock
uv sync --group natpy --extra ps5         # compiler + libraries + stdlib for ps5 into .venv
uv run --no-sync natpy --variant ps5-release
```

`natpy` finds `.venv` ([project-config.md §9](project-config.md#9-virtual-environment-discovery-and-dependency-checks))
and searches `.venv/lib/natpy/bundles/ps5/`, so no `--lib` is passed. A `--list-variants`
entry carries the `uv sync` arguments for its target in `uv_sync_args`
([project-config.md §8](project-config.md#8-listing-variants)).

**Checking the lock.** uv resolves any set of versions that satisfies the pins,
so a lock edited by hand or merged from two branches can hold a `natpy-stdlib`
payload from one release next to a compiler from another; the build then fails
at link time or on the `.ntpi` check, far from the cause.

```bash
uv run --no-sync natpy --check-lock       # uv.lock against this compiler: exit 0, 1 (inconsistent) or 2 (no lock)
```

`--check-lock` ([cli.md §2](cli.md#2-options)) reads `./uv.lock` (or `--lock
<path>`) and requires `natpy-compiler`, `natpy-stdlib` and every `natpy-stdlib-*` payload
to be at the compiler's version, and a library's payloads at their umbrella's.
It is part of the compiler binary because the CLI has no subcommands and the
compiler wheel ships no Python tooling. It cannot check the exact pins of an
umbrella (`natpy-stdlib==NV`): a registry package carries no `requires-dist`
specifiers in `uv.lock`, so the lock shows the versions that were chosen, not
the pins that chose them. Running it in `tools/ci/natpy-project.Jenkinsfile`'s
plan stage is a follow-up; the template is not changed here.

### 7.1 A library's docs and assets

A library declares the documents and files its consumers get in `docs` and `assets`
([project-config.md §4.10](project-config.md#410-docs-and-assets)); the readme of `[project]` is always among the
docs. After `uv sync` they are plain files in the environment:

| What | Installed at | Shipped by |
|---|---|---|
| the library's docs (readme included) | `<venv>/lib/natpy/docs/<dist>/` | the umbrella wheel |
| the library's assets | `<venv>/lib/natpy/assets/<dist>/` | the umbrella wheel |
| one variant's docs and assets | `<venv>/lib/natpy/{docs,assets}/<payload>/` (`mylib-ps5-o3-lto`) | that payload wheel |
| NatPy's user manual and spec | `<venv>/lib/natpy/docs/natpy/` (`<prefix>/lib/natpy/docs/natpy/` of a zip or dmg install) | the compiler wheel, the zip, the dmg |

The umbrella's copy reaches every consumer, whatever extras it installed (the CI plan stage too). A payload's
directory is named after the payload distribution, so the payloads of every flavor of a target install side by side,
and uninstalling one removes only its own files. The marker needs no field for them: its `targets[].dists` already
says which umbrella a payload directory belongs to. NatPy's own tree keeps the repository layout of the files it
holds (`README.md`, `AGENTS.md`, `LICENSE`, `pyproject.toml.example`, `builder/BUILDER.md` and `docs/`), so every
relative link between them resolves; packaging fails on a link that would leave the tree.

`natpy --list-docs` lists them, from the environment found as in
[project-config.md §9](project-config.md#9-virtual-environment-discovery-and-dependency-checks) (`--venv`, the
project's `venv` key, `UV_PROJECT_ENVIRONMENT`, `.venv`, `VIRTUAL_ENV`, the one natpy is installed in) and, for
NatPy's own, natpy's install prefix:

```
natpy 0.9.0  /proj/.venv/lib/natpy/docs/natpy  (41 docs)
  docs/user-manual.md
  …
mylib 1.2.0  /proj/.venv/lib/natpy/docs/mylib  (3 docs, 1 asset)
  README.md
  guide/intro.md
  img/logo.png
  assets in /proj/.venv/lib/natpy/assets/mylib:
    post/bloom.glsl
  ps5 o3-lto  /proj/.venv/lib/natpy/docs/mylib-ps5-o3-lto  (1 doc)
    platform-notes.md
```

`natpy --list-docs-json` prints the same as one JSON document, for scripts and agents
([cli.md §2](cli.md#2-options)). Both exit 0, or 2 when neither an environment nor natpy's own docs exist.

## 8. Producer setup and publishing

A library project is a `pyproject.toml` like the one in
[`pyproject.toml.example`](../../pyproject.toml.example): `[project]` metadata
with its dependencies, `emit = "library"`, one variant per (target, flavor),
the same `[tool.uv]` block and index. To build and publish by hand:

```bash
natpy --project . --variant ps5-release --emit wheel -o dist     # payload wheel (builds the variant)
natpy --project . --emit umbrella-wheel -o dist                  # the umbrella, last
uv publish --publish-url https://forgejo.example.org/api/packages/my-org/pypi \
           --check-url   https://forgejo.example.org/api/packages/my-org/pypi/simple \
           dist/*.whl
```

Rules the order and the flags follow from:

- **Payloads first, the umbrella last.** Until the umbrella exists no consumer
  can resolve the version, so a half-published release is invisible. Orphan
  payloads from a failed run are harmless.
- **`--check-url`** makes `uv publish` skip a file the registry already has with
  the same hash, so re-running a publish step with the same wheels is safe. The
  registry accepts several files per version and refuses a duplicate file name.
- **A published file is immutable.** Rebuilding a payload yields different bytes
  (§5), which the registry refuses under an existing file name: after a partial
  publish, republish the existing wheels, or release a new version.
- **Versions** of a published release are public PEP 440 and equal the git tag
  (a leading `v` removed), enforced by the CI template (§10); a project that
  takes its version from git (`version-source = "git"`) gets exactly the tag's
  version on a clean tag checkout, and `natpy --require-tag $TAG_NAME …` makes
  natpy itself refuse any other state (a commit past the tag, a dirty tree, no
  tag) before a wheel is written. natpy itself
  rejects a static local `[project].version` when a library variant is
  published, and warns when it packs a local version that came from
  `--lib-version` or from its own version
  ([project-config.md §3.2](project-config.md#32-the-project-table)).

## 9. NatPy itself as wheels

The compiler and the stdlib are distributed with the machinery above, so a
project pins them in `uv.lock` next to its libraries.

**The stdlib** is a NatPy library project of its own:
`runtime/python/natpy_stdlib/pyproject.toml` declares `name = "natpy-stdlib"`
with a dynamic version, `emit = "library"`, `lib-name = "natpy_stdlib"`,
`version-source = "compiler"` (the stdlib is released with the compiler it was
built by), `no-stdlib = true`, `source-paths = ["."]` and `inputs = ["."]`, the
vendored `miniz.c` as an extra source with its include directory, and
`out-dir`/`wheel-dir` under `build/` and `dist/`. Its variants are
`{windows-gnu, windows-msvc, windows-clangcl, macos, ios-arm64, ios-simulator-arm64, web, linux, android-arm64-v8a, android-x86_64, linux-arm64}-{o0, o3-lto, os, os-lto}`
(and the consoles'), of which the unpublished MSVC templates (`windows-msvc`, `xbox-one-msvc`, `xbox-series-msvc`) have
only `o0` and `os` ([library-bundles.md §4a](library-bundles.md)): each platform's
`-o0` variant names the platform's target recipe (`recipe = "macos"`, below) and every other flavor derives from it by
`inherits` (a flavor changes only `optimize` and `lto`; `os` is `optimize = "s"`, optimized for size),
with the targets
`host_triple` produces (`windows-x86_64-gnu`, `windows-x86_64-msvc`, `windows-x86_64-clangcl`,
`macos-universal`, `linux-x86_64`, `linux-arm64`), `debug = false` (the published stdlib has no
`-g`), macOS `ccflags = ["-arch", "x86_64", "-arch", "arm64",
"-mmacosx-version-min=13.3"]` (the deployment floor of the compiler wheel's
`macosx_13_0_universal2` tag), MSVC `vcvars = "x64"`, and Linux arm64 `publish = false`
until an agent exists. Those platform settings are **target recipes**
([project-config.md §4.9 and §12](project-config.md#12-published-recipes)):
`windows-gnu`, `macos`, `linux`, `ios-arm64`, `ios-simulator-arm64`, `android-arm64-v8a`, `android-x86_64` and `web` are published in
the `natpy-stdlib` umbrella wheel (`lib/natpy/recipes/natpy-stdlib.toml`, listed in the marker), so a project builds for
the same target with `recipe = "natpy-stdlib:ios-arm64"` instead of repeating the toolchain, SDK paths, defines and
flags, and the stdlib payloads are built with exactly the recipe the programs that link them use. `windows-clangcl`,
`xbox-common`, `xbox-one` and `xbox-series`, the MSVC recipes `windows-msvc`, `xbox-msvc-common`, `xbox-one-msvc` and
`xbox-series-msvc`, and the templates `linux-arm64`, `ps4`, `ps5`, `windows-gdk-x64` and
`windows-gdk-x64-clang` are private recipes: no payload of theirs is published. Windows desktop
ships with LLVM-mingw only; a team that needs the MSVC ABI on the desktop, or MSVC itself, builds its own payloads from
those recipes (`natpy --project runtime/python/natpy_stdlib --variant windows-clangcl-o0 --emit wheel`) and publishes
them to its own registry. A recipe reads its SDK from an environment variable the consumer defines: `GXDKLatest` (the GDK
installer sets it, with a trailing backslash), `IOS_SDK` and `IOS_SIMULATOR_SDK` (Xcode's default paths when unset). `ios-arm64` and `ios-simulator-arm64` are published too and are built by the macOS leg's
Apple Clang with `-target arm64-apple-ios16.3` (`-simulator` for the Apple-silicon simulator) and the
iPhoneOS or iPhoneSimulator SDK of Xcode (`scons stdlib_wheels` asks `xcrun --sdk iphoneos|iphonesimulator
--show-sdk-path` for the path and hands it over as `IOS_SDK`/`IOS_SIMULATOR_SDK`, unless the environment sets them; the
macOS agent therefore needs a full Xcode, not just the command-line tools): an iOS app
installs `natpy-compiler[ios-arm64]` (or `natpy-compiler[ios-simulator-arm64]`), and `os.popen` fails with `ENOSYS` there as on a console. `xbox-one` and `xbox-series`
are not published (what may be distributed of a console build depends on the platform holder's agreements), but they
are real console builds for a team with the GDK, compiled by clang-cl (Visual Studio's Clang for the MSVC ABI, `lld-link`, `llvm-ar`): they inherit `windows-clangcl` through the private `xbox-common` and add
the GXDK (`GXDKLatest`) include directories, the `WINAPI_FAMILY_GAMES` partition defines, the per-console define
(`_GAMING_XBOX_XBOXONE`, `_GAMING_XBOX_SCARLETT`), the console CPU (`-march=btver2` on One, `-march=znver2` on Series)
and, as `export-ldflags`, the link line any console program needs (`-Wl,/NODEFAULTLIB:...`, the GXDK library
directories and libraries as `-L`/`-l`). The console has no child processes, so `os.pipe` and `os.popen` fail with
`ENOSYS` there. A console game copies their recipes, builds and installs the payload itself
([project-config.md §11.3](project-config.md#113-xbox-gdk-msvc-clexe)) and, like an LLVM-mingw or Apple Clang
program, needs no Visual Studio environment: only Visual Studio's "C++ Clang Compiler for Windows" component and the
GDK. What a consumer's toolchain must match
([library-bundles.md §4a.3](library-bundles.md#4a3-consumer-compatibility-rules)): its MSVC STL may not be older than
the one the payload was built with, and an LTO flavor needs the same LLVM major version (`compat.toolchain`). `web`
(`web-wasm32`, the browser through Emscripten) is published too, with the `no_gc` backend only and no shared twins
([project-config.md §12.3](project-config.md#123-using-a-recipe-another-distribution-published)): the LLVM-mingw leg
builds its payloads with an Emscripten SDK the build fetches into the agent's cache (`builder/emscripten_support.py`;
`EMSDK` names an installed one instead), and a browser program installs `natpy-compiler[web-wasm32]` and runs with `em++` on
`PATH`. The Android payloads are built by the Linux leg with an NDK the build fetches (`builder/ndk_support.py`; `NDK_BIN`
names an installed one instead), one per ABI and flavor, and an app installs `natpy-compiler[android-arm64-v8a]`
([project-config.md §11.2](project-config.md#112-android-ndk)). The other
console targets (PS4, PS5, Windows GDK for PC titles) are templates driven by `${SDK}` variables with `publish = false`, for
their owners to complete. Its `[tool.natpy.ci]` sets the registry URLs of the
Jenkins template. The result is the `natpy-stdlib` umbrella plus one payload per target and flavor,
`natpy-stdlib-windows-x86-64-gnu-o3-lto` for instance, 52 in all: a consumer downloads only what it links.
The
targets also have each flavor's shared twin, `<platform>-<flavor>-shared` with `linkage = "shared"` -- every one but the
browser, Android and the PlayStation templates, frameworks on iOS and DLLs on Xbox -- whose payload is
`natpy-stdlib-<target>-<flavor>-shared` and whose umbrella extra is `<target>-<flavor>-shared`
([shared-libraries.md](shared-libraries.md)); the leg of each target builds them with the static ones.

**The compiler** is a platform wheel (§4.3): `natpy_compiler-V-py3-none-win_amd64.whl`,
`natpy_compiler-V-py3-none-macosx_<minos>_0_universal2.whl` and
`natpy_compiler-V-py3-none-manylinux_<glibc>_x86_64.whl`. It carries the executable,
the mingw runtime DLLs the executable really imports (found by a recursive
`llvm-objdump -p` and intersected with the list in `builder/mingw_support.py`),
`include/{natpy_rt,sgcl,miniz.h}` and the host stdlib (the same tree that
`stage_package_contents` stages for the zip and the dmg). `V` is the PEP 440 form
of the version stamped into the binary. Its metadata requires
`natpy-stdlib==V` and, for every published stdlib extra `e`, provides the extra
`e` that requires `natpy-stdlib[e]==V`; so `natpy-compiler[ps5]` brings the PS5 stdlib.
The host stdlib inside the wheel keeps the compiler usable on its own, outside
any project; a project that installs `natpy-stdlib` payloads gets those first
(§6.3).

On Linux the executable links libstdc++ statically, and the wheel's tag names the newest glibc its symbols need
(`wheel_support.linux_platform_tag`): that of the release's Ubuntu 24.04 machine, 2.39 at most. The stdlib archives ask
the same of the machine that links against them, and also a libstdc++ no older than the GCC 14 headers they were compiled
with; an LTO flavor holds LLVM bitcode, so its link needs Clang 19 or later and `ld.lld`.

The stdlib umbrella therefore provides a target extra per target and a flavor
extra per variant (`natpy-stdlib[ios-arm64-os]`), and the compiler wheel
provides the same set, so `natpy-compiler[ios-arm64-os]` installs the compiler and only
that stdlib payload.

**The package index.** NatPy's wheels are served by an index of its own, <https://pypi.guayacan.studio/simple/>: static pages on
GitHub Pages, written by `tools/package_index.py` from the GitHub releases, where the wheels are. PyPI fits them badly: it
limits how many projects an account creates in a day, and there are 38, and the size of a file, and an extra can only
select other *projects*, never a file of its own (§2.2). A project lists the index once:

```toml
[[tool.uv.index]]
name = "natpy"
url = "https://pypi.guayacan.studio/simple/"
```

Each link carries the wheel's SHA-256, which `uv.lock` records, and the digest of its metadata file (`<wheel>.metadata`,
PEP 658), so resolving downloads no wheel. NatPy's wheels depend only on each other, so `pip` can use the index alone:
`pip install --index-url https://pypi.guayacan.studio/simple/ natpy-compiler`. Not `--extra-index-url`, which lets a
package of the same name on PyPI win.

Packaging a release is described in [packaging.md](packaging.md) and the SCons
side in [`builder/BUILDER.md`](../../builder/BUILDER.md).

## 10. The Jenkins flow

The generic project pipeline is a scripted Jenkins pipeline that is identical in
every NatPy project: a project copies it as its `Jenkinsfile` and edits nothing
in it. It is maintained outside this public repository; this section specifies
what it does, so any CI system can implement the same flow. Its constants are
the id of the registry's service-account credential and the registry's index
name and URLs;
the URLs can be overridden by `index-url` and `publish-url` in `[tool.natpy.ci]`
of `pyproject.toml`, together with the default agent label and the name of the
compiler's dependency group
([project-config.md §4.7](project-config.md#47-toolnatpyci)). It needs the
Pipeline Utility Steps plugin (`readJSON`) and scripted `parallel`.

1. **Plan** (on an agent matching the parameter `NATPY_PLAN_LABEL`, default
   `'windows11 || macos'`): `uv sync --locked --group natpy` (always the
   group `natpy`: the plan is what reports `[tool.natpy.ci] natpy-group`; the
   project's own dependencies come with it, since the umbrellas they are —
   metadata, a marker and recipe files, no extras and so no payloads — carry the
   recipes `--list-variants` reads), then
   `uv run --no-sync natpy --project . --list-variants > plan.json`, read with
   `readJSON`. A project with no variant is an error. On a tag build,
   `TAG_NAME` without its leading `v` must equal `project.version`.
2. **Build:** one `parallel` branch per application variant and per payload (the library variants with the same
   `variants[].dist` are one wheel, which `--emit wheel` on any of them builds whole), on the agent labelled with the
   variant's `ci_label` (else the default label, else the plan agent): `uv sync
   --locked --group <natpy-group> <uv_sync_args>`, then
   - a library: `natpy --project . --variant <v> --emit wheel -o dist` on every
     build and, on a tag when the variant has `publish`, `uv publish
     --publish-url … --check-url … dist/<wheel>` **from that agent**. Payloads
     are hundreds of megabytes: they are never stashed through the controller;
   - an application: `natpy --project . --variant <v>` and `archiveArtifacts` of
     its `output`.
3. **Publish** (tags, for a library project with at least one published
   variant, after every branch has succeeded): on the plan agent,
   `uv sync --locked --group <natpy-group>` (the umbrella reads the recipes the
   project's variants name), `natpy --project . --emit umbrella-wheel -o dist`,
   then `uv publish` of it — **last**.

An agent therefore needs `uv` and the toolchain and SDK of the variants it
runs; credentials come from the Jenkins credential, exposed as the `UV_INDEX_*`
variables of §7 around the `uv sync` steps and as `UV_PUBLISH_*` around the
publish steps only.

**NatPy's own release** (`.github/workflows/release.yml`) applies the same idea to the compiler and the stdlib, with
fixed jobs instead of a plan: Windows (LLVM-mingw) builds the zip, the compiler wheel, the umbrella and the
`windows-x86_64-gnu` and `web-wasm32` payloads; macOS the universal compiler wheel and the macOS and iOS payloads.
Everything passes `python builder/wheel_support.py check-release <tag>` and an installation on clean machines before the
payloads, the `natpy-stdlib` umbrella and the compiler wheels are published, together, as a GitHub release; the package
index (§9) is then written again from every release. Details are in
[packaging.md §5](packaging.md#5-wheels) and [`builder/BUILDER.md`](../../builder/BUILDER.md).

## 11. Operational notes

- **Registry.** NatPy's own wheels are in its package index (§9). A project's libraries go to a registry of its own; a Forgejo PyPI registry takes uploads at `…/pypi` and serves
  the simple index at `…/pypi/simple`. Forgejo documents `twine`; `uv publish
  --check-url` is the specified command and `uvx twine upload` the fallback
  when the registry does not honor it. The registry's size limit must admit the
  largest payload. It serves no PEP 658 metadata, so the first `uv lock` of a
  project may download whole payloads to read their metadata; the lock then
  records the hashes. Metadata 2.4 (PEP 639 `License-Expression`) is what natpy
  writes; a registry that rejects it would need Metadata 2.1 with `License:`.
- **Reproducibility.** See §5 and §8: a published version is final; bump the
  version after a partial publish with rebuilt bytes.
- **Windows path length.** The `uv` cache and
  `.data/data/lib/natpy/bundles/<target>/<lib>-<version>+<flavor>.natpylib/…` can
  exceed 260 characters. natpy's own reads and writes of bundles and wheels go
  through extended-length paths (`extended_path`, `src/driver/long_path.h`), so
  they work at any depth, and the Clang and lld toolchains cope with deep paths.
  `cl.exe` does not: it opens a bundle's headers itself and fails with C1083 on
  a path beyond 259 characters, even with `LongPathsEnabled` on. With MSVC the
  virtual environment must therefore sit at a short path (a short
  `UV_PROJECT_ENVIRONMENT`, or a short project directory); keep `UV_CACHE_DIR`
  short as well.
- **Network shares.** A virtual environment on a share (a Jenkins workspace on SMB, a mapped drive) can reach natpy as
  `\\?\UNC\server\share\...\natpy.exe`. The Win32 API takes `..` literally in an extended-length path, so natpy drops
  the prefix where the plain form works (`without_extended_prefix`, shorter than MAX_PATH) and normalizes every
  candidate path built from its executable's directory lexically (`<dir>\..\lib\natpy\bundles` is looked up as
  `<prefix>\lib\natpy\bundles`). The `cl.exe` path-length limit above still applies to a deep share path.
- **Compiler wheel on Windows.** The mingw runtime DLLs sit in `Scripts/`, which
  is on `PATH` when the environment is active or `uv run` is used. `uv tool
  install natpy-compiler` isolates the tool and may not carry the DLLs: it is not a
  supported way to install the compiler. The headers natpy uses are the
  environment's `include/`, which other installed packages may also populate.
- **macOS.** The wheel tag must match the binary's minimum OS version. A bare
  executable can be code-signed but cannot be stapled with a notarization
  ticket.
- **ABI coupling.** `natpy-stdlib==V` ties each library release to one compiler,
  mirroring the exact `.ntpi` format check; `uv` reports a conflict at
  resolution time instead of the build failing later.
- **Shared libraries.** A static bundle ships static archives only, and a
  library that needs a `.dll`, `.so` or `.dylib` expresses it through
  `export-ldflags` while the consumer provides the file. A shared bundle
  (`linkage = "shared"`) ships its own shared library and the files it loads in
  turn (`runtime-files`) in its slot, and every consumer deploys them beside its
  output ([shared-libraries.md §3b, §3c](shared-libraries.md)).
- **NDA'd targets.** No payload, extra or recipe for a console is published, and the release
  gate refuses one. The repository's console variants are
  `${SDK}`-driven templates with `publish = false`.
- **Linux.** The compiler wheel is for x86_64 and glibc 2.39 or later. An older distribution, musl or an arm64 machine
  builds `natpy` from source; library payloads themselves are platform-independent.

## Open design questions

- **Using installed assets in a consumer's build.** A consumer finds a library's assets at a fixed path or through
  `--list-docs-json`, but its own `pyproject.toml` cannot name them (an interpolation such as
  `${NATPY_ASSETS:mylib}` to copy shaders next to a game's binary); a build step of its own reads them today.

- **Relaxing `natpy-stdlib==V`.** The exact pin ties every library release to
  one compiler version. When the `.ntpi` format version and the ABI epoch are
  unchanged between two compiler versions, a range would let one set of
  published payloads serve both; deciding when that is safe needs the epoch
  rubric of [library-bundles.md §6](library-bundles.md#6-abi--versioning-policy).
- **A dependency that lacks the flavor.** A flavor extra passes itself to every
  NatPy dependency (§4.2), so a library that publishes `o0` and `os` cannot
  depend on one that publishes only `o0` without its own `os` extra being
  incomplete: `uv` only warns, and the consumer's build is what fails. Letting
  the producer name a fallback flavor per dependency, or having the umbrella
  skip the dependency's extra when the dependency's marker does not list the
  flavor (the umbrella is written without the dependency's metadata today),
  would move the error to the producer.
- **PEP 817 wheel variants.** If installers adopt variant-aware wheels, the
  target could be selected by a variant property instead of an extra, replacing
  the umbrella and the payload naming scheme.
- **Per-platform registries for NDA binaries.** Console payloads live on a
  private registry that public consumers cannot reach; how a project mixes the
  public and the private index in one lock, and how credentials reach CI agents
  of a third-party studio, is not designed beyond "a second index".
- **Embedded-source `any` payloads.** An `--embed-source` bundle is
  target-agnostic C++; it could ship as one `py3-none-any` payload without a
  per-target slot, selected by no extra.
- **An older Linux baseline.** Building in a manylinux container would name an older glibc (2.29 is the oldest natpy can,
  [project-layout.md §4](project-layout.md)), if one carries a libstdc++ with `<format>`.
- **Publishing applications.** A binary variant is archived by CI today; a
  wheel carrying an executable (to install games or tools with `uv tool`) has
  no design.
- **Duplicated host stdlib in the compiler wheel.** The compiler wheel embeds
  the host stdlib so it works standalone, and the host's `natpy-stdlib`
  payload carries the same bytes (hundreds of megabytes). The compiler wheel
  could depend on the payload instead, at the cost of a compiler that cannot
  build until it is installed.
- **A stdlib job for non-host targets.** The release workflow builds the payloads of its
  hosts' toolchains only. A stdlib variant with `publish = true` for another target (one
  that needs its SDK on its agent) has no job; the
  release gate (§10) fails rather than publish an umbrella that points at it. A
  job built from the stdlib project's `--list-variants`, like the generic
  template's, would close the gap; today every such variant is a
  `publish = false` template.
- **An explicit index for the payload wheels.** Marking the registry
  `explicit = true` would stop PyPI from ever being asked about a NatPy
  distribution, but `uv` pins only the requirements a project names itself, so
  the payload wheels that an umbrella pulls in transitively would be looked up on
  PyPI alone (§7). Keeping the registry first in the index order is the working
  protection today; a way to pin transitive requirements to an index without
  naming each payload in the consumer would allow the stricter setting.

## See also

- [project-config.md](project-config.md) — `pyproject.toml`, variants and the
  commands that produce the wheels.
- [library-bundles.md](library-bundles.md) — the bundle inside every payload,
  its manifest and the compatibility rules.
- [packaging.md](packaging.md) — the compiler's zip, dmg and wheels, and the
  release pipeline.
- [cli.md](cli.md) — `--emit wheel`, `--emit umbrella-wheel`, `--lib-search`,
  `--venv` and the environment variables.
- [project-layout.md](project-layout.md) — the venv-installed layout natpy
  recognizes and `src/package/`.
- [../05-stdlib/module-resolution.md](../05-stdlib/module-resolution.md) — how
  the stdlib bundle is selected.
- [`pyproject.toml.example`](../../pyproject.toml.example) — a commented
  producer/consumer starting point.
