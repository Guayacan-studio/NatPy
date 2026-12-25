# A module imported under a builtin's name, as a value: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import copy as set
from typing import Callable


def module_is_no_callable() -> None:
    a: Callable[[], list[int]] = set  # ERR 'set' is a generic class: as a value it needs its type arguments, e.g. 'set[int]'


def __main__() -> int:
    return 0
