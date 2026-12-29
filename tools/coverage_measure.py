#!/usr/bin/env python3
"""From the profiles of a coverage=1 build to what one platform saw of every line and condition (testing.md section 11.4).

The result, a JSON file, names only sources of the repository:

    {"platform": "macos-arm64", "files": {"src/a.cpp": {"lines": {"12": "1"}, "conditions": {"12:9": ["t", "x > 0"]}}}}

A state is one character. Lines: `1` executed, `0` not. Conditions: `b` seen both ways, `t` only true, `f` only false, `0`
never evaluated, `g` never evaluated and found in the text, because no program instantiates the code. `-` is code this
platform does not compile, listed so that code no platform compiles can be named.
"""
from __future__ import annotations

import functools
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coverage_source import CppSource, is_own_condition, python_code_lines, python_lines  # noqa: E402

Spans = dict[tuple[int, int], list]          # (line, column) of a condition -> [end line, end column, true, false]
IGNORED = "(/usr/|\\.sdk/|/c\\+\\+/|/googletest/|/cpython|/tomlplusplus/|/miniz/|[/\\\\]emit-)"


def platform_name() -> str:
    machine = platform.machine().lower()
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform) + "-" + {
        "aarch64": "arm64", "amd64": "x64", "x86_64": "x64"}.get(machine, machine)


# --- Clang's export ---------------------------------------------------------------
def line_counts(segments: list[list], source: list[str]) -> dict[int, int]:
    """Executions of every line that has code, over the segments of llvm-cov's JSON export, `[line, column, count, has
    count, is region entry, is gap]`: llvm-cov's own rule (LineCoverageStats), with two corrections for an `if constexpr`
    that some instantiations discard. A line that starts skipped has the counts of its own regions, if it has any, since
    another instantiation compiles it. A gap is the blank before a statement, so a line that starts in one counts as the
    code its text starts with, if a segment opens there: one that opens later, after a `}`, is the code that follows."""
    by_line: dict[int, list[list]] = {}
    for segment in segments:
        by_line.setdefault(segment[0], []).append(segment)
    counts: dict[int, int] = {}
    wrapped = None           # the segment the line starts in
    for line in range(segments[0][0], segments[-1][0] + 1) if segments else ():
        here = by_line.get(line, [])
        entries = [s for s in here if s[3] and s[4] and not s[5]]
        start = wrapped
        if here and not here[0][3] and here[0][4]:
            start = None
        elif here and wrapped is not None and wrapped[5] and here[0][3] and not here[0][5]:
            text = source[line - 1] if line <= len(source) else ""
            if not text[:here[0][1] - 1].strip():
                start = here[0]
        if entries or (start is not None and start[3]):
            counts[line] = max([start[2] if start is not None and start[3] else 0, *(s[2] for s in entries)])
        if here:
            wrapped = here[-1]
    return counts


def add_conditions(spans: Spans, branches: Iterable[list]) -> None:
    """Adds an export's branches. A template's condition is listed once per instantiation, and a decision may be listed
    beside its first leaf, which starts at the same place: the shorter one is the leaf."""
    for line, column, end_line, end_column, true, false, *_ in branches:
        known = spans.get((line, column))
        if known is None or (end_line, end_column) < (known[0], known[1]):
            spans[(line, column)] = [end_line, end_column, true, false]
        elif (end_line, end_column) == (known[0], known[1]):
            known[2] += true
            known[3] += false


@functools.cache
def _source_lines(path: str) -> list[str]:
    return Path(path).read_text(encoding="utf-8", errors="replace").splitlines()


@functools.cache
def _resolved(path: str) -> str:
    return Path(path).resolve().as_posix()


class Counts:
    """The executions of the lines and conditions of each file, added up over programs."""

    def __init__(self) -> None:
        self.lines: dict[str, dict[int, int]] = {}
        self.conditions: dict[str, Spans] = {}
        self._lock = threading.Lock()

    def add(self, export: dict) -> None:
        with self._lock:
            for entry in export["data"][0]["files"]:
                name = _resolved(entry["filename"])
                lines = self.lines.setdefault(name, {})
                for line, count in line_counts(entry["segments"], _source_lines(name)).items():
                    lines[line] = lines.get(line, 0) + count
                add_conditions(self.conditions.setdefault(name, {}), entry["branches"])

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({
            "lines": {name: list(lines.items()) for name, lines in self.lines.items()},
            "conditions": {name: [[*start, *rest] for start, rest in spans.items()]
                           for name, spans in self.conditions.items()}}), encoding="utf-8")

    def load(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        for name, rows in data["lines"].items():
            lines = self.lines.setdefault(name, {})
            for line, count in rows:
                lines[line] = lines.get(line, 0) + count
        for name, rows in data["conditions"].items():
            add_conditions(self.conditions.setdefault(name, {}), rows)


def llvm_tool(name: str, compiler: str = "clang++") -> str:
    """The tool of the Clang that built the program: another version may not read its profiles."""
    suffix = ".exe" if sys.platform == "win32" else ""
    if sys.platform == "darwin":
        return subprocess.run(["xcrun", "-f", name], capture_output=True, text=True, check=True).stdout.strip()
    found_compiler = shutil.which(compiler)
    beside = Path(found_compiler).resolve().parent / (name + suffix) if found_compiler else None
    found = str(beside) if beside is not None and beside.is_file() else shutil.which(name)
    if not found:
        raise SystemExit(f"error: {name} not found beside {compiler} or on PATH")
    return found


def export_program(program: Path, profiles: list[Path], compiler: str = "clang++") -> dict:
    """llvm-cov's JSON for one program and the raw profiles its runs left."""
    with tempfile.TemporaryDirectory() as scratch:
        inputs, merged = Path(scratch) / "inputs.txt", Path(scratch) / "merged.profdata"
        inputs.write_text("\n".join(p.as_posix() for p in profiles) + "\n", encoding="utf-8")
        merge = subprocess.run([llvm_tool("llvm-profdata", compiler), "merge", "-sparse", "-f", str(inputs), "-o",
                                str(merged)], capture_output=True)
        if merge.returncode != 0:
            raise RuntimeError(f"llvm-profdata merge for {program}: {merge.stderr.decode('utf-8', 'replace')}")
        proc = subprocess.run(
            [llvm_tool("llvm-cov", compiler), "export", str(program), f"-instr-profile={merged}", "-skip-functions",
             "-skip-expansions", f"-ignore-filename-regex={IGNORED}"], capture_output=True)
    # On success it warns about header functions that one unit keeps and another drops; they count as uncovered.
    if proc.returncode != 0:
        raise RuntimeError(f"llvm-cov export {program}: {proc.stderr.decode('utf-8', 'replace')}")
    return json.loads(proc.stdout)


# --- from counts to states ------------------------------------------------------------
def _sides(true: int, false: int) -> str:
    return "b" if true and false else "t" if true else "f" if false else "0"


def _span_text(lines: list[str], line: int, column: int, end_line: int, end_column: int) -> str:
    spanned = [t.encode("utf-8") for t in lines[line - 1:end_line]]          # columns count bytes
    if not spanned:
        return ""
    spanned[-1] = spanned[-1][:end_column - 1]
    spanned[0] = spanned[0][column - 1:]
    return " ".join(b" ".join(spanned).decode("utf-8", "replace").split())


def cpp_states(text: str, lines: dict[int, int], spans: Spans) -> tuple[dict[int, str], dict[tuple[int, int], list]]:
    """The states of one C++ file, including the code Clang has no counters for."""
    source = CppSource(text)
    rows = text.split("\n")
    states = {n: "1" if count else "0" for n, count in lines.items() if n in source.code_lines}
    conditions = {start: [_sides(span[2], span[3]), _span_text(rows, *start, span[0], span[1])]
                  for start, span in spans.items()}
    conditions = {start: value for start, value in conditions.items() if value[1] not in ("true", "false")}
    measured = sorted(states)
    dead_arms = [arm for arm in source.arms if not any(arm.first <= n <= arm.last for n in measured)]
    for first, last in source.bodies:
        for n in range(first, last + 1):
            if n in source.code_lines and n not in lines:
                states[n] = "-" if any(arm.first <= n <= arm.last for arm in dead_arms) else "0"
        for line, column, end_line, end_column in source.conditions(first, last):
            if line not in lines and (line, column) not in conditions:
                conditions[(line, column)] = ["-" if states.get(line) == "-" else "g",
                                              _span_text(rows, line, column, end_line, end_column)]
    return states, conditions


def python_states(generated: str, source: str, states: dict[int, str], conditions: dict[tuple[int, int], list],
                  name: str) -> tuple[dict[int, str], dict[tuple[int, int], list]]:
    """The states of the `.py` that a generated file came from. A condition's place is (line, its order within the
    statement), which is the same in every overload and copy natpy wrote of the statement."""
    origin = python_lines(generated)
    wanted = python_code_lines(source)
    text = generated.split("\n")
    result: dict[int, str] = {}
    for n, state in states.items():
        here = origin[n - 1]
        if here is None or here[0] != name or here[1] not in wanted or re.fullmatch(r"[\s{}]*(?:else)?[\s{}]*", text[n - 1]):
            continue
        result[here[1]] = max(result.get(here[1], "-"), state)
    found: dict[tuple[int, int], list] = {}
    previous, order, last_line = None, 0, 0
    for (n, _), (state, shown) in sorted(conditions.items()):
        here = origin[n - 1]
        if here is None or here[0] != name or here[1] not in wanted or is_own_condition(shown):
            continue
        apart = any(origin[i - 1] != here for i in range(last_line, n)) if last_line else True
        order = 0 if apart or here != previous else order + 1
        previous, last_line = here, n
        known = found.setdefault((here[1], order), [state, shown])
        known[0] = join_sides(known[0], state)
    return result, found


def join_sides(a: str, b: str) -> str:
    """Two observations of one condition as one."""
    if a == b:
        return a
    both = {a, b}
    if "b" in both or both == {"t", "f"}:
        return "b"
    return next(state for state in "tf0g-" if state in both)


# --- a whole build ---------------------------------------------------------------------
def _generated_name(path: str) -> str | None:
    """`statistics/__init__.h` for the copies of that file in a bundle and in the build that wrote it."""
    match = re.search(r"/stdlib/coverage/.*?/(?:include|out)/(.+)$", path)
    return match.group(1) if match else None


def measure_natpy(build: Path, repo: Path, compiler: str) -> dict:
    """What a finished coverage=1 build of NatPy saw."""
    suffix = ".exe" if sys.platform == "win32" else ""
    natpy = build / "bin" / f"natpy{suffix}"
    runs = build / "profile" / "runs"
    programs = build / "profile" / "programs.json"
    if not natpy.is_file() or not (runs / "harness").is_dir() or not programs.is_file():
        raise SystemExit(f"error: {build} holds no coverage run; run `scons coverage mode=testing coverage=1`")
    digest = hashlib.sha256(natpy.read_bytes()).hexdigest()
    of_natpy: list[Path] = []
    counts = Counts()
    for run in sorted(runs.iterdir()):
        stamp = run / "complete"
        if not stamp.is_file():
            raise SystemExit(f"error: the run `{run.name}` failed or was interrupted, so its coverage is not whole")
        if stamp.read_text(encoding="utf-8") not in ("", digest):
            raise SystemExit(f"error: the run `{run.name}` is of another build of natpy; run it again")
        profiles = sorted(run.glob("*.profraw"))
        own = build / "bin" / f"{run.name}{suffix}"
        if run.name.startswith("natpy_") and own.is_file():     # a test of the runtime: a program of its own
            counts.add(export_program(own, profiles, compiler))
        else:
            of_natpy += profiles
    counts.add(export_program(natpy, of_natpy, compiler))
    counts.load(programs)
    return natpy_states(counts, build, repo)


def natpy_states(counts: Counts, build: Path, repo: Path) -> dict:
    """The states of natpy's, the runtime's and the stdlib's sources, from the counts of the programs that ran."""
    generated: dict[str, tuple[dict[int, int], Spans]] = {}
    own_files: dict[str, tuple[dict[int, int], Spans]] = {}
    root = repo.resolve().as_posix().rstrip("/") + "/"
    for path, lines in counts.lines.items():
        name = _generated_name(path)
        into = generated if name else own_files
        if name is None:
            if not path.lower().startswith(root.lower()):
                continue
            name = path[len(root):]
        kept_lines, kept_spans = into.setdefault(name, ({}, {}))
        for line, count in lines.items():
            kept_lines[line] = kept_lines.get(line, 0) + count
        add_conditions(kept_spans, [[*start, *rest] for start, rest in counts.conditions[path].items()])

    files: dict[str, tuple[dict[int, str], dict[tuple[int, int], list]]] = {}
    for name in sorted(own_files.keys() | {p.relative_to(repo).as_posix()
                                           for p in (repo / "runtime" / "include" / "natpy_rt").rglob("*.h")}):
        if name.startswith(("src/", "runtime/include/natpy_rt/")):
            files[name] = cpp_states((repo / name).read_text(encoding="utf-8"), *own_files.get(name, ({}, {})))

    out = build / "stdlib" / "coverage" / "gc" / "out"
    stdlib = repo / "runtime" / "python" / "natpy_stdlib"
    for path in sorted([*out.rglob("*.h"), *out.rglob("*.cpp")]):
        name = path.relative_to(out).as_posix()
        module = re.sub(r"(?:/__init__)?\.(?:h|cpp)$", ".py", name)
        if not (stdlib / module).is_file():
            continue
        text = path.read_text(encoding="utf-8")
        lines, conditions = python_states(text, (stdlib / module).read_text(encoding="utf-8"),
                                          *cpp_states(text, *generated.get(name, ({}, {}))), module)
        known_lines, known_conditions = files.setdefault(f"runtime/python/natpy_stdlib/{module}", ({}, {}))
        for line, state in lines.items():
            known_lines[line] = max(known_lines.get(line, "-"), state)
        for place, (state, shown) in conditions.items():
            known = known_conditions.setdefault(place, [state, shown])
            known[0] = join_sides(known[0], state)
    return as_measurement(files)


def as_measurement(files: dict[str, tuple[dict[int, str], dict[tuple[int, int], list]]]) -> dict:
    return {"platform": platform_name(), "files": {
        name: {"lines": {str(n): state for n, state in sorted(lines.items())},
               "conditions": {f"{line}:{at}": value for (line, at), value in sorted(conditions.items())}}
        for name, (lines, conditions) in sorted(files.items()) if lines}}


def join_parts(measurements: list[dict]) -> dict:
    """What one platform saw, from what each part of its battery saw. A state only says that something was seen, so the
    parts together saw what any of them did. A condition read from the text of code that no program of a part compiled
    (`g`) is none where another part has counters for the line and no branch there: Clang decided it."""
    files: dict[str, tuple[dict[int, str], dict[tuple[int, int], list]]] = {}
    for measurement in measurements:
        for name, seen in measurement["files"].items():
            lines, conditions = files.setdefault(name, ({}, {}))
            for n, state in seen["lines"].items():
                lines[int(n)] = max(lines.get(int(n), "-"), state)
            for place, (state, shown) in seen["conditions"].items():
                line, at = place.split(":")
                known = conditions.setdefault((int(line), int(at)), [state, shown])
                known[0] = join_sides(known[0], state)
    for name, (_, conditions) in files.items():
        seen_by = [m["files"][name] for m in measurements if name in m["files"]]
        for line, at in [place for place, (state, _) in conditions.items() if state == "g"]:
            if any(seen["lines"].get(str(line), "-") != "-" and f"{line}:{at}" not in seen["conditions"] for seen in seen_by):
                del conditions[(line, at)]
    return {**as_measurement(files), "platform": measurements[0]["platform"]}


def measure_programs(programs: list[tuple[Path, list[Path]]], repo: Path, prefixes: tuple[str, ...],
                     compiler: str = "clang++") -> dict:
    """What test programs saw of a C++ library that is all in headers: every file under `prefixes`, included or not."""
    counts = Counts()
    for program, profiles in programs:
        counts.add(export_program(program, profiles, compiler))
    files = {}
    for path in sorted(p for prefix in prefixes for p in (repo / prefix).rglob("*.h")):
        name = path.resolve().as_posix()
        files[path.relative_to(repo).as_posix()] = cpp_states(
            path.read_text(encoding="utf-8"), counts.lines.get(name, {}), counts.conditions.get(name, {}))
    return as_measurement(files)
