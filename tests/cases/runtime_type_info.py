# natpy-test: kind=case expect=run
# summary: NTI type tests -- a primary chain deeper than the inline display, a class with a dozen interfaces (some
#   sharing a secondary slot), a field-less mixin beside a stateful base, `type(x) is C` and `__class__` identity,
#   `isinstance` against a run-time `type[C]`, boxed values, tuple targets, caught exceptions and checked casts,
#   and `issubclass` over run-time `type` values (classes, interfaces, mixins, generics, value types, primitives,
#   interfaces as class values, the class of an interface-typed or nullable value, `type[int]`/`type[Exception]` parameters),
#   and the class objects of generic classes with and without properties and of interfaces (`type(x)`, names, identity,
#   `type[G[int]]`, `type[Sized]`/`type[Iterable[int]]`/`type[Iface]` slots holding generic and non-generic classes)
# exercises: 01-type-system/runtime-type-info.md, 01-type-system/classes-inheritance.md

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Sized
from dataclasses import dataclass
from typing import cast

from natpy import value_type

from test_registry import ITestRegistry


class Rti0:
    v0: int

    def __init__(self) -> None:
        self.v0 = 0

    def depth(self) -> int:
        return 0


class Rti1(Rti0):
    v1: int

    def __init__(self) -> None:
        super().__init__()
        self.v1 = 1

    def depth(self) -> int:
        return 1


class Rti2(Rti1):
    v2: int

    def __init__(self) -> None:
        super().__init__()
        self.v2 = 2

    def depth(self) -> int:
        return 2


class Rti3(Rti2):
    v3: int

    def __init__(self) -> None:
        super().__init__()
        self.v3 = 3


class Rti4(Rti3):
    v4: int

    def __init__(self) -> None:
        super().__init__()
        self.v4 = 4


class Rti5(Rti4):
    v5: int

    def __init__(self) -> None:
        super().__init__()
        self.v5 = 5


class Rti6(Rti5):
    v6: int

    def __init__(self) -> None:
        super().__init__()
        self.v6 = 6


class Rti7(Rti6):
    v7: int

    def __init__(self) -> None:
        super().__init__()
        self.v7 = 7


class Rti8(Rti7):
    v8: int

    def __init__(self) -> None:
        super().__init__()
        self.v8 = 8


class Rti9(Rti8):
    v9: int

    def __init__(self) -> None:
        super().__init__()
        self.v9 = 9

    def depth(self) -> int:
        return 9


class Rti10(Rti9):
    v10: int

    def __init__(self) -> None:
        super().__init__()
        self.v10 = 10

    def depth(self) -> int:
        return 10


class RtiIa(ABC):
    @abstractmethod
    def a(self) -> int: ...


class RtiIb(ABC):
    @abstractmethod
    def b(self) -> int: ...


class RtiIc(ABC):
    @abstractmethod
    def c(self) -> int: ...


class RtiId(ABC):
    @abstractmethod
    def d(self) -> int: ...


class RtiIe(ABC):
    @abstractmethod
    def e(self) -> int: ...


class RtiIf(ABC):
    @abstractmethod
    def f(self) -> int: ...


class RtiIg(ABC):
    @abstractmethod
    def g(self) -> int: ...


class RtiIh(ABC):
    @abstractmethod
    def h(self) -> int: ...


class RtiIi(ABC):
    @abstractmethod
    def i(self) -> int: ...


class RtiIj(ABC):
    @abstractmethod
    def j(self) -> int: ...


class RtiIk(ABC):
    @abstractmethod
    def k(self) -> int: ...


class RtiIl(ABC):
    @abstractmethod
    def l(self) -> int: ...


class RtiUnused(ABC):
    @abstractmethod
    def unused(self) -> int: ...


class RtiMany(RtiIa, RtiIb, RtiIc, RtiId, RtiIe, RtiIf, RtiIg, RtiIh, RtiIi, RtiIj, RtiIk, RtiIl):
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def a(self) -> int:
        return self.base + 1

    def b(self) -> int:
        return self.base + 2

    def c(self) -> int:
        return self.base + 3

    def d(self) -> int:
        return self.base + 4

    def e(self) -> int:
        return self.base + 5

    def f(self) -> int:
        return self.base + 6

    def g(self) -> int:
        return self.base + 7

    def h(self) -> int:
        return self.base + 8

    def i(self) -> int:
        return self.base + 9

    def j(self) -> int:
        return self.base + 10

    def k(self) -> int:
        return self.base + 11

    def l(self) -> int:
        return self.base + 12


class RtiGreeter:
    def greet(self) -> str:
        return "hello " + self.who()

    def who(self) -> str:
        return "nobody"


class RtiPerson(RtiGreeter, Rti1):
    name: str

    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name

    def who(self) -> str:
        return self.name


class RtiError(ValueError):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("rti " + str(code))
        self.code = code


class RtiOtherError(RtiError):
    pass


class RtiBag[T]:
    def add(self, x: T, xs: list[T] = []) -> int:
        xs.append(x)
        return len(xs)

    def push(self, n: int, ys: list[int] = []) -> int:
        ys.append(n)
        ys.append(n)
        return len(ys)


class RtiBaseM:
    def m(self) -> str:
        return "base"


class RtiA(RtiBaseM):
    pass


class RtiB(RtiBaseM):
    def m(self) -> str:
        return "b"


class RtiD(RtiA, RtiB):
    def m(self) -> str:
        return "d>" + super().m()


class RtiObjMixin(object):
    def tag(self) -> str:
        return "t"


class RtiWithObj(RtiObjMixin, Rti1):
    def __init__(self) -> None:
        super().__init__()


class RtiLoggable:
    def log(self) -> str:
        return "logged"


class RtiLogErr(Exception, RtiLoggable):
    pass


# A runtime exception base and a mixin each provide the overrides an object's most-derived class needs, so an abstract
# or a generic class over both still declares them (one final overrider).
class RtiAbstractLogErr(Exception, RtiLoggable):
    @abstractmethod
    def code(self) -> int: ...


class RtiConcreteLogErr(RtiAbstractLogErr):
    def code(self) -> int:
        return 7


class RtiGenericLogErr[T](Exception, RtiLoggable):
    payload: T

    def __init__(self, payload: T) -> None:
        super().__init__("generic")
        self.payload = payload


@value_type
@dataclass
class RtiPair:
    a: int


@value_type
@dataclass
class RtiIntPair(RtiPair):
    b: int


def rti_value_is(v: RtiIntPair, t: type[RtiPair]) -> bool:
    return isinstance(v, t)


class RtiShape(ABC):
    @abstractmethod
    def area(self) -> int: ...


class RtiAreaMixin(RtiShape):
    def area(self) -> int:
        return 1


class RtiUnit(RtiAreaMixin, RtiShape):
    pass


def rti_depth_of(o: object) -> int:
    if isinstance(o, Rti10):
        return o.depth() + o.v10
    if isinstance(o, Rti9):
        return o.depth() + o.v9
    if isinstance(o, Rti2):
        return o.depth()
    if isinstance(o, Rti0):
        return o.depth()
    return -1


def rti_count_instances(items: list[Rti0], t: type[Rti0]) -> int:
    n = 0
    for x in items:
        if isinstance(x, t):
            n += 1
    return n


def rti_kind(o: object) -> str:
    if isinstance(o, bool):
        return "bool"
    if isinstance(o, int):
        return "int"
    if isinstance(o, float):
        return "float"
    if isinstance(o, str):
        return "str"
    if isinstance(o, (Rti9, RtiMany)):
        return "deep-or-many"
    if isinstance(o, Rti0):
        return "rti"
    return "other"


def test_deep_primary_chain() -> None:
    deep = Rti10()
    nine = Rti9()
    eight = Rti8()
    assert rti_depth_of(deep) == 20
    assert rti_depth_of(nine) == 18
    assert rti_depth_of(eight) == 2
    assert rti_depth_of(Rti0()) == 0
    assert rti_depth_of(RtiMany(0)) == -1
    assert isinstance(deep, Rti5) and isinstance(deep, Rti0)
    assert not isinstance(eight, Rti9)
    assert not isinstance(nine, Rti10)


def test_many_interfaces() -> None:
    m: object = RtiMany(100)
    total = 0
    if isinstance(m, RtiIa):
        total += m.a()
    if isinstance(m, RtiIf):
        total += m.f()
    if isinstance(m, RtiIl):
        total += m.l()
    if isinstance(m, RtiIg):
        total += m.g()
    assert total == 101 + 106 + 112 + 107
    assert not isinstance(m, RtiUnused)
    assert not isinstance(Rti3(), RtiIa)
    seen = 0
    for probe in [isinstance(m, RtiIa), isinstance(m, RtiIb), isinstance(m, RtiIc), isinstance(m, RtiId),
                  isinstance(m, RtiIe), isinstance(m, RtiIf), isinstance(m, RtiIg), isinstance(m, RtiIh),
                  isinstance(m, RtiIi), isinstance(m, RtiIj), isinstance(m, RtiIk), isinstance(m, RtiIl)]:
        if probe:
            seen += 1
    assert seen == 12


def rti_greeting(o: object) -> str:
    if isinstance(o, RtiGreeter):
        return o.greet()
    return "-"


def rti_chain_depth(o: object) -> int:
    if isinstance(o, Rti1):
        return o.v1 + o.depth()
    return -1


def test_stateless_mixin_beside_stateful_base() -> None:
    p: object = RtiPerson("ada")
    assert rti_greeting(p) == "hello ada"
    assert rti_chain_depth(p) == 2
    assert rti_greeting(Rti1()) == "-"
    assert rti_greeting(RtiGreeter()) == "hello nobody"
    g: RtiGreeter = RtiPerson("bob")
    assert isinstance(g, Rti1) and isinstance(g, Rti0)
    assert not isinstance(RtiGreeter(), Rti0)


def test_type_identity() -> None:
    a = Rti3()
    b = Rti3()
    c: Rti0 = Rti4()
    assert type(a) is type(b)
    assert type(a) is Rti3
    assert type(c) is Rti4
    assert type(c) is not Rti3
    assert a.__class__ is Rti3
    assert type(c).__name__ == "Rti4"


def test_runtime_type_target() -> None:
    items: list[Rti0] = [Rti0(), Rti2(), Rti9(), Rti10(), RtiPerson("x")]
    assert rti_count_instances(items, Rti0) == 5
    assert rti_count_instances(items, Rti2) == 3
    assert rti_count_instances(items, Rti9) == 2
    assert rti_count_instances(items, Rti10) == 1
    assert rti_count_instances(items, Rti1) == 4


def test_boxed_values_and_tuple_targets() -> None:
    values: list[object] = [True, 3, 2.5, "s", Rti10(), RtiMany(1), Rti1()]
    kinds = [rti_kind(v) for v in values]
    assert kinds == ["bool", "int", "float", "str", "deep-or-many", "deep-or-many", "rti"]
    o: object = 41
    assert cast(int, o) + 1 == 42
    f: object = 1.5
    assert cast(float, f) * 2 == 3.0


def test_caught_exceptions() -> None:
    caught: list[str] = []
    for code in [1, 2]:
        try:
            if code == 1:
                raise RtiError(code)
            raise RtiOtherError(code)
        except ValueError as e:
            if isinstance(e, RtiOtherError):
                caught.append("other:" + str(e.code))
            elif isinstance(e, RtiError):
                caught.append("rti:" + str(e.code))
            caught.append(type(e).__name__)
    assert caught == ["rti:1", "RtiError", "other:2", "RtiOtherError"]


def test_review_regressions() -> None:
    bag = RtiBag[int]()
    assert bag.add(1) == 1 and bag.add(2) == 2
    assert bag.push(5) == 2 and bag.push(6) == 4
    assert RtiD().m() == "d>b"
    w = RtiWithObj()
    assert w.v1 == 1 and w.tag() == "t"
    loggable = False
    try:
        raise RtiLogErr("x")
    except Exception as e:
        loggable = isinstance(e, RtiLoggable)
    assert loggable
    try:
        raise RtiConcreteLogErr("y")
    except RtiAbstractLogErr as e:
        assert e.code() == 7 and e.log() == "logged" and str(e) == "y"
    generic_err = RtiGenericLogErr[int](5)
    assert generic_err.payload == 5 and generic_err.log() == "logged" and str(generic_err) == "generic"
    try:
        raise generic_err
    except Exception as e:
        assert isinstance(e, RtiLoggable) and str(e) == "generic"
    assert rti_value_is(RtiIntPair(1, 2), RtiPair)
    u: object = RtiUnit()
    assert isinstance(u, RtiUnit) and isinstance(u, RtiAreaMixin) and isinstance(u, RtiShape)
    if isinstance(u, RtiShape):
        assert u.area() == 1


class RtiBox[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item


class RtiIntBox(RtiBox[int], RtiGreeter):
    pass


def rti_sub(a: type, b: type) -> bool:
    return issubclass(a, b)


def rti_sub_rti0(a: type[Rti0], b: type) -> bool:
    return issubclass(a, b)


def rti_ia_name(t: type[RtiIa]) -> str:
    return t.__name__


def rti_int_name(t: type[int]) -> str:
    return t.__name__ if issubclass(t, int) else "?"


def rti_exc_name(t: type[Exception]) -> str:
    return t.__name__


def test_issubclass_runtime() -> None:
    # Reference classes: the primary chain, deeper than the inline display included.
    assert rti_sub(Rti10, Rti0) and rti_sub(Rti10, Rti9) and rti_sub(Rti9, Rti1) and rti_sub(Rti3, Rti3)
    assert not rti_sub(Rti0, Rti1) and not rti_sub(Rti9, Rti10) and not rti_sub(Rti3, RtiMany)
    deep: type[Rti0] = Rti10
    assert rti_sub_rti0(deep, Rti8) and not rti_sub_rti0(Rti2, deep)
    assert issubclass(type(Rti10()), deep) and not issubclass(deep, type(RtiPerson("p")))
    # Field-less mixins (the secondary table).
    assert rti_sub(RtiPerson, RtiGreeter) and rti_sub(RtiPerson, Rti0) and not rti_sub(RtiGreeter, RtiPerson)
    assert rti_sub(RtiWithObj, RtiObjMixin) and not rti_sub(RtiObjMixin, RtiWithObj) and not rti_sub(Rti1, RtiObjMixin)
    assert not rti_sub(RtiObjMixin, RtiGreeter) and not rti_sub(RtiGreeter, RtiObjMixin)
    assert rti_sub(RtiD, RtiA) and rti_sub(RtiD, RtiB) and rti_sub(RtiD, RtiBaseM) and not rti_sub(RtiA, RtiB)
    assert rti_sub(RtiWithObj, Rti1) and rti_sub(RtiLogErr, Exception)
    # Exceptions: user classes over the runtime ones.
    assert rti_sub(RtiOtherError, ValueError) and rti_sub(RtiOtherError, Exception) and rti_sub(ValueError, Exception)
    assert rti_sub(RtiLogErr, RtiLoggable) and not rti_sub(Exception, ValueError) and not rti_sub(RtiError, KeyError)
    # Generics: a class value is one exact instantiation.
    ib = RtiIntBox(1)
    plain = RtiBox[int](2)
    assert rti_sub(type(ib), type(plain)) and not rti_sub(type(plain), type(ib))
    assert rti_sub(type(plain), type(RtiBox[int](3))) and rti_sub(type(ib), RtiGreeter)
    assert not rti_sub(type(plain), RtiGreeter)
    # Value types: their descriptors chain as the value types do.
    assert rti_sub(RtiIntPair, RtiPair) and rti_sub(RtiPair, RtiPair) and not rti_sub(RtiPair, RtiIntPair)
    assert rti_sub(type(RtiIntPair(1, 2)), RtiPair) and not rti_sub(RtiIntPair, int) and not rti_sub(int, RtiPair)
    # Primitives: `bool` is an `int`, nothing else relates.
    assert rti_sub(bool, int) and rti_sub(type(True), type(7)) and rti_sub(int, int) and rti_sub(float, float)
    assert not rti_sub(int, bool) and not rti_sub(int, float) and not rti_sub(float, int) and not rti_sub(bool, float)
    assert not rti_sub(str, int) and not rti_sub(int, str) and rti_sub(str, str)
    # `object` is the root of every class, and a subclass of nothing else.
    classes: list[type] = [Rti10, RtiMany, RtiGreeter, RtiIntPair, int, bool, float, str, ValueError,
                           type(plain), object]
    for t in classes:
        assert rti_sub(t, object)
    assert not rti_sub(object, Rti0) and not rti_sub(object, int) and not rti_sub(object, RtiGreeter)
    assert rti_sub(type(None), type(None)) and rti_sub(type(None), object) and not rti_sub(type(None), int)
    assert not rti_sub(int, type(None)) and not rti_sub(object, type(None))
    # Both names known statically: still folded.
    assert issubclass(Rti10, Rti0) and not issubclass(Rti0, Rti10)
    # An interface is a class value of its own, with a descriptor its implementations' descriptors derive from.
    ia: type = RtiIa
    assert rti_sub(RtiMany, ia) and rti_sub(ia, ia) and rti_sub(ia, object) and not rti_sub(ia, RtiMany)
    assert not rti_sub(Rti0, ia) and not rti_sub(RtiIa, RtiIb) and isinstance(RtiMany(3), ia)
    assert not isinstance(Rti1(), ia) and ia is RtiIa and ia is not RtiIb
    many: type[RtiIa] = RtiMany
    assert rti_ia_name(RtiIa) == "RtiIa" and rti_ia_name(many) == "RtiMany" and issubclass(many, RtiIb)
    # A stdlib interface reports its public name, and a bare generic class name its own.
    assert Sized.__name__ == "Sized" and Sized.__module__ == "collections.abc" and str(Sized).endswith("abc.Sized'>")
    assert Iterable.__name__ == "Iterable" and RtiBox.__name__ == "RtiBox"
    # `type(x)` of an interface-typed value is the object's own class.
    iface: RtiIa = RtiMany(1)
    assert rti_sub(type(iface), RtiMany) and rti_sub(iface.__class__, RtiMany) and not rti_sub(type(iface), Rti0)
    assert isinstance(RtiMany(2), type(iface)) and not isinstance(Rti1(), type(iface))
    # `type(x)` of a nullable is `NoneType` when it holds None.
    maybe: Rti1 | None = None
    assert type(maybe) is type(None) and not rti_sub(type(maybe), Rti1)
    maybe = Rti2()
    assert rti_sub(type(maybe), Rti1) and type(maybe) is Rti2
    num: int | None = None
    assert type(num) is type(None)
    num = 4
    assert type(num) is int
    # `type[C]` of a builtin or runtime exception is the flat `type`; a class name passes as its class object.
    assert rti_int_name(int) == "int" and rti_int_name(bool) == "bool" and rti_exc_name(KeyError) == "KeyError"
    other: type[ValueError] = RtiOtherError
    assert rti_exc_name(RtiOtherError) == "RtiOtherError" and rti_exc_name(other) == "RtiOtherError"
    assert rti_exc_name(ValueError) == "ValueError" and issubclass(other, ValueError)


# Class objects of generic classes: one without properties is the runtime's shared `generic_type`
# (classes-inheritance.md §7); one with a property keeps a descriptor class of its own deriving from it.
class RtiNamed(ABC):
    @abstractmethod
    def label(self) -> str: ...


class RtiGen[T](RtiNamed):
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    def label(self) -> str:
        return "gen"


class RtiGenSub[T](RtiGen[T]):
    pass


class RtiGenProp[T](RtiGen[T]):
    @property
    def pair(self) -> list[T]:
        return [self.item, self.item]


class RtiGenInt(RtiGen[int]):
    pass


def rti_count_of[T](items: list[object], t: type[T]) -> int:
    n = 0
    for x in items:
        if isinstance(x, t):
            n += 1
    return n


def rti_count_fwd[T](items: list[object], t: type[T]) -> int:
    return rti_count_of(items, t)


def rti_gen_name(t: type[RtiGen[int]]) -> str:
    return t.__name__


def rti_named_name(t: type[RtiNamed]) -> str:
    return t.__name__


def rti_sized_name(t: type[Sized]) -> str:
    return t.__name__


def test_generic_class_objects() -> None:
    g = RtiGen[int](1)
    s = RtiGenSub[int](2)
    p = RtiGenProp[int](3)
    i = RtiGenInt(4)
    assert type(g).__name__ == "RtiGen" and str(type(g)).endswith("RtiGen'>") and repr(type(s)).endswith("RtiGenSub'>")
    assert isinstance(type(g), type) and isinstance(type(p), type) and type(g).__module__ == g.__class__.__module__
    assert type(g) is type(RtiGen[int](5)) and type(g) is not type(s) and type(g) == g.__class__
    t: type[RtiGen[int]] = type(s)
    assert rti_gen_name(t) == "RtiGenSub" and rti_gen_name(RtiGenInt) == "RtiGenInt" and rti_gen_name(type(p)) == "RtiGenProp"
    assert type(p).pair.fget(p) == [3, 3] and p.pair == [3, 3]
    assert issubclass(t, type(g)) and issubclass(RtiGenInt, type(g)) and not issubclass(type(g), t)
    assert issubclass(type(p), RtiNamed) and rti_sub(type(s), RtiNamed) and isinstance(s, t) and not isinstance(g, t)
    held: RtiGen[int] = RtiGenInt(6)
    assert type(held).__name__ == "RtiGenInt" and type(held) is RtiGenInt and isinstance(held, type(i))
    held = p
    assert type(held) is type(p) and held.__class__.__name__ == "RtiGenProp"
    named: RtiNamed = s
    assert type(named) is type(s) and named.__class__ is t
    objs: list[object] = [g, s, p, i, "x"]
    assert rti_count_of(objs, type(g)) == 4 and rti_count_of(objs, type(s)) == 1 and rti_count_of(objs, type(p)) == 1
    assert rti_count_fwd(objs, type(g)) == 4 and rti_count_fwd(objs, RtiGenInt) == 1
    nums: list[int] = [1]
    assert type(nums).__name__ == "list" and type(nums) is type([2]) and isinstance(type(nums), type)
    # Interface class objects receive generic and non-generic implementations' alike (a subscripted class is an
    # alias in CPython, so only its name is read).
    sized: type[Sized] = list[int]
    its: type[Iterable[int]] = list[int]
    assert sized.__name__ == "list" and its.__name__ == "list" and rti_sized_name(list[str]) == "list"
    sized = type(nums)
    its = type(nums)
    assert issubclass(sized, Sized) and sized is type(nums) and its is sized and isinstance(nums, its)
    nt: type[RtiNamed] = RtiGenProp[int]
    assert nt.__name__ == "RtiGenProp" and rti_named_name(RtiGen[int]) == "RtiGen"
    nt = type(g)
    assert nt.__name__ == "RtiGen" and rti_named_name(type(s)) == "RtiGenSub" and rti_named_name(RtiGenInt) == "RtiGenInt"
    nt = type(p)
    assert issubclass(nt, RtiNamed) and isinstance(p, nt) and not isinstance(i, nt) and rti_named_name(nt) == "RtiGenProp"
    assert RtiNamed.__name__ == "RtiNamed" and str(RtiNamed).endswith("RtiNamed'>")
    classes: list[type[RtiNamed]] = [RtiGenInt, type(g), RtiNamed]
    assert [c.__name__ for c in classes] == ["RtiGenInt", "RtiGen", "RtiNamed"] and classes[2] is RtiNamed
    meta: type = type
    assert meta is type and isinstance(Sized, type) and isinstance(sized, meta) and issubclass(RtiGenInt, RtiNamed)
    assert str(Sized).endswith("abc.Sized'>") and Iterable.__name__ == "Iterable" and type(type) is type


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_deep_primary_chain, test_deep_primary_chain.__name__)
    registry.add_test_method(test_many_interfaces, test_many_interfaces.__name__)
    registry.add_test_method(test_stateless_mixin_beside_stateful_base, test_stateless_mixin_beside_stateful_base.__name__)
    registry.add_test_method(test_type_identity, test_type_identity.__name__)
    registry.add_test_method(test_runtime_type_target, test_runtime_type_target.__name__)
    registry.add_test_method(test_boxed_values_and_tuple_targets, test_boxed_values_and_tuple_targets.__name__)
    registry.add_test_method(test_caught_exceptions, test_caught_exceptions.__name__)
    registry.add_test_method(test_review_regressions, test_review_regressions.__name__)
    registry.add_test_method(test_issubclass_runtime, test_issubclass_runtime.__name__)
    registry.add_test_method(test_generic_class_objects, test_generic_class_objects.__name__)
