#!/usr/bin/env python3
"""The runtime headers define no mutable per-image state (shared-libraries.md I1).

No natpy run: scans runtime/include/natpy_rt/ for a mutable inline variable, a static local of an inline function,
an `inline static` data member or a `thread_local` -- each of which every image of a process would get its own copy
of on Windows, and on ELF and Mach-O only by accident of visibility. Process-wide state is declared NATPY_RT_API
there and defined once in detail/state_impl.h, which this check skips. A deliberate exception carries a
`natpy-state: <why>` comment on its own line or the line above.

A line-based heuristic, not a parser: it reads one declaration line at a time, so it misses a declaration whose
storage keyword and initializer are on different lines and a plain variable inside an anonymous namespace.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from bundle_e2e_common import REPO_ROOT, add_common_args

RUNTIME = REPO_ROOT / "runtime" / "include" / "natpy_rt"
OWNER = RUNTIME / "detail" / "state_impl.h"
MARKER = "natpy-state:"

# A storage keyword: `static` or `thread_local` anywhere in a line, or `inline` opening a declaration (after any
# attributes or template header).
STORAGE = re.compile(r"\b(?:static|thread_local)\b|^\s*(?:\[\[[^\]]*\]\]\s*)*(?:template\s*<[^>]*>\s*)?inline\b")
# What opens a direct initializer rather than a parameter list: a literal, a braced list, `new` or `nullptr`.
DIRECT_INIT = re.compile(r"\s*(?:[-+]?[0-9.'\"{]|new\b|nullptr\b|true\b|false\b)")


def declares_variable(rest: str) -> bool:
    """Whether the declaration text after a storage keyword declares a variable rather than a function: its first
    `=`, `{`, `;` or `(` outside template brackets opens no parameter list -- a function-pointer variable's `(*` and a
    direct initializer such as `(0)` do not."""
    depth = 0
    for index, char in enumerate(rest):
        if char == "<":
            depth += 1
        elif char == ">":
            depth = max(depth - 1, 0)
        elif depth == 0 and char in "={;":
            return True
        elif depth == 0 and char == "(":
            inside = rest[index + 1:]
            return inside.lstrip().startswith("*") or bool(DIRECT_INIT.match(inside))
    return False


def findings(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    found = []
    in_block_comment = False
    for number, line in enumerate(lines, start=1):
        code = re.sub(r"/\*.*?\*/", " ", line).split("//", 1)[0]
        if in_block_comment:
            if "*/" not in code:
                continue
            code = code.split("*/", 1)[1]
            in_block_comment = False
        if "/*" in code and "*/" not in code:
            in_block_comment = True
            code = code.split("/*", 1)[0]
        flagged = False
        for match in STORAGE.finditer(code):
            rest = code[match.end():]
            if re.match(r"\s*(?:(?:static|inline|thread_local)\s+)*(?:constexpr|consteval)\b", rest):
                continue
            if "thread_local" in match.group(0) or re.match(r"\s*(?:(?:static|inline)\s+)*thread_local\b", rest):
                flagged = True
            elif declares_variable(rest):
                flagged = True
        if flagged and MARKER not in line and not (number > 1 and MARKER in lines[number - 2]):
            found.append(f"{path.relative_to(REPO_ROOT)}:{number}: {line.strip()}")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser, REPO_ROOT / ".natpy-test-work" / "runtime_state_lint")
    parser.parse_args()
    found = []
    for path in sorted(RUNTIME.rglob("*.h")):
        if path != OWNER:
            found += findings(path)
    for finding in found:
        print(f"FAIL: per-image state: {finding}")
    if found:
        print("FAIL: declare it NATPY_RT_API and define it in runtime/include/natpy_rt/detail/state_impl.h, or mark a "
              f"deliberate exception with `{MARKER} <why>`")
        return 1
    print("PASS: the runtime headers define no mutable per-image state")
    return 0


if __name__ == "__main__":
    sys.exit(main())
