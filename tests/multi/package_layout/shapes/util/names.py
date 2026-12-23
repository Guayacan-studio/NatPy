from __future__ import annotations
from typing import Final
from ..sides import count

NAME: Final[str] = "shapes"


def sides_text() -> str:
    return str(count())
