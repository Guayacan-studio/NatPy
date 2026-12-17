# natpy-test: kind=native-only expect=run
# summary: the empty state a late-initialized field holds until its `__init__`
#   statement assigns it -- zero for a primitive, None for a `T | None` slot,
#   and the same for a field no statement ever assigns. kind=native-only
#   because CPython raises AttributeError for every read here (the attribute
#   does not exist yet), so there is no matching oracle outcome; NatPy's
#   documented answer is a deterministic empty value, never garbage
#   (classes-inheritance.md §4a).
# exercises: 01-type-system/classes-inheritance.md
from __future__ import annotations


class ReadsDuringInit:
    _seen: int
    _limit: int
    _label: str | None

    def __init__(self) -> None:
        # _limit and _label are assigned below; this method call reads them
        # before that happens, exactly as CPython would let it try to.
        self._seen = self._peek()
        self._limit = 5
        self._label = "ready"

    def _peek(self) -> int:
        if self._label is None:
            return self._limit

        return -1


class NeverAssigned:
    count: int
    ratio: float
    flag: bool
    note: str | None

    def __init__(self) -> None:
        pass


def test_read_before_assignment_is_empty() -> None:
    owner = ReadsDuringInit()
    assert owner._seen == 0
    assert owner._limit == 5
    assert owner._label == "ready"


def test_never_assigned_field_is_empty() -> None:
    owner = NeverAssigned()
    assert owner.count == 0
    assert owner.ratio == 0.0
    assert not owner.flag
    assert owner.note is None


def __main__() -> int:
    test_read_before_assignment_is_empty()
    test_never_assigned_field_is_empty()
    return 0
