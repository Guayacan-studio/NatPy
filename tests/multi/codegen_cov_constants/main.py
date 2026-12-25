from __future__ import annotations

from typing import Final

import hub
import own_len
import sizes
import sizes as measures
from hub import TWOSOME, count
from sizes import NAMED, OPEN, PAIR, area, scaled

FROM_NAME: Final = len(PAIR) + len(NAMED)
FROM_RENAMED: Final = len(TWOSOME)
FROM_MODULE: Final = len(sizes.PAIR) * 10
FROM_ALIAS: Final = len(measures.NAMED) * 10
FROM_HUB: Final = len(hub.TWOSOME)
FROM_VARIABLE: Final = len(OPEN)
FROM_LIST: Final = len(sizes.names)
FROM_CALL: Final = len(sizes.names.copy())


def __main__() -> int:
    print(FROM_NAME, FROM_RENAMED, FROM_MODULE, FROM_ALIAS, FROM_HUB, FROM_VARIABLE, FROM_LIST, FROM_CALL)
    print(own_len.N, len(own_len.T))
    print(area(h=5), hub.area(h=7), sizes.area(), scaled(n=2), scaled(2.5, n=3), scaled())
    print(count(n=2), hub.count(n=3), sizes.count(n=4), sizes.count())
    print(sizes.apply(m=3), hub.apply(m=5), sizes.apply(n=1), hub.apply())
    return 0

