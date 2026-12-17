from __future__ import annotations
from typing import Final

# Mirrors a real game's Panel(FrameworkElement)/framework_element.py's own module-level
# Final constant -- the base class's __init__ default lives in THIS module.
_INT_H_MAX: Final[int] = 1073741823


class Base:
    min_width: int
    max_width: int
    tab_index: int

    def __init__(self, min_width: int = 0, max_width: int = _INT_H_MAX, tab_index: int = _INT_H_MAX) -> None:
        self.min_width = min_width
        self.max_width = max_width
        self.tab_index = tab_index
