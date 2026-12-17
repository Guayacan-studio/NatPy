# A library of test_shared_host_e2e.py whose initialization raises: its entry function and init report the failure,
# and from then on every NatPy library of the process refuses to start (shared-libraries.md §3b, §3d).
from __future__ import annotations


def _start() -> int:
    raise ValueError("hostfail cannot start")


VALUE: int = _start()


def value() -> int:
    return VALUE


def __main__() -> int:
    return value()
