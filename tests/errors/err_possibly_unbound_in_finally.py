# natpy-test: kind=error expect=error error-stage=check
# summary: a `finally` block runs even when the `try` body raised before binding a name, so reading that name inside the `finally` is a possibly-unbound error (a read of it after the whole statement would be fine)
# expect-error: possibly unbound
from __future__ import annotations


def compute() -> int:
    return 1


def f() -> int:
    try:
        a = compute()
    finally:
        print(a)
        c = 2
    return a + c
