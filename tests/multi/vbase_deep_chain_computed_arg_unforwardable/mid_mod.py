from __future__ import annotations
from base_mod import Base


# `Mid`'s own params are mostly plain pass-throughs (a..f), but `items` is a
# computed expression, not a bare forwarded param -- neither the pure-forward
# nor the subset-forward structural shapes codegen recognizes apply, and a
# most-derived class reaching `Base` (an all-defaulted, so *not*
# non-default-constructible) through `Mid` cannot statically re-derive that
# expression's text across the module boundary. It CAN, however, statically
# know the *value* -- it's fully determined by Mid's own params at Mid's own
# compile time -- so codegen threads it through a synthesized
# `Mid::__vbase_arg_items(...)` static helper instead (emit_header.cpp's
# collect_vbase_arg_helper_specs / emit_source.cpp's matching definition and
# collect_transitive_vbase_inits call site).
class Mid(Base):
    def __init__(
        self,
        x: int,
        a: int = 0,
        b: int = 0,
        c: int = 0,
        d: int = 0,
        e: int = 0,
        f: int = 0,
    ) -> None:
        super().__init__(a=a, b=b, c=c, d=d, e=e, f=f, items=[x, x + 1])
