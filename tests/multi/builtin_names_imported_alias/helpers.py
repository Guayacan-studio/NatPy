from __future__ import annotations

SHARED: list[int] = [1, 2, 3]


def grow_to(xs: list[int]) -> int:
    for k in range(100000):
        xs.append(k)
    return 7


def five(xs: list[int]) -> int:
    return 5


def six(t: tuple[int, int, int]) -> int:
    return 6


def odd_range(n: int) -> list[int]:
    return [0, n + 1000, n + 100000]


def make(x: int) -> list[int]:
    return SHARED


def grow_shared() -> None:
    for k in range(100000):
        SHARED.append(k)
