# Entry module: `pkg.mod` reaches its own function, class member and variable as `pkg.mod.<name>`.
from __future__ import annotations

import pkg.mod


def __main__() -> int:
    assert pkg.mod.plus(1) == 4 and pkg.mod.C().get() == 5 and pkg.mod.twice(1) == 5
    assert pkg.mod.limits() == [4, 5] and pkg.mod.count() == 1 and pkg.mod.total == 1
    return 0
