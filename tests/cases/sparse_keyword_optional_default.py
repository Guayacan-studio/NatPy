# natpy-test: kind=case expect=run
# summary: a keyword-argument call that fills a later parameter while omitting
#   an earlier `X | None = None` one -- the omitted slot must render as the
#   parameter's real default (`nullptr` / `std::nullopt`), not an un-deduced
#   `{}` (which fails make_ref's variadic template deduction). The `{}`
#   placeholder is still required only for a *generic* callee whose omitted
#   parameter's type mentions an otherwise-undeduced type parameter. By
#   contrast, an *explicitly passed* value for a generic `T | None` parameter
#   works: codegen wraps the value in `std::optional<...>` (built from the
#   argument's own concrete element type) so C++ template argument deduction
#   succeeds.
# exercises: 03-semantics/functions-and-calls.md's argument-binding section;
#   src/codegen/emit_source.cpp render_bound_args (omitted-default rendering)

from __future__ import annotations
from test_registry import ITestRegistry


class Point:
    x: int
    y: int

    def __init__(self, x: int = 0, y: int = 0) -> None:
        self.x = x
        self.y = y


class Node:
    name: str
    where: Point | None
    tag: int
    note: str

    def __init__(
        self,
        name: str = "",
        where: Point | None = None,
        tag: int = 7,
        note: str = "hi",
    ) -> None:
        self.name = name
        self.where = where
        self.tag = tag
        self.note = note

    def placed(self) -> bool:
        return self.where is not None


def first_or[T](items: list[T], fallback: T | None = None) -> T | None:
    # A genuinely generic callee: `fallback`'s type mentions `T`, which is not
    # deduced from anywhere else here, so an omitted `fallback` must stay `{}`.
    if len(items) > 0:
        return items[0]

    return fallback


def test_omit_optional_fill_later() -> None:
    n = Node(name="a", note="z")
    assert n.name == "a"
    assert not n.placed()
    assert n.tag == 7
    assert n.note == "z"


def test_omit_optional_mid_signature() -> None:
    m = Node(tag=99)
    assert m.name == ""
    assert m.tag == 99
    assert not m.placed()
    assert m.note == "hi"


def test_provide_optional() -> None:
    p = Node(name="b", where=Point(3, 4), note="c")
    assert p.placed()
    assert p.name == "b"


def test_generic_callee_still_ok() -> None:
    # The point here: an *omitted* `fallback` on a generic callee whose type
    # mentions an otherwise-undeduced `T` must stay `{}` (not a rendered
    # default), so `make_ref`/call deduction still works. Passing `fallback`
    # *explicitly* for a generic `T | None` param works too: the compiler
    # wraps the concrete value in `std::optional<...>` (built from the
    # argument's own element type, not the still-generic parameter type) so
    # C++ template argument deduction matches `std::optional<T>`.
    nums: list[int] = [10, 20]
    assert first_or(nums) == 10
    empty: list[int] = []
    assert first_or(empty) is None
    assert first_or(empty, 5) == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_omit_optional_fill_later, test_omit_optional_fill_later.__name__)
    registry.add_test_method(test_omit_optional_mid_signature, test_omit_optional_mid_signature.__name__)
    registry.add_test_method(test_provide_optional, test_provide_optional.__name__)
    registry.add_test_method(test_generic_callee_still_ok, test_generic_callee_still_ok.__name__)
