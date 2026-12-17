# Entry module: two concrete subclasses of two different instantiations of the imported
# generic class, each one hop below it -- both must directly initialize every virtual
# ancestor (Grandparent, Parent, Base, GenericMiddle itself), calling GenericMiddle's own
# __vbase_arg_* helpers (defined in ITS module, not this one) for the ones GenericMiddle's
# own super().__init__() call computed.
from __future__ import annotations
from defs import GenericMiddle


class ConcreteFloat(GenericMiddle[float]):
    def __init__(self) -> None:
        super().__init__(3.5)


class ConcreteStr(GenericMiddle[str]):
    def __init__(self) -> None:
        super().__init__("hi")


def __main__() -> int:
    cf: ConcreteFloat = ConcreteFloat()
    cs: ConcreteStr = ConcreteStr()
    assert cf.value == 1
    assert cf.tag == "mid"
    assert cf.extra == 2.0
    assert cf.payload == 3.5
    assert cs.value == 1
    assert cs.tag == "mid"
    assert cs.extra == 2.0
    assert cs.payload == "hi"
    return 0
