#!/usr/bin/env python3
"""Regression test for fuzz_frontend.py's timeout-retry logic (no real `natpy` needed).

Background: a real Windows CI run (natpy PR #44, build #2) reported 4 mutants
as "timed out (possible hang in the front end)" in the same concurrent batch.
Rerunning the exact same seed+index+mutation-count mutants afterward -- both on
macOS and on a fresh Windows/MSVC build of the same commit, sequentially and
via the identical `fuzz_frontend.py --seed ...` invocation -- reproduced 0
crashes: every one of the 4 finished in ~1s alone. A stress test on the same
Windows worker (32 concurrent `natpy --check` invocations on an 8-logical-CPU
machine) reproduced spurious 15s+ timeouts on processes that take ~1-2s
standalone, confirming the mechanism: `--jobs` defaults to `os.cpu_count()`,
and a mutant scheduled behind enough CPU-bound siblings on a loaded/virtualized
worker can exceed `--timeout` with no compiler bug involved at all.

The fix (see `main()`'s `pending_timeouts` handling) gives every mutant that
times out during the concurrent pass exactly one retry, run strictly serially
after the whole pool has drained -- uncontended by definition -- before it is
trusted as a genuine hang. This test exercises that retry path end to end via
`main()` (not by re-deriving the logic), using a tiny fake "natpy" stub (a
real subprocess, so this covers the actual `run_natpy()`/`ThreadPoolExecutor`
codepath) instead of a real compiler build:

1. A mutant that times out once, then finishes fast when rerun alone, must
   still count as OK, not CRASH -- this is the exact shape of the false
   positive that motivated the fix.
2. A mutant that also times out on the isolated retry must still be reported
   as CRASH -- the retry must not blanket-launder every real hang.

Uses only the standard library, matching fuzz_frontend.py's own convention.
Run directly: `python3 tests/fuzz/test_retry_after_timeout.py`.
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

FUZZ_DIR = Path(__file__).resolve().parent
REPO_ROOT = FUZZ_DIR.parent.parent
FUZZ_SCRIPT = FUZZ_DIR / "fuzz_frontend.py"
REAL_CORPUS_DIR = REPO_ROOT / "tests" / "cases"

# The fake "natpy": a real Python script, invoked as the direct executable
# (POSIX shebang) so it goes through the exact same `subprocess.run([natpy,
# ...])` codepath a real compiler binary would -- this dev-only self-test
# doesn't need to run on Windows, unlike the compiler itself.
_STUB_SOURCE = """\
#!/usr/bin/env python3
import os, sys, time
counter_file = os.environ["FAKE_NATPY_COUNTER_FILE"]
mode = os.environ["FAKE_NATPY_MODE"]
try:
    with open(counter_file) as f:
        n = int(f.read().strip() or "0")
except FileNotFoundError:
    n = 0
with open(counter_file, "w") as f:
    f.write(str(n + 1))
# call 0 is the concurrent-pass attempt; call 1+ is the isolated retry.
if mode == "flaky" and n == 0:
    time.sleep(999)
elif mode == "genuine_hang":
    time.sleep(999)
else:
    sys.stdout.write('{"schema_version":1,"type":"timing","parse_ms":0,"compile_ms":0,"link_ms":0}\\n')
    sys.exit(0)
"""


def _write_stub(dir_path: Path) -> Path:
    stub_path = dir_path / "fake_natpy.py"
    stub_path.write_text(_STUB_SOURCE, encoding="utf-8")
    stub_path.chmod(stub_path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return stub_path


def _run_fuzz(stub_path: Path, counter_file: Path, mode: str) -> subprocess.CompletedProcess:
    counter_file.write_text("0", encoding="utf-8")
    env = dict(os.environ)
    env["FAKE_NATPY_COUNTER_FILE"] = str(counter_file)
    env["FAKE_NATPY_MODE"] = mode
    argv = [
        sys.executable, str(FUZZ_SCRIPT),
        "--natpy", str(stub_path),
        "-n", "1", "--jobs", "1", "--seed", "12345",
        "--timeout", "0.3",
        "--corpus-dir", str(REAL_CORPUS_DIR),
        "--quiet",
    ]
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=30)


def test_timeout_under_contention_is_not_a_crash() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        stub_path = _write_stub(tmp_path)
        counter_file = tmp_path / "counter.txt"
        result = _run_fuzz(stub_path, counter_file, "flaky")
        assert result.returncode == 0, (
            f"expected exit 0 (no crash) for a mutant that only times out once under "
            f"contention, got {result.returncode}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
        assert "1 ok, 0 crash" in result.stdout, f"expected the retry to resolve OK:\n{result.stdout}"
        assert "clean when rerun alone" in result.stdout, (
            f"expected the retry-succeeded note in output:\n{result.stdout}"
        )
        assert int(counter_file.read_text().strip()) == 2, "expected exactly one retry (2 total invocations)"


def test_genuine_hang_is_still_a_crash() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        stub_path = _write_stub(tmp_path)
        counter_file = tmp_path / "counter.txt"
        result = _run_fuzz(stub_path, counter_file, "genuine_hang")
        assert result.returncode == 1, (
            f"expected exit 1 (crash reported) for a mutant that hangs even in isolation, "
            f"got {result.returncode}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
        assert "1 crash" in result.stdout, f"expected the crash tally to be 1:\n{result.stdout}"
        assert "timed out" in result.stdout, f"expected a timeout verdict:\n{result.stdout}"


def main() -> int:
    tests = [test_timeout_under_contention_is_not_a_crash, test_genuine_hang_is_still_a_crash]
    for t in tests:
        t()
        print(f"PASS {t.__name__}")
    print(f"\n{len(tests)} passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
