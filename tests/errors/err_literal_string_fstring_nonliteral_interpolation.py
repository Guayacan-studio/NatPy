# natpy-test: kind=error expect=error
# summary: an f-string interpolating a plain str variable is not literal-string -- every
#   FormattedValue inside a LiteralString-bound f-string must itself be literal-string
# exercises: 03-semantics/literal-string.md
# expect-error: LiteralString
from __future__ import annotations
from typing import LiteralString


def accept(msg: LiteralString) -> str:
    return msg


def __main__() -> int:
    name: str = "world"
    accept(f"hello {name}")
    return 0
