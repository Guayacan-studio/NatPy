# Entry module of `cross_module_init_order`: a module-level `Final`
# initializer here calls into `grid`'s own classmethod, which itself reads
# `grid`'s own module-level `Final` constant (modules.md §6.4's own repro).
# Direct namespace-scope initialization left this ordering across
# translation units unspecified; `__natpy_init_module__` (emit_source.cpp)
# fixes it by initializing every direct import's module first.
from __future__ import annotations

from typing import Final

from grid import GridLength

_LAYOUT_AUTO: Final[GridLength] = GridLength.auto()


def __main__() -> int:
    assert _LAYOUT_AUTO.stars is None
    assert _LAYOUT_AUTO.pixels is None
    return 0
