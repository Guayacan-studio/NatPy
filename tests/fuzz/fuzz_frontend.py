#!/usr/bin/env python3
"""Grammar-based fuzzing of the NatPy front end (S1 parse / S2 outline).

This is the fuzzing test tier called for in
``docs/04-compiler-internals/testing.md``'s Open-design-questions section
("Fuzzing. Resolved: add now."). It sits alongside
``tests/harness/run_tests.py`` but tests a different property: not "does the
compiler accept/reject the *right* programs" (that's the fixture battery),
but "does the compiler ever crash the process on syntactically-unusual-but-
valid input". It never checks output correctness and does not run CPython as
an oracle.

Approach
--------
Hand-rolling a Python grammar generator is a lot of surface to build and
maintain. Instead this harness leans on the host CPython's own ``ast``
module, which already *is* a complete, authoritative Python grammar:

1. Parse existing fixtures under ``tests/cases/`` and ``tests/errors/`` (the
   hand-written corpus already exercises a wide swath of the language) into
   ASTs. These are the seeds.
2. Apply randomized AST-level mutations (statement deletion/reordering,
   swapping subtrees between same-typed slots, literal-value tweaks,
   operator swaps) via a handful of small ``ast.NodeTransformer``-style
   passes.
3. ``ast.unparse()`` the mutated tree back to source text, after verifying
   with ``compile(tree, ..., "exec")`` that the mutated AST is itself
   structurally legal (a mutation can produce an AST CPython's ``compile()``
   rejects, e.g. assigning to a literal) and that the unparsed text
   round-trips through ``ast.parse`` + ``compile`` again.

Because every mutant is a real CPython AST unparsed back to text, every
mutant that survives step 3 is, by construction, syntactically valid Python
as CPython's own grammar defines it — exactly the "syntactically-varied-but-
CPython-grammar-valid" property this tier is supposed to test. The mutant is
*not* required to be semantically sensible NatPy input (types may not check,
names may be undefined, control flow may be nonsensical) — that is the
point: the front end (S1 parse, S2 outline) must either accept it or reject
it with a clean diagnostic, never crash.

Each mutant is fed to the ``natpy`` binary as ``natpy --check --error-format
json <file>`` (the cheapest invocation that reaches S1 parse + S2 outline;
--check stops after S5 but a front-end crash or hang happens long before
that, and using --check rather than a lower-level flag keeps this a single
well-defined CLI invocation rather than requiring a special debug entry
point). The result is classified as:

- **OK** — exit code 0 (accepted), or exit code 1 with output that parses
  cleanly as the ``--error-format json`` newline-delimited diagnostic schema
  (cli.md §4a).
- **CRASH** (a fuzzing-tier *failure*) — a signal-based crash (SIGSEGV,
  SIGABRT, ...), a hang past ``--timeout``, exit code 4 (NatPy's own
  "internal compiler error" convention, cli.md §4), or any exit code /
  output combination the JSON diagnostic format can't explain (e.g. exit 1
  with output that isn't valid JSON, or an unexpected exit code such as 2/3
  that isn't accompanied by parseable diagnostics).

Usage
-----
    python tests/fuzz/fuzz_frontend.py --natpy build/macos-clang/natpy
    python tests/fuzz/fuzz_frontend.py --natpy build/macos-clang/natpy -n 500 --seed 12345
    python tests/fuzz/fuzz_frontend.py --natpy build/macos-clang/natpy --keep-crashes tests/fuzz/.crashes
    python tests/fuzz/fuzz_frontend.py --natpy build/macos-clang/natpy -j 8

Exit status is 0 if no crash was found (any number of clean rejections is
fine), 1 if at least one mutant crashed the compiler. ``--seed`` makes a run
reproducible: the same seed + the same corpus + the same ``-n`` always
generates the same mutant sequence (subject to the corpus files themselves
not changing) -- this holds regardless of ``-j``/``--jobs``, since mutant
*generation* (which consumes the RNG) always runs single-threaded, start to
finish, before any mutant is handed to the worker pool below; only the
"spawn `natpy --check` on this mutant and classify its exit" step, one
subprocess per mutant with no shared state, runs concurrently.

This script is dependency-free (standard library only), matching the
conventions of ``tests/harness/run_tests.py`` (including its ``-j``/
``--jobs`` flag and ``ThreadPoolExecutor`` use for the same reason: each
mutant's real work is an OS process spawn-and-wait, so a thread pool
parallelizes wall-clock time without fighting the GIL).
"""
from __future__ import annotations

import argparse
import ast
import copy
import dataclasses
import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import threading
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

# Mutated-then-recombined operators/operands (e.g. "x is 5") are exactly the
# kind of unusual-but-legal construct this fuzzer is supposed to produce;
# CPython's own compile() emits a SyntaxWarning for some of them, which is
# noise on *our* stderr (not natpy's) during mutant validation, not a
# finding.
warnings.filterwarnings("ignore", category=SyntaxWarning)

FUZZ_DIR = Path(__file__).resolve().parent
TESTS_DIR = FUZZ_DIR.parent
REPO_ROOT = TESTS_DIR.parent
SHIM_DIR = REPO_ROOT / "runtime" / "python"

DEFAULT_CORPUS_DIRS = [TESTS_DIR / "cases", TESTS_DIR / "errors"]


# --------------------------------------------------------------------------- #
# Mutation operators
#
# Each operator takes (tree, rng) and mutates `tree` in place, returning True
# if it found something to mutate and did so, False if there was nothing
# eligible (the caller tries a different operator / gives up on this attempt).
# --------------------------------------------------------------------------- #
BODY_FIELDS = ("body", "orelse", "finalbody")


def _stmt_body_locations(tree: ast.AST) -> list[tuple[ast.AST, str]]:
    """(node, field) pairs where `field` is a non-trivial list[stmt]."""
    out = []
    for node in ast.walk(tree):
        for f in BODY_FIELDS:
            lst = getattr(node, f, None)
            if isinstance(lst, list) and len(lst) > 1 and all(isinstance(x, ast.stmt) for x in lst):
                out.append((node, f))
    return out


def mut_delete_statement(tree: ast.AST, rng: random.Random) -> bool:
    """Delete one statement from a randomly chosen statement list."""
    candidates = _stmt_body_locations(tree)
    if not candidates:
        return False
    node, field = rng.choice(candidates)
    lst = getattr(node, field)
    del lst[rng.randrange(len(lst))]
    return True


def mut_reorder_body(tree: ast.AST, rng: random.Random) -> bool:
    """Shuffle the order of a randomly chosen statement list."""
    candidates = _stmt_body_locations(tree)
    if not candidates:
        return False
    node, field = rng.choice(candidates)
    lst = getattr(node, field)
    before = list(lst)
    rng.shuffle(lst)
    return lst != before or True  # shuffling a 2-element list can be a no-op; still "applied"


def _iter_child_locations(tree: ast.AST):
    """Yield (parent, field_name, index_or_None) for every AST-node-valued slot."""
    for parent in ast.walk(tree):
        for field_name, value in ast.iter_fields(parent):
            if isinstance(value, ast.AST):
                yield parent, field_name, None
            elif isinstance(value, list):
                for i, item in enumerate(value):
                    if isinstance(item, ast.AST):
                        yield parent, field_name, i


def _get_slot(parent: ast.AST, field: str, idx: Optional[int]):
    val = getattr(parent, field)
    return val if idx is None else val[idx]


def _set_slot(parent: ast.AST, field: str, idx: Optional[int], node: ast.AST) -> None:
    if idx is None:
        setattr(parent, field, node)
    else:
        getattr(parent, field)[idx] = node


def mut_swap_same_type(tree: ast.AST, rng: random.Random) -> bool:
    """Swap two subtrees of the same exact AST node type between two random slots.

    This exercises unusual (but grammar-legal) combinations that a
    hand-written fixture wouldn't produce, e.g. a comparison's right operand
    swapped in from a completely different expression of the same node type.
    """
    by_type: dict[type, list[tuple]] = {}
    for parent, field, idx in _iter_child_locations(tree):
        val = _get_slot(parent, field, idx)
        by_type.setdefault(type(val), []).append((parent, field, idx))
    eligible = [locs for locs in by_type.values() if len(locs) >= 2]
    if not eligible:
        return False
    locs = rng.choice(eligible)
    (p1, f1, i1), (p2, f2, i2) = rng.sample(locs, 2)
    v1 = _get_slot(p1, f1, i1)
    v2 = _get_slot(p2, f2, i2)
    _set_slot(p1, f1, i1, copy.deepcopy(v2))
    _set_slot(p2, f2, i2, copy.deepcopy(v1))
    return True


_INT_DELTAS = (-1000, -100, -1, 1, 7, 100, 1000)
_FLOAT_DELTAS = (-1.0, -0.5, 0.5, 1.0)
_STR_SUFFIXES = ("", "_x", "!", "\n", "é")


def mut_literal(tree: ast.AST, rng: random.Random) -> bool:
    """Perturb the value of a randomly chosen Constant node."""
    consts = [n for n in ast.walk(tree) if isinstance(n, ast.Constant)]
    if not consts:
        return False
    n = rng.choice(consts)
    v = n.value
    if isinstance(v, bool):
        n.value = not v
    elif isinstance(v, int):
        n.value = v + rng.choice(_INT_DELTAS)
    elif isinstance(v, float):
        n.value = v + rng.choice(_FLOAT_DELTAS)
    elif isinstance(v, str):
        n.value = v + rng.choice(_STR_SUFFIXES)
    else:
        return False
    return True


_ARITH_OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
_BIT_OPS = (ast.BitAnd, ast.BitOr, ast.BitXor, ast.LShift, ast.RShift)
_CMP_OPS = (ast.Lt, ast.Gt, ast.LtE, ast.GtE, ast.Eq, ast.NotEq)
_UNARY_OPS = (ast.Not, ast.UAdd, ast.USub, ast.Invert)


def _swap_within_family(op: ast.AST, families: tuple[tuple[type, ...], ...]):
    for family in families:
        if type(op) in family:
            choices = [c for c in family if c is not type(op)]
            return choices
    return None


def mut_operator(tree: ast.AST, rng: random.Random) -> bool:
    """Swap an operator for a different one of a compatible arity/category."""
    binops = [n for n in ast.walk(tree) if isinstance(n, ast.BinOp)]
    boolops = [n for n in ast.walk(tree) if isinstance(n, ast.BoolOp)]
    unaryops = [n for n in ast.walk(tree) if isinstance(n, ast.UnaryOp)]
    compares = [n for n in ast.walk(tree) if isinstance(n, ast.Compare) and n.ops]

    pools = [p for p in (binops, boolops, unaryops, compares) if p]
    if not pools:
        return False
    pool = rng.choice(pools)
    n = rng.choice(pool)

    if isinstance(n, ast.BinOp):
        choices = _swap_within_family(n.op, (_ARITH_OPS, _BIT_OPS))
        if not choices:
            return False
        n.op = rng.choice(choices)()
    elif isinstance(n, ast.BoolOp):
        n.op = ast.Or() if isinstance(n.op, ast.And) else ast.And()
    elif isinstance(n, ast.UnaryOp):
        choices = [c for c in _UNARY_OPS if c is not type(n.op)]
        n.op = rng.choice(choices)()
    elif isinstance(n, ast.Compare):
        idx = rng.randrange(len(n.ops))
        choices = [c for c in _CMP_OPS if c is not type(n.ops[idx])]
        n.ops[idx] = rng.choice(choices)()
    else:
        return False
    return True


MUTATORS = (mut_delete_statement, mut_reorder_body, mut_swap_same_type, mut_literal, mut_operator)


# --------------------------------------------------------------------------- #
# Mutant generation
# --------------------------------------------------------------------------- #
@dataclasses.dataclass
class Mutant:
    seed: Path
    source: str
    n_mutations: int


def load_corpus(dirs: list[Path]) -> list[Path]:
    files: list[Path] = []
    for d in dirs:
        if d.exists():
            files.extend(sorted(d.glob("*.py")))
    return files


def parse_seed(path: Path) -> Optional[ast.AST]:
    try:
        return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return None


def make_mutant(
    seed_path: Path,
    seed_tree: ast.AST,
    rng: random.Random,
    min_mutations: int = 1,
    max_mutations: int = 4,
    max_attempts: int = 8,
) -> Optional[Mutant]:
    """Try up to `max_attempts` times to produce a valid mutant from this seed.

    Returns None if every attempt produced something CPython itself rejects
    (a mutation that breaks the AST's own structural invariants, e.g.
    assigning to a literal) -- that is a discarded attempt, not a fuzzing
    finding, since this tier only tests *valid* Python input.
    """
    for _ in range(max_attempts):
        tree = copy.deepcopy(seed_tree)
        target = rng.randint(min_mutations, max_mutations)
        funcs = list(MUTATORS)
        rng.shuffle(funcs)
        applied = 0
        # Try each operator a few times (in shuffled order) until we hit the
        # target count or run out of patience for this attempt.
        tries = 0
        while applied < target and tries < target * 3 + 3:
            f = funcs[tries % len(funcs)]
            if f(tree, rng):
                applied += 1
            tries += 1
        if applied == 0:
            continue

        ast.fix_missing_locations(tree)
        try:
            compile(tree, "<fuzz-ast>", "exec")
        except BaseException:
            continue  # mutated AST is not itself legal; discard this attempt

        try:
            source = ast.unparse(tree)
        except Exception:
            continue

        # Round-trip: the *text* natpy will actually read must also be valid,
        # since natpy re-parses source text, not our in-process AST.
        try:
            reparsed = ast.parse(source, filename="<fuzz>")
            compile(reparsed, "<fuzz>", "exec")
        except SyntaxError:
            continue

        return Mutant(seed=seed_path, source=source, n_mutations=applied)
    return None


# --------------------------------------------------------------------------- #
# Driving natpy + classification
# --------------------------------------------------------------------------- #
@dataclasses.dataclass
class Verdict:
    status: str  # "OK" | "CRASH"
    detail: str


def _valid_json_diagnostics(stdout: str, stderr: str) -> tuple[bool, str]:
    text = stdout if stdout.strip() else stderr
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return False, "no diagnostic output on exit 1"
    for ln in lines:
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError as e:
            return False, f"line is not valid JSON ({e})"
        if not isinstance(obj, dict):
            return False, "JSON line is not an object"
        # main.cpp's report_timing() unconditionally appends one
        # {"type":"timing",...} line to every --error-format json run,
        # alongside (not instead of) any diagnostics -- it has no
        # "severity" field by design, since it isn't a diagnostic.
        if obj.get("type") == "timing":
            continue
        if "severity" not in obj:
            return False, "JSON line missing a 'severity' field"
    return True, "ok"


def run_natpy(natpy: str, source_path: Path, timeout: float, jobs: Optional[int] = None):
    """Returns (CompletedProcess | None, timed_out: bool).

    `jobs`, when given, is forwarded as natpy's own `-j` -- this harness's
    concurrent pass (run_one below) scales it down from this script's own
    `--jobs` so N concurrent `natpy --check` subprocesses don't each also
    spin up a full hardware_concurrency() thread pool of their own (S1's
    parser fan-out, ensure_thread_interpreter): same oversubscription fix as
    tests/harness/run_tests.py's `_natpy_jobs`. Left unset for the solo
    post-pass timeout retry, where this is the only natpy process running
    and the machine's full width is exactly what should resolve a flaky
    timeout, not mask it behind an artificially narrow pool.
    """
    argv = [
        natpy, "--check", "--error-format", "json",
        "-I", str(SHIM_DIR), "-I", str(source_path.parent),
        str(source_path),
    ]
    if jobs is not None:
        argv += ["-j", str(jobs)]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return proc, False
    except subprocess.TimeoutExpired:
        return None, True


def classify(proc: Optional[subprocess.CompletedProcess], timed_out: bool) -> Verdict:
    if timed_out:
        return Verdict("CRASH", "timed out (possible hang in the front end)")
    assert proc is not None
    rc = proc.returncode
    if rc < 0:
        try:
            name = signal.Signals(-rc).name
        except ValueError:
            name = str(-rc)
        return Verdict("CRASH", f"killed by signal {name}")
    if rc == 0:
        return Verdict("OK", "accepted")
    if rc == 1:
        ok, why = _valid_json_diagnostics(proc.stdout, proc.stderr)
        if ok:
            return Verdict("OK", "clean diagnostic")
        return Verdict("CRASH", f"exit 1 but {why}")
    # 2 (usage), 3 (backend), 4 (internal-consistency, cli.md's own
    # "assertion failed" convention), or anything else: none of these are a
    # sane outcome for "type-check this single valid-Python file", so treat
    # them as this tier's definition of a crash.
    return Verdict("CRASH", f"unexplained exit code {rc}")


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--natpy", required=True, help="path to the natpy compiler executable")
    ap.add_argument("-n", "--count", type=int, default=200, help="number of mutants to generate and run")
    ap.add_argument("--seed", type=int, default=None, help="RNG seed for reproducibility (default: time-based, printed)")
    ap.add_argument("--timeout", type=float, default=10.0, help="per-mutant wall-clock timeout in seconds")
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1,
                     help="number of mutants to run against natpy concurrently (default: os.cpu_count())")
    ap.add_argument("--min-mutations", type=int, default=1, help="minimum mutation operators applied per mutant")
    ap.add_argument("--max-mutations", type=int, default=4, help="maximum mutation operators applied per mutant")
    ap.add_argument("--corpus-dir", action="append", default=[], help="additional seed corpus directory (repeatable); default: tests/cases and tests/errors")
    ap.add_argument("--keep-crashes", default=None, help="directory to write crashing mutant source into (default: a temp dir, printed on first crash)")
    ap.add_argument("--quiet", action="store_true", help="only print crashes and the final summary")
    args = ap.parse_args()

    rng_seed = args.seed if args.seed is not None else int(time.time() * 1000) & 0xFFFFFFFF
    rng = random.Random(rng_seed)

    corpus_dirs = [Path(d) for d in args.corpus_dir] or DEFAULT_CORPUS_DIRS
    corpus = load_corpus(corpus_dirs)
    if not corpus:
        print(f"no seed files found under {corpus_dirs}", file=sys.stderr)
        return 2

    seed_trees: dict[Path, ast.AST] = {}
    for path in corpus:
        tree = parse_seed(path)
        if tree is not None:
            seed_trees[path] = tree
    if not seed_trees:
        print("no seed file parsed as valid Python; nothing to fuzz", file=sys.stderr)
        return 2

    print(f"fuzz_frontend: seed={rng_seed} corpus={len(seed_trees)} files, generating {args.count} mutants")

    crash_dir: Optional[Path] = Path(args.keep_crashes) if args.keep_crashes else None
    tmp_holder = None
    if crash_dir is None:
        tmp_holder = tempfile.TemporaryDirectory(prefix="natpy-fuzz-crashes-")
        crash_dir = Path(tmp_holder.name)
    crash_dir.mkdir(parents=True, exist_ok=True)

    workdir_holder = tempfile.TemporaryDirectory(prefix="natpy-fuzz-run-")
    workdir = Path(workdir_holder.name)

    seed_paths = list(seed_trees.keys())
    n_ok = n_crash = n_discarded = 0
    crashes: list[tuple[int, Path, Verdict, Path]] = []
    # A timeout during the concurrent pass is ambiguous: with `--jobs` set to
    # `os.cpu_count()` (the default), a genuine front-end infinite loop and a
    # mutant that simply got scheduled behind `jobs - 1` CPU-bound siblings on
    # a loaded/virtualized CI worker look identical from here -- both exceed
    # `--timeout` wall-clock. A real Windows CI run hit exactly this: 4
    # mutants "timed out" in the same concurrent batch, but each one, run
    # alone (no siblings), finishes in ~1s -- confirmed by rerunning the
    # identical seed+index+mutation-count mutants after the fact. Pending
    # timeouts are collected here instead of reported immediately; each gets
    # exactly one retry, run strictly serially after every concurrent worker
    # has drained (see below), so the retry never competes with another
    # mutant for CPU. Only a mutant that times out again under that
    # uncontended rerun is a genuine hang.
    pending_timeouts: list[tuple[int, Path, Mutant, Path]] = []

    # Generation stays single-threaded and fully sequential -- it's the only
    # part of this run that touches `rng`, and doing it up front (rather than
    # interleaved with dispatch below) is what keeps a given --seed's mutant
    # sequence identical regardless of --jobs (see module docstring).
    jobs: list[tuple[int, Path, Mutant]] = []
    for i in range(args.count):
        seed_path = rng.choice(seed_paths)
        mutant = make_mutant(
            seed_path, seed_trees[seed_path], rng,
            min_mutations=args.min_mutations, max_mutations=args.max_mutations,
        )
        if mutant is None:
            n_discarded += 1
            continue
        jobs.append((i, seed_path, mutant))

    print_lock = threading.Lock()

    def report_crash(i: int, seed_path: Path, mutant: Mutant, verdict: Verdict,
                      proc: Optional[subprocess.CompletedProcess]) -> None:
        nonlocal n_crash
        n_crash += 1
        saved = crash_dir / f"crash_{i:05d}_{seed_path.stem}.py"
        saved.write_text(mutant.source, encoding="utf-8")
        crashes.append((i, seed_path, verdict, saved))
        stdout = proc.stdout if proc else ""
        stderr = proc.stderr if proc else ""
        print(f"CRASH  [{i:05d}] seed={seed_path.name:32} muts={mutant.n_mutations} {verdict.detail}")
        print(f"       saved mutant source to: {saved}")
        if stdout.strip():
            print(f"       stdout: {stdout.strip()[:300]}")
        if stderr.strip():
            print(f"       stderr: {stderr.strip()[:300]}")

    # Scales this script's own `--jobs` down against the caller's -- run
    # under the harness's `-j` (see run_fuzz/-j forwarding in run_tests.py)
    # this is the same product-bounded-by-cpu_count() shape as
    # _natpy_jobs there; run standalone, os.cpu_count() // args.jobs caps it
    # the same way against this script's own concurrent dispatch below.
    natpy_jobs = max(1, (os.cpu_count() or 1) // max(1, args.jobs))

    def run_one(job: tuple[int, Path, Mutant]) -> None:
        nonlocal n_ok
        i, seed_path, mutant = job
        mutant_path = workdir / f"mutant_{i:05d}.py"
        mutant_path.write_text(mutant.source, encoding="utf-8")

        proc, timed_out = run_natpy(args.natpy, mutant_path, args.timeout, jobs=natpy_jobs)

        if timed_out:
            # Don't classify yet -- see `pending_timeouts`' own comment above.
            with print_lock:
                pending_timeouts.append((i, seed_path, mutant, mutant_path))
            return

        verdict = classify(proc, timed_out)
        with print_lock:
            if verdict.status == "OK":
                n_ok += 1
                if not args.quiet:
                    print(f"OK     [{i:05d}] seed={seed_path.name:32} muts={mutant.n_mutations} {verdict.detail}")
            else:
                report_crash(i, seed_path, mutant, verdict, proc)

    # Dispatch is the only concurrent part: each job is an independent
    # `natpy --check` subprocess spawn-and-wait against its own mutant file,
    # writes only to its own uniquely-indexed paths, and only ever mutates
    # the run-level tallies/`crashes`/`pending_timeouts` under `print_lock` --
    # so no ordering or shared-state hazard from running many of these at once.
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        list(pool.map(run_one, jobs))

    # Every concurrent worker has now finished, so the machine is as
    # uncontended as this run gets -- resolve each pending timeout with one
    # solo rerun (double the original timeout, as extra headroom against any
    # residual contention, e.g. an OS/AV background scan winding down) before
    # trusting it as a genuine hang.
    for i, seed_path, mutant, mutant_path in pending_timeouts:
        retry_proc, retry_timed_out = run_natpy(args.natpy, mutant_path, args.timeout * 2)
        retry_verdict = classify(retry_proc, retry_timed_out)
        if retry_verdict.status == "OK":
            n_ok += 1
            # Always printed, even under --quiet: a mutant that only times out
            # under concurrency is a flakiness signal worth surfacing in CI
            # logs, unlike the routine per-mutant OK lines --quiet exists to hide.
            print(f"OK     [{i:05d}] seed={seed_path.name:32} muts={mutant.n_mutations} "
                  f"{retry_verdict.detail} (timed out once under concurrency, clean when rerun alone)")
        else:
            report_crash(i, seed_path, mutant, retry_verdict, retry_proc)

    print()
    print(f"{n_ok} ok, {n_crash} crash, {n_discarded} discarded (unmutatable/invalid attempts) "
          f"out of {args.count} requested mutants")
    if crashes:
        print(f"\ncrash-triggering mutants saved under: {crash_dir}")
        print("reproduce a single crash with:")
        print(f"  {args.natpy} --check --error-format json -I {SHIM_DIR} <mutant-file>")

    return 1 if n_crash else 0


if __name__ == "__main__":
    sys.exit(main())
