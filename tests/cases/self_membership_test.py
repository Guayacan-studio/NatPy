# natpy-test: kind=case expect=run
# summary: a bare `self`/`cls` operand used as the LHS of `in`/`not in` (membership testing) or
#   as a `dict[...]` subscript key -- `self` is a raw `this` pointer, not a `NatPy::rt::Ref<T>`
#   handle, so every per-container lowering that hands it to a `Ref<...>`-typed parameter (list's
#   PythonEquator scan, dict's contains_key/setitem/getitem, set's contains, the generic
#   __contains__ fallback) needs it adopted first -- the same treatment `is`/`is not` already
#   gets for a bare self/cls operand (isinstance_self_narrowing.py), extended to membership
#   testing and dict subscripting. Found via a game port: `if child.parent and child.parent
#   != self:` / a sibling method's `self in self._parent.children`-shaped guard.
# exercises: memory-model.md's downcasting resolution; operators-dunders.md §5b (membership)
from __future__ import annotations
from test_registry import ITestRegistry


class Group:
    members: list[Group]

    def __init__(self) -> None:
        self.members = []

    def add(self, other: Group) -> None:
        self.members.append(other)

    def is_member_of(self, parent: Group) -> bool:
        return self in parent.members

    def is_not_member_of(self, parent: Group) -> bool:
        return self not in parent.members


class Registry:
    seen: set[Registry]

    def __init__(self) -> None:
        self.seen = set()

    def mark(self) -> None:
        self.seen.add(self)

    def is_marked(self) -> bool:
        return self in self.seen


class Lookup:
    table: dict[Lookup, int]

    def __init__(self) -> None:
        self.table = {}

    def register(self, value: int) -> None:
        self.table[self] = value

    def is_registered(self) -> bool:
        return self in self.table

    def own_value(self) -> int:
        return self.table[self]


def test_self_in_list_member() -> None:
    parent = Group()
    child = Group()
    other = Group()
    parent.add(child)
    assert child.is_member_of(parent)
    assert not other.is_member_of(parent)
    assert not child.is_not_member_of(parent)
    assert other.is_not_member_of(parent)


def test_self_in_set_member() -> None:
    r = Registry()
    r2 = Registry()
    assert not r.is_marked()
    r.mark()
    assert r.is_marked()
    assert not r2.is_marked()


def test_self_in_dict_keys() -> None:
    lk = Lookup()
    lk2 = Lookup()
    assert not lk.is_registered()
    lk.register(7)
    assert lk.is_registered()
    assert not lk2.is_registered()
    assert lk.own_value() == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_self_in_list_member, test_self_in_list_member.__name__)
    registry.add_test_method(test_self_in_set_member, test_self_in_set_member.__name__)
    registry.add_test_method(test_self_in_dict_keys, test_self_in_dict_keys.__name__)
