# Entry module: `pkg` re-exports the function `tool`, so `from pkg import tool` is that and not the module `pkg.tool`.
from __future__ import annotations

from pkg import tool


def __main__() -> int:
    assert tool() == "function"
    return 0
