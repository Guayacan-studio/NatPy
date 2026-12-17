from __future__ import annotations

import math


def __main__() -> int:
    # The project's own `math` shadows the bundled stdlib module of the same name.
    assert math.sqrt(16.0) == 42.0
    print("ok")
    return 0
