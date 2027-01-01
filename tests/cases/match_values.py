# natpy-test: kind=case expect=run
# summary: `match` on values -- int/str/bytes/float literals, negative numbers, enums of every kind,
#   dotted constants, None/True/False, alternatives, captures, guards and a subject read once
# exercises: 03-semantics/pattern-matching.md §2, §3, 03-semantics/control-flow.md

from __future__ import annotations
from enum import Enum, IntEnum, StrEnum

from test_registry import ITestRegistry


class Color(Enum):
    RED = 1
    GREEN = 2
    BLUE = 3


class Level(IntEnum):
    LOW = 1
    HIGH = 10


class Mode(StrEnum):
    READ = "r"
    WRITE = "w"


class Verb(StrEnum):
    GET = "get"
    PUT = "put"
    POST = "post"
    HEAD = "head"
    PATCH = "patch"
    TRACE = "trace"
    DELETE = "delete"
    OPTIONS = "options"


class Limits:
    TOP: int = 100
    NAME: str = "limit"


def number(n: int) -> str:
    match n:
        case 0:
            return "zero"
        case 1 | 2 | 3:
            return "few"
        case -1:
            return "minus one"
        case Limits.TOP:
            return "top"
        case Level.HIGH:
            return "high"
        case big if big > 1000:
            return f"big {big}"
        case other:
            return f"other {other}"


def real(x: float) -> str:
    match x:
        case 0:
            return "zero"
        case 1.5 | -2.5:
            return "half"
        case _:
            return "?"


def word(s: str) -> str:
    match s:
        case "":
            return "empty"
        case "go" | "run":
            return "move"
        case Limits.NAME:
            return "limit"
        case Mode.READ:
            return "read"
        case _ if s.startswith("x"):
            return "x..."
        case _:
            return s


# Enough strings that they are looked up by length before the first case (pattern-matching.md §10).
def keyword(s: str | None) -> int:
    match s:
        case "if" | "or":
            return 1
        case None:
            return 2
        case "for" | "def" if len(s) == 3:
            return 3
        case "while" | "break" | "yield" as kept:
            return len(kept)
        case "":
            return 6
        case "ñandú":
            return 7
        case Limits.NAME:
            return 8
        case "for":
            return 9
        case _:
            return 0


def verb(v: Verb) -> int:
    match v:
        case Verb.GET | Verb.HEAD | Verb.OPTIONS | Verb.TRACE:
            return 0
        case Verb.PUT | Verb.POST | Verb.PATCH:
            return 1
        case Verb.DELETE:
            return 2


def verb_text(s: str) -> str:
    match s:
        case Verb.GET | Verb.HEAD | Verb.OPTIONS | Verb.TRACE | Verb.PUT | Verb.POST | Verb.PATCH as v:
            return "safe " + v
        case Verb.DELETE | "remove":
            return "deletes"
        case _:
            return ""


def raw(b: bytes) -> int:
    match b:
        case b"":
            return 0
        case b"ab":
            return 2
    return -1


def color(c: Color) -> str:
    match c:
        case Color.RED:
            return "red"
        case Color.GREEN as g:
            return g.name
        case Color.BLUE:
            return "blue"


def level(v: Level) -> str:
    match v:
        case Level.LOW:
            return "low"
        case Level.HIGH:
            return "high"


def mode(m: Mode) -> str:
    match m:
        case Mode.READ | Mode.WRITE:
            return "io"


def flag(b: bool) -> int:
    match b:
        case True:
            return 1
        case False:
            return 0


def maybe(n: int | None) -> int:
    match n:
        case None:
            return -1
        case 5:
            return n * 2
        case _:
            return n + 1


def maybe_flag(b: bool | None) -> str:
    match b:
        case None:
            return "none"
        case False:
            return "no"
        case True:
            return "yes"


def maybe_word(s: str | None) -> int:
    match s:
        case "abc":
            return len(s)
        case None:
            return -1
        case text:
            return len(text) * 10


def anything(o: object | None) -> str:
    match o:
        case None:
            return "none"
        case True:
            return "true"
        case False:
            return "false"
        case 1:
            return "one"
        case "a":
            return "letter"
        case Color.RED:
            return "red"
        case _:
            return "other"


_reads: list[int] = []


def read(n: int) -> int:
    _reads.append(n)
    return n


def test_numbers() -> None:
    assert [number(n) for n in [0, 1, 2, 3, -1, 100, 10, 1001, 7]] == [
        "zero", "few", "few", "few", "minus one", "top", "high", "big 1001", "other 7"]
    assert [real(x) for x in [0.0, 1.5, -2.5, 3.0]] == ["zero", "half", "half", "?"]


def test_texts() -> None:
    assert [word(s) for s in ["", "go", "run", "limit", "r", "xy", "z"]] == [
        "empty", "move", "move", "limit", "read", "x...", "z"]
    assert [raw(b""), raw(b"ab"), raw(b"c")] == [0, 2, -1]
    words = ["if", "or", None, "for", "def", "while", "yield", "", "ñandú", "limit", "nandu", "fo"]
    assert [keyword(w) for w in words] == [1, 1, 2, 3, 3, 5, 5, 6, 7, 8, 0, 0]
    assert [verb(v) for v in Verb] == [0, 1, 1, 0, 1, 0, 2, 0]
    assert [verb_text(s) for s in ["get", "delete", "remove", "x"]] == ["safe get", "deletes", "deletes", ""]


def test_enums() -> None:
    assert [color(c) for c in Color] == ["red", "GREEN", "blue"]
    assert level(Level.LOW) == "low" and level(Level.HIGH) == "high"
    assert mode(Mode.READ) == "io" and mode(Mode.WRITE) == "io"


def test_singletons() -> None:
    assert flag(True) == 1 and flag(False) == 0
    assert [maybe(None), maybe(5), maybe(6)] == [-1, 10, 7]
    assert [maybe_flag(None), maybe_flag(False), maybe_flag(True)] == ["none", "no", "yes"]
    assert [maybe_word("abc"), maybe_word(None), maybe_word("ab")] == [3, -1, 20]


def test_objects() -> None:
    assert anything(None) == "none"
    assert anything(True) == "true"
    assert anything(False) == "false"
    assert anything(1) == "one"
    assert anything("a") == "letter"
    assert anything(Color.RED) == "red"
    assert anything(2.5) == "other"


def test_subject_is_read_once() -> None:
    _reads.clear()
    match read(3):
        case 1:
            assert False
        case 2:
            assert False
        case x if x == 4:
            assert False
        case 3:
            pass
    assert _reads == [3]
    match read(4):
        case _:
            pass
    assert _reads == [3, 4]
    match (n := read(5)):
        case 5:
            assert n == 5
    match read(1), read(2):
        case 2, 2:
            assert False
        case 1, second:
            assert second == 2
    assert _reads == [3, 4, 5, 1, 2]


def test_no_case_matches() -> None:
    hits = 0
    for n in range(4):
        match n:
            case 1:
                hits += 1
            case 3:
                hits += 10
    assert hits == 11


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_numbers, test_numbers.__name__)
    registry.add_test_method(test_texts, test_texts.__name__)
    registry.add_test_method(test_enums, test_enums.__name__)
    registry.add_test_method(test_singletons, test_singletons.__name__)
    registry.add_test_method(test_objects, test_objects.__name__)
    registry.add_test_method(test_subject_is_read_once, test_subject_is_read_once.__name__)
    registry.add_test_method(test_no_case_matches, test_no_case_matches.__name__)
