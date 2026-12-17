# natpy-test: kind=error expect=error
# summary: @dataclass(order=True) cannot overwrite a class's own __lt__
# expect-error: cannot overwrite attribute __lt__
from __future__ import annotations
from dataclasses import dataclass


@dataclass(order=True)
class Version:
    major: int

    def __lt__(self, other: Version) -> bool:
        return self.major < other.major
