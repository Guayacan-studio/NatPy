# natpy-test: kind=error expect=error
# summary: the result of a str-returning function call is not literal-string even though its
#   static type is str -- literal-ness is about provenance, not declared type (PEP 675)
# exercises: 03-semantics/literal-string.md
# expect-error: LiteralString
from __future__ import annotations
from typing import LiteralString


def accept(msg: LiteralString) -> str:
    return msg


def make_greeting() -> str:
    return "hello"


def __main__() -> int:
    accept(make_greeting())
    return 0
