from __future__ import annotations

import logging
import os
import shutil
import subprocess
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Final

from builder.model import run_cmd

"""Fetch/extract helper for the native AST bridge's CPython source tree.

NatPy's native parser/walker (src/frontend/parser_native.cpp) compiles a
hand-curated subset of CPython's own C sources (see the
CPYTHON_AST_SOURCES_COMMON list in builder/scons_main.py) against a real,
unmodified CPython checkout -- that checkout is never built or installed as
CPython itself, only read as a source of genuine C files.

This module resolves that checkout for the SCons build: if it's already
present and complete at the canonical cache path, it does nothing; otherwise
it downloads the pinned version's tag archive from GitHub, extracts it next to
the canonical directory, renames it into place if needed, and verifies the
expected layout.

Escapable for offline/repo-only builds via NATPY_SKIP_CPYTHON_FETCH -- the
native AST bridge is itself optional at the CLI level (NatPy falls back to a
python-subprocess parser when it isn't compiled in), so a machine that can't
reach GitHub can still build `natpy` once the cache dir is populated by hand.
"""

CPYTHON_VERSION: Final = "3.14.6"
SKIP_FETCH_ENV: Final = "NATPY_SKIP_CPYTHON_FETCH"


def _download_url(version: str) -> str:
    return f"https://github.com/python/cpython/archive/refs/tags/v{version}.zip"


def default_cpython_cache_dir(version: str = CPYTHON_VERSION) -> Path:
    """Return the canonical cache directory this build expects the extracted
    CPython source tree at, absent a NATPY_CPYTHON_SOURCE_DIR override."""
    home = Path(os.environ.get("USERPROFILE" if os.name == "nt" else "HOME", ""))
    return home / ".cache" / "natpy" / f"cpython-{version}"


def _is_complete(source_dir: Path) -> bool:
    return (source_dir / "Python" / "ast.c").exists()


def _download(url: str, destination: Path) -> None:
    """Download one URL to disk, falling back to curl for hosts whose Python
    build lacks a working CA bundle (a real, hit-in-testing failure mode on
    at least one python.org macOS install; mirrors mingw_support._download)."""
    try:
        urllib.request.urlretrieve(url, destination)
    except urllib.error.URLError as exc:
        logging.warning("natpy cpython: python download of %s failed (%s); retrying with curl", url, exc)
        curl = shutil.which("curl") or shutil.which("curl.exe")
        if curl is None:
            raise RuntimeError(f"natpy cpython: failed to download {url}: {exc}, and no curl on PATH to retry") from exc

        run_cmd([curl, "-fL", "-o", str(destination), url], check=True)


def ensure_cpython_source(
    source_dir: Path,
    *,
    version: str = CPYTHON_VERSION,
    download_url: str | None = None,
) -> Path:
    """Ensure `source_dir` holds an extracted CPython `version` source tree,
    downloading and extracting it if missing. Returns `source_dir` unchanged.

    Idempotent: does nothing beyond a log line if Python/ast.c already exists
    under source_dir. Raises SystemExit if NATPY_SKIP_CPYTHON_FETCH is set and
    the tree is missing (offline/repo-only builds must populate it by hand),
    and RuntimeError on a failed download or an incomplete extraction.
    """
    if _is_complete(source_dir):
        logging.info("natpy cpython: %s already present, skipping fetch", source_dir)
        return source_dir

    if os.environ.get(SKIP_FETCH_ENV):
        raise SystemExit(
            f"natpy cpython: {SKIP_FETCH_ENV} is set and {source_dir} is not populated "
            "(missing Python/ast.c) -- populate it by hand with an extracted CPython "
            f"{version} source tree, or unset {SKIP_FETCH_ENV} to let this build fetch it."
        )

    url = download_url or _download_url(version)
    parent_dir = source_dir.parent
    parent_dir.mkdir(parents=True, exist_ok=True)
    zip_path = parent_dir / f"cpython-v{version}.zip"

    logging.info("natpy cpython: downloading %s", url)
    try:
        _download(url, zip_path)
    except (RuntimeError, subprocess.CalledProcessError, OSError) as exc:
        zip_path.unlink(missing_ok=True)
        raise RuntimeError(f"natpy cpython: download failed from {url}: {exc}") from exc

    logging.info("natpy cpython: extracting %s", zip_path)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(parent_dir)
    except zipfile.BadZipFile as exc:
        raise RuntimeError(f"natpy cpython: {zip_path} is not a valid zip archive: {exc}") from exc
    finally:
        zip_path.unlink(missing_ok=True)

    # GitHub tag archives extract to a directory named after the tag, e.g.
    # cpython-3.14.6 -- rename into the canonical location if that differs.
    extracted_dir = parent_dir / f"cpython-{version}"
    if extracted_dir != source_dir and extracted_dir.exists():
        if source_dir.exists():
            shutil.rmtree(source_dir)
        extracted_dir.rename(source_dir)

    if not _is_complete(source_dir):
        raise RuntimeError(f"natpy cpython: extraction incomplete; missing Python/ast.c under {source_dir}")

    logging.info("natpy cpython: ready at %s", source_dir)
    return source_dir
