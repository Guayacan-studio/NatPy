# The library of test_shared_host_e2e.py, driven by C and C++ hosts through its entry points (shared-libraries.md §3d):
# its initialization prints once however many hosts start it, and its program body churns the collector.
from __future__ import annotations

import sys

def _announce() -> int:
    print("hostlib initialized")
    return 41


BASE: int = _announce()


class Node:
    other: Node | None
    payload: list[int]

    def __init__(self) -> None:
        self.other = None
        self.payload = [1, 2, 3]


def add(a: int, b: int) -> int:
    return a + b


def answer() -> int:
    return BASE + 1


def churn(count: int) -> int:
    total = 0
    for _ in range(count):
        first = Node()
        second = Node()
        first.other = second
        second.other = first
        total += len(first.payload)
    return total


def __main__() -> int:
    print("main", sys.argv[1:], answer(), churn(20000))
    return 3
