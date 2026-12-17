# natpy-test: kind=case expect=run
# summary: `self.__attr is not None` narrows a SECOND read of the same attribute chain, not
#   just a local it was first copied into (nullability.md's narrowing, extended from Name-only
#   to an Attribute chain rooted in a Name)
# exercises: nullability.md
from __future__ import annotations
from test_registry import ITestRegistry


class Holder:
    tag: int

    def __init__(self, tag: int) -> None:
        self.tag = tag


class CacheHolder:
    __cache: Holder | None

    def __init__(self) -> None:
        self.__cache = None

    def set_cache(self, h: Holder) -> None:
        self.__cache = h

    def clear_cache(self) -> None:
        self.__cache = None

    # The bug this repros: a SECOND read of `self.__cache` inside the narrowed block, assigned
    # to an explicitly-typed local, used to fail to compile ("no viable conversion from
    # NullableRef<Holder> to Ref<Holder>") because only the first read (the condition itself)
    # was ever narrowed -- narrowing was tracked purely by Name, and an Attribute expression
    # never matched.
    def tag_or_default(self) -> int:
        if self.__cache is not None:
            local: Holder = self.__cache
            return local.tag
        return -1

    # `assert self.__attr is not None` shares checker.cpp's compute_narrowing with `if`, so the
    # same gap applied there too.
    def tag_via_assert(self) -> int:
        assert self.__cache is not None
        local: Holder = self.__cache
        return local.tag

    # A later, unrelated `is None` check on the same attribute must still see the real
    # (un-narrowed) nullable handle, not the narrowed shadow from an earlier statement in the
    # same block (mirrors the equivalent already-working Name-narrowing case).
    def cleared_after_use(self) -> bool:
        assert self.__cache is not None
        _ignored: Holder = self.__cache
        self.clear_cache()
        return self.__cache is None


class NestedHolder:
    __inner: CacheHolder | None

    def __init__(self, inner: CacheHolder | None) -> None:
        self.__inner = inner

    # A multi-level attribute chain (`self.__inner` narrows the same way a single-level one
    # does; narrowing_key_for_expr walks the whole Attribute/Name chain).
    def inner_or_none(self) -> CacheHolder | None:
        if self.__inner is not None:
            local: CacheHolder = self.__inner
            return local
        return None


def test_attribute_narrowing_second_read() -> None:
    h = CacheHolder()
    assert h.tag_or_default() == -1
    h.set_cache(Holder(7))
    assert h.tag_or_default() == 7


def test_attribute_narrowing_assert() -> None:
    h = CacheHolder()
    h.set_cache(Holder(11))
    assert h.tag_via_assert() == 11


def test_attribute_narrowing_cleared_after_use() -> None:
    h = CacheHolder()
    h.set_cache(Holder(3))
    assert h.cleared_after_use() is True


def test_attribute_narrowing_nested_chain() -> None:
    n = NestedHolder(None)
    assert n.inner_or_none() is None
    inner = CacheHolder()
    n2 = NestedHolder(inner)
    result = n2.inner_or_none()
    assert result is inner


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_attribute_narrowing_second_read, test_attribute_narrowing_second_read.__name__)
    registry.add_test_method(test_attribute_narrowing_assert, test_attribute_narrowing_assert.__name__)
    registry.add_test_method(test_attribute_narrowing_cleared_after_use, test_attribute_narrowing_cleared_after_use.__name__)
    registry.add_test_method(test_attribute_narrowing_nested_chain, test_attribute_narrowing_nested_chain.__name__)
