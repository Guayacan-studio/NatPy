#!/usr/bin/env python3
"""Where the C++ of an `await` in a conditional operand stands (async.md §5): codegen-property test.

Emits C++ (`-c`) for `tests/cases/async_conditional_waits.py`, the fixture that checks the same functions against CPython on
both backends, and asserts:

  - `in_place`: an operand with nothing to run ahead of it has its `co_await` in place, with no coroutine around it;
  - `in_statements`: a condition whose operand reads something before the wait is an `if` around it, and the arm of a
    conditional expression, which has no place for one, is a coroutine of its own.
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
MODULE = "async_conditional_waits"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", help="C++ Compiler")
    ap.add_argument("--ar", help="Archiver (e.g. llvm-ar)")
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--windows-toolchain", default=None)
    args = ap.parse_args()

    work = reset_workdir(Path(args.workdir))
    src = work / "src"
    src.mkdir(parents=True, exist_ok=True)
    for name in (f"{MODULE}.py", "test_registry.py"):
        shutil.copyfile(CASES / name, src / name)
    cmd = [args.natpy, str(src), "--main", MODULE, "-c", "--out-dir", str(work / "out"), "--cache-dir", str(work / "cache")]
    for option, value in (("--windows-toolchain", args.windows_toolchain), ("--cxx", args.cxx), ("--ar", args.ar)):
        if value:
            cmd += [option, value]
    print("[await_in_place] running:", " ".join(cmd))
    p = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        print("FAIL: natpy could not emit the fixture")
        print(p.stderr[-4000:])
        return 1
    cpp = (work / "out" / MODULE / "__init__.cpp").read_text(encoding="utf-8")
    cpp = re.sub(r"^#line [^\n]*\n", "", cpp, flags=re.M)
    failures: list[str] = []

    def body(name: str) -> str:
        m = re.search(r"^[^\n(]*\b__natpy_coro_" + name + r"\([^\n]*\)(?: noexcept)? \{\n(.*?)^\}", cpp, re.S | re.M)
        return m.group(1) if m else ""

    def want(cond: bool, msg: str, text: str) -> None:
        if not cond:
            failures.append(f"{msg}; got:\n{text}")

    text = body("in_place")
    want("if (total > 3 && (co_await a->__natpy_coro_deposit(" in text and "while (c && " in text and "[&]" not in text and
         "__v" not in text, "in_place: every `co_await` stands where the `await` does", text)
    text = body("in_statements")
    want(re.search(r"bool (__holds\d+) = c;\n    if \(\1\) \{\n        auto (__v\d+) = a->n;\n        \1 = \2 < \(co_await ", text)
         is not None, "in_statements: what is read before the wait is a statement of an `if`", text)
    want(re.search(r"int64_t x = c \? \(co_await \[&\]\(rt::CoroStart\) -> rt::CoroutineImpl<int64_t> \{ auto (__v\d+) = a->n; ", text)
         is not None, "in_statements: the arm of a conditional expression reads first in a coroutine of its own", text)

    for failure in failures:
        print("FAIL:", failure)
    print("FAIL: test_await_in_place_e2e" if failures else "PASS: test_await_in_place_e2e")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
