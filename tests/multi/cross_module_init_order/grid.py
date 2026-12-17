# Part of the multi-module test project `cross_module_init_order`.
# Defines a module-level `Final` constant (`_GRID_AUTO`) and a classmethod
# that reads it -- the other module's own module-level `Final` initializer
# calls this classmethod, so this module's `__natpy_init_module__` must run
# to completion before the importer's own runs (modules.md §6.4).
from __future__ import annotations

from dataclasses import dataclass
from typing import Final, final


@final
@dataclass(frozen=True)
class GridLength:
    stars: float | None = None
    pixels: int | None = None

    @classmethod
    def auto(cls) -> GridLength:
        return _GRID_AUTO


def _make_grid_auto() -> GridLength:
    no_stars: float | None = None
    no_pixels: int | None = None
    return GridLength(no_stars, no_pixels)


_GRID_AUTO: Final[GridLength] = _make_grid_auto()
