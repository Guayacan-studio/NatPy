# natpy-test: kind=error expect=error error-stage=check
# summary: a @value_type with no `__hash__` -- an `eq=False` dataclass, or a frozen one with such a field -- would
#   hash by identity in CPython, which a value does not have: using one as a dict key, a set member or with
#   `hash()` is a check error (a non-frozen `eq=True` one is fine: it raises CPython's TypeError when hashed)
# exercises: 01-type-system/value-vs-reference.md, 01-type-system/classes-inheritance.md
# expect-error: 'P' cannot be hashed as a set member: a @value_type has no identity to hash by
# expect-error: 'P' cannot be hashed as a dict key: a @value_type has no identity to hash by
# expect-error: 'P' cannot be hashed by hash(): a @value_type has no identity to hash by

from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type


@value_type
@dataclass(eq=False, frozen=True)
class P:
    x: float


@value_type
@dataclass(frozen=True)
class W:
    p: P


def __main__() -> int:
    s = {P(1.0)}
    d: dict[tuple[W, int], int] = {}
    print(len(s), len(d), hash(P(2.0)))
    return 0
