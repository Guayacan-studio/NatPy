from __future__ import annotations

import logging
import platform
import subprocess
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from SCons.Script import Environment

"""Build-system vocabulary for NatPy's SCons build (see builder/BUILDER.md):
StrEnum platform/toolchain axes and a frozen BuildRequest whose create()
resolves policy once."""


class BuildMode(StrEnum):
    """High-level build flavor -- the single axis controlling optimization
    level, LTO, and debug-info emission (see scons_main.py's flag-selection
    block for the exact per-toolchain flags each one maps to):

    - LOCAL_DEBUG (default): no optimization, debug info. For local
      edit/compile/debug cycles.
    - TESTING: no optimization, no LTO, no debug info. What CI's Build/Test
      stages use. Deliberately NOT optimized, unlike its name might suggest:
      a real CI run measured -O3 turning MSVC's already-slow optimizer into
      a ~1hr leg (up from ~10min) once applied both to natpy itself and to
      every fixture's own compile (run_tests.py --mode) -- this mode only
      needs correctness, never runtime speed, so that cost bought nothing.
      The stdlib's generated C++ is also emitted without `#line`
      directives here (scons_main.py's stdlib codegen step): with no debug
      info there is nothing to attribute back to the `.py` source.
    - RETAIL: full optimization + LTO, no debug info. What `package` builds.
    """

    LOCAL_DEBUG = "local_debug"
    TESTING = "testing"
    RETAIL = "retail"


class HostPlatform(StrEnum):
    """Platform of the machine currently running the build graph."""

    WINDOWS = "windows"
    MACOS = "macos"
    LINUX = "linux"


class TargetPlatform(StrEnum):
    """Runtime family the resulting `natpy` executable is expected to run on
    (desktop only).
    """

    WINDOWS_DESKTOP = "windows-desktop"
    MACOS_DESKTOP = "macos-desktop"
    LINUX_DESKTOP = "linux-desktop"


class ToolchainKind(StrEnum):
    """Native toolchain family: Apple Clang/clang, LLVM-mingw clang, or MSVC.
    MSVC is only selected by an explicit `toolchain=msvc`."""

    CLANG = "clang"
    MINGW = "mingw"
    MSVC = "msvc"


class BackendKind(StrEnum):
    """The toolchain natpy's own backend stage (S7) uses for the stdlib bundles of the build tree and for the test
    harness, when it is not the one natpy itself is built with. `clang-cl` (LLVM for the MSVC ABI) is only a backend:
    natpy itself is not built with it."""

    CLANG_CL = "clang-cl"


def detect_host_platform() -> HostPlatform:
    """Normalize Python's host platform view into the build system's platform enum."""
    system_name = platform.system()
    if system_name == "Windows":
        return HostPlatform.WINDOWS
    if system_name == "Darwin":
        return HostPlatform.MACOS
    return HostPlatform.LINUX


def default_target_platform(host_platform: HostPlatform) -> TargetPlatform:
    """Choose the desktop runtime target that matches the current build host by default."""
    if host_platform == HostPlatform.WINDOWS:
        return TargetPlatform.WINDOWS_DESKTOP
    if host_platform == HostPlatform.MACOS:
        return TargetPlatform.MACOS_DESKTOP
    return TargetPlatform.LINUX_DESKTOP


def default_toolchain(host_platform: HostPlatform, target_platform: TargetPlatform) -> ToolchainKind:
    """Windows defaults to LLVM-mingw, every other target to clang."""
    if target_platform == TargetPlatform.WINDOWS_DESKTOP:
        return ToolchainKind.MINGW
    return ToolchainKind.CLANG


@dataclass(frozen=True)
class BuildRequest:
    """Canonical description of one build invocation after policy has been resolved."""

    mode: BuildMode
    host_platform: HostPlatform
    target_platform: TargetPlatform
    toolchain: ToolchainKind
    universal: bool = False
    tsan: bool = False
    coverage: bool = False
    backend: BackendKind | None = None

    def cache_key(self) -> str:
        """Return the request fingerprint used to partition cacheable build outputs."""
        key = self.compiler_key()
        if self.backend == BackendKind.CLANG_CL:
            # The stdlib bundles and the test work directories of the tree are clang-cl's, which share nothing with
            # those of the toolchain natpy is built with.
            key += "-clangcl"
        return key

    def compiler_key(self) -> str:
        """The part of cache_key() the objects of natpy and its unit tests depend on: everything but the backend, which
        decides only how natpy is used (the stdlib bundles and the harness). Trees of one mode/target/toolchain share
        those objects, so a `backend=clang-cl` build after a plain one only links natpy. Each tree keeps its own `bin/`:
        natpy finds the stdlib of its own tree beside it (`<exe>/../stdlib/bundles`)."""
        key = (
            f"{self.mode.value}-"
            f"{self.target_platform.value}-"
            f"{self.toolchain.value}"
        )
        if self.universal:
            # A universal build compiles every TU twice under the hood (once
            # per -arch), so it must not share a build_root with an ordinary
            # single-arch dev build of the same mode/platform/toolchain --
            # each would otherwise think the other's fat/thin objects were
            # already up to date.
            key += "-universal"
        if self.tsan:
            # -fsanitize=thread changes every TU's codegen and the runtime
            # it links against, exactly like `universal` above -- must not
            # share a build_root with a plain dev build of the same
            # mode/platform/toolchain.
            key += "-tsan"
        if self.coverage:
            # Instrumented objects, and the profiles their runs leave beside them (builder/coverage_support.py).
            key += "-coverage"
        return key

    @classmethod
    def create(
        cls,
        mode: str = "local_debug",
        target_platform: str | None = None,
        toolchain: str | None = None,
        universal: bool = False,
        tsan: bool = False,
        coverage: bool = False,
        backend: str | None = None,
    ) -> "BuildRequest":
        """Convert user-facing inputs (SCons ARGUMENTS) into the fully resolved
        request the build graph uses.

        `toolchain` (SCons ARGUMENTS `toolchain=clang|mingw|msvc`) wins over
        default_toolchain()'s platform-based pick when given.

        `universal` (SCons ARGUMENTS `universal=1`) requests a macOS
        arm64+x86_64 fat binary/archive build (`-arch x86_64 -arch arm64` on
        every compile+link, see scons_main.py's flag-selection block) --
        macOS-Clang-only, validated in scons_main.py's main() rather than
        here, since `default_toolchain()`/target-platform resolution is
        host-independent and this project's convention is to keep
        cross-cutting validation next to where the flags actually get
        applied.

        `tsan` (SCons ARGUMENTS `tsan=1`) rebuilds the natpy compiler itself
        (not a fixture's generated program) with ThreadSanitizer, for
        catching data races in the driver's own -j worker-pool stages (S1-S6
        parallel_for). This is how the native-AST-bridge subinterpreter-
        creation race fixed alongside this option's introduction
        (src/frontend/parser_native.cpp's ensure_thread_interpreter) was
        actually found and verified fixed -- see testing.md's "Catching
        driver concurrency bugs with tsan=1" section for the repro recipe.
        local_debug-only (LOCAL_DEBUG's already-unoptimized/-g profile is
        what TSan needs; RETAIL's `-flto` and TESTING's stripped build serve
        no purpose here), validated in scons_main.py's main() like `universal`.

        `coverage` (SCons ARGUMENTS `coverage=1`) instruments natpy's own sources with Clang source-based coverage, for
        the gate of testing.md's "Coverage of natpy's own sources". testing-only with a Clang toolchain, validated in
        scons_main.py's main() too.

        `backend` (SCons ARGUMENTS `backend=clang-cl`) builds the tree's stdlib bundles and runs the test harness with
        natpy's `--windows-toolchain clang-cl` instead of the toolchain natpy itself is built with (Windows desktop
        only, validated in scons_main.py's main()).
        """
        host_platform = detect_host_platform()
        resolved_target = (
            TargetPlatform(target_platform) if target_platform is not None else default_target_platform(host_platform)
        )
        if toolchain is not None:
            resolved_toolchain = ToolchainKind(toolchain)
        else:
            resolved_toolchain = default_toolchain(host_platform, resolved_target)
        return cls(
            mode=BuildMode(mode),
            host_platform=host_platform,
            target_platform=resolved_target,
            toolchain=resolved_toolchain,
            universal=universal,
            tsan=tsan,
            coverage=coverage,
            backend=BackendKind(backend) if backend else None,
        )


REQUEST_ENV_KEY = "NATPY_BUILD_REQUEST"


def request_from_env(env: Environment) -> BuildRequest:
    return env[REQUEST_ENV_KEY]


@dataclass
class NativeBuildDirectories:
    """Directory layout for one build, all under the request's `build_root` so
    two requests never share outputs. `stdlib_lib_dir`/`stdlib_obj_dir` hold
    the vendored miniz archive; `stdlib_bundles_dir`/`stdlib_bundle_work_dir`
    the merged and per-backend stdlib bundles (see BUILDER.md)."""

    build_root: Path
    output_dir: Path
    obj_dir: Path
    executable_file: Path
    stdlib_lib_dir: Path
    stdlib_obj_dir: Path
    stdlib_bundles_dir: Path
    stdlib_bundle_work_dir: Path
    # coverage=1 only: the raw profiles of every natpy process and unit test.
    profile_dir: Path


@dataclass
class NativeBuildPlan:
    """Resolved native build description that scons_main consumes to assemble the
    SCons graph, so build-policy decisions (paths, request) live in one place."""

    request: BuildRequest
    directories: NativeBuildDirectories


def _executable_name(target_platform: TargetPlatform) -> str:
    return "natpy.exe" if target_platform == TargetPlatform.WINDOWS_DESKTOP else "natpy"


def build_plan_for_request(request: BuildRequest, repo_root: Path) -> NativeBuildPlan:
    """Resolve the on-disk layout for `request`, rooted at `repo_root / "build"`
    so this build's outputs stay out-of-tree. Each distinct request gets its
    own subdirectory, keyed by `cache_key()`."""
    build_root = repo_root / "build" / "scons" / request.cache_key()
    output_dir = build_root / "bin"
    # The objects of natpy and its unit tests depend on compiler_key() only (no backend).
    obj_dir = repo_root / "build" / "scons" / request.compiler_key() / "obj"
    executable_file = output_dir / _executable_name(request.target_platform)
    stdlib_lib_dir = build_root / "stdlib" / "lib"
    stdlib_obj_dir = build_root / "stdlib" / "obj"
    stdlib_bundles_dir = build_root / "stdlib" / "bundles"
    stdlib_bundle_work_dir = build_root / "stdlib" / "bundle-work"
    return NativeBuildPlan(
        request=request,
        directories=NativeBuildDirectories(
            build_root=build_root,
            output_dir=output_dir,
            obj_dir=obj_dir,
            executable_file=executable_file,
            stdlib_lib_dir=stdlib_lib_dir,
            stdlib_obj_dir=stdlib_obj_dir,
            stdlib_bundles_dir=stdlib_bundles_dir,
            stdlib_bundle_work_dir=stdlib_bundle_work_dir,
            profile_dir=build_root / "profile",
        ),
    )


BUILD_PLAN_ENV_KEY = "BUILD_PLAN"


def build_plan_from_env(env: Environment) -> NativeBuildPlan:
    return env[BUILD_PLAN_ENV_KEY]


def run_cmd(cmd: list[str], cwd: Path | None = None, capture_output=False, text=True, check=True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    logging.info("Run: " + subprocess.list2cmdline(cmd))
    logging.info("cwd: " + str(cwd)) if cwd else None
    logging.debug("env: " + str(env)) if env else None
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=capture_output,
        text=text,
        check=check,
        env=env,
    )
