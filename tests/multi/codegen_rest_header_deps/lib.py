from __future__ import annotations
from natpy import __cpp_include__, __emit_cpp__


class Item:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@__cpp_include__("<climits>", cpp_only=False)
class Limits:
    n: int

    def __init__(self) -> None:
        self.n = __emit_cpp__[int]("static_cast<int64_t>(INT_MAX)")


class Oops(ValueError):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("oops")
        self.code = code
