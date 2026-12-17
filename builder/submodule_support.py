from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Final

from builder.model import run_cmd

"""Resolve the git submodules the SCons build reads headers from.

`third_party/tomlplusplus` (header-only; `natpy` reads `pyproject.toml` with it) and `third_party/sgcl` (the GC
backend's header-only collector, on the runtime include path of the stdlib and of every emitted program) are git
submodules. Like the CPython source tree (builder/cpython_ast_support.py) and the LLVM-mingw toolchain
(builder/mingw_support.py), they are inputs of the build that SCons resolves itself, so a checkout made without
`--recurse-submodules` -- or a CI workspace whose pipeline runs nothing before `scons` (a tag build runs only the
Package stages) -- still builds.

A submodule counts as present when its sentinel header exists; otherwise `git submodule update --init -- <path>`
fetches that one, without recursing: sgcl's own test-only submodule (googletest) is never an input of the build, and
an interrupted clone of it leaves a workspace that fails every later update. NATPY_SKIP_SUBMODULE_UPDATE turns the
fetch into an error that names the submodule, for an offline machine or a source tree without git metadata, which
must populate the directories by hand.
"""

SKIP_UPDATE_ENV: Final = "NATPY_SKIP_SUBMODULE_UPDATE"

# (path relative to the repository root, a file that exists once the submodule is checked out)
SUBMODULES: Final = (
    ("third_party/tomlplusplus", "include/toml++/toml.hpp"),
    ("third_party/sgcl", "sgcl/sgcl.h"),
)


def missing_submodules(repo_root: Path) -> list[str]:
    """The submodule paths whose sentinel header is not on disk."""
    return [path for path, sentinel in SUBMODULES if not (repo_root / path / sentinel).is_file()]


def ensure_submodules(repo_root: Path) -> None:
    """Checks out every submodule of `SUBMODULES` that is missing; a no-op (one stat each) when all are present.

    Raises SystemExit when one is missing and cannot be fetched: NATPY_SKIP_SUBMODULE_UPDATE is set, the tree is
    not a git checkout, or `git submodule update` fails or leaves the sentinel absent."""
    missing = missing_submodules(repo_root)
    if not missing:
        return

    if os.environ.get(SKIP_UPDATE_ENV):
        raise SystemExit(
            f"natpy submodules: {', '.join(missing)} not checked out and {SKIP_UPDATE_ENV} is set -- populate "
            f"them by hand, or unset {SKIP_UPDATE_ENV} to let this build run `git submodule update --init`."
        )
    if not (repo_root / ".git").exists():
        raise SystemExit(
            f"natpy submodules: {', '.join(missing)} not checked out and {repo_root} is not a git checkout -- "
            "populate them by hand (see .gitmodules for the repositories)."
        )

    for path in missing:
        logging.info("natpy submodules: %s is missing, running git submodule update --init", path)
        result = run_cmd(
            ["git", "submodule", "update", "--init", "--", path], cwd=repo_root, check=False
        )
        if result.returncode != 0:
            raise SystemExit(f"natpy submodules: `git submodule update --init -- {path}` failed (exit {result.returncode}).")

    still_missing = missing_submodules(repo_root)
    if still_missing:
        raise SystemExit(
            f"natpy submodules: {', '.join(still_missing)} still missing after `git submodule update --init` "
            "-- check .gitmodules and that the repository can be reached."
        )
