# natpy-test: kind=case expect=run
# summary: operands run left to right whatever they are: signed and bool literals, empty and repeated displays, folds over
#   comprehensions, comprehensions of many clauses, calls of a callable object, receivers that are themselves calls,
#   sums, fields of a type parameter's type, of a bytes and of an exception; and where the locals of nested functions
#   and lambdas are declared
# exercises: 03-semantics/operators-dunders.md, 03-semantics/control-flow.md §5
from __future__ import annotations

from collections.abc import Callable
from typing import cast

from test_registry import ITestRegistry

log: list[str] = []


def seen(n: int) -> int:
    log.append(str(n))
    return n


def show(*parts: object) -> str:
    out = " ".join([str(p) for p in parts]) + " | " + " ".join(log)
    log.clear()
    return out


class Acc:
    total: int
    data: bytes
    error: ValueError
    tags: set[int]

    def __init__(self, total: int) -> None:
        self.total = total
        self.data = b"abcabc"
        self.error = ValueError("bad")
        self.tags = {1, 2}

    def add(self, a: int, b: int) -> int:
        log.append(f"add{self.total}")
        self.total = self.total * 10 + a - b
        return self.total

    def plus(self, a: int, b: int) -> Acc:
        log.append(f"plus{self.total}")
        return Acc(self.total + a * 10 + b)

    def items(self) -> list[int]:
        log.append("items")
        return [self.total, 7]

    def all_of(self, xs: list[int], b: int) -> int:
        log.append(f"all{len(xs)}")
        return self.total + sum(xs) + b

    def __call__(self, a: int, b: int) -> int:
        log.append("call")
        return a * 2 + b

    def __add__(self, other: Acc) -> Acc:
        log.append("sum")
        return Acc(self.total + other.total)

    def __matmul__(self, other: Acc) -> int:
        log.append("matmul")
        return self.total * other.total


def make(n: int) -> Acc:
    log.append(f"make{n}")
    return Acc(n)


class Box[T: Acc]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def run(self, a: int) -> int:
        return self.v.add(seen(a), seen(a + 1)) + (self.v + self.v).add(seen(a), seen(a + 1))


def three(a: object, b: object, c: object) -> str:
    return f"{a} {b} {c}"


def generic_fold[T](xs: list[T], n: int) -> str:
    return three(max([str(x) for x in xs]), seen(n), len([x for x in xs]))


def literals(a: int, x: float, flag: bool) -> list[str]:
    out: list[str] = []
    out.append(show(three(+3, seen(a), -2.5)))
    out.append(show(three(-True, seen(a), ())))
    out.append(show(three(seen(a) % True, seen(a) % 4, x / 0.5)))
    out.append(show(three(seen(a) // 3, flag ** 2, seen(a) ** 2)))
    out.append(show(three(seen(a), [0] * True, [seen(2)] * a)))
    more = [seen(1), 2]
    empty: list[int] = [] * a
    out.append(show(three(len([*more] * a), seen(a), len(empty))))
    out.append(show(three(seen(a), 1 if flag else seen(4), x * 2)))
    return out


def folds(xs: list[int], accs: list[Acc], maybe: list[int | None], words: list[str]) -> list[str]:
    out: list[str] = []
    out.append(show(three(sum([x for x in xs]), seen(1), max([w for w in words]))))
    out.append(show(three(any([a for a in accs]), seen(1), any([m for m in maybe]))))
    out.append(show(three(any([[x] for x in xs]), seen(1), sum([x for x in xs], 5))))
    out.append(show(three(max([x for x in xs], key=lambda v: -v), seen(1), all([seen(x) > 0 for x in xs]))))
    out.append(show(generic_fold(xs, 3)))
    out.append(show(three(seen(9), [k for a in accs for k in a.items()], seen(8))))
    out.append(show(three(seen(9), len({x: seen(x) for x in xs}), len({seen(x) for x in xs}))))
    one = [1]
    many = [
        x
        for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one
        for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one
        for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one
        for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one for _ in one
        for x in xs
    ]
    out.append(show(three(many, seen(1), 0)))
    return out


def receivers(acc: Acc, o: object, xs: list[int]) -> list[str]:
    out: list[str] = []
    out.append(show(acc(seen(1), seen(2))))
    out.append(show(make(3)(seen(1), seen(2))))
    out.append(show(make(3).add(seen(1), seen(2))))
    out.append(show(make(3).plus(seen(1), seen(2)).add(seen(4), b=seen(5))))
    out.append(show((acc + make(4)).add(seen(1), seen(2))))
    out.append(show(make(3).all_of([seen(x) for x in xs], seen(2))))
    out.append(show(make(3).all_of([x for x in xs if x in {y for y in xs}], len({x: x for x in xs}))))
    out.append(show(make(2) @ make(3)))
    out.append(show(three(cast(int, o), seen(1), o)))
    out.append(show(Box(acc).run(1)))
    out.append(show(acc.data.count(bytes([seen(97)]), seen(0), seen(4))))
    out.append(show(len(acc.tags.union({seen(5)}, {seen(6)}))))
    out.append(show(three(acc.error, seen(1), acc.add(seen(3), seen(4)))))
    return out


counter: int = 0


def nested(a: int) -> str:
    global counter
    unused: int

    def keywords(x: int, *, y: int, z: int = 4) -> int:
        return x + y + z

    def shadowing() -> int:
        w = a * 2
        return w

    for i in range(2):
        counter += i
    spread = lambda x: x * 10 + a
    w = shadowing()
    last = 0
    got = 0
    for i in range(3):
        if i > 0:
            w += i
        last = i
    again = last
    del last
    last = again + 1
    n = 0
    while n < 3:
        part = n * 2
        try:
            if part > 2:
                raise ValueError(str(part))
            n += 1
        except ValueError as e:
            n += len(str(e)) + part
        got = part
    return f"{keywords(1, y=2)} {spread(3)} {w} {last} {n} {got} {counter}"


def test_operands() -> None:
    assert literals(5, 2.5, True) == [
        '3 5 -2.5 | 5',
        '-1 5 () | 5',
        '0 1 5.0 | 5 5',
        '1 1 25 | 5 5',
        '5 [0] [2, 2, 2, 2, 2] | 5 2',
        '10 5 0 | 1 5',
        '5 1 5.0 | 5',
    ]
    assert folds([3, 1, 2], [Acc(1), Acc(2)], [None, 0], ["b", "c"]) == [
        '6 1 c | 1',
        'True 1 False | 1',
        'True 1 11 | 1',
        '1 1 True | 1 3 1 2',
        '3 3 3 | 3',
        '9 [1, 7, 2, 7] 8 | 9 items items 8',
        '9 3 3 | 9 3 1 2 3 1 2',
        '[3, 1, 2] 1 0 | 1',
    ]
    assert receivers(Acc(1), 8, [1, 2]) == [
        '4 | 1 2 call',
        '4 | make3 1 2 call',
        '29 | make3 1 2 add3',
        '149 | make3 1 2 plus3 4 5 add15',
        '49 | make4 sum 1 2 add5',
        '8 | make3 1 2 2 all2',
        '8 | make3 all2',
        '6 | make2 make3 matmul',
        '8 1 8 | 1',
        '188 | 1 2 add1 sum 1 2 add18',
        '2 | 97 0 4',
        '4 | 5 6',
        'bad 1 89 | 1 3 4 add9',
    ]


def test_locals() -> None:
    assert nested(3) == '7 33 9 3 7 4 1'


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_operands, test_operands.__name__)
    registry.add_test_method(test_locals, test_locals.__name__)
