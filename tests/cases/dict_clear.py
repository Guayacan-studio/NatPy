# natpy-test: kind=case expect=run
# summary: dict[K, V].clear() -- previously missing entirely (NATPY_MIGRATION.md's "Containers /
#   stdlib" documented rebinding `{}` as the workaround). Mirrors list[T].clear()'s existing
#   __emit_cpp__("this->_storage.clear();") shape.
from __future__ import annotations
from test_registry import ITestRegistry


def test_dict_clear() -> None:
    d: dict[int, str] = {1: "a", 2: "b", 3: "c"}
    assert len(d) == 3
    d.clear()
    assert len(d) == 0
    assert 1 not in d
    d[4] = "d"
    assert len(d) == 1
    assert d[4] == "d"


def test_dict_clear_empty() -> None:
    d: dict[int, str] = {}
    d.clear()
    assert len(d) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_clear, test_dict_clear.__name__)
    registry.add_test_method(test_dict_clear_empty, test_dict_clear_empty.__name__)
