# natpy-test: kind=error expect=error error-stage=check
# summary: a write through an asymmetric @property is checked against the setter's value type, not
#          the getter's: the getter returns `Item | None` but the setter takes a non-nullable `Item`
# exercises: classes-inheritance.md §7
# expect-error: cannot assign None to a value of type 'Item'
from __future__ import annotations


class Item:
    pass


class Host:
    _item: Item | None

    def __init__(self) -> None:
        self._item = None

    @property
    def content(self) -> Item | None:
        return self._item

    @content.setter
    def content(self, value: Item) -> None:
        self._item = value


def __main__() -> int:
    h = Host()
    h.content = None  # the setter's value type is non-nullable
    return 0
