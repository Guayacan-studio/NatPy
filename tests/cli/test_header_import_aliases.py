#!/usr/bin/env python3
"""Regression test for header-only import alias emission."""
from __future__ import annotations

import argparse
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

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        source = tmp_path / "main.py"
        source.write_text(
            "from builtins import range\n"
            "def __main__() -> int:\n"
            "    x = range(3)\n"
            "    assert x[0] == 0\n"
            "    return 0\n",
            encoding="utf-8",
        )
        out_dir = tmp_path / "out"
        binary = tmp_path / "prog"
        result = run(
            args.natpy,
            ["-o", str(binary), "--out-dir", str(out_dir), "--main", "main", str(source)],
        )
        if result.returncode != 0:
            print("FAIL: natpy failed to emit output")
            print(result.stdout)
            print(result.stderr)
            return 1

        header = (out_dir / "main.h").read_text(encoding="utf-8")
        if any(line.strip().startswith("using") and "NatPy::" in line for line in header.splitlines()):
            print("FAIL: header still contains import alias declarations")
            return 1

        source_cpp = (out_dir / "main.cpp").read_text(encoding="utf-8")
        if "using range = NatPy::builtins::range;" not in source_cpp and "using NatPy::builtins::range;" not in source_cpp:
            print("FAIL: source emit did not preserve a local import alias")
            return 1

    print("PASS: header import aliases are emitted only in .cpp")
    return 0


if __name__ == "__main__":
    sys.exit(main())
