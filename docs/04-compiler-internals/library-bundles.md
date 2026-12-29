# Precompiled Library Bundles — `.natpylib`

> How one NatPy project ships already-compiled, already-type-checked output
> (`.h` headers, serialized interface metadata, and precompiled
> `.a`/`.lib`/`.dylib`/`.so`/`.bundle` archives) so another NatPy project can
> `import` it, type-check against it, and link it — for one target platform
> or for all of them — **without** the producer's `.py` source and
> **without** re-emitting or recompiling its C++.

This document is the "Phase 9" library-packaging design referenced from
[modules.md §6.6](../03-semantics/modules.md#66---emit-static----emit-shared-library-output).
The standard library itself is an ordinary bundle of this format
([pipeline.md §3](pipeline.md),
[05-stdlib/module-resolution.md](../05-stdlib/module-resolution.md)).
Bundles are built per target by a project's variants
([project-config.md](project-config.md)) and distributed as Python wheels that
`uv` installs ([wheel-distribution.md](wheel-distribution.md)); the bundle is
the same directory in all of those routes.

## 1. One mechanism for the stdlib and for third-party libraries

The stdlib is not special: its `.py` source is built once with
`natpy --emit library --no-stdlib --lib-name natpy_stdlib` into a
`.natpylib` (one per flavor, §4a), and every consuming build registers that
bundle as the **implicit, lowest-priority library root**. There is no
stdlib source root, no per-module stdlib C++ regeneration, no stdlib-specific
archive naming, and no "skip S6/S7 for stdlib modules" branch: a bundle
module is simply an already-resolved, already-compiled import (§5.2). What
makes a general-purpose bundle work is that the producer's `.py` source is
never needed by a consumer — open-source distribution is one case, but for a
commercial engine or SDK vendor, requiring source defeats the point of
"precompiled". That is why `ResolvedInterface` — architected to be
self-contained and cross-module-safe (its own doc comment: *"must not carry a
reference back into this module's own outline AST/frontend types once
published cross-module"*, `interface.h`) — has an on-disk serialization (§5.3).

## 2. What a consumer needs, per the type system's own constraints

Before specifying the format, three facts about NatPy's type system fix
what *must* ship in a bundle, non-negotiably:

- **Classes are real C++ classes with NTI identities**: `isinstance` and
  casts lower to NTI lookups whose tables are computed by templates from
  each class's own declarations (its `natpy_type_id`, `natpy_primary` and
  `natpy_bases`, [runtime-type-info.md](../01-type-system/runtime-type-info.md)),
  and C++ RTTI is never used. A consumer therefore needs the producer's
  actual C++ class declarations (real headers), not just a name/signature
  table — layout, vtable-affecting and NTI declarations must be real C++. A
  base's primary-chain depth is part of that layout: adding a stateful class
  to a chain changes every class below it, as adding a field does.
- **Value types are flat, non-polymorphic structs**
  ([value-vs-reference.md](../01-type-system/value-vs-reference.md)) —
  their field order and size are as ABI-sensitive as a C struct's, with no
  type identity to fall back on if a mismatch occurs silently. See §6 (ABI policy).
- **Generics are real C++ templates, emitted inline in headers only**
  ([generics.md §2, §4](../01-type-system/generics.md): *"C++ templates
  cannot be split across .h/.cpp"*). A bundle saves compilation work for
  **concrete (non-generic) surface**; a generic class or function's body is
  still instantiated and compiled by the consumer, exactly as it would be if
  the generic code were local to the consumer's own project. The exception
  is the instantiations a module names with `@__instantiate__`
  ([cpp-glue.md](cpp-glue.md)): the bundle's archive holds them and its
  header declares them `extern template`, so a consumer emits no out-of-line
  copy of them (the stdlib does this for `list`, `_list_iterator`, their
  abstract bases and `_Generator` of `str`, `int` and `float`).

Given this, the reusable unit a bundle ships per module is: (a) the
module's `ResolvedInterface`, serialized, so a consumer can type-check
without re-parsing/re-resolving source; (b) the module's generated header
(`<module>.h`), which is what actually satisfies (a)'s NTI/layout/generic
requirements at the C++ level; (c) the module's **already-compiled** object
code, in a precompiled archive, so the consumer's own S6/S7 never touch
this module's non-generic bodies again. The bodies of `@__inline__` members are
the exception: they are defined in the header (b), so a consumer compiles them
itself ([cpp-glue.md](cpp-glue.md), `@__inline__`).

## 3. The `.natpylib` bundle format

A `.natpylib` is an ordinary **directory** — no new container format and no
packing/unpacking step, so a consumer reads `interfaces/` and `include/`
files in place. (A single-file zip form for transport is possible later; the
on-disk contract is the directory layout below.) The insight worth borrowing
from formats like the Python wheel is the *internal layout convention and
compatibility-tag naming*: the directory name is
`<name>-<version>+<flavor>.natpylib` (§4a.1).

```
mylib-1.2.0+o0.natpylib/
├── natpylib-manifest.json              # bundle-level metadata, see §4
├── interfaces/                         # one serialized ResolvedInterface per module
│   └── mypkg/shapes.ntpi               #   mirrors the package layout (modules.md §1)
├── include/                            # generated headers -- real class decls +
│   └── mypkg/shapes.h                  #   inline generic template bodies (§2 above)
└── lib/
    ├── macos-universal/gc/libmylib.a
    ├── macos-universal/no_gc/libmylib.a
    ├── macos-universal/no_gc/libextra.a   # a --link-input extra
    ├── ios-arm64/gc/libmylib.a
    ├── windows-x86_64-gnu/gc/libmylib.a
    ├── windows-x86_64-msvc/gc/mylib.lib
    ├── windows-x86_64-msvc/gc/mylib_2.lib  # the second part of a split archive (§5.1)
    ├── linux-x86_64/gc/libmylib.a
    ├── android-arm64-v8a/gc/libmylib.a
    ├── gdk-x64/...          (§7 Phase B: a variant, produced where the SDK exists)
    └── switch-arm64/...     (§7 Phase B: a variant, produced where the SDK exists)
```

- **`interfaces/*.ntpi`** — one file per module, serialized
  `ResolvedInterface` (§5.3). Per-module files (not one bundle-wide blob)
  matter at scale (200+-module projects): a consumer opens just the
  `.ntpi` files its own import graph transitively needs.
- **`include/**/*.h`** — the module's generated header, unchanged from what a
  same-project build already emits at S6a — including a root-level module's
  own `<name>/__init__.h` wrapping (modules.md §1's root-level exception),
  not a bare `<name>.h`. Needed verbatim (not regenerated) because it is the
  actual C++ the precompiled archive was built from, and because it is the
  only vehicle for generic template bodies (§2).
- **`lib/<platform-triple>/<backend>/…`** — precompiled archives. The
  `<backend>` (`gc`/`no_gc`) is the only path axis; the flavor is a property
  of the whole bundle (§4a), not a directory level, and the manifest's
  `targets[].link` names the archives in a slot to link (the bundle's own —
  one, or several parts when `lib.exe` would pass its 4 GiB limit, §5.1 —
  plus `--link-input` extras). `<platform-triple>` is an open-ended
  string (`macos-universal`, `ios-arm64`, `windows-x86_64-gnu`,
  `windows-x86_64-msvc`, `windows-x86_64-clangcl`, `linux-x86_64`, `linux-arm64`, `android-arm64-v8a`, `web-wasm32`, …) — adding a
  new triple later, including the two §7 Phase-B console targets, needs no
  format change, only a new subdirectory a producer build populates (LLVM-mingw
  and native MSVC are not ABI-compatible with each other — different
  name-mangling, exception personality, CRT — so they get distinct triple
  suffixes; each triple's `abi_epoch`, §6, is tracked independently).
  clang-cl (`--windows-toolchain clang-cl`) shares MSVC's ABI but not its LTO
  format, its PCH or its toolset rule, so the two never share a triple: the
  stdlib's consoles `xbox-one` and `xbox-series` are clang-cl's, beside
  `windows-x86_64-clangcl`, and native MSVC's are `windows-x86_64-msvc`,
  `xbox-one-msvc` and `xbox-series-msvc`.
  A static bundle's slot holds archives (`.a`/`.lib`). A `-shared` flavor's slot (§4a.1) holds the shared library
  instead: the `.so`/`.dylib`, or on Windows the `.dll` with its import library (`.lib`, `.dll.a`) and MSVC's `.pdb`
  ([shared-libraries.md](shared-libraries.md)), or on iOS-family targets the `<lib>.framework` directory (§3e there),
  named after the library (`lib<lib>.so`, `<lib>.dll`, ...) and with
  `_no_gc` appended in the `no_gc` slot, whose library differs and may be deployed into the same directory, plus the
  files the library loads in turn (`--runtime-file`, listed in `runtime` too). Its `include/` also holds
  `natpy_<lib>.h`, the C header of the library's entry points.

A bundle holds no documentation or other assets: a library's `docs` and `assets` ship
beside it in its wheels and install under `<venv>/lib/natpy/{docs,assets}/<dist>/`
([wheel-distribution.md §7.1](wheel-distribution.md#71-a-librarys-docs-and-assets)), so
the bundle stays exactly what the build wrote.

## 4. `natpylib-manifest.json`

```json
{
  "schema_version": 3,
  "name": "mylib",
  "version": "1.2.0",
  "flavor": "o3-lto",
  "distribution": "mylib",
  "dependencies": [
    { "name": "otherlib", "version": "2.3.0" }
  ],
  "natpy_compiler_version": "0.9.3",
  "abi_epoch": 10,
  "embeds_source": false,
  "compat": {
    "toolchain": "clang", "toolchain_major": 17,
    "lto": true, "sanitizers": [],
    "std": "c++20", "crt": "libc++"
  },
  "traits": { "opt": "3", "g": false, "refcount_opt": true, "line_directives": true },
  "modules": [
    { "dotted_name": "mypkg.shapes", "fp_iface": "b3:9f1c...e2" }
  ],
  "targets": [
    { "platform": "macos-universal", "backend": "gc",
      "link": ["libmylib.a"] },
    { "platform": "macos-universal", "backend": "no_gc",
      "link": ["libmylib.a", "libextra.a"],
      "ldflags": ["-framework", "Foundation", "-ObjC"],
      "ccflags": ["-target", "arm64-apple-ios16.3", "-isysroot", "${IOS_SDK}"],
      "defines": ["MYLIB_STATIC=1"],
      "include_dirs": ["${IOS_SDK}/usr/include/mylib"] }
  ]
}
```

- `flavor` — the flavor id (§4a.1) the bundle was built as; also the `+<flavor>`
  tag in the directory name.
- `distribution` — *optional.* The PEP 503 name of the Python distribution
  (the umbrella wheel) that carries the bundle, set by `--lib-distribution`
  ([wheel-distribution.md §3](wheel-distribution.md#3-names-and-versions)).
  Absent for a bundle that is not shipped as a wheel.
- `dependencies` — *optional.* The bundles, other than the stdlib, whose modules
  this bundle's modules import: `[{name, version}]`, computed from the modules'
  imports mapped to the bundles that were loaded. A consumer orders searched
  bundles by them (§5.2). A shared bundle also lists the stdlib, and gives each
  entry `headers`, the dependency's `headers_fingerprint` it was compiled against:
  a consumer loading anything else is refused ([shared-libraries.md §3b](shared-libraries.md)).
- `headers_fingerprint` — *shared bundles only.* A hash of the content of the
  bundle's `include/` tree, which the shared libraries linked against it pin.
- `natpy_compiler_version` — natpy's own PEP 440 version when the bundle was
  built. A mismatch with the consuming compiler is a warning for an ordinary
  bundle and an error for a stdlib found through `--lib-search` or a virtual
  environment (§5.2).
- `abi_epoch` — compared with the consuming compiler's before any module is
  trusted; a mismatch is a hard, clear diagnostic, never a silent link-time ODR
  violation (§6). The `.ntpi` format version (§5.3) is the other hard gate.
- `compat` — the properties a consumer must be compatible with to link the
  archives at all (toolchain family/major, LTO, sanitizer set, C++ standard,
  CRT). Enforced by the rules in §4a.3.
- `traits` — descriptive build facts that do **not** gate linking (`opt`,
  `g`, `refcount_opt`, `line_directives`); `g` is deliberately not part of the
  flavor id.
- `modules[].fp_iface` — the module's existing `FP_iface` fingerprint
  (pipeline.md §3), reused verbatim. A consumer holding a locally cached
  copy of the same bundle version gets early cutoff for free.
- `targets[]` — every `(platform, backend)` slot actually present in
  `lib/`, with `link`, the ordered list of archives (relative to the slot) the
  consumer links: the bundle's own archive (or its parts, in order, §5.1) plus
  the `--link-input` / `--native-archive` extras. A slot may also carry `ldflags`: the raw,
  unexpanded export flags (`--export-ldflag`, for example `-framework Foundation`
  or `-ObjC`) that the consumer adds to its link line right after that slot's
  archives, expanding `${NAME}`, `${NAME:-default}` and `$$` from *its own*
  environment (§5.2). It may also carry the compile settings the library exports
  to its consumers' compiles, each key left out when empty: `ccflags` (compiler
  flags, one argument per element), `defines` (`"NAME"` or `"NAME=value"`) and
  `include_dirs`, raw like `ldflags` and expanded the same way in the consumer's
  environment (§5.2). A manifest that carries at least one of these three keys,
  in any slot, is written with `schema_version` 3; every other static manifest is
  written with 2, byte for byte as before the keys existed. A shared bundle's slot
  also lists `runtime`, the files a program loads (the DSO), and `debug`, their
  debug files (an MSVC `.pdb`), both plain file names inside the slot (as are
  `link`'s; a path is refused when the bundle loads); on Windows its
  `defines` carry `NATPY_SHARED_<lib>` (and `NATPY_RT_SHARED` for the stdlib),
  which make the library's headers import. Its `compat` names `"linkage":
  "shared"`, and its manifest is written with `schema_version` 4.
  The consumer's driver checks this list *before* attempting a link, so
  "this bundle has no `ios-arm64` slot" is a clear pre-link diagnostic rather
  than a linker error. A missing slot is a hard error, not a fallback to
  source compilation — a bundle by default carries no `.py`-derived C++ source
  to fall back to (§8, IP protection is the point) — **unless `embeds_source`
  is true** (§5.5), in which case the bundle's embedded `.cpp` is compiled
  directly into the consumer's own build (§5.6).

## 4a. Flavors

A **flavor** is a distinct *build of the same sources*: same modules and
interfaces, different compiled archives. NatPy never nests flavors inside one
bundle; each flavor is its own `.natpylib`.

### 4a.1 Flavor id and bundle naming

`flavor_id(config)` (`src/driver/flavor.{h,cpp}`) derives the id from the
build flags:

```
<opt>[-lto][-<sanitizer>...][-shared]
```

- `<opt>` is one of `o0 o1 o2 o3 os oz` (from `-O`).
- `-lto` is appended when `-flto` is given.
- Each enabled sanitizer (`-fsanitize=address|undefined|thread,...`)
  appends a token — `asan`, `ubsan`, `tsan` — in sorted order, e.g.
  `o0-asan-ubsan`, `o3-lto`.
- `-shared` is appended for `--linkage shared` (shared-libraries.md): `o3-lto-shared`, `o0-asan-shared`.
- `-g` is **not** part of the id (it is recorded in `traits.g`).
- Nor is anything a *file group* sets ([project-config.md §4.8](project-config.md#48-file-groups)): the id
  follows the build's own `-O` and `-flto`, so a project at `-Os` with a few `-O3` files is the `os` flavor.
- Nor are the options that change only how the bundle's own code computes, never its interfaces or its ABI:
  `-fnative-numbers` ([primitives.md §5](../01-type-system/primitives.md)) and `-fno-store-effect-pins`
  ([store-effects.md §3](store-effects.md)). The manifest does not record them either: a consumer neither matches
  nor needs them.

The bundle directory is `<name>-<version>+<flavor>.natpylib`. A version may
itself hold a `+` (a PEP 440 local version such as `1.1.post88+geb61997`), so a
directory name is split at its **last** `+` into `<name>-<version>` and the
flavor, and the former at its first `-` (a name is an identifier; the version
may hold `-`). When a bundle is read, the manifest's `name`, `version` and
`flavor` win over the directory name's. The memory-model
backend (`gc`/`no_gc`) is a slot inside the bundle, not a flavor.
`-fsanitize=<kinds>` is a first-class flag (forwarded to the backend and
folded into the id); `-fsanitize` smuggled through `--cxxflags` or `--ccflags` is
rejected. MSVC supports only `address` (`/fsanitize=address`, compatible with `/MD`
and every `/O` level).

### 4a.2 Producing flavors

A producer build yields the flavor of its own flags; to ship several flavors,
run the producer once per flavor. `--bundle-merge` (§5.4a) only merges
platforms/backends of one flavor, never different flavors.

### 4a.3 Consumer compatibility rules

At link time the consumer checks each bundle's `compat` against its own
configuration; a violation is a hard error naming the offending field:

| Field | Rule |
|-------|------|
| `linkage` | Must match: every bundle of a link, the stdlib included, has the build's linkage ([shared-libraries.md](shared-libraries.md) I4). |
| `lto` | A static bundle with `lto: true` requires the consumer to pass `-flto` on the same toolchain family and major version. A non-LTO bundle links into LTO and non-LTO builds alike. A file group may switch LTO *off* for some files of an LTO build (their objects are native), never *on* in a build that is not LTO: the archive would then hold bitcode while the manifest says `lto: false`. |
| `toolchain` (MSVC) | `toolchain_major` is `19*100 + minor` of `cl` (e.g. 1944). The consumer's toolset must not be older than the bundle's: objects built against newer STL headers reference helpers only the same or a newer toolset's libraries define. |
| `toolchain` (clang-cl) | `toolchain` is `clang` and `toolchain_major` LLVM's major version (the `lto` rule above compares it), and `msvc_stl` records the STL the objects were compiled against: `19*100 + minor` of the `-fms-compatibility-version` the Clang driver derives from the Visual Studio it found (e.g. 1951). The same rule as MSVC's applies to it: the consumer's must not be older. Written only when known, so the other toolchains' manifests are unchanged. `crt` is `md`, as for MSVC. |
| `sanitizers` | The sets must be **equal** (an ASan-built consumer cannot link a non-ASan bundle, nor the reverse). |
| `std` | Must match when both sides recorded one. |
| `crt` | Must match when both sides recorded one. |
| `abi_epoch` / compiler version | Must match exactly (§6). |

Flavors are enforced only at link time: interface-only runs (`--check`, `-c`) need no archive
and skip these checks for the implicit stdlib bundle and for searched bundles (an explicit
`--stdlib-flavor` is always exact, and an explicit `--lib` is checked even by `--check` and `-c`).
A static `--emit library` archives its modules but never links its dependencies, so it loads **every**
dependency interface-only — explicit `--lib` bundles, searched bundles and the stdlib, which
may be of any flavor: no slot, no compatibility check, no source fallback. A shared one links its dependencies like
a program does, so it loads them as a program would. The slot a
bundle is read from is `--target` (default: the host triple) in every build kind, which is what
lets a library for another target be built on any host.

### 4a.4 The stdlib bundle and flavor selection

For an ordinary `--lib` the user names the bundle and the rules in §4a.3
decide whether it links. The **implicit stdlib bundle** is selected
differently: the driver derives the consumer's flavor id with `flavor_id` and
looks it up by name in explicitly named directories (never a search up the
directory tree), the first match winning: a `natpy_stdlib` bundle among the
`--lib-search` / `--venv` directories; `<prefix>/lib/natpy/bundles/<target>/`
when natpy itself is installed in a virtual environment; then the fixed
directory of an install or build tree — `<prefix>/lib/natpy/stdlib/`, or
`<exe>/../stdlib/bundles/` for an SCons dev tree. `--stdlib-flavor <id>`
overrides the derived id. See
[module-resolution.md §2](../05-stdlib/module-resolution.md) for the full
lookup and `--no-stdlib`.

The flavors a release publishes for every published target (Windows with LLVM-mingw, macOS, iOS, the browser) are `o0`, `o3-lto`, `os` and `os-lto` (the last two
optimize for size: `-Os`, `/O1 /Os` on MSVC). The Xbox consoles are compiled by clang-cl, whose ThinLTO archives are
compact bitcode that any lld-link of the same LLVM major links. A release publishes no console, clang-cl or MSVC target; the stdlib project's
MSVC templates (`windows-x86_64-msvc`, `xbox-one-msvc`, `xbox-series-msvc`) declare only `o0` and `os`: an MSVC LTO
archive holds `/GL` objects, the compiler's whole intermediate form, several times the size of native code (gigabytes
for a game), which only the exact MSVC toolset that built them can link. Any flavor can still be built from source; the matrix below is for a stdlib built with `o0` and `o3-lto`, and the
`-O 0` rows also show the default:

| Invocation | Derived flavor | Result |
|------------|----------------|--------|
| `-O 0` | `o0` | links `o0` |
| `-O 0 -g` | `o0` | links `o0` (`-g` is not in the id) |
| `-O 3 -flto` | `o3-lto` | links `o3-lto` |
| `-O 2` | `o2` | hard error: `stdlib flavor 'o2' not found in <dir> (available: o0, o3-lto)` |
| `-O s` (a release's stdlib) | `os` | links `os`; `-O s -flto` links `os-lto` |
| `-O 2 --stdlib-flavor o0` | override `o0` | links `o0` |
| `-O 3 -flto --stdlib-flavor o0` | override `o0` | links (non-LTO bundle into an LTO build) |
| `-O 0 --stdlib-flavor o3-lto` | override `o3-lto` | hard error: `lto` — LTO bundle needs consumer `-flto` |
| `-O 0 -fsanitize=address` | `o0-asan` | hard error: flavor not found (unless that flavor was built) |
| `-O 0 -fsanitize=address --stdlib-flavor o0` | override `o0` | hard error: `sanitizers` sets differ |
| `-O 2 --check` / `-O 2 -c` | `o2`, interface-only | succeeds: exact flavor if present, else any available one; no compat check |
| `-O 2 --emit library …` | `o2`, interface-only | succeeds the same way: a library build links none of its dependencies, so the stdlib may be of any flavor; the bundle produced is `o2` |
| `--no-stdlib --lib mystd.natpylib` | n/a | stdlib not auto-registered; the named bundle supplies it |
| `--no-stdlib --stdlib-flavor o0` | n/a | usage error |
| `--emit library --no-stdlib --lib-name natpy_stdlib …` | `o0` for `-O 0` | builds the stdlib itself |

## 5. Pipeline integration

### 5.1 Producing a bundle

`--emit library` is a value alongside the existing
`--emit binary|static|shared|cpp` (cli.md §2). It requires
`--lib-name <name>` (optional `--lib-version <v>`, default `0.0.0`, and
`--lib-distribution <dist>`) and
treats `-o` as the **parent directory** the bundle directory is created in:
`<parent>/<name>-<version>+<flavor>.natpylib` (§4a.1). It runs the ordinary
S1–S7 pipeline for the project's own modules (nothing about type-checking
or codegen changes) but, after S6/S7 produce each module's header and
object code, additionally:

1. Serializes each module's `ResolvedInterface` to `interfaces/<module>.ntpi`
   (§5.3).
2. Copies each module's generated `<module>.h` into `include/`.
3. Archives the compiled objects — the modules' own and those of every
   `--extra-source` (C, C++, Objective-C and Objective-C++;
   [project-config.md §7](project-config.md#7-native-sources)) — into
   `lib/<target-triple>/<backend>/lib<name>.a` for the invocation's own
   `(target, backend)`; a `.o`/`.obj` `--link-input` joins that archive, and
   each `.a`/`.lib` `--link-input` (and `--native-archive`, its original
   spelling) is copied into the same slot, under its file name (two of one name
   are refused). A shared library — or any other kind of file — is refused: a
   static bundle ships static archives only; a shared one links every input
   into its library and ships the files it loads with `--runtime-file`
   ([shared-libraries.md §3b](shared-libraries.md)). An archive written by `lib.exe`
   (the MSVC family) is **split** when its objects would not fit: `lib.exe`
   refuses an archive whose image passes 4 GiB (`LNK1248`, the COFF archive
   format keeps member offsets in 32 bits), and the `/GL` objects of an MSVC
   LTO build of a large library get there. The objects, in order, are cut into
   consecutive groups of at most 1.5 GiB of object bytes each (an object
   bigger than that alone in its group) and each group becomes one archive:
   `<name>.lib`, `<name>_2.lib`, `<name>_3.lib`, … The limit leaves well over
   half of the 4 GiB to what the image adds to the objects — the member
   headers, the long-name table and the symbol table, which `lib.exe` writes
   twice and which grows with the number of objects and symbols rather than
   with their bytes. The slot's `link` list names every part, in order; the
   linker resolves symbols across all the archives of its command line, so a
   consumer links the parts like any other archives of the slot. Objects that
   fit in one archive still give one archive, named as before, and `ar`/`llvm-ar`
   archives (64-bit offsets) are never split. Writing a slot over one with
   more parts removes the parts it no longer has. The environment variable
   `NATPY_ARCHIVE_SPLIT_BYTES=<n>` (test-only) sets the limit to `n` bytes
   for every archiver, `ar` included — `lib<name>_2.a` is then
   `-l<name>_2` — which is how the split is tested on macOS: ld64 and lld
   resolve across archives in any order, while GNU `ld`, which scans each
   archive once, could miss a reference from an earlier part to a later one.
   One invocation produces **one**
   target/backend slot. A multi-slot bundle is assembled by running the
   producer once per slot and merging the results (§5.4).
4. Writes `natpylib-manifest.json` (§4), recording the flavor id derived
   from the invocation's own flags (§4a.1), the toolchain `compat` actually
   used, the build `traits`, each slot's `link` list and `ldflags`
   (`--export-ldflag`), the `distribution` (`--lib-distribution`) and the
   `dependencies` — the non-stdlib bundles the modules import.

`--target <triple>` selects the platform triple recorded in `lib/` and the
manifest; it defaults to the host triple. `-O`/`-flto`/`-fsanitize=`
select the flavor exactly as they do for a same-project build (cli.md §2);
`--no-gc` selects the backend. The bundles the library depends on are loaded
interface-only (§4a.3): the slot read is the one named by `--target` in every
build kind, and a producer targeting a platform its machine is not needs
neither a slot of its dependencies nor a compatibility check against them.
A project's variants drive these invocations — one per backend, merged by
`--bundle-merge` — and `--emit wheel` packs the result
([project-config.md §6](project-config.md#6-lowering-a-variant),
[wheel-distribution.md](wheel-distribution.md)).

### 5.2 Consuming a bundle

`--lib <bundle.natpylib>` (repeatable) registers a bundle as a **library
root** — a module-search-root kind alongside ordinary source roots.
Priority order (highest first): the project's own `-I` paths and source,
then registered `--lib` bundles in the order given, then the bundles found by
`--lib-search` and `--venv`, then the implicit **stdlib bundle** (§1, §4a.4) —
itself just a library root, registered last so any project module or earlier
bundle shadows a stdlib module by name.

**Searching.** `--lib-search <dir>` (repeatable) registers every
`*.natpylib` directory directly inside `<dir>`; the directory is listed, never
walked upward. `--venv <dir>` is `--lib-search <dir>/lib/natpy/bundles/<target>`
for the effective target (`--target`, else the host triple) — the layout `uv`
produces when it installs payload wheels
([wheel-distribution.md §4.4](wheel-distribution.md#44-the-consumers-virtual-environment)).
The libraries of a build are ordered:

1. every explicit `--lib`, as given;
2. the searched bundles, sorted topologically by their manifests'
   `dependencies` — dependents first, which is the link order — with ties
   broken by name and a cycle an error;
3. the stdlib.

A searched bundle whose name was also given with `--lib` is skipped. Two
versions of one searched name are an error ("stale install; run `uv sync`"); the
same name, version and flavor in two search directories is one bundle, from the
first directory. A `*.natpylib` directory whose manifest cannot be read is
skipped with a warning.
The flavor of a searched bundle is, in order, its own `--lib-flavor <lib>=<id>`,
the global `--lib-flavor <id>`, then the build's own flavor id; interface-only
runs (`--check`, `-c`, `--emit library`) accept any flavor when the wanted one is
absent (the smallest flavor id), every other build lists the flavors that exist.
A dependency a manifest names that is not found is an error that names it and
hints at `uv sync`. Every search problem is a `resolve`-stage diagnostic and ends
the run with exit 1. Explicit `--lib` bundles still precede searched ones: list
dependents first.

Discovery for a library root is fundamentally different from an ordinary
source root: it reads `interfaces/*.ntpi` directly and **never** runs S1
(parse) or S2 (outline) for that module. Deserializing an `.ntpi` produces
a `ResolvedInterface` value that stands in for the entire S1→S4 chain —
S3's import-graph/topo-wave machinery treats a bundle module exactly like
any already-resolved import (pipeline.md §2's wave-0-first ordering), so no
new concurrency design is needed. S6/S7 never run for a bundle module at
all — its C++ was already compiled into `lib/`.

**What is validated.** Before trusting any module from a bundle the driver
checks, as hard errors, the manifest's `abi_epoch` against its own (§6) and the
`.ntpi` format version, which is exact-match (§5.3). A stdlib found through
`--lib-search` or a virtual environment must have the compiler's own PEP 440
version, and have been built by it (its `natpy_compiler_version`), otherwise the
build stops with "align the `natpy` and `natpy-stdlib` pins". Any other bundle
whose `natpy_compiler_version` differs from the compiler's only draws a warning:
the two hard gates above are what protect the consumer, and the
flavor-dependent `compat` rules (§4a.3) apply at link time. The bundle's
`include/` dir is added to the backend's plain include-search path
(`backend_settings.cpp` — the same `-I`/`/I` list used for a
project's own `out_dir`; MSVC included, since it has no quote-only include
mode). This is safe on every backend precisely because a bundle module's
generated header lives at `include/<name>/__init__.h` for a root-level
module (modules.md §1) — never a bare `<name>.h` that could collide with a
real C/C++ standard header name.

At link time the driver selects the slot `lib/<triple>/<backend>/` (the
flavor is a property of the whole bundle, not a path level) and links every
archive the manifest's `targets[].link` list names — the bundle's own
archive (or the parts of a split one, §5.1) plus any `--link-input` /
`--native-archive` extras (e.g. the stdlib's miniz). An archive that is not named `lib*.a` is linked by its full path. The
link line is: the project's module objects, its extra-source objects, its link
inputs, then for each bundle in library order its archives followed by its
slot's export flags (`ldflags`), expanded from the consumer's environment — an
undefined variable, an unterminated `${` or a malformed name is a usage error
(exit 2) naming the bundle (the expansion rules are in
[project-config.md §7](project-config.md#7-native-sources): `${NAME:-default}`
takes its default when `NAME` is undefined or empty, while a plain `${NAME}` set
to the empty string is defined and expands to nothing) — then the user's
`--ldflags`, then the memory-model flags. The slot's compile exports
(`ccflags`, `defines`, `include_dirs`) are expanded the same way, before the first
compile, and applied to every compile of the consumer's own C++ and extra sources
and to its precompiled header: dependencies' settings first, then the consumer's
own, with the ordering, de-duplication and override rules of
[project-config.md §7](project-config.md#7-native-sources). An interface-only
bundle (a library build's dependency, loaded for its headers) keeps them and
loses only its link flags. A
missing triple or backend is a hard build error rather than a fallback to
recompiling from source (per §4's `targets[]` check) unless
`embeds_source` (§5.6).

### 5.3 The `.ntpi` serialization format

New files `src/sema/interface_io.{h,cpp}` implement
`serialize_interface(const ResolvedInterface&) -> std::string` and
`deserialize_interface(std::string_view, DiagnosticSink&) ->
std::optional<ResolvedInterface>`, covering every field of
`ResolvedInterface` and its nested types (`ClassInterface`,
`ResolvedFunction`, `ResolvedParam`, `ResolvedField`, `PropertyInfo`,
`ResolvedEnumMember`, …, all in `src/sema/interface.h`).

This reuses, rather than duplicates, the canonical-serialization logic
`interface.cpp` already has for computing `fp_iface`: the canonical text that today only ever gets hashed
becomes the actual `.ntpi` payload. This has a useful side effect —
`fp_iface` becomes computable by hashing the `.ntpi` bytes directly, so
"the fingerprint" and "the shipped format" can never drift apart the way
two independently-maintained encodings could.

The format carries a leading version integer. **Version 4** adds a trailing
`ResolvedParam::ownership` byte per parameter — the S5.5 borrowed-parameter
summary ([refcount-elision.md](refcount-elision.md)) — so a `--lib` consumer
elides handle traffic at its own call sites into a bundled free function or
`@staticmethod`. **Version 5** adds `ResolvedFunction::is_final`, so a
`--lib` consumer subclassing a bundled (non-`@final`) class is still caught
if it overrides one of that class's `@final` methods — `FunctionSig::
is_final` otherwise never leaves the declaring module's own outline, which a
`--lib` consumer never has (`src/sema/validate.cpp`'s
`check_final_inheritance`). **Version 21** adds
`ResolvedInterface::literal_final_values`, the int/bool `Final` literal
constants a consumer's conditional imports read from a bundled module that
has no outline ([modules.md §9](../03-semantics/modules.md)). **Version 34** adds no field: a fixed tuple parameter's
`ResolvedParam::passing` became `const T&` ([value-vs-reference.md §4a](../01-type-system/value-vs-reference.md)), so
an older interface describes other C++ signatures (the same change moved `abi_epoch` to 7). **Version 33** carries each overload's C++ name suffix
(`ResolvedFunction::cpp_suffix`): an overload whose C++ parameter types may be another overload's is emitted under its
own C++ name, which a consumer calls and takes the address of
([functions-and-calls.md §11a](../03-semantics/functions-and-calls.md)). **Version 27** also carries each `Final` constant's constexpr initializer text (`ResolvedInterface::constexpr_final_var_text`), so a consumer's omitted argument that defaults to the bundle's constant renders its value rather than a `{}` placeholder; an incremental build reloads its reused modules' interfaces through the same format ([pipeline.md §7](pipeline.md)). **Version 26** also carries a class's body-level `type` aliases (`ClassInterface::type_aliases`), so `Cls.AP.member` resolves from a bundle ([type-aliases.md](../03-semantics/type-aliases.md)). **Version 25** also carries a generic alias's right-hand-side AST (`GenericAliasInfo::value`), so `Alias[int]` resolves from a bundle. **Version 24** serializes a parameter's default *expression* (a deep copy of its AST, spans dropped), so a consumer's call that skips a defaulted parameter and passes a later one fills the default from the bundle exactly as it would from source; omitted trailing arguments still take the C++ default arguments of the bundle's exported header (`tests/harness/test_library_bundle_defaults_e2e.py`). The version is **exact-match**: NatPy does not
consume bundles produced by any other compiler version, so there is no
earlier-format read path. Both `ownership` and `is_final` are part of the
canonical text that `fp_iface` hashes, so a change to a bundled function's
borrowed set or final-ness invalidates its importers through the fingerprint
directly, not only through the coarser compiler-version / `abi_epoch` guard
(§6).


### 5.4 Multi-target assembly across machines

A single machine is rarely able to produce every target slot itself (no
Windows box has Xcode, no Linux CI runner has the Apple SDK, GDK/Switch
need their own vendor toolchain entirely) — the realistic build shape is
"run the Phase-A/Phase-B producer step once per machine/toolchain, each
emitting its own single-target `.natpylib`, then merge the results into
one fat bundle." The merge is done by **`natpy --bundle-merge`** (§5.4a below) — an in-binary
mode, so no Python is required on the machine doing the merge (often a CI
orchestrator step, not a build worker); it is the same executable every
producing machine already has. It unions the `lib/` trees, asserts
`interfaces/`/`include/` are byte-identical across inputs (they must be: the
same producer source at the same compiler version, differing only in
`--target`/backend, always resolves to the same `ResolvedInterface`/header
content), and unions `targets[]`.

#### 5.4a `natpy --bundle-merge`

```
natpy --bundle-merge <bundle1.natpylib> <bundle2.natpylib> ... -o <parent dir>
```

A distinct driver mode (like `--clean`): no module discovery, no S1–S7
pipeline runs at all. It merges the platform/backend slots of bundles that
are **one and the same bundle** — identical `name`, `version`, `flavor`,
`compat`, `abi_epoch`, `distribution`, `headers_fingerprint` and `dependencies` (compared as a set),
with byte-identical `interfaces/` and
`include/` (a mismatch is a hard error: the inputs are not the same producer
build). The merged manifest takes its remaining fields (`natpy_compiler_version`,
`traits`, `modules`) from the first input, and is `embeds_source` when any input
is. Bundles of different flavors, or of the same flavor with different
`compat`, are **refused** — each flavor is its own bundle (§4a), never a
slot inside another. The output is
`<parent dir>/<name>-<version>+<flavor>.natpylib`: the union of every
input's `lib/<triple>/<backend>/` subtree and a merged manifest whose
`targets[]` is the union, each slot keeping its own `link`, `ldflags` and compile exports
(`modules[]` is identical across inputs by the
byte-identical-`interfaces/` check). A single input is accepted: project mode
merges even a one-backend variant, so a library variant's `output` directory
always holds the merged bundle. This is how the SCons stdlib build
combines its `gc` and `no_gc` single-backend bundles into one (§4a.4).
Exit codes follow cli.md §4: `0` on success, `2` on a usage error (missing
`-o`, no input), `1` if any input fails validation or the inputs disagree.

### 5.5 Embedded source for unreachable targets

Some Phase-A/Phase-B targets may never be *producible* by the organization
shipping a bundle — no machine with the console SDK, no CI runner for a
given mobile toolchain, or simply "not yet gotten to it." Rather than
leaving that target's slot entirely absent (forcing every consumer
targeting it to fail outright), `--emit library --embed-source` additionally
copies the emitted `.cpp` for every bundled module into `src/<module rel
path>.cpp` (mirroring `interfaces/`/`include/`'s layout) and sets
`embeds_source: true` in the manifest. This is orthogonal to which
`lib/<triple>/...` slots exist — embedded source is target-agnostic
ordinary C++ (NatPy never emits target-specific C++; only the *compiled
object code* is target-specific), so one embed covers every target the
bundle doesn't otherwise carry a precompiled archive for, not one embed
per missing target.

This is a deliberate, explicit opt-in (default off) because it reintroduces
exactly the thing a bundle otherwise avoids — shipping compilable source —
for whichever targets end up needing it; a producer that cares about IP
protection above all leaves it off and simply accepts that consumers must
build every target slot themselves before those consumers can build for it.

### 5.6 Consumer fallback: compiling embedded source

When `load_library_bundle` (§5.2) finds no `lib/<triple>/<backend>/` slot
for the consumer's target and the manifest's `embeds_source` is `true`,
this is no longer the hard error §4 otherwise describes: the bundle is
loaded in **source-fallback mode** for that build. Its modules'
`src/<module>.cpp` files are added directly to the consumer's own S7
compile set (compiled exactly like the consumer's own project modules,
against the bundle's `include/` on the include path) and linked directly
into the consumer's own binary/archive — no separate archive-link step for
that bundle at all. A bundle either has a precompiled slot for the
consumer's `(triple, backend)` (fast path, §5.2) or, if `embeds_source`,
falls back to source for that whole bundle on that build — never a
per-module mix within one bundle.

### 5.7 LTO bundles and toolchain consistency

A bundle built with `-flto` (`compat.lto: true`, flavor `…-lto`, §4a)
contains **LLVM thin-LTO bitcode objects**, not native machine code, and
bitcode is a **compiler-version-coupled** format — which is why `abi_epoch`
(§6) alone is not a sufficient compatibility signal. The manifest therefore
records `compat.toolchain` and `compat.toolchain_major`, and the consumer
enforces (§4a.3): an LTO bundle requires the consumer to pass `-flto` **and**
to use the same toolchain family and major version; a non-LTO bundle links
into LTO and non-LTO consumers alike (native objects are linkable by
either). A consumer that cannot guarantee toolchain parity should use the
bundle's non-LTO flavor, or a source-embedded fallback (§5.5).

**An LTO archive must be usable without the tree that built it.** An MSVC LTO bundle holds `/GL` objects, and an
object compiled with a precompiled header (`/Yu`) keeps a reference to the `.pch`: the consumer's `/LTCG` code
generation opens it again and fails (`C1083`, then `LNK1257`) once the producer's build directory is gone, on
another machine or after a clean. So a library built with MSVC and `-flto` is compiled **without the
precompiled header** (every translation unit parses the runtime prelude, a few hundred milliseconds each); a
binary's own objects keep it, since its build directory exists at its own link. Clang and GCC bitcode objects
carry no such reference. `tests/harness/test_library_bundle_lto_e2e.py` removes the producer's output directory
before the consumer links, on every toolchain. A Visual Studio project (`--emit-vcxproj`) links the same
archives, so an LTO configuration there must use the toolset the bundle was built with as well
([visual-studio.md §9](visual-studio.md#9-known-differences-from-the-classic-build)).

## 6. ABI / versioning policy

No ABI-stability document exists anywhere in `docs/` today, and this design
is the first place NatPy needs one: `object`/`Ref<T>` layout, vtable
layout, and name-mangling can all change between compiler versions, and
value types (§2) have no runtime type identity to catch a mismatch — a
layout-incompatible bundle linked against a mismatched consumer is
silent memory corruption, not a clean failure.

This design introduces **`NATPY_ABI_EPOCH`**, a small integer baked into
both the compiler binary and every bundle's manifest (`abi_epoch` in §4),
bumped only when a change would affect `object`/`Ref<T>`/vtable
layout or C++ name mangling — deliberately **not** bumped for ordinary
feature releases that touch neither (a new stdlib function, a new
diagnostic, a new optimization). The consumer's driver refuses to load a
bundle whose `abi_epoch` doesn't match its own, with a clear diagnostic,
before any linking is attempted.

**Open design question, flagged rather than resolved here:** the exact
rubric for what counts as an epoch-bumping change needs compiler-team
sign-off — e.g., adding a field to `object` unambiguously bumps it; adding
a new stdlib module does not; whether adding a new flavor axis value (a new
optimization token or sanitizer) counts is genuinely unclear and should be
decided when it first comes up rather than speculatively now.

**Epoch history.** The epoch is `10`. `10`: `keys()`, `values()` and `items()` of a dict are bound to `_natpy_keys` and its
siblings, which give views of new classes. `9`: a class's `NatpyDynOps` changed. `8`: more Python names get the `_npy7` suffix (every macro of a supported
toolchain's prelude and the fixed-width C type names,
[mapping-tables.md](../99-codegen-reference/mapping-tables.md#reserved-identifier-mangling)), so a bundle built before
exports `signal.SIGINT` or `str.isascii` under another symbol; and generated code calls `set.natpy_reserve`. `7`: a
fixed tuple parameter is passed as `const T&`. `6`: `array.array` became `@final`, gained the
non-virtual `setitem(int64_t, T)` that `a[i] = v` lowers to, and `bytearray` gained
`setitem(int64_t, int64_t)` -- generated code calls them directly, so a bundle built before the change
lacks the symbols and `array`'s vtable no longer carries its overridable methods.

Each triple tracks its own `abi_epoch` independently, starting at `1`: a
layout-affecting change bumps only the epoch of the triple(s) it actually
affects, not every triple this compiler produces. The open question above
(what counts as an epoch-bumping change at all) applies per-triple under
this scheme.

**Manifest compatibility.** The manifest's `schema_version` is `2` unless a slot
carries one of the compile exports (`ccflags`, `defines`, `include_dirs`, §4),
which makes it `3`, or the bundle is shared, which makes it `4`; bundles without
either are written exactly as before, and
`abi_epoch` and the `.ntpi` format version do not change. Keys are only ever
added. A compiler reads a manifest whose `schema_version` is absent or at most
the newest it knows (4), and refuses a newer one with "written by a newer natpy"
instead of linking a bundle whose exports it would ignore. An *older* compiler
cannot refuse a schema-3 bundle (it read no `schema_version`): it ignores the
keys it does not know, as it ignored `ldflags` and `dependencies` before they
existed, and compiles the consumer without the library's exported settings. What
protects a consumer there is the exact `natpy-stdlib==NV` pin every library
wheel carries, which keeps a library and its consumer on one compiler, and the
`abi_epoch` and `.ntpi` format checks. Exported settings are therefore opt-in per
library, and a library that needs them for correctness should say so in its
documentation rather than rely on silent degradation.

## 7. Platform coverage and phasing

The bundle *format* (§3) is platform-agnostic by construction — an
open-ended `lib/<platform-triple>/…` naming scheme — so adding a new
target never changes the format. NatPy has no per-platform code paths either:
producing content for a triple is a **variant** — the compiler, archiver, flags,
defines and SDK environment that build for it, written once in the project's
`pyproject.toml` ([project-config.md](project-config.md)) and run as
`natpy --variant <name>`. The SCons build's toolchain selection
(`builder/model.py`'s `ToolchainKind`/`TargetPlatform`, resolved via the
`toolchain=`/`target_platform=` SCons `ARGUMENTS` in `builder/scons_main.py`)
is therefore not how a target is added: it only decides which compiler builds
`natpy` itself (Apple Clang on macOS, LLVM-mingw or MSVC on Windows, Linux
clang from `PATH`) and the host's stdlib; every other target, the stdlib
included, is built by invoking `natpy` through a variant.

- **Phase A — this design, public-toolchain targets.** macOS (universal),
  Linux, Windows are already buildable hosts; iOS and Android need only a
  variant (public SDKs — Xcode's iOS SDK, the Android NDK — no access gate)
  and no format work. This document specifies the full
  format and pipeline changes for all five; the accompanying implementation
  slice (§10) proves the mechanism end-to-end on the host platform only
  (typically macOS) — the other four Phase-A platforms are variants and CI
  follow-up work, not format work.
- **Phase B — Xbox GDK, Nintendo Switch, PlayStation.** All require NDA'd
  console SDKs this repository cannot obtain or vendor. Their `lib/gdk-x64/…`
  and `lib/switch-arm64/…` slots are reserved in the naming scheme (§3) so that
  when toolchain access exists, adding them is exactly "write a variant that
  names the SDK's compiler, archiver and environment (`cxx`, `ar`,
  `env-script`, `${SDK}` variables) and run it on a machine that has the SDK" —
  no change to `interface_io.{h,cpp}`, the manifest schema, the driver's
  library-root/link logic or the SCons build. The repository carries these
  variants only as `${SDK}`-driven templates with `publish = false`, and the
  resulting payloads are published to a private registry
  ([wheel-distribution.md](wheel-distribution.md)).
- **Phase C — everything not gated on either of the above.** Distribution
  through `pyproject.toml` and wheels: a library's `[project].dependencies`
  name the NatPy libraries it imports, `uv` installs their bundles per target
  (`uv sync --extra <target>`) and `natpy` finds them in the virtual
  environment with `--venv`/`--lib-search`, replacing a hand-listed `--lib`
  for every transitive bundle ([wheel-distribution.md](wheel-distribution.md)).
  `--lib` stays the explicit surface for a bundle that is not a wheel. The
  planned `-shared` flavors (§3/§9) belong here too.
  (The per-flavor matrix is not part of this phase: it is implemented as
  derived flavor ids, §4a — one bundle per flavor.)

## 8. Deliberate non-goals

- **No source fallback by default.** A bundle without embedded source is
  still the default (IP protection is the reason a producer chooses this
  format over simply distributing source); a missing target/flavor is a
  hard error (§4) unless the producer explicitly opted into `--embed-source`
  (§5.5) — never a silent, unconditional recompile.
- **No cross-bundle ABI negotiation.** A consumer either matches a bundle's
  `abi_epoch` exactly or the load is refused (§6) — no attempt at
  partial/best-effort compatibility across epochs.
- **Generics are not precompiled.** Restated from §2: this is inherent to
  real C++ templates, not a limitation this design tries to work around.

## 9. Open design questions

- **ABI-epoch bump rubric.** See §6 — needs explicit compiler-team policy,
  not resolved here.
- **Bundle signing/provenance.** Distributing precompiled binaries across
  organizational boundaries (a third-party SDK vendor's `.natpylib`) may
  eventually want a signature/checksum manifest entry; not designed here,
  no v1 commitment. A wheel's `RECORD` hashes and the hashes pinned in
  `uv.lock` protect a bundle in transit, not the identity of whoever built it.
- **Toolchain compatibility beyond family + major version.** `compat`
  (§4) records the producer's toolchain family and major version, which is
  what an LTO bundle's bitcode needs (§5.7); finer-grained gating (minor
  versions, Apple-clang versus upstream-LLVM version numbering) is not
  modelled.

## 10. Implementation status

- **Implemented:** `.ntpi` serialize/deserialize
  (`src/sema/interface_io.{h,cpp}`) for every `ResolvedInterface` field;
  `--emit library` producing a single-target `.natpylib` directory for the
  host platform, named and tagged by the flavor derived from the producer's
  flags (§4a); `--lib` registering a bundle as a library root, consumed
  end-to-end (type-check + link) without the producer's `.py` source
  present; manifest v2 with `compat`/`traits` and the consumer-side
  compatibility checks (§4a.3); `-fsanitize=` as a flavor axis;
  `--native-archive`; `natpy --bundle-merge` (§5.4a); `--embed-source`
  (§5.5) and the consumer's source-fallback compile path (§5.6); a
  library that itself imports another bundle via `--lib` and is built with
  `--emit library`; a final consumer registering two bundles at once, one
  of which is only reachable through the other's re-exported types; and the
  stdlib itself as the implicit bundle (§1, §4a.4).
- **Implemented with project mode and wheels:** project mode
  ([project-config.md](project-config.md)) and wheel distribution
  ([wheel-distribution.md](wheel-distribution.md)); `--lib-search`, `--venv`
  and `--lib-flavor` with the library order and stdlib precedence of §5.2;
  the manifest's `distribution`, `dependencies`, `targets[].ldflags`,
  `targets[].ccflags`/`defines`/`include_dirs` (schema 3) and
  PEP 440 `natpy_compiler_version` (§4), the last compared with a warning for
  an ordinary bundle and an error for a searched stdlib (§5.2); extra native
  sources (C, C++, Objective-C, Objective-C++), `--link-input` and export flags
  (§5.1, §5.2); loading a library build's dependencies interface-only, with the
  slot target taken from `--target` in every build kind (§4a.3); the
  last-`+` split of bundle directory names (§4a.1); and the split of a
  `lib.exe` archive that would pass 4 GiB into several (§5.1).
- **Not implemented (follow-up work):** every platform triple beyond the
  host as a shipped bundle (the format reserves them, §3/§7; each is a
  variant) and all of Phase B, which needs the SDKs. The merge is only
  exercised across backends of the host target until a second target is
  produced.
- **Tested:** `.ntpi` round-trip
  (`tests/unit/interface_io_roundtrip_test.cpp`, CTest-registered), the
  full produce/consume mechanism without producer source present
  (`tests/harness/test_library_bundle_e2e.py`), generic bodies re-instantiating
  on the consumer side per §2
  (`tests/harness/test_library_bundle_generics_kwonly_e2e.py`), flavor naming,
  manifest content and compatibility errors
  (`tests/harness/test_library_bundle_flavors_e2e.py`), defaulted-parameter
  calls through a bundle (`tests/harness/test_library_bundle_defaults_e2e.py`),
  and the stdlib as a bundle (`tests/harness/test_stdlib_bundle_e2e.py`); the
  search, manifest, packaging and project-model units by
  `tests/unit/{bundle_search,driver_bundles,package,pyproject,project_run,cli_args,backend_process}_test.cpp`,
  and project mode, wheels and venv consumption end to end by
  `tests/harness/test_project_mode_e2e.py` — see
  [testing.md §8](testing.md#8-library-bundle-round-trip) for all scripts.

## See also

- [pipeline.md](pipeline.md) §3 — the stdlib-as-bundle build/consume flow
  this format carries, and the still-unimplemented local cache store (§7/7a)
  a bundle's `.ntpi` persistence overlaps with.
- [../05-stdlib/module-resolution.md](../05-stdlib/module-resolution.md) —
  how the stdlib bundle is registered as the implicit, lowest-priority
  library root and how its flavor is selected.
- [../03-semantics/modules.md](../03-semantics/modules.md) §6.6 — the
  `--emit static`/`--emit shared` library-output baseline this format
  builds on, and the original "Phase 9" placeholder this document resolves.
- [cli.md](cli.md) — `--emit`, `-O`/`-flto`/`--no-gc` flavor/backend
  selection this design's `--emit library`/`--lib` extend, and the
  `--lib-search`/`--venv`/`--link-input` flags.
- [project-config.md](project-config.md) — how a project's `pyproject.toml`
  variants produce the per-target bundles of §3 and §5.1.
- [wheel-distribution.md](wheel-distribution.md) — how bundles travel as
  `py3-none-any` wheels and reach a consumer's virtual environment.
- [../01-type-system/generics.md](../01-type-system/generics.md) — why
  generic bodies must ship as header source, not precompiled objects.
- [../01-type-system/classes-inheritance.md](../01-type-system/classes-inheritance.md),
  [../01-type-system/value-vs-reference.md](../01-type-system/value-vs-reference.md) —
  the NTI/layout constraints behind §2 and §6.
