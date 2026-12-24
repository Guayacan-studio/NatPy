# natpy-test: kind=error expect=error error-stage=check
# summary: isinstance against a Protocol without @runtime_checkable, a TypeError in CPython
# expect-error: isinstance() against the Protocol 'Plain' needs '@runtime_checkable' on it
from typing import Protocol


class Plain(Protocol):
    def draw(self) -> str: ...


def __main__() -> int:
    x: object = 1
    return 1 if isinstance(x, (str, Plain)) else 0
