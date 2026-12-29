# natpy-test: kind=error expect=error error-stage=check
# summary: asdict/astuple/replace of a non-dataclass value, replace with an unknown field, and deepcopy of an unsupported type are NatPy diagnostics
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's type_of_stdlib_intrinsic
# expect-error: asdict() argument must be a @dataclass instance
# expect-error: astuple() argument must be a @dataclass instance
# expect-error: replace() argument must be a @dataclass instance
# expect-error: replace() got an unexpected field 'y'
# expect-error: deepcopy() does not support type 'object'
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, astuple, dataclass, replace


@dataclass
class P:
    x: int


class Plain:
    x: int

    def __init__(self) -> None:
        self.x = 1


def __main__() -> int:
    p = P(1)
    a = asdict(3)
    b = astuple(Plain())
    c = replace(Plain(), x=2)
    d = replace(p, y=2)
    e = deepcopy(object())
    return 0
