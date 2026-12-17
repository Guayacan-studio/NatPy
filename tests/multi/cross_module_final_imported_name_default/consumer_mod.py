from __future__ import annotations
from limits_mod import _COUNT


# `_COUNT` is only IMPORTED here, not declared -- this module's own `variables`/
# `constexpr_final_var_text` (driver.cpp) never carries it, unlike the
# cross_module_final_default_synthesized_ctor case where the constant IS declared
# in the callee's own module. Widget.__init__ is an ordinary (non-inherited)
# constructor -- exercises the declaration-site half (type_mapping.cpp's
# render_final_name_default), not the synthesized-delegating-ctor path.
class Widget:
    a: int
    n: int
    extra: int

    def __init__(self, a: int, n: int = _COUNT, extra: int = 0) -> None:
        self.a = a
        self.n = n
        self.extra = extra
