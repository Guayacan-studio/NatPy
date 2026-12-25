# Module-level `Final` variables and the literals they take: each line's exact diagnostics (modules.md §8).
from __future__ import annotations

from typing import Final

MINUS_TRUE: Final = -True
FRACTION: Final = -1.5
TRUTH: Final[bool] = True
LISTED: Final[list[int]] = 3  # ERR incompatible type: 'int' is not assignable to 'list[int]'
TEXT: Final[str] = 3  # ERR incompatible type: 'int' is not assignable to 'str'
NUMBER_AS_BOOL: Final[bool] = 3  # ERR incompatible type: 'int' is not assignable to 'bool'
