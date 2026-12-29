# natpy-test: kind=error expect=error error-stage=check
# summary: deepcopy/asdict/astuple/is_dataclass/replace/array called with an argument shape they do not support (extra memo/factory, missing or extra positional) are NatPy diagnostics by identity, in both the name and the module-attribute spelling
# exercises: 05-stdlib/scope-triage.md, sema/checker.cpp's type_of_stdlib_intrinsic
# expect-error: deepcopy() takes exactly 1 argument (2 given); the 'memo' argument is not supported
# expect-error: asdict() takes exactly 1 argument (2 given); 'dict_factory' is not supported
# expect-error: astuple() takes exactly 1 argument (2 given); 'tuple_factory' is not supported
# expect-error: is_dataclass() missing 1 required positional argument: 'obj'
# expect-error: deepcopy() missing 1 required positional argument: 'x'
# expect-error: asdict() missing 1 required positional argument: 'obj'
# expect-error: replace() missing 1 required positional argument: 'obj'
# expect-error: replace() takes 1 positional argument but 2 were given
# expect-error: array() missing 1 required positional argument: 'typecode'
from __future__ import annotations

import copy
import dataclasses
from array import array
from copy import deepcopy
from dataclasses import asdict, astuple, is_dataclass, replace, dataclass


@dataclass
class P:
    x: int


def __main__() -> int:
    p = P(1)
    a = deepcopy(p, p)
    b = asdict(p, dict_factory=dict)
    c = is_dataclass()
    d = astuple(p, tuple_factory=tuple)
    e = deepcopy()
    f = asdict()
    g = replace()
    h = replace(p, 1)
    i = replace(x=1)
    j = array()
    k = copy.deepcopy(p, p)
    m = dataclasses.asdict(p, dict_factory=dict)
    n = dataclasses.is_dataclass()
    o = dataclasses.replace(p, p)
    return 0
