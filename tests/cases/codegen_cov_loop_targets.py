# natpy-test: kind=case expect=run
# summary: `for` over ranges written in every way, `zip`, `enumerate`, dict views and narrowed values, with nested, list and
#   subscript targets, and a loop variable its body rebinds
# exercises: 03-semantics/control-flow.md
from __future__ import annotations

from collections.abc import Iterator
from typing import Final

from test_registry import ITestRegistry


STEPS: Final = (1, 2, 4)


def two(x: int) -> int:
    return x + 2


def ranges(n: int, t: tuple[int, int, int], u: tuple[int, ...], k: int) -> list[int]:
    out: list[int] = []
    for i in range(0, 5, True):
        out.append(i)
    for i in range(two(n)):
        out.append(i)
    for i in range(len(t)):
        out.append(t[i])
    for i in range(len(u)):
        out.append(u[i])
    for i in range(len(STEPS)):
        out.append(STEPS[i])
    i = 3
    for i in range(i, i + 3):
        out.append(i)
    for i in range(n, 0, -2):
        out.append(i)
    for i in range(0, n, k):
        out.append(i)
    for i in range(3):
        i += 5
        out.append(i)
    for _ in range(2):
        n += 1
    m = 0
    for m in range(n):
        if m == 2:
            break
    else:
        m = -1
    out.append(m)
    return out


def pairs(xs: list[int], ys: list[str] | None, d: dict[str, int] | None, ps: list[tuple[int, tuple[str, int]]]) -> str:
    out: list[str] = []
    if ys is not None:
        for x, y in zip(xs, ys):
            out.append(f"{x}{y}")
        for i, y in enumerate(ys, 1):
            out.append(f"{i}{y}")
        for i, y in enumerate(ys, start=len(xs)):
            out.append(f"{i}{y}")
        for y in ys:
            out.append(y)
    for [a, b] in zip(xs, xs):
        out.append(str(a + b))
    for (a, (s, b)) in ps:
        out.append(f"{a}{s}{b}")
    for a, xs[0] in enumerate([5, 6]):
        out.append(str(xs[0] + a))
    for i, (a, t) in enumerate(ps):
        out.append(f"{i}{a}{t}")
    if d is not None:
        for k, v in sorted(d.items()):
            out.append(f"{k}{v}")
        n = 0
        for k, v in d.items():
            n += v + len(k)
        for [k, v] in d.items():
            n += v
        for kv in d.items():
            n += kv[1]
        for k in d:
            n += len(k)
        for k in d.keys():
            n += d[k]
        for _, v in d.items():
            n += v
        for k, _ in d.items():
            n += 1
        out.append(str(n))
    return " ".join(out)


def flags(bs: list[bool], fs: list[float], word: str | None, raw: bytes | None) -> str:
    out: list[str] = []
    for b in bs:
        out.append("t" if b else "f")
    for f in fs:
        f += 1
        out.append(str(f))
    if word is not None:
        for c in word:
            out.append(c)
        for i, c in enumerate(word):
            out.append(f"{i}{c}")
    if raw is not None:
        for q in raw:
            out.append(str(q))
    for w in "ab", "cd":
        out.append(w)
    for w in ("x", "y"):
        out.append(w)
    for e in reversed([1, 2]):
        out.append(str(e))
    return "".join(out)


count: int = 0


def rebinding(xs: list[int]) -> int:
    global count
    s = 0
    for x in xs:
        global_bump()
        s += x * count
        count += 1
    return s


def global_bump() -> None:
    global count
    count += 10


def test_loop_targets() -> None:
    print(ranges(3, (7, 8, 9), (5, 6), 2))
    print(pairs([1, 2, 3], ["a", "b"], {"k": 1, "l": 2}, [(1, ("q", 2)), (3, ("r", 4))]))
    print(pairs([1, 2], None, None, []))
    print(flags([True, False], [0.5], "hi", b"A"), flags([], [], None, None))
    print(rebinding([1, 2, 3]))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_loop_targets, test_loop_targets.__name__)
