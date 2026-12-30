# The program `scons android_smoke` compiles for each Android ABI and backend and runs (builder/packaging_support.py): what
# an Android build can get wrong without failing to compile -- exceptions, thread-locals, the collector over the
# system's own allocator, whose arm64 pointers are tagged, the process's own threads and files.
from __future__ import annotations

import os
import platform
import sys
import threading
import time
import zlib
from dataclasses import dataclass
from io import open
from typing import Iterator


class Refused(Exception):
    pass


@dataclass
class Node:
    value: int
    next: Node | None = None


def ring(length: int) -> int:
    first = Node(0)
    last = first
    for i in range(1, length):
        last.next = Node(i)
        following = last.next
        assert following is not None
        last = following
    last.next = first       # a cycle: garbage as soon as this returns, which only the collector frees
    return first.value + last.value


def unwinding() -> list[str]:
    trail: list[str] = []
    try:
        try:
            raise Refused("refused")
        finally:
            trail.append("finally")
    except Refused as error:
        trail.append(str(error))
    try:
        [1, 2, 3][7]
    except IndexError:
        trail.append("index")
    try:
        int("x")
    except ValueError:
        trail.append("value")
    return trail


def squares(limit: int) -> Iterator[int]:
    for n in range(limit):
        yield n * n


class Worker(threading.Thread):
    lock: threading.Lock
    results: list[int]

    def __init__(self, lock: threading.Lock, results: list[int]) -> None:
        super().__init__()
        self.lock = lock
        self.results = results

    def run(self) -> None:
        total = 0
        for i in range(200):
            words = [str(i + n) for n in range(200)]
            total += len("".join(words)) + ring(20)
        with self.lock:
            self.results.append(total)


def check() -> None:
    assert sys.platform == "android" and platform.system() == "Android"
    assert unwinding() == ["finally", "refused", "index", "value"]
    assert sum(squares(10)) == 285
    assert f"{3.14159:.2f}|{0.1}|{1e300}" == "3.14|0.1|1e+300"
    assert float("2.5e-3") == 0.0025

    results: list[int] = []
    lock = threading.Lock()
    workers = [Worker(lock, results) for _ in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert len(results) == 4 and len(set(results)) == 1

    packed = zlib.compress(b"the quick brown fox " * 4096)
    assert zlib.decompress(packed) == b"the quick brown fox " * 4096

    with open("smoke.txt", "w", encoding="utf-8") as handle:
        handle.write("line\n")
    with open("smoke.txt", encoding="utf-8") as handle:
        assert handle.read() == "line\n"
    os.remove("smoke.txt")
    assert time.time() > 1.7e9


def __main__() -> int:
    check()
    print("android smoke: ok")
    return 0
