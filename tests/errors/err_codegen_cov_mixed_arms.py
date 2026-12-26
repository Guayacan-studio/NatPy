# natpy-test: kind=error expect=error error-stage=check
# summary: a conditional between a function and a value of another type has no type
# expect-error: the arms of this conditional are a function and 'int', which no type both are
from __future__ import annotations


def __main__() -> int:
    k = 1
    print(1 if k else (lambda q: q + k))
    f = (lambda q: q) if k else 2
    print(f is None)
    return 0
