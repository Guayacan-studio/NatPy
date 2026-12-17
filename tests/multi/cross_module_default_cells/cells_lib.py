from __future__ import annotations

from typing import ClassVar

calls: list[str] = []


def next_id(tag: str) -> int:
    calls.append(tag)
    return len(calls)


def f(a: int, b: int = next_id("f.b"), c: int = 0, *, tags: list[str] = []) -> str:
    tags.append(str(a))
    return str(a + b + c) + ":" + ",".join(tags)


class Registry:
    count: ClassVar[int] = 0
    names: ClassVar[list[str]] = []
    shared: list[int] = []
    origin: int = next_id("Registry.origin")

    def __init__(self, name: str = "anon" + str(next_id("Registry.init"))) -> None:
        Registry.count += 1
        Registry.names.append(name)

    def add(self, x: int, at: int = next_id("Registry.add.at")) -> int:
        self.shared.append(x)
        return at
