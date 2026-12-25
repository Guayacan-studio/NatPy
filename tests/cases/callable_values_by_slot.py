# natpy-test: kind=case expect=run
# summary: builtins, generic functions, lambdas without parameters and objects with a __call__ as Callable values, in
#   displays, ternaries, defaults, fields and class bodies
# exercises: 03-semantics/functions-and-calls.md
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass

from test_registry import ITestRegistry


def first[T](xs: list[T]) -> T:
    return xs[0]


BY_NAME: dict[str, Callable[[list[float]], float]] = {"max": max, "min": min, "sum": sum, "first": first}


def over_ints(xs: list[int], f: Callable[[list[int]], int] = max) -> int:
    return f(xs)


def shown(x: int, f: Callable[[int], int] = lambda y: y + 1, g: Callable[[int], str] = str) -> str:
    return g(f(x))


def show[N](xs: list[N], key: Callable[[N], str] = repr) -> list[str]:
    return [key(x) for x in xs]


class Table[N]:
    xs: list[N]

    def __init__(self, xs: list[N]) -> None:
        self.xs = xs

    def show(self, key: Callable[[N], str] = str) -> list[str]:
        return [key(x) for x in self.xs]


@dataclass
class Record:
    f: Callable[[list[int]], int] = max
    g: Callable[[list[int]], int] = len


class Holder:
    pick: Callable[[list[int]], int] = min
    by_name: dict[str, Callable[[list[float]], float]]
    test: Callable[[list[bool]], bool]

    def __init__(self) -> None:
        self.by_name = {"m": max, "s": sum}
        self.by_name["n"] = min
        self.test = all


def every(b: bool) -> Callable[[list[bool]], bool]:
    fn: Callable[[list[bool]], bool] = all if b else any
    return fn


def extreme(name: str) -> Callable[[list[int]], int]:
    return max if name == "max" else min


def apply_all(fs: list[Callable[[str], int]]) -> list[int]:
    return [f("ab") for f in fs]


def test_builtins_and_generic_functions() -> None:
    assert [BY_NAME[k]([2.0, 1.0, 3.0]) for k in ["max", "min", "sum", "first"]] == [3.0, 1.0, 6.0, 2.0]
    assert over_ints([4, 5]) == 5 and over_ints([4, 5], min) == 4 and over_ints([4, 5], len) == 2
    assert shown(1) == "2" and shown(1, abs, repr) == "1"
    assert show(["a"]) == ["'a'"] and show([1, 2], str) == ["1", "2"] and Table([1, 2]).show() == ["1", "2"]
    assert Record().f([1, 2]) == 2 and Record().g([1, 2, 3]) == 3 and Record(min).f([1, 2]) == 1
    h = Holder()
    assert h.pick([3, 4]) == 3 and h.by_name["m"]([1.0, 2.0]) == 2.0 and h.by_name["n"]([1.0, 2.0]) == 1.0
    assert h.test([True]) and not every(True)([True, False]) and every(False)([True, False])
    assert extreme("max")([1, 2]) == 2 and extreme("min")([1, 2]) == 1
    assert apply_all([len, lambda s: 7]) == [2, 7]
    pair: tuple[Callable[[int], str], int] = (str, 3)
    assert pair[0](pair[1]) == "3"


def test_lambdas_without_parameters() -> None:
    fs = [lambda: 1, lambda: 2]
    assert [f() for f in fs] == [1, 2]
    d = {"a": lambda: "x", "b": lambda: "y"}
    assert d["a"]() + d["b"]() == "xy"
    seen = 0
    for g in (lambda: 10, lambda: 20):
        seen += g()
    for g, r in ((lambda: 1, 5), (lambda: 2, 6)):
        seen += g() * r
    assert seen == 47


class Greeter:
    word: str

    def __init__(self, word: str) -> None:
        self.word = word

    def __call__(self) -> str:
        return self.word

    def twice(self) -> str:
        return run(self) + run(f=self)

    def kept(self) -> Callable[[], str]:
        return self


class SubGreeter(Greeter):
    def __call__(self) -> str:
        return "sub" + self.word


class Counter:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __call__(self, x: int) -> int:
        self.n += 1
        return x + self.n


class Op(ABC):
    @abstractmethod
    def __call__(self, x: int) -> int: ...


class Double(Op):
    def __call__(self, x: int) -> int:
        return 2 * x


class Pairing[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __call__(self, x: T) -> list[T]:
        return [x, self.v]


class Event:
    seen: list[int]

    def __init__(self) -> None:
        self.seen = []

    def __call__(self) -> None:
        self.seen.append(1)


def run(f: Callable[[], str]) -> str:
    return f()


def run_object(f: Callable[[], object]) -> object:
    return f()


def ap[T, U](f: Callable[[T], U], x: T) -> U:
    return f(x)


class Slot:
    cb: Callable[[int], int]
    opt: Callable[[int], int] | None

    def __init__(self, cb: Callable[[int], int]) -> None:
        self.cb = cb
        self.opt = None


def choose(b: bool, o: Op) -> Callable[[int], int]:
    if b:
        return Counter(5)
    return o


def test_objects_with_call() -> None:
    assert run(Greeter("a")) == "a" and run_object(Greeter("b")) == "b" and run(SubGreeter("c")) == "subc"
    assert Greeter("m").twice() == "mm" and Greeter("k").kept()() == "k"
    g: Greeter = SubGreeter("z")
    assert run(g) == "subz"
    a = Counter(1)
    assert ap(a, 3) == 5 and a.n == 2 and ap(Pairing("q"), "r") == ["r", "q"] and ap(Double(), 4) == 8
    s = Slot(a)
    s.opt = a
    assert s.cb(1) == 4 and a.n == 3
    if s.opt is not None:
        assert s.opt(1) == 5
    s.cb = Double()
    xs: list[Callable[[int], int]] = [a, Double(), lambda x: x, abs]
    assert [f(10) for f in xs] == [15, 20, 10, 10] and s.cb(4) == 8
    assert choose(True, Double())(1) == 7 and choose(False, Double())(1) == 2
    d: dict[str, Callable[[int], int]] = {"a": a}
    d["b"] = Double()
    assert d["a"](1) == 7 and d["b"](1) == 2
    f: Callable[[int], int] = Double() if len(xs) > 3 else a
    assert f(8) == 16 and list(map(Double(), [1, 2])) == [2, 4] and sorted([3, 1], key=Double()) == [1, 3]
    e = Event()
    t = threading.Thread(target=e)
    t.start()
    t.join()
    assert e.seen == [1]


class Animal:
    def name(self) -> str:
        return "a"


class Dog(Animal):
    def name(self) -> str:
        return "d"


def make_dog() -> Dog:
    return Dog()


def weigh(a: Animal) -> int:
    return 1


def optional_slots(f: Callable[[], Animal] | None = None, *, g: Callable[[Dog], int] | None = None) -> str:
    return (f().name() if f is not None else "-") + (str(g(Dog())) if g is not None else "-")


def test_wider_optional_slots() -> None:
    make: Callable[[], Dog] = make_dog
    maybe: Callable[[], Dog] | None = make_dog
    scale: Callable[[Animal], int] = weigh
    assert optional_slots(make, g=scale) == "d1" and optional_slots(make_dog, g=weigh) == "d1"
    assert optional_slots(maybe) == "d-" and optional_slots(None, g=scale) == "-1"
    assert optional_slots(lambda: Dog(), g=lambda d: 2) == "d2"
    held: Callable[[], Animal] | None = make
    held = make_dog
    held = maybe
    assert held is not None and held().name() == "d"
    makers: list[Callable[[], Animal] | None] = [make, make_dog, None, maybe]
    assert len(makers) == 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_builtins_and_generic_functions, test_builtins_and_generic_functions.__name__)
    registry.add_test_method(test_lambdas_without_parameters, test_lambdas_without_parameters.__name__)
    registry.add_test_method(test_objects_with_call, test_objects_with_call.__name__)
    registry.add_test_method(test_wider_optional_slots, test_wider_optional_slots.__name__)
