# natpy-test: kind=case expect=run
# summary: `with` runs __exit__ on return/break/continue and accepts `__exit__ -> None`; a caught exception passed, stored and chained keeps its class; assert messages; list + list
# exercises: dunder-methods.md §9, exceptions.md §5, exceptions.md §6, collections.md

from __future__ import annotations
from abc import abstractmethod
from types import TracebackType
from typing import Iterator
from test_registry import ITestRegistry


class Recorder:
    log: list[str]

    def __init__(self) -> None:
        self.log = []


class Tracked:
    rec: Recorder
    name: str
    swallow: bool

    def __init__(self, rec: Recorder, name: str, swallow: bool) -> None:
        self.rec = rec
        self.name = name
        self.swallow = swallow

    def __enter__(self) -> Tracked:
        self.rec.log.append("enter " + self.name)
        return self

    def __exit__(self, exc_type: object | None, exc: object | None, tb: object | None) -> bool:
        self.rec.log.append("exit " + self.name + (" exc" if exc is not None else ""))
        return self.swallow


class Plain:
    rec: Recorder

    def __init__(self, rec: Recorder) -> None:
        self.rec = rec

    def __enter__(self) -> Plain:
        self.rec.log.append("enter plain")
        return self

    def __exit__(self, exc_type: object | None, exc: object | None, tb: object | None) -> None:
        self.rec.log.append("exit plain" + (" exc" if exc is not None else ""))


def return_inside(rec: Recorder) -> int:
    with Tracked(rec, "r", False):
        return 5
    return 0


def nested_return(rec: Recorder) -> str:
    with Tracked(rec, "outer", False):
        with Plain(rec):
            return "inner"
    return "swallowed"  # reachable only if Tracked's __exit__ (-> bool) swallowed an exception


def loop_leaves(rec: Recorder) -> int:
    total = 0
    for i in range(4):
        with Tracked(rec, str(i), False):
            if i == 1:
                continue
            if i == 3:
                break
            total += i
    return total


def gen(rec: Recorder) -> Iterator[int]:
    with Tracked(rec, "g", False):
        yield 1
        yield 2


def test_with_exit_paths() -> None:
    rec = Recorder()
    assert return_inside(rec) == 5
    assert rec.log == ["enter r", "exit r"]

    rec = Recorder()
    assert nested_return(rec) == "inner"
    assert rec.log == ["enter outer", "enter plain", "exit plain", "exit outer"]

    rec = Recorder()
    assert loop_leaves(rec) == 2
    assert rec.log == ["enter 0", "exit 0", "enter 1", "exit 1", "enter 2", "exit 2", "enter 3", "exit 3"]

    rec = Recorder()
    assert [v for v in gen(rec)] == [1, 2]
    assert rec.log == ["enter g", "exit g"]

    rec = Recorder()
    with Tracked(rec, "s", True):
        raise ValueError("swallowed")
    assert rec.log == ["enter s", "exit s exc"]

    rec = Recorder()
    propagated = False
    try:
        with Plain(rec):
            raise KeyError("k")
    except KeyError:
        propagated = True
    assert propagated
    assert rec.log == ["enter plain", "exit plain exc"]

    rec = Recorder()
    with Plain(rec):
        rec.log.append("body")
    assert rec.log == ["enter plain", "body", "exit plain"]


class AppError(Exception):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("app " + str(code))
        self.code = code


def describe(e: Exception) -> str:
    return type(e).__name__ + ":" + str(e)


def describe_value(e: ValueError) -> str:
    return "value:" + str(e)


def test_caught_exception_as_value() -> None:
    kept: list[Exception] = []
    try:
        raise ValueError("boom")
    except ValueError as e:
        assert describe_value(e) == "value:boom"
        assert describe(e) == "ValueError:boom"
        kept.append(e)
    try:
        raise AppError(7)
    except Exception as e:
        assert describe(e) == "AppError:app 7"
        alias = e
        kept.append(alias)
        assert isinstance(alias, AppError)
    try:
        raise KeyError("k")
    except (KeyError, IndexError) as e:
        assert describe(e) == "KeyError:'k'"
    assert [type(k).__name__ for k in kept] == ["ValueError", "AppError"]
    last = kept[1]
    if isinstance(last, AppError):
        assert last.code == 7
    else:
        assert False, "lost the subclass"

    cause_name = ""
    try:
        try:
            raise AppError(3)
        except AppError as e:
            raise ValueError("wrapped") from e
    except ValueError as outer:
        c = outer.__cause__
        if c is not None:
            cause_name = type(c).__name__
    assert cause_name == "AppError"


class CodedError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)

    @abstractmethod
    def code(self) -> int: ...


class NotFound(CodedError):
    hits: int

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.hits = 0

    def code(self) -> int:
        return 404


def code_of(e: CodedError) -> int:
    return e.code()


def test_caught_exception_reads_and_narrowing() -> None:
    try:
        raise NotFound("missing")
    except CodedError as e:
        assert code_of(e) == 404
        assert e.code() == 404
    seen: list[NotFound] = []
    try:
        raise NotFound("again")
    except Exception as e:
        if isinstance(e, NotFound):
            e.hits = 3
            assert code_of(e) == 404
            assert e.hits == 3
            seen.append(e)
        else:
            assert False, "not narrowed"
    assert seen[0].hits == 3 and str(seen[0]) == "again"


def test_assert_message_and_list_add() -> None:
    message = ""
    try:
        assert 1 + 1 == 3, "math is " + str(2)
    except AssertionError as e:
        message = str(e)
    assert message == "math is 2"
    bare = "unset"
    try:
        assert 1 > 2
    except AssertionError as e:
        bare = str(e)
    assert bare == ""

    a = [1, 2]
    b = [3]
    c = a + b
    assert c == [1, 2, 3]
    assert a == [1, 2] and b == [3]
    assert a + a == [1, 2, 1, 2]
    assert [x * 2 for x in a + b] == [2, 4, 6]
    names: list[str] = ["x"] + ["y", "z"]
    assert names == ["x", "y", "z"]


# ---- the conventional __exit__ signature, failing __enter__/__exit__, generator close ----
WLOG: list[str] = []


class Typed:
    name: str
    fail_enter: bool
    fail_exit: bool

    def __init__(self, name: str, fail_enter: bool = False, fail_exit: bool = False) -> None:
        self.name = name
        self.fail_enter = fail_enter
        self.fail_exit = fail_exit

    def __enter__(self) -> str:
        WLOG.append("enter " + self.name)
        if self.fail_enter:
            raise KeyError("enter " + self.name)
        return self.name

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        WLOG.append("exit " + self.name + ("" if exc is None else " " + type(exc).__name__))
        if exc_type is not None:
            WLOG.append("type " + exc_type.__name__)
        if self.fail_exit:
            raise IndexError("exit " + self.name)


class Variadic:
    def __enter__(self) -> Variadic:
        return self

    def __exit__(self, *args: object | None) -> None:
        WLOG.append("variadic " + str(len(args)) + " " + str(args[1] is None))


def wtake() -> list[str]:
    out = list(WLOG)
    WLOG.clear()
    return out


def wmark(s: str) -> int:
    WLOG.append(s)
    return 7


def return_value_before_exit() -> int:
    with Typed("a"):
        return wmark("value")


def second_enter_fails() -> None:
    with Typed("a"), Typed("b", fail_enter=True):
        WLOG.append("body")


def inner_exit_fails() -> None:
    with Typed("a"), Typed("b", fail_exit=True):
        WLOG.append("body")


def exit_fails_while_handling() -> None:
    with Typed("a", fail_exit=True):
        raise ValueError("body")


def suspended_in_with() -> Iterator[int]:
    with Typed("g"):
        yield 1
        yield 2


def bound_name_after_none_exit() -> str:
    with Typed("x") as name:
        got = name
    return got


def test_with_exit_edges() -> None:
    WLOG.clear()
    assert return_value_before_exit() == 7
    assert wtake() == ["enter a", "value", "exit a"]
    kind = ""
    try:
        second_enter_fails()
    except KeyError:
        kind = "key"
    assert kind == "key"
    assert wtake() == ["enter a", "enter b", "exit a KeyError", "type KeyError"]
    try:
        inner_exit_fails()
    except IndexError as e:
        kind = "index " + str(e)
    assert kind == "index exit b"
    assert wtake() == ["enter a", "enter b", "body", "exit b", "exit a IndexError", "type IndexError"]
    context = ""
    try:
        exit_fails_while_handling()
    except IndexError as e:
        c = e.__context__
        if c is not None:
            context = type(c).__name__
    assert context == "ValueError"
    assert wtake() == ["enter a", "exit a ValueError", "type ValueError"]
    for x in suspended_in_with():
        break
    assert wtake() == ["enter g", "exit g GeneratorExit", "type GeneratorExit"]
    assert bound_name_after_none_exit() == "x"
    assert wtake() == ["enter x", "exit x"]
    with Variadic():
        pass
    assert wtake() == ["variadic 3 True"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_with_exit_paths, test_with_exit_paths.__name__)
    registry.add_test_method(test_caught_exception_as_value, test_caught_exception_as_value.__name__)
    registry.add_test_method(test_caught_exception_reads_and_narrowing,
                             test_caught_exception_reads_and_narrowing.__name__)
    registry.add_test_method(test_assert_message_and_list_add, test_assert_message_and_list_add.__name__)
    registry.add_test_method(test_with_exit_edges, test_with_exit_edges.__name__)
