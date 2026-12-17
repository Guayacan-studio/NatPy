# Entry module: imports a PEP 695 `type` alias across a module boundary
# (`from defs import IntList`) and uses it directly in its own annotation
# (type-aliases.md's "Resolved" section on cross-module alias visibility),
# plus a plain re-use of the aliased function/variable it also imports.
from __future__ import annotations
from defs import IntList, MaybeInt, total, describe

nums: IntList = [1, 2, 3, 4]

def doubled_list(xs: IntList) -> IntList:
    result: IntList = []
    for x in xs:
        result.append(x * 2)
    return result

def __main__() -> int:
    assert total(nums) == 10

    n: MaybeInt = None
    assert describe(n) == "none"
    n = 5
    assert describe(n) == "value"

    doubled: IntList = doubled_list(nums)
    assert total(doubled) == 20
    assert len(doubled) == 4
    assert doubled[0] == 2
    assert doubled[3] == 8
    return 0
