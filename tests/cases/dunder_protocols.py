# natpy-test: kind=case expect=run
# summary: dunder-method protocol dispatch -- __bool__, __del__ at scope exit,
#   generic __len__/__contains__/__delitem__ container fallback, numeric
#   conversions (__int__/__float__/__round__/__trunc__/__floor__/__ceil__),
#   __reversed__ (declared and __getitem__/__len__ fallback), and the `with`
#   statement's __enter__/__exit__ desugaring
# exercises: dunder-methods.md §1, §3, §3a, §7, §8, §9

from __future__ import annotations
from test_registry import ITestRegistry
import math
from abc import ABC
from abc import abstractmethod
from typing import Iterator
from typing import Mapping
from typing import Sequence
from typing import Collection
from natpy import __emit_cpp__
from natpy import value_type


# ---- bool_dunder ----

class Toggle:
    on: bool

    def __init__(self, on: bool) -> None:
        self.on = on

    def __bool__(self) -> bool:
        return self.on


def test_bool_dunder_explicit() -> None:
    t: Toggle = Toggle(True)
    f: Toggle = Toggle(False)
    assert bool(t)
    assert not bool(f)


def test_bool_dunder_if() -> None:
    t: Toggle = Toggle(True)
    f: Toggle = Toggle(False)
    if t:
        assert True
    else:
        assert False
    if f:
        assert False
    else:
        assert True


def test_bool_dunder_while() -> None:
    countdown: Toggle = Toggle(True)
    ticks: int = 0
    while countdown:
        ticks = ticks + 1
        if ticks >= 3:
            countdown = Toggle(False)
        else:
            countdown = Toggle(True)
    assert ticks == 3


# ---- bool_dunder_comprehension_filter ----

def test_bool_dunder_comprehension_filter() -> None:
    toggles: list[Toggle] = [Toggle(True), Toggle(False), Toggle(True), Toggle(False)]
    on_count: int = 0
    on_values: list[Toggle] = [x for x in toggles if x]
    for x in on_values:
        on_count = on_count + 1
    assert on_count == 2


# ---- bool_len_fallback ----
#
# CPython's order: `__bool__`, else `__len__() != 0`, else true. A class with only `__len__` is falsy when empty,
# through `if`, `not`, `bool()`, `while`, a ternary, a comprehension filter, `or`/`and` and a nullable (None is falsy
# too); `__bool__` wins over `__len__` when both are declared.

class Sized:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __len__(self) -> int:
        return self.n


class BoolBeatsLen:
    def __len__(self) -> int:
        return 5

    def __bool__(self) -> bool:
        return False


def test_bool_len_fallback() -> None:
    empty = Sized(0)
    full = Sized(3)
    assert not bool(empty)
    assert bool(full)
    if empty:
        assert False
    if not full:
        assert False
    assert (1 if full else 2) == 1
    assert (1 if empty else 2) == 2
    assert [s.n for s in [empty, full, Sized(1)] if s] == [3, 1]
    assert (empty or full) is full
    assert (full and empty) is empty
    count = 0
    left = Sized(2)
    while left:
        left.n -= 1
        count += 1
    assert count == 2
    maybe: Sized | None = None
    assert not maybe
    maybe = empty
    assert not maybe
    maybe = full
    assert maybe
    assert not bool(BoolBeatsLen())

# A `__len__` fallback reaches a truth test through every static type that can hold the class: an ABC with an abstract
# `__len__`, a subclass inheriting `__len__`, a value type, a type parameter, and the `Sequence`/`Collection`/`Mapping`
# interfaces holding an empty builtin container.

class SizedBase(ABC):
    @abstractmethod
    def __len__(self) -> int: ...


class SizedImpl(SizedBase):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __len__(self) -> int:
        return self.n


class SizedChild(Sized):
    pass


@value_type
class SizedValue:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __len__(self) -> int:
        return self.n


def truthy_of[T](x: T) -> bool:
    if x:
        return True
    return False


def test_bool_len_fallback_static_types() -> None:
    abc_empty: SizedBase = SizedImpl(0)
    abc_full: SizedBase = SizedImpl(1)
    assert not abc_empty
    assert abc_full
    assert not bool(abc_empty)
    assert (1 if abc_empty else 2) == 2
    child = SizedChild(0)
    assert not child
    assert SizedChild(2)
    assert not SizedValue(0)
    assert SizedValue(4)
    assert not truthy_of(Sized(0))
    assert truthy_of(Sized(3))
    assert not truthy_of(SizedValue(0))
    assert truthy_of(SizedValue(1))
    empty: list[int] = []
    seq: Sequence[int] = empty
    coll: Collection[int] = empty
    mapping: Mapping[str, int] = {}
    assert not seq
    assert not coll
    assert not mapping
    assert bool(seq) == bool(empty)
    filled: list[int] = [1]
    seq = filled
    assert seq
    if not seq:
        assert False


# ---- bool_default_true_no_dunder ----
#
# A plain class with neither __bool__ nor __len__: still defaults to true
# for any non-null reference (CPython's own `object.__bool__` default).

class Plain:
    value: int

    def __init__(self, v: int) -> None:
        self.value = v


def test_bool_default_true_no_dunder() -> None:
    p: Plain = Plain(0)
    assert bool(p)
    if p:
        assert True
    else:
        assert False


# ---- bool_primitive_unaffected ----
#
# Confirms bool()/if/while on primitives keep their exact existing behavior
# (zero-overhead direct path, no natpy_truthy dispatch).

def test_bool_primitive_unaffected() -> None:
    assert not bool(0)
    assert bool(1)
    assert bool(-5)
    assert not bool(0.0)
    assert bool(3.14)
    assert bool(True)
    assert not bool(False)
    n: int = 0
    if n:
        assert False
    else:
        assert True
    m: int = 7
    while m:
        m = m - 1
    assert m == 0


# ---- dunder_del_fires_at_scope_exit ----

# A module-level counter, incremented (never rebound) from inside __del__, so
# the observable side effect survives regardless of which memory-model
# backend `natpy` targets. This is a `list[int]`, not a plain `int`, on
# purpose: mutating an existing container via `.append(...)` needs no
# `global` statement, whereas rebinding a bare module-level `int` from inside
# a method does (and, at the time this fixture was written, `global` inside a
# method body does not actually route the assignment back to the module-level
# name -- a pre-existing, unrelated gap outside this fixture's scope, so this
# fixture is deliberately written to not depend on it).
_del_count: list[int] = []


class Resource:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __del__(self) -> None:
        _del_count.append(1)


def _force_collect() -> None:
    # memory-model.md §4: under the default SGCL backend, a destructor runs
    # on the collector's own background thread at a non-deterministic later
    # point -- never synchronously at scope exit the way `--no-gc`
    # guarantees. `sgcl::collector::force_collect(true)` (third_party/sgcl)
    # runs a collection cycle and blocks until it completes, which is enough
    # to make `Resource`'s destructor observable right after this call
    # returns under either backend. Guarded by `NATPY_RT_NO_GC` (the same
    # macro natpy_rt/object.h itself branches on) since `sgcl::collector`
    # only exists in the SGCL (default) backend build -- under `--no-gc` this
    # is simply a no-op, matching that backend's own already-synchronous
    # destructor timing.
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


def use_resource() -> None:
    r = Resource("scoped")
    assert r.name == "scoped"
    # `r` goes out of scope here -- this is the class's *only* reference, so
    # this is the point its destructor becomes eligible to run.


def test_dunder_del_fires_at_scope_exit() -> None:
    assert len(_del_count) == 0
    use_resource()
    _force_collect()
    assert len(_del_count) == 1


# ---- generic_container_protocol ----

class Bag:
    items: list[int]

    def __init__(self) -> None:
        self.items = []

    def add(self, value: int) -> None:
        self.items.append(value)

    def __len__(self) -> int:
        return len(self.items)

    def __contains__(self, value: int) -> bool:
        return value in self.items

    def __delitem__(self, value: int) -> None:
        new_items: list[int] = []
        for item in self.items:
            if not item == value:
                new_items.append(item)
        self.items = new_items


def _bag_of_three() -> Bag:
    bag: Bag = Bag()
    bag.add(1)
    bag.add(2)
    bag.add(3)
    return bag


def test_generic_len() -> None:
    assert len(Bag()) == 0
    assert len(_bag_of_three()) == 3


def test_generic_contains() -> None:
    bag: Bag = _bag_of_three()
    assert 2 in bag
    assert not (5 in bag)
    assert 5 not in bag
    assert not (2 not in bag)


def test_generic_delitem() -> None:
    bag: Bag = _bag_of_three()
    del bag[2]
    assert len(bag) == 2
    assert not (2 in bag)
    assert 1 in bag
    assert 3 in bag


# ---- numeric_conversions ----

class Quantity:
    value: float

    def __init__(self, value: float) -> None:
        self.value = value

    def __int__(self) -> int:
        return int(self.value)

    def __float__(self) -> float:
        return self.value

    def __round__(self) -> int:
        return round(self.value)

    def __trunc__(self) -> int:
        return int(self.value)

    def __floor__(self) -> int:
        return math.floor(self.value)

    def __ceil__(self) -> int:
        return math.ceil(self.value)


def test_numeric_conversions() -> None:
    q: Quantity = Quantity(3.7)
    assert int(q) == 3
    assert float(q) == 3.7
    assert round(q) == 4
    assert math.trunc(q) == 3
    assert math.floor(q) == 3
    assert math.ceil(q) == 4

    n: Quantity = Quantity(-2.5)
    assert int(n) == -2
    assert float(n) == -2.5
    assert round(n) == -2
    assert math.trunc(n) == -2
    assert math.floor(n) == -3
    assert math.ceil(n) == -2

    # Primitive-to-primitive casts (dunder-methods.md §3) are unaffected by
    # the class-dispatch machinery above.
    assert int(3.9) == 3
    assert float(2) == 2.0
    assert math.floor(3.9) == 3
    assert math.ceil(3.1) == 4


# ---- dunder_reversed_custom ----

class dunder_reversed_custom__Box:
    items: list[int]

    def __init__(self, items: list[int]) -> None:
        self.items = items

    def __reversed__(self) -> Iterator[int]:
        return dunder_reversed_custom__BoxReverseIterator(self.items)


class dunder_reversed_custom__BoxReverseIterator(Iterator[int]):
    _items: list[int]
    _index: int

    def __init__(self, items: list[int]) -> None:
        self._items = items
        self._index = len(items)

    def __iter__(self) -> Iterator[int]:
        return self

    def __next__(self) -> bool:
        if self._index <= 0:
            return False
        self._index -= 1
        return True

    def __value__(self) -> int:
        return self._items[self._index]


def test_dunder_reversed_custom() -> None:
    box: dunder_reversed_custom__Box = dunder_reversed_custom__Box([10, 20, 30, 40])
    it: Iterator[int] = reversed(box)
    collected: list[int] = []
    while it.__next__():
        collected.append(it.__value__())
    assert len(collected) == 4
    assert collected[0] == 40
    assert collected[1] == 30
    assert collected[2] == 20
    assert collected[3] == 10


# ---- dunder_reversed_fallback ----

class dunder_reversed_fallback__Basket:
    values: list[str]

    def __init__(self, values: list[str]) -> None:
        self.values = values

    def __len__(self) -> int:
        return len(self.values)

    def __getitem__(self, index: int) -> str:
        return self.values[index]


def test_dunder_reversed_fallback() -> None:
    # `backwards` is deliberately consumed only via `for` (never indexed or
    # len()'d directly): real CPython's own reversed() returns a lazy
    # `reversed` iterator for a __getitem__/__len__-only object (which
    # supports iteration but not subscripting), while NatPy's fallback
    # (no __reversed__ declared here) eagerly materializes a `list[str]` --
    # both shapes support `for v in backwards:` identically, keeping this
    # `kind=case` fixture valid under CPython's oracle_run as well as NatPy.
    basket: dunder_reversed_fallback__Basket = dunder_reversed_fallback__Basket(['a', 'b', 'c'])
    backwards: list[str] = reversed(basket)
    collected: list[str] = []
    for v in backwards:
        collected.append(v)
    assert len(collected) == 3
    assert collected[0] == 'c'
    assert collected[1] == 'b'
    assert collected[2] == 'a'


# ---- with_propagates_on_false ----

class LoggingCM:
    log: list[str]
    suppress: bool

    def __init__(self, log: list[str], suppress: bool) -> None:
        self.log = log
        self.suppress = suppress

    def __enter__(self) -> str:
        self.log.append('enter')
        return 'entered'

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> bool:
        if exc_type is None and exc_value is None:
            self.log.append('exit:clean')
        else:
            self.log.append('exit:exc')
        return self.suppress


def test_with_propagates_on_false() -> None:
    log: list[str] = list()
    cm: LoggingCM = LoggingCM(log, False)
    raised: bool = False
    try:
        with cm as name:
            assert name == 'entered'
            raise ValueError('boom')
    except ValueError:
        raised = True
    assert raised
    assert len(log) == 2
    assert log[0] == 'enter'
    assert log[1] == 'exit:exc'


# ---- with_suppresses_on_true ----

def test_with_suppresses_on_true() -> None:
    log: list[str] = list()
    cm: LoggingCM = LoggingCM(log, True)
    raised: bool = False
    try:
        with cm as name:
            assert name == 'entered'
            raise ValueError('boom')
    except ValueError:
        raised = True
    assert not raised
    assert len(log) == 2
    assert log[0] == 'enter'
    assert log[1] == 'exit:exc'


# ---- with_clean_path ----

def test_with_clean_path() -> None:
    log: list[str] = list()
    cm: LoggingCM = LoggingCM(log, False)
    with cm as name:
        assert name == 'entered'
        log.append('body')
    assert len(log) == 3
    assert log[0] == 'enter'
    assert log[1] == 'body'
    assert log[2] == 'exit:clean'


# ---- with_no_as_clause ----

def test_with_no_as_clause() -> None:
    log: list[str] = list()
    cm: LoggingCM = LoggingCM(log, False)
    with cm:
        log.append('body')
    assert len(log) == 3
    assert log[0] == 'enter'
    assert log[1] == 'body'
    assert log[2] == 'exit:clean'


# ---- with_multiple_context_managers ----

class OrderedCM:
    log: list[str]
    tag: str

    def __init__(self, log: list[str], tag: str) -> None:
        self.log = log
        self.tag = tag

    def __enter__(self) -> str:
        self.log.append('enter:' + self.tag)
        return self.tag

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> bool:
        self.log.append('exit:' + self.tag)
        return False


def test_with_multiple_context_managers() -> None:
    log: list[str] = list()
    a: OrderedCM = OrderedCM(log, 'a')
    b: OrderedCM = OrderedCM(log, 'b')
    with a as x, b as y:
        assert x == 'a'
        assert y == 'b'
        log.append('body')
    assert len(log) == 5
    assert log[0] == 'enter:a'
    assert log[1] == 'enter:b'
    assert log[2] == 'body'
    assert log[3] == 'exit:b'
    assert log[4] == 'exit:a'


def test_dunder_protocols_extra() -> None:
    print('dunder protocols ok')


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bool_dunder_explicit, test_bool_dunder_explicit.__name__)
    registry.add_test_method(test_bool_dunder_if, test_bool_dunder_if.__name__)
    registry.add_test_method(test_bool_dunder_while, test_bool_dunder_while.__name__)
    registry.add_test_method(test_bool_dunder_comprehension_filter, test_bool_dunder_comprehension_filter.__name__)
    registry.add_test_method(test_bool_len_fallback, test_bool_len_fallback.__name__)
    registry.add_test_method(test_bool_len_fallback_static_types, test_bool_len_fallback_static_types.__name__)
    registry.add_test_method(test_bool_default_true_no_dunder, test_bool_default_true_no_dunder.__name__)
    registry.add_test_method(test_bool_primitive_unaffected, test_bool_primitive_unaffected.__name__)
    registry.add_test_method(test_dunder_del_fires_at_scope_exit, test_dunder_del_fires_at_scope_exit.__name__)
    registry.add_test_method(test_generic_len, test_generic_len.__name__)
    registry.add_test_method(test_generic_contains, test_generic_contains.__name__)
    registry.add_test_method(test_generic_delitem, test_generic_delitem.__name__)
    registry.add_test_method(test_numeric_conversions, test_numeric_conversions.__name__)
    registry.add_test_method(test_dunder_reversed_custom, test_dunder_reversed_custom.__name__)
    registry.add_test_method(test_dunder_reversed_fallback, test_dunder_reversed_fallback.__name__)
    registry.add_test_method(test_with_propagates_on_false, test_with_propagates_on_false.__name__)
    registry.add_test_method(test_with_suppresses_on_true, test_with_suppresses_on_true.__name__)
    registry.add_test_method(test_with_clean_path, test_with_clean_path.__name__)
    registry.add_test_method(test_with_no_as_clause, test_with_no_as_clause.__name__)
    registry.add_test_method(test_with_multiple_context_managers, test_with_multiple_context_managers.__name__)
    registry.add_test_method(test_dunder_protocols_extra, test_dunder_protocols_extra.__name__)
