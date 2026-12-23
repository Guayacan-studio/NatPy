# natpy-test: kind=error expect=error error-stage=resolve
# summary: an override cannot return a type the base's result cannot hold
# expect-error: 'Label.value' overrides a method that returns 'int' and cannot return 'str'
from __future__ import annotations


class Item[T]:
    def value(self) -> int:
        return 1


class Label(Item[str]):
    def value(self) -> str:
        return "a"


def __main__() -> int:
    print(Label().value())
    return 0
