# Generators, closures and exceptions.
from __future__ import annotations

import time
from collections.abc import Callable, Iterator


def numbers(n: int) -> Iterator[int]:
    for i in range(n):
        yield i * 7 % 1000


def mapped(source: Iterator[int], f: Callable[[int], int]) -> Iterator[int]:
    for x in source:
        yield f(x)


def batches(source: Iterator[int], size: int) -> Iterator[list[int]]:
    batch: list[int] = []
    for x in source:
        batch.append(x)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def parse(text: str) -> int:
    if text == "":
        raise ValueError("empty")
    return int(text)


def run(n: int) -> str:
    shift = 3
    total = 0
    for batch in batches(mapped(numbers(n), lambda x: x * 2 + shift), 16):
        total += sum(batch) - min(batch)
    failures = 0
    for i in range(n // 50):
        try:
            total += parse("" if i % 4 == 0 else str(i))
        except ValueError:
            failures += 1
    return f"{total} {failures}"


def __main__() -> int:
    start = time.perf_counter()
    result = run(2000000)
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
