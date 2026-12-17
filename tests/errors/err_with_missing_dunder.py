# natpy-test: kind=error expect=error error-stage=check
# summary: `with` statement target must declare both __enter__ and __exit__
# expect-error: __enter__
from __future__ import annotations


class NotAContextManager:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def __main__() -> int:
    obj: NotAContextManager = NotAContextManager(5)
    with obj:
        pass
    return 0
