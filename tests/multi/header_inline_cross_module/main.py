# Entry module of `header_inline_cross_module`.
from __future__ import annotations

import store
from store import Meter, Span


def __main__() -> int:
    spans: list[Span] = [Span(0, 10), Span(5, 25)]
    print(store.total(spans))
    print(spans[0].middle - 1)
    m = Meter(5)
    print(m.raise_by(5))
    print(Meter.doubled(m.reading) + 2)
    return 0
