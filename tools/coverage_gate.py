#!/usr/bin/env python3
"""Which lines and conditions of natpy's own sources no test covers, and whether a change leaves more of them.

    scons coverage mode=testing coverage=1            runs the whole battery, then `check`
    scons coverage_baseline mode=testing coverage=1   runs the whole battery, then `update`

    python tools/coverage_gate.py check --build build/scons/<key>-coverage     compares the profiles of the last battery
    python tools/coverage_gate.py update --build build/scons/<key>-coverage    records them in tests/coverage/
    python tools/coverage_gate.py self-test

A condition is a leaf of a boolean expression (`a` and `b` in `a && b`); it is covered once it was both true and false.
See docs/04-compiler-internals/testing.md section 11.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINE_DIR = REPO_ROOT / "tests" / "coverage"
BASELINE_FILE = "baseline.txt"
KEYS_FILE = "uncovered.txt"
REPORT_FILE = "report.txt"
METRICS = ("lines", "conditions")
MAX_NAMED_ITEMS = 40     # per file and metric, in the log and the job summary
UPDATE_COMMAND = "scons coverage_baseline mode=testing coverage=1"
CHECK_COMMAND = "scons coverage mode=testing coverage=1"


# --- the model --------------------------------------------------------------
@dataclass(frozen=True)
class Item:
    """One uncovered line or condition. `key` names it by its text and not by its line number, so it survives edits
    elsewhere in the file and a move to another file."""
    key: str
    line: int
    text: str
    missing: str = ""


@dataclass
class FileCoverage:
    """Uncovered items per metric. A baseline has the counts and the keys only, a measurement also the items."""
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(METRICS, 0))
    totals: dict[str, int] = field(default_factory=lambda: dict.fromkeys(METRICS, 0))
    keys: dict[str, list[str]] = field(default_factory=lambda: {metric: [] for metric in METRICS})
    items: dict[str, list[Item]] = field(default_factory=lambda: {metric: [] for metric in METRICS})


@dataclass
class Change:
    file: str
    metric: str
    before: int
    now: int
    moved: int               # uncovered items that another file lost: moved code is not new
    new: list[Item]

    @property
    def rise(self) -> int:
        return self.now - self.before - self.moved


def compare(baseline: dict[str, FileCoverage], measured: dict[str, FileCoverage]) -> list[Change]:
    """Every file and metric whose count changed. The counts decide; the keys only find moved code and name what is
    new, so a baseline whose keys are older than its counts still judges correctly."""
    changes = []
    nothing = FileCoverage()
    for metric in METRICS:
        gone: Counter[str] = Counter()
        for name, before in baseline.items():
            gone += Counter(before.keys[metric]) - Counter(measured.get(name, nothing).keys[metric])
        for name in sorted(baseline.keys() | measured.keys()):
            before, now = baseline.get(name, nothing), measured.get(name, nothing)
            if before.counts[metric] == now.counts[metric]:
                continue
            known = Counter(before.keys[metric])
            new, moved = [], 0
            for item in now.items[metric]:
                if known[item.key] > 0:
                    known[item.key] -= 1
                elif gone[item.key] > 0:
                    gone[item.key] -= 1
                    moved += 1
                else:
                    new.append(item)
            changes.append(Change(name, metric, before.counts[metric], now.counts[metric], moved, new))
    return changes


# --- from llvm-cov's export to the model ---------------------------------------
def line_counts(segments: list[list]) -> dict[int, int]:
    """Executions of every line that has code: llvm-cov's own rule (LineCoverageStats), over the segments of its JSON
    export, `[line, column, count, has count, is region entry, is gap]`."""
    by_line: dict[int, list[list]] = {}
    for segment in segments:
        by_line.setdefault(segment[0], []).append(segment)
    counts: dict[int, int] = {}
    wrapped = None           # the segment the line starts in
    for line in range(segments[0][0], segments[-1][0] + 1) if segments else ():
        here = by_line.get(line, [])
        entries = [s for s in here if s[3] and s[4] and not s[5]]
        skipped = bool(here) and not here[0][3] and here[0][4]
        if not skipped and (entries or (wrapped is not None and wrapped[3])):
            counts[line] = max([wrapped[2] if wrapped is not None and wrapped[3] else 0, *(s[2] for s in entries)])
        if here:
            wrapped = here[-1]
    return counts


def _key(*texts: str) -> str:
    return hashlib.sha256("\0".join(" ".join(text.split()) for text in texts).encode("utf-8")).hexdigest()[:6]


def file_coverage(source: str, segments: list[list], branches: list[list]) -> FileCoverage:
    text = source.split("\n")
    result = FileCoverage()

    lines = line_counts(segments)
    result.totals["lines"] = len(lines)
    for line, count in lines.items():
        if count == 0:
            previous = next((text[i] for i in range(line - 2, -1, -1) if text[i].strip()), "")
            result.items["lines"].append(Item(_key(previous, text[line - 1]), line, text[line - 1].strip()))

    # A template's condition is listed once per instantiation; it is one condition of the source.
    conditions: dict[tuple[int, int, int, int], list[int]] = {}
    for first_line, first_column, last_line, last_column, true, false, *_ in branches:
        seen = conditions.setdefault((first_line, first_column, last_line, last_column), [0, 0])
        seen[0] += true
        seen[1] += false
    result.totals["conditions"] = len(conditions)
    for (first_line, first_column, last_line, last_column), (true, false) in sorted(conditions.items()):
        if true and false:
            continue
        # Columns count bytes.
        spanned = [t.encode("utf-8") for t in text[first_line - 1:last_line]]
        spanned[-1] = spanned[-1][:last_column - 1]
        spanned[0] = spanned[0][first_column - 1:]
        condition = " ".join(b" ".join(spanned).decode("utf-8", "replace").split())
        missing = "never evaluated" if not true and not false else "never true" if not true else "never false"
        result.items["conditions"].append(Item(_key(condition, text[first_line - 1]), first_line, condition, missing))

    for metric in METRICS:
        result.counts[metric] = len(result.items[metric])
        result.keys[metric] = [item.key for item in result.items[metric]]
    return result


def _llvm_tool(name: str) -> str:
    """The tool of the Clang that built natpy: another version may not read its profiles."""
    if sys.platform == "darwin":
        return subprocess.run(["xcrun", "-f", name], capture_output=True, text=True, check=True).stdout.strip()
    compiler = shutil.which("clang++")
    beside = Path(compiler).resolve().parent / name if compiler else None
    found = str(beside) if beside is not None and beside.is_file() else shutil.which(name)
    if not found:
        raise SystemExit(f"error: {name} not found beside clang++ or on PATH")
    return found


def _is_measured(name: str) -> bool:
    return name.startswith("src/") and not name.startswith("src/frontend/cpython_glue/")


def measure(build: Path) -> dict[str, FileCoverage]:
    natpy = build / "bin" / "natpy"
    runs = build / "profile" / "runs"
    if not natpy.is_file() or not (runs / "harness").is_dir():
        raise SystemExit(f"error: {build} holds no coverage run; run `{CHECK_COMMAND}`")
    digest = hashlib.sha256(natpy.read_bytes()).hexdigest()
    profiles = []
    for run in sorted(runs.iterdir()):
        stamp = run / "complete"
        if not stamp.is_file():
            raise SystemExit(f"error: the run `{run.name}` failed or was interrupted, so its coverage is not whole")
        if stamp.read_text(encoding="utf-8") not in ("", digest):
            raise SystemExit(f"error: the run `{run.name}` is of another build of natpy; run `{CHECK_COMMAND}`")
        profiles += [str(path) for path in sorted(run.glob("*.profraw"))]

    with tempfile.TemporaryDirectory() as scratch:
        inputs, merged = Path(scratch) / "inputs.txt", Path(scratch) / "natpy.profdata"
        inputs.write_text("\n".join(profiles) + "\n", encoding="utf-8")
        subprocess.run([_llvm_tool("llvm-profdata"), "merge", "-sparse", "-f", str(inputs), "-o", str(merged)],
                       check=True)
        proc = subprocess.run(
            [_llvm_tool("llvm-cov"), "export", str(natpy), f"-instr-profile={merged}", "-skip-functions",
             "-skip-expansions", "-ignore-filename-regex=(/third_party/|/cpython|/usr/|\\.sdk/|/c\\+\\+/)"],
            capture_output=True)
    # On success it warns about header functions that one unit keeps and another drops; they count as uncovered.
    if proc.returncode != 0:
        raise SystemExit(f"error: llvm-cov export failed: {proc.stderr.decode('utf-8', 'replace')}")
    result = {}
    for entry in json.loads(proc.stdout)["data"][0]["files"]:
        path = Path(entry["filename"])
        name = path.relative_to(REPO_ROOT).as_posix() if path.is_relative_to(REPO_ROOT) else ""
        if _is_measured(name):
            result[name] = file_coverage(path.read_text(encoding="utf-8"), entry["segments"], entry["branches"])
    if not result:
        raise SystemExit("error: the coverage export names no file of src/")
    return result


# --- the baseline ------------------------------------------------------------
def platform_of(build: Path) -> str:
    return f"{build.resolve().name} {platform.machine().lower()}"


def write_baseline(directory: Path, where: str, measured: dict[str, FileCoverage]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    rows = [f"{c.counts['lines']:6} {c.counts['conditions']:10}  {name}" for name, c in sorted(measured.items())]
    (directory / BASELINE_FILE).write_text("\n".join([
        "# Uncovered lines and conditions of each source of natpy (docs/04-compiler-internals/testing.md section 11).",
        f"# Written by `{UPDATE_COMMAND}`.",
        f"# platform: {where}",
        "# lines conditions  file",
        *rows]) + "\n", encoding="utf-8")
    text = [f"# One hash per item {BASELINE_FILE} counts, to name what is new. Written with it."]
    for name, coverage in sorted(measured.items()):
        text.append(name)
        for metric in METRICS:
            keys = coverage.keys[metric]
            text += [f"  {metric[0]} {' '.join(keys[i:i + 16])}" for i in range(0, len(keys), 16)]
    (directory / KEYS_FILE).write_text("\n".join(text) + "\n", encoding="utf-8")


def read_baseline(directory: Path) -> tuple[str, dict[str, FileCoverage]]:
    where, result = "", {}
    for row in (directory / BASELINE_FILE).read_text(encoding="utf-8").splitlines():
        if row.startswith("# platform: "):
            where = row.removeprefix("# platform: ")
        elif row.strip() and not row.startswith("#"):
            lines, conditions, name = row.split(maxsplit=2)
            result[name] = FileCoverage(counts={"lines": int(lines), "conditions": int(conditions)})
    current = FileCoverage()
    keys = directory / KEYS_FILE
    for row in keys.read_text(encoding="utf-8").splitlines() if keys.is_file() else ():
        if row.startswith("  "):
            letter, *hashes = row.split()
            current.keys["lines" if letter == "l" else "conditions"] += hashes
        elif not row.startswith("#"):
            current = result.get(row, FileCoverage())
    return where, result


# --- reporting ----------------------------------------------------------------
def describe(items: Iterable[Item]) -> list[str]:
    """One row per condition, and one per run of consecutive lines."""
    rows: list[str] = []
    start = last = None
    for item in items:
        if item.missing:
            rows.append(f"{item.line}: `{item.text}` {item.missing}")
            continue
        if last is not None and item.line == last + 1:
            rows[-1] = f"{start}-{item.line}: {first_text} ..."
        else:
            start, first_text = item.line, item.text
            rows.append(f"{item.line}: {item.text}")
        last = item.line
    return rows


def _percent(measured: Iterable[FileCoverage], metric: str) -> str:
    coverages = list(measured)
    total = sum(c.totals[metric] for c in coverages)
    return f"{100 * (total - sum(c.counts[metric] for c in coverages)) / total:.1f} %" if total else "-"


def full_report(measured: dict[str, FileCoverage]) -> str:
    out = []
    for name, coverage in sorted(measured.items()):
        for metric in METRICS:
            if coverage.items[metric]:
                out.append(f"{name}: {coverage.counts[metric]} of {coverage.totals[metric]} {metric} uncovered")
                out += [f"  {row}" for row in describe(coverage.items[metric])]
    return "\n".join(out) + "\n"


def _named(change: Change) -> list[str]:
    rows = describe(change.new)
    more = len(rows) - MAX_NAMED_ITEMS
    return rows[:MAX_NAMED_ITEMS] + ([f"... and {more} more, in {REPORT_FILE}"] if more > 0 else [])


def verdict(changes: list[Change]) -> tuple[list[Change], list[Change]]:
    return [c for c in changes if c.rise > 0], [c for c in changes if c.rise < 0]


def _table(names: Iterable[str], baseline: dict[str, FileCoverage], measured: dict[str, FileCoverage]) -> list[str]:
    rows = ["| File | Lines covered | Uncovered lines | Conditions seen both ways | Not seen both ways |",
            "|---|--:|--:|--:|--:|"]
    nothing = FileCoverage()

    def count(before: FileCoverage, now: FileCoverage, metric: str) -> str:
        old, new = before.counts[metric], now.counts[metric]
        return f"{new}" if old == new else f"{old} → **{new}**"

    for name in names:
        before, now = baseline.get(name, nothing), measured.get(name, nothing)
        rows.append(f"| `{name}` | {_percent([now], 'lines')} | {count(before, now, 'lines')} "
                    f"| {_percent([now], 'conditions')} | {count(before, now, 'conditions')} |")
    return rows


def markdown(baseline: dict[str, FileCoverage], measured: dict[str, FileCoverage], changes: list[Change]) -> str:
    rises, falls = verdict(changes)
    out = ["## Coverage of natpy's own sources", "",
           f"Lines {_percent(measured.values(), 'lines')}, conditions seen both ways "
           f"{_percent(measured.values(), 'conditions')}.", ""]
    if rises:
        out += ["**This change leaves more code untested than the baseline.** Add a test that reaches what is listed, "
                "or, if the rise is deliberate, commit the `coverage-baseline` artifact of this run to "
                f"`tests/coverage/`. To reproduce: `{CHECK_COMMAND}`", ""]
        for change in rises:
            moved = f", {change.moved} of them moved from another file" if change.moved else ""
            out += [f"`{change.file}`: uncovered {change.metric} {change.before} → {change.now}{moved}. "
                    "Not in the baseline:", "", "```text", *(row.replace("```", "'''") for row in _named(change)),
                    "```", ""]
    elif falls:
        out += ["Fewer untested lines or conditions than the baseline: commit the `coverage-baseline` artifact of this "
                "run to `tests/coverage/` to keep it that way (optional).", ""]
    else:
        out += ["No more untested code than the baseline.", ""]
    touched = sorted({change.file for change in changes})
    if touched:
        out += [*_table(touched, baseline, measured), ""]
    out += ["<details><summary>Every file</summary>", "", *_table(sorted(measured), baseline, measured), "",
            "</details>"]
    return "\n".join(out) + "\n"


def check(build: Path, baseline_dir: Path) -> int:
    where = platform_of(build)
    recorded_where, baseline = read_baseline(baseline_dir) if (baseline_dir / BASELINE_FILE).is_file() else ("", {})
    measured = measure(build)
    # Written before any verdict: a run that fails leaves the files that would make it pass.
    out = build / "coverage"
    write_baseline(out, where, measured)
    (out / REPORT_FILE).write_text(full_report(measured), encoding="utf-8")
    if recorded_where != where:
        print(f"error: the baseline in {baseline_dir} is of `{recorded_where or 'no platform'}` and this run of "
              f"`{where}`; numbers of two platforms do not compare")
        return 2

    changes = compare(baseline, measured)
    rises, falls = verdict(changes)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write(markdown(baseline, measured, changes))
    print(f"coverage of natpy's own sources: lines {_percent(measured.values(), 'lines')}, conditions seen both ways "
          f"{_percent(measured.values(), 'conditions')} ({out / REPORT_FILE} lists the rest)")
    for change in changes:
        moved = f" ({change.moved} moved from another file)" if change.moved else ""
        print(f"  {'WORSE ' if change.rise > 0 else 'better' if change.rise < 0 else 'moved '} {change.file}: "
              f"uncovered {change.metric} {change.before} -> {change.now}{moved}")
        if change.rise > 0:
            print("\n".join(f"           {row}" for row in _named(change)))
    if rises:
        print("FAIL: more untested code than tests/coverage/baseline.txt allows.\n"
              f"  Reproduce:                         {CHECK_COMMAND}\n"
              f"  Accept a deliberate rise:          {UPDATE_COMMAND}\n"
              "  (or commit the `coverage-baseline` artifact of the CI run to tests/coverage/)")
        return 1
    if falls:
        print(f"PASS: less untested code than the baseline. Tighten it with: {UPDATE_COMMAND}")
    else:
        print("PASS: no more untested code than the baseline")
    return 0


# --- self-test ------------------------------------------------------------------
def self_test() -> None:
    def expect(condition: bool, what: str) -> None:
        if not condition:
            raise SystemExit(f"FAIL: {what}")

    # void f(bool a, bool b) called with (true, true) and (true, false); g never called.
    source = "\n".join([
        "void f(bool a, bool b) {",      # 1
        "    if (a && b) {",             # 2
        "        one();",                # 3
        "    }",                         # 4
        "    if (!a) {",                 # 5
        "        two();",                # 6
        "    }",                         # 7
        "}",                             # 8
        "",                              # 9
        "void g() { three(); }",         # 10
    ])
    segments = [[1, 25, 2, True, True, False], [2, 17, 1, True, True, False], [4, 6, 2, True, False, False],
                [5, 13, 0, True, True, False], [7, 6, 2, True, False, False], [8, 2, 0, False, False, False],
                [10, 10, 0, True, True, False], [10, 22, 0, False, False, False]]
    branches = [[2, 9, 2, 10, 2, 0, 0, 0, 4], [2, 14, 2, 15, 1, 1, 0, 0, 4], [5, 9, 5, 11, 0, 2, 0, 0, 4]]
    base = file_coverage(source, segments, branches)
    expect(line_counts(segments) == {1: 2, 2: 2, 3: 1, 4: 1, 5: 2, 6: 0, 7: 0, 8: 2, 10: 0}, "line counts")
    expect([i.line for i in base.items["lines"]] == [6, 7, 10], "uncovered lines")
    expect([(i.text, i.missing) for i in base.items["conditions"]] == [("a", "never false"), ("!a", "never true")],
           "one-sided conditions")
    expect(base.totals == {"lines": 9, "conditions": 3}, "totals")
    expect(file_coverage(source, segments, [*branches, [2, 9, 2, 10, 0, 1, 0, 0, 4]]).counts["conditions"] == 1,
           "the instantiations of a template add up to one condition")
    wide = file_coverage("  f(\"é\", a ||\n    b);", [], [[1, 11, 2, 6, 0, 0]])
    expect(wide.items["conditions"][0] == Item(_key("a || b", "  f(\"é\", a ||"), 1, "a || b", "never evaluated"),
           f"byte columns and a condition over two lines: {wide.items['conditions']}")

    def coverage(**uncovered: list[str]) -> FileCoverage:
        made = FileCoverage()
        for metric, texts in uncovered.items():
            made.items[metric] = [Item(_key(t), n, t, "never true" if metric == "conditions" else "")
                                  for n, t in enumerate(texts, 1)]
            made.keys[metric] = [i.key for i in made.items[metric]]
            made.counts[metric] = len(texts)
        return made

    def rises(before: dict, now: dict) -> list[tuple[str, str, int, list[str]]]:
        return [(c.file, c.metric, c.rise, [i.text for i in c.new]) for c in verdict(compare(before, now))[0]]

    a = {"src/a.cpp": coverage(lines=["x", "y"], conditions=["p", "q", "q"])}
    expect(compare(a, a) == [], "an unchanged tree has no change")
    expect(rises(a, {"src/a.cpp": coverage(lines=["x", "y"], conditions=["p", "n", "q", "q"])})
           == [("src/a.cpp", "conditions", 1, ["n"])], "a new untested condition is a rise and is named")
    expect(rises(a, {"src/a.cpp": coverage(lines=["x", "y"], conditions=["p", "q", "q", "q"])})
           == [("src/a.cpp", "conditions", 1, ["q"])], "one more of the same text is a rise")
    expect(rises(a, {}) == [], "a deleted file is no rise")
    expect(rises(a, {"src/b.cpp": a["src/a.cpp"]}) == [], "a renamed file is no rise")
    expect(rises(a, {"src/a.cpp": coverage(lines=["x"], conditions=["p"]),
                     "src/b.cpp": coverage(lines=["y"], conditions=["q", "q", "new"])})
           == [("src/b.cpp", "conditions", 1, ["new"])], "moved code is no rise, what is new beside it is")
    expect(rises(a, {**a, "src/b.cpp": coverage(conditions=["p"])}) == [("src/b.cpp", "conditions", 1, ["p"])],
           "a copy of untested code is a rise")
    expect(rises({}, {"src/n.cpp": coverage(lines=["z"])}) == [("src/n.cpp", "lines", 1, ["z"])], "a new file")
    fewer = compare(a, {"src/a.cpp": coverage(lines=["x"], conditions=["p", "q", "q"])})
    expect([c.rise for c in fewer] == [-1] and verdict(fewer)[0] == [], "an improvement does not fail")

    with tempfile.TemporaryDirectory() as scratch:
        many = {**a, "src/b.cpp": coverage(lines=[str(n) for n in range(40)]), "src/c.cpp": coverage()}
        write_baseline(Path(scratch), "here", many)
        where, back = read_baseline(Path(scratch))
        expect(where == "here" and {n: (c.counts, c.keys) for n, c in back.items()}
               == {n: (c.counts, c.keys) for n, c in many.items()}, "the baseline reads back as written")
    expect(describe([Item("", 3, "a"), Item("", 4, "b"), Item("", 9, "c")]) == ["3-4: a ...", "9: c"], "line ranges")
    now = {"src/a.cpp": coverage(conditions=["p", "q", "q", "n"])}
    text = markdown(a, now, compare(a, now))
    expect("4: `n` never true" in text and "3 → **4**" in text and "Every file" in text, "the summary")
    print("PASS: coverage gate self-test")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "update"):
        command = commands.add_parser(name)
        command.add_argument("--build", type=Path, required=True, help="the build tree of a coverage=1 run")
        command.add_argument("--baseline", type=Path, default=BASELINE_DIR, help="directory of the baseline")
    commands.add_parser("self-test")
    args = parser.parse_args()
    if args.command == "check":
        return check(args.build, args.baseline)
    if args.command == "update":
        measured = measure(args.build)
        write_baseline(args.baseline, platform_of(args.build), measured)
        print(f"wrote {args.baseline / BASELINE_FILE}: lines {_percent(measured.values(), 'lines')}, conditions seen "
              f"both ways {_percent(measured.values(), 'conditions')}")
    else:
        self_test()
    return 0


if __name__ == "__main__":
    sys.exit(main())
