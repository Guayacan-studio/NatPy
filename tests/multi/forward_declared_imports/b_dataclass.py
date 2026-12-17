# A reference dataclass of a in a signature.
from __future__ import annotations
from a import X, Rec


class Labeler:
    x: X

    def __init__(self, x: X) -> None:
        self.x = x

    def label(self, r: Rec) -> int:
        return r.label + self.x.bump()
