# natpy-test: kind=case expect=run
# summary: noexcept inference never marks a function that can raise -- every function here raises through a different source and its caller catches it (a wrong noexcept would terminate the process)
# exercises: 04-compiler-internals/noexcept-inference.md, 01-type-system/classes-inheritance.md

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable, Iterator, final

from natpy import __noexcept__
from test_registry import ITestRegistry


# ---- noexcept_inference_sources ----

def nx_floor_div(a: int, b: int) -> int:
    return a // b


def nx_true_div(a: float, b: float) -> float:
    return a / b


def nx_mod(a: int, b: int) -> int:
    return a % b


def nx_index(xs: list[int], i: int) -> int:
    return xs[i]


def nx_key(d: dict[str, int], k: str) -> int:
    return d[k]


def nx_assert(x: int) -> int:
    assert x > 0, "not positive"
    return x


def nx_parse(s: str) -> int:
    return int(s)


def nx_next(it: Iterator[int]) -> int:
    return next(it)


def nx_raise(flag: bool) -> int:
    if flag:
        raise ValueError("flagged")
    return 1


def nx_reraise() -> int:
    try:
        return nx_raise(True)
    except ValueError:
        raise


def nx_chain(flag: bool) -> int:
    return nx_raise(flag) + 1


def nx_even(n: int) -> bool:
    if n == 0:
        return True
    if n < 0:
        raise ValueError("negative")
    return nx_odd(n - 1)


def nx_odd(n: int) -> bool:
    if n == 0:
        return False
    return nx_even(n - 1)


def nx_format(x: float) -> str:
    return f"{x:q}"


def nx_slice_step(xs: list[int], step: int) -> list[int]:
    return xs[::step]


def nx_unpack(xs: list[int]) -> int:
    a, b = xs
    return a + b


def nx_typed_handler_misses(d: dict[str, int]) -> int:
    try:
        return d["missing"]
    except IndexError:
        return -1


def nx_finally_rethrows(xs: list[int], log: list[str]) -> int:
    try:
        return xs[5]
    finally:
        log.append("finally")


def nx_bare_except_absorbs(xs: list[int]) -> int:
    try:
        return xs[5]
    except:
        return -1


def nx_absorbing_caller() -> int:
    return nx_bare_except_absorbs([1])


def nx_raises(f: Callable[[], object | None]) -> bool:
    try:
        f()
    except Exception:
        return True
    return False


def test_noexcept_inference_sources() -> None:
    assert nx_raises(lambda: nx_floor_div(1, 0))
    assert nx_raises(lambda: nx_true_div(1.0, 0.0))
    assert nx_raises(lambda: nx_mod(1, 0))
    assert nx_raises(lambda: nx_index([1], 3))
    assert nx_raises(lambda: nx_key({"a": 1}, "b"))
    assert nx_raises(lambda: nx_assert(-1))
    assert nx_raises(lambda: nx_parse("x"))
    empty: list[int] = []
    assert nx_raises(lambda: nx_next(iter(empty)))
    assert nx_raises(lambda: nx_reraise())
    assert nx_raises(lambda: nx_chain(True))
    assert nx_raises(lambda: nx_even(-4))
    assert nx_odd(3)
    assert nx_raises(lambda: nx_format(1.5))
    assert nx_raises(lambda: nx_slice_step([1, 2], 0))
    assert nx_raises(lambda: nx_unpack([1, 2, 3]))
    assert nx_raises(lambda: nx_typed_handler_misses({}))
    log: list[str] = []
    assert nx_raises(lambda: nx_finally_rethrows([1], log))
    assert log == ["finally"]
    assert nx_absorbing_caller() == -1


# ---- noexcept_inference_dispatch ----

class NxShape:
    def area(self) -> int:
        return 0

    def describe(self) -> int:
        return self.area() + 1


class NxBroken(NxShape):
    def area(self) -> int:
        raise RuntimeError("no area")


def nx_area_of(s: NxShape) -> int:
    return s.area()


@final
class NxCounter:
    count: int

    def __init__(self, start: int) -> None:
        if start < 0:
            raise ValueError("negative start")
        self.count = start

    @staticmethod
    def make(start: int) -> NxCounter:
        return NxCounter(start)

    @classmethod
    def checked(cls, n: int) -> int:
        if n > 10:
            raise OverflowError("too big")
        return n

    def call_virtual(self, s: NxShape) -> int:
        return s.area()

    @property
    def doubled(self) -> int:
        if self.count > 100:
            raise ValueError("too big to double")
        return self.count * 2

    @doubled.setter
    def doubled(self, value: int) -> None:
        if value % 2 != 0:
            raise ValueError("odd")
        self.count = value // 2

    @doubled.deleter
    def doubled(self) -> None:
        raise AttributeError("cannot delete")


def test_noexcept_inference_dispatch() -> None:
    assert nx_area_of(NxShape()) == 0
    assert nx_raises(lambda: nx_area_of(NxBroken()))
    assert nx_raises(lambda: NxBroken().describe())
    assert nx_raises(lambda: NxCounter(-1))
    assert nx_raises(lambda: NxCounter.make(-1))
    assert nx_raises(lambda: NxCounter.checked(11))
    c = NxCounter(3)
    assert nx_raises(lambda: c.call_virtual(NxBroken()))
    assert c.doubled == 6
    c.count = 101
    assert nx_raises(lambda: c.doubled)

    def set_odd() -> None:
        c.doubled = 3

    assert nx_raises(set_odd)

    def delete() -> None:
        del c.doubled

    assert nx_raises(delete)


# ---- noexcept_inference_getters ----

class NxWidget:
    _w: int

    def __init__(self, w: int) -> None:
        self._w = w

    @property
    def width(self) -> int:
        return self._w


class NxScaledWidget(NxWidget):
    @property
    def width(self) -> int:
        return self._w * 2


class NxLabel:
    @property
    @__noexcept__(False)
    def text(self) -> str:
        return "label"


class NxStrictLabel(NxLabel):
    @property
    def text(self) -> str:
        raise ValueError("no text")


def nx_width_of(w: NxWidget) -> int:
    return w.width


def nx_text_of(label: NxLabel) -> str:
    return label.text


def test_noexcept_inference_getters() -> None:
    assert nx_width_of(NxWidget(2)) == 2
    assert nx_width_of(NxScaledWidget(2)) == 4
    assert nx_text_of(NxLabel()) == "label"
    assert nx_raises(lambda: nx_text_of(NxStrictLabel()))


# ---- noexcept_inference_containers ----

class NxGrumpyKey:
    def __eq__(self, other: object) -> bool:
        raise RuntimeError("no equality")

    def __hash__(self) -> int:
        raise RuntimeError("no hash")


def nx_contains(xs: list[NxGrumpyKey], k: NxGrumpyKey) -> bool:
    return k in xs


def nx_index_of[T](xs: list[T], x: T) -> int:
    return xs.index(x)


def nx_hash_comp(keys: list[NxGrumpyKey]) -> dict[NxGrumpyKey, int]:
    return {k: 1 for k in keys}


def nx_generator(n: int) -> Iterator[int]:
    for i in range(n):
        if i == 2:
            raise ValueError("two")
        yield i


def nx_drain(n: int) -> int:
    total = 0
    for v in nx_generator(n):
        total += v
    return total


@dataclass
class NxDefaults:
    items: list[int] = field(default_factory=list)
    count: int = 0


def nx_make_defaults() -> int:
    return NxDefaults().count


def test_noexcept_inference_containers() -> None:
    k = NxGrumpyKey()
    other = NxGrumpyKey()
    assert nx_raises(lambda: nx_contains([other], k))
    assert nx_raises(lambda: nx_index_of([other], k))
    assert nx_raises(lambda: nx_hash_comp([k]))
    assert nx_drain(2) == 1
    assert nx_raises(lambda: nx_drain(5))
    assert nx_make_defaults() == 0

    def inner(x: int) -> int:
        if x < 0:
            raise ValueError("negative")
        return x

    assert nx_raises(lambda: inner(-1))


# ---- noexcept_inference_dispatch_regressions ----

@dataclass
class NxPoint:
    x: int


def nx_set_of(p: NxPoint) -> int:
    s = {p}
    return len(s)


class NxEqBase:
    pass


class NxEqSub(NxEqBase):
    def __eq__(self, other: object) -> bool:
        raise ValueError("no equality")


def nx_same(a: NxEqBase, b: NxEqBase) -> bool:
    return a == b


class NxBounded:
    _v: int

    def __init__(self) -> None:
        self._v = 0

    @property
    def v(self) -> int:
        return self._v

    @v.setter
    def v(self, x: int) -> None:
        if x > 3:
            raise ValueError("big")
        self._v = x


def nx_bump(b: NxBounded) -> int:
    b.v += 5
    return b.v


def nx_quiet() -> int:
    return 0


def nx_loud() -> int:
    raise ValueError("loud")


def nx_run(cb: Callable[[], int]) -> int:
    def h() -> int:
        return 0

    def k(h: Callable[[], int]) -> int:
        return h()

    return k(cb) + h()


def nx_total(*xs: int) -> int:
    return len(xs)


def nx_numbers() -> Iterator[int]:
    yield 1
    raise ValueError("done")


def nx_spread() -> int:
    return nx_total(*nx_numbers())


def test_noexcept_inference_dispatch_regressions() -> None:
    assert nx_raises(lambda: nx_set_of(NxPoint(1)))
    assert nx_raises(lambda: nx_same(NxEqSub(), NxEqBase()))
    assert nx_raises(lambda: nx_bump(NxBounded()))
    assert nx_run(nx_quiet) == 0
    assert nx_raises(lambda: nx_run(nx_loud))
    assert nx_raises(lambda: nx_spread())


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_noexcept_inference_sources, test_noexcept_inference_sources.__name__)
    registry.add_test_method(test_noexcept_inference_dispatch, test_noexcept_inference_dispatch.__name__)
    registry.add_test_method(test_noexcept_inference_getters, test_noexcept_inference_getters.__name__)
    registry.add_test_method(test_noexcept_inference_containers, test_noexcept_inference_containers.__name__)
    registry.add_test_method(test_noexcept_inference_dispatch_regressions,
                             test_noexcept_inference_dispatch_regressions.__name__)
