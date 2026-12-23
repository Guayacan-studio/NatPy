# natpy-test: kind=error expect=error error-stage=check
# summary: a type argument that does not satisfy its parameter's bound is rejected wherever the instantiation is named --
#   a field, a signature, a base class, a local annotation -- and so is an enclosing generic's own unbounded parameter
# expect-error: type argument 'Plain' does not satisfy the bound 'Component' of type parameter 'C' of 'Store'
# expect-error: type parameter 'U' does not satisfy the bound 'Component' of type parameter 'C' of 'Store' -- give it that bound, '[U: Component]'
# expect-error: type argument 'Plain' does not satisfy the bound 'Sized' of type parameter 'S' of 'Measured': it has no 'size'
# expect-error: type argument 'Computed' does not satisfy the bound 'Sized' of type parameter 'S' of 'Measured': its 'size' is a property, where the Protocol declares a plain attribute
# expect-error: cannot infer the type arguments of 'Store()' -- write them, e.g. 'Store[Component]()', or annotate the variable
from __future__ import annotations

from typing import Protocol


class Component:
    entity: int = -1


class Plain:
    n: int = 0


class Computed:
    @property
    def size(self) -> int:
        return 1


class Store[C: Component]:
    def count(self) -> int:
        return 0


class Sized(Protocol):
    size: int


class Measured[S: Sized]:
    def count(self) -> int:
        return 0


class World:
    plains: Store[Plain] | None = None


class Sub[U](Store[U]):
    pass


def total(m: Measured[Plain], n: Measured[Computed]) -> int:
    return m.count() + n.count()


def make() -> int:
    s = Store()
    return s.count()
