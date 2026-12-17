# natpy-test: kind=error expect=error
# summary: a list default on a @dataclass field is rejected, as CPython's
#   dataclass decorator does (one list would be shared by every instance)
# expect-error: mutable default 'list' for field 'items'
from __future__ import annotations
from dataclasses import dataclass


@dataclass
class Bag:
    items: list[int] = []
