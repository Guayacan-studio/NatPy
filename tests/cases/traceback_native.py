# natpy-test: kind=native-only expect=run
# summary: traceback.format_exc/print_exc/format_exception/format_exception_only/print_exception -- the
#   "Type: message" line of the exception in flight (or held), the cause/context chain with CPython's connecting
#   sentences, and CPython's "NoneType: None" outside a handler; native-only because CPython's output carries the
#   frames NatPy does not keep ("Traceback (most recent call last):" and File/line entries)
# exercises: runtime/python/natpy_stdlib/traceback.py

from __future__ import annotations
import io
import traceback


class GameError(Exception):
    pass


def _in_flight() -> str:
    # called from inside a handler: the exception being handled is visible to callees
    return traceback.format_exc()


def _check_basic() -> None:
    text: str = ""
    try:
        raise ValueError("boom")
    except ValueError:
        text = traceback.format_exc()
    assert text == "ValueError: boom\n"
    try:
        raise KeyError("k")
    except KeyError:
        text = traceback.format_exc()
    assert text == "KeyError: 'k'\n"
    try:
        raise IndexError()
    except IndexError:
        text = traceback.format_exc()
    assert text == "IndexError\n"
    try:
        raise GameError("custom")
    except GameError:
        text = traceback.format_exc()
    assert text.endswith("GameError: custom\n")
    try:
        raise ValueError("deep")
    except ValueError:
        text = _in_flight()
    assert text == "ValueError: deep\n"
    try:
        raise ZeroDivisionError("division by zero")
    except ArithmeticError:
        text = traceback.format_exc()
    assert text == "ZeroDivisionError: division by zero\n"
    # a nested handler that completed hands the handled exception back to the enclosing one
    try:
        raise ValueError("outer")
    except ValueError:
        try:
            raise KeyError("inner")
        except KeyError:
            pass
        text = traceback.format_exc()
    assert text == "ValueError: outer\n"


def _check_outside_a_handler() -> None:
    assert traceback.format_exc() == "NoneType: None\n"


def _check_chains() -> None:
    text: str = ""
    try:
        try:
            raise ValueError("inner")
        except ValueError as inner:
            raise RuntimeError("outer") from inner
    except RuntimeError:
        text = traceback.format_exc()
    assert text == (
        "ValueError: inner\n"
        + "\n"
        + "The above exception was the direct cause of the following exception:\n"
        + "\n"
        + "RuntimeError: outer\n"
    )
    try:
        try:
            raise ValueError("first")
        except ValueError as first:
            raise KeyError("second")
    except KeyError:
        text = traceback.format_exc()
    # raised inside a handler, the new one gets the handled exception as its context, class included
    assert text.endswith(
        "\nDuring handling of the above exception, another exception occurred:\n\nKeyError: 'second'\n"
    )
    assert text.startswith("ValueError: first\n")
    try:
        try:
            raise ValueError("first")
        except ValueError:
            raise KeyError("second")
    except KeyError:
        text = traceback.format_exc()
    assert text.startswith("ValueError: first\n")
    try:
        try:
            raise ValueError("first")
        except ValueError as first:
            raise KeyError("second")
    except KeyError:
        text = traceback.format_exc(None, False)
    assert text == "KeyError: 'second'\n"
    # `from None` (and any `from`) suppresses the context in the printed chain.
    try:
        try:
            raise ValueError("hidden")
        except ValueError:
            raise KeyError("shown") from None
    except KeyError:
        text = traceback.format_exc()
    assert text == "KeyError: 'shown'\n"


def _check_held_exceptions() -> None:
    held: Exception = ValueError("held")
    assert traceback.format_exception(held) == ["ValueError: held\n"]
    assert traceback.format_exception_only(held) == ["ValueError: held\n"]
    quiet: Exception = GameError()
    assert traceback.format_exception_only(quiet)[0].endswith("GameError\n")


def _check_printing() -> None:
    sink: io.StringIO = io.StringIO()
    try:
        raise ValueError("printed")
    except ValueError:
        traceback.print_exc(None, sink)
    assert sink.getvalue() == "ValueError: printed\n"
    other: io.StringIO = io.StringIO()
    held: Exception = KeyError("x")
    traceback.print_exception(held, None, other)
    assert other.getvalue() == "KeyError: 'x'\n"


def __main__() -> int:
    _check_basic()
    _check_outside_a_handler()
    _check_chains()
    _check_held_exceptions()
    _check_printing()
    return 0
