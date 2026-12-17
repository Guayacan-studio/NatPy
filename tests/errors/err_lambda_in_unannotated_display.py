# natpy-test: kind=error expect=error
# summary: a lambda's parameters carry no annotation, so a display whose type is inferred from its elements cannot type one
# expect-error: cannot infer the type of a lambda inside a tuple literal
from __future__ import annotations


def shout(s: str) -> str:
    return s + "!"


def __main__() -> int:
    pair = (lambda s: s, shout)
    return len(pair)
