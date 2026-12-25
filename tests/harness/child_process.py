"""Runs a child process under a limit that holds even when the child cannot be killed.

A child stuck inside the kernel (on macOS, a program that Rosetta never finishes translating) does not die. With
`subprocess.run(timeout=...)` it hangs the caller twice: starting it waits for its `exec`, which never ends and which the
timeout does not cover, and so does the wait after the kill.
"""
from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

# How long a killed child may take to go away. One that takes longer is left behind.
_KILL_GRACE_SECONDS = 10


def run_captured(argv: list[str], timeout: float | None = None, env: dict[str, str] | None = None,
                 cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Like `subprocess.run` with captured UTF-8 text. After `timeout` seconds it kills the child and raises
    `TimeoutExpired`, whose `stderr` says so when the child never started or outlived the kill."""
    deadline = None if timeout is None else time.monotonic() + timeout
    process = _start(argv, timeout, env, cwd)
    try:
        out, err = process.communicate(timeout=None if deadline is None else max(0.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired as expired:
        process.kill()
        try:
            out, err = process.communicate(timeout=_KILL_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            out, err = _text(expired.stdout), f"process {process.pid} is still there after being killed: {argv[0]}\n"
        raise subprocess.TimeoutExpired(argv, timeout or 0, out, err) from None
    except BaseException:
        process.kill()
        raise
    return subprocess.CompletedProcess(argv, process.returncode, out, err)


def _start(argv: list[str], timeout: float | None, env: dict[str, str] | None, cwd: Path | None) -> subprocess.Popen:
    """Starts the child from a thread, which is left behind when the start does not return in time."""
    started: list[subprocess.Popen] = []
    failed: list[BaseException] = []

    def start() -> None:
        try:
            started.append(subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                            encoding="utf-8", errors="replace", env=env, cwd=cwd))
        except BaseException as error:  # raised below, in the caller's thread
            failed.append(error)

    thread = threading.Thread(target=start, daemon=True)
    thread.start()
    thread.join(timeout)
    if failed:
        raise failed[0]
    if not started:
        raise subprocess.TimeoutExpired(argv, timeout or 0, "", f"the system never started {argv[0]}\n")
    return started[0]


def _text(output: bytes | str | None) -> str:
    return output.decode("utf-8", "replace") if isinstance(output, bytes) else output or ""
