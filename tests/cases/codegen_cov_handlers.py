# natpy-test: kind=case expect=run
# summary: handlers of generators and functions by module, tuple and order, `with` whose exit swallows or not, chains of `if`
#   with a walrus, `assert` of several conditions
# exercises: 02-runtime-library/exceptions.md, 03-semantics/control-flow.md
from __future__ import annotations

import json
from collections.abc import Iterator

from test_registry import ITestRegistry


class Oops(ValueError):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__(f"oops{code}")
        self.code = code


log: list[str] = []


class Keep:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __enter__(self) -> str:
        log.append("+" + self.name)
        return self.name

    def __exit__(self, t: object, v: object, tb: object) -> bool:
        log.append("-" + self.name)
        return self.name == "eat"


class Plain:
    def __enter__(self) -> Plain:
        log.append("(")
        return self

    def __exit__(self, t: object, v: object, tb: object) -> None:
        log.append(")")


def guarded(n: int) -> Iterator[int]:
    try:
        yield n
        if n == 1:
            raise Oops(1)
        if n == 2:
            raise KeyError("k")
        yield n + 1
    except json.JSONDecodeError:
        log.append("json")
    except (Oops, IndexError):
        log.append("oops")
    except KeyError as e:
        log.append(str(e))
    finally:
        log.append("fin")


def bare(n: int) -> Iterator[int]:
    try:
        yield n
        yield n + 1
    except:
        log.append("bare")
    else:
        log.append("else")


def order(n: int) -> str:
    try:
        if n == 0:
            raise ValueError("v")
        if n == 1:
            raise Oops(5)
        if n == 2:
            raise json.JSONDecodeError("m", "d", 0)
        if n == 3:
            return "ret"
    except Oops as e:
        return f"o{e.code}"
    except Exception as e:
        return type(e).__name__
    except ValueError:
        return "never"
    else:
        return "else"
    finally:
        log.append("f" + str(n))
    return "end"


def withs(n: int) -> str:
    with Keep("a") as a, Keep("eat") as b:
        if n == 0:
            raise ValueError("x")
        log.append(a + b)
    if n > 5:
        return "big"
    else:
        with Plain():
            log.append("in")
    for i in range(3):
        with Plain() as p:
            if i == 1:
                continue
            if i == 2:
                break
            log.append(str(p is None))
    while n > 0:
        with Keep("eat"):
            n -= 1
            if n == 1:
                raise KeyError("z")
    return "done"


def elses(n: int) -> str:
    k: int | None = None
    if n == 0:
        r = "zero"
    elif (k := n * 2) > 4:
        r = f"k{k}"
    elif n == 1:
        r = "one"
    else:
        if n < 0:
            r = "neg"
        else:
            r = "two"
    while n < 3:
        n += 1
        if n == 2:
            break
    else:
        r += "e"
    assert n >= 0 and k is not None if n else True, "msg"
    assert n and r, f"bad {n}"
    return r


def asserts(a: int, b: str | None) -> str:
    try:
        assert a and b, "both"
        assert a > 1 and a < 5
        assert not (a == 3 or b == "q"), (a, b)
        return b
    except AssertionError as e:
        return str(e)


def test_handlers() -> None:
    print([list(guarded(i)) for i in range(4)], list(bare(1)))
    g = bare(3)
    print(next(g))
    print([order(i) for i in range(5)])
    print(withs(0), withs(3), withs(7))
    print(elses(1), elses(2), elses(5))
    print([asserts(a, b) for a in (0, 1, 2, 3, 6) for b in ("", None, "p", "q")])
    log.remove("bare") if "bare" in log else None
    print(log)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_handlers, test_handlers.__name__)
