# natpy-test: kind=case expect=run
# summary: dict comprehension typing regression (a real game's SparseGridData.__init__/copy shape):
#   `{k: v for k in ...}` used as one branch of `x if y is not None else {}`, itself passed
#   straight into a constructor argument. Exercises the same narrowed-ternary + dict-comprehension
#   codegen path that regressed after 62da94f ("Support dict(iterable_of_pairs) construction")
#   exposed a pre-existing checker.cpp gap: DictComp never filled in its own key/value type args
#   (unlike ListComp/SetComp, which already do), so anything reading the comprehension's node.type
#   directly -- rather than its key/value children, the way emit_dict_comp itself does -- saw a
#   bare, argument-less `dict`. That's dormant for a bare `{k: v for ...}` (nothing reads its
#   node.type), but not for one nested in a narrowed ternary: emit_ifexp_narrowed declares its
#   IIFE's C++ trailing return type from node.type, and the empty-dict `else` branch's own
#   bottom-up inference has nothing to fall back on either.
from __future__ import annotations
from test_registry import ITestRegistry


class IntBox:
    _width: int
    _data: dict[int, int]

    def __init__(self, width: int, data: dict[int, int] | None = None) -> None:
        self._width = width
        self._data = {k: data[k] for k in data.keys()} if data is not None else {}

    def get(self, key: int) -> int:
        return self._data.get(key, 0)

    def copy(self) -> IntBox:
        clone: dict[int, int] = {k: self._data[k] for k in self._data.keys()}
        return IntBox(self._width, clone)


def test_dict_comp_ternary_ctor_arg_with_none() -> None:
    box: IntBox = IntBox(10)
    assert box.get(1) == 0


def test_dict_comp_ternary_ctor_arg_with_data() -> None:
    seed: dict[int, int] = {1: 100, 2: 200}
    box: IntBox = IntBox(10, seed)
    assert box.get(1) == 100
    assert box.get(2) == 200
    assert box.get(3) == 0


def test_dict_comp_ternary_ctor_arg_copy() -> None:
    seed: dict[int, int] = {5: 50}
    box: IntBox = IntBox(1, seed)
    clone: IntBox = box.copy()
    assert clone.get(5) == 50


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_comp_ternary_ctor_arg_with_none, test_dict_comp_ternary_ctor_arg_with_none.__name__)
    registry.add_test_method(test_dict_comp_ternary_ctor_arg_with_data, test_dict_comp_ternary_ctor_arg_with_data.__name__)
    registry.add_test_method(test_dict_comp_ternary_ctor_arg_copy, test_dict_comp_ternary_ctor_arg_copy.__name__)
