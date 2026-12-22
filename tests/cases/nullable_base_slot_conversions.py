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


class tupslot__Base:
    tag: str

    def __init__(self) -> None:
        self.tag = "base"


class tupslot__Sub(tupslot__Base):
    def __init__(self) -> None:
        self.tag = "sub"


def tupslot__pair(both: bool) -> tuple[tupslot__Base | None, tupslot__Base | None]:
    return (tupslot__Sub(), tupslot__Sub()) if both else (tupslot__Sub(), None)


def tupslot__named() -> tuple[tupslot__Base | None, object, tuple[object, int]]:
    s = (tupslot__Sub(), 5, ("x", 1))
    return s


def tupslot__empties() -> tuple[list[int], dict[str, int], list[tupslot__Base]]:
    return ([], {}, [tupslot__Sub()])


tupslot__calls: list[int] = []


def tupslot__note(x: int) -> int:
    tupslot__calls.append(x)
    return x


def test_tuple_elements_take_their_own_slots() -> None:
    a, b = tupslot__pair(True)
    assert a is not None and a.tag == "sub" and b is not None
    assert tupslot__pair(False)[1] is None
    base, five, inner = tupslot__named()
    assert base is not None and base.tag == "sub" and str(five) == "5" and str(inner) == "('x', 1)"
    ints, names, bases = tupslot__empties()
    ints.append(1)
    names["a"] = 2
    bases.append(tupslot__Base())
    assert len(ints) + len(names) + len(bases) == 4
    rows: list[tuple[object, int]] = [(1, 2), ("a", 3)]
    rows.append((None is None, 4))
    assert len(rows) == 3 and str(rows[1]) == "('a', 3)"


def test_tuple_elements_run_once_in_order() -> None:
    tupslot__calls.clear()
    t: tuple[object, tuple[int, ...], int | None] = (
        tupslot__note(1), (tupslot__note(2), tupslot__note(3)), tupslot__note(4))
    assert t[1] == (2, 3) and t[2] == 4
    assert tupslot__calls == [1, 2, 3, 4]


def test_sets_of_a_tuple_holding_none() -> None:
    held = frozenset((1, None))
    assert len(held) == 2 and None in held and 1 in held
    names = ["a", "b"]
    assert len(set(zip(names, names))) == 2 and len(set("aba")) == 2


class tupslot__Temp:
    count: int | None
    pair: tuple[int, str]
    maybe: tuple[int, str] | None

    def __init__(self, n: int) -> None:
        self.count = n
        self.pair = (n, "a string long enough to live on the heap " + str(n))
        self.maybe = self.pair


def tupslot__show(o: object | None) -> str:
    return str(o)


def test_fields_of_a_temporary() -> None:
    text = "a string long enough to live on the heap "
    count: object | None = tupslot__Temp(7).count
    pair: tuple[object, object] = tupslot__Temp(8).pair
    items: tuple[object, ...] = tupslot__Temp(9).pair
    maybe: tuple[object, object] | None = tupslot__Temp(10).maybe
    boxed: object | None = tupslot__Temp(11).maybe
    seen: list[object | None] = []
    seen.append(tupslot__Temp(12).count)
    assert count is not None and str(count) == "7"
    assert str(pair) == str((8, text + "8")) and str(items) == str((9, text + "9"))
    assert maybe is not None and str(maybe) == str((10, text + "10")) and str(boxed) == str((11, text + "11"))
    assert str(seen) == "[12]" and tupslot__show(tupslot__Temp(13).count) == "13"
    kept = tupslot__Temp(14)
    again: tuple[object, object] = kept.pair
    assert str(again) == str(kept.pair)


class tupslot__Chain:
    @property
    def owner(self) -> tupslot__Chain | None:
        return None

    def above(self) -> tupslot__Chain | None:
        return None


class tupslot__Loop(tupslot__Chain):
    @property
    def owner(self) -> tupslot__Loop:
        return self

    def above(self) -> tupslot__Loop:
        return self


def test_override_narrows_none_away_to_a_subclass() -> None:
    loop = tupslot__Loop()
    chain: tupslot__Chain = loop
    assert chain.owner is loop and chain.above() is loop and loop.owner.above() is loop


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_property_setter_upcast, test_property_setter_upcast.__name__)
    registry.add_test_method(test_item_store_upcast, test_item_store_upcast.__name__)
    registry.add_test_method(test_boolop_into_nullable_base, test_boolop_into_nullable_base.__name__)
    registry.add_test_method(test_nullable_equality_with_subclass, test_nullable_equality_with_subclass.__name__)
    registry.add_test_method(test_tuple_elements_take_their_own_slots,
                             test_tuple_elements_take_their_own_slots.__name__)
    registry.add_test_method(test_tuple_elements_run_once_in_order, test_tuple_elements_run_once_in_order.__name__)
    registry.add_test_method(test_fields_of_a_temporary, test_fields_of_a_temporary.__name__)
    registry.add_test_method(test_override_narrows_none_away_to_a_subclass,
                             test_override_narrows_none_away_to_a_subclass.__name__)
    registry.add_test_method(test_sets_of_a_tuple_holding_none, test_sets_of_a_tuple_holding_none.__name__)
