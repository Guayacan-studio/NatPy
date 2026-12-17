"""Parse NatPy test directives.

Two fixture shapes exist (see docs/04-compiler-internals/testing.md):

* single-module fixtures under ``cases/`` and ``errors/`` carry a directive
  block of ``#`` comments;
* multi-module projects under ``multi/<name>/`` carry a ``natpy-test.toml``.

Both are parsed into a uniform :class:`Fixture`. This module is dependency-free
(a tiny TOML subset parser is included) so the harness runs on a bare Python 3.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

STAGES = ("parse", "check", "emit", "build", "run", "error")


@dataclass
class Fixture:
    name: str
    kind: str                       # "case" | "error" | "native-only"
    expect: str                     # one of STAGES
    entry: Path                     # the .py file whose top-level is the program
    main: str                       # entry module dotted name
    source_paths: list[Path]        # module search roots (-I)
    summary: str = ""
    exercises: list[str] = field(default_factory=list)
    expect_stdout: list[str] = field(default_factory=list)
    expect_error: Optional[str] = None
    # Every entry must appear in the diagnostics; `expect_error` is the first.
    expect_errors: list[str] = field(default_factory=list)
    error_stage: Optional[str] = None
    is_project: bool = False
    # A project fixture's `include-dirs`, passed as `--include-dir` (native headers next to the sources).
    include_dirs: list[Path] = field(default_factory=list)
    # `natpy-flags:` / `natpy-flags = [...]`: options every natpy invocation of the fixture gets (testing.md §2).
    natpy_flags: list[str] = field(default_factory=list)

    def stage_index(self) -> int:
        return STAGES.index(self.expect)


# --------------------------------------------------------------------------- #
# Single-module fixture headers
# --------------------------------------------------------------------------- #
def has_directive_header(path: Path) -> bool:
    """True iff the file carries a ``# natpy-test:`` directive line.

    Used by discovery to skip non-fixture support modules living alongside
    real fixtures in the same directory (e.g. ``tests/cases/test_registry.py``,
    the ITestRegistry module every ``cases/`` fixture imports) -- such a file
    has no ``__main__``/``test_discovery`` shape of its own and must never be
    parsed as a fixture.
    """
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s.startswith("#"):
            continue
        if s[1:].strip().startswith("natpy-test:"):
            return True
    return False


def parse_case_file(path: Path) -> Fixture:
    kind = "case"
    expect = "run"
    summary = ""
    exercises: list[str] = []
    stdout: list[str] = []
    expect_errors: list[str] = []
    error_stage: Optional[str] = None
    natpy_flags: list[str] = []

    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s.startswith("#"):
            continue
        body = s[1:].strip()
        if body.startswith("natpy-test:"):
            for tok in body[len("natpy-test:"):].split():
                key, _, val = tok.partition("=")
                if key == "kind":
                    kind = val
                elif key == "expect":
                    expect = val
                elif key == "error-stage":
                    error_stage = val
        elif body.startswith("summary:"):
            summary = body[len("summary:"):].strip()
        elif body.startswith("exercises:"):
            exercises = [e.strip() for e in body[len("exercises:"):].split(",") if e.strip()]
        elif body.startswith("expect-stdout:"):
            stdout.append(body[len("expect-stdout:"):].lstrip())
        elif body.startswith("expect-error:"):
            expect_errors.append(body[len("expect-error:"):].strip())
        elif body.startswith("natpy-flags:"):
            natpy_flags += body[len("natpy-flags:"):].split()

    return Fixture(
        name=path.stem,
        kind=kind,
        expect=expect,
        entry=path,
        main=path.stem,
        source_paths=[path.parent],
        summary=summary,
        exercises=exercises,
        expect_stdout=stdout,
        expect_error=expect_errors[0] if expect_errors else None,
        expect_errors=expect_errors,
        error_stage=error_stage,
        is_project=False,
        natpy_flags=natpy_flags,
    )


# --------------------------------------------------------------------------- #
# Multi-module project manifests (natpy-test.toml)
# --------------------------------------------------------------------------- #
def parse_project_file(toml_path: Path) -> Fixture:
    data = _parse_toml_subset(toml_path.read_text(encoding="utf-8"))
    project_dir = toml_path.parent
    main = str(data.get("main", "main"))
    raw_errors = data.get("expect-error")
    expect_errors = list(raw_errors) if isinstance(raw_errors, list) else ([raw_errors] if raw_errors else [])
    source_paths = [project_dir / p for p in data.get("source-paths", ["."])]
    entry = source_paths[0] / (main.replace(".", "/") + ".py")
    return Fixture(
        name=project_dir.name,
        kind=str(data.get("kind", "case")),
        expect=str(data.get("expect", "check")),
        entry=entry,
        main=main,
        source_paths=source_paths,
        summary=str(data.get("summary", "")),
        exercises=list(data.get("exercises", [])),
        expect_stdout=list(data.get("expect-stdout", [])),
        expect_error=expect_errors[0] if expect_errors else None,
        expect_errors=expect_errors,
        error_stage=data.get("error-stage"),
        is_project=True,
        include_dirs=[project_dir / p for p in data.get("include-dirs", [])],
        natpy_flags=[str(f) for f in data.get("natpy-flags", [])],
    )


# --------------------------------------------------------------------------- #
# Minimal TOML subset: key = "str" | true/false | int | ["a", "b"]
# --------------------------------------------------------------------------- #
def _parse_toml_subset(text: str) -> dict:
    out: dict = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        out[key.strip()] = _parse_value(val.strip())
    return out


def _parse_value(val: str):
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(p.strip()) for p in _split_top_commas(inner)]
    return _parse_scalar(val)


def _parse_scalar(val: str):
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        return val[1:-1]
    if val == "true":
        return True
    if val == "false":
        return False
    try:
        return int(val)
    except ValueError:
        return val


def _split_top_commas(s: str) -> list[str]:
    parts: list[str] = []
    buf = ""
    in_quote = False
    for ch in s:
        if ch == '"':
            in_quote = not in_quote
            buf += ch
        elif ch == "," and not in_quote:
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    if buf.strip():
        parts.append(buf)
    return parts
