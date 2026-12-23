# natpy-test: kind=case expect=run
# summary: `except (A, B) [as e]:` and `isinstance(x, (A, B))` with a tuple of classes -- first match wins, the bound exception is the members' nearest common class, narrowing is the members' join
# exercises: 02-runtime-library/exceptions.md §2, 01-type-system/nullability.md §3, 03-semantics/control-flow.md §1b

from __future__ import annotations
from test_registry import ITestRegistry


class AppError(Exception):
    code: int

    def __init__(self, msg: str, code: int) -> None:
        super().__init__(msg)
        self.code = code


class DiskError(AppError):
    pass


class NetError(AppError):
    pass


class Unrelated(Exception):
    pass


def raise_kind(n: int) -> None:
    if n == 0:
        raise DiskError("disk", 10)
    if n == 1:
        raise NetError("net", 20)
    if n == 2:
        raise Unrelated("other")
    if n == 3:
        raise KeyError("k")
    if n == 4:
        raise ValueError("v")


def classify(n: int) -> str:
    try:
        raise_kind(n)
    except (DiskError, NetError) as e:
        return "app:" + str(e.code)
    except (KeyError, IndexError):
        return "lookup"
    except (ValueError, TypeError) as e:
        return "value:" + str(e)
    except Unrelated:
        return "unrelated"
    return "none"


def test_tuple_handlers_match_members() -> None:
    assert classify(0) == "app:10"
    assert classify(1) == "app:20"
    assert classify(2) == "unrelated"
    assert classify(3) == "lookup"
    assert classify(4) == "value:v"
    assert classify(5) == "none"


def first_match_wins(n: int) -> str:
    # A tuple handler earlier in the chain takes the exception before a later, narrower one.
    try:
        raise_kind(n)
    except (AppError, Unrelated):
        return "first"
    except DiskError:
        return "second"
    except Exception:
        return "last"
    return "none"


def test_first_match_wins() -> None:
    assert first_match_wins(0) == "first"
    assert first_match_wins(2) == "first"
    assert first_match_wins(3) == "last"
    assert first_match_wins(5) == "none"


def tuple_handler_with_flow(n: int) -> list[str]:
    # The shared body runs for either member with `break`/`continue`/`raise`, locals and closures.
    seen: list[str] = []
    for i in range(n):
        try:
            raise_kind(i)
        except (DiskError, NetError) as e:
            tag = "e" + str(e.code)
            add = lambda s: seen.append(tag + s)
            add("!")
            if e.code == 20:
                continue
        except (Unrelated, KeyError):
            seen.append("stop")
            break
        seen.append("tail" + str(i))
    return seen


def test_tuple_handler_bodies() -> None:
    assert tuple_handler_with_flow(5) == ["e10!", "tail0", "e20!", "stop"]


def reraise(n: int) -> str:
    try:
        try:
            raise_kind(n)
        except (DiskError, NetError) as e:
            raise
    except AppError as outer:
        return "outer:" + str(outer.code)
    return "none"


def test_tuple_handler_bare_raise() -> None:
    assert reraise(0) == "outer:10"
    assert reraise(1) == "outer:20"
    assert reraise(5) == "none"


def with_finally_and_else(n: int) -> str:
    log = ""
    try:
        try:
            raise_kind(n)
        except (Unrelated, KeyError, ValueError):
            log += "h"
        else:
            log += "e"
        finally:
            log += "f"
    except AppError:
        log += "A"
    return log


def test_tuple_handler_with_else_and_finally() -> None:
    assert with_finally_and_else(2) == "hf"
    assert with_finally_and_else(3) == "hf"
    assert with_finally_and_else(5) == "ef"
    assert with_finally_and_else(0) == "fA"


class Animal:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class Dog(Animal):
    pass


class Cat(Animal):
    pass


class Fish(Animal):
    pass


def pet_or_not(a: Animal) -> str:
    if isinstance(a, (Dog, Cat)):
        return "pet:" + a.name
    return "other:" + a.name


def test_isinstance_class_tuple() -> None:
    assert pet_or_not(Dog("d")) == "pet:d"
    assert pet_or_not(Cat("c")) == "pet:c"
    assert pet_or_not(Fish("f")) == "other:f"


def describe(x: object) -> str:
    if isinstance(x, (int, str)):
        return "scalar"
    if isinstance(x, (Dog, Cat)):
        return "pet:" + x.name
    if not isinstance(x, (float, Fish)):
        return "unknown"
    return "float-or-fish"


def test_isinstance_tuple_on_object() -> None:
    assert describe(1) == "scalar"
    assert describe("s") == "scalar"
    assert describe(Cat("c")) == "pet:c"
    assert describe(Fish("f")) == "float-or-fish"
    assert describe(2.5) == "float-or-fish"
    assert describe(b"x") == "unknown"


def maybe_name(a: Animal | None) -> str:
    if isinstance(a, (Dog, Cat)):
        return a.name
    return "-"


def test_isinstance_tuple_narrows_nullable() -> None:
    assert maybe_name(None) == "-"
    assert maybe_name(Dog("d")) == "d"
    assert maybe_name(Fish("f")) == "-"


class ParseError(ValueError):
    line: int = 3


class Job:
    err: object

    def __init__(self, err: object) -> None:
        self.err = err

    def why(self) -> str:
        if isinstance(self.err, OSError):
            return f"{self.err.errno} {self.err.args}"
        if not isinstance(self.err, ValueError) or len(self.err.args) == 0:
            return "no"
        return str(self.err.args[0])


def of_object(e: object) -> str:
    if isinstance(e, ParseError):
        return f"parse {e.args} {e.line}"
    if isinstance(e, (KeyError, IndexError)):
        return f"lookup {e.args} {e}"
    if isinstance(e, Exception):
        return f"exc {e.args} {type(e).__name__} {e.__cause__ is None}"
    return "none"


def of_exception(e: Exception | None) -> str:
    if isinstance(e, ValueError):
        v: ValueError = e
        return f"value {v.args} {isinstance(e, ParseError)}"
    if type(e) is TypeError:
        return f"exact {e.args}"
    if isinstance(e, BaseException):
        return f"base {e.args}"
    return "none"


def of_value_error(e: ValueError) -> int:
    if isinstance(e, ParseError):
        return e.line
    return len(e.args) if isinstance(e, Exception) else 0


# The runtime's own exception classes narrow like any class, though they have no class body of their own.
def test_isinstance_runtime_exception_narrows() -> None:
    assert of_object(ParseError("p", 1)) == "parse ('p', 1) 3" and of_object(KeyError("k")) == "lookup ('k',) 'k'"
    assert of_object(RuntimeError(2.5, None)) == "exc (2.5, None) RuntimeError True" and of_object(3) == "none"
    assert of_exception(ParseError("c")) == "value ('c',) True" and of_exception(ValueError(1)) == "value (1,) False"
    assert of_exception(TypeError("t")) == "exact ('t',)" and of_exception(KeyError("a")) == "base ('a',)"
    assert of_exception(None) == "none" and of_value_error(ParseError()) == 3 and of_value_error(ValueError(1, 2)) == 2
    assert Job(ValueError("a")).why() == "a" and Job(ValueError()).why() == "no" and Job(3).why() == "no"
    assert Job(FileNotFoundError(2, "x")).why() == "2 (2, 'x')"
    es: list[object] = [ValueError("a"), 3, IndexError("i")]
    assert [e.args[0] for e in es if isinstance(e, Exception)] == ["a", "i"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuple_handlers_match_members, test_tuple_handlers_match_members.__name__)
    registry.add_test_method(test_first_match_wins, test_first_match_wins.__name__)
    registry.add_test_method(test_tuple_handler_bodies, test_tuple_handler_bodies.__name__)
    registry.add_test_method(test_tuple_handler_bare_raise, test_tuple_handler_bare_raise.__name__)
    registry.add_test_method(test_tuple_handler_with_else_and_finally, test_tuple_handler_with_else_and_finally.__name__)
    registry.add_test_method(test_isinstance_class_tuple, test_isinstance_class_tuple.__name__)
    registry.add_test_method(test_isinstance_tuple_on_object, test_isinstance_tuple_on_object.__name__)
    registry.add_test_method(test_isinstance_tuple_narrows_nullable, test_isinstance_tuple_narrows_nullable.__name__)
    registry.add_test_method(test_isinstance_runtime_exception_narrows, test_isinstance_runtime_exception_narrows.__name__)
