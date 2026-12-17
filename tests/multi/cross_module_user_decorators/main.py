from __future__ import annotations

from decorated import defaulted, decorated_none, from_imported, qualified, same_named, stacked


def __main__() -> int:
    assert from_imported(2) == 3
    assert same_named(3) == 3
    assert qualified(3) == 6
    assert defaulted(4) == 8
    assert stacked(5) == 5
    decorated_none("hello")
    return 0
