# natpy-test: kind=error expect=error
# summary: a plain str variable (not a literal) passed to a LiteralString parameter is rejected
# exercises: 03-semantics/literal-string.md
# expect-error: LiteralString
from __future__ import annotations
from typing import LiteralString


def accept(msg: LiteralString) -> str:
    return msg


def __main__() -> int:
    greeting: str = "hello"
    accept(greeting)
    return 0
