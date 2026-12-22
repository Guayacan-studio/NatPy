#!/usr/bin/env python3
"""No emitted name can be a macro of the host toolchain (mapping-tables.md, "Reserved-identifier mangling").

No natpy run: asks the compiler natpy uses for the macros its prelude leaves defined and fails for any that
src/codegen/reserved_macros.inc lacks: a variable, field or function of that name would be rewritten by the
preprocessor on this toolchain. `cl.exe` and clang-cl cannot list macros in this form, so an MSVC run is skipped.
"""
from __future__ import annotations

import argparse
import sys

from bundle_e2e_common import REPO_ROOT, add_common_args
from native_shared import default_cxx

sys.path.insert(0, str(REPO_ROOT / "tools"))
import gen_reserved_macros  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser, REPO_ROOT / ".natpy-test-work" / "reserved_macros")
    args = parser.parse_args()
    if args.windows_toolchain in ("msvc", "clang-cl"):
        print("SKIP: the MSVC toolchains cannot list the macros a header defines")
        return 0
    cxx = args.cxx or default_cxx(args.windows_toolchain)
    table = gen_reserved_macros.read_table()
    missing = sorted(gen_reserved_macros.prelude_macros([cxx]) - table)
    if missing:
        print(f"FAIL: {len(missing)} macros of {cxx}'s prelude are not in {gen_reserved_macros.TABLE}: "
              f"{' '.join(missing)}\nFAIL: run tools/gen_reserved_macros.py -- {cxx}")
        return 1
    print(f"PASS: every macro of the prelude is one of the {len(table)} reserved names")
    return 0


if __name__ == "__main__":
    sys.exit(main())
