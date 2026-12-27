# natpy-test: kind=case expect=run
# summary: classes of the program that are named like a builtin container or exception are the ones that
#   isinstance(), type() and an except clause test and narrow to
# exercises: 02-runtime-library/exceptions.md §2, 01-type-system/runtime-type-info.md

from __future__ import annotations
from test_registry import ITestRegistry


class list:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class frozenset(list):
    def __init__(self, n: int) -> None:
        super().__init__(n + 1)


class ValueError(Exception):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("own")
        self.code = code


class LookupError(ValueError):
    pass


def held(o: object) -> int:
    if isinstance(o, list):
        return o.n
    return -1


def sorted_out(o: object) -> int:
    if not isinstance(o, frozenset):
        return 0
    return o.n


def exactly(o: object) -> int:
    return o.n if type(o) is list else -1


def either(o: object) -> bool:
    return isinstance(o, (frozenset, ValueError))


def test_isinstance_narrows_to_the_own_class() -> None:
    assert [held(list(3)), held(frozenset(4)), held(5), held([1])] == [3, 5, -1, -1]
    assert [sorted_out(frozenset(1)), sorted_out(list(1))] == [2, 0]
    assert [exactly(list(7)), exactly(frozenset(7))] == [7, -1]
    assert [either(frozenset(1)), either(ValueError(1)), either(list(1))] == [True, True, False]


def caught(n: int) -> str:
    try:
        if n == 0:
            raise ValueError(7)
        if n == 1:
            int("x")
        if n == 2:
            raise LookupError(9)
        raise KeyError("k")
    except LookupError as e:
        return f"lookup {e.code}"
    except ValueError as e:
        return f"value {e.code} {e}"
    except (TypeError, KeyError):
        return "key"
    except Exception as e:
        return f"runtime {type(e).__name__} {isinstance(e, ValueError)}"


def caught_in_a_tuple(n: int) -> int:
    try:
        if n == 0:
            raise LookupError(5)
        raise ValueError(6)
    except (LookupError, ValueError) as e:
        return e.code


def code_of(e: Exception) -> int:
    return e.code if isinstance(e, ValueError) else 0


def test_except_names_the_own_class() -> None:
    assert [caught(0), caught(1), caught(2), caught(3)] == ["value 7 own", "runtime ValueError False", "lookup 9", "key"]
    assert [caught_in_a_tuple(0), caught_in_a_tuple(1)] == [5, 6]
    assert [code_of(LookupError(8)), code_of(KeyError("k"))] == [8, 0]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_isinstance_narrows_to_the_own_class, test_isinstance_narrows_to_the_own_class.__name__)
    registry.add_test_method(test_except_names_the_own_class, test_except_names_the_own_class.__name__)
