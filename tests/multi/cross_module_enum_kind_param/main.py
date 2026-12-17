from __future__ import annotations
from kinds import Mode
from labels import label


def __main__() -> int:
    assert label(Mode.M0) == "m0!"
    assert label(Mode.M1) == "m1!"
    print("ok")
    return 0
