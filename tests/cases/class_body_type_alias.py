# natpy-test: kind=native-only expect=run
# summary: class-body PEP-695 `type X = <value>` alias (`class C: type AP = SomeEnum`) read via `cls.AP.member` inside a @classmethod and via `ClassName.AP.member` externally
# exercises: 01-type-system/type-aliases.md, 01-type-system/classes-inheritance.md, 01-type-system/value-vs-reference.md
#
# `native-only`, not a differential `kind=case`: real CPython's `type X =
# <value>` constructs an actual `typing.TypeAliasType` object at runtime
# (docs/03-semantics/type-aliases.md §1's already-documented divergence for
# the MODULE-level form), so `C.AP` in real CPython is that TypeAliasType
# wrapper, not `SomeEnum` itself -- `C.AP.row` raises AttributeError under
# real CPython (confirmed against a real interpreter), since TypeAliasType
# has no `row` attribute. NatPy's erasure model (types are erased, not
# represented at runtime) makes `C.AP` and `SomeEnum` fully interchangeable
# at both module AND class scope, by design -- this is what a real game's
# GridBase needs (`cls.AP.row` inside a @classmethod, `GridBase.AP.column`
# externally). No oracle comparison is possible for this exact shape, so
# this fixture is self-checked (assert/exit code) like every other
# native-only divergence (see dunder_native_only_divergences.py).
from __future__ import annotations
from enum import auto
from enum import StrEnum
from typing import final


@final
class _tbody_alias__AP(StrEnum):
    row = auto()
    column = auto()
    row_span = auto()
    column_span = auto()


# The motivating real-world shape (a real game's GridBase): a class exposes an
# enum of its own attachment-point names through a class-body type alias
# rather than a bare module-level constant, so both `cls.AP` (inside its own
# classmethods) and `ClassName.AP` (from any caller) name the same enum.
class tbody_alias__GridBase:
    type AP = _tbody_alias__AP

    @classmethod
    def row_key(cls) -> str:
        return cls.AP.row

    @classmethod
    def column_key(cls) -> str:
        return cls.AP.column

    @classmethod
    def row_span_key(cls) -> str:
        # A second classmethod reading the same alias -- regression coverage
        # for the receiver being `cls`'s own class singleton
        # (`s__class__()`), not accidentally some other stashed value.
        return cls.AP.row_span


def test_classmethod_reads_class_body_type_alias() -> None:
    assert tbody_alias__GridBase.row_key() == "row"
    assert tbody_alias__GridBase.column_key() == "column"
    assert tbody_alias__GridBase.row_span_key() == "row_span"


def test_external_read_of_class_body_type_alias() -> None:
    assert tbody_alias__GridBase.AP.row == "row"
    assert tbody_alias__GridBase.AP.column == "column"
    assert tbody_alias__GridBase.AP.column_span == "column_span"


def test_class_body_type_alias_member_identity_across_receivers() -> None:
    # The classmethod's `cls.AP.row` and an external `GridBase.AP.row` must
    # be the exact same enum value (both routes resolve to the identical
    # `_tbody_alias__AP::s__class__()` singleton).
    assert tbody_alias__GridBase.row_key() == tbody_alias__GridBase.AP.row


# Regression coverage for the exact real-game shape that first found this bug:
# a class-body type alias to an enum with a member literally named `default`
# (a C++ keyword). `default` needs its own escaped spelling everywhere emitted
# -- the alias target's `enum class Value { default_npy7, ... }` enumerator,
# the nested `type` singleton's `const _kw_alias__AP default_npy7;` field, and
# both read sites (`cls.AP.default` inside the classmethod and
# `ClassName.AP.default` externally) -- for this to build and agree.
@final
class _kw_alias__AP(StrEnum):
    default = auto()
    cancel = auto()


class kw_alias__PresentationHost:
    type AP = _kw_alias__AP

    @classmethod
    def default_key(cls) -> str:
        return cls.AP.default

    @classmethod
    def cancel_key(cls) -> str:
        return cls.AP.cancel


def test_classmethod_reads_class_body_type_alias_keyword_member() -> None:
    assert kw_alias__PresentationHost.default_key() == "default"
    assert kw_alias__PresentationHost.cancel_key() == "cancel"


def test_external_read_of_class_body_type_alias_keyword_member() -> None:
    assert kw_alias__PresentationHost.AP.default == "default"
    assert kw_alias__PresentationHost.AP.cancel == "cancel"


def __main__() -> int:
    test_classmethod_reads_class_body_type_alias()
    test_external_read_of_class_body_type_alias()
    test_class_body_type_alias_member_identity_across_receivers()
    test_classmethod_reads_class_body_type_alias_keyword_member()
    test_external_read_of_class_body_type_alias_keyword_member()
    return 0
