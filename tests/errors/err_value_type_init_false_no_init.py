# natpy-test: kind=error expect=error
# summary: @dataclass(init=False) on a @value_type class with no hand-written
#   __init__ is rejected -- init=False suppresses the generated field
#   constructor, so the class would have no constructor at all
#   (value-vs-reference.md §2a).
# expect-error: does not define its own __init__
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@dataclass(frozen=True, init=False)
@value_type
class Broken:
    x: int
    y: int
    # no __init__ -> compile error
