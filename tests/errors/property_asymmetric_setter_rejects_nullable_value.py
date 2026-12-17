# natpy-test: kind=error expect=error error-stage=check
# summary: a possibly-None value written through an asymmetric @property whose setter takes a
#          non-nullable type is rejected, even though the getter itself returns `Item | None`
# exercises: classes-inheritance.md §7, nullability.md
# expect-error: value may be None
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
    a = Host()
    b = Host()
    b.content = a.content  # `Item | None` into the setter's non-nullable `Item`
    return 0
