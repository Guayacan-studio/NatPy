# natpy-test: kind=case expect=run
# summary: an `await` in the operand of `and`/`or`, in an arm of a conditional expression and in a comparison chain -- in
#   place where nothing has to run ahead of it there, and after what stands to its left where something has
# exercises: 03-semantics/async.md §5
from __future__ import annotations

import asyncio
import copy
from dataclasses import dataclass, replace

from test_registry import ITestRegistry

log: list[str] = []


class Account:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    async def deposit(self, by: int) -> int:
        await asyncio.sleep(0)
        self.n += by
        log.append(f"d{by}")
        return self.n

    async def same(self, other: Account) -> Account:
        await asyncio.sleep(0)
        return other if other.n > self.n else self

    def total(self) -> int:
        log.append("t")
        return self.n


@dataclass
class Point:
    x: int
    y: int = 2


async def give[T](x: T) -> T:
    await asyncio.sleep(0)
    return x


async def maybe(n: int) -> int | None:
    await asyncio.sleep(0)
    return n if n > 0 else None


def twice(n: int) -> int:
    return n * 2


async def in_place(a: Account, total: int, c: bool) -> list[str]:
    out: list[str] = []
    if total > 3 and await a.deposit(1) > 0:
        out.append("if")
    if c or 5 < await give(6) or not await give(False):
        out.append("or")
    while c and await a.deposit(1) + 1 < 9:
        out.append("while")
    x = 2 * await give(3) if c else -await give(4)
    out.append(str(x))
    y = twice(await give(5)) if c else twice(twice(await give(1)))
    out.append(str(y))
    out.append("s" + await give("t") if c else "")
    out.append(str(c and (await a.same(a)).n > 2))
    out.append(str(1 < total < await give(100)))
    return out


async def in_statements(a: Account, c: bool) -> list[str]:
    out: list[str] = []
    if c and a.n < await a.deposit(10):
        out.append("read before the wait")
    if not c or a.total() < await a.deposit(10) or c:
        out.append("called before the wait")
    if c and await give(1) + await give(2) == 3 and a.n != await a.deposit(1):
        out.append("two waits")
    while c and a.n < await a.deposit(1) and a.n < 50:
        pass
    if c and a.n < await a.deposit(1) and len(out) > 0 and a.n == await a.deposit(0):
        out.append("waits apart")
    out.append(str(a.n))
    x = a.n + await a.deposit(5) if c else 0
    out.append(str(x))
    y = [a.n, await a.deposit(1), a.n] if c else []
    out.append(str(y))
    z = await maybe(0) or await maybe(3) or await give(7)
    out.append(str(z))
    w = await maybe(0) or a.n - await a.deposit(1) or await give(7)
    out.append(str(w))
    v = a.n < await a.deposit(1) < a.total() if c else True
    out.append(str(v))
    return out


async def through_lowerings(c: bool) -> list[str]:
    """Arguments and operands that the C++ may hold inside a lambda of its own."""
    out: list[str] = []
    p = Point(1)
    out.append(str(c and copy.deepcopy(await give(p)) == p))
    out.append(str(c and replace(await give(p), x=5).x == 5))
    out.append(str(c and replace(p, x=await give(6)).x == 6))
    out.append(str(c and Point(x=await give(3)).x == 3))
    out.append(str(c and 2 in await give([1, 2])))
    out.append(str(c and await give("a") in ("a", "b")))
    out.append(str(c and max(await give(3), 2) == 3))
    out.append(str(c and max(await give([1, 4])) == 4))
    out.append(str(c and sum([await give(i) for i in range(3)]) == 3))
    out.append(str(c and any([await give(i) > 1 for i in range(3)])))
    out.append(f"{await give(3):>3}" if c else "-")
    out.append(str(divmod(await give(7), 2)) if c else "-")
    out.append(str((await give([1, 2, 3]))[await give(1)]) if c else "-")
    out.append(str((await give([1, 2, 3]))[1:]) if c else "-")
    out.append(str(isinstance(await give(p), Point)) if c else "-")
    out.append(str([*await give([1]), 2]) if c else "-")
    out.append(str(await give(True) or await give(False)) if c else "-")
    out.append(", ".join(await give(["a", "b"])) if c else "-")
    out.append(str(sorted(await give([2, 1]), key=lambda n: -n)) if c else "-")
    out.append("{} {}".format(await give(1), 2) if c else "-")
    ns = [1, 2]
    found = c and any(n > 1 for n in ns)
    out.append(str(found))
    return out


def test_in_place() -> None:
    log.clear()
    assert asyncio.run(in_place(Account(1), 1, True)) == [
        "or", "while", "while", "while", "while", "while", "while", "6", "10", "st", "True", "False"]
    assert asyncio.run(in_place(Account(1), 5, True)) == [
        "if", "or", "while", "while", "while", "while", "while", "6", "10", "st", "True", "True"]
    assert asyncio.run(in_place(Account(1), 1, False)) == [
        "or", "-4", "4", "", "False", "False"]
    assert asyncio.run(in_place(Account(1), 5, False)) == [
        "if", "or", "-4", "4", "", "False", "True"]


def test_in_statements() -> None:
    log.clear()
    assert asyncio.run(in_statements(Account(1), True)) == [
        "read before the wait", "called before the wait", "two waits", "waits apart", "51", "107", "[56, 57, 57]", "3", "-1",
        "False"]
    assert log == [
        "d10", "t", "d10", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1",
        "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d1", "d0", "d5", "d1",
        "d1", "d1", "t"]
    log.clear()
    assert asyncio.run(in_statements(Account(1), False)) == [
        "called before the wait", "1", "0", "[]", "3", "-1", "True"]
    assert log == [
        "d1"]


async def binds_on_the_way(a: Account, c: bool) -> str:
    """Names bound in an operand that waits, and read after it."""
    if c and (n := a.n) < await give(5) and (m := await a.deposit(n)) > n:
        return f"{n} {m} {a.n}"
    while not c and (k := await a.deposit(1)) + a.n < 9:
        log.append(str(k))
    return str(a.n) if c or a.n > await give(0) and a.n < await give(3) else "none"


def test_binds_on_the_way() -> None:
    log.clear()
    assert asyncio.run(binds_on_the_way(Account(3), True)) == "3 6 6"
    assert asyncio.run(binds_on_the_way(Account(7), True)) == "7"
    log.clear()
    assert asyncio.run(binds_on_the_way(Account(1), False)) == "none"
    assert log == ["d1", "2", "d1", "3", "d1", "4", "d1"]


def test_through_lowerings() -> None:
    assert asyncio.run(through_lowerings(True)) == [
        "True", "True", "True", "True", "True", "True", "True", "True", "True", "True", "  3", "(3, 1)", "2",
        "[2, 3]", "True", "[1, 2]", "True", "a, b", "[2, 1]", "1 2", "True"]
    assert asyncio.run(through_lowerings(False)) == [
        "False", "False", "False", "False", "False", "False", "False", "False", "False", "False", "-", "-",
        "-", "-", "-", "-", "-", "-", "-", "-", "False"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_in_place, test_in_place.__name__)
    registry.add_test_method(test_in_statements, test_in_statements.__name__)
    registry.add_test_method(test_binds_on_the_way, test_binds_on_the_way.__name__)
    registry.add_test_method(test_through_lowerings, test_through_lowerings.__name__)
