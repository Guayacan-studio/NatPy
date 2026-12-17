# Entry module: `KeyFrames[str]` is outside the imported class's constraint set.
from __future__ import annotations
from defs import KeyFrames


def __main__() -> int:
    ks: KeyFrames[str] = KeyFrames("a", "b")
    return 0
