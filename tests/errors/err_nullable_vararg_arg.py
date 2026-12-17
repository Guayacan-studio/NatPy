# natpy-test: kind=error expect=error error-stage=check
# summary: a `T | None` value passed to a non-nullable `*args: object` parameter is a compile-time error
# expect-error: non-nullable parameter '*args'
from __future__ import annotations


def f(template: str, value: object | None) -> str:
    return template.format(value)
