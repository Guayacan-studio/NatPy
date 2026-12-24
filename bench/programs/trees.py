# Many small objects, allocated and dropped.
from __future__ import annotations

import time


class Tree:
    left: Tree | None
    right: Tree | None

    def __init__(self, left: Tree | None, right: Tree | None) -> None:
        self.left = left
        self.right = right

    def count(self) -> int:
        total = 1
        if self.left is not None:
            total += self.left.count()
        if self.right is not None:
            total += self.right.count()
        return total


def build(depth: int) -> Tree:
    if depth == 0:
        return Tree(None, None)
    return Tree(build(depth - 1), build(depth - 1))


def run(depth: int) -> int:
    kept = build(depth)
    total = 0
    for d in range(4, depth + 1, 4):
        for _ in range(1 << (depth - d + 4)):
            total += build(d).count()
    return total + kept.count()


def __main__() -> int:
    start = time.perf_counter()
    result = run(16)
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
