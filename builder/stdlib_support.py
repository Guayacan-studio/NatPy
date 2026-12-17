from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

"""Stdlib codegen/library helpers for NatPy's SCons build (see
builder/BUILDER.md's "stdlib codegen"/"stdlib library" sections). The
contract: read the checked-in, explicit `runtime/python/natpy_stdlib/MANIFEST`
(never a build-driving glob), map each `.py` to its known generated `.h`/`.cpp`
output path per the module-to-file-path convention (AGENTS.md's "Modules emit
`#include`..." point), and hand `scons_main.py` a fixed, computable output
list it can wire into `env.Command`/`env.Library` with real `Depends` edges.

NatPy's memory-model backend (AGENTS.md's "Build / runtime-library
expectations") is selected by the `--no-gc` CLI flag at C++-emission time,
but the emitted C++ itself does not vary by backend -- codegen
(`src/codegen/*.cpp`) has no `no_gc` branch anywhere. The backend only
changes which `#ifdef NATPY_RT_NO_GC` arm of `runtime/include/natpy_rt/*.h`
gets compiled in. So `enumerate_stdlib_modules()` below stays backend-
agnostic and is called exactly once: the same generated `.h`/`.cpp` set is
compiled twice by `scons_main.py`, once plain and once with
`-DNATPY_RT_NO_GC`, into two separate archives that both live in the same
lib directory (`stdlib_archive_name("gc")` / `stdlib_archive_name("no_gc")`).
Both names are load-bearing, not a flavor-soup choice: `src/driver/driver.cpp`
picks between `libnatpy_stdlib_gc.a` and `libnatpy_stdlib_no_gc.a` (or the
`.lib`/`.so`/`.dylib` platform equivalents) at link time based on
`config.no_gc`, and its `resolve_stdlib_library_dir()` uses the GC archive's
exact filename as the marker that a directory holds a usable prebuilt
stdlib at all.
"""


class StdlibModule(NamedTuple):
    """One stdlib module: its source `.py` plus its generated `.h`/`.cpp`,
    all as paths relative to their respective roots."""

    python_source: Path  # absolute
    generated_header: Path  # relative to the generated dir
    generated_source: Path  # relative to the generated dir


def stdlib_python_root(repo_root: Path) -> Path:
    return repo_root / "runtime" / "python" / "natpy_stdlib"


def _module_relstem(py_root: Path, py_path: Path) -> Path:
    """Return the generated-output stem (no extension) for one stdlib .py,
    relative to the generated dir -- AGENTS.md's module-to-file-path
    convention: a root-level module (no '/' in its path under py_root) wraps
    into its own `<name>/__init__` stem; a nested module (`a/b/c.py`) stays
    the plain leaf `a/b/c` stem.
    """
    rel_no_ext = py_path.relative_to(py_root).with_suffix("")
    if len(rel_no_ext.parts) > 1:
        return rel_no_ext
    return rel_no_ext / "__init__"


def enumerate_stdlib_modules(repo_root: Path) -> list[StdlibModule]:
    """Enumerate every stdlib module from the checked-in MANIFEST (never a
    build-driving glob -- see this module's docstring), resolved once here in
    plain Python at SCons-graph-construction time. A `.py` listed in the
    MANIFEST but missing on disk fails loudly, the same consistency
    guarantee the checked-in MANIFEST is meant to provide.
    """
    py_root = stdlib_python_root(repo_root)
    manifest = py_root / "MANIFEST"
    if not manifest.exists():
        raise FileNotFoundError(f"stdlib manifest missing: {manifest}")

    modules: list[StdlibModule] = []
    for line in manifest.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        py_path = py_root / line
        if not py_path.exists():
            raise FileNotFoundError(
                f"stdlib manifest lists {line!r} which does not exist -- update {manifest}"
            )
        relstem = _module_relstem(py_root, py_path)
        modules.append(
            StdlibModule(
                python_source=py_path,
                generated_header=relstem.with_suffix(".h"),
                generated_source=relstem.with_suffix(".cpp"),
            )
        )
    modules.sort(key=lambda m: m.python_source)
    return modules


# Both memory-model backends NatPy exposes (AGENTS.md's "Build /
# runtime-library expectations") -- the same generated stdlib sources are
# compiled once per entry here.
STDLIB_BACKENDS = ("gc", "no_gc")


def stdlib_archive_name(backend: str) -> str:
    """Base archive name (no `lib`/`.a` decoration) for one memory-model
    backend, matching the exact name `src/driver/driver.cpp`'s
    `stdlib_archive_base_name()`/`resolve_stdlib_library_dir()` look for."""
    if backend not in STDLIB_BACKENDS:
        raise ValueError(f"unknown stdlib backend {backend!r}, expected one of {STDLIB_BACKENDS}")

    return f"natpy_stdlib_{backend}"


MINIZ_ARCHIVE_NAME = "natpy_miniz"


# The stdlib is built as an ordinary `.natpylib` bundle (docs/04-compiler-internals/library-bundles.md §4a):
# `<name>-<version>+<flavor>.natpylib`, one directory per flavor, backends and platforms merged inside. The version
# is the build's own NATPY_VERSION, so a bundle always belongs to the natpy that produced it.
STDLIB_BUNDLE_NAME = "natpy_stdlib"


def stdlib_flavor_for_mode(mode_value: str) -> tuple[str, list[str]]:
    """The flavor id one build mode produces and the natpy flags that produce it. A build tree holds exactly
    the flavor of its own mode (the same way the stdlib archives used to inherit the mode's flags); any other
    flavor is produced by invoking `natpy --emit library --no-stdlib ...` with the matching flags."""
    if mode_value == "local_debug":
        return "o0", ["-O", "0", "-g"]
    if mode_value == "testing":
        # No debug info in this mode, so `#line` attribution back to the stdlib's Python source buys nothing.
        return "o0", ["-O", "0", "--no-line-directives"]
    if mode_value == "retail":
        return "o3-lto", ["-O", "3", "-flto"]
    raise ValueError(f"unknown build mode {mode_value!r}")


# The linkages a build tree's stdlib is built in: the static flavor and its `-shared` twin (shared-libraries.md).
STDLIB_LINKAGES = ("static", "shared")


def stdlib_flavor_with_linkage(flavor: str, linkage: str) -> str:
    """The flavor id of `flavor` built with `linkage` (flavor.cpp's flavor_id: `-shared` comes last)."""
    return flavor + "-shared" if linkage == "shared" else flavor


def stdlib_bundle_dirname(version: str, flavor: str) -> str:
    return f"{STDLIB_BUNDLE_NAME}-{version}+{flavor}.natpylib"
