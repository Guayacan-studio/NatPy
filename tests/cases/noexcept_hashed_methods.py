# natpy-test: kind=case expect=run
# summary: `set.add`/`set.discard`, `dict.get`/`dict.pop(k, default)`/`dict.setdefault` on a key whose hash and `==`
#   cannot throw are inferred noexcept (noexcept-inference.md §6, Equality and hashing), next to `next(x, default)`
#   over a collection. These functions are the marked ones: the values and the missing-key behaviour must stay
#   CPython's (a default, never an exception; the one-argument `pop` and `del d[k]` still raise KeyError).
# exercises: 04-compiler-internals/noexcept-inference.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry


def add_all(s: set[int], xs: list[int]) -> int:
    for x in xs:
        s.add(x)
    return len(s)


def discard_one(s: set[str], x: str) -> int:
    s.discard(x)
    return len(s)


def lookup(d: dict[str, int], k: str) -> int:
    return d.get(k, -1)


def lookup_optional(d: dict[str, int], k: str) -> int | None:
    return d.get(k)


def take(d: dict[str, int], k: str) -> int | None:
    return d.pop(k, None)


def ensure(d: dict[int, int], k: int) -> int:
    return d.setdefault(k, 7)


def first_key_or_none(d: dict[str, int]) -> str | None:
    return next(iter(d), None)


def test_set_methods() -> None:
    s: set[int] = set()
    assert add_all(s, [1, 2, 2, 3]) == 3
    assert add_all(s, [3, 4]) == 4
    names: set[str] = {"a", "b"}
    assert discard_one(names, "a") == 1
    assert discard_one(names, "zzz") == 1
    assert "b" in names


def test_dict_methods() -> None:
    d: dict[str, int] = {"x": 1}
    assert lookup(d, "x") == 1
    assert lookup(d, "y") == -1
    assert lookup_optional(d, "x") == 1
    assert lookup_optional(d, "y") is None
    assert take(d, "y") is None
    assert take(d, "x") == 1
    assert len(d) == 0
    e: dict[int, int] = {}
    assert ensure(e, 3) == 7
    e[3] = 9
    assert ensure(e, 3) == 9
    assert len(e) == 1
    assert first_key_or_none({}) is None
    assert first_key_or_none({"k": 1}) == "k"


def test_still_raising_forms() -> None:
    d: dict[str, int] = {}
    pop_raised = False
    try:
        d.pop("missing")
    except KeyError:
        pop_raised = True
    assert pop_raised
    del_raised = False
    try:
        del d["missing"]
    except KeyError:
        del_raised = True
    assert del_raised


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_set_methods, test_set_methods.__name__)
    registry.add_test_method(test_dict_methods, test_dict_methods.__name__)
    registry.add_test_method(test_still_raising_forms, test_still_raising_forms.__name__)
