# Nested lists of floats, built by comprehensions and read by index.
from __future__ import annotations

import time


def matrix(n: int, seed: float) -> list[list[float]]:
    return [[seed * (i - j) * (i + j) for j in range(n)] for i in range(n)]


def multiply(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    columns = [[row[j] for row in b] for j in range(len(b[0]))]
    return [[sum(x * y for x, y in zip(row, column)) for column in columns] for row in a]


def multiply_indexed(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    n = len(a)
    out = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            total = 0.0
            for k in range(n):
                total += a[i][k] * b[k][j]
            out[i][j] = total
    return out


def run(n: int) -> str:
    a = matrix(n, 1.0 / n)
    b = matrix(n, 2.0 / n)
    c = multiply(a, b)
    d = multiply_indexed(a, b)
    return f"{c[n // 2][n // 2]:.6e} {max(abs(x - y) for p, q in zip(c, d) for x, y in zip(p, q)) < 1e-3}"


def __main__() -> int:
    start = time.perf_counter()
    result = run(220)
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
