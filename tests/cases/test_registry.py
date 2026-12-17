from __future__ import annotations
import os
from abc import ABC, abstractmethod
from typing import Callable


class ITestRegistry(ABC):

    @abstractmethod
    def add_test_method(self, fn: Callable[[], None], name: str) -> None:
        ...


class TestRegistry(ITestRegistry):
    # `Callable[[], None]` values are never stored in a container (NatPy's
    # `list[T]`/`dict[K, V]` require T/K to be equality-comparable for
    # `count`/`index`/`__contains__`, which `std::function` is not) -- each
    # test is invoked and reported immediately when registered instead of
    # being collected up front and run in a separate pass.
    #
    # NATPY_TEST_SHARD=i/n runs only the tests whose registration index is i modulo n, so the harness can run one
    # compiled program as n processes in parallel (testing.md §5); every shard still registers every test, in the same
    # order, under CPython and natpy alike.
    total: int
    failures: int
    registered: int
    shard: int
    shards: int

    def __init__(self) -> None:
        self.total = 0
        self.failures = 0
        self.registered = 0
        self.shard = 0
        self.shards = 1
        spec: str | None = os.getenv("NATPY_TEST_SHARD")
        if spec is not None and "/" in spec:
            parts: list[str] = spec.split("/")
            self.shard = int(parts[0])
            self.shards = int(parts[1])

    def add_test_method(self, fn: Callable[[], None], name: str) -> None:
        index: int = self.registered
        self.registered += 1
        if index % self.shards != self.shard:
            return
        self.total += 1
        try:
            fn()
            print(f"TESTRESULT {name} PASS")
        except AssertionError:
            self.failures += 1
            print(f"TESTRESULT {name} FAIL")

    def summary(self) -> int:
        print(f"SUMMARY {self.total - self.failures}/{self.total}")
        return 1 if self.failures > 0 else 0
