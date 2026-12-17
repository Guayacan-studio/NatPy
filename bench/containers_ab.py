# Container-method micro-benchmark: named-method calls on the final builtin containers
# (collections.md §4a), the calls a final class lets the C++ compiler devirtualize and inline.
# See bench/run_containers_ab.sh.
from __future__ import annotations

import time
from collections import OrderedDict


def list_methods(n: int) -> int:
    xs: list[int] = []
    for i in range(n):
        xs.append(i)
        if i % 3 == 0:
            xs.pop()
    ys: list[int] = []
    for _ in range(4):
        ys.extend(xs)
    total = 0
    while len(ys) > 0:
        total += ys.pop()
    xs.insert(0, total)
    return xs.count(0) + len(xs) + xs.index(total)


def set_methods(n: int) -> int:
    s: set[int] = set()
    for i in range(n):
        s.add(i % 4096)
        if i % 5 == 0:
            s.discard(i % 1024)
    hits = 0
    for i in range(n):
        if i in s:
            hits += 1
    return hits + len(s)


def dict_methods(n: int) -> int:
    d: dict[int, int] = {}
    for i in range(n):
        k = i % 4096
        d[k] = d.get(k, 0) + 1
        d.setdefault(k + 4096, i)
    extra: dict[int, int] = {}
    for i in range(1024):
        extra[i] = i
    for _ in range(64):
        d.update(extra)
    total = 0
    for k in d.keys():
        total += d.get(k, 0)
    return total


def ordered_dict_methods(n: int) -> int:
    od: OrderedDict[int, int] = OrderedDict()
    for i in range(n):
        k = i % 2048
        od[k] = od.get(k, 0) + i
    total = 0
    for k in od.keys():
        total += od[k]
    return total


def __main__() -> int:
    n = 2000000
    acc = 0
    spent = [0.0, 0.0, 0.0, 0.0]
    for _ in range(5):
        t0 = time.perf_counter()
        acc += list_methods(n)
        t1 = time.perf_counter()
        acc += set_methods(n)
        t2 = time.perf_counter()
        acc += dict_methods(n)
        t3 = time.perf_counter()
        acc += ordered_dict_methods(n)
        t4 = time.perf_counter()
        spent[0] += t1 - t0
        spent[1] += t2 - t1
        spent[2] += t3 - t2
        spent[3] += t4 - t3
    print(acc)
    print(f"list {spent[0]:.3f}s  set {spent[1]:.3f}s  dict {spent[2]:.3f}s  OrderedDict {spent[3]:.3f}s")
    return 0
