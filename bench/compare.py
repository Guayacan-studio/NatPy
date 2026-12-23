#!/usr/bin/env python3
"""NatPy against CPython on the programs of bench/programs/.

For each program: the best time of its `run` under both (each program times itself and prints a result that must be the
same), and what the C++ natpy wrote for it is like: its lines per line of Python, its immediately invoked lambdas, its
casts, and the seconds the C++ compiler takes. Nothing here gates CI.

    python3 bench/compare.py                         # the build tree's natpy, default backend, -O 3
    python3 bench/compare.py --no-gc -k nbody -k words
    python3 bench/compare.py --json before.json      # and later: --baseline before.json
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROGRAMS = ROOT / "bench" / "programs"
STDLIB = ROOT / "runtime" / "python" / "natpy_stdlib"


def command(cmd: list[str], env: dict[str, str] | None = None) -> str:
    done = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"failed: {' '.join(cmd)}\n{done.stdout[-4000:]}{done.stderr[-4000:]}")
    return done.stdout


def build_stdlib(natpy: Path, flags: list[str], cache: Path) -> Path:
    """The stdlib at the benchmark's flags, built once for each content of natpy, the runtime and the stdlib."""
    digest = hashlib.sha256(" ".join(flags).encode())
    digest.update(natpy.read_bytes())
    for path in sorted((ROOT / "runtime").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(str(path.relative_to(ROOT)).encode() + path.read_bytes())
    out = cache / digest.hexdigest()[:16]
    if not (out / "done").exists():
        print("building the stdlib ...", file=sys.stderr)
        version = command([str(natpy), "--version"]).split()[1]
        command([str(natpy), "--emit", "library", "--no-stdlib", "--lib-name", "natpy_stdlib", "--lib-version", version,
                 *flags, "--native-archive", str(natpy.parent.parent / "stdlib" / "lib" / "libnatpy_miniz.a"),
                 "-I", str(STDLIB), "--out-dir", str(out / "out"), "--cache-dir", str(out / "cache"),
                 "-o", str(out / "bundles"), str(STDLIB)])
        (out / "done").write_text("")
    return out / "bundles"


def best_run(cmd: list[str], repeat: int, env: dict[str, str] | None = None) -> tuple[str, float]:
    best = float("inf")
    result = ""
    for _ in range(repeat):
        result, seconds = command(cmd, env).rsplit("seconds ", 1)
        best = min(best, float(seconds))
    return result, best


def cpp_facts(out_dir: Path, name: str, python_lines: int) -> dict[str, float]:
    text = "".join((out_dir / name / f"__init__.{ext}").read_text() for ext in ("h", "cpp"))
    lines = [s for s in (line.strip() for line in text.splitlines()) if s and not s.startswith(("//", "#line"))]
    return {
        "lines_ratio": len(lines) / python_lines,
        "lambdas": len(re.findall(r"\}\s*\(\)", text)),
        "casts": len(re.findall(r"\b(?:static_cast|natpy_cast|natpy_box|natpy_unbox)\b", text)),
        "longest_line": max(map(len, lines)),
    }


def measure(name: str, natpy: Path, flags: list[str], bundles: Path, work: Path, repeat: int) -> dict[str, float]:
    source = PROGRAMS / f"{name}.py"
    out_dir = work / name
    binary = work / f"{name}.bin"
    build = [str(natpy), *flags, "--lib-search", str(bundles), "--no-incremental", "--main", name,
             "--cache-dir", str(work / "cache"), "--out-dir", str(out_dir), "-o", str(binary), str(source)]
    env = {k: v for k, v in os.environ.items() if k != "NATPY_COMPILE_CACHE"} | {"CCACHE_DISABLE": "1"}
    command(build, env)                                      # builds the precompiled header too
    started = time.perf_counter()
    command(build, env)
    compile_seconds = time.perf_counter() - started

    result, spent = best_run([str(binary)], repeat)
    shim = os.environ | {"PYTHONPATH": f"{ROOT / 'runtime' / 'python'}{os.pathsep}{PROGRAMS}",
                         "PYTHONDONTWRITEBYTECODE": "1"}
    expected, cpython = best_run([sys.executable, "-c", f"import {name}; {name}.__main__()"], repeat, shim)
    if result != expected:
        sys.exit(f"{name}: natpy printed {result!r}, CPython {expected!r}")
    python_lines = sum(1 for line in source.read_text().splitlines() if line.strip() and not line.startswith("#"))
    return {"natpy": spent, "cpython": cpython, "compile": compile_seconds,
            **cpp_facts(out_dir, name, python_lines)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--natpy", type=Path, help="default: the only one in build/scons/*/bin/natpy")
    parser.add_argument("--no-gc", action="store_true")
    parser.add_argument("-k", action="append", help="only the programs whose name contains this; can be repeated")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--json", type=Path, help="write the measurements here")
    parser.add_argument("--baseline", type=Path, help="measurements of an earlier --json to compare with")
    args = parser.parse_args()

    found = [args.natpy] if args.natpy else [Path(p) for p in glob.glob(str(ROOT / "build/scons/*/bin/natpy*"))
                                             if Path(p).suffix in ("", ".exe")]
    if len(found) != 1:
        sys.exit(f"pass --natpy: found {[str(p) for p in found]}")
    natpy = found[0].resolve()
    flags = ["-O", "3", *(["--no-gc"] if args.no_gc else [])]
    bundles = build_stdlib(natpy, flags, Path.home() / ".cache" / "natpy" / "bench")
    baseline = json.loads(args.baseline.read_text()) if args.baseline else {}

    failed = False
    rows: dict[str, dict[str, float]] = {}
    print(f"{'program':<13}{'CPython':>9}{'NatPy':>9}{'speedup':>9}{'before':>9} |{'compile':>8}{'C++/py':>8}"
          f"{'lambdas':>9}{'casts':>7}{'longest':>9}")
    with tempfile.TemporaryDirectory() as tmp:
        for source in sorted(PROGRAMS.glob("*.py")):
            name = source.stem
            if args.k and not any(k in name for k in args.k):
                continue
            try:
                row = rows[name] = measure(name, natpy, flags, bundles, Path(tmp), args.repeat)
            except SystemExit as error:
                failed = True
                print(f"{name:<13}{error}")
                continue
            before = f"{baseline[name]['natpy']:8.4f}s" if name in baseline else ""
            print(f"{name:<13}{row['cpython']:8.4f}s{row['natpy']:8.4f}s{row['cpython'] / row['natpy']:8.1f}x{before:>9} |"
                  f"{row['compile']:7.2f}s{row['lines_ratio']:8.1f}{row['lambdas']:9.0f}{row['casts']:7.0f}"
                  f"{row['longest_line']:9.0f}", flush=True)
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1))
    sys.exit(failed)


if __name__ == "__main__":
    main()
