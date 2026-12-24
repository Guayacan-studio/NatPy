# natpy-test: kind=error expect=error
# summary: a field of a frozen dataclass is assigned by nothing outside its own `__init__`, through a variable, a
#   temporary, a base's field or an augmented assignment; a field of a @value_type is assigned only where the value lives
# exercises: 01-type-system/classes-inheritance.md §5, 01-type-system/value-vs-reference.md §2c
# expect-error: "message":"cannot assign to field 'major': 'Ver' is a frozen dataclass; build a changed copy with dataclasses.replace(...)","file":"err_field_store_unstorable.py","line":46
# expect-error: "file":"err_field_store_unstorable.py","line":47
# expect-error: "file":"err_field_store_unstorable.py","line":48
# expect-error: "file":"err_field_store_unstorable.py","line":50
# expect-error: "message":"cannot assign to field 'x' of a copy: 'P' is a @value_type, and this expression hands one out by value; assign it to a variable first, or store a changed value back","file":"err_field_store_unstorable.py","line":51
# expect-error: "file":"err_field_store_unstorable.py","line":52
from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type


@dataclass(frozen=True)
class Ver:
    major: int


@dataclass(frozen=True)
class Tagged(Ver):
    tag: str


@value_type
@dataclass
class P:
    x: int


def make() -> P:
    return P(1)


class Shelf:
    @property
    def top(self) -> P:
        return P(1)


def __main__() -> int:
    v = Ver(1)
    v.major = 3
    Ver(2).major = 4
    v.major += 1
    t = Tagged(1, "a")
    t.major = 2
    make().x = 3
    Shelf().top.x += 3
    return 0
