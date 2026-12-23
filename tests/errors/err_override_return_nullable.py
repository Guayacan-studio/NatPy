# natpy-test: kind=error expect=error error-stage=resolve
# summary: an override cannot return None where the base promises a value
# expect-error: 'Label.value' overrides a method that returns 'str' and cannot return 'str | None'
from __future__ import annotations


class Item:
    def value(self) -> str:
        return "a"


class Label(Item):
    def value(self) -> str | None:
        return None


def __main__() -> int:
    print(Label().value())
    return 0
