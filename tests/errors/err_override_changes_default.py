# natpy-test: kind=error expect=error error-stage=check
# summary: CPython takes an omitted argument's default from the method that runs, a C++ default argument from the method the call names -- an override that changes its base's default is rejected rather than silently taking the base's default through a base-typed call
# expect-error: override 'Derived.scale' changes the default of 'factor' from the one 'Base.scale' declares
from __future__ import annotations


class Base:
    def scale(self, x: int, factor: int = 2) -> int:
        return x * factor


class Derived(Base):
    def scale(self, x: int, factor: int = 10) -> int:
        return x * factor + 1


def __main__() -> int:
    b: Base = Derived()
    return b.scale(3)
