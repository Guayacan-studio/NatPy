# natpy-test: kind=error expect=error error-stage=resolve
# summary: a field named like a property of a base class (CPython's property keeps answering reads and rejects the store) is rejected, for a dataclass and a plain class alike
# expect-error: field 'name' of class 'Child' shadows the property 'name' of its base class 'Base'
# expect-error: field 'name' of class 'Grandchild' shadows the property 'name' of its base class 'Base'
from __future__ import annotations
from dataclasses import dataclass


class Base:
    @property
    def name(self) -> str:
        return "base"


@dataclass
class Child(Base):
    name: str


class Middle(Base):
    pass


class Grandchild(Middle):
    name: str

    def __init__(self) -> None:
        self.name = "g"


def __main__() -> int:
    return 0
