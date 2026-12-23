# Stdlib module resolution

> How the stdlib reaches a build: as an ordinary `.natpylib` library bundle,
> registered as the implicit, lowest-priority library root.

Stdlib types that need to bridge into hand-written C++ storage primitives do
so via the class-body-level `__emit_cpp__` primitive — see
[`../04-compiler-internals/cpp-glue.md`](../04-compiler-internals/cpp-glue.md).

## 1. The stdlib source and the stdlib bundle

The stdlib's source lives at `runtime/python/natpy_stdlib/` — a sibling to,
but distinct from, the existing `runtime/python/natpy/__init__.py` CPython
compatibility shim. The distinction matters:

- `runtime/python/natpy/__init__.py` is **not** compiled by `natpy`. It
  exists only so that the same `.py` fixture can run correctly under a host
  CPython (the differential-testing oracle), per
  [testing.md](../04-compiler-internals/testing.md). The compiler recognizes
  the module name `natpy` as a no-op import (see §3 below) and never emits a
  translation unit for it.
- `runtime/python/natpy_stdlib/` **is** compiled by `natpy`, exactly like any
  project module, but **once, ahead of time, into a bundle**:

  ```
  natpy --emit library --no-stdlib --lib-name natpy_stdlib --lib-version <natpy version> \
        [flavor flags] [--no-gc] --native-archive <libnatpy_miniz.a> \
        -I runtime/python/natpy_stdlib runtime/python/natpy_stdlib -o <parent dir>
  ```

  The SCons build (`builder/scons_main.py`, `builder/stdlib_support.py`) runs
  this once per memory-model backend (`gc`, `no_gc`) and merges the two with
  `natpy --bundle-merge` into one bundle per build-mode flavor,
  `build/scons/<cache_key>/stdlib/bundles/natpy_stdlib-<natpy version>+<flavor>.natpylib`
  (alias `stdlib` / `stdlib_bundle`). A build tree holds the flavor of its
  own mode: `local_debug` (`-O 0 -g`) and `testing` (`-O 0
  --no-line-directives`) produce `o0`; `retail` (`-O 3 -flto`) produces
  `o3-lto`. Any other flavor is produced by invoking `natpy` directly with
  the corresponding flags. A release publishes `o0`, `o3-lto`, `os` and `os-lto` for every
  target (the last two optimize for size, `-O s`). The miniz archive the `zlib` module needs ships in
  the bundle's slot and is linked through the manifest's `link` list.

The bundle format, flavor ids and compatibility rules are specified in
[library-bundles.md](../04-compiler-internals/library-bundles.md) (§3, §4a).
The stdlib is the one instance of that format the compiler registers on its
own. Its module headers follow the ordinary layout (modules.md §1): a
root-level module such as `builtins` or `string` is `builtins/__init__.h`,
a nested one such as `os.path` is a plain leaf `os/path.h`.

## 2. Default registration as an implicit library root

`natpy` always registers the stdlib bundle as an **implicit,
lowest-priority** library root — after every explicit `--lib` bundle and every
bundle found through `--lib-search` / `--venv`, all of which sit after the
project's own `-I` / source paths (a project file's `source-paths` are the same
thing, [project-config.md](../04-compiler-internals/project-config.md)). This
mirrors how a C++ toolchain's
standard-library include path is searched last, and lets a project (or
another bundle) shadow a stdlib module by name on purpose: when a project
module has the same dotted name as a bundled one, the project's interface
replaces the bundle's. Among the project's own roots the earliest one that has the
module wins ([cli.md §1](../04-compiler-internals/cli.md#1-synopsis)).

```
$ natpy --check -I src/ --lib engine.natpylib --venv .venv mypackage/main.py
# Resolution order:
#   1. src/                          (project source, explicit -I)
#   2. engine.natpylib               (explicit --lib, in the order given)
#   3. .venv/lib/natpy/bundles/<target>/*.natpylib
#                                    (--lib-search / --venv, dependents first)
#   4. natpy_stdlib bundle           (implicit, always last)
```

Because the bundle carries serialized interfaces (`.ntpi`) and compiled
archives, a build never parses, outlines, resolves, emits or compiles a
stdlib module: S1/S2 are skipped for them and S6/S7 never run. Only the
project's own modules are emitted and compiled.

### 2.1 Where the bundle is found and which flavor is used

The bundle is looked up **by name in explicitly named directories** — never by
walking up the directory tree. The sources, in precedence order (the first that
has the wanted bundle wins):

1. none, with `--no-stdlib`;
2. a `natpy_stdlib` bundle among the `--lib-search` / `--venv` directories —
   what a project's virtual environment holds after `uv` installs the
   `natpy-stdlib` payload wheel of the build's target
   ([wheel-distribution.md §6.3](../04-compiler-internals/wheel-distribution.md#63-the-stdlib));
3. `<prefix>/lib/natpy/bundles/<target>/` when natpy is itself installed in a
   virtual environment (the prefix holds a `pyvenv.cfg`);
4. the fixed directory: `<prefix>/lib/natpy/stdlib/` for an installed natpy,
   `<exe>/../stdlib/bundles/` in an SCons dev tree
   (`resolve_stdlib_bundle_root`, `src/driver/driver.cpp`).

The install prefix is recognized by `include/natpy_rt/object.h`
([project-layout.md §4a](../04-compiler-internals/project-layout.md)). A stdlib
taken from 2 or 3 must have the compiler's own PEP 440 version and have been
built by it (its manifest's `natpy_compiler_version`), otherwise the build stops
with "align the `natpy` and `natpy-stdlib` pins"; two versions of the stdlib in
one such place are an error too ("stale install; run `uv sync`"). The stdlib and
the compiler are released together, and the `.ntpi` format and `abi_epoch` checks
([library-bundles.md §5.2](../04-compiler-internals/library-bundles.md#52-consuming-a-bundle))
remain the hard gates for every bundle. Which source supplies the bundle is
decided per flavor: the first source that holds the wanted flavor wins. "Never a
filesystem search" holds for all four sources: a search directory is listed, not
walked upward. The one upward search natpy performs is for the *project file*
([project-config.md §2](../04-compiler-internals/project-config.md#2-activation-and-discovery)),
which is not a resource of the compiler.

The flavor is derived from the consumer's own flags by `flavor_id`
(library-bundles.md §4a.1): `<opt>[-lto][-<sanitizer>...]`, with `-g` not
part of the id. `--stdlib-flavor <id>` overrides the derived id. A missing
flavor is a **hard error** listing what is available:

```
stdlib flavor 'o2' not found in <dir> (available: o0, o3-lto). Use --stdlib-flavor <id> or --no-stdlib --lib <bundle>.
```

The found bundle is then subject to the compatibility rules of
library-bundles.md §4a.3 (LTO, sanitizer set, `std`, `crt`).

**Interface-only runs** (`--check`, `-c` / `--emit cpp`, and `--emit library`,
which archives its own modules but links none of its dependencies) need no
archive, so they use the exact flavor if present, else any available one (the
smallest flavor id), and skip the compatibility check. Everything else (binary,
static, shared) is strict. `-c` emits only the project's own
modules; it does not regenerate the stdlib.

### 2.2 `--no-stdlib`

`--no-stdlib` means "do not auto-register the stdlib bundle" (mirroring
`-nostdinc`). It is needed to build the stdlib itself (the producer cannot
import its own output) and to supply a custom stdlib bundle through `--lib`.
`--stdlib-flavor` together with `--no-stdlib` is a usage error. The flag is
tracked on its own in `src/cli/args.h`, not folded into any path vector. With
`--no-stdlib` a `natpy_stdlib` bundle sitting in a `--lib-search` / `--venv`
directory is not registered either: only an explicit `--lib` supplies one.

A project may also register any number of explicit bundles via
`--lib <bundle.natpylib>`, or whole directories of them via `--lib-search` /
`--venv` — see
[../04-compiler-internals/library-bundles.md](../04-compiler-internals/library-bundles.md).


## 3. Whitelist interaction — deliberately not the same mechanism

`src/frontend/outline.cpp` has an existing `is_recognized_external_module()`
whitelist:

```cpp
bool is_recognized_external_module(const std::string& module) {
    return module == "__future__" || module == "dataclasses" ||
           module == "natpy" || module == "types" || module == "collections" ||
           module == "enum" || module == "copy" || /* cython.* ... */;
}
```

This whitelist means: "this import carries no NatPy semantics of its own —
never emit a graph edge, never expect a translation unit." It exists for
modules whose only observable effect is that the compiler recognizes certain
*symbols* by literal name elsewhere (`@dataclass`, `value_type`,
`deepcopy`), not because the module has real compiled content. `typing` and
`abc` are **real compiled modules**, not whitelist entries (`typing`
re-exports the `builtins` collection ABCs and declares the compile-time
markers as placeholders; `abc` declares a real `class ABC`) — the marker
*semantics* still come from `sema/types.cpp` bare-name special cases, but the
modules themselves resolve, compile, and link like any other.

**Stdlib modules are the opposite case: they are real modules that need
genuine compilation.** `import collections` or `from itertools import chain`
must resolve exactly like any other project import — a real `ImportDecl`, a
real import-graph edge, a real `#include`. Recommendation, stated explicitly
so it isn't confused with the whitelist above: **do not add stdlib module
names to `is_recognized_external_module()`.** Once the stdlib bundle is
registered as a (low-priority) library root per §2, ordinary module
resolution already does the right thing — no special-casing needed here at
all. The whitelist stays exactly as small as it is today.

## 4. Backend discoverability of compiled stdlib output

A consumer build adds the bundle's `include/` directory to the backend's
plain include-search path (`-I` / `/I` on MSVC) and links the archives the
manifest's `targets[].link` list names for the build's `(platform, backend)`
slot — the bundle's own archive plus the bundled miniz archive. The stdlib's
C++ is never re-emitted into the project's output tree and its `.cpp`s are
never recompiled.

Plain `-I`, not a quote-only mechanism: several stdlib module *names*
collide with C headers (`string`, `math`, `types`), but every one of them is
root-level, so each is emitted wrapped in its own `<mod>/__init__.h`
directory (modules.md §1) — no file literally named `string.h`/`math.h`
exists under the bundle's `include/` to begin with, so `-I` can't shadow the
real `<string.h>`/`<math.h>` for libc++'s angle-bracket includes the way a
flat layout would have. This is also why the project's own emitted output
tree (`out_dir`) is on the same plain list — see driver.cpp's
`req.include_dirs` construction.

There is no source fallback: a build whose stdlib bundle or flavor is
missing fails with the error in §2.1 rather than recompiling the stdlib in
place. The stdlib bundle's PCH-related inputs are only the runtime prelude
(`natpy_rt/natpy.h`); there is no whole-stdlib umbrella header.

## 5. The implicit `builtins` import (S2.5)

`builtins` is the one stdlib module every other module imports implicitly,
with no explicit `import` statement required — matching CPython's own
"builtins is always in scope" behavior. This is a distinct mechanism from
the whitelist in §3 (`builtins` is a real, compiled module, not a no-op)
and the implicit-import synthesis this section describes (this puts
ordinary top-level names in scope, not builtin-type dot-methods): a
driver-level step, S2.5, runs after
outlining (S2) and before import-graph construction (S3), synthesizing a
`from builtins import <name>` edge into every other module's own import list
for each of `builtins`' top-level names the importing module doesn't already
shadow. When `builtins` is not a source module of the build (the normal
case), those names are taken from the bundle's serialized `ResolvedInterface`. See [builtins.md §1](builtins.md#1-the-implicit-import-mechanism)
for the full contract.

## Open design questions

(none remaining in this document)

## See also

- [overview.md](overview.md) — the "NatPy-Python first" design principle
  this stdlib layer exists to support.
- [scope-triage.md](scope-triage.md) — the per-type/per-module decision
  record for what lives in this layer.
- [builtins.md](builtins.md) — the module §5's implicit-import mechanism
  puts in scope everywhere.
- [`../04-compiler-internals/cpp-glue.md`](../04-compiler-internals/cpp-glue.md) —
  the `__emit_cpp__` / `@__cpp_include__` primitives that let stdlib Python
  bridge into hand-written C++ storage.
- [../04-compiler-internals/cli.md](../04-compiler-internals/cli.md) —
  `--no-stdlib`, `--stdlib-flavor` and the implicit stdlib bundle.
- [../04-compiler-internals/pipeline.md](../04-compiler-internals/pipeline.md) —
  S2/S3/S4 stage definitions this module-resolution step plugs into.
- [../04-compiler-internals/library-bundles.md](../04-compiler-internals/library-bundles.md) —
  the bundle format (§3), manifest, flavors and compatibility rules (§4a) the
  stdlib bundle is an instance of; explicit bundles register via `--lib`, and
  searched ones via `--lib-search`/`--venv`.
- [../04-compiler-internals/wheel-distribution.md](../04-compiler-internals/wheel-distribution.md) —
  the stdlib as per-target `natpy-stdlib` wheels and the virtual-environment
  layout natpy searches.
- [../04-compiler-internals/project-config.md](../04-compiler-internals/project-config.md) —
  `pyproject.toml` variants, and the virtual-environment discovery behind
  `--venv`.
