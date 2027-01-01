#!/usr/bin/env python3
"""Compares random programs compiled by natpy with CPython (docs/04-compiler-internals/testing.md §7).

    python3 tests/fuzz/fuzz_programs.py --natpy build/scons/<cache_key>/bin/natpy -n 200
    python3 tests/fuzz/fuzz_programs.py --natpy <natpy> --seed 17 -n 1 --reduce
    python3 tests/fuzz/fuzz_programs.py --natpy <natpy> --replay <finding.py>

Each program comes from a seed (program_generator.py), runs under CPython first and then as natpy compiled it, on both
memory backends. What can go wrong is one of:

- `rejected`: natpy refuses a program that is well typed;
- `backend`: natpy accepts it and the C++ compiler does not, or natpy itself fails;
- `crash`: the program dies or does not end;
- `output`: it prints something else than under CPython.

A finding is written to `--out` as the program with natpy's answer in a comment, reduced with `--reduce` to the few
statements that still show it. The exit status is 1 when there is one. The same seed always gives the same program.
"""
from __future__ import annotations

import argparse
import ast
import copy
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from program_generator import Generator

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SHIM_DIR = REPO_ROOT / "runtime" / "python"
MARKS = ("_F", "_I")

# What CPython runs before the program. A NatPy int has 64 bits, so a case that needs more is out of scope, and so is
# one that builds a huge value.
ORACLE = '''
import sys as _sys


class _OutOfScope(BaseException):
    pass


def _F(v):
    return float(v)


def _I(v):
    return int(v)


def _ck(v):
    if type(v) is int and not -2**63 <= v < 2**63 or type(v) in (str, list) and len(v) > 20000:
        raise _OutOfScope()
    return v
'''
# Errors of a program that is not well typed. The generator does not produce them, but a reduction step can.
ILL_TYPED = ("TypeError", "NameError", "UnboundLocalError", "AttributeError", "SyntaxError", "RecursionError")


class Unmark(ast.NodeTransformer):
    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.func, ast.Name) and node.func.id in MARKS:
            return node.args[0]
        return node


class Guard(ast.NodeTransformer):
    """Passes every computed number and string through `_ck`."""

    def wrap(self, node: ast.expr) -> ast.expr:
        return ast.Call(ast.Name("_ck", ast.Load()), [node], [])

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)
        return self.wrap(node)

    visit_UnaryOp = visit_BinOp

    def visit(self, node: ast.AST) -> ast.AST:
        # A pattern computes nothing, and `_ck(-2)` in one would name a class.
        return node if isinstance(node, ast.pattern) else super().visit(node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        name = node.func.id if isinstance(node.func, ast.Name) else ""
        return self.wrap(node) if name in ("int", "sum", "abs") else node

    def visit_AugAssign(self, node: ast.AugAssign) -> list[ast.stmt]:
        self.generic_visit(node)
        read = copy.deepcopy(node.target)
        read.ctx = ast.Load()  # type: ignore[attr-defined]
        return [node, ast.Expr(self.wrap(read))]


def for_natpy(tree: ast.Module) -> str:
    return ast.unparse(ast.fix_missing_locations(Unmark().visit(copy.deepcopy(tree)))) + "\n"


def for_cpython(tree: ast.Module) -> str:
    tree = ast.fix_missing_locations(Guard().visit(copy.deepcopy(tree)))
    future, rest = tree.body[:1], tree.body[1:]
    head = ast.parse(ORACLE).body
    return ast.unparse(ast.Module([*future, *head, *rest], [])) + "\n\nif __name__ == '__main__':\n    __main__()\n"


class Finding:
    def __init__(self, kind: str, detail: str, cases: set[int] | None = None, backend: str = "") -> None:
        self.kind, self.detail, self.cases, self.backend = kind, detail, cases or set(), backend

    def signature(self) -> str:
        """What two findings of one cause have in common: the message without names, numbers and quoted types."""
        text = "\n".join(self.detail.splitlines()[:2 if self.kind == "output" else 1])
        text = re.sub(r"^case \d+: ", "", text)
        if self.kind != "rejected":  # there, the types it quotes tell the causes apart
            text = re.sub(r"'[^']*'|\"[^\"]*\"", "'_'", text)
        text = re.sub(r"\b[A-Za-z]+_?\d+\b", "_", text)
        text = re.sub(r"\b[a-z]*\.(cpp|h|py):\d+:\d+", "", text)
        text = re.sub(r"-?\b\d[\d.]*(e[+-]?\d+)?", "0", text)
        return (self.kind + ": " + " ".join(text.split()))[:200]


def split_cases(out: str) -> dict[int, str]:
    parts = re.split(r"^case (\d+)$", out, flags=re.M)
    return {int(k): v for k, v in zip(parts[1::2], parts[2::2])}


class Cache:
    """The compile cache of the builds, which gives them one precompiled header. natpy never prunes a cache and no
    program comes twice, so after some builds the next ones start a new one and the last to use the old one deletes it."""
    BUILDS = 200

    def __init__(self, work: Path) -> None:
        self.work, self.lock, self.started, self.users = work, threading.Lock(), 0, {}

    def __enter__(self) -> Path:
        with self.lock:
            path = self.work / f"cache{self.started // self.BUILDS}"
            self.started += 1
            self.users[path] = self.users.get(path, 0) + 1
        self.held.path = path
        return path

    held = threading.local()

    def __exit__(self, *_: object) -> None:
        path = self.held.path
        with self.lock:
            self.users[path] -= 1
            done = self.users[path] == 0 and path != self.work / f"cache{self.started // self.BUILDS}"
            if done:
                del self.users[path]
        if done:
            shutil.rmtree(path, ignore_errors=True)


class Runner:
    def __init__(self, args: argparse.Namespace, work: Path) -> None:
        self.args, self.work, self.cache = args, work, Cache(work)
        self.env = {k: v for k, v in os.environ.items() if k not in ("CLICOLOR_FORCE", "FORCE_COLOR")}
        self.env.update(PYTHONPATH=str(SHIM_DIR), PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        self.backends = {"gc": [], "no-gc": ["--no-gc"]}
        if args.backend != "both":
            self.backends = {args.backend: self.backends[args.backend]}

    def run(self, cmd: list[str], timeout: float) -> tuple[int | None, str, str]:
        try:
            p = subprocess.run(cmd, capture_output=True, env=self.env, timeout=timeout)
        except subprocess.TimeoutExpired:
            return None, "", "no end"
        text = [b.decode("utf-8", "replace").replace("\r\n", "\n") for b in (p.stdout, p.stderr)]
        return p.returncode, text[0], text[1]

    def oracle(self, tree: ast.Module, d: Path) -> tuple[str | None, str]:
        """CPython's output, or None and why the program is no test."""
        path = d / "oracle.py"
        path.write_text(for_cpython(tree), encoding="utf-8")
        code, out, err = self.run([sys.executable, str(path)], self.args.timeout)
        if code != 0:
            return None, out + "\n" + (err.strip().splitlines() or ["?"])[-1]
        bad = next((e for e in ILL_TYPED if f"raised {e}" in out), None)
        return (None, out + "\n" + bad) if bad else (out, "")

    def natpy(self, d: Path, extra: list[str], stem: str) -> tuple[int | None, str]:
        """Compiles `d/prog.py`; the exit status and what natpy printed."""
        cmd = [self.args.natpy, str(d / "prog.py"), "-I", str(SHIM_DIR), "-j", "1", *extra]
        if "--check" in extra:
            code, out, err = self.run(cmd, 300)
            return code, out + err
        with self.cache as cache:
            # A fused multiply-add rounds once where CPython rounds twice (operators-dunders.md §5, "Rounding").
            exact = [] if Path(self.args.cxx or "").stem.lower() == "cl" else ["--ccflags", "-ffp-contract=off"]
            cmd += [*exact, "--compile-cache", str(cache), "--out-dir", str(d / stem),
                    "-o", str(d / (stem + ".exe")), *self.args.natpy_flag]
            if self.args.cxx:
                cmd += ["--cxx", self.args.cxx]
            if self.args.windows_toolchain:
                cmd += ["--windows-toolchain", self.args.windows_toolchain]
            code, out, err = self.run(cmd, 300)
        return code, out + err

    def test(self, tree: ast.Module, like: Finding | None = None) -> Finding | None | str:
        """The first thing wrong with a program, None when it is right, or why it cannot be judged. With `like`, only
        as much is run as a finding of that kind needs."""
        with tempfile.TemporaryDirectory(dir=self.work) as name:
            d = Path(name)
            (d / "prog.py").write_text(for_natpy(tree), encoding="utf-8")
            expected, why = self.oracle(tree, d)
            if expected is None:
                return why
            if like and like.kind == "rejected":
                code, text = self.natpy(d, ["--check"], "check")
                return None if code == 0 else self.refused(text, code)
            wanted = split_cases(expected)
            for backend, flags in self.backends.items():
                if like and backend != like.backend:
                    continue
                code, text = self.natpy(d, flags, backend)
                if code != 0:
                    return self.refused(text, code, backend)
                code, out, err = self.run([str(d / (backend + ".exe"))], self.args.timeout)
                got = split_cases(out)
                wrong = {k for k, v in wanted.items() if got.get(k) != v}
                if code != 0:
                    return Finding("crash", f"exit {code}: {err.strip()[-600:]}", {max(got, default=0)}, backend)
                if wrong:
                    k = min(wrong)
                    a, b = wanted[k].strip().splitlines(), got.get(k, "").strip().splitlines()
                    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
                    say = lambda s: s[i] if i < len(s) else "<nothing>"  # noqa: E731
                    return Finding("output", f"case {k}: CPython prints {say(a)[:300]}\n  natpy prints {say(b)[:300]}",
                                   wrong, backend)
            return None

    @staticmethod
    def refused(text: str, code: int | None, backend: str = "") -> Finding:
        lines = [re.sub(r"^.*?prog\.py:\d+:\d+: ", "", s) for s in text.splitlines()]
        errors = [s for s in lines if "error" in s.lower()]
        cpp = next((s for s in text.splitlines() if re.search(r"(\.cpp|\.h|\.py):\d+:\d+: (fatal )?error: ", s)), None)
        if code == 1 and not re.search(r"\.(cpp|h):\d+", text) and "C++ compil" not in text:
            return Finding("rejected", "\n".join(errors[:4]) or text[:600], backend=backend)
        if cpp:
            errors = [re.sub(r"^.*?error: ", "", cpp), *errors]
        return Finding("backend", "\n".join(errors[:6]) or f"exit {code}: {text[:600]}", backend=backend)


# --- reduction ---------------------------------------------------------------------------------------------------------
def keep_cases(tree: ast.Module, cases: set[int]) -> ast.Module:
    tree = copy.deepcopy(tree)
    names = {f"case_{k}" for k in cases}
    tree.body = [s for s in tree.body
                 if not (isinstance(s, ast.FunctionDef) and s.name.startswith("case_") and s.name not in names)]
    main = next(s for s in tree.body if isinstance(s, ast.FunctionDef) and s.name == "__main__")
    main.body = [s for s in main.body if not isinstance(s, ast.Expr) or s.value.args[1].id in names]  # type: ignore
    return tree


def replaced(tree: ast.Module, path: list[tuple[str, int | None]], new: list[ast.AST] | ast.AST | None) -> ast.Module:
    """A copy of `tree` with the node at `path` replaced: by nodes in its list, by a node, or (None) removed."""
    tree = copy.deepcopy(tree)
    node: ast.AST = tree
    for field, i in path[:-1]:
        node = getattr(node, field) if i is None else getattr(node, field)[i]
    field, i = path[-1]
    if i is None:
        setattr(node, field, new)
    else:
        old = getattr(node, field)
        old[i:i + 1] = [] if new is None else new if isinstance(new, list) else [new]
        if not old and field == "body":
            old.append(ast.Pass())
    return tree


def without(tree: ast.Module, dropped: set[int]) -> ast.Module:
    """A copy of `tree` without the statements at those places of `droppable`."""
    tree = copy.deepcopy(tree)
    gone = {id(s) for i, s in enumerate(droppable(tree)) if i in dropped}
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody", "handlers"):
            old = getattr(node, field, None)
            if isinstance(old, list) and any(id(s) in gone for s in old):
                left = [s for s in old if id(s) not in gone]
                setattr(node, field, left or ([ast.Pass()] if field == "body" else []))
    return tree


def droppable(tree: ast.Module) -> list[ast.stmt]:
    """The statements a reduction may drop, in the order of the source."""
    kept = {id(n) for s in tree.body if getattr(s, "name", "") in FIXED for n in ast.walk(s)}
    return [n for n, _ in walk(tree, []) if isinstance(n, ast.stmt) and id(n) not in kept
            and not isinstance(n, ast.Pass)]


def walk(node: ast.AST, path: list[tuple[str, int | None]]) -> Iterator[tuple[ast.AST, list[tuple[str, int | None]]]]:
    for field, value in ast.iter_fields(node):
        if isinstance(value, ast.AST):
            yield value, [*path, (field, None)]
            yield from walk(value, [*path, (field, None)])
        elif isinstance(value, list):
            for i, v in enumerate(value):
                if isinstance(v, ast.AST):
                    yield v, [*path, (field, i)]
                    yield from walk(v, [*path, (field, i)])


# What the comparison relies on: `run` names the exception that ends a case.
FIXED = ("run", "__main__")


def smaller(tree: ast.Module) -> Iterator[Callable[[], ast.Module]]:
    """The programs one step smaller, those that drop most first."""
    nodes = [(n, p) for n, p in walk(tree, []) if getattr(tree.body[p[0][1] or 0], "name", "") not in FIXED]
    statements = [(n, p) for n, p in nodes if isinstance(n, ast.stmt) and not isinstance(n, ast.Pass)]
    statements.sort(key=lambda x: -sum(1 for _ in ast.walk(x[0])))
    for n, p in statements:
        yield lambda p=p: replaced(tree, p, None)
    for n, p in statements:
        inner = [s for f in ("body", "orelse", "finalbody") for s in getattr(n, f, [])]
        if inner and not isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            yield lambda p=p, inner=inner: replaced(tree, p, copy.deepcopy(inner))
    simple = (ast.Constant, ast.Name)
    expressions = [(n, p) for n, p in nodes if isinstance(n, ast.expr) and not isinstance(n, simple)]
    expressions.sort(key=lambda x: -sum(1 for _ in ast.walk(x[0])))
    for n, p in expressions:
        for child, _ in walk(n, []):
            if isinstance(child, ast.expr) and isinstance(getattr(child, "ctx", ast.Load()), ast.Load):
                yield lambda p=p, child=child: replaced(tree, p, copy.deepcopy(child))
        for value in (0, "a", True, None):
            yield lambda p=p, value=value: replaced(tree, p, ast.Constant(value))
    for n, p in nodes:
        if p[-1][0] in ("args", "keywords", "elts", "bases", "decorator_list") and p[-1][1] is not None:
            yield lambda p=p: replaced(tree, p, None)


def returns(f: ast.FunctionDef) -> bool:
    """Whether a function that promises a value still ends by giving one."""
    if isinstance(f.returns, ast.Constant) and f.returns.value is None:
        return True
    return isinstance(f.body[-1], (ast.Return, ast.Raise)) or any(isinstance(n, ast.Yield) for n in ast.walk(f))


def reduce(runner: Runner, tree: ast.Module, finding: Finding, pool: ThreadPoolExecutor, jobs: int,
           cases: int, seconds: float) -> tuple[ast.Module, Finding]:
    signature, deadline = finding.signature(), time.monotonic() + seconds

    def attempt(make: Callable[[], ast.Module]) -> tuple[ast.Module, Finding] | None:
        try:
            t = ast.fix_missing_locations(make())
            compile(ast.unparse(t), "reduced", "exec")
            if not all(returns(n) for n in ast.walk(t) if isinstance(n, ast.FunctionDef)):
                return None
            got = runner.test(t, finding)
        except (SyntaxError, ValueError, TypeError, AttributeError, IndexError):
            return None
        return (t, got) if isinstance(got, Finding) and got.signature() == signature else None

    whole = tree
    ones = [set()] if finding.kind == "backend" else []
    ones += [{k} for k in sorted(finding.cases or range(cases))]
    found = next((r for r in pool.map(attempt, [lambda c=c: keep_cases(whole, c) for c in ones]) if r), None)
    if found:
        tree, finding = found
    size = max(1, len(droppable(tree)) // 2)
    while time.monotonic() < deadline:
        count = len(droppable(tree))
        chunks = [set(range(i, min(i + size, count))) for i in range(0, count, size)]
        results = list(pool.map(attempt, [lambda c=c: without(tree, c) for c in chunks]))
        good = [c for c, r in zip(chunks, results) if r]
        found = attempt(lambda: without(tree, set().union(*good))) if len(good) > 1 else None
        found = found or next((r for r in results if r), None)
        if found:
            tree, finding = found
        elif size == 1:
            break
        if not found or len(good) == 1:
            size = max(1, min(size // 2, len(droppable(tree)) // 2))
    progress = True
    while progress and time.monotonic() < deadline:
        progress = False
        steps, at = list(smaller(tree)), 0
        while at < len(steps) and time.monotonic() < deadline:
            results = list(pool.map(attempt, steps[at:at + jobs]))
            hit = next((r for r in results if r), None)
            if hit:
                tree, finding = hit
                progress = True
                steps = list(smaller(tree))  # what came before `at` failed on a larger program: go on from there
                at = min(at, len(steps))
            else:
                at += jobs
    return tree, finding


# --- the run -----------------------------------------------------------------------------------------------------------
def prune(runner: Runner, tree: ast.Module, cases: int) -> ast.Module | str:
    """The program without the cases CPython cannot judge."""
    left = set(range(cases))
    while left:
        with tempfile.TemporaryDirectory(dir=runner.work) as d:
            got, why = runner.oracle(tree, Path(d))
        if got is not None:
            return tree
        seen = split_cases(why)
        if not seen:
            return why
        bad = {k for k, v in seen.items() if any(f"raised {e}" in v for e in ILL_TYPED)} or {max(seen)}
        if not any(x in why for x in ("_OutOfScope", "RecursionError", "no end")):
            print("generator: " + why.strip().splitlines()[-1], file=sys.stderr)
        left -= bad
        tree = keep_cases(tree, left)
    return "no case left"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--cxx")
    ap.add_argument("--windows-toolchain")
    ap.add_argument("--natpy-flag", action="append", default=[], help="a further natpy flag, e.g. -fsanitize=address")
    ap.add_argument("--backend", choices=("both", "gc", "no-gc"), default="both")
    ap.add_argument("-n", "--count", type=int, default=50, help="programs (default: 50)")
    ap.add_argument("--cases", type=int, default=12, help="cases in a program (default: 12)")
    ap.add_argument("--seed", type=int, default=None, help="the first seed (default: the time)")
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--timeout", type=float, default=20.0, help="seconds a program may run")
    ap.add_argument("--reduce", action="store_true", help="reduce one finding of each kind and message")
    ap.add_argument("--reduce-time", type=float, default=240.0, help="seconds for each reduction")
    ap.add_argument("--out", type=Path, default=Path("fuzz-findings"))
    ap.add_argument("--work", type=Path, help="where the programs are built (default: a temporary directory)")
    ap.add_argument("--replay", type=Path, help="test this program instead of random ones")
    args = ap.parse_args()
    args.natpy = str(Path(args.natpy).resolve())
    seed = args.seed if args.seed is not None else int(time.time())
    temporary = args.work is None
    work = Path(tempfile.mkdtemp(prefix="natpy-fuzz-")) if temporary else args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    runner = Runner(args, work)

    def one(s: int) -> tuple[int, ast.Module | None, Finding | None | str]:
        tree = prune(runner, ast.parse(Generator(s, args.cases).module()), args.cases)
        return (s, None, tree) if isinstance(tree, str) else (s, tree, runner.test(tree))

    try:
        if args.replay:
            got = runner.test(ast.parse(args.replay.read_text(encoding="utf-8")))
            print("right" if got is None else got if isinstance(got, str) else f"{got.kind} {got.backend}: {got.detail}")
            return 0 if got is None else 1
        print(f"seed {seed}, {args.count} programs of {args.cases} cases")
        groups: dict[str, list[tuple[int, ast.Module, Finding]]] = {}
        skipped = 0
        with ThreadPoolExecutor(args.jobs) as pool:
            for s, tree, got in pool.map(one, range(seed, seed + args.count)):
                if isinstance(got, Finding) and tree is not None:
                    groups.setdefault(got.signature(), []).append((s, tree, got))
                elif got is not None:
                    skipped += 1
            order = sorted(groups.items(), key=lambda x: -len(x[1]))

            def reduced(group: tuple[str, list[tuple[int, ast.Module, Finding]]]) -> tuple[ast.Module, Finding]:
                _, tree, finding = group[1][0]
                if not args.reduce:
                    return tree, finding
                return reduce(runner, tree, finding, pool, args.jobs, args.cases, args.reduce_time)

            with ThreadPoolExecutor(4) as reducers:
                results = list(reducers.map(reduced, order))
            for (signature, found), (tree, finding) in zip(order, results):
                s = found[0][0]
                args.out.mkdir(parents=True, exist_ok=True)
                path = args.out / f"{finding.kind}_{s}.py"
                note = "".join(f"# {x}\n" for x in f"{finding.kind} {finding.backend}\n{finding.detail}".splitlines())
                path.write_text(f"# seed {s}: {note[2:]}{ast.unparse(tree)}\n", encoding="utf-8")
                print(f"\n{len(found)}x {signature}\n  seeds {[f[0] for f in found][:12]}\n  {finding.detail}\n  {path}")
        wrong = sum(len(f) for f in groups.values())
        print(f"\n{args.count - wrong - skipped} right, {wrong} wrong, {skipped} skipped")
        return 1 if wrong else 0
    finally:
        if temporary:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
