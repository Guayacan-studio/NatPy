# natpy-test: kind=case expect=run
# summary: exception classes: class-body field values, `e.args` of a class whose __init__ never calls the base's, a
#   __repr__ without a __str__, super().__str__()/__repr__() with none declared above, OSError(errno, ...) subclasses
# exercises: 02-runtime-library/exceptions.md, 03-semantics/dunder-methods.md
from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass

from test_registry import ITestRegistry


class AppError(Exception):
    code: int = 1
    hint: str = "none"
    items: list[int] = []
    parent: AppError | None = None


class Locked(AppError):
    code = 3
    items = [1, 2]


class Missing(AppError):
    code: int = 4
    extra: float = 0.5


class Silent(ValueError):
    field: str

    def __init__(self, field: str, problem: str, *rest: int) -> None:
        self.field = field


class SilentKid(Silent):
    extra: int = 7

    def __init__(self, z: str) -> None:
        super().__init__("f", z, 3, 4)


class KwError(ValueError):
    b: str

    def __init__(self, a: int, *, b: str = "x", c: int | None = None) -> None:
        self.b = b


class NoneError(KeyError):
    def __init__(self, a: int | None, b: str | None, c: float = 2.5) -> None:
        pass


class CallError(Exception):
    result: int

    def __init__(self, f: Callable[[int], int]) -> None:
        self.result = f(3)


@dataclass
class DataError(Exception):
    code: int
    msg: str = "m"


class ReprOnly(Exception):
    def __repr__(self) -> str:
        return "ReprOnly(!)"


class Positioned(AppError):
    line: int

    def __init__(self, message: str, line: int) -> None:
        super().__init__(message)
        self.line = line

    def __str__(self) -> str:
        return f"{self.line}: {super().__str__()}"

    def __repr__(self) -> str:
        return "<" + super().__repr__() + ">"


def test_class_body_values() -> None:
    a = AppError("a")
    assert (a.code, a.hint, len(a.items), str(a)) == (1, "none", 0, "a") and a.parent is None
    b = Locked("b")
    assert (b.code, b.hint, b.items, str(b)) == (3, "none", [1, 2], "b")
    c = Missing("c", 2)
    assert (c.code, c.extra, c.args) == (4, 0.5, ("c", 2))
    assert (AppError.code, Locked.code, Missing.code) == (1, 3, 4)
    try:
        raise Locked("x")
    except AppError as e:
        assert e.code == 3 and AppError().code == 1
        e.code = 9
        assert e.code == 9


def test_args_without_super_init() -> None:
    e = Silent("name", "too long")
    assert e.args == ("name", "too long") and e.field == "name"
    assert str(e) == "('name', 'too long')" and repr(e) == "Silent('name', 'too long')"
    assert Silent("n", "p", 5, 6).args == ("n", "p", 5, 6)
    assert Silent("n", "p", *[8, 9]).args == ("n", "p", 8, 9)
    k = SilentKid("q")
    assert k.args == ("q",) and str(k) == "q" and k.extra == 7
    w = KwError(4, b="u", c=3)
    assert w.args == (4,) and str(w) == "4" and w.b == "u"
    assert repr(NoneError(None, None)) == "NoneError(None, None)"
    assert repr(NoneError(b="1", a=3)) == "NoneError()"
    assert repr(DataError(3)) == "DataError(code=3, msg='m')" and DataError(3).args == (3,)
    assert CallError(lambda x: x + 1).result == 4
    try:
        raise Silent("a", "b")
    except ValueError as v:
        assert v.args == ("a", "b")


class HidesMembers(Exception):
    cause: str = "c"
    context: int = 4
    message: str = "m"


class HidesMembersInit(Exception):
    cause: str
    message: str

    def __init__(self, cause: str, message: str) -> None:
        super().__init__(message)
        self.cause = cause
        self.message = message


def test_fields_named_like_runtime_members() -> None:
    seen: list[str] = []
    for i in range(2):
        try:
            if i == 0:
                raise HidesMembers("x") from ValueError("v")
            raise HidesMembersInit("x", "y") from ValueError("w")
        except HidesMembers as e:
            seen.append(f"{e.cause} {e.context} {e.message} {e} {e.__cause__}")
        except HidesMembersInit as e:
            seen.append(f"{e.cause} {e.message} {e} {e.__cause__}")
            e.__cause__ = None
            assert e.__cause__ is None and e.cause == "x"
    assert seen == ["c 4 m x v", "x y y w"]


def test_str_and_repr() -> None:
    m = ReprOnly("two errors")
    assert str(m) == "two errors" and repr(m) == "ReprOnly(!)" and f"{m} {m!r}" == "two errors ReprOnly(!)"
    e: Exception = m
    assert str(e) == "two errors" and repr(e) == "ReprOnly(!)"
    p = Positioned("bad", 3)
    assert str(p) == "3: bad" and repr(p) == "<Positioned('bad')>"


class Plain:
    pass


class Named(Plain):
    def __repr__(self) -> str:
        return "Named" + str(super().__repr__().startswith("<"))


class Shown(Named):
    def __str__(self) -> str:
        return "[" + super().__str__() + "]"

    def __hash__(self) -> int:
        return super().__hash__() * 0 + 4

    def __eq__(self, o: object) -> bool:
        return super().__eq__(o) is True


def text_of(n: Named) -> str:
    return f"{n} {n!r} {str(n)}"


def test_super_object_dunders() -> None:
    s = Shown()
    assert str(s) == "[NamedTrue]" and hash(s) == 4 and s == s and s != Shown()
    # A subclass's __str__ is seen through a class that declares only __repr__.
    assert text_of(s) == "[NamedTrue] NamedTrue [NamedTrue]" and text_of(Named()) == "NamedTrue NamedTrue NamedTrue"


class AppOsError(OSError):
    def __init__(self, message: str) -> None:
        super().__init__(message)


class NumberedOsError(OSError):
    k: int = 3


def test_oserror() -> None:
    shown = [
        f"{type(e).__name__} {e} {e.args} {e.errno} {e.strerror} {e.filename}"
        for e in [
            OSError(), OSError("a"), OSError(None, "z"), OSError(2, "gone", "x.txt"), OSError(13, "p"), OSError(1, "p"),
            OSError(17, "x"), OSError(21, "x"), OSError(20, "x"), OSError(5, "x"), AppOsError("k"),
            NumberedOsError(2, "z"), TimeoutError("t"), TimeoutError(), PermissionError(2, "why", "f"),
            io.UnsupportedOperation("no"),
        ]
    ]
    assert shown == [
        "OSError  () None None None",
        "OSError a ('a',) None None None",
        "OSError [Errno None] z (None, 'z') None z None",
        "FileNotFoundError [Errno 2] gone: 'x.txt' (2, 'gone') 2 gone x.txt",
        "PermissionError [Errno 13] p (13, 'p') 13 p None",
        "PermissionError [Errno 1] p (1, 'p') 1 p None",
        "FileExistsError [Errno 17] x (17, 'x') 17 x None",
        "IsADirectoryError [Errno 21] x (21, 'x') 21 x None",
        "NotADirectoryError [Errno 20] x (20, 'x') 20 x None",
        "OSError [Errno 5] x (5, 'x') 5 x None",
        "AppOsError k ('k',) None None None",
        "NumberedOsError [Errno 2] z (2, 'z') 2 z None",
        "TimeoutError t ('t',) None None None",
        "TimeoutError  () None None None",
        "PermissionError [Errno 2] why: 'f' (2, 'why') 2 why f",
        "UnsupportedOperation no ('no',) None None None",
    ]
    assert NumberedOsError("k").k == 3
    caught = ""
    try:
        raise OSError(2, "No such file")
    except FileNotFoundError as e:
        caught = f"missing {e.errno}"
    except OSError:
        caught = "other"
    assert caught == "missing 2"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_class_body_values, test_class_body_values.__name__)
    registry.add_test_method(test_args_without_super_init, test_args_without_super_init.__name__)
    registry.add_test_method(test_fields_named_like_runtime_members, test_fields_named_like_runtime_members.__name__)
    registry.add_test_method(test_str_and_repr, test_str_and_repr.__name__)
    registry.add_test_method(test_super_object_dunders, test_super_object_dunders.__name__)
    registry.add_test_method(test_oserror, test_oserror.__name__)
