from __future__ import annotations
from enum import IntEnum, StrEnum


class BlendMode(IntEnum):
    NONE = 0
    ADD = 1
    MOD = 2


class Shade(StrEnum):
    LIGHT = 'light'
    DARK = 'dark'
