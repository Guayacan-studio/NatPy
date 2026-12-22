from __future__ import annotations

import logging
import os
import shutil
import urllib.parse
import zipfile
from pathlib import Path
from typing import Final

from builder import fetch_support

"""Acquisition and resolution helpers for the cached llvm-mingw toolchain used
by NatPy's Windows target build (see builder/BUILDER.md). A `mingw`-toolchain
build should not depend on a compiler installed outside this project's own
workflow -- this module treats llvm-mingw as a cached, versioned build input
the same way builder/cpython_ast_support.py treats the CPython AST bridge
source: resolve a cache root, download+extract once, then hand back the tool
paths/environment SCons should point at.

Windows-target-only: nothing in this module runs unless something calls
prepare_llvm_mingw_toolchain() -- builder/scons_main.py only does that when the
resolved toolchain is ToolchainKind.MINGW, so a macOS/Linux host build never
touches it.

The default archive is upstream llvm-mingw's pinned GitHub release;
`NATPY_LLVM_MINGW_URL` points the build at a mirror instead. Its SHA-256 is pinned
here (builder/fetch_support.py); `NATPY_LLVM_MINGW_SHA256` names another one for an
archive that is deliberately not the pinned release.
"""

LLVM_MINGW_ARCHIVE_URL_ENV: Final = "NATPY_LLVM_MINGW_URL"
LLVM_MINGW_DEFAULT_URL: Final = (
    "https://github.com/mstorsjo/llvm-mingw/releases/download/20260407/"
    "llvm-mingw-20260407-ucrt-x86_64.zip"
)
LLVM_MINGW_SHA256_ENV: Final = "NATPY_LLVM_MINGW_SHA256"
# The digest GitHub publishes for the release asset.
LLVM_MINGW_SHA256: Final = "3fc6e54b5f1102089d4d37095ba49f7b24e22290da78178b514a86b3126c6d9e"
LLVM_MINGW_TRIPLE: Final = "x86_64-w64-mingw32"
LLVM_MINGW_RUNTIME_DLLS: Final = (
    "libc++.dll",
    "libomp.dll",
    "libunwind.dll",
    "libwinpthread-1.dll",
    "libclang_rt.asan_dynamic-x86_64.dll",
)


def resolve_llvm_mingw_cache_root() -> Path:
    """Return the cache root this build uses for the llvm-mingw toolchain,
    mirroring the ~/.cache/natpy/cpython-3.14.6/ convention used for the native
    AST bridge source (see builder/cpython_ast_support.py)."""
    home = Path(os.environ.get("USERPROFILE" if os.name == "nt" else "HOME", ""))
    return home / ".cache" / "natpy" / "llvm-mingw"


def _archive_url() -> str:
    return os.environ.get(LLVM_MINGW_ARCHIVE_URL_ENV, LLVM_MINGW_DEFAULT_URL)


def _archive_stem(url: str) -> str:
    name = Path(urllib.parse.urlparse(url).path).name
    return name[: -len(".zip")] if name.endswith(".zip") else name


def expected_llvm_mingw_root(cache_root: Path | None = None) -> Path:
    """Return the extracted toolchain root path, valid whether or not it has
    been materialized yet -- callers can reference it before
    prepare_llvm_mingw_toolchain() has actually run."""
    resolved_cache_root = cache_root or resolve_llvm_mingw_cache_root()
    return resolved_cache_root / "extracted" / _archive_stem(_archive_url())


def _find_bin_dir(install_dir: Path) -> Path | None:
    """Locate the extracted toolchain's bin/ directory, whatever depth the
    archive's own top-level folder puts it at."""
    for candidate in install_dir.rglob(f"{LLVM_MINGW_TRIPLE}-clang++*"):
        if candidate.is_file():
            return candidate.parent
    return None


def prepare_llvm_mingw_toolchain(cache_root: Path | None = None) -> Path:
    """Download and extract the llvm-mingw toolchain once, then reuse it for
    every subsequent mingw build. Idempotent: a `.complete` marker in the
    extracted tree, holding the archive's SHA-256, short-circuits every call
    after the first; a tree without that digest was not verified and is
    extracted again."""
    resolved_cache_root = cache_root or resolve_llvm_mingw_cache_root()
    url = _archive_url()
    sha256 = fetch_support.pinned_sha256(LLVM_MINGW_SHA256, LLVM_MINGW_SHA256_ENV)
    archive_name = Path(urllib.parse.urlparse(url).path).name
    install_dir = resolved_cache_root / "extracted" / _archive_stem(url)
    marker_path = install_dir / ".complete"

    if marker_path.is_file() and marker_path.read_text(encoding="utf-8").strip() == sha256:
        logging.info("natpy mingw: %s already present, skipping fetch", install_dir)
        return install_dir

    archive_path = fetch_support.fetch_verified(url, resolved_cache_root / "downloads" / archive_name, sha256)

    logging.info("natpy mingw: extracting %s", archive_path)
    shutil.rmtree(install_dir, ignore_errors=True)
    install_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(install_dir)

    if _find_bin_dir(install_dir) is None:
        raise RuntimeError(
            f"natpy mingw: extraction incomplete; no {LLVM_MINGW_TRIPLE}-clang++ found under {install_dir}"
        )

    marker_path.write_text(sha256 + "\n", encoding="utf-8")
    logging.info("natpy mingw: ready at %s", install_dir)
    return install_dir


def resolve_llvm_mingw_bin_dir(toolchain_root: Path, *, require_exists: bool = True) -> Path:
    """Return the bin directory containing the cross-compilation executables."""
    bin_dir = _find_bin_dir(toolchain_root)
    if bin_dir is not None:
        return bin_dir
    if require_exists:
        raise FileNotFoundError(f"natpy mingw: no llvm-mingw bin directory found under {toolchain_root}")
    # Best-effort guess for callers that only need a plausible path string
    # before the toolchain has actually been extracted.
    return toolchain_root / "bin"


def resolve_llvm_mingw_runtime_dlls(toolchain_root: Path) -> list[Path]:
    """Return the mingw runtime DLLs a linked executable needs alongside it at runtime.

    llvm-mingw links executables against libc++/libunwind/libomp/libwinpthread instead of
    the MSVC runtime, so those DLLs must be bundled next to the executable or it will fail
    to start on machines that don't have the toolchain installed. The AddressSanitizer runtime
    is included: an executable built with `-fsanitize=address` imports it, and the test harness
    (which puts this directory on `PATH`) would otherwise only find it if the agent's own `PATH`
    happened to name the toolchain's `bin`.
    """
    target_bin_dir = toolchain_root / LLVM_MINGW_TRIPLE / "bin"
    host_bin_dir = resolve_llvm_mingw_bin_dir(toolchain_root, require_exists=False)
    runtime_dlls = list[Path]()
    for dll_name in LLVM_MINGW_RUNTIME_DLLS:
        candidate = target_bin_dir / dll_name
        if not candidate.is_file():
            candidate = host_bin_dir / dll_name
        if candidate.is_file():
            runtime_dlls.append(candidate)

    return runtime_dlls


def resolve_llvm_mingw_runtime_dirs(toolchain_root: Path) -> list[Path]:
    """Return the toolchain's own directories holding its runtime DLLs (the host `bin/` and, when the layout has it,
    `<triple>/bin/`), in the order a process should search them.

    A program this toolchain built imports libc++.dll, libunwind.dll and libwinpthread-1.dll by bare name, so
    Windows takes the first copy on `PATH` when none sits next to the executable. Another llvm-mingw install
    earlier on `PATH` holds older copies of the same names, and a program built against the newer headers then
    dies with STATUS_ENTRYPOINT_NOT_FOUND (0xC0000139). Whatever runs a freshly built program puts these
    directories first."""
    host_bin_dir = resolve_llvm_mingw_bin_dir(toolchain_root, require_exists=False)
    candidates = [
        host_bin_dir,
        host_bin_dir.parent / LLVM_MINGW_TRIPLE / "bin",
        toolchain_root / LLVM_MINGW_TRIPLE / "bin",
    ]
    dirs = list[Path]()
    for candidate in candidates:
        if candidate.is_dir() and candidate not in dirs:
            dirs.append(candidate)
    return dirs


def resolve_llvm_mingw_tool_variables(toolchain_root: Path) -> dict[str, str]:
    """Describe the compiler/linker/archiver/resource-compiler executables SCons should use for a
    mingw-toolchain build, replacing the bare `x86_64-w64-mingw32-clang(++)`
    PATH lookup builder/scons_main.py's _select_compilers() otherwise assumes
    is already installed on the host."""
    bin_dir = resolve_llvm_mingw_bin_dir(toolchain_root, require_exists=False)
    exe = ".exe" if os.name == "nt" else ""
    return {
        "CC": str(bin_dir / f"{LLVM_MINGW_TRIPLE}-clang{exe}"),
        "CXX": str(bin_dir / f"{LLVM_MINGW_TRIPLE}-clang++{exe}"),
        "LINK": str(bin_dir / f"{LLVM_MINGW_TRIPLE}-clang++{exe}"),
        "AR": str(bin_dir / f"{LLVM_MINGW_TRIPLE}-llvm-ar{exe}"),
        "RANLIB": str(bin_dir / f"{LLVM_MINGW_TRIPLE}-llvm-ranlib{exe}"),
        # The resource compiler of src/natpy.rc (scons_main.py), an llvm-windres front end.
        "RC": str(bin_dir / f"{LLVM_MINGW_TRIPLE}-windres{exe}"),
    }
