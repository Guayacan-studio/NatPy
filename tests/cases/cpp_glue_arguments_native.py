# natpy-test: kind=native-only expect=run
# summary: `__emit_cpp__` with arguments: each value under its own name (one named like a variable another argument reads
#   included), a buffer as the pointer to its first element with its owner alive, arguments evaluated in order, in every
#   place an expression may stand, and the `stores=False` / `nothrow=True` options. Native-only: CPython runs no glue.
# exercises: 04-compiler-internals/cpp-glue.md, 04-compiler-internals/store-effects.md §2

from __future__ import annotations

from array import array
from collections.abc import Iterator
from dataclasses import dataclass
from typing import final

from natpy import __cpp_include__, __emit_cpp__, __noexcept__, value_type

__cpp_include__("<cstring>")
__cpp_include__("<numeric>")

_log: list[str] = []


def counts_references() -> bool:
    exact = True
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    exact = false;\n#endif")
    return exact


def noted(name: str, value: int) -> int:
    _log.append(name)
    return value


@value_type
@final
@dataclass(frozen=True)
class Point:
    x: int
    y: int


class Hero:
    name: str
    hp: int

    def __init__(self, name: str, hp: int) -> None:
        self.name = name
        self.hp = hp

    def __del__(self) -> None:
        _log.append("del " + self.name)

    def power(self) -> int:
        return self.hp * 2


# ---- values ----

def test_values_and_names() -> None:
    a = 3
    b = 4
    assert __emit_cpp__[int]("a * 10 + b", a=a, b=b) == 34
    assert __emit_cpp__[int]("a * 10 + b", a=b, b=a) == 43
    assert __emit_cpp__[int]("a", a=a + 1) == 4
    assert __emit_cpp__[int]("static_cast<int64_t>(sizeof(n))", n=5) == 8
    assert __emit_cpp__[float]("x / 2", x=5.0) == 2.5
    assert __emit_cpp__[bool]("flag", flag=not (a == b))
    assert __emit_cpp__[int]("p.x - p.y", p=Point(9, 2)) == 7
    # A member and a string that spell a local's name read no local.
    assert __emit_cpp__[int]('p.x + static_cast<int64_t>(std::strlen("a b"))', p=Point(a, 0)) == 6

    out = array("q", [0, 0])
    __emit_cpp__("static_cast<int64_t*>(out)[0] = a; static_cast<int64_t*>(out)[1] = b;", out=out, a=b, b=a)
    assert out[0] == 4 and out[1] == 3
    __emit_cpp__("int64_t twice = v * 2; static_cast<int64_t*>(out)[0] = twice;", out=out, v=a + b)
    __emit_cpp__("int64_t twice = a * 2; static_cast<int64_t*>(out)[1] = twice;", out=out, a=a)
    assert out[0] == 14 and out[1] == 6
    assert a == 3 and b == 4


def early(n: int) -> int:
    __emit_cpp__("return limit + 1;", limit=n * 2)


def test_statement_returns() -> None:
    assert early(4) == 9


# ---- buffers ----

class Packet:
    data: bytes

    def __init__(self, data: bytes) -> None:
        self.data = data

    def size(self) -> int:
        return __emit_cpp__[int]("static_cast<int64_t>(std::strlen(reinterpret_cast<const char*>(data)))", data=self.data)

    def first(self) -> int:
        return __emit_cpp__[int]("data[0]", data=self.data, stores=False, nothrow=True)

    def tag(self) -> int:
        return __emit_cpp__[int]("packet->first() + extra", packet=self, extra=1)


def encoded(text: str) -> bytes:
    _log.append("encode " + text)
    return (text + "\0").encode()


def test_buffers() -> None:
    _log.clear()
    assert __emit_cpp__[int]("static_cast<int64_t>(std::strlen(reinterpret_cast<const char*>(s)))", s=encoded("hello")) == 5
    assert _log == ["encode hello"]
    packet = Packet(encoded("abc"))
    assert packet.size() == 3
    assert packet.first() == 97
    assert packet.tag() == 98

    raw = bytearray(4)
    __emit_cpp__("std::memcpy(raw, src, 3); raw[3] = 9;", raw=raw, src=b"\x01\x02\x03")
    assert list(raw) == [1, 2, 3, 9]
    numbers = [10, 20, 30]
    assert __emit_cpp__[int]("std::accumulate(numbers, numbers + n, int64_t{0})", numbers=numbers, n=len(numbers)) == 60
    __emit_cpp__("numbers[1] = 5;", numbers=numbers)
    assert numbers == [10, 5, 30]
    floats = array("f", [1.5, 2.5])
    assert __emit_cpp__[float]("static_cast<const float*>(f)[1]", f=floats) == 2.5


# ---- objects, their owners and what the C++ stores ----

class Party:
    hero: Hero

    def __init__(self) -> None:
        self.hero = Hero("ann", 5)

    def swap(self) -> int:
        self.hero = Hero("bob", 7)
        return 1

    def read_after_swap(self) -> int:
        # The C++ replaces the field while it still uses the object.
        return __emit_cpp__[int]("party->swap_npy7() * 100 + hero->power()", party=self, hero=self.hero)

    def read_after_swap_statement(self, out: list[int]) -> None:
        __emit_cpp__("party->swap_npy7(); out[0] = hero->power();", party=self, hero=self.hero, out=out)

    def quiet_power(self) -> int:
        hero = self.hero
        total = hero.hp
        __emit_cpp__("(void)n;", n=total, stores=False, nothrow=True)
        return total + hero.power()


def test_objects() -> None:
    _log.clear()
    party = Party()
    assert party.quiet_power() == 15
    assert party.read_after_swap() == 110
    assert _log == ["del ann"] or not counts_references()
    out = [0]
    party.read_after_swap_statement(out)
    assert out == [14]
    assert _log == ["del ann", "del bob"] or not counts_references()
    _log.clear()
    assert __emit_cpp__[int]("h->power()", h=Hero("tmp", 21)) == 42
    assert _log == ["del tmp"] or not counts_references()
    maybe: Hero | None = Hero("eve", 1) if len(out) == 1 else None
    assert __emit_cpp__[bool]("static_cast<bool>(maybe)", maybe=maybe)
    if maybe is not None:
        assert __emit_cpp__[int]("maybe->power()", maybe=maybe) == 2


# ---- order and places ----

def test_evaluation_order() -> None:
    _log.clear()
    assert __emit_cpp__[int]("c * 100 + b * 10 + a", c=noted("c", 1), a=noted("a", 2), b=noted("b", 3)) == 132
    assert _log == ["c", "a", "b"]
    _log.clear()
    __emit_cpp__("(void)y; (void)x;", y=noted("y", 1), x=noted("x", 2))
    assert _log == ["y", "x"]
    n = 1
    assert __emit_cpp__[int]("before * 10 + after", before=n, after=(n := n + 1)) == 12
    _log.clear()
    __emit_cpp__("", unused=noted("unused", 1))
    assert _log == ["unused"]


base: int = __emit_cpp__[int]("k + 1", k=41)


def first_of[T](items: list[T]) -> T:
    return __emit_cpp__[T]("items[0]", items=items)


def doubled(n: int) -> Iterator[int]:
    for i in range(n):
        yield __emit_cpp__[int]("v * 2", v=i)
        __emit_cpp__("(void)w;", w=i + 1)


def test_places() -> None:
    assert base == 42
    assert first_of([7, 8]) == 7
    assert first_of(["x", "y"]) == "x"
    assert list(doubled(3)) == [0, 2, 4]
    k = 10
    assert [__emit_cpp__[int]("i * k", i=i + 1, k=k) for i in range(3)] == [10, 20, 30]
    add = lambda v: __emit_cpp__[int]("a + b", a=v, b=k)
    assert add(5) == 15
    assert sum(__emit_cpp__[int]("v", v=i + k) for i in range(2)) == 21
    assert __emit_cpp__[int]("s", s=sum([x * x for x in range(4)])) == 14
    text = "yes" if __emit_cpp__[bool]("v > 5", v=k + 1) else "no"
    assert text == "yes"


@__noexcept__
def quiet(n: int) -> int:
    return __emit_cpp__[int]("n + one", n=n, one=1)


def may_raise(n: int) -> int:
    try:
        return __emit_cpp__[int]("v > 0 ? v : throw 7", v=n - 1)
    except Exception:
        return -1


def test_options() -> None:
    assert quiet(1) == 2
    assert may_raise(5) == 4
    assert may_raise(0) == -1


def __main__() -> int:
    test_values_and_names()
    test_statement_returns()
    test_buffers()
    test_objects()
    test_evaluation_order()
    test_places()
    test_options()
    print("ok")
    return 0
