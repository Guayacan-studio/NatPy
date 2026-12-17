# Entry module: reaches a value defined four modules deep through the chain.
from __future__ import annotations
from b import make_c
from c import C

c_obj: C = make_c(5)

def __main__() -> int:
    assert c_obj.inner.value == 5
    return 0
