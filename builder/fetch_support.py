from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Final

"""Verified downloads for everything the build fetches (the LLVM-mingw toolchain, the Emscripten SDK, CPython's source).

Every file has a SHA-256 pinned next to its URL, and `fetch_verified` is the only way one reaches an extraction: a file
whose content differs is deleted and the build stops. An archive kept from an earlier run is checked again, so a damaged
or replaced cache entry is never used. A mirror (`NATPY_LLVM_MINGW_URL`, `NATPY_EMSDK_URL`) serves the same bytes and so
the same digest; `pinned_sha256` reads the variable that names another one for a deliberately different archive.
"""

_SHA256: Final = re.compile(r"[0-9a-f]{64}")


class ChecksumMismatch(RuntimeError):
    """A downloaded file is not the one the build pins."""


def sha256_of(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def pinned_sha256(default: str, override_env: str) -> str:
    """The digest to require: `default`, or the one the environment variable `override_env` holds."""
    value = os.environ.get(override_env, "").strip().lower() or default
    if not _SHA256.fullmatch(value):
        raise ValueError(f"{override_env} is not a SHA-256 digest (64 hexadecimal digits): {value!r}")
    return value


def _download(url: str, destination: Path) -> None:
    """Download one URL to disk, falling back to curl for hosts whose Python build lacks a working CA bundle (some
    python.org macOS installs; curl ships with macOS and Windows)."""
    try:
        urllib.request.urlretrieve(url, destination)
    except urllib.error.URLError as exc:
        logging.warning("natpy fetch: python download of %s failed (%s); retrying with curl", url, exc)
        curl = shutil.which("curl") or shutil.which("curl.exe")
        if curl is None:
            raise RuntimeError(f"natpy fetch: failed to download {url}: {exc}, and no curl on PATH to retry") from exc

        subprocess.run([curl, "-fL", "-o", str(destination), url], check=True)


def fetch_verified(url: str, destination: Path, sha256: str) -> Path:
    """Return `destination` holding the file of `url`, whose SHA-256 is `sha256`. A file already there is reused when it
    has that digest and downloaded again otherwise. Raises ChecksumMismatch, leaving nothing behind, when the download
    has another one."""
    if destination.is_file():
        if sha256_of(destination) == sha256:
            logging.info("natpy fetch: %s is cached and verified", destination)
            return destination
        logging.warning("natpy fetch: the cached %s does not have the pinned SHA-256; downloading it again", destination)

    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".part")
    logging.info("natpy fetch: downloading %s", url)
    try:
        _download(url, partial)
        actual = sha256_of(partial)
        if actual != sha256:
            raise ChecksumMismatch(
                f"natpy fetch: {url} has SHA-256 {actual}, but the build pins {sha256}: the file was changed or damaged "
                "on the way, and it is not used"
            )
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)
    return destination
