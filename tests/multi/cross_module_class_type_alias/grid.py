# A class-body PEP-695 `type X = <value>` alias (`class GridBase: type AP =
# _GridAP`), defined here and read both internally (from a @classmethod) and
# from an importing module. Regression coverage for the same shape
# a real game's real GridBase/GridPanel split needs: `cls.AP.member` inside the
# defining class's own classmethod, and `GridBase.AP.member` read across a
# module boundary.
from __future__ import annotations
from enum import auto
from enum import StrEnum
from typing import final


@final
class _GridAP(StrEnum):
    row = auto()
    column = auto()


class GridBase:
    type AP = _GridAP

    @classmethod
    def row_key(cls) -> str:
        return cls.AP.row


def own_module_read() -> str:
    return GridBase.AP.column
