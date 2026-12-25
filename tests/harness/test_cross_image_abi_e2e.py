#!/usr/bin/env python3
"""Cross-image ABI probe: the toolchain guarantees shared-libraries.md builds NatPy's shared libraries on.

Builds tests/native/cross_image_abi -- hand-written C++ in the shapes natpy emits -- as three shared libraries (`core`,
the runtime owner with its registry and the real foreign-exception classifier, natpy_rt/detail/foreign_impl.h; `a`;
`b`, which imports `a`) and an executable linking all three, with the compiler natpy uses, and runs it. Builds: -O0;
-O2 with the section GC and identical-code folding natpy links with (src/backend/section_gc.h); -O3 with LTO; -O2
without C++ RTTI, the way natpy compiles; and -O2 mixes where only the raising, the catching or the translating image
has RTTI. On an Apple silicon Mac whose Rosetta works the RTTI mixes also run as x86_64. The executable checks that
exceptions raised as the carrier in one image are caught and told apart in another -- compiled, header-only and
generic exception classes -- that every C++ library exception of the classifier's table, thrown by inline library code
in any image or by the C++ library itself, is translated to the NatPy class CPython raises, that an object made in
one image answers its virtual calls in another, that a uint64 registry key is the same in every image and names one
object, and that a module variable exported as a reference reads and writes across images.
"""
from __future__ import annotations

import argparse
import platform
import sys
from pathlib import Path

from bundle_e2e_common import REPO_ROOT, add_common_args
from native_shared import BUILDS, NORTTI_BUILD, build_and_run, x86_64_problem

SOURCES = REPO_ROOT / "tests" / "native" / "cross_image_abi"
LIBRARIES = [("core", []), ("a", ["core"]), ("b", ["a", "core"])]
RTTI_MIXES = (NORTTI_BUILD, "O2-rtti=a", "O2-rtti=b+main", "O2-rtti=core")


def probe_builds(workdir: Path) -> tuple[tuple[str, ...], str]:
    """The builds to run, and why the x86_64 ones are not among them, or ""."""
    builds = (*BUILDS, *RTTI_MIXES)
    if sys.platform != "darwin" or platform.machine() != "arm64":
        return builds, ""
    problem = x86_64_problem(workdir)
    return (builds if problem else (*builds, *(f"{build}-x86_64" for build in RTTI_MIXES))), problem


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser, REPO_ROOT / ".natpy-test-work" / "cross_image_abi")
    args = parser.parse_args()
    workdir = Path(args.workdir)
    builds, skipped = probe_builds(workdir.with_name(workdir.name + "-x86_64-probe"))
    if not build_and_run(args, SOURCES, [SOURCES, REPO_ROOT / "runtime" / "include"], LIBRARIES, "cross-image probe",
                         builds=builds):
        print("FAIL: cross-image ABI probe")
        return 1
    note = f" (x86_64 SKIPPED: {skipped})" if skipped else ""
    print(f"PASS{note}: raised and foreign exceptions, virtual calls, registry keys and exported module variables cross "
          "shared-library boundaries in every RTTI mix")
    return 0


if __name__ == "__main__":
    sys.exit(main())
