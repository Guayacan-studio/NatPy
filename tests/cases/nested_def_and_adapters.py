# natpy-test: kind=case expect=run
# summary: a nested def that assigns its own parameters; a decorated function whose class parameters are borrowed;
#   `cls(...)` converting its arguments as the class's name does; None and `self` as a keyword-only argument; a
#   function's text and truth
# exercises: 03-semantics/control-flow.md §2a, 03-semantics/function-decorators.md, 03-semantics/functions-and-calls.md §3

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import wraps

from test_registry import ITestRegistry


class Job:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def trace[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return fn(*args, **kwargs)
    return wrapper


@trace
def size(job: Job) -> int:
    return len(job.name)


@trace
@trace
def many(job: Job | None, xs: list[int], *rest: Job, k: Job, **kw: Job) -> int:
    n = 0 if job is None else len(job.name)
    return n + sum(xs) + sum([len(r.name) for r in rest]) + len(k.name) + len(kw)


@trace
def repeated(job: Job, by: int = 2) -> Job:
    job = Job(job.name * by)
    return job


def test_decorated_class_parameters() -> None:
    j = Job("abc")
    assert size(j) == 3
    assert many(None, [1, 2], j, j, k=j, z=j) == 13
    assert many(j, [1], k=Job("")) == 4
    assert repeated(j).name == "abcabc"
    assert repeated(j, by=3).name == "abcabcabc"
    assert j.name == "abc"


class Svc:
    n: int

    def __init__(self) -> None:
        self.n = 1

    def make(self) -> Callable[[int, str, list[int], Job], str]:
        def go(x: int, s: str, xs: list[int], j: Job) -> str:
            x += self.n
            s = s + "!"
            xs = xs + [x]
            for j in [j, Job("z")]:
                s += j.name
            return s + str(xs)
        return go


def twice(f: Callable[[int], int]) -> Callable[[int], int]:
    def run(x: int) -> int:
        for _ in range(2):
            x = f(x)
        return x
    return run


def test_nested_def_assigns_parameters() -> None:
    assert twice(lambda n: n + 1)(5) == 7
    xs = [1]
    assert Svc().make()(1, "a", xs, Job("abc")) == "a!abcz[1, 2]"
    assert xs == [1]

    def countdown(a: int | None, b: int = 4) -> int:
        if a is None:
            a = 3
        t = a
        while (b := b - 1) > 0:
            t += b
        return t
    assert countdown(None) == 9
    assert countdown(1, b=2) == 2


def test_none_through_callable() -> None:
    f: Callable[[int | None, str | None], bool] = lambda a, b: a is None and b is None
    assert f(None, None)
    assert not f(1, "a")


@dataclass
class Row:
    name: str
    scores: tuple[int, ...] = ()
    weights: list[float] = field(default_factory=list)
    extra: object = "x"

    @classmethod
    def make(cls, name: str) -> Row:
        row = cls(name, (4, 5), [1, 2], 3)
        return row

    @classmethod
    def named(cls) -> Row:
        return cls(weights=[], name="k")


class Series:
    s: tuple[int, ...]
    f: list[float]
    z: int | None

    def __init__(self, s: tuple[int, ...], f: list[float], *rest: float, z: int | None = 0) -> None:
        self.s = s
        self.f = f
        self.f.extend(rest)
        self.z = z

    @classmethod
    def make(cls) -> Series:
        return cls((4, 5), [1, 2], 3, 4, z=None)


class Box[T]:
    items: list[T]

    def __init__(self, items: list[T]) -> None:
        self.items = items

    @classmethod
    def of(cls, x: T) -> Box[T]:
        return cls([x])

    @classmethod
    def empty(cls) -> Box[T]:
        box = cls([])
        return box


def test_cls_call_converts() -> None:
    row = Row.make("a")
    assert row.scores == (4, 5)
    assert row.weights == [1.0, 2.0]
    assert row.extra == Row("b", extra=3).extra
    assert Row.named().scores == ()
    s = Series.make()
    assert s.s == (4, 5)
    assert s.f == [1.0, 2.0, 3.0, 4.0]
    assert s.z is None
    assert Box[int].of(3).items == [3]
    assert Box[str].empty().items == []


def described(*, z: int | None = 3, s: str | None = "d", a: Owner | None = None) -> str:
    return f"{z} {s} {a is None}"


class Owner:
    def text(self) -> str:
        return described(z=None, s=None, a=self)

    def is_it(self, *, o: Owner) -> bool:
        return o is self

    def itself(self) -> bool:
        return self.is_it(o=self)


def test_keyword_only_none_and_self() -> None:
    a = Owner()
    assert a.text() == "None None False"
    assert described(z=None) == "None d True"
    assert described(s=None) == "3 None True"
    assert a.itself()
    assert not a.is_it(o=Owner())


def plain(x: int) -> int:
    return x


class Conf:
    @classmethod
    def make(cls) -> str:
        return "made"

    @staticmethod
    def helper(x: int) -> int:
        return x + 1

    def inst(self) -> int:
        return 1


def test_function_as_value() -> None:
    c = Conf()
    g: Callable[[int], int] = plain
    assert Conf.make and Conf.helper and plain and c.inst and g
    assert bool(plain)
    assert callable(plain)
    for text in [str(plain), repr(Conf.helper), str(g), f"{plain}", "{}".format(Conf.helper), "%s" % plain]:
        assert text.startswith("<function")
    assert str(c.inst).startswith("<bound method")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_decorated_class_parameters, test_decorated_class_parameters.__name__)
    registry.add_test_method(test_nested_def_assigns_parameters, test_nested_def_assigns_parameters.__name__)
    registry.add_test_method(test_none_through_callable, test_none_through_callable.__name__)
    registry.add_test_method(test_cls_call_converts, test_cls_call_converts.__name__)
    registry.add_test_method(test_keyword_only_none_and_self, test_keyword_only_none_and_self.__name__)
    registry.add_test_method(test_function_as_value, test_function_as_value.__name__)
