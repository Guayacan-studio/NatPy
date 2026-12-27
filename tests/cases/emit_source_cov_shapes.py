# natpy-test: kind=case expect=run
# summary: arms the checker decides after an `elif`, an exception's `*args` forwarded to its base, stores into values held
#   in fields and containers, conditionals over borrowed locals, callable fields, None as an argument of a Callable and
#   nested tuples converted slot by slot
# exercises: 03-semantics/control-flow.md, 01-type-system/value-vs-reference.md, 02-runtime-library/exceptions.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from natpy import value_type
from test_registry import ITestRegistry


def g_gena() -> Iterator[int]:
    yield 1


def run_a_gen_truth(out: list[str]) -> None:
    out.append(str((any((g_gena() for _ in [1])), all((g_gena() for _ in [1])))))


def g_gena3() -> Iterator[int]:
    yield 1


def run_a_gen_truth3(out: list[str]) -> None:
    f = lambda: g_gena3()
    if f():
        out.append(str(1))
    while True and f():
        break


class EElifB(Exception):

    def __init__(self, a: str, *rest: object) -> None:
        super().__init__(a, *rest)


class E2ElifB(Exception):

    def __init__(self, *rest: object) -> None:
        super().__init__('z', *rest, 5)


class MElifB:

    def mk(self) -> Exception:
        return KeyError('mk')


def f_elifb(n: int, c: bool) -> int:
    if c:
        return 1
    elif isinstance(n, str):
        return 2
    else:
        return 3


def g_elifb(n: int, c: bool) -> int:
    r = 0
    if c:
        r = 1
    elif isinstance(n, int):
        r = 2
    return r


def run_b_elif(out: list[str]) -> None:
    out.append(str((f_elifb(1, True), f_elifb(1, False), g_elifb(1, False))))
    for k in [EElifB('a', 1, 'b'), E2ElifB(1, 2), E2ElifB()]:
        out.append(str(k.args))
    try:
        raise MElifB().mk()
    except KeyError as e:
        out.append(str(e))


@value_type
@dataclass
class BValues2C2:
    n: int

    def two(self, k: int) -> int:
        return k * 2


@value_type
class DValues2C2(BValues2C2):
    m: int

    def __init__(self, k: int) -> None:
        super().__init__(self.two(k))
        self.m = k


def run_c_values2(out: list[str]) -> None:
    d = DValues2C2(4)
    out.append(str((d.n, d.m)))


@value_type
class VPlacesD:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __getitem__(self, i: int) -> int:
        return self.n + i


class CPlacesD:
    n: int

    def __init__(self) -> None:
        self.n = 1


class HPlacesD:
    v: VPlacesD
    c: CPlacesD

    def __init__(self) -> None:
        self.v = VPlacesD(1)
        self.c = CPlacesD()

    @property
    def pv(self) -> VPlacesD:
        return self.v


class HoldPlacesD:
    h: HPlacesD

    def __init__(self) -> None:
        self.h = HPlacesD()

    @property
    def hp(self) -> HPlacesD:
        return self.h


def run_d_places(out: list[str]) -> None:
    h = HPlacesD()
    h.v.n = 5
    out.append(str(h.v.n))
    o = HoldPlacesD()
    o.hp.c.n += 1
    out.append(str(o.h.c.n))
    vs = [VPlacesD(1)]
    vs[0].n = 7
    d = {'a': VPlacesD(2)}
    d['a'].n += 4
    out.append(str((vs[0].n, d['a'].n)))


LOG_STOREE: list[int] = []


@value_type
class VStoreE:
    xs: list[int]

    def __init__(self, n: int) -> None:
        self.xs = [n]

    def __getitem__(self, i: int) -> int:
        return self.xs[i]

    def __setitem__(self, i: int, v: int) -> None:
        self.xs[i] = v

    def put(self, k: int) -> None:
        self[0] = k
        self[0] += k


class HStoreE:
    v: VStoreE

    def __init__(self) -> None:
        self.v = VStoreE(1)


def eff_storee() -> int:
    LOG_STOREE.append(1)
    return 3


def run_e_store(out: list[str]) -> None:
    h = HStoreE()
    h.v[0] += eff_storee()
    h.v[eff_storee() - 3] += eff_storee()
    h.v.put(h.v[0])
    out.append(str((h.v.xs, LOG_STOREE)))


def f_is2f2(x: int) -> int:
    return x


def run_f_is2(out: list[str]) -> None:
    cb: Callable[[int], int] | None = f_is2f2
    cc: Callable[[int], int] = f_is2f2
    out.append(str((cb is cc, cc is cb, cb is not None, cb is f_is2f2)))


class CTernG:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def pick_terng(p: CTernG, q: CTernG, c: bool) -> int:
    x = p if c else q
    y = p if c else CTernG(4)
    z = CTernG(5) if c else q
    return x.n + y.n + z.n


def lst_terng(xs: list[CTernG], c: bool) -> int:
    s = 0
    for a in xs:
        for b in xs:
            s += (a if c else b).n
    return s


def run_g_tern(out: list[str]) -> None:
    out.append(str((pick_terng(CTernG(1), CTernG(2), True), pick_terng(CTernG(1), CTernG(2), False), lst_terng([CTernG(1), CTernG(2)], True), lst_terng([CTernG(1), CTernG(3)], False))))


class SrcCompH[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __iter__(self) -> Iterator[T]:
        return iter([self.v, self.v])


def cop_comph[T](s: SrcCompH[T], xs: Iterable[T]) -> list[T]:
    out = [x for x in s] + [x for x in xs]
    for y in s:
        out.append(y)
    for y in xs:
        out.append(y)
    return out


def run_h_comp(out: list[str]) -> None:
    out.append(str((cop_comph(SrcCompH(1), [2]), cop_comph(SrcCompH('a'), {'b'}))))
    x = 0
    for x in SrcCompH(4):
        pass
    out.append(str(x))


class CFieldI:
    f: Callable[[int], int]
    g: Callable[[int], int] | None

    def __init__(self) -> None:
        self.f = lambda n: n + 1
        self.g = lambda n: n + 2

    def go(self) -> int:
        r = self.f(1)
        if self.g is not None:
            r += self.g(1)
        return r


def run_i_field_call(out: list[str]) -> None:
    out.append(str((CFieldI().go(), CFieldI().f(3))))


def run_j_none_arg(out: list[str]) -> None:
    f: Callable[[object | None], bool] = lambda o: o is None
    g: Callable[[int | None, str | None], bool] = lambda a, b: a is None and b is None
    out.append(str((f(None), g(None, None), (lambda q: q is None)(None))))


class ATupleK:
    pass


class BTupleK(ATupleK):
    pass


def f_tuplek(t: tuple[tuple[int, BTupleK], int] | None) -> bool:
    return t is None


def g_tuplek(t: tuple[tuple[int, object], ATupleK]) -> str:
    return str(t[0][1])


def h_tuplek(t: tuple[tuple[ATupleK, ATupleK], int]) -> int:
    return t[1]


def run_k_tuple_nested(out: list[str]) -> None:
    x = ((1, 2), BTupleK())
    out.append(str((g_tuplek(x), f_tuplek(((1, BTupleK()), 2)), f_tuplek(None))))
    y = ((BTupleK(), BTupleK()), 1)
    out.append(str(h_tuplek(y)))


def test_shapes() -> None:
    out: list[str] = []
    run_a_gen_truth(out)
    run_a_gen_truth3(out)
    run_b_elif(out)
    run_c_values2(out)
    run_d_places(out)
    run_e_store(out)
    run_f_is2(out)
    run_g_tern(out)
    run_h_comp(out)
    run_i_field_call(out)
    run_j_none_arg(out)
    run_k_tuple_nested(out)
    assert out == [
        '(True, True)', '1', '(1, 3, 2)', "('a', 1, 'b')", "('z', 1, 2, 5)", "('z', 5)", "'mk'", '(8, 4)', '5',
        '2', '(7, 6)', '([14], [1, 1, 1])', '(True, True, True, True)', '(7, 8, 6, 8)',
        "([1, 1, 2, 1, 1, 2], ['a', 'a', 'b', 'a', 'a', 'b'])", '4', '(5, 4)', '(True, True, True)',
        "('2', False, True)", '1'
    ]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_shapes, test_shapes.__name__)
