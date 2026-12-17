# natpy-test: kind=case expect=run
# summary: `isinstance(x, t)` with `t: type[C]` narrows x to C (the class t holds is C or a subclass), and with `t: type[T]` to T, in either branch of `not` and in a generic function
# exercises: classes-inheritance.md "type[C]", runtime-type-info.md §5

from __future__ import annotations

from test_registry import ITestRegistry


class TnBase:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class TnMid(TnBase):
    def tag(self) -> str:
        return "mid:" + self.name


def tn_name_if(t: type[TnBase], o: object) -> str:
    if isinstance(o, t):
        return o.name
    return "no"


def tn_tag_unless(t: type[TnMid], o: TnBase) -> str:
    if not isinstance(o, t):
        return "not " + o.name
    return o.tag()


def tn_pick[T](t: type[T], items: list[object]) -> list[T]:
    out: list[T] = []
    for it in items:
        if isinstance(it, t):
            out.append(it)
    return out


def test_isinstance_type_value_narrows() -> None:
    b = TnBase("b")
    m = TnMid("m")
    assert tn_name_if(TnBase, m) == "m" and tn_name_if(TnMid, b) == "no"
    assert tn_name_if(TnMid, m) == "m" and tn_name_if(TnBase, 3) == "no"
    assert tn_tag_unless(TnMid, m) == "mid:m" and tn_tag_unless(TnMid, b) == "not b"
    got = tn_pick(TnMid, [b, m, 1, TnMid("z")])
    assert [g.tag() for g in got] == ["mid:m", "mid:z"]
    assert [n.name for n in tn_pick(TnBase, [b, m, "s"])] == ["b", "m"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_isinstance_type_value_narrows, test_isinstance_type_value_narrows.__name__)
