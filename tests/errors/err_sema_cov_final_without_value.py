# natpy-test: kind=error expect=error
# summary: a module-level `Final` with neither a type argument nor a value has no type (modules.md §8)
# expect-error: bare 'Final' requires an explicit type argument here
from __future__ import annotations

from typing import Final

LIMIT: Final


def __main__() -> int:
    return 0
