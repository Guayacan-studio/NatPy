# natpy-test: kind=error expect=error error-stage=check
# summary: containers whose elements have no order between them, and dicts, cannot be ordered
# expect-error: '<' not supported between 'list[object]' and 'list[str]'
# expect-error: '<' not supported between 'tuple[int, str]' and 'tuple[int, int]'
# expect-error: '<' not supported between 'dict[str, int]' and 'dict[str, float]'
from __future__ import annotations


def __main__() -> int:
    objects: list[object] = [1]
    names: list[str] = ["a"]
    ints: dict[str, int] = {}
    floats: dict[str, float] = {}
    if objects < names or (1, "a") < (1, 2) or ints < floats:
        return 1
    return 0
