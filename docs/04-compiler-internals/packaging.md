# Packaging — Distributable macOS and Windows Releases

> How a tagged release turns into a `natpy` archive someone can download,
> unpack, and run without a source checkout or a from-scratch build — and into
> Python wheels (the compiler per host platform, the stdlib per target) that
> `uv` installs into a project's virtual environment (§5).

This build has no `cmake --install`-equivalent install-tree step of its own
(see [project-layout.md](project-layout.md) §3–4): `scons package` — an
opt-in `env.Alias`, never part of `env.Default()` — stages a package
directly from this SCons build's own output paths
(`builder/packaging_support.py::stage_package_contents()` against
`NativeBuildPlan`) and wraps it for the platform's distribution conventions,
writing the result under `dist/` for `Jenkinsfile`'s `archiveArtifacts`.
Build it with `scons stdlib` (or a plain `scons -j8`, which
builds `natpy` but not the stdlib bundle) followed by `scons
package`; an explicit `version=<string>` `ARGUMENTS` override names the
output, otherwise `git describe --tags --always --dirty` is used, falling
back to the literal `"dev"` when git itself is unavailable. `wheel=1`
additionally writes the compiler wheel, and the `stdlib_wheels` and
`stdlib_umbrella_wheel` aliases write the stdlib's wheels (§5).

## 1. What ships

Both platforms package the same staged tree:

| Path | Contents |
|---|---|
| `bin/natpy(.exe)` | the compiler |
| `include/` | runtime headers (`natpy_rt/`), vendored `sgcl/`, `miniz.h` |
| `lib/natpy/docs/natpy/` | NatPy's user manual and spec: `docs/` with the repository files it links to (`README.md`, `AGENTS.md`, `LICENSE`, `pyproject.toml.example`, `builder/BUILDER.md`) at their relative places, where `natpy --list-docs` finds them ([wheel-distribution.md §7.1](wheel-distribution.md#71-a-librarys-docs-and-assets)); staging fails on a relative link that would leave the tree (`stage_natpy_docs`, `builder/wheel_support.py`) |
| `lib/natpy/stdlib/` | the stdlib as ordinary `.natpylib` bundles, one `natpy_stdlib-<version>+<flavor>.natpylib` directory per flavor, each holding its generated headers, serialized interfaces and the per-backend (`gc`/`no_gc`) archives, the vendored miniz archive included ([library-bundles.md](library-bundles.md) §3, §4a). A plain `scons package` ships the flavor of its own build mode and its `-shared` twin, so the installed `natpy --linkage shared` works as in the build tree ([shared-libraries.md §3c](shared-libraries.md)) (host-architecture only); `scons package universal=1` (macOS only) produces arm64+x86_64 fat archives instead (§2 below). Other flavors are produced by invoking `natpy --emit library` directly. |

There is no `include/natpy_stdlib/`, no umbrella header and no
`share/natpy/python/natpy_stdlib/`: the stdlib's `.py` sources are not
shipped, since a consumer needs only the bundle's interfaces and archives.

On macOS this whole tree is staged under a real `NatPy.app/Contents/Resources/`
(with `bin/natpy` moved to `Contents/MacOS/natpy` and an `Info.plist`
written alongside it — §2 below); on Windows it stays a flat tree with no
bundle wrapper.

`include/natpy_rt/object.h` is what `driver.cpp`'s
`resolve_install_prefix()` probes to recognize a directory as a real natpy
install — a real runtime header rather than a marker file, so a packaged
`natpy` locates its own resources on every platform. The stdlib bundle
directory is then found at the fixed `<prefix>/lib/natpy/stdlib/`
(project-layout.md §4a).

Deliberately narrower than the previous CMake-based install tree in one
remaining way: no `tools/natpy_ast_dump.py` copy (the `--ast-bridge python`
fallback helper script). Not silently dropped — a candidate to add later if
a packaged `natpy` actually needs it; see `builder/BUILDER.md`'s "Packaging"
section.

`natpy` resolves all of these relative to its own executable path at runtime
(`resolve_install_prefix` and friends in `src/driver/driver.cpp`), so the
tree is fully relocatable — download it anywhere and it finds its own
resources without an installer.

### First-run bootstrap into `$HOME`

A packaged/installed `natpy` doesn't read `include/` and `lib/natpy/`
directly from wherever it was installed. Once installed for
real — an `.app` copied into `/Applications`, a package manager's
read-only install location — that tree may not be writable by a standard
user, and `natpy` has no business writing into it anyway (see §2's note on
signed bundles). So the first time `natpy` runs from an installed/packaged
location, `bootstrap_home_prefix` (`driver.cpp`) copies those
directories once into a per-user cache that's guaranteed writable:

- macOS: `~/Library/Caches/co.skivent.natpy/stdlib/<stdlib_version>/`
  (`co.skivent.natpy` is `builder/packaging_support.py`'s `MACOS_BUNDLE_ID`)
- Windows: `%LOCALAPPDATA%\Skivent\NatPy\Cache\stdlib\<stdlib_version>\`
  (falling back to `%USERPROFILE%\AppData\Local`, then `%APPDATA%`, as the
  base if `LOCALAPPDATA` isn't set)
- other POSIX (Linux): `$XDG_CACHE_HOME/co.skivent.natpy/stdlib/<stdlib_version>/`,
  or `~/.cache/co.skivent.natpy/stdlib/<stdlib_version>/` if `XDG_CACHE_HOME`
  isn't set

keyed by the embedded stdlib version (a git commit hash) so a `natpy`
upgrade gets a fresh copy rather than silently reusing a stale one. Every
subsequent stdlib/runtime lookup reads from that cache instead of the
original install location; a `.complete` marker file makes the copy a
no-op after the first run. If no home directory is available, or the copy
fails for any reason, this falls back to the original (unbootstrapped)
resolution unchanged — it's a strictly-better path when available, never a
new hard requirement, and dev builds (which have no resolved install
prefix at all) are untouched by it.

The copy is limited to natpy's own subtrees (`include/natpy_rt`,
`include/sgcl`, `include/miniz.h`, `lib/natpy/stdlib` and `share/natpy`), and it
is skipped altogether when the prefix is a virtual environment (it holds a
`pyvenv.cfg`): a `natpy` installed from its wheel reads its runtime in place,
and copying the environment would drag `site-packages` and every installed
bundle into the cache ([project-layout.md §4a](project-layout.md#4a-resource-layout--how-natpy-finds-its-own-files)).

Against a read-only install tree (a real installed `.app`/package may not
be user-writable), the copy must create destination directories with their
own fresh, writable permissions rather than via `std::filesystem::copy`'s
recursive mode, which copies the *source* directory's permission bits onto
the destination — a read-only source would produce read-only destinations
too, and the copy would fail partway through populating them.
`copy_tree_writable` sidesteps this by walking the tree manually.

## 2. macOS: a signed + notarized `.app` in a `.dmg`, optionally universal

`scons package target_platform=macos-desktop`
(`builder/packaging_support.py::build_macos_dmg()`) wraps a real `NatPy.app`
bundle in a `.dmg` disk image, running a bundle/codesign/notarize/staple
pipeline on top of this build's native staging:

1. `build_macos_app_bundle()` stages the §1 tree into
   `NatPy.app/Contents/Resources/` (via the same `stage_package_contents()`
   every platform uses), moves the executable to
   `Contents/MacOS/natpy`, and writes an `Info.plist`
   (`CFBundleIdentifier` `co.skivent.natpy` — the same identifier
   `bootstrap_home_prefix`'s cache-directory convention above assumes).
2. If `SIGNING_IDENTITY` is set in the environment (a `Developer ID
   Application: ...` identity string), `codesign_macos_app()` signs the
   bundle with the hardened runtime (`codesign --deep --force --sign
   <identity> --timestamp --options runtime`) and verifies the signature.
   Unset: the bundle ships unsigned (local/dev use — Gatekeeper will refuse
   to open it elsewhere without an override).
3. If also `APPLE_NOTARY_USR`/`APPLE_NOTARY_PSW`/`APPLE_NOTARY_ID` are all
   set (and `NATPY_SKIP_NOTARIZE` isn't `1`), `notarize_and_staple_macos_app()`
   submits the bundle to Apple's notary service
   (`xcrun notarytool submit --wait`) and staples the resulting ticket
   (`xcrun stapler staple`), so Gatekeeper can verify it offline on an end
   user's machine with no network round-trip. Any subset missing: signed but
   not notarized, logged plainly rather than failing the build.
4. `hdiutil create -volname <name> -srcfolder <NatPy.app> -ov -format UDZO
   <out>.dmg` wraps the (optionally signed/notarized) bundle into
   `dist/natpy-<version>-macos-<arch|universal>.dmg`.

These four env vars are exactly what the Jenkinsfile's `MacOS` stage already
binds (`SIGNING_IDENTITY`, `APPLE_NOTARY_USR`/`_PSW` from the
`apple_notary` credential, `APPLE_NOTARY_ID`) — no extra `scons ARGUMENTS`
plumbing needed for signing; `build_macos_dmg()` reads them straight from
`os.environ` the same way the old script did.

**Universal (arm64+x86_64) builds**: `scons package universal=1
target_platform=macos-desktop toolchain=clang` produces a genuinely fat
`.dmg` (`natpy-<version>-macos-universal.dmg`) — `scons_main.py` appends
`-arch x86_64 -arch arm64` to `CCFLAGS`/`LINKFLAGS` on the base `Environment`
before every `.Clone()`, so Apple Clang compiles and links every TU (the
`natpy` executable, the stdlib bundles' archives, the vendored miniz archive) as one
fat Mach-O/archive per output, with no separate per-arch build + external
`lipo -create` merge step. `universal=1` is rejected outside
`target_platform=macos-desktop toolchain=clang`. A plain `scons package` (no
`universal=1`) still produces a single-arch, host-architecture `.dmg`, named
`macos-<platform.machine()>` as before.

**Using it:** mount the `.dmg` (`hdiutil attach`) and either launch
`NatPy.app` (or invoke `NatPy.app/Contents/MacOS/natpy` directly), or copy
`Contents/Resources/` somewhere on `PATH` alongside the executable.

**No prebuilt PCH is shipped**, here or anywhere: a PCH is only valid for a
translation unit compiled with a matching target and flags, so one built on
the packaging machine cannot be trusted on a user's. `natpy` compiles its own
into the invoking project's output directory on first use. This matches
today's non-installed dev-mode behavior — it just means a user's *first* real build
after installing pays a one-time, single-arch PCH-compile cost.

## 3. Windows: portable zip, `natpy` only

`scons package target_platform=windows-desktop`
(`builder/packaging_support.py::build_windows_zip()`) produces
`dist/natpy-<version>-windows-x86_64.zip` — the flat staged tree, no
installer, no bundled backend compiler, matching
`tools/packaging/package_windows.py`'s existing output shape (that script's
`find_runtime_dll_dir()`/`zip_stage_dir()` helpers are imported and reused
as-is for the DLL-bundling and zip-writing logic, rather than duplicated;
the rest of the staging is done natively against this build's own SCons
output paths, not via that script's own install-tree-driven flow). Unlike
macOS (which ships Apple Clang via Xcode Command Line Tools), Windows has no
system C++20 compiler; a full `natpy` build needs the user's own toolchain
(LLVM-mingw or otherwise) on `PATH`, or `--cxx` pointing at one.

`natpy.exe` itself is dynamically linked against two non-system DLLs from
the LLVM-mingw toolchain it was built with — `libc++.dll` and
`libunwind.dll` (confirmed via `llvm-objdump -p natpy.exe`; the
`api-ms-win-crt-*.dll` imports are Windows-provided UCRT forwarders, no
action needed). The packaging script copies both in next to `natpy.exe` from
the toolchain's target-triple lib dir so the zip runs standalone without
requiring LLVM-mingw to be installed just to *launch* the compiler. An
MSVC-toolchain build skips DLL-bundling entirely, on the assumption the end
user has the VC++ Redistributable installed. (The compiler *wheel* of §5
bundles every mingw runtime DLL the executable really imports, found with a
recursive `llvm-objdump -p`, not a fixed pair.)

**This does not cover binaries `natpy` itself produces.** A user's *compiled
program* also dynamically links against `libc++.dll`/`libunwind.dll` from
whichever toolchain built it — same as any binary built with LLVM-mingw. The
packaged `natpy.exe` only bundles what it needs to launch; a full build still
requires the user's own C++20 toolchain on `PATH` (§ above) both at compile
time and, for a dynamically-linked backend, at their program's run time too.

## 4. CI

`Jenkinsfile` runs a package stage per platform, gated on version tags
(`when { tag 'v*' }`) — packaging runs on a tag build **instead of** the
build and test stages, not in addition to them (an intentional behavior change from the
previous CMake-based Jenkinsfile, which ran Build+Test+Package on every tag;
see `builder/BUILDER.md`'s "Jenkinsfile / CI" section). Windows:
`scons package mode=retail version="${env.TAG_NAME}"`. macOS:
`scons package mode=retail universal=1 version="${env.TAG_NAME}"` —
`universal=1` so the tagged release `.dmg` is the arm64+x86_64 fat build,
not a host-architecture-only one. The resulting
`dist/natpy-*-windows-x86_64.zip` / `dist/natpy-*-macos-*.dmg` is uploaded
via the same Forgejo `publish_package()` mechanism as before. The macOS
agent's Apple notarization credential wiring (`apple_notary`/`keychain`
Jenkins credential IDs, `SIGNING_IDENTITY`/team-id constants, `security
unlock-keychain`) is kept verbatim in the `Jenkinsfile` and is now live
again — `scons package` signs, notarizes, and staples using exactly those
env vars (§2 above), the same credential bindings the pre-SCons
`package_macos.py` used. On a tag the same legs also build and publish the
wheels of §5.

## 5. Wheels

A tagged release also ships as Python wheels on the project's Forgejo PyPI
registry (`https://forgejo.example.org/api/packages/my-org/pypi`), next to
the generic-registry zip and dmg of §4. A project that depends on NatPy then pins
the compiler and the stdlib in `uv.lock` together with its libraries; the
layouts and the reasons for them are in
[wheel-distribution.md](wheel-distribution.md) (§4.3 and §9).

**The compiler wheel.** `scons package wheel=1`
(`builder/wheel_support.py`, called from `builder/packaging_support.py`) adds,
next to the zip or dmg, `dist/natpy-<V>-py3-none-<platform>.whl`:
`win_amd64` from the Windows (LLVM-mingw) leg and `macosx_<minos>_0_universal2`
from the macOS leg. `<minos>` is read from the binary; a universal build passes
`-mmacosx-version-min=13.3` (the first macOS with floating-point
`std::to_chars`, which the runtime headers use), so the tag is `macosx_13_0_universal2`. The wheel
stages the tree of §1 — `natpy[.exe]` and the mingw runtime DLLs the
executable imports into `.data/scripts/`, `include/` and `lib/natpy/stdlib/`
into `.data/data/` — and requires `natpy-stdlib==V` plus the per-target extras
and the flavor extras (`<target>-<flavor>`) of the stdlib's published variants. `V` is the PEP 440 form of the version
stamped into the binary, produced by the same `git describe` mapping as the
C++ side (`version_from_git_describe`, both tested against
`tests/unit/data/pep440_git_describe_vectors.txt`). The Linux build has no
compiler wheel yet.

**The stdlib wheels.** The stdlib is a NatPy library project of its own,
`runtime/python/natpy_stdlib/pyproject.toml`. `scons stdlib_wheels` runs, for
each of its published variants whose target is this toolchain's host triple, or one of the leg's aliases
(`wheel_support.STDLIB_LEG_ALIASES`): for LLVM-mingw, the browser (`web-wasm32`); for clang-cl, *only* the Xbox
One and Xbox Series targets, whose payloads clang-cl compiles against the GXDK headers, so that agent needs the
GDK and Visual Studio's Clang component (the desktop `windows-x86_64-clangcl` variants are not published); for macOS, the iOS device and
simulator targets, compiled by the same Apple Clang against the Xcode SDKs, located with `xcrun` (`packaging_support.apple_sdk_environment`), so that agent needs a full Xcode),
`natpy --project runtime/python/natpy_stdlib --variant <v> --emit wheel -o
dist/natpy-stdlib --cxx $CXX --ar $AR` with the toolchain's environment, using the `natpy` the same
build produced. No leg builds an MSVC (`cl.exe`) payload: the MSVC variants are `publish = false` templates.
`scons stdlib_umbrella_wheel` writes the `natpy-stdlib` umbrella wheel once,
with `--emit umbrella-wheel`; besides the extras it carries the stdlib's target
recipes (`recipes/natpy-stdlib.toml`,
[project-config.md §12](project-config.md#12-published-recipes)). The payloads are published at `o0`, `o3-lto`, `os` and `os-lto`
(the last two optimize for size), without `-g`, for every published target, the Xbox consoles included
([library-bundles.md §4a](library-bundles.md)). Only a tag build runs the `package` and
`stdlib_wheels` aliases, so only a tag build signs and notarizes the macOS `.dmg`: the Jenkinsfile
binds the Apple credentials to its `Package` stage alone, and a change-request build never sees them.

**The release pipeline.** On a tag, the root `Jenkinsfile`:

1. runs `wheel=1 stdlib_wheels` in the Windows (LLVM-mingw) and macOS package
   legs, and `stdlib_umbrella_wheel` in the Windows one; the clang-cl leg's
   only stage on a tag runs `scons stdlib_wheels backend=clang-cl mode=retail`,
   which builds the Xbox console payloads;
2. has each leg publish its own stdlib payloads with `uv publish` from the
   agent that built them (payloads are hundreds of megabytes: they never travel
   through the controller), write the file names it published to
   `dist/published-<leg>.txt`, and stash that list with its small wheels (the
   compiler wheel, on Windows also the umbrella);
3. in a final `Publish wheels` stage unstashes everything and runs
   `python builder/wheel_support.py check-release <tag>`, which fails the build
   unless every wheel's version (file name and METADATA) is the tag's PEP 440
   version and public, each compiler wheel requires `natpy-stdlib==V` and
   provides exactly the umbrella's extras (target and flavor extras), the umbrella carries the recipe
   file of this release and lists in its marker exactly the recipes the stdlib project publishes, and
   every payload the umbrella requires was published by some leg;
4. only then publishes the `natpy-stdlib` umbrella and, last, the compiler
   wheels — each requires `natpy-stdlib==V`, so the umbrella goes first.

No stage builds stdlib variants of targets outside its leg's host triple and aliases: the templates
(Linux, the PlayStations, MSVC) are `publish = false`, and a variant no leg builds with `publish = true` would
make the check of step 3 fail rather than ship an umbrella with a missing
payload (an open question of
[wheel-distribution.md](wheel-distribution.md#open-design-questions)).

The generic zip/dmg upload of §4 is unchanged. Credentials are the Jenkins
credential the zip upload already uses, exposed to `uv publish` as
`UV_PUBLISH_USERNAME`/`UV_PUBLISH_PASSWORD`; `--check-url` makes a re-run of a
tag build skip what the registry already holds.

**Trying it locally:**

```bash
scons package wheel=1 stdlib_wheels stdlib_umbrella_wheel mode=retail
uv venv t
uv pip install --python t --no-index --find-links dist --find-links dist/natpy-stdlib natpy
t/Scripts/natpy.exe -O3 -flto -I x x/hello.py      # t/bin/natpy on POSIX
```

builds and runs `x/hello.py` from outside the repository without
`NATPY_PREFIX`, and nothing is copied into the per-user cache: the virtual
environment is never bootstrapped (§1).

## See also

- [project-layout.md](project-layout.md) §3–4 — this build's file layout and
  output-directory structure.
- `builder/packaging_support.py` — the staging/archive logic `scons package`
  runs.
- `tools/packaging/package_windows.py` — reused for its Windows
  DLL-bundling/zip-writing helpers only (`package_macos.py` no longer
  exists; macOS packaging is native to `builder/packaging_support.py`).
- [wheel-distribution.md](wheel-distribution.md) — the wheel layouts, naming,
  versions and the registry flow that §5 produces and publishes.
- [project-config.md](project-config.md) — the `pyproject.toml` the stdlib
  project and every NatPy project describe their variants in.
- `builder/wheel_support.py` — the compiler wheel writer.
