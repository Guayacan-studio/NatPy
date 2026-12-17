# natpy-test: kind=case expect=run
# summary: a super().__init__(kw=dict_value) call upcasts a concrete dict into a nullable Mapping-typed keyword-only base param, the same conversion render_kwonly_struct_literal already applies for an ordinary call
# exercises: classes-inheritance.md, 02-runtime-library/collections.md

from __future__ import annotations
from typing import Mapping
from test_registry import ITestRegistry


class upcast__Base:
    __properties: Mapping[str, object] | None

    def __init__(self, *, attached_properties: Mapping[str, object] | None = None) -> None:
        self.__properties = attached_properties

    def count(self) -> int:
        return len(self.__properties) if self.__properties is not None else 0


class upcast__KeywordDerived(upcast__Base):
    def __init__(self, seed: dict[str, object]) -> None:
        super().__init__(attached_properties=seed)


class upcast__PositionalBase:
    __properties: Mapping[str, object] | None

    def __init__(self, attached_properties: Mapping[str, object] | None = None) -> None:
        self.__properties = attached_properties

    def count(self) -> int:
        return len(self.__properties) if self.__properties is not None else 0


class upcast__PositionalDerived(upcast__PositionalBase):
    def __init__(self, seed: dict[str, object]) -> None:
        super().__init__(seed)


def test_super_init_keyword_mapping_argument_upcasts() -> None:
    seed: dict[str, object] = {"a": 1, "b": 2}
    d = upcast__KeywordDerived(seed)
    assert d.count() == 2


def test_super_init_keyword_mapping_argument_defaults_to_none() -> None:
    empty: dict[str, object] = {}
    d = upcast__KeywordDerived(empty)
    assert d.count() == 0


def test_super_init_positional_mapping_argument_upcasts() -> None:
    seed: dict[str, object] = {"x": 1}
    d = upcast__PositionalDerived(seed)
    assert d.count() == 1


def test_annotated_assignment_mapping_argument_upcasts() -> None:
    # Same conversion outside a constructor: a plain copy-initializer already
    # goes through upcast_ref_into_nullable, not the super().__init__ path
    # this fix touches -- kept here as a same-shape sanity check.
    seed: dict[str, object] = {"a": 1}
    attached_properties: Mapping[str, object] | None = seed
    assert attached_properties is not None
    assert len(attached_properties) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_super_init_keyword_mapping_argument_upcasts, test_super_init_keyword_mapping_argument_upcasts.__name__
    )
    registry.add_test_method(
        test_super_init_keyword_mapping_argument_defaults_to_none,
        test_super_init_keyword_mapping_argument_defaults_to_none.__name__,
    )
    registry.add_test_method(
        test_super_init_positional_mapping_argument_upcasts,
        test_super_init_positional_mapping_argument_upcasts.__name__,
    )
    registry.add_test_method(
        test_annotated_assignment_mapping_argument_upcasts,
        test_annotated_assignment_mapping_argument_upcasts.__name__,
    )
