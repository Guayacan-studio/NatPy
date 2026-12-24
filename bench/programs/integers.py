# Bytes and integer arithmetic: a sieve, a checksum and a permutation search.
from __future__ import annotations

import time


def sieve(n: int) -> int:
    flags = bytearray(b"\x01") * (n + 1)
    flags[0] = 0
    flags[1] = 0
    i = 2
    while i * i <= n:
        if flags[i]:
            for j in range(i * i, n + 1, i):
                flags[j] = 0
        i += 1
    return sum(flags)


def adler(data: bytes) -> int:
    a = 1
    b = 0
    for value in data:
        a = (a + value) % 65521
        b = (b + a) % 65521
    return b * 65536 + a


def fannkuch(n: int) -> int:
    perm = list(range(n))
    count = [0] * n
    best = 0
    i = 0
    while i < n:
        if count[i] < i:
            k = 0 if i % 2 == 0 else count[i]
            perm[k], perm[i] = perm[i], perm[k]
            q = perm[:]
            flips = 0
            while q[0] != 0:
                q[: q[0] + 1] = q[q[0]::-1]
                flips += 1
            best = max(best, flips)
            count[i] += 1
            i = 0
        else:
            count[i] = 0
            i += 1
    return best


def run(n: int) -> str:
    data = bytes([i * 31 % 251 for i in range(n)])
    return f"{sieve(n)} {adler(data)} {fannkuch(8)}"


def __main__() -> int:
    start = time.perf_counter()
    result = run(2000000)
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
