# Fixture for tests/harness/test_library_bundle_e2e.py -- built with
# `--emit library` and consumed by library_bundle_consumer/main.py via
# `--lib`, never by natpy-test.toml/run_tests.py directly (this directory
# deliberately has no natpy-test.toml, so the ordinary multi/ harness
# discovery in run_tests.py skips it).
from __future__ import annotations

from enum import auto
from enum import StrEnum
from typing import final


class Point:
    __match_args__ = ("y", "x")  # crosses the bundle boundary (.ntpi format 47)
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def total(self) -> int:
        return self.x + self.y


@final
class _GridAP(StrEnum):
    row = auto()
    column = auto()


class Grid:
    # A class-body `type` alias crosses the bundle boundary (.ntpi format 26): read from a classmethod here and as
    # `Grid.AP.member` by the consumer. The enum alias is the shape attached properties use.
    type AP = _GridAP

    @classmethod
    def row_key(cls) -> str:
        return cls.AP.row
