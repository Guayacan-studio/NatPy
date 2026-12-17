# natpy-test: kind=case expect=run
# summary: a subclass __init__ can call super().__init__(...) into a @dataclass base that declares no __init__,
#   binding positional, keyword and defaulted arguments against the dataclass's synthesized field signature
# exercises: classes-inheritance.md §4a, dataclasses.md

from __future__ import annotations
from dataclasses import dataclass
from test_registry import ITestRegistry


@dataclass
class Layer:
    id: int
    name: str
    visible: bool = True


class TileLayer(Layer):
    width: int

    def __init__(self, id: int, name: str, width: int) -> None:
        super().__init__(id=id, name=name)
        self.width = width


class HiddenLayer(Layer):
    def __init__(self, name: str) -> None:
        super().__init__(7, name, visible=False)


@dataclass
class Tagged(Layer):
    tag: str = ""


class DeepLayer(Tagged):
    def __init__(self) -> None:
        super().__init__(3, "deep", tag="t")


def test_keyword_super_init() -> None:
    layer = TileLayer(1, "ground", 40)
    assert layer.id == 1
    assert layer.name == "ground"
    assert layer.visible
    assert layer.width == 40


def test_positional_and_keyword_super_init() -> None:
    layer = HiddenLayer("fog")
    assert layer.id == 7
    assert layer.name == "fog"
    assert not layer.visible


def test_super_init_through_dataclass_subclass() -> None:
    layer = DeepLayer()
    assert layer.id == 3
    assert layer.name == "deep"
    assert layer.visible
    assert layer.tag == "t"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_keyword_super_init, test_keyword_super_init.__name__)
    registry.add_test_method(test_positional_and_keyword_super_init, test_positional_and_keyword_super_init.__name__)
    registry.add_test_method(test_super_init_through_dataclass_subclass, test_super_init_through_dataclass_subclass.__name__)
