from __future__ import annotations
from base_mod import Base


# `Mid`'s own `super().__init__()` call forwards `items` as a COMPUTED expression (not a
# bare own-param Name), same shape as vbase_deep_chain_computed_arg_unforwardable's `Mid`,
# but here every one of `Mid`'s and `Base`'s own params is keyword-only -- triggering the
# packed-`__kw`-struct calling convention on the synthesized `__vbase_arg_*` helpers that the
# plain-positional-only shape next door never exercises.
class Mid(Base):
    def __init__(self, *, x: int = 0, items: list[int] | None = None) -> None:
        super().__init__(a=x, b=x + 1, items=list(items) if items is not None else [])
