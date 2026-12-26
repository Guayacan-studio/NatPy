from __future__ import annotations

import array


def reads(xs: list[int], a: array.array[int]) -> int:
    t = 0
    for i in range(len(xs)):
        t += a[i] * xs[i]
    return t


def writes(xs: list[int], a: array.array[int]) -> int:
    t = 0
    for i in range(3):
        a[i] = xs[i]
        t += len(a) + xs[i]
    return t


def __main__() -> int:
    xs = [1, 2, 3]
    a = array.Row([4, 5, 6])
    array.GROWS.append(xs)
    print(reads(xs, a), len(xs))
    print(writes(xs, a), a.items, len(xs))
    return 0
