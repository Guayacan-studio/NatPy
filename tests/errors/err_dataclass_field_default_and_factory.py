# natpy-test: kind=error expect=error
# summary: field() cannot take both default and default_factory
# expect-error: cannot specify both default and default_factory
from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class Bag:
    items: list[int] = field(default=None, default_factory=list)
