# natpy-test: kind=error expect=error
# summary: `return` inside `finally` is a compile-time error -- it would discard an
#          in-flight exception (PEP 765; exceptions.md §2)
# expect-error: 'return' inside 'finally' is not allowed
from __future__ import annotations

def guarded(n: int) -> int:
    try:
        n += 1
    finally:
        return n

def __main__() -> int:
    return guarded(1)
