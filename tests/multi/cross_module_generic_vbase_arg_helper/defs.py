# `cross_module_generic_vbase_arg_helper`: an all-compiled virtual-base chain (classes-
# inheritance.md) with a generic class one hop above the entry module's own concrete
# subclasses -- every class here is virtually inherited (no diamond needed, just an
# all-compiled ancestry), so a deeper subclass must directly initialize every ancestor,
# not just its declared parent (C++'s virtual-base-init rule).
from __future__ import annotations


class Grandparent:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


class Parent(Grandparent):
    tag: str

    def __init__(self, value: int, tag: str) -> None:
        super().__init__(value)
        self.tag = tag


class Base(Parent):
    extra: float

    def __init__(self, value: int, tag: str, extra: float) -> None:
        super().__init__(value, tag)
        self.extra = extra


# The generic class sits mid-chain: its own super().__init__() call passes literal
# constants (not simple forwards of its own params) into Base's constructor -- a
# subclass in ANOTHER module can't re-derive those from its own scope, so it must call
# back into GenericMiddle's own __vbase_arg_* helper for each one instead.
class GenericMiddle[T](Base):
    payload: T

    def __init__(self, payload: T) -> None:
        super().__init__(value=1, tag="mid", extra=2.0)
        self.payload = payload
