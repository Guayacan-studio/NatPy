from __future__ import annotations
from defaults_lib import Base, f


class Derived(Base):
    def __init__(self) -> None:
        super().__init__(y=4)


def __main__() -> int:
    print(f(1, c=5))
    print(Derived().x)
    print(Base().m(q=2))
    return 0
