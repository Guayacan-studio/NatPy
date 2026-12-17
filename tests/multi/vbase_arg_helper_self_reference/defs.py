from __future__ import annotations
from typing import Callable, Optional


class Base:
    value: int

    def __init__(self, value: int = 0) -> None:
        self.value = value


# `Middle`'s own `super().__init__()` argument is a computed expression (a conditional
# passing `self` to a `Callable`-typed parameter), not a plain own-param forward -- exactly
# the shape emit_header.cpp's collect_vbase_arg_helper_specs / emit_source.cpp's matching
# definition generate a `__vbase_arg_value` static helper for, so `main.py`'s `Leaf` (a
# further, cross-module subclass) can recompute this same virtual-base-init argument itself
# (C++'s virtual-base-init rule: the most-derived class initializes every virtual base
# directly). The helper is `static` -- it has no `this` -- so the `self` reference inside
# `callback(self)`, copied verbatim from this real constructor's own body, used to compile
# to a bare, invalid `this` inside that static function ("invalid use of 'this' outside of
# a non-static member function").
class Middle(Base):
    def __init__(self, callback: Optional[Callable[[Middle], int]] = None) -> None:
        super().__init__(value=callback(self) if callback is not None else 7)
