#!/usr/bin/env python3
"""What int locals hold (S5.10, operator-ir.md §4): codegen-property test.

Emits C++ (`-c`) for the runtime fixtures `tests/cases/int_arithmetic_fits.py` and `int_arithmetic_wraps_native.py` and
asserts, by the names of their functions, that one named `plain_*` computes with C++'s own `+`, `-` and `*` only, and that
one named `wraps_*` keeps at least one `natpy_iadd`/`natpy_isub`/`natpy_imul`/`natpy_ineg`. A second project checks that
the value of a `Final` constant crosses modules, and that an importer follows a change of it.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import reset_workdir

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CASES = REPO_ROOT / "tests" / "cases"
MODULES = ("int_arithmetic_fits", "int_arithmetic_wraps_native")
WRAPPING = re.compile(r"natpy_i(?:add|sub|mul|neg)\(")

LIMITS = "from typing import Final\n\nTOP: Final = {top}\nHALF: Final[float] = 0.5\n"
USER = '''import limits
from limits import HALF, TOP


def by_name() -> int:
    return TOP + 1


def by_module() -> int:
    return limits.TOP * 2


def halved() -> float:
    return TOP * HALF


def main() -> None:
    print(by_name(), by_module(), halved())
'''


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", help="C++ Compiler")
    ap.add_argument("--ar", help="Archiver (e.g. llvm-ar)")
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--windows-toolchain", default=None)
    args = ap.parse_args()

    work = reset_workdir(Path(args.workdir))
    failures: list[str] = []

    def emit(src: Path, module: str, tag: str) -> Path:
        odir = work / "out" / tag
        cmd = [args.natpy, str(src), "--main", module, "-c", "--out-dir", str(odir), "--cache-dir", str(work / f"cache-{tag}")]
        for flag, value in (("--windows-toolchain", args.windows_toolchain), ("--cxx", args.cxx), ("--ar", args.ar)):
            if value:
                cmd += [flag, value]
        print(f"[local_ints:{tag}] running:", " ".join(cmd))
        p = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            print(f"FAIL: natpy could not emit {tag}\n{p.stderr[-4000:]}")
            sys.exit(1)
        return odir

    def functions(cpp: Path) -> dict[str, str]:
        text = re.sub(r"^#line [^\n]*\n", "", cpp.read_text(encoding="utf-8"), flags=re.M)
        return {m.group(1): m.group(0)
                for m in re.finditer(r"^[^\n(;]*\b(\w+)\([^\n]*\)(?: noexcept)? \{\n.*?^\}", text, re.S | re.M)}

    for module in MODULES:
        src = work / "src" / module
        src.mkdir(parents=True)
        for name in (f"{module}.py", "test_registry.py"):
            shutil.copyfile(CASES / name, src / name)
        bodies = functions(emit(src, module, module) / module / "__init__.cpp")
        declared = re.findall(r"^def ((?:plain|wraps)_\w+)\(", (src / f"{module}.py").read_text(encoding="utf-8"), re.M)
        for name in declared:
            body = bodies.get(name)
            if body is None:
                failures.append(f"{module}.{name}: not found in the emitted source")
            elif name.startswith("plain_") == (WRAPPING.search(body) is not None):
                failures.append(f"{module}.{name}: expected {'no' if name.startswith('plain_') else 'a'} wrapping "
                                f"operation; got:\n{body}")

    src = work / "src" / "constants"
    src.mkdir(parents=True)
    (src / "user.py").write_text(USER, encoding="utf-8")
    for top, wraps in ((1000, False), (2**63 - 1, True), (7, False)):
        (src / "limits.py").write_text(LIMITS.format(top=top), encoding="utf-8")
        bodies = functions(emit(src, "user", "constants") / "user" / "__init__.cpp")
        for name in ("by_name", "by_module"):
            if (WRAPPING.search(bodies[name]) is not None) != wraps:
                failures.append(f"user.{name} with TOP = {top}: got:\n{bodies[name]}")

    for f in failures:
        print("FAIL:", f)
    if failures:
        return 1
    print("PASS: int locals (S5.10)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
