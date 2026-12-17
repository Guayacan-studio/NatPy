from __future__ import annotations

from relay import decorator


@decorator
def increment(value: int) -> int:
    return value + 1
