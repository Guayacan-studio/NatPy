# `cross_module_generic_base_value_type_arg`: a generic class and a `@value_type` dataclass,
# defined here so the entry module's own subclass subscripts `Box[Vec2]` in ITS base-class
# list, cross-module.
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@value_type
@dataclass(frozen=True)
class Vec2:
    x: float = 0.0
    y: float = 0.0


class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value
