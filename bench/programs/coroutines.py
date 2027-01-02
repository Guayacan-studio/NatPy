# Coroutines: recursion through `await`, methods awaited in a loop, tasks that take turns, async generators. The same work
# without async is coroutines_sync.py, which prints the same.
from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator


async def fib(n: int) -> int:
    if n < 2:
        return n
    return await fib(n - 1) + await fib(n - 2)


class Account:
    balance: int

    def __init__(self) -> None:
        self.balance = 0

    async def deposit(self, n: int) -> int:
        self.balance += n
        return self.balance

    async def withdraw(self, n: int) -> bool:
        if n > self.balance:
            return False
        await self.deposit(-n)
        return True


async def trade(rounds: int) -> int:
    a = Account()
    refused = 0
    for i in range(rounds):
        await a.deposit(i % 7)
        if not await a.withdraw(i % 11):
            refused += 1
    return a.balance + refused


async def worker(k: int, turns: int, totals: list[int]) -> None:
    for i in range(turns):
        totals[k] += i ^ k
        await asyncio.sleep(0)


async def turns(workers: int, count: int) -> int:
    totals = [0] * workers
    await asyncio.gather(*[worker(k, count, totals) for k in range(workers)])
    return sum(totals)


async def numbers(n: int) -> AsyncIterator[int]:
    for i in range(n):
        yield i * 7 % 1000


async def evens(source: AsyncIterator[int]) -> AsyncIterator[int]:
    async for x in source:
        if x % 2 == 0:
            yield x


async def streamed(n: int) -> int:
    total = 0
    async for x in evens(numbers(n)):
        total += x
    return total


async def main() -> str:
    return f"{await fib(25)} {await trade(200000)} {await turns(1000, 200)} {await streamed(300000)}"


def __main__() -> int:
    start = time.perf_counter()
    result = asyncio.run(main())
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
