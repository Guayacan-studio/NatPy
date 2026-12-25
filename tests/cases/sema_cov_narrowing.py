# natpy-test: kind=case expect=run
# summary: What a test proves of a name reaches every read it guards: loops that rebind it, walruses, `type[T]` tests, exception classes, and tests decided at compile time
# exercises: 01-type-system/nullability.md, 01-type-system/runtime-type-info.md
from __future__ import annotations

from dataclasses import dataclass, is_dataclass
from enum import IntEnum, StrEnum

from test_registry import ITestRegistry


class C:
    x: int

    def __init__(self, x: int = 0) -> None:
        self.x = x


class D(C):
    pass


@dataclass
class Data:
    a: int


class Level(IntEnum):
    LOW = 1


class Mode(StrEnum):
    A = "a"


class Adds:
    def __add__(self, i: int) -> str:
        return "p" + str(i)


def is_a[T](x: T, t: type[T], o: object) -> int:
    if isinstance(o, t):
        return 1
    if isinstance(x, t):
        return 2
    return 3


def is_a_maybe(o: object, t: type[C] | None) -> bool:
    return t is not None and isinstance(o, t)


def test_class_values() -> None:
    assert is_a(C(), C, D()) == 1
    assert is_a(C(), C, "s") == 2
    assert is_a_maybe(D(), C)
    assert not is_a_maybe(3, C)
    assert not is_a_maybe(C(), None)


def first_argument(e: object) -> str:
    if isinstance(e, (KeyError, IndexError)):
        return str(e.args[0])
    if isinstance(e, (C, Data)):
        return "class"
    if isinstance(e, (int, float)) or isinstance(e, bool):
        return "number"
    return "none"


def test_unions_of_classes() -> None:
    assert first_argument(KeyError("k")) == "k"
    assert first_argument(IndexError("i")) == "i"
    assert first_argument(C()) == "class"
    assert first_argument(2.5) == "number"
    assert first_argument("s") == "none"


def of_enum(m: Mode, n: Level) -> str:
    text = ""
    if isinstance(m, str):
        text += m + "!"
    if isinstance(n, int):
        text += str(n + 1)
    return text


def test_erased_enums() -> None:
    assert of_enum(Mode.A, Level.LOW) == "a!2"


def number_in_an_object(o: object) -> str:
    if isinstance(o, (int, float)):
        o = 3
        o = o + 1
        o += 1.5
        o -= 1
        return str(o)
    if isinstance(o, str):
        o += "x"
        o = o + "y"
        return str(o)
    if isinstance(o, Adds):
        o += 1
        return str(o)
    return "?"


def test_reassigned_objects() -> None:
    assert number_in_an_object(1) == "4.5"
    assert number_in_an_object("a") == "axy"
    assert number_in_an_object(Adds()) == "p1"
    assert number_in_an_object([1]) == "?"


def loops(x: int | None, s: str | None, c: C | None) -> str:
    while x is not None and x < 3:
        x += 1
        for i in range(3):
            if i == 1:
                break
        else:
            break
    if x is None:
        x = 0
    if s is None:
        s = "a"
    if c is None:
        c = C()
    while len(s) < 3:
        s += "b"
        s = s + "c"
        c.x += 1
    for i in range(3):
        x = x + i
        double = lambda x: x * 2 if x else 0
    while x < 9:
        x = 9
        for z in [x]:
            c.x += z
    return str(x) + s + str(c.x)


def test_loops_keep_what_they_cannot_undo() -> None:
    assert loops(None, None, None) == "9abc10"
    assert loops(1, "abcd", C(5)) == "9abcd14"


def walruses(x: int | None, n: int) -> str:
    out = ""
    if (y := x) is not None:
        out += str(y + 1)
    if (z := n):
        out += str(z + 1)
    if None is not x:
        out += str(x * 2)
    if x is None:
        x = 1
    while x < 4:
        if (x := x + 1) > 3:
            out += "w"
    return out


def test_walruses() -> None:
    assert walruses(3, 2) == "436w"
    assert walruses(None, 0) == "w"


def decided(n: int, xs: list[int], c: C) -> list[str]:
    out: list[str] = []
    if callable(decided):
        out.append("callable")
    if issubclass(D, C):
        out.append("subclass")
    if is_dataclass(c):
        out.append("wrong")
    else:
        out.append("no dataclass")
    if isinstance(n, int) and isinstance(xs, list):
        out.append("both")
    if isinstance(n, str) or isinstance(xs, dict):
        out.append("wrong")
    if isinstance(n, str) and n > 3:
        out.append("wrong")
    if isinstance(n, int) or n > 3:
        out.append("always")
    if not isinstance(n, str):
        out.append("not str")
    if isinstance(n, str) or n > 3:
        out.append("big")
    if n > 3 or isinstance(n, int):
        out.append("int")
    if n > 3 and isinstance(n, str):
        out.append("wrong")
    for i in xs:
        if isinstance(i, int):
            break
        else:
            out.append("wrong")
    for i in xs:
        if isinstance(i, int):
            continue
        else:
            break
    return out


def leaves(n: int) -> int:
    if isinstance(n, int):
        raise ValueError("left")
    return n


def test_tests_decided_at_compile_time() -> None:
    assert decided(1, [2, 3], C()) == ["callable", "subclass", "no dataclass", "both", "always", "not str", "int"]
    assert decided(4, [], C())[-2:] == ["big", "int"]
    try:
        leaves(1)
        assert False
    except ValueError as e:
        assert str(e) == "left"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_class_values, test_class_values.__name__)
    registry.add_test_method(test_unions_of_classes, test_unions_of_classes.__name__)
    registry.add_test_method(test_erased_enums, test_erased_enums.__name__)
    registry.add_test_method(test_reassigned_objects, test_reassigned_objects.__name__)
    registry.add_test_method(test_loops_keep_what_they_cannot_undo, test_loops_keep_what_they_cannot_undo.__name__)
    registry.add_test_method(test_walruses, test_walruses.__name__)
    registry.add_test_method(test_tests_decided_at_compile_time, test_tests_decided_at_compile_time.__name__)
