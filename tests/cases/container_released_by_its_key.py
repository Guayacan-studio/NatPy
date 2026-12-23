# natpy-test: kind=case expect=run
# summary: a container a store, a `del` or `+=` reads stays alive while its index or operand replaces the variable that
#   holds it; `del` of a local and the end of a `with` release what they held
# exercises: 04-compiler-internals/store-effects.md, 03-semantics/control-flow.md
from __future__ import annotations

from test_registry import ITestRegistry


ITEMS: list[int] = [1, 2, 3]


def reload() -> int:
    global ITEMS
    ITEMS = [x + 1000 for x in ITEMS]
    return 1


def test_module_list_rebound_by_its_index() -> None:
    ITEMS[reload()] = 7
    assert ITEMS == [1001, 1002, 1003]
    ITEMS[reload():] = [5]
    ITEMS[reload()] += 7
    del ITEMS[reload()]
    assert ITEMS == [4001, 4002, 4003]
    assert len(ITEMS[reload():]) == 2 and sum([x for x in ITEMS]) == 15006
    assert [ITEMS for ITEMS in range(2)] == [0, 1]


class H:
    xs: list[int]

    def __init__(self) -> None:
        self.xs = [1, 2, 3]

    def renew(self) -> int:
        self.xs = [x + 20 for x in self.xs]
        return 1


class G:
    h: H

    def __init__(self) -> None:
        self.h = H()

    def new(self) -> int:
        self.h = H()
        return 1


def test_field_rebound_by_its_index_or_operand() -> None:
    g = G()
    g.h.xs[g.new()] = 5
    assert g.h.xs == [1, 2, 3]
    h = H()
    h.xs += [h.renew()]
    assert h.xs == [1, 2, 3, 1]


class R:
    log: list[str]
    name: str

    def __init__(self, log: list[str], name: str) -> None:
        self.log = log
        self.name = name

    def __del__(self) -> None:
        self.log.append(self.name)

    def __enter__(self) -> int:
        return 1

    def __exit__(self, a: object | None, b: object | None, c: object | None) -> None:
        self.log.append("exit " + self.name)


def test_del_and_with_let_go() -> None:
    # The collector runs `__del__` later: only the order, where it ran, is checked.
    log: list[str] = []
    r = R(log, "r")
    assert len(log) == 0 and r.name == "r"
    del r
    log.append("after del")
    assert "r" not in log or log.index("r") < log.index("after del")
    with R(log, "m"):
        log.append("body")
    log.append("after with")
    assert "m" not in log or log.index("m") < log.index("after with")
    assert log.index("body") < log.index("exit m")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_module_list_rebound_by_its_index, test_module_list_rebound_by_its_index.__name__)
    registry.add_test_method(test_field_rebound_by_its_index_or_operand, test_field_rebound_by_its_index_or_operand.__name__)
    registry.add_test_method(test_del_and_with_let_go, test_del_and_with_let_go.__name__)
