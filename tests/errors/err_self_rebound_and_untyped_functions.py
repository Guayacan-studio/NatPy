# natpy-test: kind=error expect=error error-stage=check
# summary: a method that rebinds its own receiver, a function or lambda where an `object` is wanted, and a method that
#   collects *args as a value
# expect-error: 'self' cannot be rebound: it is the C++ object itself
# expect-error: a function or lambda has no type of its own to be an 'object'
# expect-error: 'push' collects *args or **kwargs, so it has no fixed Callable signature as a value
from __future__ import annotations


class Writer:
    parts: list[str]

    def __init__(self) -> None:
        self.parts = []

    def __iadd__(self, s: str) -> Writer:
        self.parts.append(s)
        return self

    def newline(self) -> None:
        self += "\n"

    def push(self, *vs: str) -> None:
        self.parts.extend(vs)


def held(o: object) -> bool:
    return o is not None


def seven() -> int:
    return 7


def __main__() -> int:
    w = Writer()
    push = w.push
    print(held(seven), held(lambda: 3), ValueError(seven))
    push("a")
    return 0
