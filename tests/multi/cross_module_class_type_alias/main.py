from __future__ import annotations
from grid import GridBase, own_module_read


def __main__() -> int:
    assert GridBase.row_key() == "row"
    assert GridBase.AP.row == "row"
    assert GridBase.AP.column == "column"
    assert own_module_read() == "column"
    return 0
