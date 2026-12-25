# Calls through `super()`: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from dataclasses import dataclass


class C:
    x: int

    def __init__(self, x: int = 0) -> None:
        self.x = x

    def m(self, a: int = 1) -> int:
        return a

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


@dataclass
class DC:
    a: int
    b: str = "x"


class Q1(DC):
    def __eq__(self, o: object) -> bool:
        return super().__eq__(o)  # ERR cannot call 'super().__eq__(...)': the one '@dataclass' synthesizes has no method form

    def __repr__(self) -> str:
        return super().__repr__()  # ERR cannot call 'super().__repr__(...)': the one '@dataclass' synthesizes has no method form


class Q2(C):
    def go(self) -> None:
        super().s(1)  # ERR cannot call 'super().s(...)': a static or class method is called through its class
        super().make()  # ERR cannot call 'super().make(...)': a static or class method is called through its class
        super().__eq__()  # ERR cannot call 'super().__eq__(...)': no base class has such a method taking these arguments
        super().__hash__(k=1)  # ERR cannot call 'super().__hash__(...)': no base class has such a method taking these arguments
        super().__hash__()
        super().nope()  # ERR cannot call 'super().nope(...)': no base class has such a method taking these arguments
        super().__eq__(self)
        super().__init__(1, 2)  # ERR too many positional arguments to '__init__': expected at most 1, got 2


class Q3:
    def go(self) -> None:
        super().nope(1)  # ERR cannot call 'super().nope(...)': no base class has such a method taking these arguments
        super().__init__()
        super().__init__(1)  # ERR object.__init__() takes no arguments
        super().__str__()
        super().__str__(1)  # ERR cannot call 'super().__str__(...)': no base class has such a method taking these arguments


def __main__() -> int:
    return 0
