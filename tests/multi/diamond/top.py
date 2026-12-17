# Entry module: imports both arms and the base (the diamond's apex). The base
# module is reachable by two paths but resolved once.
from __future__ import annotations
from base import Base
from left import left_make
from right import right_make

l: Base = left_make()

r: Base = right_make()

def __main__() -> int:
    assert l.id + r.id == 3
    return 0
