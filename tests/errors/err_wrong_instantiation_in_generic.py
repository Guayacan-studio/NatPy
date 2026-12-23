# natpy-test: kind=error expect=error error-stage=check
# summary: inside a generic its own type parameter is a type like any other: Z[object] is no Z[T]
# expect-error: cannot convert 'Z[object]' to 'Z[T] | None'
from __future__ import annotations


class Z[T]:
    f: dict[str, T]

    def __init__(self, f: dict[str, T]) -> None:
        self.f = f


def flag(b: bool = True) -> bool:
    return b


def g[T](a: T) -> None:
    h = Z({})
    k: Z[T] | None = h if flag() else None
    print(k is None)


def __main__() -> int:
    return 0
