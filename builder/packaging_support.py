from __future__ import annotations

import fnmatch
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from builder import emscripten_support
from builder import ndk_support
from builder import mingw_support
from builder import stdlib_support
from builder import wheel_support
from builder.model import BackendKind, BuildRequest, NativeBuildPlan, ToolchainKind, run_cmd
from builder.model import TargetPlatform
from tools.packaging import package_windows as legacy_package_windows

# The lowest macOS a universal build runs on. `universal=1` builds natpy with `-mmacosx-version-min=` this and
# exports it as MACOSX_DEPLOYMENT_TARGET for the compiles natpy itself drives (the stdlib bundle), so the
# `macosx_13_0_universal2` tag of the compiler wheel is true of the executable and of the stdlib archives it ships.
MACOS_MIN_VERSION = "13.3"

# macOS app-bundle identity, matching the identifier the pre-SCons
# package_macos.py used (co.skivent.natpy) -- driver.cpp's
# bootstrap_home_prefix() cache-directory convention
# (~/Library/Caches/co.skivent.natpy) already assumes this exact string, so
# it is not just cosmetic.
MACOS_BUNDLE_ID = "co.skivent.natpy"
MACOS_INFO_PLIST_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key>
    <string>{executable_name}</string>
    <key>CFBundleIdentifier</key>
    <string>{bundle_id}</string>
    <key>CFBundleName</key>
    <string>NatPy</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>{version}</string>
    <key>CFBundleVersion</key>
    <string>{version}</string>
    <key>LSMinimumSystemVersion</key>
    <string>13.3</string>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
"""

"""Packaging support for NatPy's SCons build (see builder/BUILDER.md's "Packaging" section).

Staging is done natively against `NativeBuildPlan` (`stage_package_contents()`),
together with the macOS app-bundle/codesign/notarize/staple steps. The Windows
runtime-DLL bundling and zip writing are reused from
`tools/packaging/package_windows.py` (`find_runtime_dll_dir()` accepts this
build's own `mingw_support.resolve_llvm_mingw_bin_dir()` result;
`zip_stage_dir()` walks a directory into a zip).

The wheels (docs/04-compiler-internals/packaging.md section 5): `build_compiler_wheel()` packs the same staged
tree as a platform wheel through builder/wheel_support.py, and the stdlib wheels are built by the `natpy` this build
produced, in project mode, from runtime/python/natpy_stdlib/pyproject.toml (`build_stdlib_wheels()`,
`build_stdlib_umbrella_wheel()`).
"""


def _sanitize_version(version: str) -> str:
    # Mirrors package_windows.py/package_macos.py's own _sanitize_version --
    # guards a `git describe` result like "origin/v0.1" (or any caller-
    # supplied `version=` containing "/") from turning a later
    # `output_dir / f"natpy-{version}-..."` into a nested directory instead
    # of a single filename component.
    return version.replace("/", "-").replace(os.sep, "-")


def resolve_version(explicit_version: str | None) -> str:
    """Resolve the package version string: an explicit `version=` SCons
    ARGUMENTS override wins outright (mirroring the existing scripts'
    `--version` flag, which the Jenkinsfile feeds `env.TAG_NAME`); otherwise
    fall back to `git describe --tags --always --dirty` when this checkout
    has git history to describe, and finally to the plain literal "dev" when
    git itself is unavailable (no repo, no git binary) -- unlike the existing
    scripts (which hard-fail via `check=True` if `git describe` fails), this
    build's `package` alias is meant to work from a throwaway/shallow
    checkout too, not just a tagged CI release build.
    """
    if explicit_version:
        return _sanitize_version(explicit_version)
    try:
        result = run_cmd(
            ["git", "describe", "--tags", "--always", "--dirty"],
            check=True,
            capture_output=True,
            text=True,
        )
        return _sanitize_version(result.stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return "dev"


def _platform_suffix(target_platform: TargetPlatform) -> str:
    if target_platform == TargetPlatform.WINDOWS_DESKTOP:
        return "windows-x86_64"

    if target_platform == TargetPlatform.MACOS_DESKTOP:
        # A plain (non-universal) macOS build compiles for exactly one
        # architecture -- the host's own -- so the staged name says so
        # honestly. `_platform_suffix_for_plan()` overrides this with
        # "macos-universal" for a `universal=1` build, matching
        # `package_macos.py`'s own label for its lipo'd fat output.
        return f"macos-{platform.machine()}"

    return f"linux-{linux_triple_arch(platform.machine())}"


def _platform_suffix_for_plan(plan: NativeBuildPlan) -> str:
    """Like `_platform_suffix()`, but honors a macOS universal (arm64+x86_64
    fat) build: `plan.request.universal` overrides the host-arch-derived
    macOS suffix with the `-macos-universal` label the pre-SCons
    `package_macos.py` used for its own lipo'd output, since this build's
    own fat archives/executable now make that label accurate again (see
    scons_main.py's "universal (arm64+x86_64) macOS build" section for how
    they're produced)."""
    if plan.request.target_platform == TargetPlatform.MACOS_DESKTOP and plan.request.universal:
        return "macos-universal"
    return _platform_suffix(plan.request.target_platform)


def stage_name(version: str, plan: NativeBuildPlan) -> str:
    return f"natpy-{version}-{_platform_suffix_for_plan(plan)}"


def stage_package_contents(plan: NativeBuildPlan, repo_root: Path, stage_dir: Path) -> Path:
    """Assemble one platform's package contents into `stage_dir` (`bin/`, `include/`, `lib/natpy/stdlib/`).

    What's staged, and why each piece is needed for the package to be usable as a natpy install:
    - `bin/<executable>` -- the built `natpy`/`natpy.exe` itself.
    - `include/` -- `runtime/include/` (the runtime headers every piece of natpy-emitted C++ `#include`s;
      `include/natpy_rt/object.h` is also what `driver.cpp`'s `resolve_install_prefix()` probes to recognize
      a real install) + `third_party/sgcl/sgcl` (the GC backend's vendored header-only dependency) +
      `miniz.h` (the zlib stdlib module's vendored dependency).
    - `lib/natpy/stdlib/<name>-<version>+<flavor>.natpylib` -- the stdlib as an ordinary library bundle
      (generated headers, serialized interfaces and the per-backend archives, miniz included), one per
      flavor (docs/04-compiler-internals/library-bundles.md §4a). Nothing needs the stdlib's Python sources
      at runtime.
    - `lib/natpy/docs/natpy/` -- NatPy's user manual and spec (`docs/`, plus the repository files they link to), where
      `natpy --list-docs` finds them (docs/04-compiler-internals/wheel-distribution.md §7.1).

    Deliberately narrower than the old CMake install tree: no `tools/natpy_ast_dump.py` copy (the
    `--ast-bridge` Python-fallback helper script). See BUILDER.md's "Packaging" section.
    """
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    directories = plan.directories

    bin_dir = stage_dir / "bin"
    bin_dir.mkdir(parents=True)
    shutil.copy2(directories.executable_file, bin_dir / directories.executable_file.name)

    include_dir = stage_dir / "include"
    shutil.copytree(repo_root / "runtime" / "include", include_dir)
    shutil.copytree(repo_root / "third_party" / "sgcl" / "sgcl", include_dir / "sgcl")
    shutil.copy2(repo_root / "third_party" / "miniz" / "miniz.h", include_dir / "miniz.h")

    # The stdlib is a regular `.natpylib` bundle (headers, interfaces and per-backend archives inside), found
    # by natpy at `<prefix>/lib/natpy/stdlib/`.
    stdlib_dir = stage_dir / "lib" / "natpy" / "stdlib"
    stdlib_dir.mkdir(parents=True)
    for bundle in sorted(directories.stdlib_bundles_dir.glob("*.natpylib")):
        shutil.copytree(bundle, stdlib_dir / bundle.name)

    wheel_support.stage_natpy_docs(repo_root, stage_dir / "lib" / "natpy" / "docs" / "natpy")

    return stage_dir


def build_windows_zip(
    plan: NativeBuildPlan,
    repo_root: Path,
    output_dir: Path,
    version: str,
    mingw_toolchain_root: Path | None,
) -> Path:
    """Stage + zip a portable Windows package, matching
    `package_windows.py`'s output shape: `natpy.exe` plus the runtime
    headers/stdlib archives/stdlib sources, and (for a mingw-toolchain build)
    the two non-system DLLs `natpy.exe` links against
    (`legacy_package_windows.RUNTIME_DLLS`) bundled alongside it so the zip
    runs standalone without requiring llvm-mingw to be separately installed.
    An MSVC-toolchain build skips DLL-bundling, same as the existing script,
    on the assumption the end user has the VC++ Redistributable installed.

    `mingw_toolchain_root` is `scons_main.py`'s own already-prepared
    `mingw_support.prepare_llvm_mingw_toolchain()` result (`None` for a
    non-mingw build) -- reused here via `mingw_support.resolve_llvm_mingw_bin_dir()`
    rather than re-downloading/re-resolving the toolchain a second time just
    for packaging.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    stage_dir = output_dir / stage_name(version, plan)
    stage_package_contents(plan, repo_root, stage_dir)

    if plan.request.toolchain == ToolchainKind.MINGW:
        mingw_bin_dir = (
            mingw_support.resolve_llvm_mingw_bin_dir(mingw_toolchain_root, require_exists=False)
            if mingw_toolchain_root is not None
            else None
        )
        dll_dir = legacy_package_windows.find_runtime_dll_dir(str(mingw_bin_dir) if mingw_bin_dir else None)
        for dll_name in legacy_package_windows.RUNTIME_DLLS:
            shutil.copy2(dll_dir / dll_name, stage_dir / "bin" / dll_name)
            print(f"[package] bundled {dll_name} from {dll_dir}")
    else:
        print("[package] msvc toolchain: skipping DLL bundling (depends on the VC++ Redistributable)")

    final_zip = output_dir / f"{stage_dir.name}.zip"
    legacy_package_windows.zip_stage_dir(stage_dir, final_zip)
    return final_zip


def build_macos_app_bundle(plan: NativeBuildPlan, repo_root: Path, app_dir: Path, version: str) -> Path:
    """Wrap this build's package contents in a minimal `NatPy.app` bundle --
    putting the executable at `Contents/MacOS/<name>` and everything else
    (`include/`, `lib/natpy/`, `share/natpy/`) under `Contents/Resources/` --
    purely so Apple's notarization tooling has something to staple a ticket
    to (`stapler` only staples `.app`/`.pkg`/`.dmg`, never a bare binary).
    `driver.cpp`'s `resolve_install_prefix()` has a matching
    `exe_dir/../Resources` fallback for exactly this layout. Restores the
    shape the pre-SCons `tools/packaging/package_macos.py` produced, now
    staged via this module's own `stage_package_contents()` instead of a
    `cmake --install` call.
    """
    if app_dir.exists():
        shutil.rmtree(app_dir)
    resources_dir = app_dir / "Contents" / "Resources"
    macos_dir = app_dir / "Contents" / "MacOS"
    macos_dir.mkdir(parents=True)

    stage_package_contents(plan, repo_root, resources_dir)

    executable_name = plan.directories.executable_file.name
    installed_binary = resources_dir / "bin" / executable_name
    shutil.move(str(installed_binary), str(macos_dir / executable_name))
    (resources_dir / "bin").rmdir()

    info_plist = app_dir / "Contents" / "Info.plist"
    info_plist.write_text(
        MACOS_INFO_PLIST_TEMPLATE.format(
            executable_name=executable_name, bundle_id=MACOS_BUNDLE_ID, version=version
        )
    )

    return app_dir


def codesign_macos_app(app_dir: Path, identity: str) -> None:
    """Sign `app_dir` (`--deep` covers the bundled fat executable/archives)
    with the hardened runtime (`--options runtime`), required for
    notarization to accept the submission at all, and verify the signature
    afterward rather than trusting `codesign`'s own exit code alone.

    `--deep` signs only code in a bundle's standard locations, so the shared stdlib's `.dylib`s, loose under
    `Contents/Resources/lib/natpy/stdlib/`, are signed one by one first; an unsigned one fails notarization."""
    for dylib in sorted(p for p in app_dir.rglob("*.dylib") if p.is_file() and not p.is_symlink()):
        run_cmd(
            ["codesign", "--force", "--sign", identity, "--timestamp", "--options", "runtime", str(dylib)],
            check=True,
        )
    run_cmd(
        [
            "codesign",
            "-vvvv",
            "--deep",
            "--force",
            "--sign",
            identity,
            "--timestamp",
            "--options",
            "runtime",
            str(app_dir),
        ],
        check=True,
    )
    run_cmd(["codesign", "--verify", "--deep", "--strict", "--verbose=4", str(app_dir)], check=True)


def notarize_and_staple_macos_app(app_dir: Path, apple_id: str, password: str, team_id: str) -> None:
    """Submit `app_dir` to Apple's notary service and staple the resulting
    ticket to it, so Gatekeeper can verify it offline on an end user's
    machine. `notarytool submit --wait` blocks until Apple's servers finish
    processing (minutes, not seconds) and fails the build (via `run_cmd`'s
    `check=True`) if the submission itself is rejected."""
    submission_zip = app_dir.parent / f"{app_dir.stem}-notarize-submission.zip"
    run_cmd(["ditto", "-c", "-k", "--keepParent", str(app_dir), str(submission_zip)], check=True)
    credentials = ["--apple-id", apple_id, "--password", password, "--team-id", team_id]
    try:
        submission = run_cmd(
            ["xcrun", "notarytool", "submit", str(submission_zip), *credentials, "--wait", "--output-format", "json"],
            capture_output=True,
            check=True,
        )
    finally:
        submission_zip.unlink(missing_ok=True)
    print(submission.stdout)
    verdict = json.loads(submission.stdout)
    if verdict.get("status") != "Accepted":
        log = run_cmd(
            ["xcrun", "notarytool", "log", verdict["id"], *credentials], capture_output=True, check=False
        )
        raise SystemExit(f"notarization {verdict.get('status')}:\n{log.stdout}{log.stderr}")

    run_cmd(["xcrun", "stapler", "staple", str(app_dir)], check=True)
    run_cmd(["xcrun", "stapler", "validate", str(app_dir)], check=True)


def build_macos_dmg(plan: NativeBuildPlan, repo_root: Path, output_dir: Path, version: str) -> Path:
    """Build a `NatPy.app` bundle (`build_macos_app_bundle()`), sign +
    notarize + staple it when credentials are available, and wrap it in a
    `.dmg` disk image -- restoring the pre-SCons `package_macos.py`'s
    signing/notarization pipeline (see that script's own history) on top of
    this build's `.app`-in-`.dmg` output shape (`.dmg` rather than
    `package_macos.py`'s `.app`-in-zip, since `stapler` also staples `.dmg`
    directly and a disk image is the more natural "drag NatPy.app to
    /Applications" artifact for a signed distributable).

    Signing/notarization is env-var-driven, exactly mirroring
    `package_macos.py`'s own contract so the same Jenkins credential
    bindings (`SIGNING_IDENTITY`, `APPLE_NOTARY_USR`/`APPLE_NOTARY_PSW`/
    `APPLE_NOTARY_ID`) work unchanged:
    - `SIGNING_IDENTITY` unset: the bundle is left unsigned (local/dev use;
      Gatekeeper will refuse to open it on another machine without an
      explicit override).
    - `SIGNING_IDENTITY` set but `NATPY_SKIP_NOTARIZE=1` or any of the three
      `APPLE_NOTARY_*` vars unset: signed but not notarized/stapled --
      Gatekeeper still needs an online check on first run elsewhere.
    - All four set: signed, notarized, and stapled -- the full distributable
      pipeline.
    """
    if platform.system() != "Darwin":
        raise SystemExit("packaging_support.build_macos_dmg: hdiutil/codesign/notarytool are macOS-only, this host is not Darwin")

    output_dir.mkdir(parents=True, exist_ok=True)
    stage_dir_name = stage_name(version, plan)
    app_dir = output_dir / f"{stage_dir_name}.app"
    build_macos_app_bundle(plan, repo_root, app_dir, version)

    identity = os.environ.get("SIGNING_IDENTITY")
    if identity:
        codesign_macos_app(app_dir, identity)

        apple_id = os.environ.get("APPLE_NOTARY_USR")
        password = os.environ.get("APPLE_NOTARY_PSW")
        team_id = os.environ.get("APPLE_NOTARY_ID")
        skip_notarize = os.environ.get("NATPY_SKIP_NOTARIZE", "").lower() in {"1", "true", "yes", "on"}
        if skip_notarize:
            print("[package] NATPY_SKIP_NOTARIZE set: leaving the bundle signed but not notarized/stapled")
        elif apple_id and password and team_id:
            notarize_and_staple_macos_app(app_dir, apple_id, password, team_id)
        else:
            print(
                "[package] APPLE_NOTARY_USR/PSW/ID not fully set; skipping notarization -- "
                "the bundle is signed but Gatekeeper will still need an online check on first "
                "run elsewhere"
            )
    else:
        print("[package] SIGNING_IDENTITY not set; producing an unsigned .app/.dmg (local/dev use only)")

    final_dmg = output_dir / f"{stage_dir_name}.dmg"
    final_dmg.unlink(missing_ok=True)
    # hdiutil cannot create an image on a network share (NFS leaves an empty file and fails with "File exists"), and
    # the output directory may live on one: the image is made on the local disk and copied.
    with tempfile.TemporaryDirectory(prefix="natpy-dmg-") as local_dir:
        local_dmg = Path(local_dir) / final_dmg.name
        run_cmd(
            [
                "hdiutil",
                "create",
                "-volname",
                stage_dir_name,
                "-srcfolder",
                str(app_dir),
                "-ov",
                "-format",
                "UDZO",
                str(local_dmg),
            ],
            check=True,
        )
        shutil.copyfile(local_dmg, final_dmg)

    # `stapler` staples an app bundle's own ticket; it does not re-staple the
    # dmg that wraps it (a fresh `hdiutil create` afterward doesn't carry the
    # app's ticket forward on its own, but Gatekeeper resolves the ticket by
    # opening the bundle inside once mounted, so this is not a second signing
    # step -- only worth calling out because it's easy to expect otherwise).
    return final_dmg


# --- wheels -----------------------------------------------------------------------------------------------------


def stdlib_project_dir(repo_root: Path) -> Path:
    """The stdlib's own NatPy project (its pyproject.toml declares the variants and the wheel layout)."""
    return stdlib_support.stdlib_python_root(repo_root)


def stdlib_wheel_dir(dist_dir: Path) -> Path:
    """Where the stdlib's payload and umbrella wheels are written; its pyproject.toml's `wheel-dir` is the same."""
    return dist_dir / "natpy-stdlib"


def linux_triple_arch(machine: str) -> str:
    """The architecture a Linux triple names for `platform.machine()`'s `machine`: what `host_triple()` of
    src/driver/flavor.cpp compiles in for the architecture natpy runs on."""
    if machine.lower() in ("x86_64", "amd64"):
        return "x86_64"
    if machine.lower() in ("aarch64", "arm64"):
        return "arm64"
    raise RuntimeError(f"natpy names a Linux triple for x86_64 and arm64 only, not {machine!r}")


def stdlib_host_triple(request: BuildRequest) -> str:
    """The `target` of the stdlib variants this build's toolchain produces: what `host_triple()` of
    src/driver/flavor.cpp returns for the machine and Windows toolchain the build runs on."""
    if request.target_platform == TargetPlatform.WINDOWS_DESKTOP:
        if request.backend == BackendKind.CLANG_CL:
            return "windows-x86_64-clangcl"
        return "windows-x86_64-msvc" if request.toolchain == ToolchainKind.MSVC else "windows-x86_64-gnu"
    if request.target_platform == TargetPlatform.MACOS_DESKTOP:
        return "macos-universal"
    return f"linux-{linux_triple_arch(platform.machine())}"


def list_stdlib_variants(natpy: Path, repo_root: Path, process_env: dict[str, str]) -> dict:
    """`natpy --project runtime/python/natpy_stdlib --list-variants`, parsed: the stdlib's build matrix
    (docs/04-compiler-internals/project-config.md section 8)."""
    argv = [str(natpy), "--project", str(stdlib_project_dir(repo_root)), "--list-variants"]
    logging.info("Run: " + subprocess.list2cmdline(argv))
    # The document is UTF-8 whatever the console code page is.
    result = subprocess.run(
        argv, cwd=str(repo_root), env=process_env, capture_output=True, encoding="utf-8", errors="replace"
    )
    if result.returncode != 0:
        raise RuntimeError(f"{subprocess.list2cmdline(argv)} failed (exit {result.returncode}):\n{result.stderr}")
    listing = json.loads(result.stdout)
    if listing.get("schema_version") != 1:
        raise RuntimeError(f"unsupported --list-variants schema_version {listing.get('schema_version')!r}")
    return listing


def linux_objdump() -> str:
    """The `objdump` that reads the executable of a Linux build, LLVM's or binutils'."""
    tool = shutil.which("llvm-objdump") or shutil.which("objdump")
    if tool is None:
        raise RuntimeError("a Linux compiler wheel needs llvm-objdump or objdump on PATH, to read the glibc natpy needs")
    return tool


def build_compiler_wheel(
    plan: NativeBuildPlan,
    repo_root: Path,
    output_dir: Path,
    natpy_version: str,
    mingw_toolchain_root: Path | None,
    process_env: dict[str, str],
) -> Path:
    """Write `natpy_compiler-<V>-py3-none-<platform>.whl` into `output_dir` from the tree `stage_package_contents()` stages
    (the one the zip and the dmg hold). `natpy_version` is the NATPY_VERSION stamped into the binary; the wheel
    requires `natpy-stdlib==V` and provides one extra per target the stdlib publishes, which `natpy
    --list-variants` of the stdlib project reports. A mingw build bundles the runtime DLLs `natpy.exe` imports."""
    request = plan.request
    if request.target_platform == TargetPlatform.WINDOWS_DESKTOP:
        platform_tag = "win_amd64"
    elif request.target_platform == TargetPlatform.MACOS_DESKTOP:
        platform_tag = wheel_support.macos_platform_tag(plan.directories.executable_file)
    else:
        platform_tag = wheel_support.linux_platform_tag(plan.directories.executable_file, linux_objdump())

    listing = list_stdlib_variants(plan.directories.executable_file, repo_root, process_env)
    stage_dir = stage_package_contents(plan, repo_root, plan.directories.build_root / "wheel-stage")

    dll_candidates: list[Path] = []
    objdump: str | None = None
    if request.toolchain == ToolchainKind.MINGW and mingw_toolchain_root is not None:
        dll_candidates = mingw_support.resolve_llvm_mingw_runtime_dlls(mingw_toolchain_root)
        tool = mingw_support.resolve_llvm_mingw_bin_dir(mingw_toolchain_root, require_exists=False) / "llvm-objdump.exe"
        objdump = str(tool) if tool.is_file() else None

    return wheel_support.build_compiler_wheel(
        stage_dir,
        output_dir,
        natpy_version,
        platform_tag,
        # The target extras and the flavor extras: the compiler wheel provides the extras the stdlib umbrella does
        # (check_release requires the two sets to be equal), each pulling the stdlib's extra of the same name.
        list(listing["project"]["extras"]) + list(listing["project"].get("flavor_extras", [])),
        runtime_dll_candidates=dll_candidates,
        objdump=objdump,
    )


def build_stdlib_wheels(
    plan: NativeBuildPlan,
    repo_root: Path,
    dist_dir: Path,
    cxx: str,
    ar: str,
    process_env: dict[str, str],
    only: list[str] | None = None,
) -> list[str]:
    """Build the stdlib payload wheels of this toolchain into `dist/natpy-stdlib`: those of the variants whose target is
    its host triple or one of that leg's aliases (`wheel_support.STDLIB_LEG_ALIASES`: the browser for LLVM-mingw, iOS for
    macOS, Android for Linux; an MSVC or clang-cl build has none, because nothing it could build is published). One `natpy --project
    runtime/python/natpy_stdlib --variant <v> --emit wheel` per payload builds every variant packed in it (`wheel-group`,
    docs/04-compiler-internals/project-config.md section 4.6), with the SCons toolchain's environment. A clang-cl build
    (`backend=clang-cl`) passes neither `--cxx` nor `--ar`: its recipes say `windows-toolchain = "clang-cl"`, which natpy
    autodetects, and the SCons toolchain is the one natpy itself was built with. Neither does a browser variant
    (`wheel_support.EMSCRIPTEN_TARGETS`): its recipe names `em++` and `emar`, found on the PATH of
    `emscripten_environment`; nor an Android one (`wheel_support.NDK_TARGETS`), which takes them from the NDK. `only` (the `stdlib_variants` SCons argument: fnmatch patterns) restricts the build to the
    variants whose name matches one; those that are only a part of their payload are built as bundles and no wheel is
    written. Returns the variant names it built."""
    natpy = plan.directories.executable_file
    listing = list_stdlib_variants(natpy, repo_root, process_env)
    host = stdlib_host_triple(plan.request)
    names = wheel_support.stdlib_variants_for_leg(listing, host)
    if not names:
        raise RuntimeError(f"the stdlib project publishes no variant that a build for {host} makes")
    selected = [name for name in names if not only or any(fnmatch.fnmatchcase(name, pattern) for pattern in only)]
    if not selected:
        raise RuntimeError(f"no variant of the target {host} matches stdlib_variants={','.join(only or [])}")
    wheel_dir = stdlib_wheel_dir(dist_dir)
    wheel_dir.mkdir(parents=True, exist_ok=True)
    targets = {variant["name"]: variant["target"] for variant in listing["variants"]}
    for members, complete in wheel_support.stdlib_payload_groups(listing, names, selected):
        emit = ["--emit", "wheel", "-o", str(wheel_dir)] if complete else []
        if not complete:
            logging.info(f"{', '.join(members)}: a part of its payload, so only the bundles are built")
        for name in members[:1] if complete else members:
            argv = [str(natpy), "--project", str(stdlib_project_dir(repo_root)), "--variant", name, *emit]
            if targets[name] in wheel_support.EMSCRIPTEN_TARGETS:
                variant_env = emscripten_environment(process_env)
            elif targets[name] in wheel_support.NDK_TARGETS:
                variant_env = ndk_support.ndk_environment(process_env)
            elif plan.request.backend == BackendKind.CLANG_CL:
                variant_env = process_env
            else:
                argv += ["--cxx", cxx, "--ar", ar]
                variant_env = apple_sdk_environment(targets[name], process_env)
            run_cmd(argv, cwd=repo_root, env=variant_env)
    return selected


def emscripten_environment(process_env: dict[str, str]) -> dict[str, str]:
    """`process_env` with the Emscripten SDK of this build on PATH (fetched on first use, or the one `EMSDK` names):
    what a variant of a `wheel_support.EMSCRIPTEN_TARGETS` target is built with."""
    return emscripten_support.emscripten_environment(emscripten_support.prepare_emsdk(process_env), process_env)


def stdlib_recipe(repo_root: Path, name: str) -> dict:
    """The target recipe `name` of the stdlib project."""
    pyproject = stdlib_project_dir(repo_root) / "pyproject.toml"
    return tomllib.loads(pyproject.read_text(encoding="utf-8"))["tool"]["natpy"]["recipes"][name]


def recipe_arguments(recipe: dict, environment: dict[str, str]) -> list[str]:
    """The command-line spelling of a target recipe that inherits nothing, `${NAME}` read from `environment`: a smoke
    program is built with the settings of the stdlib's own recipe, so the two cannot drift."""

    def expand(text: str) -> str:
        return re.sub(r"\$\{(\w+)\}", lambda match: environment[match[1]], text)

    argv = ["--target", recipe["target"], "--cxx", expand(recipe["cxx"]), "--ar", expand(recipe["ar"])]
    if not recipe.get("section-gc", True):
        argv.append("--no-section-gc")
    if recipe.get("lto-cache", True) is False:
        argv.append("--no-lto-cache")
    for key, option in (("ccflags", "--ccflag"), ("cxxflags", "--cxxflag"), ("ldflags", "--ldflag")):
        for flag in recipe.get(key, []):
            argv += [option, expand(flag)]
    return argv


def build_stdlib_bundle(natpy: Path, repo_root: Path, variant: str, environment: dict[str, str]) -> Path:
    """Build a variant of the stdlib project and return its bundle, in the variant's tree under the project's `out-dir`."""
    run_cmd(
        [str(natpy), "--project", str(stdlib_project_dir(repo_root)), "--variant", variant], cwd=repo_root, env=environment
    )
    bundles = sorted(
        (repo_root / "build" / "natpy-stdlib" / variant).glob("natpy_stdlib-*.natpylib"),
        key=lambda bundle: bundle.stat().st_mtime,
    )
    if not bundles:
        raise RuntimeError(f"the {variant} variant left no stdlib bundle under build/natpy-stdlib")
    return bundles[-1]


WEB_SMOKE_VARIANT = "web-o0"
WEB_SMOKE_SENTINEL = "web smoke: ok"


def run_web_smoke(plan: NativeBuildPlan, repo_root: Path, process_env: dict[str, str]) -> None:
    """Build the `web-o0` stdlib bundle, compile tests/web/smoke.py against it for the browser and run the result
    under the Node of the Emscripten SDK. No other check runs a WebAssembly program: the fixture battery runs host
    binaries. The program is built from the command line with the settings of the stdlib project's `web` recipe, read
    from its pyproject, so the two cannot drift. Raises RuntimeError when the program does not end with its sentinel
    line."""
    natpy = plan.directories.executable_file
    recipe = stdlib_recipe(repo_root, "web")
    emsdk_root = emscripten_support.prepare_emsdk(process_env)
    environment = emscripten_support.emscripten_environment(emsdk_root, process_env)

    work_dir = plan.directories.build_root / "web-smoke"
    shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True)
    bundle = build_stdlib_bundle(natpy, repo_root, WEB_SMOKE_VARIANT, environment)

    program = work_dir / "smoke.js"
    argv = [
        str(natpy), str(repo_root / "tests" / "web" / "smoke.py"),
        "--no-stdlib", "--lib", str(bundle), "--no-gc", *recipe_arguments(recipe, environment),
        "--out-dir", str(work_dir / "cpp"), "-o", str(program),
    ]
    run_cmd(argv, cwd=repo_root, env=environment)

    node = emscripten_support.resolve_node(emsdk_root)
    result = run_cmd([str(node), str(program)], cwd=work_dir, capture_output=True, check=False, env=environment)
    lines = result.stdout.splitlines()
    if result.returncode != 0 or not lines or lines[-1].strip() != WEB_SMOKE_SENTINEL:
        raise RuntimeError(
            f"tests/web/smoke.py failed under {node} (exit {result.returncode}):\n{result.stdout}{result.stderr}"
        )


def run_web_compiler(plan: NativeBuildPlan, repo_root: Path, version: str, jobs: int, process_env: dict[str, str]) -> Path:
    """Build natpy itself as WebAssembly (tools/build_natpy_wasm.py) and drive it under the Node of the Emscripten SDK
    as a page does (tests/web/compiler.mjs), with the `web-o0` stdlib bundle. Returns the directory of `natpy.mjs` and
    `natpy.wasm`."""
    emsdk_root = emscripten_support.prepare_emsdk(process_env)
    environment = emscripten_support.emscripten_environment(emsdk_root, process_env)
    out = repo_root / "build" / "natpy-wasm"
    run_cmd(
        [sys.executable, str(repo_root / "tools" / "build_natpy_wasm.py"), "--out", str(out), "--version", version,
         "-j", str(jobs)],
        cwd=repo_root, env={**environment, emscripten_support.EMSDK_ROOT_ENV: str(emsdk_root)},
    )
    bundle = build_stdlib_bundle(plan.directories.executable_file, repo_root, WEB_SMOKE_VARIANT, environment)
    node = emscripten_support.resolve_node(emsdk_root)
    run_cmd([str(node), str(repo_root / "tests" / "web" / "compiler.mjs"), str(out), str(bundle)], cwd=repo_root,
            env=environment)
    return out


ANDROID_SMOKE_SENTINEL = "android smoke: ok"
ANDROID_DEVICE_DIR = "/data/local/tmp/natpy-smoke"


def run_android_smoke(plan: NativeBuildPlan, repo_root: Path, process_env: dict[str, str]) -> None:
    """Build the `o0` stdlib of every Android ABI and tests/android/smoke.py against both memory-model backends of each,
    and run what this machine can.

    - A Linux x86_64 machine runs the program linked statically, C library included: Android's own allocator, threads and
      exceptions over the kernel both share, with `qemu-aarch64` for arm64. No emulator of an x86_64 machine shows
      arm64's tagged pointers; this does.
    - The device or emulator `ANDROID_SERIAL` names runs, for its first ABI, the program as it is built for Android and
      the same source as a library (`--emit shared`) that tests/android/host.c loads.

    Raises RuntimeError when a run does not end with the sentinel line, or when nothing could run."""
    natpy = plan.directories.executable_file
    source = repo_root / "tests" / "android" / "smoke.py"
    environment = ndk_support.ndk_environment(process_env)
    ndk_bin = Path(environment[ndk_support.NDK_BIN_ENV])
    work_dir = plan.directories.build_root / "android-smoke"
    shutil.rmtree(work_dir, ignore_errors=True)
    serial = process_env.get("ANDROID_SERIAL") or os.environ.get("ANDROID_SERIAL", "")
    adb = ["adb", "-s", serial]
    device_abi = ""
    if serial:
        device_abi = run_cmd([*adb, "shell", "getprop", "ro.product.cpu.abi"], capture_output=True, check=True).stdout.strip()

    def check(what: str, command: list[str], cwd: Path) -> None:
        result = run_cmd(command, cwd=cwd, capture_output=True, check=False, env=environment)
        lines = result.stdout.splitlines()
        if result.returncode != 0 or not lines or lines[-1].strip() != ANDROID_SMOKE_SENTINEL:
            raise RuntimeError(f"{what} failed (exit {result.returncode}):\n{result.stdout}{result.stderr}")
        ran.append(what)

    ran: list[str] = []
    for abi, architecture in (("arm64-v8a", "aarch64"), ("x86_64", "x86_64")):
        recipe = stdlib_recipe(repo_root, f"android-{abi}")
        bundle = build_stdlib_bundle(natpy, repo_root, f"android-{abi}-o0", environment)
        for backend, options in (("gc", []), ("no_gc", ["--no-gc"])):
            directory = work_dir / f"{abi}-{backend}"
            directory.mkdir(parents=True)
            compile_smoke = [
                str(natpy), str(source), "--no-stdlib", "--lib", str(bundle), *options, *recipe_arguments(recipe, environment)
            ]
            if platform.system() == "Linux" and platform.machine() == "x86_64":
                program = directory / "smoke-static"
                run_cmd([*compile_smoke, "--ldflag", "-static", "--out-dir", str(directory / "cpp-static"), "-o", str(program)],
                        cwd=repo_root, env=environment)
                emulator = [] if architecture == "x86_64" else ["qemu-aarch64"]
                check(f"{abi} {backend}, linked statically", [*emulator, str(program)], directory)
            if abi != device_abi:
                continue
            run_cmd([*compile_smoke, "--out-dir", str(directory / "cpp"), "-o", str(directory / "smoke")],
                    cwd=repo_root, env=environment)
            run_cmd([*compile_smoke, "--emit", "shared", "--lib-name", "smoke", "--main", "smoke",
                     "--out-dir", str(directory / "cpp-library"), "-o", str(directory / "libsmoke.so")],
                    cwd=repo_root, env=environment)
            target = next(flag for flag in recipe["ccflags"] if flag.startswith("--target="))
            run_cmd([str(ndk_bin / "clang"), target, str(repo_root / "tests" / "android" / "host.c"),
                     "-o", str(directory / "host")], cwd=repo_root, env=environment)
            run_cmd([*adb, "shell", f"rm -rf {ANDROID_DEVICE_DIR} && mkdir -p {ANDROID_DEVICE_DIR}"], check=True)
            run_cmd([*adb, "push", *(str(directory / name) for name in ("smoke", "libsmoke.so", "host")),
                     ANDROID_DEVICE_DIR + "/"], check=True)
            enter = f"cd {ANDROID_DEVICE_DIR} && chmod 755 smoke host && "
            check(f"{abi} {backend} on {serial}", [*adb, "shell", enter + "./smoke"], directory)
            check(f"{abi} {backend} library on {serial}", [*adb, "shell", enter + "./host ./libsmoke.so"], directory)
            run_cmd([*adb, "shell", f"rm -rf {ANDROID_DEVICE_DIR}"], check=True)
    if serial and not any(serial in what for what in ran):
        raise RuntimeError(f"the device {serial} runs {device_abi or 'an unknown ABI'}, which natpy has no recipe for")
    if not ran:
        raise RuntimeError("nothing ran: name a device or emulator with ANDROID_SERIAL, or use a Linux x86_64 machine")
    print("[android_smoke] ran " + "; ".join(ran))


def apple_sdk_environment(target: str, process_env: dict[str, str]) -> dict[str, str]:
    """`process_env`, plus -- for an iOS target -- the variable its variants read the SDK path through
    (`wheel_support.APPLE_SDK_VARIABLES`), filled by `xcrun --sdk <sdk> --show-sdk-path` unless the environment
    already sets it. The stdlib project's default path assumes /Applications/Xcode.app; xcrun follows whichever Xcode
    `xcode-select` names. Any other target gets `process_env` unchanged. Raises RuntimeError, naming the SDK, when
    xcrun cannot locate it (only command-line tools installed, or no Xcode at all)."""
    if target not in wheel_support.APPLE_SDK_VARIABLES:
        return process_env
    variable, sdk = wheel_support.APPLE_SDK_VARIABLES[target]
    if process_env.get(variable):
        return process_env
    try:
        found = run_cmd(["xcrun", "--sdk", sdk, "--show-sdk-path"], capture_output=True, text=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError) as error:
        raise RuntimeError(
            f"the stdlib payload for {target} needs the {sdk} SDK, and `xcrun --sdk {sdk} --show-sdk-path` cannot "
            f"locate it ({error}): install Xcode (the command-line tools alone have no iOS SDK) and select it with "
            f"`xcode-select`, or set {variable} to the SDK directory."
        ) from error
    path = found.stdout.strip()
    if not path:
        raise RuntimeError(f"`xcrun --sdk {sdk} --show-sdk-path` printed no path for {target}")
    return {**process_env, variable: path}


def build_stdlib_umbrella_wheel(
    plan: NativeBuildPlan, repo_root: Path, dist_dir: Path, process_env: dict[str, str]
) -> None:
    """Write the metadata-only `natpy-stdlib` umbrella wheel into `dist/natpy-stdlib` (`--emit umbrella-wheel`).
    Its extras name every published target, so it is published last, after the payloads of every leg."""
    wheel_dir = stdlib_wheel_dir(dist_dir)
    wheel_dir.mkdir(parents=True, exist_ok=True)
    argv = [
        str(plan.directories.executable_file), "--project", str(stdlib_project_dir(repo_root)),
        "--emit", "umbrella-wheel", "-o", str(wheel_dir),
    ]
    run_cmd(argv, cwd=repo_root, env=process_env)
