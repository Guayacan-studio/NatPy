# natpy-test: kind=error expect=error
# summary: `continue` that leaves a `finally` block is a compile-time error (PEP 765)
# expect-error: 'continue' inside 'finally' is not allowed
from __future__ import annotations

def __main__() -> int:
    total: int = 0
    for i in range(3):
        try:
            total += i
        finally:
            continue
    return total
