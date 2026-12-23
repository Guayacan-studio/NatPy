# natpy-test: kind=error expect=error error-stage=resolve
# summary: an override must take every call its base method accepts: one that drops, renames or newly requires a
#   parameter, or whose new parameter the base's `*args` / `**kwargs` could fill, is rejected rather than bypassed by a
#   call through the base (classes-inheritance.md §5d)
# expect-error: 'Derived.step' overrides 'Base.step' and takes no parameter named 'ticks'
# expect-error: 'Derived.fewer' overrides 'Base.fewer' and takes no parameter for 'y'
# expect-error: 'Derived.more' overrides 'Base.more' and requires a parameter 'y' that method does not have
# expect-error: 'Derived.rest' overrides 'Base.rest' and adds 'y', which an item of the call's '*xs' may fill
# expect-error: 'Derived.named' overrides 'Base.named' and adds 'y', which an entry of the call's '**kw' may fill
# expect-error: 'Derived.optional' overrides 'Base.optional' and collects 'x', which a call may omit there, in '*xs'
# expect-error: 'Derived.items' overrides 'Base.items' and takes no '*xs'
# expect-error: 'Derived.width' overrides 'Base.width' with an incompatible parameter 'value': 'int' is narrower than 'float'
# expect-error: 'Derived.__call__' overrides 'Base.__call__' and changes its keyword-only parameters
from __future__ import annotations


class Base:
    def step(self, *, frames: int = 1, ticks: int = 2) -> int:
        return frames + ticks

    def fewer(self, x: int, y: int) -> int:
        return x + y

    def more(self, x: int) -> int:
        return x

    def rest(self, *xs: int) -> int:
        return len(xs)

    def named(self, **kw: int) -> int:
        return len(kw)

    def optional(self, x: int = 1) -> int:
        return x

    def items(self, *xs: int) -> int:
        return len(xs)

    @property
    def width(self) -> float:
        return 1.0

    @width.setter
    def width(self, value: float) -> None:
        pass

    def __call__(self, x: int, *, k: int = 1) -> int:
        return x + k


class Derived(Base):
    def step(self, *, frames: int = 1, tocks: int = 2) -> int:
        return frames * tocks

    def fewer(self, x: int) -> int:
        return x

    def more(self, x: int, y: int) -> int:
        return x + y

    def rest(self, y: int = 0, *xs: int) -> int:
        return y

    def named(self, *, y: int = 0, **kw: int) -> int:
        return y

    def optional(self, *xs: int) -> int:
        return len(xs)

    def items(self) -> int:
        return 0

    @property
    def width(self) -> float:
        return 2.0

    @width.setter
    def width(self, value: int) -> None:
        pass

    def __call__(self, x: int, *, k: int = 1, z: int = 2) -> int:
        return x + k + z


def __main__() -> int:
    b: Base = Derived()
    return b.step(frames=3)
