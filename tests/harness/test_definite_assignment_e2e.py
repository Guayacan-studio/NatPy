#!/usr/bin/env python3
"""Definite-assignment (S5.4b) end-to-end diagnostics test.

Compiles two small projects with `natpy --check --error-format json` and
asserts the exact set of (line, message) diagnostics:

  - `da_errors`: every flow shape pyright reports as possibly-unbound /
    unbound is rejected at the read (one marked line each), and the shapes it
    accepts -- a `with` whose `__exit__` returns None, statically dead arms,
    unreachable reads, `while True` + `break` -- produce nothing. A read
    inside a `finally` sees the merged (exceptional) state; a read after the
    statement sees only what the normal path bound.
  - `da_jumps`: `return`/`break`/`continue` that would leave a `finally`
    (PEP 765) are rejected, while a loop or def *nested inside* the finally,
    and jumps in the try body or a handler, are allowed. These are S5
    diagnostics, so they live in their own project (an S5 failure stops the
    run before definite assignment).

Expected diagnostics are the `# ERR <kind> [name]` markers in the sources
below, so the table stays next to the code it describes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

ERRORS_SRC = '''from __future__ import annotations


class Swallower:
    log: list[str]

    def __init__(self, log: list[str]) -> None:
        self.log = log

    def __enter__(self) -> int:
        return 1

    def __exit__(self, t: object | None, v: object | None, tb: object | None) -> bool:
        return False


class Quiet:
    def __enter__(self) -> int:
        return 1

    def __exit__(self, t: object | None, v: object | None, tb: object | None) -> None:
        pass


def compute() -> int:
    return 1


def read_in_finally() -> int:
    try:
        a = compute()
    finally:
        print(a)  # ERR possibly a
        c = 1
    return a + c


def handler_not_binding() -> int:
    try:
        x = compute()
    except ValueError:
        pass
    return x  # ERR possibly x


def loop_target_after_loop(xs: list[int]) -> int:
    for item in xs:
        pass
    return item  # ERR possibly item


def while_body_local_after_loop(n: int) -> int:
    i = 0
    while i < n:
        sq = i * i
        i += 1
    return sq  # ERR possibly sq


def one_if_arm(c: bool) -> int:
    if c:
        y = 1
    return y  # ERR possibly y


def del_then_read() -> int:
    x = 1
    del x
    return x  # ERR never x


def exception_var_after_handler() -> str:
    try:
        compute()
    except ValueError as e:
        pass
    return str(e)  # ERR never e


def second_operand_walrus(a: int) -> int:
    if a > 0 and (w := compute()) > 0:
        pass
    return w  # ERR possibly w


def bare_annotation_one_path(c: bool) -> int:
    z: int
    if c:
        z = 1
    return z  # ERR possibly z


def bare_annotation_never() -> int:
    v: int
    return v  # ERR never v


def flag_guarded_carry(n: int) -> int:
    first = True
    total = 0
    for i in range(n):
        if not first:
            total += prev  # ERR possibly prev
        prev = i
        first = False
    return total


def with_bool_exit_may_swallow() -> int:
    with Swallower([]) as s:
        v = s + 1
    return v  # ERR possibly v


def with_none_exit_cannot_swallow() -> int:
    with Quiet() as s:
        v = s + 1
    return v


def dead_static_arm(x: int) -> int:
    if isinstance(x, int):
        r = 1
    return r


def after_raise_is_unreachable(c: bool) -> int:
    if c:
        raise ValueError("stop")
        print(k)
    k = 2
    return k


def valid_after_while_true() -> int:
    while True:
        m = compute()
        if m > 0:
            break
    return m


def break_through_finally_keeps_binding() -> int:
    for i in range(3):
        try:
            b = i
            break
        finally:
            print("x")
    return b  # ERR possibly b


def closure_before_binding() -> int:
    def get() -> int:
        return later  # ERR never later

    later = 5
    return get()


def lambda_before_binding() -> int:
    g = lambda: other  # ERR never other
    other = 1
    return g()


def __main__() -> int:
    return 0
'''

JUMPS_SRC = '''from __future__ import annotations


def compute() -> int:
    return 1


def break_in_finally() -> int:
    for i in range(3):
        try:
            compute()
        finally:
            break  # ERR break
    return 0


def continue_in_finally() -> int:
    for i in range(3):
        try:
            compute()
        finally:
            continue  # ERR continue
    return 0


def return_in_finally() -> int:
    try:
        compute()
    finally:
        return 1  # ERR return


def nested_loop_in_finally_is_allowed() -> int:
    n = 0
    try:
        n = compute()
    finally:
        for j in range(3):
            if j == 1:
                break
            continue
    return n


def nested_def_in_finally_is_allowed() -> int:
    try:
        compute()
    finally:
        def helper() -> int:
            return 1

        helper()
    return 0


def jumps_in_try_and_handler_are_allowed() -> int:
    total = 0
    for i in range(3):
        try:
            if i == 1:
                continue
            total += compute()
        except ValueError:
            break
        finally:
            total += 1
    return total


def __main__() -> int:
    return 0
'''

MESSAGES = {
    "possibly": "local variable '{name}' is possibly unbound",
    "never": "local variable '{name}' referenced before assignment",
    "break": "'break' inside 'finally' is not allowed",
    "continue": "'continue' inside 'finally' is not allowed",
    "return": "'return' inside 'finally' is not allowed",
}
MARKER = re.compile(r"# ERR (possibly|never|break|continue|return)(?: (\w+))?\s*$")


def expected_diagnostics(text: str) -> set[tuple[int, str]]:
    out: set[tuple[int, str]] = set()
    for lineno, line in enumerate(text.splitlines(), start=1):
        m = MARKER.search(line)
        if m:
            kind, name = m.group(1), m.group(2) or ""
            out.add((lineno, MESSAGES[kind].format(name=name)))
    return out


def run_check(natpy: str, work: Path, name: str, text: str) -> tuple[set[tuple[int, str]], str]:
    src = work / name / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / f"{name}.py").write_text(text, encoding="utf-8")
    cmd = [natpy, "--check", "--error-format", "json", str(src), "--main", name,
           "--cache-dir", str(work / name / "cache")]
    p = subprocess.run(cmd, cwd=REPO_ROOT, env=dict(os.environ), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    got: set[tuple[int, str]] = set()
    for raw in (p.stdout + "\n" + p.stderr).splitlines():
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        try:
            d = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if d.get("severity") == "error" and "line" in d:
            got.add((d["line"], d["message"]))
    return got, p.stdout + p.stderr


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx")
    ap.add_argument("--ar")
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--windows-toolchain", default=None)
    args = ap.parse_args()
    work = Path(args.workdir)

    failures: list[str] = []
    for name, text in (("da_errors", ERRORS_SRC), ("da_jumps", JUMPS_SRC)):
        want = expected_diagnostics(text)
        got, raw = run_check(args.natpy, work, name, text)
        # An expected message is a prefix: the PEP 765 texts carry a trailing rationale.
        matched = {g for g in got if any(g[0] == w[0] and g[1].startswith(w[1]) for w in want)}
        for item in sorted(w for w in want if not any(g[0] == w[0] and g[1].startswith(w[1]) for g in got)):
            failures.append(f"{name}: missing diagnostic at line {item[0]}: {item[1]}")
        for item in sorted(got - matched):
            failures.append(f"{name}: unexpected diagnostic at line {item[0]}: {item[1]}")
        print(f"[definite_assignment:{name}] expected {len(want)}, got {len(got)}")
        if len(matched) != len(got) or len(matched) != len(want):
            print(raw[-3000:])

    if failures:
        print("FAIL: definite assignment diagnostics differ:")
        for f in failures:
            print("  - " + f)
        return 1
    print("PASS: definite assignment diagnostics")
    return 0


if __name__ == "__main__":
    sys.exit(main())
