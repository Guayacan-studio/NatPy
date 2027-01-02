# natpy-test: kind=case expect=run
# summary: `await` wherever an expression may stand, with its operands in order, each once, and only where Python reaches it
# exercises: 03-semantics/async.md §4, §5
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import cast

from test_registry import ITestRegistry

log: list[str] = []


async def num(n: int) -> int:
    """`n`, after one turn of the loop for an odd one."""
    log.append(f"num {n}")
    if n % 2 == 1:
        await asyncio.sleep(0)
    return n


def now(n: int) -> int:
    log.append(f"now {n}")
    return n


async def text(s: str) -> str:
    await asyncio.sleep(0)
    return s


async def maybe(s: str | None) -> str | None:
    await asyncio.sleep(0)
    return s


async def yes(b: bool) -> bool:
    log.append(f"yes {b}")
    await asyncio.sleep(0)
    return b


async def numbers(*ns: int) -> list[int]:
    await asyncio.sleep(0)
    return [n for n in ns]


def taken() -> list[str]:
    out = log[:]
    log.clear()
    return out


@dataclass
class Box:
    n: int
    items: list[int]

    async def get(self) -> int:
        await asyncio.sleep(0)
        return self.n

    def plus(self, a: int, b: int = 10, *, c: int = 100) -> int:
        return self.n + a + b + c


async def box(n: int) -> Box:
    await asyncio.sleep(0)
    return Box(n, [n, n + 1, n + 2])


def add3(a: int, b: int, c: int) -> int:
    return a * 100 + b * 10 + c


def total(*ns: int) -> int:
    return sum(ns)


async def arithmetic() -> None:
    assert await num(1) + await num(2) * await num(3) == 7
    assert taken() == ["num 1", "num 2", "num 3"]
    assert now(1) - await num(3) + now(2) == 0
    assert taken() == ["now 1", "num 3", "now 2"]
    assert -(await num(3)) == -3
    assert (await num(7)) // (await num(2)) == 3 and (await num(7)) % 4 == 3
    assert 2 ** await num(5) == 32
    assert (await num(5)) / (await num(2)) == 2.5
    assert (await num(6) | await num(1)) == 7
    x = 10
    x += await num(5)
    x *= await num(2)
    assert x == 30
    b = Box(1, [1, 2, 3])
    b.n += await num(4)
    b.items[await num(1)] += await num(7)
    b.items[0] = await num(9)
    assert b == Box(5, [9, 9, 3])
    taken()


async def reads_before() -> None:
    # The left operand is read before the other side runs.
    b = Box(1, [1])

    async def change() -> int:
        b.n = 50
        await asyncio.sleep(0)
        return 1

    assert b.n + await change() == 2
    b.n = 1
    b.n += await change()
    assert b.n == 2


async def conditions() -> None:
    taken()
    assert not (await yes(False) and await yes(True))
    assert taken() == ["yes False"]
    assert await yes(True) or await yes(False)
    assert taken() == ["yes True"]
    assert (await yes(False) or await num(4)) == 4
    assert taken() == ["yes False", "num 4"]
    n = await num(1) if await yes(True) else await num(2)
    assert n == 1 and taken() == ["yes True", "num 1"]
    n = (await num(1)) + 1 if n > 5 else now(3) + (await num(2))
    assert n == 5 and taken() == ["now 3", "num 2"]
    assert 1 < await num(2) < await num(3)
    assert not 5 < await num(2) < await num(3)
    assert taken() == ["num 2", "num 3", "num 2"]
    assert await num(2) in [await num(1), await num(2)]
    assert await num(5) not in {await num(1)}
    taken()
    if await yes(False):
        assert False
    elif await yes(True) and now(1) == 1:
        pass
    else:
        assert False
    assert taken() == ["yes False", "yes True", "now 1"]
    assert (await maybe(None) or "none") == "none" and (await maybe("x") or "none") == "x"
    s = await maybe("abc")
    assert s is not None and len(s) == 3
    assert await maybe(None) is None
    a = 3
    assert a > 2 and (a := await num(7)) == 7 and a == 7
    assert (a if a < 5 else await num(8)) == 8
    taken()


async def loops() -> None:
    i = 0
    while await num(i) < 4:
        i += 1
        if i == 2:
            continue
    else:
        i += 100
    assert i == 104
    left = 3
    while left and await yes(left > 0):
        left -= 1
    assert left == 0
    seen = 0
    for n in await numbers(1, 2, 3):
        seen = seen * 10 + n + await num(0)
    assert seen == 123
    for n, c in zip(await numbers(1, 2), await text("ab")):
        seen += n + len(c)
    assert seen == 128
    for n in range(await num(2), await num(5)):
        seen += n
    assert seen == 137
    while (n := await num(seen)) > 135:
        seen -= 1
    assert n == 135
    taken()


async def calls() -> None:
    assert add3(await num(1), now(2), await num(3)) == 123
    assert taken() == ["num 1", "now 2", "num 3"]
    assert add3(now(1), c=await num(2), b=await num(3)) == 132
    assert taken() == ["now 1", "num 2", "num 3"]
    b = Box(1, [])
    assert b.plus(await num(1)) == 112
    assert b.plus(await num(1), c=await num(2)) == 14
    assert (await box(3)).plus(await num(1), 1, c=0) == 5
    assert (await box(3)).n + await (await box(4)).get() == 7
    assert total(await num(1), *await numbers(2, 3), await num(4)) == 10
    assert await num(await num(await num(3))) == 3
    assert max(await num(3), await num(4)) == 4 and len(await text("four")) == 4
    assert abs(await num(-3)) == 3 and int(await text("12")) == 12 and str(await num(5)) == "5"
    assert (await text("a,b")).split(",") == ["a", "b"]
    assert ",".join([await text("a"), await text("b")]) == "a,b"
    assert sorted(await numbers(3, 1, 2)) == [1, 2, 3]
    assert isinstance(await box(1), Box)
    print(await num(1), await text("t"), sep=await text("-"))
    f = lambda q: q + 1
    assert f(await num(1)) == 2
    taken()


async def displays() -> None:
    assert [await num(1), now(2), await num(3)] == [1, 2, 3]
    assert taken() == ["num 1", "now 2", "num 3"]
    assert (await num(1), await text("b")) == (1, "b")
    d = {await text("a"): await num(1), "b": now(2)}
    assert d == {"a": 1, "b": 2}
    assert {await num(1), await num(1)} == {1}
    assert [0, *await numbers(1, 2), await num(3)] == [0, 1, 2, 3]
    assert {**d, "c": await num(3)} == {"a": 1, "b": 2, "c": 3}
    floats: list[float] = [await num(1), 2.5]
    assert floats == [1.0, 2.5]
    nested = [[await num(1)], [await num(2), await num(3)]]
    assert nested == [[1], [2, 3]]
    assert f"{await num(1)}:{await text('x'):>3}:{now(2)}" == "1:  x:2"
    assert f"{await num(3):0{await num(4)}d}" == "0003"
    a, b = await num(1), await num(2)
    a, b = b, await num(a)
    assert (a, b) == (2, 1)
    (c, e), g = (await num(1), 2), await num(3)
    assert (c, e, g) == (1, 2, 3)
    taken()


async def subscripts() -> None:
    xs = [10, 20, 30, 40]
    assert xs[await num(1)] == 20 and (await numbers(5, 6))[1] == 6
    assert xs[await num(1):await num(3)] == [20, 30]
    assert (await text("hello"))[await num(1):] == "ello"
    xs[await num(0)] = await num(1)
    assert xs == [1, 20, 30, 40]
    taken()
    xs[now(1)] = await num(2)  # the value first
    assert taken() == ["num 2", "now 1"]
    del xs[await num(0)]
    assert xs == [2, 30, 40]
    d: dict[str, int] = {}
    d[await text("k")] = await num(1)
    d[await text("k")] += 1
    assert d == {"k": 2} and d.get(await text("z"), await num(9)) == 9
    b = await box(1)
    b.items[1:] = await numbers(7)
    assert b.items == [1, 7]
    taken()


async def comprehensions() -> None:
    assert [await num(i) for i in range(4)] == [0, 1, 2, 3]
    assert [i for i in range(6) if await num(i) > 3] == [4, 5]
    assert {await num(i): await text("x" * i) for i in range(3)} == {0: "", 1: "x", 2: "xx"}
    assert {await num(i) % 2 for i in range(4)} == {0, 1}
    assert [x * y for x in await numbers(1, 2) for y in await numbers(x, 10)] == [1, 10, 4, 20]
    assert [[await num(j) for j in range(i)] for i in range(3)] == [[], [0], [0, 1]]
    assert sum([await num(i) for i in range(4)]) == 6
    assert [await num(1) if i else now(5) for i in range(2)] == [5, 1]
    assert len([x for x in [await num(1), 2] if x > 1]) == 1
    b = await box(2)
    assert [b.n + x + await b.get() for x in b.items] == [6, 7, 8]
    taken()


async def statements() -> None:
    assert await yes(True), await text("unused")
    try:
        assert await yes(False), await text("message")
    except AssertionError as e:
        assert str(e) == "message"
    try:
        raise ValueError(await text("raised"))
    except ValueError as e:
        assert str(e) == "raised"
    match await num(3):
        case n if await num(n) > 5:
            assert False
        case 3 as n:
            assert n == 3
        case _:
            assert False
    match (await num(1), await text("b")):
        case (1, s):
            assert s == "b"
        case _:
            assert False
    x: int = await num(3)
    y: float = await num(3)
    o: object = await num(3)
    z: int | None = await num(3)
    assert str(x) == "3" and y == 3.0 and str(o) == "3" and z == 3
    await num(1)
    (await box(1)).items.append(await num(2))
    none = await asyncio.sleep(0)
    assert none is None and str(await asyncio.sleep(0)) == "None"
    taken()


async def give(n: int) -> int:
    return (await num(n)) + 1 if n else await num(9)


async def give_bool(n: int) -> bool:
    return await num(n) == 1 or await num(n) == 3


async def give_tuple() -> tuple[int, str]:
    return await num(1), await text("t")


async def give_none() -> None:
    return await asyncio.sleep(0)


async def returns() -> None:
    assert await give(0) == 9 and await give(3) == 4
    assert await give_bool(3) and not await give_bool(2)
    assert await give_tuple() == (1, "t")
    await give_none()
    taken()


def either(o: object, n: int) -> object:
    return o


async def as_object(o: object) -> object:
    return o


async def all_positive(n: int) -> bool:
    return all(x > 0 for x in await numbers(1, n))


async def any_equal(n: int) -> bool:
    return any(x == y for x in await numbers(1, n) for y in range(3))


async def same[T](v: T) -> T:
    return v


async def converted() -> None:
    """Operands that wait, of a value its slot converts where it is not evaluated first."""
    b = await yes(True)
    o: object = ("a" if await yes(False) else await text("b"),)
    assert str(o) == "('b',)"
    assert b and cast(int, either(await as_object(1), await num(2))) == 1
    xs: list[object | None] = [None if not b else await maybe("m"), b and await maybe(None)]
    assert str(xs) == "['m', None]"
    assert await all_positive(1) and not await all_positive(-1) and await any_equal(1) and await any_equal(5)
    assert b and all(x > 0 for x in await numbers(1, 2)) and not (b and any(x > 5 for x in await numbers(1)))
    n, s = await asyncio.gather(text("t"), maybe(None))
    assert n.upper() == "T" and s is None
    items: list[int | None] = await same([1, 2])
    items.append(None)
    by_name: dict[str, list[int | None]] = await same({"a": [3]})
    by_name["a"].append(None)
    assert str(items) == "[1, 2, None]" and str(by_name) == "{'a': [3, None]}"
    taken()


async def everything() -> None:
    await converted()
    await arithmetic()
    await reads_before()
    await conditions()
    await loops()
    await calls()
    await displays()
    await subscripts()
    await comprehensions()
    await statements()
    await returns()


def test_positions() -> None:
    asyncio.run(everything())


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_positions, test_positions.__name__)
