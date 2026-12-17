# User declarations that reuse the names of compiler-recognized stdlib functions.
from __future__ import annotations


def array(kind: str, n: int) -> str:
    return kind + "*" + str(n)


def asdict(n: int) -> int:
    return n * 10


def deepcopy(s: str) -> str:
    return s + s


class astuple:
    label: str

    def __init__(self, label: str) -> None:
        self.label = label

    def describe(self) -> str:
        return "astuple:" + self.label


def local_array_use() -> str:
    # `array` here is this module's own function, not array.array.
    return array("h", 2)
