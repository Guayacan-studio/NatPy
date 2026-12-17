# natpy-test: kind=case expect=run
# summary: str(e)/repr(e)/print(e)/f"{e}" on a caught exception -- the runtime primitives
#   (ValueError/TypeError/IndexError/KeyError), stdlib and user Exception subclasses (with and
#   without their own __str__), and KeyError's repr-of-key str() for container lookup misses.
from __future__ import annotations
from test_registry import ITestRegistry


class AppError(Exception):
    def __init__(self, msg: str) -> None:
        super().__init__(msg)


class BareError(Exception):
    pass


class BareSub(BareError):
    pass


class Coded(RuntimeError):
    code: int

    def __init__(self, msg: str, code: int) -> None:
        super().__init__(msg, code)
        self.code = code


class DetailedError(AppError):
    code: int

    def __init__(self, msg: str, code: int) -> None:
        super().__init__(msg)
        self.code = code

    def __str__(self) -> str:
        return "E" + str(self.code)


def raise_value(msg: str) -> None:
    raise ValueError(msg)


def count_args(*args: object) -> int:
    return len(args)


def test_runtime_exception_str_repr() -> None:
    try:
        raise_value("bad value")
    except ValueError as e:
        assert str(e) == "bad value"
        assert repr(e) == "ValueError('bad value')"
        assert f"<{e}> {e!r}" == "<bad value> ValueError('bad value')"
    try:
        raise TypeError("it's wrong")
    except TypeError as e:
        assert str(e) == "it's wrong"
        assert repr(e) == 'TypeError("it\'s wrong")'
    try:
        raise IndexError("idx")
    except IndexError as e:
        assert str(e) == "idx"
        assert repr(e) == "IndexError('idx')"


def test_key_error() -> None:
    try:
        raise KeyError("k")
    except KeyError as e:
        assert str(e) == "'k'"
        assert repr(e) == "KeyError('k')"
    d: dict[str, int] = {"a": 1}
    try:
        print(d["missing"])
    except KeyError as e:
        assert str(e) == "'missing'"
        assert repr(e) == "KeyError('missing')"
    by_int: dict[int, str] = {1: "x"}
    try:
        print(by_int[5])
    except KeyError as e:
        assert str(e) == "5"
        assert repr(e) == "KeyError(5)"
    try:
        del d["gone"]
    except KeyError as e:
        assert str(e) == "'gone'"
    s: set[int] = {1, 2}
    try:
        s.remove(3)
    except KeyError as e:
        assert str(e) == "3"


def test_subclass_str_repr() -> None:
    try:
        raise AppError("app failed")
    except AppError as e:
        assert str(e) == "app failed"
        assert repr(e) == "AppError('app failed')"
    try:
        raise DetailedError("detail", 42)
    except AppError as e:
        assert str(e) == "E42"
    try:
        raise RuntimeError("rt")
    except RuntimeError as e:
        assert str(e) == "rt"
        assert repr(e) == "RuntimeError('rt')"
    try:
        raise_value("printed")
    except ValueError as e:
        print(e)


def describe(i: int) -> str:
    try:
        if i == 0:
            raise ValueError()
        elif i == 1:
            raise ValueError("")
        elif i == 2:
            raise ValueError("a", 1)
        elif i == 3:
            raise BareError("x")
        elif i == 4:
            raise BareSub()
        elif i == 5:
            raise KeyError("k", 2)
        elif i == 6:
            raise RuntimeError()
        elif i == 7:
            raise Coded("bad", 7)
        else:
            raise OverflowError("big", 3.5)
    except Exception as e:
        return repr(e) + "|" + str(e)
    return ""


def test_exception_arguments() -> None:
    assert describe(0) == "ValueError()|"
    assert describe(1) == "ValueError('')|"
    assert describe(2) == "ValueError('a', 1)|('a', 1)"
    assert describe(3) == "BareError('x')|x"
    assert describe(4) == "BareSub()|"
    assert describe(5) == "KeyError('k', 2)|('k', 2)"
    assert describe(6) == "RuntimeError()|"
    assert describe(7) == "Coded('bad', 7)|('bad', 7)"
    assert describe(8) == "OverflowError('big', 3.5)|('big', 3.5)"


def index_error_text(i: int) -> str:
    xs: list[int] = [1]
    b: bytes = b"a"
    ba: bytearray = bytearray(b"a")
    try:
        if i == 0:
            print(xs[5])
        elif i == 1:
            xs[5] = 0
        elif i == 2:
            xs.pop(5)
        elif i == 3:
            empty: list[int] = []
            empty.pop()
        elif i == 4:
            del xs[5]
        elif i == 5:
            print("a"[5])
        elif i == 6:
            print(b[5])
        elif i == 7:
            print(ba[5])
        else:
            ba[5] = 1
    except IndexError as e:
        return str(e)
    return ""


def test_index_error_messages() -> None:
    assert index_error_text(0) == "list index out of range"
    assert index_error_text(1) == "list assignment index out of range"
    assert index_error_text(2) == "pop index out of range"
    assert index_error_text(3) == "pop from empty list"
    assert index_error_text(4) == "list assignment index out of range"
    assert index_error_text(5) == "string index out of range"
    assert index_error_text(6) == "index out of range"
    assert index_error_text(7) == "bytearray index out of range"
    assert index_error_text(8) == "bytearray index out of range"


def args_of(i: int) -> tuple[object | None, ...]:
    try:
        if i == 0:
            raise ValueError("bad", 42)
        elif i == 1:
            raise BareError()
        elif i == 2:
            d: dict[str, int] = {}
            print(d["missing"])
        elif i == 3:
            raise KeyError(None)
        else:
            xs: list[int] = []
            print(xs[3])
    except Exception as e:
        return e.args
    return ()


def test_exception_args_tuple() -> None:
    assert args_of(0) == ("bad", 42) and args_of(1) == () and args_of(2) == ("missing",)
    assert args_of(3) == (None,) and args_of(4) == ("list index out of range",)
    assert repr(args_of(0)) == "('bad', 42)" and len(args_of(1)) == 0
    try:
        raise ValueError("x", 1)
    except ValueError as e:
        msg, code = e.args
        assert str(msg) == "x" and str(code) == "1" and e.args == ("x", 1)
        try:
            raise RuntimeError(*e.args)
        except RuntimeError as r:
            assert repr(r) == "RuntimeError('x', 1)"


def test_narrowed_nullable_arguments() -> None:
    maybe: object | None = 5
    if maybe is not None:
        assert count_args(maybe, maybe) == 2
    name: str | None = "n"
    if name is None:
        return
    assert "{}!".format(name) == "n!"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_runtime_exception_str_repr, test_runtime_exception_str_repr.__name__)
    registry.add_test_method(test_key_error, test_key_error.__name__)
    registry.add_test_method(test_subclass_str_repr, test_subclass_str_repr.__name__)
    registry.add_test_method(test_narrowed_nullable_arguments, test_narrowed_nullable_arguments.__name__)
    registry.add_test_method(test_exception_arguments, test_exception_arguments.__name__)
    registry.add_test_method(test_index_error_messages, test_index_error_messages.__name__)
    registry.add_test_method(test_exception_args_tuple, test_exception_args_tuple.__name__)
