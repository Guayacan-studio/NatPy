# Entry module: a concrete subclass of a specific GenericMiddle instantiation, one hop
# below it -- must directly initialize every virtual ancestor (Base, Marker,
# GenericMiddle itself), which for Marker (no own __init__, only an inherited one) means
# collect_transitive_vbase_inits must resolve Marker's EFFECTIVE constructor signature
# (Base's, all-kwonly) to correctly bundle its forwarded args into Marker's own kwonly
# struct literal -- this is the exact shape that used to emit an unbundled, ill-formed
# positional call against Marker's real (kwonly-struct-taking) synthesized constructor.
from __future__ import annotations
from defs import GenericMiddle


class ConcreteSub(GenericMiddle[int]):
    def __init__(self) -> None:
        super().__init__(7, a=10, b=20, c=30, d=40)


def __main__() -> int:
    cs: ConcreteSub = ConcreteSub()
    assert cs.a == 10
    assert cs.b == 20
    assert cs.c == 30
    assert cs.d == 40
    assert cs.payload == 7
    assert cs.marker_only_method() == 42
    return 0
