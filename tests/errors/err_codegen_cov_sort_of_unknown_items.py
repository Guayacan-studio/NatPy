# natpy-test: kind=error expect=error error-stage=resolve
# summary: a list of a type that does not exist is only that error, also where it is sorted
# expect-error: unresolved type name 'Nmae'
from __future__ import annotations


def __main__() -> int:
    names: list[Nmae] = []
    names.sort()
    names.sort(key=lambda n: n)
    print(len(sorted(names)))
    return 0
