from __future__ import annotations

import logging
import os
import platform
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Final

from builder import fetch_support
from builder.model import run_cmd

"""Acquisition and resolution helpers for the cached Emscripten SDK that builds the stdlib payloads of the browser
target (`web-wasm32`, the `web` recipe of runtime/python/natpy_stdlib/pyproject.toml; see builder/BUILDER.md). Like
builder/mingw_support.py for llvm-mingw, the SDK is a cached, versioned build input: resolve a cache root, fetch and
install once, then hand back the environment a child process needs to find `em++` and `emar`.

Nothing in this module runs unless a leg builds a variant whose target is in `wheel_support.EMSCRIPTEN_TARGETS`.

The emsdk archive is only the installer: `emsdk.py install <version>` downloads the compiler, Node and (on Windows) a
Python of its own from Emscripten's storage without checking them. This module fetches those files itself, against the
digests pinned in EMSDK_PACKAGES, and leaves them where emsdk looks for a kept download (`EMSDK_KEEP_DOWNLOADS`); a file
emsdk fetched beyond them fails the build. Then `emsdk.py activate <version>` writes the `.emscripten` configuration
next to them, which `em++` reads from its own tree. An SDK the machine already has is used as is when `EMSDK` names
it.
"""

EMSDK_VERSION: Final = "7.0.0"
EMSDK_ROOT_ENV: Final = "EMSDK"
EMSDK_ARCHIVE_URL_ENV: Final = "NATPY_EMSDK_URL"
EMSDK_DEFAULT_URL: Final = f"https://github.com/emscripten-core/emsdk/archive/refs/tags/{EMSDK_VERSION}.zip"
EMSDK_SHA256_ENV: Final = "NATPY_EMSDK_SHA256"
EMSDK_SHA256: Final = "3cf141a315960187ee9f28efe19e68fa1b851aa9d7037bb034cfa946c5fd17f7"
_STORAGE: Final = "https://storage.googleapis.com/webassembly/emscripten-releases-builds"
_RELEASE: Final = "6afbd83493d647051772d491124187d4e9a0cda9"  # emscripten-releases-tags.json, EMSDK_VERSION


def _compiler_package(system: str, file_name: str, sha256: str) -> tuple[str, str, str]:
    """emsdk names the kept compiler archive `<release>-<file>` (`download_prefix` in its manifest)."""
    return f"{_STORAGE}/{system}/{_RELEASE}/{file_name}", f"{_RELEASE}-{file_name}", sha256


def _tool_package(file_name: str, sha256: str) -> tuple[str, str, str]:
    return f"{_STORAGE}/deps/{file_name}", file_name, sha256


# What `emsdk install EMSDK_VERSION` downloads on each host: (URL, kept file name, SHA-256). The Node digests are the ones
# nodejs.org publishes; Emscripten publishes none for the others, which were taken from its storage when the version was
# pinned. A new EMSDK_VERSION needs a new table.
EMSDK_PACKAGES: Final[dict[tuple[str, str], tuple[tuple[str, str, str], ...]]] = {
    ("Windows", "x86_64"): (
        _compiler_package("win", "wasm-binaries.zip", "ada8333d584467723321ffe8928fb9dfb64f50bb22cc7c720722aad7fb3163d5"),
        _tool_package("node-v24.19.0-win-x64.zip", "57f71ab3652e797d84acddc79c81cc9ff1c6ddb2a1974cdb83f00fee9bff4c73"),
        _tool_package("python-3.13.3-0-win-amd64.zip", "6fe7a540c6b8b185780467cf7495e884ee62316ec4abb19e1c735b8a77c62465"),
    ),
    ("Darwin", "arm64"): (
        _compiler_package("mac", "wasm-binaries-arm64.tar.xz", "6912ef524fc1173c2b60cd454b04a2e74160c09df73caeb6efc63c122ff88c57"),
        _tool_package("node-v24.19.0-darwin-arm64.tar.gz", "8294b7aa9b03997481c06babf1e8b270c859358f27da57a11509afe537ac381d"),
        _tool_package("python-3.13.3-0-macos-arm64.tar.gz", "2b0899d7ade9463b0c909ef23aeea27546a4f412637998d817a49718bc2bac19"),
    ),
    ("Darwin", "x86_64"): (
        _compiler_package("mac", "wasm-binaries.tar.xz", "699ec973cd8866e9b59a504379c84423a01ecdc02d5dff577d46b5a938b95dd2"),
        _tool_package("node-v24.19.0-darwin-x64.tar.gz", "d1b5e999db158c62fe8f7267a4476b035d8bd93b1a605bac24a3f0dd166e3316"),
        _tool_package("python-3.13.3-0-macos-x86_64.tar.gz", "d3f30e1b78354d6f74fae951175dc2bd22b386aafeab13edd6ac7c9613b0d33c"),
    ),
    ("Linux", "x86_64"): (
        _compiler_package("linux", "wasm-binaries.tar.xz", "6e7c6d26cf8bde31e6cf6a377c113f913cb2d30f4c2d671c1042e1c4bcd16495"),
        _tool_package("node-v24.19.0-linux-x64.tar.xz", "14b342e71204f811bde6153be8e04b62aef63c236fef92b55f9c83154b409647"),
    ),
    ("Linux", "arm64"): (
        _compiler_package("linux", "wasm-binaries-arm64.tar.xz", "db074bba292adcc5873afee310f2365fce580a978ae6f05f8da70b45d2568ae3"),
        _tool_package("node-v24.19.0-linux-arm64.tar.xz", "01443c1e1a29e531ccad5a46fefa6df490d2189c49f7955904aecdbb0fe86fdc"),
    ),
}
EMSCRIPTEN_SUBDIR: Final = Path("upstream") / "emscripten"


def resolve_emsdk_cache_root() -> Path:
    """Return the cache root this build uses for the Emscripten SDK, next to the llvm-mingw one
    (builder/mingw_support.py)."""
    home = Path(os.environ.get("USERPROFILE" if os.name == "nt" else "HOME", ""))
    return home / ".cache" / "natpy" / "emsdk"


def _archive_url() -> str:
    return os.environ.get(EMSDK_ARCHIVE_URL_ENV, EMSDK_DEFAULT_URL)


def _host_packages() -> tuple[tuple[str, str, str], ...]:
    machine = platform.machine().lower()
    architecture = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)
    host = (platform.system(), architecture)
    if host not in EMSDK_PACKAGES:
        raise RuntimeError(
            f"natpy emsdk: no Emscripten {EMSDK_VERSION} package is pinned for {host[0]} {host[1]}: install it yourself "
            f"and name it with {EMSDK_ROOT_ENV}"
        )
    return EMSDK_PACKAGES[host]


def _install_verified(script: Path, install_dir: Path) -> None:
    """Run `emsdk install` and `emsdk activate` over packages fetched and verified here."""
    downloads = script.parent / "downloads"
    packages = _host_packages()
    for url, file_name, sha256 in packages:
        fetch_support.fetch_verified(url, downloads / file_name, sha256)

    # emsdk.py is run by the interpreter of this build rather than through the `emsdk` launcher scripts, which a zip
    # extraction leaves without their executable bit.
    environment = {**os.environ, "EMSDK_KEEP_DOWNLOADS": "1"}
    for verb in ("install", "activate"):
        logging.info("natpy emsdk: emsdk %s %s", verb, EMSDK_VERSION)
        run_cmd([sys.executable, str(script), verb, EMSDK_VERSION], cwd=script.parent, env=environment, check=True)

    unexpected = sorted({path.name for path in downloads.iterdir()} - {file_name for _, file_name, _ in packages})
    if unexpected:
        shutil.rmtree(install_dir, ignore_errors=True)
        raise RuntimeError(f"natpy emsdk: emsdk downloaded files the build does not pin: {unexpected}")
    shutil.rmtree(downloads)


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
    marker holding the installer's SHA-256 short-circuits every call after the first; an install without it was not
    verified and is made again."""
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
    sha256 = fetch_support.pinned_sha256(EMSDK_SHA256, EMSDK_SHA256_ENV)
    install_dir = resolved_cache_root / "extracted" / f"emsdk-{EMSDK_VERSION}"
    marker_path = install_dir / ".complete"

    if marker_path.is_file() and marker_path.read_text(encoding="utf-8").strip() == sha256:
        script = _find_emsdk_script(install_dir)
        if script is not None and _has_compiler(script.parent):
            logging.info("natpy emsdk: %s already present, skipping fetch", script.parent)
            return script.parent

    archive_path = fetch_support.fetch_verified(
        url, resolved_cache_root / "downloads" / f"emsdk-{EMSDK_VERSION}.zip", sha256
    )

    logging.info("natpy emsdk: extracting %s", archive_path)
    shutil.rmtree(install_dir, ignore_errors=True)
    install_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(install_dir)

    script = _find_emsdk_script(install_dir)
    if script is None:
        raise RuntimeError(f"natpy emsdk: extraction incomplete; no emsdk.py found under {install_dir}")

    _install_verified(script, install_dir)

    if not _has_compiler(script.parent):
        raise RuntimeError(f"natpy emsdk: `emsdk install` left no compiler under {script.parent}")

    marker_path.write_text(sha256 + "\n", encoding="utf-8")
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
