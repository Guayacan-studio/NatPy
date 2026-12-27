from __future__ import annotations

from decorated import defaulted, decorated_none, from_imported, loud, qualified, same_named, silenced, stacked


def __main__() -> int:
    assert from_imported(2) == 3
    assert same_named(3) == 3
    assert qualified(3) == 6
    assert defaulted(4) == 8
    assert stacked(5) == 5
    decorated_none("hello")
    silenced("a")
    loud("b")
    return 0
