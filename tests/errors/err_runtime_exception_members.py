# natpy-test: kind=error expect=error error-stage=check
# summary: a value typed as a runtime exception class (Exception, ValueError, ...) has only `args`, `__cause__`, `__context__` and object's members, derives from no user class, satisfies no Protocol, and an unrelated `isinstance` does not narrow it
# exercises: 01-type-system/nullability.md, 01-type-system/classes-inheritance.md, 02-runtime-library/exceptions.md
# expect-error: 'Exception' object has no attribute 'log'
# expect-error: 'Exception' is not assignable to 'Loggable'
# expect-error: 'ValueError' object has no attribute 'code'
# expect-error: 'ValueError' is not assignable to 'KeyError'
# expect-error: 'Plain' is not assignable to 'Exception'
# expect-error: 'ValueError' is not assignable to 'HasLog'
from __future__ import annotations

from typing import Protocol


class Loggable:
    def log(self) -> str:
        return "logged"


class LogErr(Exception, Loggable):
    pass


class Plain:
    pass


class HasLog(Protocol):
    def log(self) -> str: ...


def use_log(x: HasLog) -> str:
    return x.log()


def mixin_test() -> None:
    try:
        raise LogErr("x")
    except Exception as e:
        if isinstance(e, Loggable):
            print(e.log())
            l: Loggable = e
            print(l.log())


def hierarchy_test() -> None:
    try:
        raise ValueError("bad")
    except ValueError as e:
        ok: Exception = e
        print(ok.args, e.__cause__, str(e))
        print(e.code)
        k: KeyError = e
        print(k)
    p: Exception = Plain()
    print(p)
    try:
        raise ValueError("v")
    except ValueError as v:
        print(use_log(v))


def __main__() -> int:
    mixin_test()
    hierarchy_test()
    return 0
