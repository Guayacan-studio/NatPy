# The program test_program_exit_e2e.py runs: its first argument picks how `__main__` ends.
from __future__ import annotations

import atexit
import sys


class ExitError(Exception):
    pass


def _goodbye() -> None:
    print("atexit ran")


def __main__() -> int:
    atexit.register(_goodbye)
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    print("mode " + mode)
    if mode == "raise":
        try:
            raise ValueError("first")
        except ValueError:
            raise ExitError("escaped")
    if mode == "index":
        items: list[int] = []
        return items[2]
    if mode == "exit":
        sys.exit(3)
    return 0
