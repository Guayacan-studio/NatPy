from __future__ import annotations

import logging
import os
import platform
import shutil
import stat
import zipfile
from pathlib import Path
from typing import Final

from builder import fetch_support

"""Acquisition of the Android NDK that builds the stdlib payloads of the Android targets (the `android-*` recipes of
runtime/python/natpy_stdlib/pyproject.toml; see builder/BUILDER.md). Like builder/mingw_support.py for llvm-mingw, the
NDK is a cached, versioned build input, checked against a pinned SHA-256 (builder/fetch_support.py).

Nothing in this module runs unless a leg builds an Android variant. Using the NDK means accepting the Android Software
Development Kit License Agreement (https://developer.android.com/studio/terms).

The recipes read the directory of its programs from `NDK_BIN`; one the environment already names is used as is. The
`ANDROID_NDK_HOME` of a machine is not: a hosted runner sets it to whatever NDK its image carries.
"""

NDK_VERSION: Final = "r30"
NDK_BIN_ENV: Final = "NDK_BIN"
# Google publishes SHA-1 digests, which these files had when their SHA-256 was pinned. A new NDK_VERSION needs a new table.
NDK_PACKAGES: Final[dict[str, tuple[str, str, str]]] = {  # system: (archive, SHA-256, host tag)
    "Linux": (
        f"android-ndk-{NDK_VERSION}-linux.zip",
        "753611f410d002cfcd3f3dc2ef49aad532089d3180b436c060a90bf0fcb64df2",
        "linux-x86_64",
    ),
    "Windows": (
        f"android-ndk-{NDK_VERSION}-windows.zip",
        "b830098aaf18b67a42eb831c404e15e5f2990a474f054ac145b0bc957ac6d729",
        "windows-x86_64",
    ),
}
_STORAGE: Final = "https://dl.google.com/android/repository"


def resolve_ndk_cache_root() -> Path:
    """The cache root of the NDK, next to the llvm-mingw one (builder/mingw_support.py)."""
    home = Path(os.environ.get("USERPROFILE" if os.name == "nt" else "HOME", ""))
    return home / ".cache" / "natpy" / "ndk"


def _extract(archive_path: Path, destination: Path) -> None:
    """Extract a zip with its permissions and symbolic links, which `ZipFile.extractall` drops: the NDK's `clang++` is a
    link to `clang`."""
    root = destination.resolve()
    with zipfile.ZipFile(archive_path) as archive:
        for member in archive.infolist():
            mode = member.external_attr >> 16
            if not stat.S_ISLNK(mode):
                extracted = Path(archive.extract(member, root))
                if os.name != "nt" and extracted.is_file() and mode & 0o111:
                    extracted.chmod(0o755)
                continue
            link = root / member.filename
            target = archive.read(member).decode("utf-8")
            if not (link.parent / target).resolve().is_relative_to(root):
                raise RuntimeError(f"natpy ndk: {member.filename} in {archive_path.name} links outside of the archive")
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)


def prepare_ndk_bin(process_env: dict[str, str], cache_root: Path | None = None) -> Path:
    """The directory of the NDK's `clang++` and `llvm-ar`: the one `NDK_BIN` names in `process_env`, otherwise that of
    this build's own NDK, downloaded and extracted once. A `.complete` marker holding the archive's SHA-256 short-circuits
    every call after the first."""
    suffix = ".exe" if os.name == "nt" else ""
    if named := process_env.get(NDK_BIN_ENV, ""):
        if not (Path(named) / f"clang++{suffix}").is_file():
            raise RuntimeError(f"natpy ndk: {NDK_BIN_ENV}={named} holds no clang++{suffix}")
        return Path(named)
    if platform.system() not in NDK_PACKAGES or platform.machine().lower() not in ("x86_64", "amd64"):
        raise RuntimeError(
            f"natpy ndk: no NDK is pinned for {platform.system()} {platform.machine()}: install one and name its "
            f"toolchains/llvm/prebuilt/<host>/bin with {NDK_BIN_ENV}"
        )
    archive_name, sha256, host_tag = NDK_PACKAGES[platform.system()]
    root = cache_root or resolve_ndk_cache_root()
    install_dir = root / "extracted" / f"android-ndk-{NDK_VERSION}"
    marker = install_dir / ".complete"
    bin_dir = install_dir / f"android-ndk-{NDK_VERSION}" / "toolchains" / "llvm" / "prebuilt" / host_tag / "bin"
    if not (marker.is_file() and marker.read_text(encoding="utf-8").strip() == sha256):
        archive_path = fetch_support.fetch_verified(f"{_STORAGE}/{archive_name}", root / "downloads" / archive_name, sha256)
        logging.info("natpy ndk: extracting %s", archive_path)
        shutil.rmtree(install_dir, ignore_errors=True)
        install_dir.mkdir(parents=True)
        _extract(archive_path, install_dir)
        marker.write_text(sha256 + "\n", encoding="utf-8")
    if not (bin_dir / f"clang++{suffix}").is_file():
        raise RuntimeError(f"natpy ndk: extraction incomplete; no clang++{suffix} in {bin_dir}")
    return bin_dir


def ndk_environment(process_env: dict[str, str]) -> dict[str, str]:
    """`process_env` with the variable the `android-*` recipes read."""
    return {**process_env, NDK_BIN_ENV: prepare_ndk_bin(process_env).as_posix()}
