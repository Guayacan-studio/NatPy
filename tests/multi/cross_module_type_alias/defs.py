# `cross_module_type_alias`: defines a PEP 695 `type` alias plus a function
# that uses it in a parameter/return annotation and a module-level variable
# typed with it, all imported by the entry module.
from __future__ import annotations

type IntList = list[int]
type MaybeInt = int | None


def total(xs: IntList) -> int:
    result: int = 0
    for x in xs:
        result += x
    return result


def describe(n: MaybeInt) -> str:
    if n is not None:
        return "value"
    return "none"
