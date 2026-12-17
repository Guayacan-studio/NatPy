#!/usr/bin/env python3
"""Regression test for `#line` directive emission (cli.md's `--no-line-directives`).

Verifies: by default, S6b emits `#line <n> "<abs path>.py"` directives ahead
of statements (pointing back at the original Python source for debuggers),
and resets back to the generated .cpp between function bodies; passing
`--no-line-directives` suppresses all of it.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = TESTS_DIR.parent


def run(natpy: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([natpy, *args], cwd=REPO_ROOT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--natpy", required=True, help="path to the natpy binary")
    args = parser.parse_args()

    failures = 0

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        source = tmp_path / "main.py"
        source.write_text(
            "def helper(x: int) -> int:\n"
            "    y = x + 1\n"
            "    return y\n"
            "\n"
            "def __main__() -> int:\n"
            "    a = helper(3)\n"
            "    assert a == 4\n"
            "    return 0\n",
            encoding="utf-8",
        )
        source_resolved = str(source)

        # 1. Default: #line directives present, pointing at the .py source.
        out_dir = tmp_path / "out"
        result = run(args.natpy, ["-c", "--out-dir", str(out_dir), "--main", "main", str(source)])
        if result.returncode != 0:
            print("FAIL: natpy failed to emit output (default)")
            print(result.stdout)
            print(result.stderr)
            return 1

        cpp_text = (out_dir / "main.cpp").read_text(encoding="utf-8")
        py_directives = re.findall(r'#line (\d+) "' + re.escape(source_resolved) + r'"', cpp_text)
        if "2" not in py_directives:
            print(f"FAIL: expected a #line directive for main.py:2 (helper's `y = x + 1`), got {py_directives}")
            failures += 1
        else:
            print("PASS: default emission includes #line directives pointing at the .py source")

        cpp_directives = re.findall(r'#line \d+ "main\.cpp"', cpp_text)
        if not cpp_directives:
            print("FAIL: expected a reset #line directive pointing back at main.cpp between function bodies")
            failures += 1
        else:
            print("PASS: a reset #line directive points back at the generated main.cpp")

        # 2. The emitted .cpp still compiles and runs correctly with directives on.
        binary = tmp_path / "prog"
        build_result = run(
            args.natpy,
            ["-o", str(binary), "--out-dir", str(tmp_path / "build_out"), "--main", "main", str(source)],
        )
        if build_result.returncode != 0:
            print("FAIL: full build with #line directives failed to compile")
            print(build_result.stdout)
            print(build_result.stderr)
            failures += 1
        else:
            run_result = subprocess.run([str(binary)], capture_output=True,
                                        text=True, encoding="utf-8", errors="replace")
            if run_result.returncode != 0:
                print(f"FAIL: compiled binary exited {run_result.returncode}, expected 0")
                failures += 1
            else:
                print("PASS: emitted .cpp with #line directives compiles and runs correctly")

        # 3. --no-line-directives suppresses all #line emission.
        out_dir_nold = tmp_path / "out_nold"
        result_nold = run(
            args.natpy,
            ["-c", "--no-line-directives", "--out-dir", str(out_dir_nold), "--main", "main", str(source)],
        )
        if result_nold.returncode != 0:
            print("FAIL: natpy failed to emit output (--no-line-directives)")
            print(result_nold.stdout)
            print(result_nold.stderr)
            failures += 1
        else:
            cpp_text_nold = (out_dir_nold / "main.cpp").read_text(encoding="utf-8")
            if "#line" in cpp_text_nold:
                print("FAIL: --no-line-directives still emitted a #line directive")
                failures += 1
            else:
                print("PASS: --no-line-directives suppresses all #line emission")

    if failures:
        print(f"\n{failures} check(s) failed")
        return 1
    print("\nAll #line directive checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
