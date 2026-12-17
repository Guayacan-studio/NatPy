# natpy-test: kind=case expect=run
# summary: `dict(iterable_of_pairs)`/`list(iterable)`/`set(iterable)` as one branch of a ternary,
#   with NO use-site annotation anywhere the checker's existing retarget_bare_constructor_call/
#   retarget_ifexp_branches mechanism could backfill element-type args from (no AnnAssign, no
#   declared return type, no call-argument parameter type) -- both the narrowed (`x is not None`)
#   and non-narrowed (plain `bool` test) ternary shapes. Regression for checker.cpp's
#   type_of_constructor_call_for_tid never self-inferring a multi-type-param generic constructor
#   call's own args from its bound iterable argument (dict's real gap: only the single-type-param
#   case, e.g. list[T]/set[T], self-inferred T from the argument's own resolved type) -- without
#   that, type_of_ifexp's branch-type merge had nothing concrete to unify from when BOTH branches
#   started bare, and the whole ternary stayed a template-argument-less `Ref<dict>`/`Ref<set>`,
#   invalid C++ downstream. Also covers the companion gap where only ONE branch self-infers (a
#   `set(xs) if flag else set()` sibling): the ternary's own post-merge retargeting only ever
#   fixed up an empty `[]`/`{}`/`{}` LITERAL branch, never a bare, still-argument-less constructor
#   CALL branch (`set()`), leaving mismatched branch types.
# exercises: 01-type-system/generics.md, 02-runtime-library/collections.md

from __future__ import annotations
from typing import Mapping
from test_registry import ITestRegistry


def _dict_from_mapping_narrowed(m: Mapping[str, int] | None) -> None:
    x = dict(m.items()) if m is not None else {}
    _consume_dict(x)


def _dict_from_mapping_non_narrowed(m: Mapping[str, int], flag: bool) -> None:
    x = dict(m.items()) if flag else {}
    _consume_dict(x)


_dict_probe: dict[str, int] = {}


def _consume_dict(d: dict[str, int]) -> None:
    global _dict_probe
    _dict_probe = d


def test_dict_from_iterable_narrowed_ternary_no_annotation() -> None:
    seed: dict[str, int] = {"a": 1, "b": 2}
    _dict_from_mapping_narrowed(seed)
    assert _dict_probe["a"] == 1
    assert _dict_probe["b"] == 2
    assert len(_dict_probe) == 2

    _dict_from_mapping_narrowed(None)
    assert len(_dict_probe) == 0


def test_dict_from_iterable_non_narrowed_ternary_no_annotation() -> None:
    seed: dict[str, int] = {"x": 10, "y": 20}
    _dict_from_mapping_non_narrowed(seed, True)
    assert _dict_probe["x"] == 10
    assert _dict_probe["y"] == 20
    assert len(_dict_probe) == 2

    _dict_from_mapping_non_narrowed(seed, False)
    assert len(_dict_probe) == 0


_list_probe: list[int] = []


def _consume_list(xs: list[int]) -> None:
    global _list_probe
    _list_probe = xs


def _list_from_iterable_narrowed(xs: list[int] | None) -> None:
    y = list(xs) if xs is not None else []
    _consume_list(y)


def _list_from_iterable_non_narrowed(xs: list[int], flag: bool) -> None:
    y = list(xs) if flag else []
    _consume_list(y)


def test_list_from_iterable_narrowed_ternary_no_annotation() -> None:
    _list_from_iterable_narrowed([1, 2, 3])
    assert len(_list_probe) == 3
    assert _list_probe[0] == 1
    assert _list_probe[1] == 2
    assert _list_probe[2] == 3

    _list_from_iterable_narrowed(None)
    assert len(_list_probe) == 0


def test_list_from_iterable_non_narrowed_ternary_no_annotation() -> None:
    _list_from_iterable_non_narrowed([4, 5], True)
    assert len(_list_probe) == 2
    assert _list_probe[0] == 4
    assert _list_probe[1] == 5

    _list_from_iterable_non_narrowed([4, 5], False)
    assert len(_list_probe) == 0


_set_probe: set[int] = set()


def _consume_set(s: set[int]) -> None:
    global _set_probe
    _set_probe = s


def _set_from_iterable_narrowed(xs: list[int] | None) -> None:
    z = set(xs) if xs is not None else set()
    _consume_set(z)


def _set_from_iterable_non_narrowed(xs: list[int], flag: bool) -> None:
    z = set(xs) if flag else set()
    _consume_set(z)


def test_set_from_iterable_narrowed_ternary_no_annotation() -> None:
    _set_from_iterable_narrowed([7, 8, 8, 9])
    assert len(_set_probe) == 3
    assert 7 in _set_probe
    assert 8 in _set_probe
    assert 9 in _set_probe

    _set_from_iterable_narrowed(None)
    assert len(_set_probe) == 0


def test_set_from_iterable_non_narrowed_ternary_no_annotation() -> None:
    _set_from_iterable_non_narrowed([1, 2, 2], True)
    assert len(_set_probe) == 2
    assert 1 in _set_probe
    assert 2 in _set_probe

    _set_from_iterable_non_narrowed([1, 2, 2], False)
    assert len(_set_probe) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_dict_from_iterable_narrowed_ternary_no_annotation,
        test_dict_from_iterable_narrowed_ternary_no_annotation.__name__,
    )
    registry.add_test_method(
        test_dict_from_iterable_non_narrowed_ternary_no_annotation,
        test_dict_from_iterable_non_narrowed_ternary_no_annotation.__name__,
    )
    registry.add_test_method(
        test_list_from_iterable_narrowed_ternary_no_annotation,
        test_list_from_iterable_narrowed_ternary_no_annotation.__name__,
    )
    registry.add_test_method(
        test_list_from_iterable_non_narrowed_ternary_no_annotation,
        test_list_from_iterable_non_narrowed_ternary_no_annotation.__name__,
    )
    registry.add_test_method(
        test_set_from_iterable_narrowed_ternary_no_annotation,
        test_set_from_iterable_narrowed_ternary_no_annotation.__name__,
    )
    registry.add_test_method(
        test_set_from_iterable_non_narrowed_ternary_no_annotation,
        test_set_from_iterable_non_narrowed_ternary_no_annotation.__name__,
    )
