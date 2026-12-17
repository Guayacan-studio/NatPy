# `cross_module_final_method_violation` (NEGATIVE): `Base.foo` is @final in
# base_mod.py (the class itself is an ordinary, subclassable class); a
# subclass overriding `foo` from a *different* module must be rejected --
# this needs ResolvedFunction::is_final to survive into Base's cross-module
# ClassInterface, since FunctionSig::is_final never leaves the declaring
# module's own outline.
from __future__ import annotations
from base_mod import Base


class Derived(Base):
    def foo(self) -> int:
        return 2
