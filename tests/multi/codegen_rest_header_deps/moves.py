from __future__ import annotations

from abc import abstractmethod
from typing import Protocol

from lib import Item


class Moves(Protocol):
    @abstractmethod
    def __add__(self, o: Item) -> int: ...
    @abstractmethod
    def __mod__(self, o: Item) -> int: ...
