# natpy-test: kind=case expect=run
# summary: names that hide a module or are bound twice in one statement, `frozenset` calls, a starred target over a dict's
#   items, conditions over borrowed parameters, members of enums and of constrained type parameters, `divmod` and `**`
#   with a bare `self`, a lambda that asks the class of its parameter
# exercises: 03-semantics/control-flow.md, 03-semantics/operators-dunders.md, 01-type-system/generics.md
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from enum import Enum, IntEnum
from typing import Protocol, cast
from natpy import value_type
from test_registry import ITestRegistry


def g_frozena(xs: list[int]) -> list[object]:
    a = frozenset(xs[:0])
    b = frozenset(xs)
    c = frozenset({1})
    return [len(a), len(b), len(c), frozenset((x for x in xs)) == b]


def run_a_frozen(out: list[str]) -> None:
    out.append(str(g_frozena([1, 2])))


def f_paramanna(x: int) -> int:
    x: int
    return x


def run_a_param_ann(out: list[str]) -> None:
    out.append(str(f_paramanna(1)))


class HShadowC:
    pair: tuple[int, int]

    def __init__(self) -> None:
        self.pair = (4, 5)


def f_shadowc(math: HShadowC) -> int:
    s = 0
    for i in range(2):
        s += math.pair[i]
    return s


def run_c_shadow(out: list[str]) -> None:
    out.append(str((f_shadowc(HShadowC()), math.floor(1.5))))


def f_stard(d: dict[int, int]) -> list[int]:
    return [x for x, *y in d.items()] + [y for *x, y in d.items()] + [y[0] for x, *y in d.items()]


def run_d_star(out: list[str]) -> None:
    d = {1: 2}
    out.append(str(([x for x, *y in d.items()], f_stard(d), {x: y for x, *y in d.items()}, {x for x, *y in d.items()})))


LOG_DELF: list[str] = []


class CDelF:
    n: int

    def __init__(self) -> None:
        self.n = 1

    def __del__(self) -> None:
        pass


def three_delf(a: CDelF, b: int, c: CDelF) -> int:
    return a.n + b + c.n


def e_delf() -> int:
    LOG_DELF.append('e')
    return 1


def run_f_del(out: list[str]) -> None:
    out.append(str(three_delf(CDelF(), e_delf(), CDelF())))


LOG_DEL2F: list[str] = []


@value_type
class CDel2F:
    n: int

    def __init__(self) -> None:
        self.n = 1

    def __del__(self) -> None:
        pass


def three_del2f(a: CDel2F, b: int, c: CDel2F) -> int:
    return a.n + b + c.n


def e_del2f() -> int:
    LOG_DEL2F.append('e')
    return 1


def run_f_del2(out: list[str]) -> None:
    out.append(str(three_del2f(CDel2F(), e_del2f(), CDel2F())))


class EEnumG(Enum):
    A = 1
    B = 2

    def me(self) -> str:
        return self.name + str(self.value) + str(self is EEnumG.A) + str(self)


class IEnumG(IntEnum):
    A = 1


def run_g_enum(out: list[str]) -> None:
    out.append(str((EEnumG.A.me(), EEnumG.B.me(), IEnumG.A.name, IEnumG.A.value)))


class RDivmodH:

    def __rdivmod__(self, o: object) -> str:
        return 'rd'

    def __rpow__(self, o: object) -> str:
        return 'rp'

    def __divmod__(self, o: object) -> str:
        return 'd'

    def __pow__(self, o: object) -> str:
        return 'p'


class LDivmodH:

    def go(self, r: RDivmodH) -> list[str]:
        return [divmod(self, r), self ** r, divmod(r, self), r ** self]


def run_h_divmod(out: list[str]) -> None:
    out.append(str(LDivmodH().go(RDivmodH())))


class CBoolI:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __bool__(self) -> bool:
        return self.n > 0


def f_booli(a: CBoolI, b: CBoolI, s: str, t: str, xs: list[int], ys: list[int]) -> str:
    return str((a or b).n) + str((a and b).n) + (s or t) + (s and t) + str(xs or ys) + str(len(xs and ys))


def g_booli(a: CBoolI, b: CBoolI) -> CBoolI:
    x = a
    return x or b


def run_i_bool(out: list[str]) -> None:
    out.append(str((f_booli(CBoolI(0), CBoolI(1), '', 'q', [], [1]), f_booli(CBoolI(3), CBoolI(1), 'z', 'q', [2], [1]), g_booli(CBoolI(0), CBoolI(4)).n)))


@value_type
class WPlaceJ:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@value_type
class VPlaceJ:
    w: WPlaceJ
    t: tuple[WPlaceJ, int]

    def __init__(self) -> None:
        self.w = WPlaceJ(1)
        self.t = (WPlaceJ(2), 3)


def run_j_place(out: list[str]) -> None:
    t = (WPlaceJ(1), 2)
    t[0].n = 8
    out.append(str(t[0].n))


class CLamK:
    v: int

    def __init__(self) -> None:
        self.v = 3


def run_k_lam(out: list[str]) -> None:
    f = lambda s: type(s).__name__
    out.append(str((f(1), f('a'))))
    g = lambda c: c.v
    out.append(str(g(CLamK())))
    h = lambda s: s.__class__.__name__
    out.append(str((h(1), h('a'))))


def g_castl() -> Iterator[int]:
    yield 1


def run_l_cast(out: list[str]) -> None:
    o = cast(object, g_castl())
    out.append(str(o is None))


class AAttrTN:
    n: int

    def __init__(self) -> None:
        self.n = 1


class PAttrTN:
    _n: int

    def __init__(self) -> None:
        self._n = 1

    @property
    def n(self) -> int:
        return self._n

    @n.setter
    def n(self, v: int) -> None:
        self._n = v


class HasNAttrTN(Protocol):
    n: int


def f_attrtn[T: (AAttrTN, PAttrTN)](t: T) -> int:
    t.n = 5
    t.n += 1
    return t.n


def g_attrtn[T: PAttrTN](t: T) -> int:
    t.n = 5
    t.n += 1
    return t.n


def run_n_attr_t(out: list[str]) -> None:
    out.append(str((f_attrtn(AAttrTN()), f_attrtn(PAttrTN()), g_attrtn(PAttrTN()))))


class ANestedP:
    pass


class BNestedP(ANestedP):
    pass


def g_nestedp(t: tuple[tuple[int, int], tuple[ANestedP, int]]) -> int:
    return t[0][0]


def k_nestedp(t: tuple[tuple[ANestedP | None, int], int | None]) -> bool:
    return t[1] is None


def run_p_nested(out: list[str]) -> None:
    x = ((1, 2), (BNestedP(), 1))
    y = ((BNestedP(), 1), 3)
    out.append(str((g_nestedp(x), k_nestedp(y))))


def run_q_del_loop(out: list[str]) -> None:
    for i in range(2):
        a, a = (i, i + 1)
        b, c = (a, [a])
        out.append(str((a, b, c)))


class CIsgenR:
    pass


def run_r_isgen(out: list[str]) -> None:
    f = lambda c: c.__name__
    out.append(str((f(CIsgenR), f(int))))


def test_scopes() -> None:
    out: list[str] = []
    run_a_frozen(out)
    run_a_param_ann(out)
    run_c_shadow(out)
    run_d_star(out)
    run_f_del(out)
    run_f_del2(out)
    run_g_enum(out)
    run_h_divmod(out)
    run_i_bool(out)
    run_j_place(out)
    run_k_lam(out)
    run_l_cast(out)
    run_n_attr_t(out)
    run_p_nested(out)
    run_q_del_loop(out)
    run_r_isgen(out)
    assert out == [
        '[0, 2, 1, True]', '1', '(9, 1)', '([1], [1, 2, 2], {1: [2]}, {1})', '3', '3',
        "('A1TrueEEnumG.A', 'B2FalseEEnumG.B', 'A', 1)", "['rd', 'rp', 'd', 'p']", "('10q[1]0', '31zq[2]1', 4)",
        '8', "('int', 'str')", '3', "('int', 'str')", 'False', '(6, 6, 6)', '(1, False)', '(1, 1, [1])',
        '(2, 2, [2])', "('CIsgenR', 'int')"
    ]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_scopes, test_scopes.__name__)
