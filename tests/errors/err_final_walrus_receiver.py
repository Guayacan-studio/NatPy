# natpy-test: kind=error expect=error
# summary: a walrus cannot rebind a Final local, so a Final receiver can never be released by its own call's argument
# exercises: 03-semantics/control-flow.md §5, modules.md §8
# expect-error: cannot assign to Final name
from __future__ import annotations
from typing import Final


class Part:
    def merge(self, other: Part) -> int:
        return 1


def __main__() -> int:
    p: Final = Part()
    return p.merge(p := Part())
