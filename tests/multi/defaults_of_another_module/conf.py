from enum import Enum
from typing import Final

SCALE: Final[int] = 3


class Mode(Enum):
    FAST = "f"
    SLOW = "s"
