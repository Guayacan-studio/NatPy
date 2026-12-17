# natpy-test: kind=case expect=run
# summary: a lambda argument's parameters are typed from the callee's Callable[[A], R] slot, so an interface @property / method / field read inside the lambda body compiles exactly like the same read from an ordinary function
# exercises: 03-semantics/functions-and-calls.md, 03-semantics/classes.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


class INode:
    @property
    def name(self) -> str:
        raise NotImplementedError("abstract")

    def weight(self) -> int:
        raise NotImplementedError("abstract")


class Node(INode):
    _name: str
    _weight: int

    def __init__(self, name: str, weight: int) -> None:
        self._name = name
        self._weight = weight

    @property
    def name(self) -> str:
        return self._name

    def weight(self) -> int:
        return self._weight


def find(nodes: list[INode], pred: Callable[[INode], bool]) -> INode:
    for n in nodes:
        if pred(n):
            return n
    raise ValueError("not found")


def count_matching(nodes: list[INode], pred: Callable[[INode], bool]) -> int:
    total: int = 0
    for n in nodes:
        if pred(n):
            total = total + 1
    return total


def total_by(nodes: list[INode], score: Callable[[INode], int]) -> int:
    total: int = 0
    for n in nodes:
        total = total + score(n)
    return total


def make_nodes() -> list[INode]:
    nodes: list[INode] = []
    nodes.append(Node("a", 1))
    nodes.append(Node("b", 2))
    nodes.append(Node("c", 3))
    return nodes


def test_property_read_inside_lambda() -> None:
    found: INode = find(make_nodes(), lambda n: n.name == "b")
    assert found.name == "b"


def test_method_call_inside_lambda() -> None:
    found: INode = find(make_nodes(), lambda n: n.weight() == 3)
    assert found.name == "c"


def test_lambda_returning_non_bool() -> None:
    assert total_by(make_nodes(), lambda n: n.weight() * 2) == 12


def test_lambda_as_keyword_argument() -> None:
    assert count_matching(make_nodes(), pred=lambda n: n.name != "a") == 2


def test_lambda_capturing_an_outer_value() -> None:
    wanted: str = "c"
    found: INode = find(make_nodes(), lambda n: n.name == wanted)
    assert found.weight() == 3


def test_two_lambdas_in_one_call_chain() -> None:
    heavy: INode = find(make_nodes(), lambda n: n.weight() > 1)
    assert heavy.name == "b"
    assert count_matching(make_nodes(), lambda n: n.weight() > 1) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_property_read_inside_lambda, test_property_read_inside_lambda.__name__)
    registry.add_test_method(test_method_call_inside_lambda, test_method_call_inside_lambda.__name__)
    registry.add_test_method(test_lambda_returning_non_bool, test_lambda_returning_non_bool.__name__)
    registry.add_test_method(test_lambda_as_keyword_argument, test_lambda_as_keyword_argument.__name__)
    registry.add_test_method(test_lambda_capturing_an_outer_value, test_lambda_capturing_an_outer_value.__name__)
    registry.add_test_method(test_two_lambdas_in_one_call_chain, test_two_lambdas_in_one_call_chain.__name__)
