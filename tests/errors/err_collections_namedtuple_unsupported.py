# natpy-test: kind=error expect=error
# summary: collections.namedtuple is not supported, and the diagnostic names the replacement
# expect-error: cannot import name 'namedtuple' from 'collections'
# expect-error: write a frozen '@dataclass'
from __future__ import annotations
from collections import namedtuple


def __main__() -> int:
    point = namedtuple("point", ["x", "y"])
    return 0
