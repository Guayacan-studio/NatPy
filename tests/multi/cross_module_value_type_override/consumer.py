# `cross_module_value_type_override` (NEGATIVE): `Base` is a @value_type in
# base_mod.py; overriding its `greet` method from a *different* module must
# be rejected exactly like the own-module case (validate.cpp's
# check_value_type_no_override), by falling back to the imported base's
# already-resolved ClassInterface.methods when TypeResolver::
# own_class_method_names' own-module-only lookup misses.
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type
from base_mod import Base


@dataclass(frozen=True)
@value_type
class Child(Base):
    y: int

    def greet(self) -> None:
        pass
