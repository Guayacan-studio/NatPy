# natpy-test: kind=error expect=error
# summary: a `property.__get__`-shaped virtual call (declared `-> object | None` on the abstract
#   descriptor base) returned directly against a non-nullable `-> object` is rejected at --check,
#   not left to surface only as a cryptic C++ NullableRef<T>->Ref<T> conversion error later.
# expect-error: cannot use a possibly-None value
from __future__ import annotations
from dataclasses import dataclass


class Holder:
    _v: int

    def __init__(self, v: int) -> None:
        self._v = v

    @property
    def value(self) -> int:
        return self._v


@dataclass(frozen=True)
class Ref:
    target: Holder
    prop: property

    def get(self) -> object:
        return self.prop.__get__(self.target)  # object | None into a non-nullable object -> error
