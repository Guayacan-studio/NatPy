# natpy-test: kind=error expect=error error-stage=check
# summary: an object has no order with a value of another static type (`==` compares with what it holds)
# expect-error: object
from __future__ import annotations


def consume(o: object) -> bool:
    x: int = 5
    return o < x
