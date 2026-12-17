#!/usr/bin/env python3
"""Nothing NatPy compiles uses C++ RTTI or catches an exception by any class but the carrier (runtime-type-info.md §8).

No natpy run: scans the code that reaches a NatPy build -- the runtime headers (runtime/include/natpy_rt/), the
stdlib's Python source with its `__emit_cpp__` text (runtime/python/natpy_stdlib/) and the string literals the
code generator emits (src/codegen/) -- for `dynamic_cast<`, `dynamic_pointer_cast<`, `typeid(`, `std::type_index`
and `std::type_info`, and for a `catch` naming a class other than `NatpyThrown` or `GeneratorExitSignal`. The no-RTTI
MSVC and LLVM-mingw builds already reject an RTTI use; this check rejects it on every host, including the ones whose
runtime keeps RTTI on (libc++). A typed catch of anything else either never matches (a NatPy class: only the carrier
is thrown) or, in a TU without RTTI where typeinfo compares by address, misses the C++ library's exceptions. The
foreign-exception classifier (natpy_rt/detail/foreign_impl.h) is the one file exempt: it reads `std::type_info`
objects through the C++ ABI, which needs no RTTI, and catches C++ library classes where typeinfo compares by name.
Comments are skipped; a C++ keyword spelled bare in a literal (a reserved-word list) does not match.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from bundle_e2e_common import REPO_ROOT, add_common_args

RUNTIME = REPO_ROOT / "runtime" / "include" / "natpy_rt"
STDLIB = REPO_ROOT / "runtime" / "python" / "natpy_stdlib"
CODEGEN = REPO_ROOT / "src" / "codegen"

RTTI = re.compile(r"\b(?:dynamic_cast|dynamic_pointer_cast)\s*<|\btypeid\s*\(|\bstd::type_(?:index|info)\b")
# `catch (` with any class but the carrier or the generator close signal (`catch (...)` has none).
TYPED_CATCH = re.compile(r"\bcatch\s*\(\s*(?!\.\.\.)(?!(?:const\s+)?(?:NatPy::rt::)?(?:NatpyThrown|GeneratorExitSignal)\b)[^)]*\)")
FOREIGN_TRANSLATION = RUNTIME / "detail" / "foreign_impl.h"
# A C++ string literal: raw (R"delim(...)delim") or ordinary, with escapes.
CXX_LITERAL = re.compile(r'R"([^(\s]*)\((.*?)\)\1"|"((?:[^"\\\n]|\\.)*)"', re.S)


def strip_cxx_comments(text: str) -> str:
    """`text` with every comment replaced by spaces of the same line structure, string literals left intact."""
    out = []
    i = 0
    while i < len(text):
        if text.startswith("//", i):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = len(text) if end < 0 else end + 2
            out.append("\n" * text.count("\n", i, end))
            i = end
        elif text.startswith('R"', i) and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
            match = CXX_LITERAL.match(text, i)
            end = match.end() if match else i + 2
            out.append(text[i:end])
            i = end
        elif text[i] == '"' or text[i] == "'":
            quote = text[i]
            j = i + 1
            while j < len(text) and text[j] != quote and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def findings(text: str, checks: list[re.Pattern]) -> list[re.Match]:
    return [m for check in checks for m in check.finditer(text)]


def scan_header(path: Path) -> list[str]:
    code = strip_cxx_comments(path.read_text(encoding="utf-8"))
    checks = [] if path == FOREIGN_TRANSLATION else [RTTI, TYPED_CATCH]
    return [f"{path.relative_to(REPO_ROOT)}:{line_of(code, m.start())}: {m.group(0)}" for m in findings(code, checks)]


def scan_codegen(path: Path) -> list[str]:
    code = strip_cxx_comments(path.read_text(encoding="utf-8"))
    found = []
    for literal in CXX_LITERAL.finditer(code):
        body = literal.group(2) if literal.group(2) is not None else literal.group(3)
        if findings(body, [RTTI, TYPED_CATCH]):
            found.append(f"{path.relative_to(REPO_ROOT)}:{line_of(code, literal.start())}: {body.strip()[:80]}")
    return found


def scan_stdlib(path: Path) -> list[str]:
    found = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.lstrip().startswith("#"):
            continue
        for match in findings(line, [RTTI, TYPED_CATCH]):
            found.append(f"{path.relative_to(REPO_ROOT)}:{number}: {match.group(0)}")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_common_args(parser, REPO_ROOT / ".natpy-test-work" / "no_rtti_lint")
    parser.parse_args()
    found = []
    for path in sorted(RUNTIME.rglob("*.h")):
        found += scan_header(path)
    for path in sorted(STDLIB.rglob("*.py")):
        found += scan_stdlib(path)
    for path in sorted(CODEGEN.glob("*.cpp")):
        found += scan_codegen(path)
    for finding in found:
        print(f"FAIL: C++ RTTI or a typed catch: {finding}")
    if found:
        print("FAIL: use an NTI test instead (natpy_isa, natpy_try_cast, natpy_exact_is; runtime-type-info.md §5), and "
              "catch NatpyThrown or `...` then natpy_translate_foreign (exceptions.md §7)")
        return 1
    print("PASS: the runtime, the stdlib and the emitted code use no C++ RTTI and catch only the carrier")
    return 0


if __name__ == "__main__":
    sys.exit(main())
