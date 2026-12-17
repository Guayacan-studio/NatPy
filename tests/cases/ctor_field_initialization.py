# natpy-test: kind=case expect=run
# summary: __init__ is an ordinary method body -- a field's first assignment may sit after a guard clause, inside a branch, a loop or a try, be computed from a local, be reassigned, or come before super().__init__(); every field (Ref, str, @value_type, tuple, type parameter, property-backed) reaches its value in Python source order, with the side effects of the statements around it interleaved exactly as CPython runs them
# exercises: 01-type-system/classes-inheritance.md, 01-type-system/value-vs-reference.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import final

from natpy import value_type
from test_registry import ITestRegistry


class Collection:
    size: int

    def __init__(self, size: int) -> None:
        self.size = size


@value_type
@final
@dataclass(frozen=True)
class Model:
    speed: float
    drag: float


# Every construction appends its own marker, so a fixture can assert on the
# exact order the statements around a field assignment ran in.
TRACE: list[str] = []


class Traced:
    label: str

    def __init__(self, label: str) -> None:
        self.label = label
        TRACE.append(label)


class GuardedOwner:
    """A non-nullable reference field assigned only after a raise guard."""

    __items: Collection

    def __init__(self, a: int = 0, b: int = 0) -> None:
        if a and b:
            raise ValueError("Cannot set both a and b.")

        self.__items = Collection(a)

    @property
    def items(self) -> Collection:
        return self.__items


class LateValueTypeOwner:
    """A @value_type field (no C++ default constructor) assigned last."""

    _speed: float
    _drag: float
    _model: Model

    def __init__(self, speed: float) -> None:
        self._speed = speed
        self._drag = self._speed / 2
        if self._drag > 10.0:
            self._drag = 10.0

        self._model = Model(speed=self._speed, drag=self._drag)


class TextOwner:
    """A `str` field built from a local computed earlier in the body."""

    _text: str
    _length: int

    def __init__(self, name: str) -> None:
        prefix = "Hello, "
        self._text = prefix + name
        self._length = len(self._text)


class BranchOwner:
    """The same field assigned in both arms of an if/else."""

    _items: Collection
    _tag: str

    def __init__(self, big: bool) -> None:
        if big:
            self._items = Collection(100)
            self._tag = "big"
        else:
            self._items = Collection(1)
            self._tag = "small"


class LoopOwner:
    """A field first assigned inside a loop, then again inside a try."""

    _last: Collection
    _total: int

    def __init__(self, sizes: list[int]) -> None:
        self._total = 0
        for size in sizes:
            self._last = Collection(size)
            self._total += size

        try:
            self._last = Collection(self._total)
        except ValueError:
            self._last = Collection(0)


class ReassignedOwner:
    """A field assigned twice: the second assignment wins."""

    _items: Collection

    def __init__(self) -> None:
        self._items = Collection(1)
        self._items = Collection(2)


class OrderedOwner:
    """Field values and plain statements interleaved -- source order rules."""

    # Declared in the opposite order to the one __init__ assigns them in, so a
    # member-initializer-list hoist would visibly reorder their construction.
    second: Traced
    first: Traced

    def __init__(self) -> None:
        TRACE.append("start")
        self.first = Traced("first")
        TRACE.append("middle")
        self.second = Traced("second")
        TRACE.append("end")


class PropertyBacked:
    """`self.<property> = value` assigning straight through to its backing field."""

    __width: int

    def __init__(self, width: int) -> None:
        self.width = width

    @property
    def width(self) -> int:
        return self.__width

    @width.setter
    def width(self, value: int) -> None:
        self.__width = value


class KeywordOnlyOwner:
    """Keyword-only parameters feeding both a hoistable and a late field."""

    _items: Collection
    _label: str

    def __init__(self, *, size: int = 3, label: str | None = None) -> None:
        self._items = Collection(size)
        if label is None:
            self._label = "unnamed"
        else:
            self._label = label


class Box[T]:
    """A type-parameter-typed field assigned after a non-field statement."""

    _value: T
    _hits: int

    def __init__(self, value: T) -> None:
        self._hits = 0
        seen = 1
        self._value = value
        self._hits = seen


class TupleOwner:
    """A tuple of references -- no C++ default state either."""

    _pair: tuple[Collection, str]

    def __init__(self, size: int) -> None:
        if size < 0:
            raise ValueError("negative")

        self._pair = (Collection(size), "pair")


class Base:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag
        TRACE.append("base:" + tag)


class AssignsBeforeSuper(Base):
    """Fields assigned before the base initializer, as CPython allows."""

    rows: dict[str, int]
    note: Traced

    def __init__(self) -> None:
        self.rows = {"a": 1}
        self.note = Traced("note")
        super().__init__("derived")


class Visibility(Enum):
    VISIBLE = "visible"
    HIDDEN = "hidden"


class EnumFieldAfterAnnotatedLead:
    """A leading `self.f: T = expr` (AnnAssign) isn't a hoistable candidate, so it ends the run at
    statement 0 -- nothing hoists, and every field, including this Enum-typed one, is late-
    initialized and assigned from its own body statement. A plain `Enum` has no default state (its
    only constructor takes a `Value`), so its late-init empty state relies on the type itself
    supplying one (emit_header.cpp's `explicit T(LateInit)` on the enum struct)."""

    parent: EnumFieldAfterAnnotatedLead | None
    visibility: Visibility

    def __init__(self, visibility: Visibility = Visibility.VISIBLE) -> None:
        self.parent: EnumFieldAfterAnnotatedLead | None = None
        self.visibility = visibility


class Unassigned:
    """A field no statement assigns keeps a defined empty value, never garbage."""

    count: int
    ratio: float
    flag: bool
    name: str | None

    def __init__(self) -> None:
        self.count = 1

    def fill(self) -> None:
        self.name = "filled"


def test_field_after_raise_guard() -> None:
    owner = GuardedOwner(a=1)
    assert owner.items.size == 1
    raised = False
    try:
        GuardedOwner(a=1, b=2)
    except ValueError:
        raised = True

    assert raised


def test_late_value_type_field() -> None:
    mover = LateValueTypeOwner(4.0)
    assert mover._model.speed == 4.0
    assert mover._model.drag == 2.0
    capped = LateValueTypeOwner(40.0)
    assert capped._model.drag == 10.0


def test_field_from_local() -> None:
    owner = TextOwner("world")
    assert owner._text == "Hello, world"
    assert owner._length == 12


def test_field_assigned_in_both_branches() -> None:
    assert BranchOwner(True)._items.size == 100
    assert BranchOwner(True)._tag == "big"
    assert BranchOwner(False)._items.size == 1
    assert BranchOwner(False)._tag == "small"


def test_field_assigned_in_loop_and_try() -> None:
    owner = LoopOwner([1, 2, 3])
    assert owner._total == 6
    assert owner._last.size == 6


def test_field_reassigned() -> None:
    assert ReassignedOwner()._items.size == 2


def test_source_order_is_preserved() -> None:
    TRACE.clear()
    owner = OrderedOwner()
    assert owner.first.label == "first"
    assert owner.second.label == "second"
    assert TRACE == ["start", "first", "middle", "second", "end"]


def test_property_backed_field() -> None:
    assert PropertyBacked(7).width == 7


def test_keyword_only_fields() -> None:
    assert KeywordOnlyOwner()._items.size == 3
    assert KeywordOnlyOwner()._label == "unnamed"
    assert KeywordOnlyOwner(size=5, label="five")._items.size == 5
    assert KeywordOnlyOwner(size=5, label="five")._label == "five"


def test_type_parameter_field() -> None:
    box = Box[Collection](Collection(9))
    assert box._value.size == 9
    assert box._hits == 1
    text_box = Box[str]("boxed")
    assert text_box._value == "boxed"


def test_tuple_field() -> None:
    owner = TupleOwner(4)
    assert owner._pair[0].size == 4
    assert owner._pair[1] == "pair"


def test_fields_assigned_before_super() -> None:
    TRACE.clear()
    owner = AssignsBeforeSuper()
    assert owner.rows["a"] == 1
    assert owner.note.label == "note"
    assert owner.tag == "derived"
    assert "note" in TRACE
    assert "base:derived" in TRACE


def test_enum_field_after_annotated_lead() -> None:
    owner = EnumFieldAfterAnnotatedLead()
    assert owner.parent is None
    assert owner.visibility == Visibility.VISIBLE
    hidden = EnumFieldAfterAnnotatedLead(Visibility.HIDDEN)
    assert hidden.visibility == Visibility.HIDDEN


def test_unassigned_field_is_empty() -> None:
    owner = Unassigned()
    assert owner.count == 1
    owner.fill()
    assert owner.name == "filled"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_field_after_raise_guard, test_field_after_raise_guard.__name__)
    registry.add_test_method(test_late_value_type_field, test_late_value_type_field.__name__)
    registry.add_test_method(test_field_from_local, test_field_from_local.__name__)
    registry.add_test_method(test_field_assigned_in_both_branches, test_field_assigned_in_both_branches.__name__)
    registry.add_test_method(test_field_assigned_in_loop_and_try, test_field_assigned_in_loop_and_try.__name__)
    registry.add_test_method(test_field_reassigned, test_field_reassigned.__name__)
    registry.add_test_method(test_source_order_is_preserved, test_source_order_is_preserved.__name__)
    registry.add_test_method(test_property_backed_field, test_property_backed_field.__name__)
    registry.add_test_method(test_keyword_only_fields, test_keyword_only_fields.__name__)
    registry.add_test_method(test_type_parameter_field, test_type_parameter_field.__name__)
    registry.add_test_method(test_tuple_field, test_tuple_field.__name__)
    registry.add_test_method(test_fields_assigned_before_super, test_fields_assigned_before_super.__name__)
    registry.add_test_method(test_enum_field_after_annotated_lead, test_enum_field_after_annotated_lead.__name__)
    registry.add_test_method(test_unassigned_field_is_empty, test_unassigned_field_is_empty.__name__)
