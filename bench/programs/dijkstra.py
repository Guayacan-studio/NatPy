# Dijkstra over a grid: a heap of tuples, dicts and sets with tuple keys.
from __future__ import annotations

import time


type Entry = tuple[int, int, int]


def push(heap: list[Entry], entry: Entry) -> None:
    heap.append(entry)
    at = len(heap) - 1
    while at > 0:
        parent = (at - 1) // 2
        if heap[parent] <= entry:
            break
        heap[at] = heap[parent]
        at = parent
    heap[at] = entry


def pop(heap: list[Entry]) -> Entry:
    last = heap.pop()
    if not heap:
        return last
    top = heap[0]
    at = 0
    while 2 * at + 1 < len(heap):
        child = 2 * at + 1
        if child + 1 < len(heap) and heap[child + 1] < heap[child]:
            child += 1
        if last <= heap[child]:
            break
        heap[at] = heap[child]
        at = child
    heap[at] = last
    return top


def neighbours(x: int, y: int, n: int) -> list[tuple[int, int]]:
    around = [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    return [(a, b) for a, b in around if 0 <= a < n and 0 <= b < n]


def shortest(n: int) -> int:
    start = (0, 0)
    goal = (n - 1, n - 1)
    best: dict[tuple[int, int], int] = {start: 0}
    done: set[tuple[int, int]] = set()
    heap: list[Entry] = [(0, 0, 0)]
    while heap:
        cost, x, y = pop(heap)
        here = (x, y)
        if here == goal:
            return cost
        if here in done:
            continue
        done.add(here)
        for step in neighbours(x, y, n):
            a, b = step
            total = cost + (a * 7 + b * 13) % 10 + 1
            known = best.get(step)
            if known is None or total < known:
                best[step] = total
                push(heap, (total, a, b))
    return -1


def run(n: int) -> int:
    return sum(shortest(n + i) for i in range(4))


def __main__() -> int:
    start = time.perf_counter()
    result = run(200)
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
