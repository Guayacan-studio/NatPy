# natpy-test: kind=error expect=error
# summary: a dataclass field without a default cannot follow one with a
#   default, inherited fields included, as in CPython
# expect-error: non-default argument 'b' follows default argument 'a'
from __future__ import annotations
from dataclasses import dataclass


@dataclass
class Base:
    a: int = 1


@dataclass
class Derived(Base):
    b: int
