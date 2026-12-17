# natpy-test: kind=error expect=error error-stage=resolve
# summary: an override of a NoReturn method must be declared NoReturn too: a call through the base is taken never to complete (control-flow.md §5)
# expect-error: 'Quiet.fail' overrides a method declared NoReturn and must be declared NoReturn too
from __future__ import annotations
from typing import NoReturn


class Loud:
    def fail(self) -> NoReturn:
        raise ValueError("loud")


class Quiet(Loud):
    def fail(self) -> None:
        pass


def __main__() -> int:
    return 0
