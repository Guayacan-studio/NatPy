# natpy-test: kind=error expect=error error-stage=check
# summary: reading, writing or calling a member `object` does not have is CPython's AttributeError, caught statically -- narrow the value with isinstance() first
# expect-error: 'object' object has no attribute 'name'
from __future__ import annotations


def describe(o: object) -> str:
    return o.name


def touch(o: object) -> None:
    o.count = 1
    o.reset()


def __main__() -> int:
    print(describe(1))
    return 0
