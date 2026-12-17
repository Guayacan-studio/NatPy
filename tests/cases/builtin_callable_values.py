# natpy-test: kind=case expect=run
# summary: the compiler-intrinsic builtins (len/abs/round/repr/hash/ord/chr
#   and the type-name-shaped int/float/bool/str) used as first-class VALUES
#   rather than called -- `sorted(words, key=len)`, `map(int, xs)`,
#   `filter(bool, xs)`, `xs.sort(key=abs)`, and a `Callable`-annotated
#   variable. None of them has a declaration in natpy_stdlib/builtins.py, so
#   each is lowered to an inline adapter lambda over the argument type the
#   target `Callable[[P], R]` slot names. The slot is also what keeps the
#   spellings that double as type names readable as types: the same fixture
#   uses `int`/`str` in annotations, an `isinstance` target and a `type[C]`.
# exercises: 03-semantics/functions-and-calls.md, 05-stdlib/builtins.md

from __future__ import annotations
from typing import Callable
from test_registry import ITestRegistry


class Wrapped:
    size: int

    def __init__(self, size: int) -> None:
        self.size = size

    def __len__(self) -> int:
        return self.size


def test_key_len() -> None:
    words: list[str] = ["bbb", "a", "cc"]
    assert sorted(words, key=len) == ["a", "cc", "bbb"]
    assert max(words, key=len) == "bbb"
    assert min(words, key=len) == "a"


def test_key_abs_and_round() -> None:
    nums: list[int] = [-3, 1, -2]
    assert sorted(nums, key=abs) == [1, -2, -3]
    floats: list[float] = [2.5, 1.2, -0.4]
    assert sorted(floats, key=round) == [-0.4, 1.2, 2.5]


def test_key_str_and_repr() -> None:
    nums: list[int] = [-3, 1, -2]
    assert sorted(nums, key=str) == [-2, -3, 1]
    assert sorted(nums, key=repr) == [-2, -3, 1]


def test_map_conversions() -> None:
    parsed: list[int] = list(map(int, ["1", "2"]))
    assert parsed == [1, 2]
    rendered: list[str] = list(map(str, [1, 2]))
    assert rendered == ["1", "2"]
    magnitudes: list[int] = list(map(abs, [-1, 2]))
    assert magnitudes == [1, 2]
    widened: list[float] = list(map(float, [1, 2]))
    assert widened == [1.0, 2.0]
    assert [c for c in map(chr, [65, 66])] == ["A", "B"]
    assert [o for o in map(ord, ["A", "B"])] == [65, 66]


def test_filter_bool() -> None:
    nums: list[int] = [0, 3, 0, -2]
    truthy: list[int] = list(filter(bool, nums))
    assert truthy == [3, -2]


def test_sort_method_key() -> None:
    nums: list[int] = [3, -1, 2]
    nums.sort(key=abs)
    assert nums == [-1, 2, 3]


def test_annotated_callable_variable() -> None:
    f: Callable[[list[int]], int] = len
    assert f([1, 2, 3]) == 3
    g: Callable[[int], str] = str
    assert g(7) == "7"
    h: Callable[[str], int] = ord
    assert h("A") == 65


def test_user_class_len_adapter() -> None:
    # len() over a user class dispatches through __len__, not the builtin
    # containers' raw .len() fast path -- the adapter must reuse whichever
    # lowering the direct call would have used.
    boxes: list[Wrapped] = [Wrapped(3), Wrapped(1), Wrapped(2)]
    assert [b.size for b in sorted(boxes, key=len)] == [1, 2, 3]


def test_hash_is_stable() -> None:
    hashed: list[int] = list(map(hash, [5, 5, 6]))
    assert hashed[0] == hashed[1]


def test_type_names_still_read_as_types() -> None:
    # The same spellings, in the positions where they name a type: an
    # annotation, an isinstance() target and a subscripted generic.
    n: int = 3
    s: str = "x"
    flag: bool = True
    ratio: float = 0.5
    assert isinstance(n, int)
    assert isinstance(s, str)
    values: list[str] = [s, "y"]
    assert len(values) == 2
    assert flag
    assert ratio < 1.0
    descriptor: type[Wrapped] = Wrapped
    assert descriptor.__name__ == "Wrapped"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_key_len, test_key_len.__name__)
    registry.add_test_method(test_key_abs_and_round, test_key_abs_and_round.__name__)
    registry.add_test_method(test_key_str_and_repr, test_key_str_and_repr.__name__)
    registry.add_test_method(test_map_conversions, test_map_conversions.__name__)
    registry.add_test_method(test_filter_bool, test_filter_bool.__name__)
    registry.add_test_method(test_sort_method_key, test_sort_method_key.__name__)
    registry.add_test_method(test_annotated_callable_variable, test_annotated_callable_variable.__name__)
    registry.add_test_method(test_user_class_len_adapter, test_user_class_len_adapter.__name__)
    registry.add_test_method(test_hash_is_stable, test_hash_is_stable.__name__)
    registry.add_test_method(test_type_names_still_read_as_types, test_type_names_still_read_as_types.__name__)
