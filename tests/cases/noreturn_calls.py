# natpy-test: kind=case expect=run
# summary: a call of a `-> NoReturn` function (sys.exit, argparse's error, a user helper) leaves the block for definite assignment; overrides and nested branches
# exercises: 03-semantics/control-flow.md §5, 02-runtime-library/exceptions.md

from __future__ import annotations
from typing import NoReturn
import sys
from test_registry import ITestRegistry


def fail(msg: str) -> NoReturn:
    raise ValueError(msg)


def pick(flag: int) -> str:
    if flag == 1:
        v = "one"
    elif flag == 2:
        v = "two"
    else:
        fail("bad flag " + str(flag))
    return v


def exit_code(flag: bool) -> int:
    if flag:
        return 1
    sys.exit(3)


def loop_or_fail(xs: list[int]) -> int:
    for x in xs:
        if x > 10:
            found = x
            break
    else:
        fail("none above ten")
    return found


class Reporter:
    def die(self, msg: str) -> NoReturn:
        raise KeyError(msg)


class LoudReporter(Reporter):
    def die(self, msg: str) -> NoReturn:
        raise IndexError("loud " + msg)


def checked(r: Reporter, n: int) -> int:
    if n >= 0:
        result = n * 2
    else:
        r.die("negative")
    return result


def test_noreturn_leaves_the_block() -> None:
    assert pick(1) == "one"
    assert pick(2) == "two"
    try:
        pick(3)
        assert False, "pick(3) returned"
    except ValueError as e:
        assert str(e) == "bad flag 3"
    assert exit_code(True) == 1
    code = 0
    try:
        exit_code(False)
    except SystemExit as e:
        code = e.code
    assert code == 3
    assert loop_or_fail([1, 20, 30]) == 20
    try:
        loop_or_fail([1, 2])
        assert False, "loop_or_fail returned"
    except ValueError as e:
        assert str(e) == "none above ten"


def test_noreturn_methods() -> None:
    assert checked(Reporter(), 4) == 8
    kind = ""
    try:
        checked(LoudReporter(), -1)
    except IndexError as e:
        kind = "index " + str(e)
    except KeyError:
        kind = "key"
    assert kind == "index loud negative"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_noreturn_leaves_the_block, test_noreturn_leaves_the_block.__name__)
    registry.add_test_method(test_noreturn_methods, test_noreturn_methods.__name__)
