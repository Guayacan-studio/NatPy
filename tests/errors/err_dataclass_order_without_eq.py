# natpy-test: kind=error expect=error
# summary: @dataclass(order=True, eq=False) is rejected, as in CPython
# expect-error: eq must be true if order is true
from __future__ import annotations
from dataclasses import dataclass


@dataclass(order=True, eq=False)
class Version:
    major: int
