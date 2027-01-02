# coroutines.py without async: what its coroutines cost is the difference.
from __future__ import annotations

import time
from collections.abc import Iterator


def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


class Account:
    balance: int

    def __init__(self) -> None:
        self.balance = 0

    def deposit(self, n: int) -> int:
        self.balance += n
        return self.balance

    def withdraw(self, n: int) -> bool:
        if n > self.balance:
            return False
        self.deposit(-n)
        return True


def trade(rounds: int) -> int:
    a = Account()
    refused = 0
    for i in range(rounds):
        a.deposit(i % 7)
        if not a.withdraw(i % 11):
            refused += 1
    return a.balance + refused


def worker(k: int, i: int, totals: list[int]) -> None:
    totals[k] += i ^ k


def turns(workers: int, count: int) -> int:
    totals = [0] * workers
    for i in range(count):
        for k in range(workers):
            worker(k, i, totals)
    return sum(totals)


def numbers(n: int) -> Iterator[int]:
    for i in range(n):
        yield i * 7 % 1000


def evens(source: Iterator[int]) -> Iterator[int]:
    for x in source:
        if x % 2 == 0:
            yield x


def streamed(n: int) -> int:
    total = 0
    for x in evens(numbers(n)):
        total += x
    return total


def __main__() -> int:
    start = time.perf_counter()
    result = f"{fib(25)} {trade(200000)} {turns(1000, 200)} {streamed(300000)}"
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
