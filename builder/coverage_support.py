from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

"""What `coverage=1` adds to the build: the flags that instrument natpy, a second stdlib whose programs are instrumented,
and where each run leaves its profile. tools/coverage_measure.py reads them (docs/04-compiler-internals/testing.md
section 11.4)."""

# Written into a run's profile directory once the run passed: a failed or interrupted one covers less than the battery.
COMPLETE_STAMP = "complete"

# Processes that share one profile file merge into it under a lock, so a few files are shared by all of them.
_PROFILE_FILE = "%4m.profraw"


def compile_flags(profile_dir: Path) -> list[str]:
    # Counts are read as differences of counters, so an increment lost between threads could turn a side of a condition
    # into "never seen": the counters are atomic. -O1 costs no precision (the front end places the counters) and pays
    # for the instrumentation.
    return ["-O1", *link_flags(profile_dir), "-fcoverage-mapping", "-fprofile-update=atomic"]


def link_flags(profile_dir: Path) -> list[str]:
    # The default file is for runs outside the battery; the gate does not read it.
    return [f"-fprofile-instr-generate={(profile_dir / 'unattributed' / _PROFILE_FILE).as_posix()}"]


def program_flags() -> list[str]:
    """What instruments the C++ natpy emits and the runtime headers it includes."""
    return ["-fprofile-instr-generate", "-fcoverage-mapping", "-fprofile-update=atomic"]


def stdlib_flags() -> list[str]:
    """natpy's arguments for the instrumented stdlib. The bundle exports the flags, so a program that links it is
    instrumented without knowing."""
    compile_flags = " ".join(program_flags())
    return ["-O", "0", "--ccflags", compile_flags, "--export-ccflags", compile_flags,
            "--export-ldflags", "-fprofile-instr-generate"]


def begin_run(profile_dir: Path, name: str) -> dict[str, str]:
    """Empties the profile directory of the run `name` and returns the environment that sends the profiles there."""
    directory = profile_dir / "runs" / name
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True)
    return {"LLVM_PROFILE_FILE": str(directory / _PROFILE_FILE)}


def end_run(profile_dir: Path, name: str, natpy: Path | None) -> None:
    """Stamps the run as whole, with the digest of the natpy it ran, or none for a unit test."""
    digest = hashlib.sha256(natpy.read_bytes()).hexdigest() if natpy is not None else ""
    (profile_dir / "runs" / name / COMPLETE_STAMP).write_text(digest, encoding="utf-8")
