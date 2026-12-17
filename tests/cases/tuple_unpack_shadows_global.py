# natpy-test: kind=case expect=run
# summary: a tuple-unpack target reusing a module-level global's name binds a fresh local of its
#   own inferred type instead of reusing the global's declared class type
# exercises: 04-compiler-internals/known-gaps.md, tuple.md
from __future__ import annotations
from test_registry import ITestRegistry


class Vector:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


# module-level global named `g`, of a class type -- the local unpack target below reuses this
# exact name, and must NOT be typed as Vector just because a same-named global exists.
g: Vector = Vector(1, 2)


def use_divmod_shadowing_global() -> int:
    a, g = divmod(17, 5)
    return a + g


def test_tuple_unpack_local_shadows_global_with_different_type() -> None:
    result: int = use_divmod_shadowing_global()
    assert result == 3 + 2
    # the module-level global is untouched by the function-local shadow above.
    assert g.x == 1
    assert g.y == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_tuple_unpack_local_shadows_global_with_different_type,
        test_tuple_unpack_local_shadows_global_with_different_type.__name__,
    )
