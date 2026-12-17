# natpy-test: kind=case expect=run
# summary: store-effects pins around receivers -- `self.part.merge(self.take())` in a class that may be subclassed
#   calls `take` virtually, which may replace `self.part`: the receiver is held through an owning copy, so `merge`
#   runs on the part Python bound before `take` ran. `self.ui.revision += self.swap()` holds `self.ui` the same way,
#   while `self.ui.revision += 1` reads it in place. An element read of a field list (`self.roots[i]`) runs nothing
#   and pins nothing.
# exercises: store-effects.md

from __future__ import annotations
from typing import final
from test_registry import ITestRegistry


@final
class Part:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def merge(self, x: int) -> int:
        return self.v * 100 + x


class Host:
    part: Part

    def __init__(self) -> None:
        self.part = Part(1)

    def take(self) -> int:
        self.part = Part(2)
        return 5

    def step(self) -> int:
        return self.part.merge(self.take())


class Ui:
    revision: int

    def __init__(self, revision: int) -> None:
        self.revision = revision


class Tween:
    ui: Ui
    old: list[Ui]
    roots: list[Ui]

    def __init__(self) -> None:
        self.ui = Ui(10)
        self.old = []
        self.roots = [Ui(1), Ui(2), Ui(3)]

    def swap(self) -> int:
        self.old.append(self.ui)
        self.ui = Ui(20)
        return 1

    def bump(self) -> None:
        self.ui.revision += 1

    def bump_swapping(self) -> None:
        self.ui.revision += self.swap()

    def total(self) -> int:
        s = 0
        for i in range(len(self.roots)):
            r = self.roots[i]
            s += r.revision
        return s


def test_virtual_self_call_holds_receiver() -> None:
    assert Host().step() == 105


def test_aug_assign_receivers() -> None:
    t = Tween()
    t.bump()
    assert t.ui.revision == 11
    t.bump_swapping()
    assert t.ui.revision == 20 and t.old[0].revision == 12
    assert t.total() == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_virtual_self_call_holds_receiver, test_virtual_self_call_holds_receiver.__name__)
    registry.add_test_method(test_aug_assign_receivers, test_aug_assign_receivers.__name__)
