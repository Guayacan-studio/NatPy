# natpy-test: kind=case expect=run
# summary: what `match` means to the code around it -- captures are function locals, one name may have a type per case,
#   exhaustive matches return on every path, narrowing of fields, unions and overloads, generators, nested functions,
#   loops, `try`, constructors, `assert_never`, and objects released while a pattern reads them
# exercises: 03-semantics/pattern-matching.md §7-§10, 03-semantics/control-flow.md §5, 01-type-system/unions.md

from __future__ import annotations
import typing
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import Enum
from typing import assert_never

from test_registry import ITestRegistry


class Op(Enum):
    ADD = 1
    MUL = 2
    NEG = 3


class Expr:
    pass


@dataclass
class Num(Expr):
    value: int


@dataclass
class Var(Expr):
    value: str


@dataclass
class Bin(Expr):
    op: Op
    left: Expr
    right: Expr


def evaluate(e: Expr, env: dict[str, int]) -> int:
    match e:
        case Num(value):
            return value
        case Var(value):
            return env[value]
        case Bin(Op.ADD, left, right):
            return evaluate(left, env) + evaluate(right, env)
        case Bin(Op.MUL, Num(0), _) | Bin(Op.MUL, _, Num(0)):
            return 0
        case Bin(Op.MUL, left, right):
            return evaluate(left, env) * evaluate(right, env)
        case _:
            raise ValueError("bad")


def simplify(e: Expr) -> Expr:
    match e:
        case Bin(Op.ADD, Num(0), x) | Bin(Op.ADD, x, Num(0)):
            return simplify(x)
        case Bin(op, left, right):
            return Bin(op, simplify(left), simplify(right))
        case _:
            return e


def arity(op: Op) -> int:
    match op:
        case Op.ADD | Op.MUL:
            n = 2
        case Op.NEG:
            n = 1
        case _:
            assert_never(op)
    return n


def through_module(b: bool) -> str:
    match b:
        case True:
            return "t"
        case False:
            return "f"
        case _:
            typing.assert_never(b)


def after(n: int) -> int:
    match n:
        case 1 as x:
            pass
        case x:
            x += 1
    return x


@dataclass
class Node:
    value: int
    next: Node | None = None


def total(node: Node | None) -> int:
    result = 0
    while True:
        match node:
            case Node(value, following):
                result += value
                node = following
            case None:
                return result


def unlink(node: Node | None) -> list[int]:
    out: list[int] = []
    while node is not None:
        match node:
            case Node(v, next=node):
                out.append(v)
    return out


class Holder:
    shape: Expr | None
    kind: str

    def __init__(self, shape: Expr | None) -> None:
        match shape:
            case None:
                self.kind = "empty"
            case Num() | Var():
                self.kind = "leaf"
            case _:
                self.kind = "tree"
        self.shape = shape

    def describe(self) -> str:
        match self.shape:
            case None:
                return "none"
            case Num() if self.shape.value > 5:
                return f"big {self.shape.value}"
            case Num(v):
                return f"num {v}"
            case Var():
                return "var " + self.shape.value
            case _:
                return "?"

    def replace(self) -> int:
        match self.shape:
            case Num(v) as n:
                self.shape = None
                return v + n.value
            case _:
                return 0


def kind(x: int | str | list[int]) -> str:
    match x:
        case int(n):
            return f"int {n}"
        case "a":
            return "letter"
        case str():
            return "str"
        case [first, *_]:
            return f"list {first}"
        case _:
            return "empty"


@typing.overload
def twice(x: int) -> int: ...
@typing.overload
def twice(x: str) -> str: ...
def twice(x: int | str) -> int | str:
    match x:
        case int():
            return x * 2
        case str():
            return x + x


def numbers(items: list[Expr]) -> Iterator[int]:
    for item in items:
        match item:
            case Num(0):
                continue
            case Num(v) if v < 0:
                return
            case Num(v):
                yield v
                yield v + item.value
            case Bin(left=Num(v)):
                yield v
            case _:
                break
    yield -1


def nested(base: int) -> Callable[[Expr], int]:
    def apply(e: Expr) -> int:
        match e:
            case Num(v):
                return v + base
            case _:
                return base
    return apply


def guarded(xs: list[int]) -> str:
    log: list[str] = []

    def note(s: str) -> bool:
        log.append(s)
        return False

    match xs:
        case [a, b] if note(f"{a}{b}"):
            pass
        case [a, *_] if note(f"{a}"):
            pass
        case [_, b] if (c := b * 2) > 5 and note(f"{c}"):
            pass
        case _:
            log.append("end")
    return " ".join(log)


def in_try(e: Expr) -> str:
    try:
        match e:
            case Num(v):
                return str(10 // v)
            case Var(name):
                raise KeyError(name)
    except ZeroDivisionError:
        return "zero"
    except KeyError as k:
        match k:
            case KeyError():
                return "key"
    finally:
        match e:
            case Num():
                pass
    return "done"


def inner_match(a: Expr, b: Expr) -> int:
    match a:
        case Num(x):
            match b:
                case Num(y):
                    return x + y
                case Var(y):
                    return x + len(y)
                case _:
                    return x
        case Var(x):
            match a:
                case Var(value="q"):
                    return 0
            return len(x)
        case _:
            return -1



class Noisy:
    name: str
    inner: Noisy | None

    def __init__(self, name: str, inner: Noisy | None = None) -> None:
        self.name = name
        self.inner = inner

    @property
    def deep(self) -> Noisy | None:
        kept = self.inner
        self.inner = None
        return kept


def take(n: Noisy) -> str:
    match n:
        case Noisy(deep=Noisy(name=name, inner=Noisy(name=last))):
            return name + last
        case _:
            return "none"


def shadowed(xs: list[int], len: int, isinstance: int) -> int:
    match xs:
        case [a, *rest]:
            return a + len + isinstance + rest[0]
        case _:
            return len


def match(case: int) -> int:
    match case:
        case 1:
            return 10
        case type:
            return type


def test_expressions() -> None:
    e = Bin(Op.ADD, Num(2), Bin(Op.MUL, Var("x"), Num(5)))
    assert evaluate(e, {"x": 3}) == 17
    assert evaluate(Bin(Op.MUL, Num(0), Var("none")), {}) == 0
    assert evaluate(Bin(Op.MUL, Var("none"), Num(0)), {}) == 0
    s = simplify(Bin(Op.MUL, Bin(Op.ADD, Num(0), Var("y")), Bin(Op.ADD, Num(3), Num(0))))
    assert s == Bin(Op.MUL, Var("y"), Num(3))
    try:
        evaluate(Bin(Op.NEG, Num(1), Num(1)), {})
        assert False
    except ValueError:
        pass


def test_exhaustive() -> None:
    assert [arity(o) for o in Op] == [2, 2, 1]
    assert through_module(True) + through_module(False) == "tf"
    assert after(1) == 1 and after(5) == 6


def test_rebinding_the_subject() -> None:
    chain = Node(1, Node(2, Node(3)))
    assert total(chain) == 6
    assert unlink(chain) == [1, 2, 3]
    assert total(None) == 0


def test_fields() -> None:
    assert [Holder(None).kind, Holder(Num(1)).kind, Holder(Bin(Op.ADD, Num(1), Num(1))).kind] == ["empty", "leaf", "tree"]
    assert Holder(None).describe() == "none"
    assert Holder(Num(9)).describe() == "big 9"
    assert Holder(Num(2)).describe() == "num 2"
    assert Holder(Var("v")).describe() == "var v"
    h = Holder(Num(4))
    assert h.replace() == 8
    assert h.shape is None


def test_unions_and_overloads() -> None:
    assert [kind(3), kind("a"), kind("b"), kind([7, 8]), kind([])] == ["int 3", "letter", "str", "list 7", "empty"]
    assert twice(4) == 8 and twice("ab") == "abab"


def test_generators_and_closures() -> None:
    items: list[Expr] = [Num(0), Num(2), Bin(Op.ADD, Num(7), Num(1)), Num(-1), Num(9)]
    assert list(numbers(items)) == [2, 4, 7]
    assert list(numbers([Num(1), Var("a"), Num(2)])) == [1, 2, -1]
    f = nested(10)
    assert f(Num(5)) == 15 and f(Var("a")) == 10


def test_guards_run_in_order() -> None:
    assert guarded([1, 2]) == "12 1 end"
    assert guarded([1, 3]) == "13 1 6 end"
    assert guarded([4, 5, 6]) == "4 end"
    assert guarded([]) == "end"


def test_nested_statements() -> None:
    assert [in_try(Num(5)), in_try(Num(0)), in_try(Var("a")), in_try(Expr())] == ["2", "zero", "key", "done"]
    assert inner_match(Num(1), Num(2)) == 3
    assert inner_match(Num(1), Var("abc")) == 4
    assert inner_match(Num(1), Expr()) == 1
    assert inner_match(Var("q"), Expr()) == 0
    assert inner_match(Var("ab"), Expr()) == 2


def test_values_outlive_their_owner() -> None:
    assert take(Noisy("a", Noisy("b", Noisy("c")))) == "bc"
    assert take(Noisy("a")) == "none"


def test_names() -> None:
    assert shadowed([1, 2], 10, 100) == 113
    assert shadowed([], 10, 100) == 10
    assert match(1) == 10 and match(7) == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_expressions, test_expressions.__name__)
    registry.add_test_method(test_exhaustive, test_exhaustive.__name__)
    registry.add_test_method(test_rebinding_the_subject, test_rebinding_the_subject.__name__)
    registry.add_test_method(test_fields, test_fields.__name__)
    registry.add_test_method(test_unions_and_overloads, test_unions_and_overloads.__name__)
    registry.add_test_method(test_generators_and_closures, test_generators_and_closures.__name__)
    registry.add_test_method(test_guards_run_in_order, test_guards_run_in_order.__name__)
    registry.add_test_method(test_nested_statements, test_nested_statements.__name__)
    registry.add_test_method(test_values_outlive_their_owner, test_values_outlive_their_owner.__name__)
    registry.add_test_method(test_names, test_names.__name__)
