#!/usr/bin/env python3
"""One SGCL collector across shared libraries: the process-wide state NatPy's shared linkage builds on.

Builds third_party/sgcl/tests/multi_image -- `core`, which defines SGCL's process state (sgcl/state_impl.h);
`a`; `b`, which imports `a`; an executable linking all three; and `d`, which the executable loads from a worker thread
-- with the compiler natpy uses, at -O0, at -O2 with natpy's section GC and at -O3 with LTO, and runs it. Its checks
are listed in shared-libraries.md §2 (I1).
"""
from __future__ import annotations

import argparse
import sys

from bundle_e2e_common import REPO_ROOT, add_common_args
from native_shared import build_and_run

SGCL = REPO_ROOT / "third_party" / "sgcl"
LIBRARIES = [("core", []), ("a", ["core"]), ("b", ["a", "core"])]
LOADED = [("d", ["core"])]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser, REPO_ROOT / ".natpy-test-work" / "sgcl_multi_image")
    args = parser.parse_args()
    if not build_and_run(args, SGCL / "tests" / "multi_image", [SGCL], LIBRARIES, "SGCL multi-image test",
                         loaded=LOADED):
        print("FAIL: SGCL multi-image test")
        return 1
    print("PASS: one SGCL collector serves every image of the process")
    return 0


if __name__ == "__main__":
    sys.exit(main())
