from __future__ import annotations


# `Base`'s own `__init__` is keyword-only-only (mirrors a real-world UI `Panel`-style base
# whose entire constructor is `*`-only kwargs) -- the shape that exposed a regression where
# `Mid`'s own kwonly params were bundled into a packed `__kw` struct parameter on the
# `__vbase_arg_*` helper's DECLARATION (emit_header.cpp's collect_vbase_arg_helper_specs),
# but the CALL SITE (emit_source.cpp's collect_transitive_vbase_inits) still passed every
# param individually, unpacked -- "too many arguments to function call" ("expected at most
# 2, have N", N being however many real params `Mid.__init__` declares plus 1).
class Base:
    _a: int
    _b: int
    _items: list[int]

    def __init__(
        self,
        *,
        a: int = 0,
        b: int = 0,
        items: list[int] | None = None,
    ) -> None:
        self._a = a
        self._b = b
        self._items = []
        if items is not None:
            self._items.extend(items)

    @property
    def a(self) -> int:
        return self._a

    @property
    def b(self) -> int:
        return self._b

    @property
    def items(self) -> list[int]:
        return self._items
