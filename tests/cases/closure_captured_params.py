# natpy-test: kind=case expect=run
# summary: a reference parameter captured by a returned nested def stays alive after the creating call has returned (the parameter is never a borrowed pointer), also when the nested def declares an unrelated module variable `global`; run under --no-gc the closures read live objects after unrelated allocations
# exercises: 04-compiler-internals/refcount-elision.md, 03-semantics/control-flow.md §2a

from __future__ import annotations
from typing import Callable
from test_registry import ITestRegistry


class Node:
    val: int

    def __init__(self, val: int) -> None:
        self.val = val


last_installed: Node = Node(-1)
installs: int = 0


def churn() -> int:
    # Allocates and frees objects of the captured type, so a closure that held a dangling pointer to the
    # argument of an earlier call would read someone else's data.
    total = 0
    for i in range(64):
        scratch = Node(1000 + i)
        total += scratch.val
    return total


def reader(p: Node) -> Callable[[], int]:
    def read() -> int:
        return p.val

    return read


def scaled_reader(p: Node, q: Node) -> Callable[[int], int]:
    def read(k: int) -> int:
        return p.val * k + q.val

    return read


def installer(n: Node) -> Callable[[], int]:
    # The module variables are declared `global` in the nested def only; `n` is captured by value and stored
    # into one of them when the closure runs, long after this call returned.
    def install() -> int:
        global last_installed, installs
        last_installed = n
        installs = installs + 1
        return n.val

    return install


def declared_global_elsewhere(n: Node) -> int:
    # The outer function's own parameter shares no name with the nested def's `global`, and reads the module
    # variable the nested def rebinds.
    def bump() -> None:
        global installs
        installs = installs + 100

    bump()
    return n.val + installs


def test_returned_closure_keeps_the_parameter_alive() -> None:
    r = reader(Node(5))
    churn()
    assert r() == 5
    s = scaled_reader(Node(3), Node(4))
    churn()
    assert s(10) == 34
    assert r() == 5


def test_global_declared_in_a_nested_def() -> None:
    f = installer(Node(9))
    churn()
    assert installs == 0
    assert f() == 9
    churn()
    assert installs == 1
    assert last_installed.val == 9
    g = installer(Node(11))
    assert g() == 11
    assert installs == 2
    assert last_installed.val == 11
    assert f() == 9
    assert last_installed.val == 9
    before = installs
    assert declared_global_elsewhere(Node(1)) == 1 + before + 100


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_returned_closure_keeps_the_parameter_alive, test_returned_closure_keeps_the_parameter_alive.__name__)
    registry.add_test_method(test_global_declared_in_a_nested_def, test_global_declared_in_a_nested_def.__name__)
