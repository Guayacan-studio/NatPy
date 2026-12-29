#!/usr/bin/env python3
"""What no test covers on any platform CI runs, whether a change leaves more of it, and the figure of the README's badge.

    scons coverage mode=testing coverage=1            the whole battery on this machine, then `check`
    scons coverage_baseline mode=testing coverage=1   the whole battery on this machine, then `update`

    python tools/coverage_gate.py measure --build build/scons/<key>-coverage --out m.json   what this machine saw
    python tools/coverage_gate.py check m1.json m2.json ...     compares the union of the measurements with the baseline
    python tools/coverage_gate.py update m1.json m2.json ...    records it in tests/coverage/
    python tools/coverage_gate.py left m.json --build <tree> --programs p.json --file '*statistics*'
                                                                what a few fixtures leave uncovered (testing.md 11.4)
    python tools/coverage_gate.py self-test

`--root` names the repository to judge, which has a tests/coverage/coverage.toml. SGCL's uses this same file.
See docs/04-compiler-internals/testing.md section 11.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import sys
import tempfile
import tomllib
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coverage_measure  # noqa: E402
import coverage_source  # noqa: E402

BASELINE_FILE = "baseline.txt"
ITEMS_FILE = "uncovered.txt"
EXCEPTIONS_FILE = "unreachable.txt"
README_FILE = "README.md"
BADGE_FILE = "badge.svg"
REPORT_FILE = "report.txt"
METRICS = ("lines", "conditions")
REASONS = ("invariant", "system", "race")
MAX_EXCEPTION_LINES = 8
MAX_NAMED_ITEMS = 40     # per file and metric, in the log and the job summary

UNKNOWN = "?"            # a platform that has not measured the item yet
NO_SUCH = "x"            # it measured the line and found no such condition there


# --- the project ------------------------------------------------------------------
@dataclass
class Component:
    name: str
    include: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    baseline: str = ""   # of a component another repository measures: its baseline.txt, in the submodule


@dataclass
class Project:
    root: Path
    name: str
    platforms: dict[str, str]
    components: list[Component]
    check_command: str
    update_command: str

    @property
    def directory(self) -> Path:
        return self.root / "tests" / "coverage"

    @staticmethod
    def load(root: Path) -> Project:
        data = tomllib.loads((root / "tests" / "coverage" / "coverage.toml").read_text(encoding="utf-8"))
        return Project(root, data["name"], data["platforms"], [Component(**c) for c in data["component"]],
                       data["check-command"], data["update-command"])

    def component_of(self, name: str) -> str | None:
        return next((c.name for c in self.components if name.startswith(tuple(c.include) or ("\0",))
                     and not name.startswith(tuple(c.exclude) or ("\0",))), None)


# --- items ------------------------------------------------------------------------
@dataclass(frozen=True)
class Item:
    """A line or condition. `key` names it by its text and not by its line number, so it survives edits elsewhere in the
    file and a move to another file. `states` has one character per platform (coverage_measure.py), `mark` is `!` on a
    line that an `invariant` or `system` exception covers and `~` on one of a `race`."""
    key: str
    states: str
    mark: str = ""
    line: int = 0
    text: str = ""

    def verdict(self, metric: str, present: Sequence[int]) -> tuple[str, str]:
        """(`covered`, `uncovered`, `excused` or `absent`; what is missing) for the union of the platforms `present`."""
        seen = {self.states[i] for i in present}
        if metric == "lines":
            covered, missing, other_side = "1" in seen, "", True
            absent = not seen & {"0", "1", UNKNOWN}
        else:
            true, false = bool(seen & {"t", "b"}), bool(seen & {"f", "b"})
            covered, other_side = true and false, true or false
            missing = "never evaluated" if not other_side else "never true" if not true else "never false"
            absent = not seen & set("0tfb" + UNKNOWN) and ("g" not in seen or NO_SUCH in seen)
        if absent:
            return "absent", ""
        if self.mark == "~":
            return "uncovered", "depends on a race"
        if covered:
            return "covered", ""
        return ("excused" if self.mark == "!" and other_side else "uncovered"), missing


Files = dict[str, dict[str, list[Item]]]        # file -> metric -> items


@dataclass
class Totals:
    """What the figure adds up, per metric."""
    items: dict[str, int] = field(default_factory=lambda: dict.fromkeys(METRICS, 0))
    uncovered: dict[str, int] = field(default_factory=lambda: dict.fromkeys(METRICS, 0))
    excused: int = 0
    elsewhere: int = 0   # lines that no platform compiles

    def add(self, other: Totals) -> None:
        for metric in METRICS:
            self.items[metric] += other.items[metric]
            self.uncovered[metric] += other.uncovered[metric]
        self.excused += other.excused
        self.elsewhere += other.elsewhere

    def percent(self, metrics: Iterable[str] = METRICS) -> str:
        """Rounded down: 100.0 means everything."""
        chosen = list(metrics)
        items = sum(self.items[m] for m in chosen)
        covered = items - sum(self.uncovered[m] for m in chosen)
        tenths = 1000 * covered // items if items else 0
        return f"{tenths // 10}.{tenths % 10} %" if items else "-"


def totals_of(files: Files, present: Sequence[int]) -> Totals:
    result = Totals()
    for metrics in files.values():
        for metric in METRICS:
            for item in metrics[metric]:
                verdict, _ = item.verdict(metric, present)
                if verdict == "absent":
                    result.elsewhere += metric == "lines"
                elif verdict == "excused":
                    result.excused += 1
                else:
                    result.items[metric] += 1
                    result.uncovered[metric] += verdict == "uncovered"
    return result


def uncovered(files: Files, name: str, metric: str, present: Sequence[int]) -> list[Item]:
    return [i for i in files.get(name, {}).get(metric, []) if i.verdict(metric, present)[0] == "uncovered"]


# --- comparing ---------------------------------------------------------------------
@dataclass
class Change:
    file: str
    metric: str
    before: int
    now: int
    moved: int           # uncovered items that another file lost: moved code is not new
    new: list[Item]

    @property
    def rise(self) -> int:
        return self.now - self.before - self.moved


def compare(baseline: Files, measured: Files, present: Sequence[int]) -> list[Change]:
    """Every file and metric whose count changed over the platforms `present`. The counts decide; the keys only find
    moved code and name what is new."""
    changes = []
    for metric in METRICS:
        before = {name: uncovered(baseline, name, metric, present) for name in baseline}
        now = {name: uncovered(measured, name, metric, present) for name in measured}
        gone: Counter[str] = Counter()
        for name, items in before.items():
            gone += Counter(i.key for i in items) - Counter(i.key for i in now.get(name, []))
        for name in sorted(before.keys() | now.keys()):
            old, new_items = before.get(name, []), now.get(name, [])
            if len(old) == len(new_items):
                continue
            known = Counter(i.key for i in old)
            new, moved = [], 0
            for item in new_items:
                if known[item.key] > 0:
                    known[item.key] -= 1
                elif gone[item.key] > 0:
                    gone[item.key] -= 1
                    moved += 1
                else:
                    new.append(item)
            changes.append(Change(name, metric, len(old), len(new_items), moved, new))
    return changes


def verdict(changes: list[Change]) -> tuple[list[Change], list[Change]]:
    return [c for c in changes if c.rise > 0], [c for c in changes if c.rise < 0]


# --- the exceptions ----------------------------------------------------------------
@dataclass
class ExceptionEntry:
    file: str
    reason: str
    argument: str
    lines: list[str]
    places: set[int] = field(default_factory=set)  # the numbers of its lines, once exception_marks has found them


def _normal(text: str) -> str:
    return " ".join(text.split())


def read_exceptions(text: str) -> list[ExceptionEntry]:
    """`<file>: <reason>: <argument>`, then the exact lines of the source, indented. `#` starts a comment line."""
    entries: list[ExceptionEntry] = []
    for number, row in enumerate(text.splitlines(), 1):
        if not row.strip() or row.startswith("#"):
            continue
        if row[0].isspace():
            if not entries:
                raise ValueError(f"line {number}: source text before any entry")
            entries[-1].lines.append(_normal(row))
            continue
        parts = [part.strip() for part in row.split(":", 2)]
        if len(parts) != 3 or parts[1] not in REASONS or not parts[2]:
            raise ValueError(f"line {number}: expected `<file>: <{'|'.join(REASONS)}>: <why it cannot run>`")
        entries.append(ExceptionEntry(*parts, []))
    for entry in entries:
        if not 0 < len(entry.lines) <= MAX_EXCEPTION_LINES:
            raise ValueError(f"{entry.file}: an entry quotes 1 to {MAX_EXCEPTION_LINES} lines, not {len(entry.lines)}")
    return entries


def exception_marks(entries: list[ExceptionEntry], sources: dict[str, str]) -> tuple[dict[str, dict[int, str]], list[str]]:
    """The mark of every line an entry covers, and the entries that name no place, or more than one."""
    marks: dict[str, dict[int, str]] = {}
    problems = []
    for entry in entries:
        rows = [(n, _normal(row)) for n, row in enumerate(sources.get(entry.file, "").split("\n"), 1) if row.strip()]
        size = len(entry.lines)
        places = [i for i in range(len(rows) - size + 1) if [text for _, text in rows[i:i + size]] == entry.lines]
        if len(places) != 1:
            problems.append(f"{entry.file}: `{entry.lines[0]}`: these lines are in the file {len(places)} times, not once")
            continue
        entry.places = {n for n, _ in rows[places[0]:places[0] + size]}
        for n in entry.places:
            marks.setdefault(entry.file, {})[n] = "~" if entry.reason == "race" else "!"
    return marks, problems


def stale_exceptions(entries: list[ExceptionEntry], measured: Files, present: Sequence[int]) -> list[str]:
    """The entries whose code some test covers after all: every line, and every condition on them both ways."""
    problems = []
    for entry in entries:
        verdicts = {item.verdict(metric, present)[0]
                    for metric in METRICS for item in measured.get(entry.file, {}).get(metric, [])
                    if item.line in entry.places}
        if entry.reason != "race" and "covered" in verdicts and not verdicts & {"excused", "uncovered"}:
            problems.append(f"{entry.file}: `{entry.lines[0]}`: a test covers this, so remove the entry")
    return problems


# --- from measurements to items ------------------------------------------------------
def _key(*texts: str) -> str:
    return hashlib.sha256("\0".join(_normal(text) for text in texts).encode("utf-8")).hexdigest()[:6]


def join(measurements: dict[str, dict], order: Sequence[str], sources: dict[str, str],
         marks: dict[str, dict[int, str]]) -> Files:
    """The items of all measurements (platform -> its `files`), each with what every platform in `order` saw."""
    result: Files = {}
    for name in sorted({n for files in measurements.values() for n in files}):
        text = sources[name].split("\n")
        seen = [measurements[p].get(name) if p in measurements else None for p in order]
        lines = sorted({int(n) for one in seen if one for n in one["lines"]})
        items: list[Item] = []
        for n in lines:
            states = "".join(UNKNOWN if p not in measurements else one["lines"].get(str(n), "-") if one else "-"
                             for p, one in zip(order, seen))
            previous = next((text[i] for i in range(n - 2, -1, -1) if text[i].strip()), "")
            items.append(Item(_key(previous, text[n - 1]), states, marks.get(name, {}).get(n, ""), n, text[n - 1].strip()))
        conditions: list[Item] = []
        python = name.endswith(".py")
        places = {place for one in seen if one for place in one["conditions"]}
        for place in sorted(places, key=lambda p: tuple(map(int, p.split(":")))):
            n = int(place.split(":")[0])
            states, shown = "", ""
            for p, one in zip(order, seen):
                state, here = (one["conditions"].get(place) if one else None) or ("", "")
                shown = shown or here
                if p not in measurements:
                    state = UNKNOWN
                elif not state:
                    state = NO_SUCH if one and one["lines"].get(str(n), "-") != "-" and place not in one["conditions"] else "-"
                states += state
            key = _key(place.split(":")[1], text[n - 1]) if python else _key(shown, text[n - 1])
            conditions.append(Item(key, states, marks.get(name, {}).get(n, ""), n, shown))
        result[name] = {"lines": items, "conditions": conditions}
    return result


# --- the baseline --------------------------------------------------------------------
@dataclass
class Baseline:
    platforms: list[str] = field(default_factory=list)       # that have measured it, in the order of the states
    figure_of: list[str] = field(default_factory=list)       # the platforms the totals are the union of
    totals: dict[str, Totals] = field(default_factory=dict)  # component -> what the figure adds up
    files: Files = field(default_factory=dict)


def _total_row(name: str, totals: Totals) -> str:
    return (f"# total {name}: lines {totals.uncovered['lines']} of {totals.items['lines']}, conditions "
            f"{totals.uncovered['conditions']} of {totals.items['conditions']}, unreachable {totals.excused}, "
            f"elsewhere {totals.elsewhere}")


def read_totals(text: str) -> dict[str, Totals]:
    result = {}
    for row in text.splitlines():
        if row.startswith("# total "):
            name, _, rest = row.removeprefix("# total ").partition(": ")
            numbers = [int(word) for word in rest.replace(",", " ").split() if word.isdigit()]
            result[name] = Totals(dict(zip(METRICS, (numbers[1], numbers[3]))),
                                  dict(zip(METRICS, (numbers[0], numbers[2]))), numbers[4], numbers[5])
    return result


def write_baseline(directory: Path, project: Project, baseline: Baseline) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    everywhere = range(len(baseline.platforms))
    rows, text = [], [f"# What each platform saw of every item that one of them leaves uncovered. Written with {BASELINE_FILE}.",
                      "# `l` lines, `c` conditions; then the state on each platform; then a hash of each item's text.",
                      f"# platforms: {' '.join(baseline.platforms)}"]
    for name, metrics in sorted(baseline.files.items()):
        counts = [len(uncovered(baseline.files, name, metric, everywhere)) for metric in METRICS]
        if any(counts):
            rows.append(f"{counts[0]:6} {counts[1]:10}  {name}")
        groups: dict[tuple[str, str], list[str]] = {}
        for metric in METRICS:
            for item in metrics[metric]:
                # An item that one platform covers and another has not measured is not worth a row: it counts as covered.
                states = set(item.states)
                if states & set("0tfg") or (UNKNOWN in states and not states & {"1", "b"}) or item.mark == "~":
                    groups.setdefault((metric[0], item.states), []).append(item.key + item.mark)
        if groups:
            text.append(name)
        for (letter, states), keys in sorted(groups.items(), key=lambda g: (g[0][0] != "l", g[0][1])):
            text += [f"  {letter} {states} {' '.join(keys[i:i + 14])}" for i in range(0, len(keys), 14)]
    (directory / BASELINE_FILE).write_text("\n".join([
        f"# Uncovered lines and conditions of each source of {project.name}, over the platforms together. Generated by",
        f"# `{project.update_command}`, or an artifact of a CI run (testing.md section 11).",
        f"# platforms: {' '.join(baseline.platforms)}",
        f"# figure of: {' '.join(baseline.figure_of)}",
        *(_total_row(name, totals) for name, totals in baseline.totals.items()),
        "# lines conditions  file",
        *rows]) + "\n", encoding="utf-8", newline="\n")
    (directory / ITEMS_FILE).write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")
    (directory / README_FILE).write_text(render_readme(project, baseline), encoding="utf-8", newline="\n")
    (directory / BADGE_FILE).write_text(render_badge(baseline), encoding="utf-8", newline="\n")


def read_baseline(directory: Path) -> Baseline:
    result = Baseline()
    path = directory / BASELINE_FILE
    if not path.is_file() or not (directory / ITEMS_FILE).is_file():
        return result
    text = path.read_text(encoding="utf-8")
    result.totals = read_totals(text)
    for row in text.splitlines():
        if row.startswith("# figure of: "):
            result.figure_of = row.removeprefix("# figure of: ").split()
    current: dict[str, list[Item]] = {}
    for row in (directory / ITEMS_FILE).read_text(encoding="utf-8").splitlines():
        if row.startswith("# platforms: "):
            result.platforms = row.removeprefix("# platforms: ").split()
        elif row.startswith("  "):
            letter, states, *keys = row.split()
            current["lines" if letter == "l" else "conditions"] += [
                Item(k[:6], states, k[6:]) for k in keys]
        elif not row.startswith("#"):
            current = result.files.setdefault(row, {metric: [] for metric in METRICS})
    return result


def reorder(files: Files, old: Sequence[str], new: Sequence[str]) -> Files:
    """The same items with one state for each platform of `new`."""
    def states(item: Item) -> str:
        return "".join(item.states[old.index(p)] if p in old else UNKNOWN for p in new)
    return {name: {metric: [Item(i.key, states(i), i.mark, i.line, i.text) for i in items]
                   for metric, items in metrics.items()} for name, metrics in files.items()}


def carry_over(measured: Files, before: Files, missing: Sequence[int]) -> Files:
    """Fills in what the platforms `missing` from this measurement last saw of the same items. Items that only they
    compile are kept while their file exists: no machine here can tell whether they still do."""
    result: Files = {}
    for name in sorted(measured.keys() | before.keys()):
        result[name] = {}
        for metric in METRICS:
            left: dict[str, list[Item]] = {}
            for item in before.get(name, {}).get(metric, []):
                left.setdefault(item.key, []).append(item)
            items = []
            for item in measured.get(name, {}).get(metric, []):
                known = left.get(item.key)
                if known:
                    old = known.pop(0).states
                    states = "".join(old[i] if i in missing else c for i, c in enumerate(item.states))
                    item = Item(item.key, states, item.mark, item.line, item.text)
                items.append(item)
            if name in measured:
                for item in (i for rest in left.values() for i in rest):
                    here = [c for i, c in enumerate(item.states) if i not in missing]
                    if all(c in "-?" for c in here) and set(item.states) & set("0tfg"):
                        items.append(item)
            result[name][metric] = items
        if name not in measured:
            del result[name]
    return result


# --- the figure ------------------------------------------------------------------------
def component_totals(project: Project, files: Files, present: Sequence[int]) -> dict[str, Totals]:
    result = {}
    for component in project.components:
        if component.baseline:
            path = project.root / component.baseline
            of_other = read_totals(path.read_text(encoding="utf-8")) if path.is_file() else {}
            if of_other:
                total = Totals()
                for one in of_other.values():
                    total.add(one)
                result[component.name] = total
        else:
            result[component.name] = totals_of(
                {n: m for n, m in files.items() if project.component_of(n) == component.name}, present)
    return result


def global_totals(totals: dict[str, Totals]) -> Totals:
    result = Totals()
    for one in totals.values():
        result.add(one)
    return result


def render_badge(baseline: Baseline) -> str:
    value = global_totals(baseline.totals).percent()
    number = float(value.split()[0]) if value != "-" else 0.0
    color = "#2da44e" if number >= 95 else "#7a9e1f" if number >= 85 else "#b7791f" if number >= 70 else "#c0392b"
    left, right = 61, 12 + 7 * len(value)
    width = left + right
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="20" role="img" '
            f'aria-label="coverage: {value}"><title>coverage: {value}</title>'
            f'<rect width="{width}" height="20" rx="3" fill="{color}"/>'
            f'<path d="M3 0h{left - 3}v20H3a3 3 0 0 1-3-3V3a3 3 0 0 1 3-3z" fill="#444"/>'
            '<g fill="#fff" text-anchor="middle" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">'
            f'<text x="{left / 2}" y="14">coverage</text><text x="{left + right / 2}" y="14">{value}</text></g></svg>\n')


def figure_table(project: Project, totals: dict[str, Totals]) -> list[str]:
    rows = ["| Component | Figure | Lines | Conditions seen both ways | Unreachable by design | Lines no CI platform "
            "compiles |", "|---|--:|--:|--:|--:|--:|"]

    def row(name: str, one: Totals) -> str:
        shown = [f"{one.percent([m])} ({one.items[m] - one.uncovered[m]} of {one.items[m]})" for m in METRICS]
        return f"| {name} | {one.percent()} | {shown[0]} | {shown[1]} | {one.excused} | {one.elsewhere} |"

    for component in project.components:
        rows.append(row(component.name, totals[component.name]) if component.name in totals
                    else f"| {component.name} | not measured yet, not in the figure | | | | |")
    if len(project.components) > 1:
        rows.append(row("**all**", global_totals(totals)))
    return rows


def render_readme(project: Project, baseline: Baseline) -> str:
    platforms = [project.platforms.get(p, p) for p in baseline.figure_of]
    missing = [shown for p, shown in project.platforms.items() if p not in baseline.figure_of]
    return "\n".join([
        f"# Coverage of {project.name}", "",
        f"Generated by `tools/coverage_gate.py` with `{BASELINE_FILE}`; do not edit.", "",
        f"**{global_totals(baseline.totals).percent()}** of all lines and conditions are covered, over "
        f"{', '.join(platforms)}{' together' if len(platforms) > 1 else ''}."
        + (f" Not measured yet: {', '.join(missing)}." if missing else ""), "",
        *figure_table(project, baseline.totals), "",
        "An item is a line that has code or a condition. The figure is covered items over all items. The last two columns",
        f"are not in it: `{EXCEPTIONS_FILE}` lists the first, and the second is code behind an `#if` for other targets.",
        ""])


# --- reporting -----------------------------------------------------------------------------
def describe(items: Iterable[Item], metric: str, present: Sequence[int]) -> list[str]:
    """One row per condition, and one per run of consecutive lines."""
    rows: list[str] = []
    start, last, first_text = 0, None, ""
    for item in items:
        if metric == "conditions":
            shown = item.text if len(item.text) <= 160 else item.text[:157] + "..."
            rows.append(f"{item.line}: `{shown}` {item.verdict(metric, present)[1]}")
            continue
        if last is not None and item.line == last + 1:
            rows[-1] = f"{start}-{item.line}: {first_text} ..."
        else:
            start, first_text = item.line, item.text
            rows.append(f"{item.line}: {item.text}")
        last = item.line
    return rows


def full_report(files: Files, present: Sequence[int]) -> str:
    out = []
    for name in sorted(files):
        for metric in METRICS:
            items = uncovered(files, name, metric, present)
            if items:
                out.append(f"{name}: {len(items)} {metric} uncovered")
                out += [f"  {row}" for row in describe(items, metric, present)]
        elsewhere = [i for i in files[name]["lines"] if i.verdict("lines", present)[0] == "absent"]
        if elsewhere:
            out.append(f"{name}: {len(elsewhere)} lines that no measured platform compiles")
            out += [f"  {row}" for row in describe(elsewhere, "lines", present)]
    return "\n".join(out) + "\n"


def _named(change: Change, present: Sequence[int]) -> list[str]:
    rows = describe(change.new, change.metric, present)
    more = len(rows) - MAX_NAMED_ITEMS
    return rows[:MAX_NAMED_ITEMS] + ([f"... and {more} more, in {REPORT_FILE}"] if more > 0 else [])


def markdown(project: Project, totals: dict[str, Totals], changes: list[Change], measured: Files,
             present: Sequence[int], notes: list[str]) -> str:
    rises, falls = verdict(changes)
    out = [f"## Coverage of {project.name}: {global_totals(totals).percent()}", "", *(f"> {note}\n" for note in notes),
           *figure_table(project, totals), ""]
    if rises:
        out += ["**This change leaves more code untested than the baseline.** Add a test that reaches what is listed, "
                "or, if the rise is deliberate, commit the `coverage-baseline` artifact of this run to "
                f"`tests/coverage/`. To reproduce: `{project.check_command}`", ""]
        for change in rises:
            moved = f", {change.moved} of them moved from another file" if change.moved else ""
            out += [f"`{change.file}`: uncovered {change.metric} {change.before} → {change.now}{moved}. "
                    "Not in the baseline:", "", "```text",
                    *(row.replace("```", "'''") for row in _named(change, present)), "```", ""]
    elif falls:
        out += ["Less untested code than the baseline: commit the `coverage-baseline` artifact of this run to "
                "`tests/coverage/` to keep it that way (optional).", ""]
    else:
        out += ["No more untested code than the baseline.", ""]
    out += ["<details><summary>Every file</summary>", "", "| File | Lines | Conditions seen both ways |", "|---|--:|--:|"]
    for name in sorted(measured):
        one = totals_of({name: measured[name]}, present)
        out.append(f"| `{name}` | {one.percent(['lines'])}, {one.uncovered['lines']} uncovered "
                   f"| {one.percent(['conditions'])}, {one.uncovered['conditions']} uncovered |")
    return "\n".join([*out, "", "</details>"]) + "\n"


# --- the commands -----------------------------------------------------------------------------
@dataclass
class Judged:
    baseline: Baseline
    order: list[str]
    present: list[int]
    measured: Files
    problems: list[str]


def _read(project: Project, paths: list[Path]) -> Judged:
    parts: dict[str, dict[int, dict]] = {}
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        parts.setdefault(data["platform"], {})[data.get("part", [1, 1])[0]] = data
    measurements: dict[str, dict] = {}
    for name, seen in parts.items():
        count = next(iter(seen.values())).get("part", [1, 1])[1]
        if len(seen) < count:
            # What a missing part covers would read as code that nothing tests.
            print(f"{name}: {len(seen)} of the {count} parts of its battery left a measurement, so it is not judged")
            continue
        joined = coverage_measure.join_parts(list(seen.values())) if count > 1 else seen[1]
        measurements[name] = {n: f for n, f in joined["files"].items() if project.component_of(n)}
    baseline = read_baseline(project.directory)
    order = [p for p in [*project.platforms, *measurements] if p in measurements or p in baseline.platforms]
    order = list(dict.fromkeys(order))
    baseline.files = reorder(baseline.files, baseline.platforms, order)
    sources = {name: (project.root / name).read_text(encoding="utf-8")
               for name in {n for files in measurements.values() for n in files}}
    path = project.directory / EXCEPTIONS_FILE
    try:
        entries = read_exceptions(path.read_text(encoding="utf-8")) if path.is_file() else []
    except ValueError as error:
        raise SystemExit(f"error: {path}: {error}") from None
    marks, problems = exception_marks(entries, sources)
    measured = join(measurements, order, sources, marks)
    present = [i for i, p in enumerate(order) if p in measurements]
    problems += stale_exceptions(entries, measured, present)
    return Judged(baseline, order, present, measured, problems)


def _updated(project: Project, run: Judged) -> Baseline:
    missing = [i for i in range(len(run.order)) if i not in run.present]
    names = [run.order[i] for i in run.present]
    result = Baseline(run.order, run.baseline.figure_of, run.baseline.totals,
                      carry_over(run.measured, run.baseline.files, missing))
    # One machine's update leaves the figure as it is: its union would lack what the others cover.
    if set(names) >= set(run.baseline.figure_of):
        result.figure_of, result.totals = names, component_totals(project, run.measured, run.present)
    return result


def check(project: Project, paths: list[Path], out: Path) -> int:
    if not paths:
        print("error: no platform left a measurement, so there is nothing to judge; look at the jobs that make them")
        return 2
    run = _read(project, paths)
    if not run.present:
        print("error: no platform left a whole measurement, so there is nothing to judge; look at the jobs that make them")
        return 2
    # Written before any verdict: a run that fails leaves the files that would make it pass.
    write_baseline(out, project, _updated(project, run))
    (out / REPORT_FILE).write_text(full_report(run.measured, run.present), encoding="utf-8")

    known = [i for i in run.present if run.order[i] in run.baseline.platforms]
    notes = []
    absent = [p for p in project.platforms if p not in {run.order[i] for i in run.present}]
    if absent:
        notes.append(f"Without a measurement of {', '.join(project.platforms[p] for p in absent)}: only the other "
                     "platforms are compared, against what the baseline holds of them. The totals below are theirs alone.")
    unknown = [run.order[i] for i in run.present if i not in known]
    if unknown:
        notes.append(f"The baseline holds nothing of {', '.join(unknown)} yet: not compared. Commit the "
                     "`coverage-baseline` artifact to add it.")
    changes = compare(run.baseline.files, run.measured, known) if known else []
    rises, falls = verdict(changes)
    totals = component_totals(project, run.measured, run.present)

    problems = list(run.problems)
    for name, text in ((README_FILE, render_readme(project, run.baseline)), (BADGE_FILE, render_badge(run.baseline))):
        path = project.directory / name
        if run.baseline.platforms and (not path.is_file() or path.read_text(encoding="utf-8") != text):
            problems.append(f"tests/coverage/{name} is not the one of {BASELINE_FILE}: commit both from one update")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write(markdown(project, totals, changes, run.measured, run.present,
                                  [*notes, *(f"**{p}**" for p in problems)]))
    print(f"coverage of {project.name} on {', '.join(run.order[i] for i in run.present)}: "
          f"{global_totals(totals).percent()}")
    for name, one in totals.items():
        print(f"  {name:10} lines {one.percent(['lines'])}, conditions seen both ways {one.percent(['conditions'])}")
    print(f"  ({out / REPORT_FILE} lists what is uncovered)")
    for note in notes:
        print(f"note: {note}")
    for change in changes:
        moved = f" ({change.moved} moved from another file)" if change.moved else ""
        print(f"  {'WORSE ' if change.rise > 0 else 'better' if change.rise < 0 else 'moved '} {change.file}: "
              f"uncovered {change.metric} {change.before} -> {change.now}{moved}")
        if change.rise > 0:
            print("\n".join(f"           {row}" for row in _named(change, known)))
    for problem in problems:
        print(f"  ERROR  {problem}")
    if not known:
        print("error: the baseline holds none of the measured platforms, so there is nothing to compare with.\n"
              f"  Record it: {project.update_command}")
        return 2
    if rises:
        print("FAIL: more untested code than tests/coverage/baseline.txt allows.\n"
              f"  Reproduce:                         {project.check_command}\n"
              f"  Accept a deliberate rise:          {project.update_command}\n"
              "  (or commit the `coverage-baseline` artifact of the CI run to tests/coverage/)")
        return 1
    if problems:
        print("FAIL: tests/coverage/ is not consistent, see the errors above")
        return 1
    print(f"PASS: less untested code than the baseline. Tighten it with: {project.update_command}" if falls
          else "PASS: no more untested code than the baseline")
    return 0


def update(project: Project, paths: list[Path]) -> int:
    run = _read(project, paths)
    result = _updated(project, run)
    write_baseline(project.directory, project, result)
    print(f"wrote {project.directory}: {global_totals(result.totals).percent()} over {', '.join(result.figure_of)}")
    for problem in run.problems:
        print(f"  ERROR  {problem}")
    return 1 if run.problems else 0


def left(project: Project, before: Path, build: Path, programs: Path | None, pattern: str) -> int:
    """Prints what `before` leaves uncovered in the files `pattern` matches, less what the runs in `programs` cover."""
    files = json.loads(before.read_text(encoding="utf-8"))["files"]
    if programs is not None:
        counts = coverage_measure.Counts()
        counts.load(programs)
        extra = coverage_measure.natpy_states(counts, build.resolve(), project.root)["files"]
        for name, now in extra.items():
            known = files.setdefault(name, now)
            for n, state in now["lines"].items():
                known["lines"][n] = max(known["lines"].get(n, "-"), state)
            for place, (state, shown) in now["conditions"].items():
                old = known["conditions"].setdefault(place, [state, shown])
                old[0] = coverage_measure.join_sides(old[0], state)
    files = {name: one for name, one in files.items() if fnmatch.fnmatch(name, pattern)}
    sources = {name: (project.root / name).read_text(encoding="utf-8") for name in files}
    print(full_report(join({"here": files}, ["here"], sources, {}), [0]), end="")
    return 0


# --- self-test -----------------------------------------------------------------------------
def self_test() -> None:
    def expect(condition: bool, what: object) -> None:
        if not condition:
            raise SystemExit(f"FAIL: {what}")

    # What Clang exports for f, called with (true, true) and (true, false), and g, never called.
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
        "template <class T> T h(T x) {", # 11, which nothing instantiates
        "    // a comment",              # 12
        "    return x > 0 && x < 9 ? x : 0;",   # 13
        "}",                             # 14
        "#ifdef _WIN32",                 # 15
        "int w() { return 1; }",         # 16
        "#endif",                        # 17
    ])
    segments = [[1, 25, 2, True, True, False], [2, 17, 1, True, True, False], [4, 6, 2, True, False, False],
                [5, 13, 0, True, True, False], [7, 6, 2, True, False, False], [8, 2, 0, False, False, False],
                [10, 10, 0, True, True, False], [10, 22, 0, False, False, False]]
    branches = [[2, 9, 2, 10, 2, 0, 0, 0, 4], [2, 9, 2, 15, 1, 1, 0, 0, 4], [2, 14, 2, 15, 1, 1, 0, 0, 4],
                [5, 9, 5, 11, 0, 2, 0, 0, 4]]
    counts = coverage_measure.line_counts(segments, source.splitlines())
    expect(counts == {1: 2, 2: 2, 3: 1, 4: 1, 5: 2, 6: 0, 7: 0, 8: 2, 10: 0}, "line counts")
    # A line one instantiation discards, inside code that runs: what another ran of it, the arm no other ran, no other.
    skipped = [[1, 1, 9, True, True, False], [2, 5, 0, False, True, False], [2, 30, 4, True, True, False],
               [2, 39, 9, True, False, False], [3, 5, 0, False, True, False], [3, 30, 0, True, True, False],
               [3, 39, 9, True, False, False], [4, 5, 0, False, True, False], [4, 39, 9, True, False, False],
               [5, 2, 0, False, False, False]]
    counts_skipped = coverage_measure.line_counts(skipped, [])
    expect(counts_skipped == {1: 9, 2: 4, 3: 0, 5: 9}, f"lines that start skipped {counts_skipped}")
    # The arm of line 1 never ran, and an instantiation without that arm ran line 2. No instantiation ran line 4.
    after_gap = [[1, 40, 0, True, True, False], [1, 49, 0, True, False, True], [2, 5, 2, True, False, False],
                 [3, 40, 0, True, True, False], [3, 49, 0, True, False, True], [4, 5, 0, True, False, False],
                 [5, 3, 0, True, True, False], [5, 9, 0, True, False, True], [6, 6, 7, True, False, False],
                 [7, 2, 0, False, False, False]]
    # Line 6 is the `}` of the arm of line 5, which never ran: the code after it did.
    after_gap_source = ["", "    two();", "", "    four();", "  five();", "    }", "}"]
    counts_after_gap = coverage_measure.line_counts(after_gap, after_gap_source)
    expect([counts_after_gap.get(n) for n in (1, 2, 4, 6)] == [0, 2, 0, 0], f"lines after a gap {counts_after_gap}")
    spans: coverage_measure.Spans = {}
    coverage_measure.add_conditions(spans, branches)
    lines, conditions = coverage_measure.cpp_states(source, counts, spans)
    expect({n for n, s in lines.items() if s == "0"} == {6, 7, 10, 11, 13, 14}, f"uncovered lines {lines}")
    expect(lines[16] == "-" and 12 not in lines, "another platform's code, and a comment")
    expect(conditions == {(2, 9): ["t", "a"], (2, 14): ["b", "b"], (5, 9): ["f", "!a"],
                          (13, 12): ["g", "x > 0"], (13, 21): ["g", "x < 9"]}, f"conditions {conditions}")
    coverage_measure.add_conditions(spans, [[2, 9, 2, 10, 0, 1, 0, 0, 4]])
    expect(spans[(2, 9)] == [2, 10, 2, 1], "the instantiations of a template add up")

    # Where function bodies are, and where they are not.
    shapes = coverage_source.CppSource("\n".join([
        "namespace n { struct S : B<int> { S(int a) : x{a}, y(1) { go(); } bool operator==(S o) const { return 1; }",
        "int x{0}; std::vector<int> v = {1, 2}; enum class E { A, B }; };",
        "template <class T> concept C = requires(T t) { t.x(); };",
        "template <class T> requires requires(T t) { t.x(); } void only(T&& t) { use(t); }",
        "template <class T> requires (B<T>) struct R { T r() { return 2; } }; struct K { consteval K(int a) : x{}, y(a) { go(); } };",
        "auto fn = [](int a) { return a; }; const char* s = R\"(void no() { })\"; }"]))
    expect([shapes.code[a:b + 1] for a, b in shapes._spans]
           == ["{ go(); }", "{ return 1; }", "{ use(t); }", "{ return 2; }", "{ return a; }"], [shapes.code[a:b + 1] for a, b in shapes._spans])

    # Generated code back to its .py: a statement of several C++ lines, then a directive that goes back.
    generated = "\n".join(["void f() {", '#line 2 "m.py"', "    int a = 1;", "    for (;;) {", "        auto x = next();",
                           "#line 4", "        if (x > a) {", "            use(x);", "        }", '#line 9 "m.cpp"', "}"])
    origin = [o and o[1] for o in coverage_source.python_lines(generated)]
    windows = coverage_source.python_lines('#line 7 "os\\\\path.py"\n    f();')
    assert windows[1] == ("os/path.py", 7), windows
    expect(origin == [None, None, 2, 3, 3, None, 4, 5, 6, None, None], f"python lines {origin}")
    python = "def f():\n    a = 1\n    for x in y:\n        if x > a:\n            use(x)\n"
    states, found = coverage_measure.python_states(
        generated, python, {3: "1", 4: "1", 5: "1", 7: "1", 8: "0", 9: "1"},
        {(4, 9): ["b", "__it->__next__()"], (7, 13): ["f", "x > a"]}, "m.py")
    expect(states == {2: "1", 3: "1", 4: "1", 5: "0"} and found == {(4, 0): ["f", "x > a"]}, f"python states {states} {found}")
    expect(coverage_source.python_code_lines('def f():\n    __emit_cpp__("""\n    x();\n    """)\n') == {2, 3, 4},
           "the lines of an __emit_cpp__")

    # The union of platforms.
    def judge(metric: str, states: str, present: str = "012", mark: str = "") -> str:
        return Item("k", states, mark).verdict(metric, [int(c) for c in present])[0]

    expect(judge("lines", "01-") == "covered" and judge("lines", "01-", "02") == "uncovered", "one platform is enough")
    expect(judge("lines", "-0-", "02") == "absent", "code of another platform")
    expect(judge("conditions", "tf0") == "covered" and judge("conditions", "tf0", "02") == "uncovered", "sides add up")
    expect(judge("conditions", "gx-") == "absent" and judge("conditions", "g--") == "uncovered"
           and judge("conditions", "gb-") == "covered", "a condition read from the text gives way to a measured line")
    expect(judge("lines", "0-0", mark="!") == "excused" and judge("lines", "1-1", mark="~") == "uncovered", "exceptions")
    expect(judge("conditions", "f--", mark="!") == "excused" and judge("conditions", "0--", mark="!") == "uncovered",
           "a check that no test reaches is not unreachable")

    def files(**texts: Sequence[str]) -> Files:
        """`a="x:0 y:1"`: items named by their text, with their states."""
        made: Files = {}
        for name, rows in texts.items():
            made[f"src/{name}.cpp"] = {"lines": [], "conditions": [
                Item(_key(r.split(":")[0]), r.split(":")[1], "", n, r.split(":")[0]) for n, r in enumerate(rows, 1)]}
        return made

    def rises(before: Files, now: Files, present: Sequence[int] = (0,)) -> list[tuple[str, int, list[str]]]:
        return [(c.file, c.rise, [i.text for i in c.new]) for c in verdict(compare(before, now, present))[0]]

    a = files(a=["p:0", "q:f", "q:f", "r:b"])
    expect(compare(a, a, [0]) == [], "an unchanged tree has no change")
    expect(rises(a, files(a=["p:0", "n:t", "q:f", "q:f"])) == [("src/a.cpp", 1, ["n"])], "a new item is named")
    expect(rises(a, files(a=["p:0", "q:f", "q:f", "q:f"])) == [("src/a.cpp", 1, ["q"])], "one more of the same text")
    expect(rises(a, {}) == [] and rises(a, files(b=["p:0", "q:f", "q:f"])) == [], "a file deleted, a file renamed")
    expect(rises(a, files(a=["p:0"], b=["q:f", "q:f", "n:0"])) == [("src/b.cpp", 1, ["n"])], "moved code is not new")
    expect(rises(a, {**a, **files(b=["p:0"])}) == [("src/b.cpp", 1, ["p"])], "a copy of untested code is")
    two = files(a=["p:0b", "q:bf"])
    expect(rises(two, two, [0]) == [] and [len(uncovered(two, "src/a.cpp", "conditions", s)) for s in ([0], [1], [0, 1])]
           == [1, 1, 0], "without one platform, the baseline is that of the others")

    # Exceptions.
    entries = read_exceptions("# why\nsrc/a.cpp: invariant: every call has a callee\n    if (!a) {\n        two();\n    }\n")
    marks, problems = exception_marks(entries, {"src/a.cpp": source})
    expect(marks == {"src/a.cpp": {5: "!", 6: "!", 7: "!"}} and not problems, f"marks {marks} {problems}")
    expect(exception_marks(entries, {"src/a.cpp": source + source})[1] and exception_marks(entries, {})[1],
           "text that is there twice, or not at all")
    for wrong in ("a: hard: x\n  y", "a: system:\n  y", "a: system: x", "a: system: x\n" + "  y\n" * 9, "  y"):
        try:
            read_exceptions(wrong)
        except ValueError:
            continue
        expect(False, f"an entry was accepted: {wrong!r}")

    # A whole round: measure, record, compare, and one machine's update that leaves the rest alone.
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / "src").mkdir()
        (root / "tests" / "coverage").mkdir(parents=True)
        (root / "src" / "a.cpp").write_text(source, encoding="utf-8")
        (root / "tests" / "coverage" / "coverage.toml").write_text(
            'name = "T"\ncheck-command = "c"\nupdate-command = "u"\nplatforms = { mac = "Mac", win = "Win" }\n'
            '[[component]]\nname = "src"\ninclude = ["src/"]\n[[component]]\nname = "other"\nbaseline = "none"\n',
            encoding="utf-8")
        project = Project.load(root)

        def measurement(name: str, line_states: dict[int, str], condition_states: dict[tuple[int, int], list]) -> Path:
            path = root / f"{name}.json"
            path.write_text(json.dumps({**coverage_measure.as_measurement({"src/a.cpp": (line_states, condition_states)}),
                                        "platform": name}), encoding="utf-8")
            return path

        def quietly(run, *args) -> int:
            keep, sys.stdout = sys.stdout, open(os.devnull, "w", encoding="utf-8")
            summary = os.environ.pop("GITHUB_STEP_SUMMARY", None)
            try:
                return run(*args)
            finally:
                sys.stdout.close()
                sys.stdout = keep
                if summary is not None:
                    os.environ["GITHUB_STEP_SUMMARY"] = summary

        def windows() -> Path:
            return measurement("win", {**lines, 6: "1", 7: "1", 16: "0"}, {**conditions, (5, 9): ["t", "!a"]})

        mac, win = measurement("mac", lines, conditions), windows()
        quietly(update, project, [mac, win])
        kept = read_baseline(project.directory)
        expect(kept.platforms == ["mac", "win"] and kept.totals["src"].uncovered == {"lines": 5, "conditions": 3}
               and kept.totals["src"].items == {"lines": 13, "conditions": 5}, kept.totals)
        expect("other" not in kept.totals and "not measured yet" in (project.directory / README_FILE).read_text(),
               "a component without numbers is named and left out")
        out = root / "out"
        expect([quietly(check, project, m, out) for m in ([mac, win], [mac], [win], [])] == [0, 0, 0, 2],
               "the same tree passes with every set of platforms")
        # A platform whose battery ran in two parts, one that saw the lines and one that saw nothing but one side.
        halves = []
        for k, (some_lines, some_conditions) in enumerate((
                (lines, {at: ["0", shown] for at, (_, shown) in conditions.items()}),
                ({n: "0" if state == "1" else state for n, state in lines.items()}, conditions)), start=1):
            half = measurement("mac", some_lines, some_conditions)
            half.write_text(json.dumps({**json.loads(half.read_text(encoding="utf-8")), "part": [k, 2]}), encoding="utf-8")
            halves.append(half.rename(root / f"mac-{k}.json"))
        mac = measurement("mac", lines, conditions)
        expect(quietly(check, project, [*halves, win], out) == 0 and quietly(check, project, halves, out) == 0,
               "the parts of a battery are together the whole")
        expect(quietly(check, project, [halves[0], win], out) == 0 and quietly(check, project, [halves[1]], out) == 2,
               "a platform without all its parts is not judged")
        seen = {"platform": "mac", "files": {"a.h": {"lines": {"3": "1"}, "conditions": {}}}}
        unseen = {"platform": "mac", "files": {"a.h": {"lines": {"3": "0", "4": "0"},
                                                       "conditions": {"3:9": ["g", "N > 1"], "4:9": ["g", "x"]}}}}
        expect(list(coverage_measure.join_parts([unseen, seen])["files"]["a.h"]["conditions"]) == ["4:9"],
               "a condition that Clang decided where another part compiled it is none")
        expect([coverage_measure.join_sides(*pair) for pair in ("tf", "t0", "g0", "-g", "bt", "ff")]
               == ["b", "t", "0", "g", "b", "f"], "two observations of a condition")
        worse = measurement("win", {**lines, 16: "0"}, conditions).rename(root / "worse.json")
        expect(quietly(check, project, [mac, worse], out) == 1 and quietly(check, project, [mac], out) == 0, "a real rise")
        windows()
        quietly(update, project, [mac])
        again = read_baseline(project.directory)
        expect(again.totals == kept.totals and quietly(check, project, [mac, win], out) == 0,
               "an update from one platform keeps what the other saw, and the figure")
        (project.directory / EXCEPTIONS_FILE).write_text(
            "src/a.cpp: invariant: never\n    if (!a) {\n        two();\n    }\n", encoding="utf-8")
        expect(quietly(check, project, [mac], out) == 0 and quietly(check, project, [mac, win], out) == 1,
               "an exception for code that a test covers is refused")
        # The line itself runs wherever its check does, so what such an entry is for is the side nothing sees.
        (project.directory / EXCEPTIONS_FILE).write_text("src/a.cpp: system: never\n    if (!a) {\n", encoding="utf-8")
        expect(quietly(check, project, [mac], out) == 0 and quietly(check, project, [mac, win], out) == 1,
               "an exception for the missing side of a condition stands until a test sees it")
        (project.directory / EXCEPTIONS_FILE).unlink()
        (project.directory / BADGE_FILE).write_text("x", encoding="utf-8")
        expect(quietly(check, project, [mac, win], out) == 1, "a badge of another baseline")
    expect(Totals({"lines": 1000, "conditions": 0}, {"lines": 1, "conditions": 0}).percent() == "99.9 %"
           and Totals({"lines": 9999, "conditions": 0}, {"lines": 1, "conditions": 0}).percent() == "99.9 %", "rounded down")
    expect(describe([Item("", "0", "", 3, "a"), Item("", "0", "", 4, "b"), Item("", "0", "", 9, "c")], "lines", [0])
           == ["3-4: a ...", "9: c"], "line ranges")
    print("PASS: coverage gate self-test")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent, help="the repository")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("measure", help="write what one platform saw")
    command.add_argument("--build", type=Path, help="the build tree of a NatPy coverage=1 run")
    command.add_argument("--program", action="append", default=[], metavar="PROGRAM=PROFILES",
                         help="or: a test program and the directory of its raw profiles (repeatable)")
    command.add_argument("--headers", action="append", default=[], help="with --program: a directory of headers to measure")
    command.add_argument("--cxx", default="clang++", help="the compiler that built them")
    command.add_argument("--part", default="1/1", metavar="K/N", help="the part of the battery that ran (testing.md §9)")
    command.add_argument("--out", type=Path, required=True)
    for name in ("check", "update"):
        command = commands.add_parser(name)
        command.add_argument("measurements", nargs="*", type=Path)
        if name == "check":
            command.add_argument("--out", type=Path, default=Path("coverage"), help="where to write what `update` would")
    command = commands.add_parser("left", help="what a few fixtures leave uncovered, on top of a measurement")
    command.add_argument("measurement", type=Path, help="a whole battery's measurement.json")
    command.add_argument("--build", type=Path, default=Path("."), help="with --programs: the coverage=1 build tree")
    command.add_argument("--programs", type=Path, help="what run_tests.py --coverage-out wrote")
    command.add_argument("--file", default="*", help="glob of the sources to report")
    commands.add_parser("self-test")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.command == "self-test":
        self_test()
        return 0
    if args.command == "measure":
        if args.build:
            result = coverage_measure.measure_natpy(args.build.resolve(), root, args.cxx)
        else:
            programs = [(Path(p), sorted(Path(d).glob("*.profraw"))) for p, d in (a.split("=", 1) for a in args.program)]
            result = coverage_measure.measure_programs(programs, root, tuple(args.headers), args.cxx)
        result["part"] = [int(n) for n in args.part.split("/")]
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result), encoding="utf-8")
        return 0
    project = Project.load(root)
    if args.command == "left":
        return left(project, args.measurement, args.build, args.programs, args.file)
    return check(project, args.measurements, args.out) if args.command == "check" else update(project, args.measurements)


if __name__ == "__main__":
    sys.exit(main())
