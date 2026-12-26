# natpy-test: kind=case expect=run
# summary: exceptions built with every kind of argument, chained through __context__, and kept as values; the text of
#   objects, floats and None in every position; casts and isinstance of tuples and nullables held as objects
# exercises: 02-runtime-library/exceptions.md, 02-runtime-library/strings.md, 01-type-system/runtime-type-info.md

from __future__ import annotations
from typing import Callable
from test_registry import ITestRegistry


class _Own(Exception):
    code: int

    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


class _Silent(Exception):
    pass


class _Named:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return "<" + self.name + ">"


class _Both(_Named):
    def __str__(self) -> str:
        return "both " + self.name


def _describe(e: BaseException) -> str:
    return f"{type(e).__name__} | {e} | {e!r} | {e.args}"


def test_arguments() -> None:
    errors: list[Exception] = [KeyError(), KeyError("k"), KeyError(1), KeyError("a", 2), KeyError(None), AssertionError(), AssertionError("a"),
                               AssertionError(1, "b"), ValueError(""), ValueError("it's"), IndexError((1, 2)), TypeError([1]), _Own("m", 3), _Silent(),
                               _Silent("x", 1.5, True, None), LookupError(b"b"), RuntimeError(_Both("n")), Exception(_Named("n"), _Both("m"))]
    for e in errors:
        print(_describe(e))


def _fail(kind: int) -> int:
    if kind == 0:
        raise ValueError("first")
    if kind == 1:
        assert kind == 0, "asserted"
    if kind == 2:
        assert kind == 0
    if kind == 3:
        return [1][kind]
    if kind == 4:
        return {"a": 1}["b"]
    return 1 // (kind - 5)


def test_context() -> None:
    for kind in range(6):
        try:
            try:
                _fail(kind)
            except (ValueError, AssertionError, LookupError, ZeroDivisionError) as e:
                try:
                    raise _Own("second", kind)
                except _Own as f:
                    print(f.__context__ is e, f.__cause__ is None)
                    raise RuntimeError("third") from f
        except RuntimeError as g:
            links: list[str] = []
            at: BaseException | None = g
            while at is not None:
                links.append(type(at).__name__)
                at = at.__context__
            print(links, g.__cause__ is g.__context__, g.__suppress_context__)


def test_context_without_a_cycle() -> None:
    first: ValueError = ValueError("first")
    second: ValueError = ValueError("second")
    third: ValueError = ValueError("third")
    try:
        try:
            try:
                raise first
            except ValueError:
                raise second
        except ValueError:
            raise third
    except ValueError as e:
        try:
            raise first
        except ValueError as f:
            print(f is first, f.__context__ is third, third.__context__ is second, second.__context__ is None)
        try:
            raise e
        except ValueError as f:
            print(f is third, f.__context__ is second)


def test_text() -> None:
    values: list[object | None] = [None, _Named("a"), _Both("b"), "q'\"\\\n\x01\u00e9\U0001f600\ud7ff", b"\x00a'\"\xff", 1.0, 1e100, -0.0, 1e-7, True,
                                   (1,), (), [None], {"a": None}, {1}, ("a", (None, 2.5)), ValueError("v"), int, str, _Named]
    for v in values:
        print(str(v), repr(v), f"{v}", f"{v!r}", f"{v!s:>4}")
    names: list[_Named | None] = [_Named("a"), None, _Both("b")]
    text: str | None = None
    number: float | None = 2.0
    print(names, text, number, str(names[1]), repr(names[2]), [text, "a"], (number, None), {"k": text})


def _holds(v: object) -> str:
    return "".join(["ny"[x] for x in [isinstance(v, tuple), isinstance(v, int), isinstance(v, float), isinstance(v, str), isinstance(v, bool)]])


def test_objects() -> None:
    values: list[object] = [(1, "a"), (1,), (1, "a", 2.0), (), 1, 2.0, True, "s", [1], _Named("z")]
    print([_holds(v) for v in values])


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_arguments, test_arguments.__name__)
    registry.add_test_method(test_context, test_context.__name__)
    registry.add_test_method(test_context_without_a_cycle, test_context_without_a_cycle.__name__)
    registry.add_test_method(test_text, test_text.__name__)
    registry.add_test_method(test_objects, test_objects.__name__)
