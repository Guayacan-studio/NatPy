# Mirrors a real game's ModalPanel[TModalResult] -> IModalPanel -> Panel chain: an
# all-kwonly-parameter real constructor (Base), a pass-through intermediate hop with NO
# own __init__ at all (Marker -- also carries an extra method, like IModalPanel's
# set_modal_internal, to rule out "empty class body" as what makes this work), and a
# GENERIC most-derived class sitting right below the no-init hop whose own __init__
# forwards every one of Base's kwonly params by name.
from __future__ import annotations


class Base:
    a: int
    b: int
    c: int
    d: int

    def __init__(self, *, a: int = 1, b: int = 2, c: int = 3, d: int = 4) -> None:
        self.a = a
        self.b = b
        self.c = c
        self.d = d


class Marker(Base):
    def marker_only_method(self) -> int:
        return 42


class GenericMiddle[T](Marker):
    payload: T

    def __init__(self, payload: T, *, a: int = 1, b: int = 2, c: int = 3, d: int = 4) -> None:
        super().__init__(a=a, b=b, c=c, d=d)
        self.payload = payload
