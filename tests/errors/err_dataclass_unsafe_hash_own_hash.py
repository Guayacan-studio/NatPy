# natpy-test: kind=error expect=error
# summary: @dataclass(unsafe_hash=True) cannot overwrite a class's own __hash__
# expect-error: cannot overwrite attribute __hash__
from __future__ import annotations
from dataclasses import dataclass


@dataclass(unsafe_hash=True)
class Point:
    x: int

    def __hash__(self) -> int:
        return self.x
