# natpy-test: kind=error expect=error error-stage=check
# summary: a union parameter's body is checked once per arm like an ordinary function, so reading an attribute
#   one arm does not declare is rejected at check time, naming that arm
# exercises: 01-type-system/unions.md
# expect-error: 'KeyUp' object has no attribute 'repeat'
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class KeyUp:
    key: int


@dataclass
class KeyDown:
    key: int
    repeat: bool


def is_repeat(e: KeyUp | KeyDown) -> bool:
    return e.repeat


def __main__() -> int:
    return 0 if is_repeat(KeyDown(1, True)) else 1
