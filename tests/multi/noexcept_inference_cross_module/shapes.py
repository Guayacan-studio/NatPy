# The imported side: its facts reach main.py only through the interface.
from __future__ import annotations

from dataclasses import dataclass
from typing import final

from natpy import __noexcept__


def scale(x: int, k: int) -> int:
    return x * k


def ratio(x: int, k: int) -> int:
    return x // k


class Panel:
    _w: int

    def __init__(self, w: int) -> None:
        self._w = w

    @property
    def width(self) -> int:
        return self._w

    @property
    @__noexcept__(False)
    def title(self) -> str:
        return "panel"


@final
class Gauge:
    level: int

    def __init__(self, level: int) -> None:
        if level < 0:
            raise ValueError("negative level")
        self.level = level

    def bumped(self) -> int:
        return self.level + 1


@dataclass
class Settings:
    name: str = "default"
    retries: int = 3
