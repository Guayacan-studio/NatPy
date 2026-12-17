# `cross_module_type_alias_shadowing`: defines `type IntList = list[int]`,
# imported by the entry module -- which also declares its OWN, differently-
# shaped `type IntList = list[str]`. The entry module's local alias must
# shadow the imported one of the same name (type-aliases.md §4's shadowing
# rule: local always wins).
from __future__ import annotations

type IntList = list[int]


def sum_ints(xs: IntList) -> int:
    result: int = 0
    for x in xs:
        result += x
    return result
