# natpy-test: kind=case expect=run
# summary: class patterns -- keywords and positions, `__match_args__` written and derived, bases, @value_type and generic
#   classes, properties, builtin classes that take the object itself, exceptions, protocols, nested patterns
# exercises: 03-semantics/pattern-matching.md §6, 01-type-system/classes-inheritance.md §5

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from natpy import value_type
from test_registry import ITestRegistry


class Shape:
    pass


@dataclass
class Circle(Shape):
    r: float


@dataclass
class Rect(Shape):
    w: float
    h: float
    label: str | None = None


@dataclass
class Square(Rect):
    pass


@dataclass
class Group(Shape):
    first: Shape
    second: Shape
    rest: list[Shape] = field(default_factory=list)


def area(s: Shape) -> float:
    match s:
        case Circle(r=0.0):
            return 0.0
        case Circle(r):
            return 3.0 * r * r
        case Square(w):
            return w * w
        case Rect(w, h, label=None):
            return w * h
        case Rect(w=w, h=h, label=str(text)):
            return w * h + len(text)
        case Group(Circle(a), Circle(b)):
            return a + b
        case Group(Circle(r) as c, Rect(w=w) as q, [Shape() as one]):
            return r + c.r + w + q.h + area(one)
        case Group(first, second):
            return area(first) + area(second)
        case _:
            return -1.0


class Point:
    __match_args__ = ("x", "y")

    x: int
    y: int
    tag: str

    def __init__(self, x: int, y: int, tag: str = "") -> None:
        self.x = x
        self.y = y
        self.tag = tag


class Point3(Point):
    z: int

    def __init__(self, x: int, y: int, z: int) -> None:
        super().__init__(x, y)
        self.z = z


@dataclass(match_args=False)
class Hidden:
    x: int


@dataclass
class Partial:
    __match_args__: tuple[str] = ("b",)
    a: int = 1
    b: int = 2
    c: int = field(default=3, init=False)


def where(p: Point | None) -> str:
    match p:
        case None:
            return "nowhere"
        case Point3(0, 0, z=0):
            return "origin3"
        case Point3(x, y, z=z):
            return f"{x},{y},{z}"
        case Point(0, 0):
            return "origin"
        case Point(0, y) | Point(y, 0):
            return f"axis {y}"
        case Point(tag="" | "none"):
            return "untagged"
        case Point(x=1 | 2 as x, tag=tag):
            return f"{x} {tag}"
        case Point():
            return "far"


@value_type
@dataclass(frozen=True)
class Vec:
    x: int
    y: int


@value_type
@dataclass(frozen=True)
class Seg:
    a: Vec
    b: Vec


def vec(v: Vec) -> str:
    match v:
        case Vec(0, 0):
            return "zero"
        case Vec(x=0, y=y):
            return f"y{y}"
        case Vec(x, y):
            return f"{x}:{y}"


def seg(s: Seg | None) -> int:
    match s:
        case None:
            return -1
        case Seg(Vec(0, 0), Vec(x, y) as end):
            return x + y + end.x
        case Seg(a=a, b=Vec(y=y)):
            return a.x * y


@dataclass
class Box[T]:
    item: T


@dataclass
class Pair[T](Box[T]):
    other: T


def unbox(b: Box[int]) -> int:
    match b:
        case Pair(a, other=i):
            return a + i + b.other
        case Box(i):
            return i


def first_of[T](b: Box[T] | None, fallback: T) -> T:
    match b:
        case Box(item):
            return item
        case None:
            return fallback


class Temperature:
    __match_args__ = ("celsius",)

    _c: float
    reads: int

    def __init__(self, c: float) -> None:
        self._c = c
        self.reads = 0

    @property
    def celsius(self) -> float:
        self.reads += 1
        return self._c


def heat(t: Temperature) -> str:
    match t:
        case Temperature(0.0):
            return "ice"
        case Temperature(c) if c > 30.0:
            return "hot"
        case Temperature(celsius=c):
            return f"{c}"


def builtin(o: object) -> str:
    match o:
        case bool(b):
            return f"bool {b}"
        case int(n):
            return f"int {n + 1}"
        case float(x):
            return f"float {x}"
        case str(s) if s:
            return "str " + s.upper()
        case str():
            return "empty"
        case bytes(b):
            return f"bytes {len(b)}"
        case Circle(r) | Rect(w=r):
            return f"shape {r}"
        case _:
            return "?"


def either(o: object | None) -> str:
    match o:
        case int() | float() as n:
            return "number"
        case Circle() | Rect():
            return "shape"
        case str() | None:
            return "text"
    return "?"


@runtime_checkable
class PatternNamed(Protocol):
    def pattern_name(self) -> str: ...


class Dog:
    def pattern_name(self) -> str:
        return "dog"


def called(o: object) -> str:
    match o:
        case PatternNamed() as n:
            return n.pattern_name()
        case _:
            return ""


class AppError(Exception):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__(f"code {code}")
        self.code = code


def failure(e: Exception) -> str:
    match e:
        case AppError(code=404):
            return "missing"
        case AppError(code=code):
            return f"app {code}"
        case ValueError() | KeyError():
            return "value"
        case _:
            return "other"


def test_shapes() -> None:
    assert area(Circle(0.0)) == 0.0
    assert area(Circle(2.0)) == 12.0
    assert area(Square(3.0, 9.0)) == 9.0
    assert area(Rect(2.0, 3.0)) == 6.0
    assert area(Rect(2.0, 3.0, "abc")) == 9.0
    assert area(Group(Circle(1.0), Circle(2.0))) == 3.0
    assert area(Group(Circle(1.0), Rect(2.0, 5.0), [Circle(1.0)])) == 12.0
    assert area(Group(Circle(1.0), Rect(2.0, 5.0))) == 13.0
    assert area(Shape()) == -1.0


def test_match_args() -> None:
    assert where(None) == "nowhere"
    assert where(Point3(0, 0, 0)) == "origin3"
    assert where(Point3(1, 2, 3)) == "1,2,3"
    assert where(Point(0, 0)) == "origin"
    assert where(Point(0, 5)) == "axis 5"
    assert where(Point(6, 0)) == "axis 6"
    assert where(Point(7, 7)) == "untagged"
    assert where(Point(2, 7, "t")) == "2 t"
    assert where(Point(3, 7, "t")) == "far"
    match Hidden(4):
        case Hidden(x=x):
            assert x == 4
    match Partial():
        case Partial(b):
            assert b == 2


def test_value_types() -> None:
    assert [vec(Vec(0, 0)), vec(Vec(0, 3)), vec(Vec(1, 2))] == ["zero", "y3", "1:2"]
    assert seg(None) == -1
    assert seg(Seg(Vec(0, 0), Vec(2, 3))) == 7
    assert seg(Seg(Vec(2, 0), Vec(2, 3))) == 6


def test_generics() -> None:
    assert unbox(Box(4)) == 4
    assert unbox(Pair(1, 2)) == 5
    assert first_of(Box("a"), "b") == "a"
    assert first_of(None, "b") == "b"
    assert first_of(Box(1), 2) == 1


def test_properties() -> None:
    assert heat(Temperature(0.0)) == "ice"
    assert heat(Temperature(31.0)) == "hot"
    assert heat(Temperature(5.0)) == "5.0"


def test_builtin_classes() -> None:
    assert builtin(True) == "bool True"
    assert builtin(41) == "int 42"
    assert builtin(1.5) == "float 1.5"
    assert builtin("ab") == "str AB"
    assert builtin("") == "empty"
    assert builtin(b"abc") == "bytes 3"
    assert builtin(Circle(2.0)) == "shape 2.0"
    assert builtin(Rect(3.0, 1.0)) == "shape 3.0"
    assert builtin([1]) == "?"
    assert either(1) == "number" and either(1.5) == "number"
    assert either(Circle(1.0)) == "shape" and either("x") == "text"


def test_protocols_and_exceptions() -> None:
    assert called(Dog()) == "dog" and called(Circle(1.0)) == ""
    assert failure(AppError(404)) == "missing"
    assert failure(AppError(7)) == "app 7"
    assert failure(ValueError("x")) == "value"
    assert failure(TypeError("x")) == "other"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_shapes, test_shapes.__name__)
    registry.add_test_method(test_match_args, test_match_args.__name__)
    registry.add_test_method(test_value_types, test_value_types.__name__)
    registry.add_test_method(test_generics, test_generics.__name__)
    registry.add_test_method(test_properties, test_properties.__name__)
    registry.add_test_method(test_builtin_classes, test_builtin_classes.__name__)
    registry.add_test_method(test_protocols_and_exceptions, test_protocols_and_exceptions.__name__)
