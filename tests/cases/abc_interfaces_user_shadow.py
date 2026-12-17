# natpy-test: kind=case expect=run
# summary: a user-defined class literally named `Mapping` (no `typing`
#          import in scope) must never be confused with typing.Mapping's
#          compiler-native interface (abc.h) -- the checker/codegen
#          recognize the four names Iterable/Iterator/Sequence/Mapping as
#          the builtin interfaces only by identity (does the name already
#          resolve to a real user/imported class in this module), never by
#          spelling alone. A bare `isinstance(m, Mapping)` here must resolve
#          against the user's own class, exactly like any other user class.
# exercises: 01-type-system/generics.md, 01-type-system/classes-inheritance.md
from __future__ import annotations
from test_registry import ITestRegistry

class Mapping:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

class OtherThing:
    pass

m: Mapping = Mapping(5)

o: OtherThing = OtherThing()


def test_abc_interfaces_user_shadow() -> None:
    assert isinstance(m, Mapping)
    assert not isinstance(o, Mapping)
    assert m.value == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_abc_interfaces_user_shadow, test_abc_interfaces_user_shadow.__name__)
