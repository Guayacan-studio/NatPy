from __future__ import annotations

from relay import decorator


@decorator
def increment(value: int) -> int:
    return value + 1


@decorator
def announce(message: str) -> None:
    print("body|" + message)


def __main__() -> int:
    assert increment(4) == 5
    announce("hello")
    return 0
