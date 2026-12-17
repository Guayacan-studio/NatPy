# natpy-test: kind=error expect=error
# summary: `break` that leaves a `finally` block is a compile-time error (PEP 765); a loop
#          fully inside the finally is fine
# expect-error: 'break' inside 'finally' is not allowed
from __future__ import annotations

def __main__() -> int:
    total: int = 0
    for i in range(3):
        try:
            total += i
        finally:
            for j in range(2):
                if j == 1:
                    break
            if i == 1:
                break
    return total
