# natpy-test: kind=case expect=run
# summary: every operation on a parameter typed as a bare Enum, IntEnum or StrEnum; properties read on `self` in enums and
#   value types, a generator of objects cast to `object`, stores whose index and value both read the list, None unpacked
#   into a tuple and passed as the default of a generic function
# exercises: 01-type-system/value-vs-reference.md, 01-type-system/nullability.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from enum import Enum, IntEnum, StrEnum
from typing import Protocol, cast
from natpy import value_type
from test_registry import ITestRegistry


class CCastgA:
    pass


def g_castga() -> Iterator[CCastgA]:
    yield CCastgA()


def run_a_castg(out: list[str]) -> None:
    o = cast(object, g_castga())
    out.append(str(o is None))


class EEnumselfB(Enum):
    A = 1

    def me(self) -> str:
        return self.name + str(self.value)


@value_type
class VEnumselfB:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    @property
    def p(self) -> int:
        return self.n

    def me(self) -> int:
        return self.p + self.n


def run_b_enumself(out: list[str]) -> None:
    out.append(str((EEnumselfB.A.me(), VEnumselfB(3).me())))


def f_binrebindc(xs: list[int], i: int) -> list[int]:
    xs[i] += xs[i + 1]
    xs[0] += xs[1]
    xs[i] //= xs[i]
    return xs


def run_c_binrebind(out: list[str]) -> None:
    out.append(str(f_binrebindc([1, 2, 3], 1)))


class ColorEnumparamD(Enum):
    RED = 1
    BLUE = 2


class SizeEnumparamD(Enum):
    S = 's'


class NumEnumparamD(IntEnum):
    A = 1


class HEnumparamD:
    c: ColorEnumparamD

    def __init__(self) -> None:
        self.c = ColorEnumparamD.RED


def f_enumparamd(e: Enum) -> list[object]:
    return [isinstance(e, ColorEnumparamD), isinstance(e, (SizeEnumparamD, tuple)), e.name, str(e.value), e is ColorEnumparamD.RED, e == ColorEnumparamD.RED, isinstance(e, int), isinstance(e, tuple), e in [e], str(e), type(e).__name__, bool(e)]


def g_enumparamd(e: IntEnum) -> list[object]:
    return [e + 1, isinstance(e, int), e == 1]


def run_d_enumparam(out: list[str]) -> None:
    out.append(str((f_enumparamd(ColorEnumparamD.RED), f_enumparamd(ColorEnumparamD.BLUE), f_enumparamd(SizeEnumparamD.S))))
    out.append(str(g_enumparamd(NumEnumparamD.A)))


class ColorEnumparam2E(Enum):
    RED = 1
    BLUE = 2


def f_enumparam2e(e: Enum, d: Enum) -> tuple[object, object]:
    t = (e, d)
    return (e, d)


def g_enumparam2e(e: Enum) -> object:
    x: object = e
    xs: list[object] = [e, 1]
    return xs


def run_e_enumparam2(out: list[str]) -> None:
    out.append(str((len(f_enumparam2e(ColorEnumparam2E.RED, ColorEnumparam2E.BLUE)), g_enumparam2e(ColorEnumparam2E.RED) is None)))


def f_unpacknonef(xs: tuple[int, int]) -> tuple[int, int, None, str]:
    return (*xs, None, 'a')


def run_f_unpack_none(out: list[str]) -> None:
    out.append(str(f_unpacknonef((1, 2))))
    t = (*(1, 2), None)
    out.append(str(t))


def get_nullopth[T](d: dict[str, T], k: str, dflt: T | None=None) -> T | None:
    return d.get(k, dflt)


def run_h_nullopt(out: list[str]) -> None:
    n: int | None = 3
    s: str | None = 'x'
    out.append(str((get_nullopth({'a': 1}, 'b', n), get_nullopth({'a': 'b'}, 'b', s), get_nullopth({'a': 1}, 'a'), get_nullopth({'a': 1.5}, 'z', 2.5), {'a': 1}.get('q', n))))
    m: int | None = None
    out.append(str(get_nullopth({'a': 1}, 'b', m)))


class CMultiI:
    n: int

    def __init__(self) -> None:
        self.n = 1


def f_multii(c: CMultiI, xs: list[int]) -> str:
    out = ''
    for i in range(len(xs)):
        a = xs[i]
        out += str(a)
    for x in reversed(xs):
        out += str(x)
    p = c
    q = p
    p = CMultiI()
    q = p
    return out + str(q.n + p.n)


def run_i_multi(out: list[str]) -> None:
    out.append(str(f_multii(CMultiI(), [1, 2])))


class ColorAllE(Enum):
    RED = 1
    BLUE = 2


class SizeAllE(Enum):
    S = 's'


class HAllE:
    e: object

    def __init__(self, e: object) -> None:
        self.e = e


def two_alle[T](a: T, b: T) -> bool:
    return a is b


def opt_alle(e: Enum | None) -> bool:
    return e is None


def f_alle(e: Enum, d: Enum) -> list[object]:
    xs = [e, e]
    dd = {e: 1}
    s = {e}
    t = (e, 1)
    o: object = e
    g = lambda: e
    h = HAllE(e)
    if e:
        xs.append(e)
    while e:
        break
    out: list[object] = [e == d, e != d, e is d, e is not d, ColorAllE.RED is e, SizeAllE.S == e, len(xs), dd[e], e in s, t[1], o is e, g() is e, h.e is e, not e, e or d, (e and d) is d, two_alle(e, e), hash(e) == hash(e), repr(e), f'{e}', '%s' % e, str(e.name), e if d else d, [x for x in xs][0] is e, e in (ColorAllE.RED, ColorAllE.BLUE), xs.index(e), o == e]
    for y in xs:
        out.append(y.name)
    a, b = (e, d)
    out.append(a is b)
    return out


def run_enum_all(out: list[str]) -> None:
    out.append(str((f_alle(ColorAllE.RED, ColorAllE.BLUE), f_alle(SizeAllE.S, ColorAllE.RED), f_alle(ColorAllE.BLUE, ColorAllE.BLUE))))


class NumEnumAllI(IntEnum):
    A = 1
    B = 2


def f_enumalli(e: IntEnum, d: IntEnum) -> list[object]:
    return [e + d, e * 2, e == d, e < d, max(e, d) + 0, bool(e), not e, e + 0.5, -e, abs(e), [10, 20, 30][e], range(e)[0], int(e), float(e), e % 2, e // d, e / d, e ** d, e in [1, 2], e in (1, 5), 'ab' * e, isinstance(e, int), round(e), e & d, e << 1, sum([e, d]), {1: 'a', 2: 'b'}[e]]


def run_int_enum_all(out: list[str]) -> None:
    out.append(str((f_enumalli(NumEnumAllI.A, NumEnumAllI.B), f_enumalli(NumEnumAllI.B, NumEnumAllI.A))))


class SEnumAllS(StrEnum):
    X = 'x'
    Y = 'y'


def f_enumalls(e: StrEnum, d: StrEnum) -> list[object]:
    return [e + d, e == d, e < d, e.upper(), len(e), bool(e), not e, e[0], e in 'xyz', 'x' in e, e * 2, [c for c in e], {e: 1}[e], e == 'x', isinstance(e, str), ','.join([e, d]), e.startswith('x'), hash(e) == hash(str(e)), sorted([d, e])[0] + '']


def run_str_enum_all(out: list[str]) -> None:
    out.append(str((f_enumalls(SEnumAllS.X, SEnumAllS.Y), f_enumalls(SEnumAllS.Y, SEnumAllS.X))))


def test_enum_params() -> None:
    out: list[str] = []
    run_a_castg(out)
    run_b_enumself(out)
    run_c_binrebind(out)
    run_d_enumparam(out)
    run_e_enumparam2(out)
    run_f_unpack_none(out)
    run_h_nullopt(out)
    run_i_multi(out)
    run_enum_all(out)
    run_int_enum_all(out)
    run_str_enum_all(out)
    assert out == [
        'False', "('A1', 6)", '[6, 1, 3]',
        "([True, False, 'RED', '1', True, True, False, False, True, 'ColorEnumparamD.RED', 'ColorEnumparamD', True], [True, False, 'BLUE', '2', False, False, False, False, True, 'ColorEnumparamD.BLUE', 'ColorEnumparamD', True], [False, True, 'S', 's', False, False, False, False, True, 'SizeEnumparamD.S', 'SizeEnumparamD', True])",
        '[2, True, True]', '(2, False)', "(1, 2, None, 'a')", '(1, 2, None)', "(3, 'x', 1, 2.5, 3)", 'None',
        '12212',
        '([False, True, False, True, True, False, 3, 1, True, 1, True, True, True, False, <ColorAllE.RED: 1>, True, True, True, \'<ColorAllE.RED: 1>\', \'ColorAllE.RED\', \'ColorAllE.RED\', \'RED\', <ColorAllE.RED: 1>, True, True, 0, True, \'RED\', \'RED\', \'RED\', False], [False, True, False, True, False, True, 3, 1, True, 1, True, True, True, False, <SizeAllE.S: \'s\'>, True, True, True, "<SizeAllE.S: \'s\'>", \'SizeAllE.S\', \'SizeAllE.S\', \'S\', <SizeAllE.S: \'s\'>, True, False, 0, True, \'S\', \'S\', \'S\', False], [True, False, True, False, False, False, 3, 1, True, 1, True, True, True, False, <ColorAllE.BLUE: 2>, True, True, True, \'<ColorAllE.BLUE: 2>\', \'ColorAllE.BLUE\', \'ColorAllE.BLUE\', \'BLUE\', <ColorAllE.BLUE: 2>, True, True, 0, True, \'BLUE\', \'BLUE\', \'BLUE\', True])',
        "([3, 2, False, True, 2, True, False, 1.5, -1, 1, 20, 0, 1, 1.0, 1, 0, 0.5, 1, True, True, 'ab', True, 1, 0, 2, 3, 'a'], [3, 4, False, False, 2, True, False, 2.5, -2, 2, 30, 0, 2, 2.0, 0, 2, 2.0, 2, True, False, 'abab', True, 2, 0, 4, 3, 'b'])",
        "(['xy', False, True, 'X', 1, True, False, 'x', True, True, 'xx', ['x'], 1, True, True, 'x,y', True, True, 'x'], ['yx', False, False, 'Y', 1, True, False, 'y', True, False, 'yy', ['y'], 1, False, True, 'y,x', False, True, 'x'])"
    ]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enum_params, test_enum_params.__name__)
