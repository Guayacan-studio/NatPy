# natpy-test: kind=error expect=error error-stage=check
# summary: a tuple display's elements, and a ternary's branches, are each checked against the slot they convert to
# expect-error: 'tuple[int, tuple[int, str]]' is not assignable to 'tuple[int, _VarTuple[int]]'
# expect-error: 'tuple[str]' is not assignable to '_VarTuple[int]'
# expect-error: a possibly-None element in a 'set[object]' whose element type is not nullable
# expect-error: 'str' is not assignable to 'int'
from __future__ import annotations


def pick(wide: bool) -> tuple[int, ...]:
    return (1, 2) if wide else ("a",)


def __main__() -> int:
    nested: tuple[int, tuple[int, ...]] = (1, (2, "a"))
    present: set[object] = set((1, "a", None))
    print(present)
    n: int = 0
    m: int = 0
    n, m = "x", 1
    return len(nested) + n + m + len(pick(True))
