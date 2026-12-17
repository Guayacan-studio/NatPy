# Entry module: imports `IntList` from `defs` (`type IntList = list[int]`)
# AND declares its own, differently-shaped `type IntList = list[str]`. Per
# type-aliases.md §4's shadowing rule, a same-module alias always wins over
# an imported one of the same name -- every bare `IntList` annotation *in this
# module* must resolve to `list[str]`, never `list[int]`, regardless of the
# `from defs import IntList` line above. `defs.sum_ints` (which uses `defs`'s
# own `IntList` internally) still works unaffected, proving the shadow is
# per-importing-module, not a mutation of `defs`'s own scope.
from __future__ import annotations
from defs import IntList, sum_ints

type IntList = list[str]

def joined(xs: IntList) -> str:
    result: str = ""
    for x in xs:
        result += x
    return result

words: IntList = ["a", "b", "c"]

def __main__() -> int:
    assert joined(words) == "abc"

    assert sum_ints([1, 2, 3]) == 6
    return 0
