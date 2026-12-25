# Entry module: `pkg.mod` calls its own function as `pkg.mod.one`.
from __future__ import annotations

import pkg.mod


def __main__() -> int:
    assert pkg.mod.two() == 2
    return 0
