# natpy-test: kind=case expect=run
# summary: a `T | None` field assigned during `__init__` must still be reachable to the
#   collector immediately afterward. Under the SGCL (default) backend, a class field's late-
#   initialized empty state used to reach `NullableRef<T>` through plain value-initialization
#   (`late_init_value`'s `T{}` branch, since `NullableRef`'s `= default` default constructor
#   makes it default-constructible) -- for a class with a non-user-provided default constructor,
#   value-initialization zero-initializes the object's storage *before* running that
#   constructor. SGCL's per-type "child pointer" discovery (which offsets inside a
#   freshly-`make_tracked`-allocated object hold a nested `tracked_ptr`) works by poisoning
#   the object's memory and watching which bytes a nested `tracked_ptr`'s own construction
#   claims; the intervening zero-init erased that poison before the field's `tracked_ptr` ran,
#   so it silently fell onto SGCL's external-heap fallback instead of registering as an inline
#   child pointer, and the collector never marked through it -- a field a live object still
#   points to became unreachable to the GC the moment a collection cycle ran. Fixed by giving
#   `NullableRef<T>` the same tag-gated `LateInit` direct-initialization constructor `Ref<T>`
#   already had, and having `late_init_value<T>()` prefer it over `T{}` whenever it exists.
# exercises: 01-type-system/classes-inheritance.md §4a, 01-type-system/memory-model.md
from __future__ import annotations
from natpy import __emit_cpp__
from test_registry import ITestRegistry


def _force_collect() -> None:
    # See dunder_protocols.py's own _force_collect for the full rationale;
    # a no-op under --no-gc, which has no such hazard to begin with.
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


class Payload:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag


class Base:
    label: str

    def __init__(self, label: str) -> None:
        self.label = label


class Holder(Base):
    # `T | None`, assigned unconditionally in `__init__` -- exactly the
    # storage shape (NullableRef<Payload>) the bug above reached.
    payload: Payload | None

    def __init__(self, label: str, tag: str) -> None:
        super().__init__(label)
        self.payload = Payload(tag)


def test_nullable_field_reachable_right_after_construction() -> None:
    h: Holder = Holder("outer", "inner")
    _force_collect()
    p = h.payload
    assert p is not None
    assert p.tag == "inner"
    assert h.label == "outer"


def test_nullable_field_reachable_across_repeated_collections() -> None:
    holders: list[Holder] = []
    for i in range(20):
        holders.append(Holder("h" + str(i), "p" + str(i)))
        _force_collect()
    for i in range(20):
        p = holders[i].payload
        assert p is not None
        assert p.tag == "p" + str(i)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_nullable_field_reachable_right_after_construction,
                             test_nullable_field_reachable_right_after_construction.__name__)
    registry.add_test_method(test_nullable_field_reachable_across_repeated_collections,
                             test_nullable_field_reachable_across_repeated_collections.__name__)
