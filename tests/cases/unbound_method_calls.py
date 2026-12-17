# natpy-test: kind=case expect=run
# summary: `Base.method(obj, ...)` runs exactly Base's method on obj without virtual dispatch (any ancestor, any receiver of that class, keyword and default arguments bound as usual), `Base.__init__(self, ...)` is the explicit super().__init__, and a @value_type or builtin method works the same way
# exercises: functions-and-calls.md §3.2

from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


@value_type
@dataclass(frozen=True)
class UbPt:
    v: int

    def twice(self, plus: int = 0) -> int:
        return self.v * 2 + plus


class UbBase:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def update(self, x: int, sep: str = "/") -> str:
        return "Base.update(" + str(x) + ")" + sep + self.describe()

    def describe(self) -> str:
        return "[base]"


class UbMid(UbBase):
    extra: int

    def __init__(self, name: str, extra: int) -> None:
        UbBase.__init__(self, name)
        self.extra = extra

    def update(self, x: int, sep: str = "/") -> str:
        return "Mid>" + UbBase.update(self, x + 1, sep=sep)

    def describe(self) -> str:
        return "[mid]"


class UbLeaf(UbMid):
    def update(self, x: int, sep: str = "/") -> str:
        return "Leaf>" + UbMid.update(self, x) + "|" + UbBase.update(self, x, "-")

    def describe(self) -> str:
        return "[leaf]"


def test_unbound_method_calls() -> None:
    m = UbMid("m", 3)
    assert (m.name, m.extra) == ("m", 3)
    assert m.update(1) == "Mid>Base.update(2)/[mid]"
    lf = UbLeaf("l", 4)
    assert lf.update(10) == "Leaf>Mid>Base.update(11)/[leaf]|Base.update(10)-[leaf]"
    assert UbBase.update(lf, 5) == "Base.update(5)/[leaf]"
    assert UbBase.describe(lf) == "[base]" and UbMid.describe(lf) == "[mid]"
    items: list[UbBase] = [m, lf]
    assert [UbBase.describe(i) for i in items] == ["[base]", "[base]"]
    p = UbPt(3)
    assert UbPt.twice(p) == 6 and UbPt.twice(UbPt(5), plus=1) == 11
    assert str.upper("ab") == "AB" and str.join(",", ["x", "y"]) == "x,y"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_unbound_method_calls, test_unbound_method_calls.__name__)
