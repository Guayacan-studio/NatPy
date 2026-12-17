# natpy-test: kind=error expect=error error-stage=resolve
# summary: in a cooperative diamond, CPython's super() in a base follows the instance's MRO into a sibling class, while NatPy resolves super() statically from the base alone -- rejected rather than silently skipping the sibling
# expect-error: class 'D' puts 'C' after 'B' in its method resolution order
from __future__ import annotations


class A:
    def who(self) -> str:
        return "A"


class B(A):
    def who(self) -> str:
        return "B>" + super().who()


class C(A):
    def who(self) -> str:
        return "C>" + super().who()


class D(B, C):
    def who(self) -> str:
        return "D>" + super().who()


def __main__() -> int:
    print(D().who())
    return 0
