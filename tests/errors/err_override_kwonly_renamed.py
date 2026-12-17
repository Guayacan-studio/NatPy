# natpy-test: kind=error expect=error error-stage=check
# summary: an override shares the overridden method's keyword-only bundle struct, whose fields are positional -- renaming or reordering its keyword-only parameters is rejected rather than miscompiled
# expect-error: override 'Derived.step' renames or reorders the keyword-only parameters of 'Base.step'
from __future__ import annotations


class Base:
    def step(self, *, frames: int = 1, ticks: int = 2) -> int:
        return frames + ticks


class Derived(Base):
    def step(self, *, ticks: int = 2, frames: int = 1) -> int:
        return frames * ticks


def __main__() -> int:
    b: Base = Derived()
    return b.step(frames=3)
