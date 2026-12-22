from __future__ import annotations

import logging
import os
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Final

from builder import fetch_support

"""Fetch/extract helper for the native AST bridge's CPython source tree.

NatPy's native parser/walker (src/frontend/parser_native.cpp) compiles a
hand-curated subset of CPython's own C sources (see the
CPYTHON_AST_SOURCES_COMMON list in builder/scons_main.py) against a real,
unmodified CPython checkout -- that checkout is never built or installed as
CPython itself, only read as a source of genuine C files.

This module resolves that checkout for the SCons build: if it's already
present and complete at the canonical cache path, it does nothing; otherwise
it downloads the pinned version's source release from python.org, checks it
against the pinned SHA-256 (builder/fetch_support.py), extracts it next to the
canonical directory and renames it into place. The release tarball is used, not
GitHub's archive of the tag, because only its bytes are fixed: python.org
publishes the digest, while GitHub generates tag archives on request.

Escapable for offline/repo-only builds via NATPY_SKIP_CPYTHON_FETCH -- the
native AST bridge is itself optional at the CLI level (NatPy falls back to a
python-subprocess parser when it isn't compiled in), so a machine that can't
reach python.org can still build `natpy` once the cache dir is populated by hand.
"""

CPYTHON_VERSION: Final = "3.14.6"
# The digest python.org publishes for the source release.
CPYTHON_SHA256: Final = "143b1dddefaec3bd2e21e3b839b34a2b7fb9842272883c576420d605e9f30c63"
SKIP_FETCH_ENV: Final = "NATPY_SKIP_CPYTHON_FETCH"


def _download_url(version: str) -> str:
    return f"https://www.python.org/ftp/python/{version}/Python-{version}.tar.xz"


def default_cpython_cache_dir(version: str = CPYTHON_VERSION) -> Path:
    """Return the canonical cache directory this build expects the extracted
    CPython source tree at, absent a NATPY_CPYTHON_SOURCE_DIR override."""
    home = Path(os.environ.get("USERPROFILE" if os.name == "nt" else "HOME", ""))
    return home / ".cache" / "natpy" / f"cpython-{version}"


def _is_complete(source_dir: Path) -> bool:
    return (source_dir / "Python" / "ast.c").exists()


def ensure_cpython_source(source_dir: Path) -> Path:
    """Ensure `source_dir` holds the extracted source tree of CPython CPYTHON_VERSION,
    downloading and extracting it if missing. Returns `source_dir` unchanged.

    Idempotent: does nothing beyond a log line if Python/ast.c already exists
    under source_dir. Raises SystemExit if NATPY_SKIP_CPYTHON_FETCH is set and
    the tree is missing (offline/repo-only builds must populate it by hand),
    and RuntimeError on a failed download, a file that is not the pinned one, or
    an incomplete extraction.
    """
    if _is_complete(source_dir):
        logging.info("natpy cpython: %s already present, skipping fetch", source_dir)
        return source_dir

    if os.environ.get(SKIP_FETCH_ENV):
        raise SystemExit(
            f"natpy cpython: {SKIP_FETCH_ENV} is set and {source_dir} is not populated "
            "(missing Python/ast.c) -- populate it by hand with an extracted CPython "
            f"{CPYTHON_VERSION} source tree, or unset {SKIP_FETCH_ENV} to let this build fetch it."
        )

    source_dir.parent.mkdir(parents=True, exist_ok=True)
    # Extracted beside its final place and renamed, so an interrupted extraction never looks like a complete tree.
    with tempfile.TemporaryDirectory(prefix="cpython-fetch-", dir=source_dir.parent) as scratch:
        archive_path = fetch_support.fetch_verified(
            _download_url(CPYTHON_VERSION), Path(scratch) / f"Python-{CPYTHON_VERSION}.tar.xz", CPYTHON_SHA256
        )
        logging.info("natpy cpython: extracting %s", archive_path)
        with tarfile.open(archive_path) as archive:
            archive.extractall(scratch, filter="data")

        extracted_dir = Path(scratch) / f"Python-{CPYTHON_VERSION}"
        if not _is_complete(extracted_dir):
            raise RuntimeError("natpy cpython: extraction incomplete; missing Python/ast.c in the archive")
        if source_dir.exists():
            shutil.rmtree(source_dir)
        extracted_dir.rename(source_dir)

    logging.info("natpy cpython: ready at %s", source_dir)
    return source_dir
