from __future__ import annotations

import logging
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Final

from builder.model import run_cmd

"""Acquisition and resolution helpers for the cached Emscripten SDK that builds the stdlib payloads of the browser
target (`web-wasm32`, the `web` recipe of runtime/python/natpy_stdlib/pyproject.toml; see builder/BUILDER.md). Like
builder/mingw_support.py for llvm-mingw, the SDK is a cached, versioned build input: resolve a cache root, fetch and
install once, then hand back the environment a child process needs to find `em++` and `emar`.

Nothing in this module runs unless a leg builds a variant whose target is in `wheel_support.EMSCRIPTEN_TARGETS`.

The emsdk archive is only the installer: `emsdk.py install <version>` downloads the compiler, Node and (on Windows) a
Python of its own from Emscripten's storage, and `emsdk.py activate <version>` writes the `.emscripten` configuration
next to them, which `em++` reads from its own tree. An SDK the machine already has is used as is when `EMSDK` names
it.
"""

EMSDK_VERSION: Final = "7.0.0"
EMSDK_ROOT_ENV: Final = "EMSDK"
EMSDK_ARCHIVE_URL_ENV: Final = "NATPY_EMSDK_URL"
EMSDK_DEFAULT_URL: Final = f"https://github.com/emscripten-core/emsdk/archive/refs/tags/{EMSDK_VERSION}.zip"
EMSCRIPTEN_SUBDIR: Final = Path("upstream") / "emscripten"


def resolve_emsdk_cache_root() -> Path:
    """Return the cache root this build uses for the Emscripten SDK, next to the llvm-mingw one
    (builder/mingw_support.py)."""
    home = Path(os.environ.get("USERPROFILE" if os.name == "nt" else "HOME", ""))
    return home / ".cache" / "natpy" / "emsdk"


def _archive_url() -> str:
    return os.environ.get(EMSDK_ARCHIVE_URL_ENV, EMSDK_DEFAULT_URL)


def _download(url: str, destination: Path) -> None:
    """Download one URL to disk, falling back to curl for hosts whose Python build lacks a working CA bundle
    (mirrors mingw_support._download)."""
    try:
        urllib.request.urlretrieve(url, destination)
    except urllib.error.URLError as exc:
        logging.warning("natpy emsdk: python download of %s failed (%s); retrying with curl", url, exc)
        curl = shutil.which("curl") or shutil.which("curl.exe")
        if curl is None:
            raise RuntimeError(f"natpy emsdk: failed to download {url}: {exc}, and no curl on PATH to retry") from exc

        run_cmd([curl, "-fL", "-o", str(destination), url], check=True)


def _has_compiler(root: Path) -> bool:
    return (root / EMSCRIPTEN_SUBDIR / "em++.py").is_file() and (root / ".emscripten").is_file()


def _find_emsdk_script(install_dir: Path) -> Path | None:
    """Locate `emsdk.py`, whatever top-level folder the archive puts it in."""
    for candidate in install_dir.rglob("emsdk.py"):
        if candidate.is_file():
            return candidate
    return None


def prepare_emsdk(process_env: dict[str, str], cache_root: Path | None = None) -> Path:
    """Return the root of an installed and activated emsdk: the one `EMSDK` names in `process_env` when it holds a
    compiler, otherwise this build's own, downloaded and installed once at `EMSDK_VERSION`. Idempotent: a `.complete`
    marker short-circuits every call after the first."""
    named = process_env.get(EMSDK_ROOT_ENV, "")
    if named:
        root = Path(named)
        if not _has_compiler(root):
            raise RuntimeError(
                f"natpy emsdk: {EMSDK_ROOT_ENV}={named} holds no activated Emscripten "
                f"(no {EMSCRIPTEN_SUBDIR.as_posix()}/em++.py or no .emscripten): run `emsdk install` and "
                f"`emsdk activate` there, or unset {EMSDK_ROOT_ENV} to let the build fetch its own"
            )
        logging.info("natpy emsdk: using %s (from %s)", root, EMSDK_ROOT_ENV)
        return root

    resolved_cache_root = cache_root or resolve_emsdk_cache_root()
    url = _archive_url()
    archive_name = Path(urllib.parse.urlparse(url).path).name
    install_dir = resolved_cache_root / "extracted" / f"emsdk-{EMSDK_VERSION}"
    marker_path = install_dir / ".complete"

    if marker_path.exists():
        script = _find_emsdk_script(install_dir)
        if script is not None and _has_compiler(script.parent):
            logging.info("natpy emsdk: %s already present, skipping fetch", script.parent)
            return script.parent

    downloads_dir = resolved_cache_root / "downloads"
    downloads_dir.mkdir(parents=True, exist_ok=True)
    archive_path = downloads_dir / f"emsdk-{archive_name}"

    if not archive_path.exists() or not zipfile.is_zipfile(archive_path):
        logging.info("natpy emsdk: downloading %s", url)
        tmp_path = archive_path.with_suffix(archive_path.suffix + ".part")
        _download(url, tmp_path)
        tmp_path.replace(archive_path)

    if not zipfile.is_zipfile(archive_path):
        raise RuntimeError(f"natpy emsdk: downloaded payload at {archive_path} is not a valid zip archive")

    logging.info("natpy emsdk: extracting %s", archive_path)
    shutil.rmtree(install_dir, ignore_errors=True)
    install_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(install_dir)

    script = _find_emsdk_script(install_dir)
    if script is None:
        raise RuntimeError(f"natpy emsdk: extraction incomplete; no emsdk.py found under {install_dir}")

    # emsdk.py is run by the interpreter of this build rather than through the `emsdk` launcher scripts, which a zip
    # extraction leaves without their executable bit.
    for verb in ("install", "activate"):
        logging.info("natpy emsdk: emsdk %s %s", verb, EMSDK_VERSION)
        run_cmd([sys.executable, str(script), verb, EMSDK_VERSION], cwd=script.parent, check=True)

    if not _has_compiler(script.parent):
        raise RuntimeError(f"natpy emsdk: `emsdk install` left no compiler under {script.parent}")

    marker_path.touch()
    logging.info("natpy emsdk: ready at %s", script.parent)
    return script.parent


def read_emscripten_config(emsdk_root: Path) -> dict[str, str]:
    """The `NAME = '<path>'` entries of the `.emscripten` file `emsdk activate` writes (NODE_JS, PYTHON, LLVM_ROOT,
    ...), with `$CFGDIR` -- the directory of the file -- expanded."""
    entries: dict[str, str] = {}
    for line in (emsdk_root / ".emscripten").read_text(encoding="utf-8").splitlines():
        name, separator, value = line.partition("=")
        value = value.strip()
        if not separator or len(value) < 2 or value[0] not in "'\"" or value[-1] != value[0]:
            continue
        entries[name.strip()] = value[1:-1].replace("$CFGDIR", emsdk_root.as_posix())
    return entries


def emscripten_environment(emsdk_root: Path, process_env: dict[str, str]) -> dict[str, str]:
    """`process_env` with what a child needs to run the Emscripten of `emsdk_root`: its compiler directory first on
    PATH (the `web` recipe names `em++` and `emar` bare), `EMSDK`, and `EMSDK_PYTHON` when the SDK brought a Python
    (the launchers of `em++` otherwise take whichever `python` PATH has)."""
    environment = dict(process_env)
    path_key = next((key for key in environment if key.upper() == "PATH"), "PATH")
    compiler_dir = str(emsdk_root / EMSCRIPTEN_SUBDIR)
    environment[path_key] = os.pathsep.join(part for part in (compiler_dir, environment.get(path_key, "")) if part)
    environment[EMSDK_ROOT_ENV] = str(emsdk_root)
    python = read_emscripten_config(emsdk_root).get("PYTHON", "")
    if python and Path(python).is_file():
        environment["EMSDK_PYTHON"] = python
    return environment


def resolve_node(emsdk_root: Path) -> Path:
    """The Node the SDK installed, which runs what `em++` links."""
    node = read_emscripten_config(emsdk_root).get("NODE_JS", "")
    if not node or not Path(node).is_file():
        raise RuntimeError(f"natpy emsdk: {emsdk_root / '.emscripten'} names no NODE_JS that exists")
    return Path(node)
