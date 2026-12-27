# natpy-test: kind=case expect=run
# summary: generic classes with properties from several bases, a generic method abstract twice, private methods, wider
#   generators, final overloads; a Protocol bound whose dunders take another type, on numbers, value types and classes;
#   an abstract collection bound given tuples, ranges and collections of a subclass;
#   Protocols with overloaded and generic members;
#   a Protocol with a generic method that no class derives from
# exercises: 01-type-system/generics.md §2, §3
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Container, Iterable, Iterator, Mapping, Reversible, Sequence, Set
from dataclasses import dataclass
from typing import final, overload, Protocol

from natpy import value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class P1[T]:
    @property
    def p(self) -> int:
        return 1


class P2[T]:
    @property
    def q(self) -> int:
        return 2


class N1:
    @property
    def r(self) -> int:
        return 3


class N2:
    @property
    def s(self) -> int:
        return 4


class G1[T](P1[T], P2[T]):
    pass


class G2[T](N1, N2):
    pass


class G3[T](G2[T], P1[T], ValueError):
    @property
    def p(self) -> int:
        return 9


class G5[T](G3[T], P2[T]):
    pass


class GE[T](ValueError):
    @property
    def ge(self) -> int:
        return 8


class GF[T](GE[T], P2[T]):
    pass


class G4[T](G2[T], N1):
    pass


class D[K, V](ABC):
    @abstractmethod
    def conv[U](self, k: K, u: U) -> U: ...
    def __helper(self) -> int:
        return 5

    def use(self) -> int:
        return self.__helper()

    def g(self) -> Iterable[V]:
        return []

    def g2(self, k: K) -> Iterable[K]:
        return [k]


class E[K, V](D[K, V]):
    @abstractmethod
    def conv[U](self, k: K, u: U) -> U: ...
    def g2(self, k: K, n: int = 2) -> Iterator[K]:
        for _ in range(n):
            yield k


class E2[K, V](E[K, V]):
    @abstractmethod
    def conv[U](self, k: K, u: U) -> U: ...
    def g2(self, k: K, n: int = 2) -> Iterator[K]:
        for _ in range(n + 1):
            yield k


class F2(E2[int, int]):
    def conv[U](self, k: int, u: U) -> U:
        return u


class F[K, V](E[K, V]):
    def conv[U](self, k: K, u: U) -> U:
        return u


class H[T](ABC):
    @abstractmethod
    def get(self) -> T: ...
    @final
    def ov(self, k: int | str) -> str:
        return "ov" + str(k)


class HI1:
    pass


class HI2(HI1):
    pass


class HI(H[HI2]):
    def get(self) -> HI2:
        return HI2()


def u(h: H[HI1]) -> str:
    return type(h.get()).__name__ + h.ov(1) + h.ov("z")


class HK[T](ABC):
    def h(self, *, q: list[T] = []) -> int:
        return len(q)


class HK2[T](HK[T]):
    def h(self, q: list[T] = [], z: int = 1) -> int:
        q.append(q[0]) if len(q) > 0 else None
        return len(q) + z


def over(d: D[int, int]) -> list[int]:
    return list(d.g2(6))


def hk(h: HK[int]) -> int:
    return h.h() + h.h(q=[1, 2])


def test_t3() -> None:
    assert show(
        G1[int]().p,
        G1[int]().q,
        G2[int]().r,
        G2[int]().s,
        G3[int]("x").p,
        G3[int]("x").s,
        G4[int]().r,
        G5[int]("y").q,
        G5[int]("y").p,
        GF[int]("z").ge,
        GF[int]("z").q,
    ) == ("1 2 3 4 9 4 3 2 9 8 2")
    f = F[int, str]()
    d: D[int, str] = f
    assert show(
        d.conv(1, "z"),
        d.use(),
        list(d.g()),
        list(d.g2(4)),
        list(f.g2(4, 3)),
        over(F2()),
        list(F2().g2(1, 1)),
        u(HI()),
        hk(HK2[int]()),
        hk(HK[int]()),
    ) == ("z 5 [] [4, 4] [4, 4, 4] [6, 6, 6] [1, 1] HI2ov1ovz 5 2")


class AnM:
    k: int

    def __init__(self, k: int) -> None:
        self.k = k


class DgM(AnM):
    pass


@value_type
@dataclass(frozen=True)
class PM:
    x: int


class OpsM(Protocol):
    @abstractmethod
    def __add__(self, o: int) -> object: ...
    @abstractmethod
    def __sub__(self, o: AnM) -> int: ...
    @abstractmethod
    def __mul__(self, o: PM) -> int: ...
    @abstractmethod
    def __and__(self, o: str) -> str: ...
    @abstractmethod
    def __or__(self, o: float) -> float: ...
    @abstractmethod
    def __xor__(self, o: list[int]) -> int: ...
    @abstractmethod
    def __truediv__(self, o: int) -> float: ...
    @abstractmethod
    def __floordiv__(self, o: AnM) -> int: ...
    @abstractmethod
    def __mod__(self, o: PM) -> int: ...
    @abstractmethod
    def __pow__(self, o: int) -> int: ...
    @abstractmethod
    def __matmul__(self, o: int) -> int: ...
    @abstractmethod
    def __lshift__(self, o: int) -> int: ...
    @abstractmethod
    def __rshift__(self, o: str) -> int: ...
    @abstractmethod
    def __lt__(self, o: int) -> bool: ...
    @abstractmethod
    def __le__(self, o: AnM) -> bool: ...
    @abstractmethod
    def __gt__(self, o: int) -> bool: ...
    @abstractmethod
    def __ge__(self, o: PM) -> bool: ...
    @abstractmethod
    def __neg__(self) -> int: ...
    @abstractmethod
    def __invert__(self) -> int: ...
    @abstractmethod
    def __len__(self) -> int: ...
    @abstractmethod
    def __getitem__(self, i: int) -> int: ...


class CM:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __add__(self, o: int) -> int:
        return self.v + o

    def __sub__(self, o: AnM) -> int:
        return self.v - o.k

    def __mul__(self, o: PM) -> int:
        return self.v * o.x

    def __and__(self, o: str) -> str:
        return o + str(self.v)

    def __or__(self, o: float) -> float:
        return self.v + o

    def __xor__(self, o: list[int]) -> int:
        return self.v + len(o)

    def __truediv__(self, o: int) -> float:
        return self.v / o

    def __floordiv__(self, o: AnM) -> int:
        return self.v // o.k

    def __mod__(self, o: PM) -> int:
        return self.v % o.x

    def __pow__(self, o: int) -> int:
        return self.v**o

    def __matmul__(self, o: int) -> int:
        return self.v + 100 * o

    def __lshift__(self, o: int) -> int:
        return self.v << o

    def __rshift__(self, o: str) -> int:
        return self.v + len(o)

    def __lt__(self, o: int) -> bool:
        return self.v < o

    def __le__(self, o: AnM) -> bool:
        return self.v <= o.k

    def __gt__(self, o: int) -> bool:
        return self.v > o

    def __ge__(self, o: PM) -> bool:
        return self.v >= o.x

    def __neg__(self) -> int:
        return -self.v

    def __invert__(self) -> int:
        return ~self.v

    def __len__(self) -> int:
        return self.v

    def __getitem__(self, i: int) -> int:
        return self.v + i


@value_type
class VM:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __add__(self, o: int) -> int:
        return self.v + o

    def __mod__(self, o: int) -> int:
        return self.v % o

    def __lt__(self, o: int) -> bool:
        return self.v < o

    def __truediv__(self, o: int) -> float:
        return self.v / o

    def __floordiv__(self, o: int) -> int:
        return self.v // o

    def __pow__(self, o: int) -> int:
        return self.v**o


def every_m[T: OpsM](a: T) -> str:
    out = [str(a + 1), str(a - DgM(3)), str(a * PM(4)), a & "z", str(a | 1.5), str(a ^ [1, 2])]
    out += [str(a / 2), str(a // AnM(2)), str(a % PM(5)), str(a**2), str(a @ 3), str(a << 2), str(a >> "abc")]
    out += [str(a < 5), str(a <= DgM(17)), str(a > 5), str(a >= PM(3)), str(-a), str(~a), str(len(a)), str(a[2])]
    return " ".join(out)


class NumM[U](Protocol):
    @abstractmethod
    def __add__(self, o: U) -> object: ...
    @abstractmethod
    def __mod__(self, o: U) -> object: ...
    @abstractmethod
    def __lt__(self, o: U) -> bool: ...
    @abstractmethod
    def __truediv__(self, o: U) -> object: ...
    @abstractmethod
    def __floordiv__(self, o: U) -> object: ...
    @abstractmethod
    def __pow__(self, o: U) -> object: ...


def num_m[T: NumM[int]](a: T, b: int) -> str:
    return f"{a + b} {a % b} {a < b} {a / b} {a // b} {a ** b}"


def test_bounds_d2() -> None:
    assert show(every_m(CM(17))) == ("18 14 68 z17 18.5 19 8.5 8 2 289 317 68 20 False True True True -17 -18 17 19")
    assert show(num_m(17, 5)) == ("22 2 False 3.4 3 1419857")
    assert show(num_m(17.5, 5)) == ("22.5 2.5 False 3.5 3.0 1641308.59375")
    assert show(num_m(VM(17), 5)) == ("22 2 False 3.4 3 1419857")


class V3N(Protocol):
    @abstractmethod
    def __getitem__(self, i: int) -> int: ...
    @abstractmethod
    def __contains__(self, i: int) -> bool: ...
    @abstractmethod
    def __gt__(self, o: float) -> bool: ...
    @abstractmethod
    def __rsub__(self, o: int) -> int: ...
    @abstractmethod
    def __rmod__(self, o: int) -> int: ...
    @abstractmethod
    def __invert__(self) -> int: ...
    @abstractmethod
    def __lshift__(self, o: int) -> int: ...
    @abstractmethod
    def __eq__(self, o: object) -> bool: ...


@value_type
class AN:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __getitem__(self, i: int) -> int:
        return self.v + i

    def __contains__(self, i: int) -> bool:
        return self.v == i

    def __gt__(self, o: float) -> bool:
        return self.v > o

    def __rsub__(self, o: int) -> int:
        return o - self.v

    def __rmod__(self, o: int) -> int:
        return o % self.v

    def __invert__(self) -> int:
        return ~self.v

    def __lshift__(self, o: int) -> int:
        return self.v << o

    def __eq__(self, o: object) -> bool:
        return isinstance(o, AN) and o.v == self.v

    def __hash__(self) -> int:
        return self.v


class BN:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __getitem__(self, i: int) -> int:
        return self.v + i

    def __contains__(self, i: int) -> bool:
        return self.v == i

    def __gt__(self, o: float) -> bool:
        return self.v > o

    def __rsub__(self, o: int) -> int:
        return o - self.v

    def __rmod__(self, o: int) -> int:
        return o % self.v

    def __invert__(self) -> int:
        return ~self.v

    def __lshift__(self, o: int) -> int:
        return self.v << o

    def __eq__(self, o: object) -> bool:
        return isinstance(o, BN) and o.v == self.v

    def __hash__(self) -> int:
        return self.v


def ops_n[T: V3N](a: T, b: T) -> str:
    out = f"{a[2]} {3 in a} {3 not in a} {a > 2.5} {10 - a} {10 % a} {~a} {a << 2} {a == b} {a != b}"
    return out + f" {2.5 < a}"


class BaseN:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __lt__(self, o: int) -> bool:
        return self.v < o

    def __mod__(self, o: int) -> int:
        return self.v % o


class SubN(BaseN):
    pass


def nominal_n[T: BaseN](a: T) -> str:
    return f"{a < 3} {a % 3} {3 > a}"


def test_bounds_d3() -> None:
    assert show(ops_n(AN(3), AN(3))) == ("5 True False True 7 1 -4 12 True False True")
    assert show(ops_n(BN(3), BN(3))) == ("5 True False True 7 1 -4 12 True False True")
    assert show(nominal_n(SubN(4)), nominal_n(BaseN(2))) == ("False 1 False True 2 True")


class AnV:
    def name(self) -> str:
        return "an"


class DgV(AnV):
    def name(self) -> str:
        return "dg"


def names_v[T: Sequence[AnV]](xs: T) -> str:
    return ",".join([x.name() for x in xs]) + xs[0].name() + str(len(xs))


def same_v[T: Iterable[AnV]](xs: T) -> T:
    return xs


def objs_v[T: Sequence[object]](xs: T) -> int:
    return len(xs)


def vals_v[T: Mapping[str, AnV]](xs: T) -> str:
    return xs["a"].name()


def test_bounds_s2() -> None:
    ds: list[DgV] = [DgV()]
    assert show(names_v(ds)) == ("dgdg1")
    assert show(" ".join([x.name() for x in same_v(ds)])) == ("dg")
    assert show(objs_v([1, 2])) == ("2")
    assert show(objs_v("ab")) == ("2")
    d: dict[str, DgV] = {"a": DgV()}
    assert show(vals_v(d)) == ("dg")


def it_i[T: Iterable[int]](xs: T) -> int:
    return sum(xs)


def co_i[T: Collection[int]](xs: T) -> int:
    return len(xs)


def st_i[T: Iterable[str]](xs: T) -> str:
    return "-".join(xs)


def se_i[T: Set[int]](xs: T) -> int:
    return len(xs)


def ma_i[T: Mapping[str, int]](xs: T) -> int:
    return xs["a"]


def test_bounds_s3() -> None:
    assert show(it_i([1, 2]), it_i({1, 2}), it_i({3: "a"}), it_i(b"ab"), it_i(bytearray(b"ab"))) == ("3 3 3 195 195")
    assert show(it_i(x for x in [1, 2])) == ("3")
    assert show(co_i([1, 2]), co_i({1, 2}), co_i({1: 2})) == ("2 2 1")
    assert show(st_i("abc"), st_i(["a", "b"]), st_i({"a": 1})) == ("a-b-c a-b a")
    assert show(se_i({1}), se_i(frozenset({1, 2}))) == ("1 2")
    assert show(ma_i({"a": 1})) == ("1")


class AnS:
    def name(self) -> str:
        return "an"


class DgS(AnS):
    def name(self) -> str:
        return "dg"


def first_s[T: Sequence[int]](xs: T) -> int:
    return xs[0] if len(xs) else -1


def same_s[T: Sequence[int]](xs: T) -> T:
    return xs


def two_s[T: Sequence[int]](a: T, b: T) -> int:
    return len(a) + len(b)


def many_s[T: Sequence[int]](*xs: T) -> int:
    return sum([len(x) for x in xs])


def opt_s[T: Sequence[int]](xs: T | None = None, *, k: int = 1) -> int:
    return -1 if xs is None else len(xs) + k


def nest_s[T: Sequence[int]](xs: list[T]) -> int:
    return sum([len(x) for x in xs])


def key_s[T: Sequence[int]](xs: T, f: Callable[[T], int]) -> int:
    return f(xs)


def ans_s[T: Sequence[AnS]](xs: T) -> str:
    return ",".join([x.name() for x in xs])


def coll_s[T: Collection[int]](xs: T) -> int:
    return len(xs)


def rev_s[T: Reversible[int]](xs: T) -> list[int]:
    return list(reversed(xs))


def cont_s[T: Container[int]](xs: T) -> bool:
    return 1 in xs


def objs_s[T: Iterable[object]](xs: T) -> str:
    return " ".join([str(x) for x in xs])


class KS:
    def m[T: Sequence[int]](self, xs: T) -> int:
        return len(xs)

    def __add__[T: Sequence[int]](self, xs: T) -> int:
        return len(xs)

    @staticmethod
    def s[T: Iterable[int]](xs: T) -> int:
        return sum(xs)


class HS[T: Sequence[int]]:
    xs: T

    def __init__(self, xs: T) -> None:
        self.xs = xs

    def total(self) -> int:
        n = 0
        for x in self.xs:
            n += x
        return n + len(self.xs)


def test_bounds_s4() -> None:
    assert show(first_s((4, 5)), first_s(range(3, 9)), first_s([7]), first_s(())) == ("4 3 7 -1")
    s = same_s((1, 2, 3))
    assert show(s, s[1], s == (1, 2, 3), same_s(range(3))) == ("(1, 2, 3) 2 True range(0, 3)")
    assert show(two_s((1,), (1, 2)), two_s((1, 2), [1]), two_s(range(3), (1, 2)), two_s([1], [2])) == ("3 3 5 2")
    assert show(many_s((1,), (1, 2), range(4))) == ("7")
    t = (1, 2) if len(s) > 1 else None
    assert show(opt_s(), opt_s((1, 2)), opt_s(None), opt_s(range(2), k=5), opt_s(xs=(1, 2, 3))) == ("-1 3 -1 7 4")
    assert show(nest_s([(1, 2), (3, 4)])) == ("4")
    assert show(key_s((1, 2), lambda x: x[1]), key_s(range(5), lambda x: len(x))) == ("2 5")
    assert show(ans_s((DgS(), AnS())), ans_s([DgS()]), ans_s((DgS(), DgS()))) == ("dg,an dg dg,dg")
    assert show(coll_s((1, 2)), coll_s(range(4)), rev_s((1, 2)), rev_s(range(3)), cont_s((1, 2)), cont_s(range(1))) == (
        "2 4 [2, 1] [2, 1, 0] True False"
    )
    assert show(objs_s((1, "a")), objs_s([1, 2]), objs_s("ab")) == ("1 a 1 2 a b")
    k = KS()
    assert show(k.m((1, 2)), k.m(range(3)), k + (1, 2), k + range(5), KS.s((1, 2)), KS.s(range(4))) == ("2 3 2 5 3 6")
    assert show(HS((1, 2)).total(), HS(range(3)).total(), HS([1]).total()) == ("5 6 2")


class SortableX(Protocol):
    @abstractmethod
    def __lt__(self, o: object) -> bool: ...


class NegX(Protocol):
    @abstractmethod
    def __neg__(self) -> object: ...


class IdxX(Protocol):
    @abstractmethod
    def __getitem__(self, i: int) -> object: ...


class AnX:
    def name(self) -> str:
        return "an"


class DgX(AnX):
    def name(self) -> str:
        return "dg"


def con_x[T: (int, str)](x: T | None = None) -> int:
    return 0 if x is None else 1


def least_x[T: SortableX](a: T, b: T) -> T:
    return a if a < b else b


def neg_x[T: NegX](a: T) -> str:
    return str(-a)


def idx_x[T: IdxX](a: T) -> str:
    return str(a[1])


def inner_x[T: Sequence[AnX]](xs: T) -> str:
    return xs[0].name()


def outer_x[S: Sequence[AnX]](xs: S) -> str:
    return inner_x(xs)


class HX[T: Sequence[AnX]]:
    xs: T

    def __init__(self, xs: T) -> None:
        self.xs = xs

    def first(self) -> str:
        return self.xs[0].name()

    def each[U: Iterable[int]](self, ys: U) -> int:
        n = 0
        for y in ys:
            n += y
        return n


class PairX[K, V]:
    k: K
    v: V

    def __init__(self, k: K, v: V) -> None:
        self.k = k
        self.v = v

    def sel[U: Sequence[int]](self, ys: U, f: Callable[[U, K], V]) -> V:
        return f(ys, self.k)


def show_x[T: Mapping[str, object]](m: T) -> str:
    return ",".join(sorted([k + str(m[k]) for k in m]))


def test_bounds_g5() -> None:
    assert show(con_x(), con_x(1), con_x("a")) == ("0 1 1")
    assert show(least_x(3, 2), least_x("a", "b"), least_x((1, 2), (1, 1)), least_x([3], [2])) == ("2 a (1, 1) [2]")
    assert show(neg_x(3), neg_x(2.5)) == ("-3 -2.5")
    assert show(idx_x([1, 2]), idx_x("abc"), idx_x(b"ab")) == ("2 b 98")
    assert show(outer_x([DgX()]), outer_x((DgX(), AnX()))) == ("dg dg")
    ds = [DgX()]
    h: HX[list[DgX]] = HX(ds)
    assert show(h.first(), HX(ds).first(), HX((DgX(),)).first(), h.each((1, 2)), h.each(range(4))) == ("dg dg dg 3 6")
    p = PairX("a", 2)
    assert show(p.sel((4, 5), lambda u, k: u[1]), p.sel(range(5), lambda u, k: len(u))) == ("5 5")
    assert show(show_x({"a": 1, "b": 2}), show_x({"a": "x"})) == ("a1,b2 ax")


def f_y(xs: Iterable[object]) -> int:
    return len([x for x in xs])


class AnY:
    pass


def g_y[T: AnY](x: T | None) -> int:
    return 0 if x is None else 1


def h_y[T: Iterable[int]](xs: T) -> int:
    n = 0
    for i, x in enumerate(xs):
        n += i * x
    return n


def test_bounds_g2() -> None:
    assert show(f_y((1, "a"))) == ("2")
    assert show(g_y(None)) == ("0")
    assert show(h_y([1, 2])) == ("2")


class ManyPr(Protocol):
    @abstractmethod
    def __add__(self, o: int | str) -> str: ...
    @abstractmethod
    def __sub__(self, o: int, k: int = 1) -> int: ...


class Any1Pr(Protocol):
    @abstractmethod
    def __mul__[U](self, o: U) -> U: ...
    @abstractmethod
    def same[U](self, o: U) -> U: ...


class CPr:
    @overload
    def __add__(self, o: int) -> str: ...
    @overload
    def __add__(self, o: str) -> str: ...
    def __add__(self, o: object) -> str:
        return "C" + str(o)

    def __sub__(self, o: int, k: int = 1) -> int:
        return o - k

    def __mul__[U](self, o: U) -> U:
        return o

    def same[U](self, o: U) -> U:
        return o


class CPPr(Any1Pr):
    def __mul__[U](self, o: U) -> U:
        return o

    def same[U](self, o: U) -> U:
        return o


def adds_pr[T: ManyPr](a: T) -> str:
    return str(a - 5)


def times_pr[T: Any1Pr](a: T) -> str:
    return "t"


class RPr:
    def __add__(self, o: int) -> int:
        return o

    @overload
    def __radd__(self, o: RPr | None) -> str: ...
    @overload
    def __radd__(self, o: str | None) -> str: ...
    def __radd__(self, o: object | None) -> str:
        return "none" if o is None else str(o)


def things_pr[T: Sequence[object]](xs: T) -> int:
    return len(xs)


def test_pr_added() -> None:
    assert show(adds_pr(CPr())) == ("4")
    assert show(times_pr(CPr()), times_pr(CPPr()), CPr().same(4), CPPr().same(5), CPPr() * 6) == ("t t 4 5 6")
    assert show(None + RPr(), "a" + RPr()) == ("none a")
    assert show(things_pr([]), things_pr(()), things_pr([1])) == ("0 0 1")


class UnfollowedUn(Protocol):
    @abstractmethod
    def same[U](self, o: U) -> U: ...


class FollowsUn:
    def same[U](self, o: U) -> U:
        return o


def count_un[T: UnfollowedUn](a: T) -> int:
    return 1


class UpUn:
    pass


class DownUn(UpUn):
    def __add__(self, o: int) -> int:
        return o

    @overload
    def __radd__(self, o: DownUn | None) -> str: ...
    @overload
    def __radd__(self, o: UpUn | None) -> str: ...
    def __radd__(self, o: object | None) -> str:
        return "none" if o is None else "up"


class SizesUn:
    def __contains__(self, x: tuple[int, int]) -> bool:
        return True


def pairs_un[K, V](xs: list[tuple[K, V]]) -> int:
    return len(xs)


def test_un_added() -> None:
    assert show(count_un(FollowsUn()), FollowsUn().same(3)) == ("1 3")
    assert show(None + DownUn(), DownUn() + 2) == ("none 2")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_t3, test_t3.__name__)
    registry.add_test_method(test_bounds_d2, test_bounds_d2.__name__)
    registry.add_test_method(test_bounds_d3, test_bounds_d3.__name__)
    registry.add_test_method(test_bounds_s2, test_bounds_s2.__name__)
    registry.add_test_method(test_bounds_s3, test_bounds_s3.__name__)
    registry.add_test_method(test_bounds_s4, test_bounds_s4.__name__)
    registry.add_test_method(test_bounds_g5, test_bounds_g5.__name__)
    registry.add_test_method(test_bounds_g2, test_bounds_g2.__name__)
    registry.add_test_method(test_pr_added, test_pr_added.__name__)
    registry.add_test_method(test_un_added, test_un_added.__name__)
