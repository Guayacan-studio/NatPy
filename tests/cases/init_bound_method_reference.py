# natpy-test: kind=case expect=run
# summary: a bound method taken in __init__ (`Button(self.arrived)`, `super().__init__(self.arrived)`) is a value that
#   runs nothing yet, so the fields the method reads need not be assigned at that point -- the same as the lambda
#   wrapping the call; only calling the method (or a property's getter) in __init__ reads them
# exercises: 04-compiler-internals/known-gaps.md, 01-type-system/classes-inheritance.md
from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


class Lbl:
    text: str

    def __init__(self, text: str) -> None:
        self.text = text


class Button:
    on_click: Callable[[], None]

    def __init__(self, on_click: Callable[[], None]) -> None:
        self.on_click = on_click

    def click(self) -> None:
        self.on_click()


class Panel(Button):
    pass


class Hud:
    button: Button
    lbl: Lbl
    seen: list[str]

    def __init__(self) -> None:
        self.seen = []
        self.button = Button(self.arrived)
        self.lbl = Lbl("coin")

    def arrived(self) -> None:
        self.seen.append(self.lbl.text)


class Derived(Panel):
    lbl: Lbl
    seen: list[str]

    def __init__(self) -> None:
        super().__init__(self.arrived)
        self.lbl = Lbl("derived")
        self.seen = []

    def arrived(self) -> None:
        self.seen.append(self.lbl.text)


class Chained:
    button: Button
    lbl: Lbl
    seen: list[str]

    def __init__(self) -> None:
        self.seen = []
        self.button = self._make_button()
        self.lbl = Lbl("chained")

    def _make_button(self) -> Button:
        return Button(self.arrived)

    def arrived(self) -> None:
        self.seen.append(self.lbl.text)


def test_bound_method_in_init() -> None:
    hud = Hud()
    hud.button.click()
    hud.button.click()
    assert hud.seen == ["coin", "coin"]


def test_bound_method_in_super_init() -> None:
    d = Derived()
    d.click()
    assert d.seen == ["derived"]


def test_bound_method_through_a_helper() -> None:
    c = Chained()
    c.button.click()
    assert c.seen == ["chained"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bound_method_in_init, test_bound_method_in_init.__name__)
    registry.add_test_method(test_bound_method_in_super_init, test_bound_method_in_super_init.__name__)
    registry.add_test_method(test_bound_method_through_a_helper, test_bound_method_through_a_helper.__name__)
