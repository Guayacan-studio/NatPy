# Splitting text, counting in a dict and sorting by a key.
from __future__ import annotations

import time

WORDS: list[str] = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta", "iota", "kappa", "Lambda", "Mu"]


def text(lines: int) -> str:
    out: list[str] = []
    state = 42
    for _ in range(lines):
        line: list[str] = []
        for _ in range(8):
            state = (state * 1103515245 + 12345) % 2147483648
            word = WORDS[state // 65536 % len(WORDS)]
            line.append(f"{word}{state // 1024 % 97}")
        out.append(" ".join(line))
    return "\n".join(out)


def count(source: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in source.splitlines():
        for word in line.strip().split(" "):
            key = word.lower()
            counts[key] = counts.get(key, 0) + 1
    return counts


def run(lines: int) -> str:
    counts = count(text(lines))
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    return ", ".join(f"{word}={n}" for word, n in top)


def __main__() -> int:
    start = time.perf_counter()
    result = run(100000)
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
