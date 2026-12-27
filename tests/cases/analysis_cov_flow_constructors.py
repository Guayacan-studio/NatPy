# natpy-test: kind=case expect=run
# summary: constructors that store a field inside `try`, `with` or an endless loop and store it on every path that returns
# exercises: 01-type-system/classes-inheritance.md
from __future__ import annotations

import sys
from typing import NoReturn

from test_registry import ITestRegistry


class L:
    v: int
    m: str

    def __init__(self, k: int) -> None:
        if k > 0:
            raise ValueError("no")
        self.v = 1
        self.m = "m"


def fail() -> NoReturn:
    raise KeyError("fail")


class Lock:
    def __enter__(self) -> None:
        pass
    def __exit__(self, a: object, b: object, c: object) -> None:
        pass


class Raises:
    a: L

    def __init__(self, k: int) -> None:
        try:
            self.a = L(k)
        except ValueError:
            raise KeyError("x")


class Handler:
    a: L

    def __init__(self, k: int) -> None:
        try:
            self.a = L(k)
        except ValueError:
            self.a = L(0)


class Fails:
    a: L

    def __init__(self, k: int) -> None:
        try:
            self.a = L(k)
        except ValueError:
            fail()


class Exits:
    a: L

    def __init__(self, k: int) -> None:
        try:
            self.a = L(k)
        except ValueError:
            print("bad")
            sys.exit(2)


class Final:
    a: L

    def __init__(self, k: int) -> None:
        try:
            self.a = L(k)
        finally:
            print("done")


class Else:
    a: L
    b: str

    def __init__(self, k: int) -> None:
        try:
            x = L(k)
        except ValueError:
            x = L(0)
        else:
            self.b = "else"
        finally:
            self.b = "finally"
        self.a = x


class Loop:
    a: L

    def __init__(self, k: int) -> None:
        while True:
            try:
                self.a = L(k)
                break
            except ValueError:
                k -= 1


class With:
    a: L

    def __init__(self, k: int) -> None:
        with Lock():
            self.a = L(k)


class Copies:
    a: L
    s: str

    def __init__(self, o: L, k: int) -> None:
        try:
            self.a = o
            self.s = o.m
            print(L(k).v)
        except ValueError:
            pass


class Known:
    a: L
    b: L

    def __init__(self, k: int) -> None:
        try:
            self.a = L(0)
            self.b = self.a
        except (ValueError, KeyError) as e:
            raise


class Nested:
    a: L

    def __init__(self, k: int) -> None:
        try:
            try:
                self.a = L(k)
            except ValueError:
                self.a = L(0)
        except KeyError:
            raise


def test_fields_stored_on_every_path() -> None:
    stored = [Raises(0).a.v, Handler(1).a.v, Final(0).a.v, Loop(2).a.v, With(0).a.v, Known(0).b.v, Nested(1).a.v]
    assert stored == [1] * 7 and Else(1).b == "finally" and Copies(L(0), 1).s == "m"
    ends: list[str] = []
    try:
        Fails(1)
    except KeyError as e:
        ends.append(str(e))
    try:
        Exits(1)
    except SystemExit:
        ends.append("exit")
    try:
        Final(1)
    except ValueError as e:
        ends.append(str(e))
    assert ends == ["'fail'", "exit", "no"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_fields_stored_on_every_path, test_fields_stored_on_every_path.__name__)
