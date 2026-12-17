# natpy-test: kind=case expect=run
# summary: a subclass value flowing into a `Base | None` slot other than a plain field or argument -- a property
#   setter (from a loop variable and from `items[0]`), a list/dict item typed `Base | None`, and a value-context
#   `and`/`or` -- and `==`/`!=` between a `Base | None` attribute and a subclass value or `self`, in both
#   operand orders, with the attribute set and unset
# exercises: 01-type-system/nullability.md, 03-semantics/operators-dunders.md
from __future__ import annotations

from test_registry import ITestRegistry


class IThing:
    def name(self) -> str:
        raise NotImplementedError()


class Thing(IThing):
    label: str

    def __init__(self, label: str) -> None:
        self.label = label

    def name(self) -> str:
        return self.label

    def is_current(self, h: Holder) -> bool:
        return h.cur == self

    def is_not_current(self, h: Holder) -> bool:
        return self != h.cur


class Holder:
    cur: IThing | None

    def __init__(self) -> None:
        self.cur = None


class Host:
    _t: Thing | None

    def __init__(self) -> None:
        self._t = None

    @property
    def focus(self) -> IThing | None:
        return self._t

    @focus.setter
    def focus(self, value: IThing | None) -> None:
        if value is None:
            self._t = None
        else:
            assert isinstance(value, Thing)
            self._t = value


def pick(a: IThing | None, b: Thing) -> IThing | None:
    return b and a


def either(a: IThing | None, b: Thing) -> IThing | None:
    return a or b


def test_property_setter_upcast() -> None:
    h = Host()
    items: list[Thing] = [Thing("a"), Thing("b")]
    for it in items:
        h.focus = it
    focus = h.focus
    assert focus is not None and focus.name() == "b"
    h.focus = items[0]
    focus = h.focus
    assert focus is not None and focus.name() == "a"
    h.focus = None
    assert h.focus is None


def test_item_store_upcast() -> None:
    xs: list[IThing | None] = [None, None]
    d: dict[str, IThing | None] = {}
    t = Thing("t")
    xs[1] = t
    d["k"] = t
    first = xs[1]
    assert first is not None and first.name() == "t"
    assert d["k"] is t


def test_boolop_into_nullable_base() -> None:
    t = Thing("t")
    assert pick(None, t) is None
    assert pick(t, Thing("u")) is t
    assert either(None, t) is t


def test_nullable_equality_with_subclass() -> None:
    h = Holder()
    t = Thing("t")
    other = Thing("o")
    assert not t.is_current(h)
    assert t.is_not_current(h)
    h.cur = t
    assert t.is_current(h)
    assert not t.is_not_current(h)
    assert not other.is_current(h)
    assert h.cur == t
    assert t == h.cur
    assert h.cur != other


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_property_setter_upcast, test_property_setter_upcast.__name__)
    registry.add_test_method(test_item_store_upcast, test_item_store_upcast.__name__)
    registry.add_test_method(test_boolop_into_nullable_base, test_boolop_into_nullable_base.__name__)
    registry.add_test_method(test_nullable_equality_with_subclass, test_nullable_equality_with_subclass.__name__)
