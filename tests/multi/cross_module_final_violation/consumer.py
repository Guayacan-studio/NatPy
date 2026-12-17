# `cross_module_final_violation` (NEGATIVE): `Base` is @final in base_mod.py;
# subclassing it from a *different* module must be rejected exactly like the
# own-module case (validate.cpp's check_final_not_violated), by resolving the
# imported base's already-resolved ClassInterface.is_final rather than only
# ever finding it in this module's own outline.
from __future__ import annotations
from base_mod import Base


class Derived(Base):
    pass
