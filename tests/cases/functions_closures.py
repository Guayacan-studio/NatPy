# natpy-test: kind=case expect=run
# summary: function defaults, by-value closures, lambdas, nested defs, mutable-default hoisting, and static/class methods;
#   what a closure or bound method over `self` keeps alive
# exercises: functions-and-calls.md, control-flow.md, control-flow.md §2, value-vs-reference.md, functions-and-calls.md §6, modules.md, classes-inheritance.md

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass
from typing import Callable, Iterable
from natpy import __emit_cpp__, value_type


# ---- functions_defaults ----

class MC:
    pass


class C:

    def fn(self, a: int, b: int=20, z: MC | None=None) -> int:
        return a + b


c: C = C()


def test_functions_defaults() -> None:
    assert c.fn(1) == 21
    assert c.fn(1, 2, None) == 3
    assert c.fn(b=10, a=2) == 12


# ---- closures ----

def closures__make_adder(x: int) -> Callable[[int], int]:
    return lambda y: x + y


closures__add5: Callable[[int], int] = closures__make_adder(5)


def test_closures() -> None:
    assert closures__add5(10) == 15


# ---- lambda_as_argument ----

def apply_twice(f: Callable[[int], int], x: int) -> int:
    return f(f(x))


def increment(n: int) -> int:
    return n + 1


def test_lambda_as_argument() -> None:
    assert apply_twice(lambda y: y + 3, 1) == 7
    assert apply_twice(lambda y: y * 2, 5) == 20
    assert apply_twice(increment, 10) == 12
    op: Callable[[int], int] = lambda y: y - 1
    assert apply_twice(op, 10) == 8


# ---- lambda_boxing ----

def lambda_boxing__make_adder(n: int) -> Callable[[int], int]:
    return lambda y: y + n


def consume(o: object) -> None:
    pass


lambda_boxing__add5: Callable[[int], int] = lambda_boxing__make_adder(5)


boxed: object = lambda_boxing__add5


items: list[object] = list()


def test_lambda_boxing() -> None:
    items.append(lambda_boxing__add5)
    consume(lambda_boxing__add5)
    assert lambda_boxing__add5(10) == 15


# ---- lambda_multi_capture ----

def make_scaler(scale: int, offset: int) -> Callable[[int], int]:
    bias: int = offset + 1
    return lambda x: x * scale + bias


f: Callable[[int], int] = make_scaler(2, 9)


def make_pair_adder(a: int, b: int, c: int) -> Callable[[int], int]:
    return lambda x: a + b + c + x


def test_lambda_multi_capture() -> None:
    assert f(0) == 10
    assert f(3) == 16
    g: Callable[[int], int] = make_pair_adder(1, 2, 3)
    assert g(4) == 10


# ---- nested_functions ----

def make_total(base: int) -> int:

    def add_base(y: int) -> int:
        return base + y

    def doubled(z: int) -> int:
        return z * 2
    return doubled(add_base(10))


def run_side_effect() -> int:
    count = 0

    def bump() -> None:
        pass
    bump()
    count = 7
    return count


def keyword_named_locals(new: int) -> int:
    # Python names that are C++ keywords: a nested def, its parameter, and a lambda parameter.
    def delete(default: int) -> int:
        return new + default

    template = lambda this: this * 2
    alias = delete
    return delete(1) + alias(2) + template(3)


def nested_defaults(n: int) -> list[int]:
    # Defaults are evaluated once, where the def runs; keyword-only parameters and keywords bind by name.
    k = n * 2

    def inner(a: int = 1, *, b: int = k) -> int:
        return a * 100 + b

    k = 0
    return [inner(n, b=10), inner(), inner(b=3), inner(a=4), inner(5, b=k)]


def nested_def_in_blocks(n: int) -> int:
    # A def inside a block is reachable after it; a rebound def is still called positionally.
    try:
        def f(a: int = 5) -> int:
            return a
    except ValueError:
        return 0
    while True:
        def g(a: int = n) -> int:
            return a + 1
        break

    def h(a: int, b: int) -> int:
        return a - b

    first = h(5, 1)
    h = lambda a, b: a * b
    return f() + g() + first + h(2, 3)


def run_callback(f: Callable[[], int | None]) -> bool:
    return f() is None


def say_nothing() -> None:
    pass


def seven() -> int:
    return 7


class Holder[T]:
    cb: Callable[[], T | None]

    def __init__(self, cb: Callable[[], T | None]) -> None:
        self.cb = cb


def maybe_call(f: Callable[[], int | None] | None = None) -> bool:
    if f is None:
        return False
    return f() is None


def count_items[T](xs: list[T]) -> int:
    return len(xs)


def call_or_default[T](f: Callable[[], T | None], d: T) -> T:
    r = f()
    if r is None:
        return d
    return r


def announce(x: int | str) -> None:
    pass


def returns_none_for_three(f: Callable[[int], int | None]) -> bool:
    return f(3) is None


def takes_object(x: object) -> int:
    return 1


def add_default(a: int, b: int = 1) -> int:
    return a + b


def apply_five(f: Callable[[int], int]) -> int:
    return f(5)


def nullable_nested_defaults() -> str:
    def inner(x: int | None = None, f: float | None = None) -> str:
        return str(x) + str(f)
    return inner() + inner(3)


def shadows_module_function() -> int:
    # A nested def shadows the module function of the same name, as in CPython.
    def seven(x: int = 5) -> int:
        return x
    return seven() + seven(7)


def double_it(a: int) -> int:
    return 2 * a


def negate_it(a: int) -> int:
    return -a


def picks_function(c: bool) -> int:
    h = double_it if c else negate_it
    return h(3)


def none_displays() -> list[str]:
    xs: list[str | None] = ["a"]
    d: dict[str, int | None] = {"a": 1}
    d.update({"b": None})
    zs: list[int | None] = [None] * 3
    ys = [None, None]
    ys.append(None)
    return [str(xs == [None]), str(xs + [None]), str(len(d)), str(zs), str(len(ys)), str(xs.count(None))]


def test_function_values() -> None:
    assert nullable_nested_defaults() == "NoneNone3None"
    assert shadows_module_function() == 12
    assert picks_function(True) == 6 and picks_function(False) == -3
    assert none_displays() == ["False", "['a', None]", "2", "[None, None, None]", "3", "0"]
    # A display of only None is a list of None values; a `T | None` result binds nothing from a `-> None` callable.
    assert count_items([None, None]) == 2
    assert call_or_default(say_nothing, 3) == 3
    # An overload set's `-> None` member, a contravariant parameter and trailing defaults all fit a Callable slot.
    assert returns_none_for_three(announce)
    g: Callable[[int], int] = takes_object
    assert g(2) == 1
    f1: Callable[[int], int] = add_default
    assert f1(1) == 2 and apply_five(add_default) == 6 and apply_five(takes_object) == 1


def test_nested_functions() -> None:
    assert make_total(1) == 22
    assert make_total(5) == 30
    assert run_side_effect() == 7
    assert keyword_named_locals(10) == 29
    assert nested_defaults(5) == [510, 110, 103, 410, 500]
    assert nested_def_in_blocks(4) == 20
    # A `-> None` callable into a `Callable[..., R | None]` slot returns None.
    assert run_callback(say_nothing)
    assert run_callback(lambda: print("called"))
    assert not run_callback(lambda: 4)
    stored: Callable[[], int | None] = say_nothing
    assert stored() is None
    # ...inside a generic slot, a display, a ternary and a nullable parameter alike.
    held = Holder[int](say_nothing)
    assert held.cb() is None
    fs: list[Callable[[], int | None]] = [say_nothing, seven]
    assert [f() for f in fs] == [None, 7]
    by_name: dict[str, Callable[[], int | None]] = {"quiet": say_nothing}
    quiet = by_name["quiet"]
    assert quiet() is None
    pick: Callable[[], int | None] = say_nothing if len(fs) == 2 else seven
    assert pick() is None
    assert maybe_call(say_nothing) and not maybe_call()


# ---- mutable_default_hoisting ----

def collect(x: int, items: list[int]=[]) -> list[int]:
    items.append(x)
    return items


def counter(step: int=1) -> int:
    return step


def test_mutable_default_hoisting() -> None:
    first = collect(1)
    assert len(first) == 1
    assert first[0] == 1
    second = collect(2)
    assert len(second) == 2
    assert second[0] == 1
    assert second[1] == 2
    assert len(first) == 2
    assert first[1] == 2
    own: list[int] = list()
    own.append(100)
    third = collect(3, own)
    assert len(third) == 2
    assert third[0] == 100
    assert third[1] == 3
    assert len(second) == 2
    assert counter() == 1
    assert counter() == 1
    assert counter(5) == 5
    assert counter() == 1


# ---- staticmethod_classmethod ----

class NetworkClient:
    timeout: int

    def __init__(self, timeout: int) -> None:
        self.timeout = timeout

    @staticmethod
    def ping() -> bool:
        return True

    @classmethod
    def create_default(cls) -> NetworkClient:
        return NetworkClient(30)


def test_staticmethod_classmethod() -> None:
    assert NetworkClient.ping()
    assert NetworkClient.create_default().timeout == 30


# ---- a closure or bound method that outlives the call that made it keeps `self` alive ----

_dead: list[int] = []


def _collect() -> None:
    # Several cycles: an object's fields can become unreachable one collection after their owner.
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    for (int i = 0; i < 4; ++i) sgcl::collector::force_collect(true);\n#endif")


class Owned:
    tag: int
    cb: Callable[[], int] | None

    def __init__(self, tag: int) -> None:
        self.tag = tag
        self.cb = None

    def __del__(self) -> None:
        _dead.append(self.tag)

    def read(self) -> int:
        return self.tag

    def as_lambda(self) -> Callable[[], int]:
        return lambda: self.tag

    def as_nested(self) -> Callable[[], int]:
        def inner() -> int:
            """`this` in a string is not the receiver: this->tag"""
            note = "this->tag"
            return self.tag + len(note) - 9
        return inner

    def as_inner_of_nested(self) -> Callable[[], int]:
        def outer() -> int:
            k: Callable[[], int] = lambda: self.read()
            return k()
        return outer

    def as_bound(self) -> Callable[[], int]:
        return self.read

    def as_self(self) -> Callable[[], Owned]:
        return lambda: self

    def into_table(self, table: dict[str, Callable[[], int]]) -> None:
        table["f"] = lambda: self.tag

    def lazy_map(self, xs: list[int]) -> Iterable[int]:
        return map(lambda x: x + self.tag, xs)

    def lazy_filter(self, xs: list[int]) -> Iterable[int]:
        return filter(lambda x: x > self.tag, xs)

    def distance(self, x: int) -> int:
        return abs(x - self.tag)

    def by_distance(self, xs: list[int]) -> list[int]:
        out = sorted(xs, key=lambda x: abs(x - self.tag))
        out.sort(key=self.distance)
        return out

    def later_by_distance(self) -> Callable[[list[int]], list[int]]:
        return lambda xs: sorted(xs, key=lambda x: abs(x - self.tag))

    def on_the_spot(self) -> int:
        add = lambda y: self.tag + y
        return add(1) + (lambda: self.tag)()

    def arm(self) -> None:
        self.cb = lambda: self.disarm()

    def disarm(self) -> int:
        self.cb = None
        return self.tag


def _alive(tag: int) -> bool:
    _collect()
    return tag not in _dead


def _check_kept(tag: int, f: Callable[[], int]) -> None:
    assert _alive(tag)
    assert f() == tag


def test_lambda_keeps_self() -> None:
    f = Owned(1).as_lambda()
    _check_kept(1, f)


def test_nested_def_keeps_self() -> None:
    f = Owned(2).as_nested()
    _check_kept(2, f)
    g = Owned(3).as_inner_of_nested()
    _check_kept(3, g)


def test_bound_method_of_self_keeps_it() -> None:
    f = Owned(4).as_bound()
    _check_kept(4, f)


def test_lambda_returning_self_keeps_it() -> None:
    f = Owned(5).as_self()
    assert _alive(5)
    assert f().tag == 5


def test_stored_closure_keeps_self() -> None:
    table: dict[str, Callable[[], int]] = {}
    Owned(6).into_table(table)
    f = table["f"]
    _check_kept(6, f)


def test_lazy_map_and_filter_keep_what_their_closure_reads() -> None:
    m = Owned(7).lazy_map([1, 2])
    assert _alive(7)
    assert list(m) == [8, 9]
    f = Owned(8).lazy_filter([1, 9])
    assert _alive(8)
    assert list(f) == [9]
    p = _map_over_param(Owned(9), [1, 2])
    assert _alive(9)
    assert list(p) == [10, 11]


def _map_over_param(b: Owned, xs: list[int]) -> Iterable[int]:
    return map(lambda x: x + b.tag, xs)


def test_closures_within_the_call_read_self() -> None:
    assert Owned(10).by_distance([1, 9, 12, 30]) == [9, 12, 1, 30]
    later = Owned(11).later_by_distance()
    assert _alive(11)
    assert later([1, 10, 13, 30]) == [10, 13, 1, 30]
    assert Owned(12).on_the_spot() == 25


def _drop_closure() -> None:
    f = Owned(13).as_lambda()
    assert f() == 13


def _break_cycle() -> None:
    o = Owned(14)
    o.arm()
    o.cb = None


def _break_cycle_from_inside() -> None:
    o = Owned(15)
    o.arm()
    if o.cb is not None:
        assert o.cb() == 15


def test_dropping_the_closure_frees_self() -> None:
    _drop_closure()
    assert not _alive(13)
    _break_cycle()
    assert not _alive(14)
    _break_cycle_from_inside()
    assert not _alive(15)


@value_type
@dataclass(frozen=True)
class Pair:
    x: int
    y: int

    def total(self) -> int:
        return self.x + self.y

    def as_lambda(self) -> Callable[[], int]:
        return lambda: self.x + self.y

    def as_nested(self) -> Callable[[], int]:
        def inner() -> int:
            return self.total()
        return inner

    def as_bound(self) -> Callable[[], int]:
        return self.total


def _churn(n: int) -> int:
    a = n * 7
    b = n * 9
    return a + b if n == 0 else _churn(n - 1) + a - b


def _pair_closures(i: int) -> list[Callable[[], int]]:
    p = Pair(i, 5)
    return [p.as_lambda(), p.as_nested(), p.as_bound(), p.total]


def test_value_type_closure_and_bound_method_hold_a_copy() -> None:
    fs = _pair_closures(37)
    _churn(50)
    for f in fs:
        assert f() == 42


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_functions_defaults, test_functions_defaults.__name__)
    registry.add_test_method(test_closures, test_closures.__name__)
    registry.add_test_method(test_lambda_as_argument, test_lambda_as_argument.__name__)
    registry.add_test_method(test_lambda_boxing, test_lambda_boxing.__name__)
    registry.add_test_method(test_lambda_multi_capture, test_lambda_multi_capture.__name__)
    registry.add_test_method(test_nested_functions, test_nested_functions.__name__)
    registry.add_test_method(test_function_values, test_function_values.__name__)
    registry.add_test_method(test_mutable_default_hoisting, test_mutable_default_hoisting.__name__)
    registry.add_test_method(test_staticmethod_classmethod, test_staticmethod_classmethod.__name__)
    registry.add_test_method(test_lambda_keeps_self, test_lambda_keeps_self.__name__)
    registry.add_test_method(test_nested_def_keeps_self, test_nested_def_keeps_self.__name__)
    registry.add_test_method(test_bound_method_of_self_keeps_it, test_bound_method_of_self_keeps_it.__name__)
    registry.add_test_method(test_lambda_returning_self_keeps_it, test_lambda_returning_self_keeps_it.__name__)
    registry.add_test_method(test_stored_closure_keeps_self, test_stored_closure_keeps_self.__name__)
    registry.add_test_method(test_lazy_map_and_filter_keep_what_their_closure_reads, test_lazy_map_and_filter_keep_what_their_closure_reads.__name__)
    registry.add_test_method(test_closures_within_the_call_read_self, test_closures_within_the_call_read_self.__name__)
    registry.add_test_method(test_dropping_the_closure_frees_self, test_dropping_the_closure_frees_self.__name__)
    registry.add_test_method(test_value_type_closure_and_bound_method_hold_a_copy, test_value_type_closure_and_bound_method_hold_a_copy.__name__)
