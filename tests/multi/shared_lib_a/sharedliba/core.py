# Library A of test_library_bundle_shared_e2e.py: classes, a generic, an exception, a module variable, finalizers and a
# thread, all of which the consumer reaches across shared-library boundaries (shared-libraries.md).
from __future__ import annotations

import threading

counter: list[int] = [0]
finalized: list[str] = []


class LibError(Exception):
    pass


class Base:
    def name(self) -> str:
        return "base"

    @staticmethod
    def kind() -> str:
        return "plain"

    def describe(self) -> str:
        return self.kind() + " " + self.name()


class Box[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item


class Node:
    label: str
    other: Node | None

    def __init__(self, label: str) -> None:
        self.label = label
        self.other = None

    def __del__(self) -> None:
        finalized.append(self.label)


def fail(message: str) -> None:
    raise LibError(message)


def make_box(value: int) -> Box[int]:
    return Box[int](value)


def bump() -> int:
    counter[0] += 1
    return counter[0]


def start_worker(results: list[int]) -> threading.Thread:
    worker = threading.Thread(target=lambda: results.append(7))
    worker.start()
    return worker
