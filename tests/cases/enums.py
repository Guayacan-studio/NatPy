# natpy-test: kind=case expect=run
# summary: enum.Enum/IntEnum/StrEnum arithmetic, member dict, mixed values, and str/int interop
# exercises: value-vs-reference.md

from __future__ import annotations
from test_registry import ITestRegistry
from enum import IntEnum, Enum, StrEnum, auto
from typing import cast, final


# ---- enum_intenum_arithmetic ----

class Priority(IntEnum):
    LOW = 1
    MEDIUM = 5
    HIGH = 9


def test_enum_intenum_arithmetic() -> None:
    p: Priority = Priority.LOW
    assert p.value == 1
    assert p.name == 'LOW'
    assert p + 1 == 2
    assert Priority.HIGH + Priority.LOW == 10
    assert Priority.MEDIUM * 2 == 10
    assert Priority.LOW < Priority.HIGH
    assert Priority.HIGH > Priority.MEDIUM
    assert isinstance(p, int)
    assert isinstance(Priority.HIGH, int)
    boxed: object = Priority.MEDIUM
    assert isinstance(boxed, int)


# ---- enum_members_dict ----

class enum_members_dict__Color(Enum):
    RED = 'my_red'
    GREEN = 'my_green'
    BLUE = 'my_blue'


def test_enum_members_dict() -> None:
    members = enum_members_dict__Color.__members__
    assert len(members) == 3
    assert members['RED'] == enum_members_dict__Color.RED
    assert members['BLUE'] == enum_members_dict__Color.BLUE
    typ = enum_members_dict__Color
    assert enum_members_dict__Color.RED == typ.RED
    assert enum_members_dict__Color.RED == typ.__members__['RED']


# ---- enum_mixed_values ----

class Setting(Enum):
    TIMEOUT = 30
    MODE = 'fast'
    RETRIES = 5


def take(o: object) -> None:
    pass


def test_enum_mixed_values() -> None:
    members = Setting.__members__
    assert len(members) == 3
    assert members['MODE'] == Setting.MODE
    assert cast(int, members['RETRIES'].value) == 5
    s: Setting = Setting.TIMEOUT
    assert s.name == 'TIMEOUT'
    assert Setting.MODE.name == 'MODE'
    assert Setting.RETRIES.name == 'RETRIES'
    assert cast(int, s.value) == 30
    assert cast(str, Setting.MODE.value) == 'fast'
    assert cast(int, Setting.RETRIES.value) == 5
    assert isinstance(Setting.TIMEOUT.value, int)
    assert not isinstance(Setting.TIMEOUT.value, str)
    assert isinstance(Setting.MODE.value, str)
    assert not isinstance(Setting.MODE.value, int)
    v: object = Setting.MODE.value
    take(v)
    take(Setting.TIMEOUT.value)
    take(Setting.MODE.value)
    take(Setting.RETRIES)
    bag: list[object] = []
    bag.append(Setting.TIMEOUT.value)
    bag.append(Setting.MODE.value)
    assert len(bag) == 2
    assert cast(int, bag[0]) == 30
    assert cast(str, bag[1]) == 'fast'
    assert s == Setting.TIMEOUT
    assert s != Setting.MODE
    assert Setting.MODE != Setting.RETRIES
    assert Setting.RETRIES == Setting.RETRIES
    assert repr(Setting.TIMEOUT) == '<Setting.TIMEOUT: 30>'
    assert repr(Setting.MODE) == "<Setting.MODE: 'fast'>"
    assert str(Setting.MODE) == 'Setting.MODE'
    by_setting: dict[Setting, int] = {}
    by_setting[Setting.TIMEOUT] = 1
    by_setting[Setting.MODE] = 2
    assert len(by_setting) == 2
    assert by_setting[Setting.MODE] == 2


# ---- enum_str_and_int_basics ----

class enum_str_and_int_basics__Color(Enum):
    RED = 'my_red'
    GREEN = 'my_green'
    BLUE = 'my_blue'

    def my_mtd(self) -> str:
        return self.name


class Level(Enum):
    LOW = 10
    HIGH = 20


def test_enum_str_and_int_basics() -> None:
    c: enum_str_and_int_basics__Color = enum_str_and_int_basics__Color.RED
    assert c.value == 'my_red'
    assert c.name == 'RED'
    assert c == enum_str_and_int_basics__Color.RED
    assert c != enum_str_and_int_basics__Color.GREEN
    assert enum_str_and_int_basics__Color.RED == enum_str_and_int_basics__Color.RED
    assert enum_str_and_int_basics__Color.BLUE.value == 'my_blue'
    assert enum_str_and_int_basics__Color.GREEN.name == 'GREEN'
    assert c.my_mtd() == 'RED'
    assert enum_str_and_int_basics__Color.BLUE.my_mtd() == 'BLUE'
    by_color: dict[enum_str_and_int_basics__Color, str] = {}
    by_color[enum_str_and_int_basics__Color.RED] = 'r'
    by_color[enum_str_and_int_basics__Color.BLUE] = 'b'
    assert len(by_color) == 2
    assert by_color[enum_str_and_int_basics__Color.RED] == 'r'
    assert by_color[enum_str_and_int_basics__Color.BLUE] == 'b'
    assert Level.LOW.value == 10
    assert Level.HIGH.value == 20
    assert Level.LOW.name == 'LOW'
    assert Level.LOW != Level.HIGH


# ---- enum_strenum_interop ----

class enum_strenum_interop__Color(StrEnum):
    RED = 'my_red'
    GREEN = 'my_green'


def shout(text: str) -> str:
    return text + '!'


def test_enum_strenum_interop() -> None:
    c: enum_strenum_interop__Color = enum_strenum_interop__Color.RED
    assert c.value == 'my_red'
    assert c.name == 'RED'
    assert c == 'my_red'
    assert c != 'my_green'
    assert c + '-tail' == 'my_red-tail'
    assert shout(enum_strenum_interop__Color.GREEN) == 'my_green!'
    assert isinstance(c, str)
    assert isinstance(enum_strenum_interop__Color.GREEN, str)
    assert c == 'my_red'
    assert c.value == 'my_red'
    boxed: object = enum_strenum_interop__Color.RED
    boxed_is_str: bool = isinstance(boxed, str)
    assert boxed_is_str


# ---- enum_auto ----

class enum_auto__Color(Enum):
    RED = auto()
    GREEN = auto()
    BLUE = auto()


class enum_auto__Priority(IntEnum):
    LOW = auto()
    MED = auto()
    HIGH = 100
    HIGHER = auto()


class enum_auto__Shade(StrEnum):
    LIGHT = auto()
    DARK = auto()


def test_enum_auto() -> None:
    assert enum_auto__Color.RED.value == 1
    assert enum_auto__Color.GREEN.value == 2
    assert enum_auto__Color.BLUE.value == 3
    assert enum_auto__Priority.LOW.value == 1
    assert enum_auto__Priority.MED.value == 2
    assert enum_auto__Priority.HIGH.value == 100
    assert enum_auto__Priority.HIGHER.value == 101
    assert enum_auto__Shade.LIGHT.value == 'light'
    assert enum_auto__Shade.DARK.value == 'dark'
    assert enum_auto__Shade.LIGHT.name == 'LIGHT'


# ---- enum_class_iteration ----

class enum_class_iteration__Key(IntEnum):
    UP = 1
    DOWN = 2
    LEFT = 3
    RIGHT = 4


class enum_class_iteration__Shade(StrEnum):
    LIGHT = 'light'
    DARK = 'dark'


def test_enum_class_iteration() -> None:
    # Plain for-loop over the CLASS (not an instance), declaration order.
    names: list[str] = []
    for item in enum_class_iteration__Key:
        names.append(item.name)
    assert names == ['UP', 'DOWN', 'LEFT', 'RIGHT']

    values: list[int] = []
    for item in enum_class_iteration__Key:
        values.append(item.value)
    assert values == [1, 2, 3, 4]

    # List comprehension over the class.
    doubled = [item.value * 2 for item in enum_class_iteration__Key]
    assert doubled == [2, 4, 6, 8]

    # Dict comprehension over the class -- a real game's real motivating shape
    # (presentation_host_node.py's `_ALL_KEYS = {item.value: item for item in Key}`).
    by_value: dict[int, enum_class_iteration__Key] = {item.value: item for item in enum_class_iteration__Key}
    assert len(by_value) == 4
    assert by_value[1] == enum_class_iteration__Key.UP
    assert by_value[4] == enum_class_iteration__Key.RIGHT

    # A generator-expression-shaped comprehension over the class too.
    total = sum(item.value for item in enum_class_iteration__Key)
    assert total == 10

    # StrEnum iteration, same declaration-order/member-identity guarantees.
    shade_names: list[str] = []
    for shade in enum_class_iteration__Shade:
        shade_names.append(shade.name)
    assert shade_names == ['LIGHT', 'DARK']
    shade_values = [shade.value for shade in enum_class_iteration__Shade]
    assert shade_values == ['light', 'dark']

    # A plain (non-IntEnum/StrEnum) Enum class iterates too.
    color_names: list[str] = []
    for color in enum_auto__Color:
        color_names.append(color.name)
    assert color_names == ['RED', 'GREEN', 'BLUE']


# ---- enum_class_builtins ----
# `list(SomeEnum)`/`tuple(SomeEnum)`/`sorted(SomeEnum, ...)`/`reversed(SomeEnum)` -- SomeEnum the
# CLASS itself (known-gaps.md #9's other half: test_enum_class_iteration above already covers
# `for`/comprehension over the class). Reuses enum_class_iteration__Key/Shade and enum_auto__Color
# from just above -- same declaration order guarantees.


def test_enum_class_builtins() -> None:
    # list(SomeEnum) -- IntEnum, StrEnum, and a plain Enum.
    key_list: list[enum_class_iteration__Key] = list(enum_class_iteration__Key)
    assert key_list == [
        enum_class_iteration__Key.UP,
        enum_class_iteration__Key.DOWN,
        enum_class_iteration__Key.LEFT,
        enum_class_iteration__Key.RIGHT,
    ]
    shade_list: list[enum_class_iteration__Shade] = list(enum_class_iteration__Shade)
    assert shade_list == [enum_class_iteration__Shade.LIGHT, enum_class_iteration__Shade.DARK]
    color_list: list[enum_auto__Color] = list(enum_auto__Color)
    assert color_list == [enum_auto__Color.RED, enum_auto__Color.GREEN, enum_auto__Color.BLUE]

    # tuple(SomeEnum).
    key_tuple: tuple[enum_class_iteration__Key, enum_class_iteration__Key, enum_class_iteration__Key,
                      enum_class_iteration__Key] = tuple(enum_class_iteration__Key)
    assert key_tuple == (
        enum_class_iteration__Key.UP,
        enum_class_iteration__Key.DOWN,
        enum_class_iteration__Key.LEFT,
        enum_class_iteration__Key.RIGHT,
    )
    color_tuple: tuple[enum_auto__Color, enum_auto__Color, enum_auto__Color] = tuple(enum_auto__Color)
    assert color_tuple == (enum_auto__Color.RED, enum_auto__Color.GREEN, enum_auto__Color.BLUE)

    # sorted(SomeEnum), bare -- IntEnum/StrEnum order by their own int/str value.
    assert sorted(enum_class_iteration__Key) == key_list
    assert sorted(enum_class_iteration__Shade) == [
        enum_class_iteration__Shade.DARK,
        enum_class_iteration__Shade.LIGHT,
    ]

    # sorted(SomeEnum, key=...) -- descending by value via a key function.
    by_value_desc = sorted(enum_class_iteration__Key, key=lambda k: -k.value)
    assert by_value_desc == [
        enum_class_iteration__Key.RIGHT,
        enum_class_iteration__Key.LEFT,
        enum_class_iteration__Key.DOWN,
        enum_class_iteration__Key.UP,
    ]

    # sorted(SomeEnum, reverse=True).
    assert sorted(enum_class_iteration__Key, reverse=True) == [
        enum_class_iteration__Key.RIGHT,
        enum_class_iteration__Key.LEFT,
        enum_class_iteration__Key.DOWN,
        enum_class_iteration__Key.UP,
    ]

    # sorted(SomeEnum, key=..., reverse=True) together.
    assert sorted(enum_class_iteration__Key, key=lambda k: k.value, reverse=True) == [
        enum_class_iteration__Key.RIGHT,
        enum_class_iteration__Key.LEFT,
        enum_class_iteration__Key.DOWN,
        enum_class_iteration__Key.UP,
    ]

    # Note: sorted(SomeEnum, key=...) is deliberately not exercised here for a plain (non-Int/
    # StrEnum) Enum like enum_auto__Color -- list[T].sort()'s compiled `if (key): ... else:
    # std::stable_sort(..., PythonLess{})` (natpy_stdlib/builtins.py) instantiates BOTH branches
    # unconditionally regardless of which one actually runs, so it requires T to support the
    # default comparator even when a key makes that branch dead code at runtime -- a plain Enum's
    # struct has no such default ordering (only IntEnum/StrEnum do, matching real Python), so this
    # one shape still doesn't compile. Separate, pre-existing `list[T].sort()` limitation, out of
    # this task's enum-class-argument-recognition scope.

    # reversed(SomeEnum) -- real CPython's reversed() returns an iterator, not a list, so every
    # comparison goes through list(...) for a real element-wise equality check.
    assert list(reversed(enum_class_iteration__Key)) == [
        enum_class_iteration__Key.RIGHT,
        enum_class_iteration__Key.LEFT,
        enum_class_iteration__Key.DOWN,
        enum_class_iteration__Key.UP,
    ]
    assert list(reversed(enum_class_iteration__Shade)) == [
        enum_class_iteration__Shade.DARK,
        enum_class_iteration__Shade.LIGHT,
    ]
    assert list(reversed(enum_auto__Color)) == [enum_auto__Color.BLUE, enum_auto__Color.GREEN, enum_auto__Color.RED]


# ---- enum_kind_parameter ----
# A bare `Enum`/`IntEnum`/`StrEnum` parameter annotation (value-vs-reference.md §7):
# the parameter accepts any enum class of that kind, lowering to a C++ template
# bounded by the kind rather than to a boxed common base.


class enum_kind_parameter__Mode(StrEnum):
    M0 = auto()
    M1 = auto()


class enum_kind_parameter__Kind(IntEnum):
    K0 = auto()
    K1 = auto()


class enum_kind_parameter__Sym(Enum):
    S0 = auto()


def enum_kind_parameter__value_of(v: StrEnum) -> str:
    return v.value


def enum_kind_parameter__name_of(v: enum_kind_parameter__Kind) -> str:
    # `.name` needs the concrete class: a bare `IntEnum` erases to `int`, so
    # which enum a value came from is not knowable at runtime.
    return v.name


def enum_kind_parameter__any_name(v: Enum) -> str:
    # A plain `Enum` bound is exact: IntEnum/StrEnum erase to int/str and keep
    # no runtime identity, so `.name` would not exist on them here.
    return v.name


def enum_kind_parameter__as_str(v: str) -> str:
    return v


def enum_kind_parameter__concat(v: StrEnum) -> str:
    return v + "-tail"


def enum_kind_parameter__bump(v: IntEnum) -> int:
    return int(v) + 1


def enum_kind_parameter__is_int(v: IntEnum) -> bool:
    return isinstance(v, int)


@final
class enum_kind_parameter__Sealed:
    # A @final class may take one: a member template cannot be virtual, so the
    # annotation is confined to shapes that never dispatch virtually.
    def shout(self, v: StrEnum) -> str:
        return v.value + "!"


class enum_kind_parameter__Static:
    @staticmethod
    def code(v: IntEnum) -> int:
        return int(v) * 10


def test_enum_kind_parameter() -> None:
    mode = enum_kind_parameter__Mode.M0
    kind = enum_kind_parameter__Kind.K0

    assert enum_kind_parameter__value_of(mode) == "m0"
    assert enum_kind_parameter__value_of(enum_kind_parameter__Mode.M1) == "m1"
    assert enum_kind_parameter__name_of(kind) == "K0"

    # A plain `Enum` bound admits only plain `Enum` classes: IntEnum/StrEnum
    # erase to int/str, so there is no `.name` on them to dispatch to.
    assert enum_kind_parameter__any_name(enum_kind_parameter__Sym.S0) == "S0"

    # A StrEnum member satisfies an ordinary `str` parameter too.
    assert enum_kind_parameter__as_str(mode) == "m0"

    # Keyword binding survives the desugar.
    assert enum_kind_parameter__value_of(v=enum_kind_parameter__Mode.M1) == "m1"

    # The implicit int/str conversion is available inside such a body.
    assert enum_kind_parameter__concat(mode) == "m0-tail"
    assert enum_kind_parameter__bump(enum_kind_parameter__Kind.K1) == 3
    assert enum_kind_parameter__is_int(kind)

    assert enum_kind_parameter__Sealed().shout(mode) == "m0!"
    assert enum_kind_parameter__Static.code(enum_kind_parameter__Kind.K1) == 20

    # int() on an IntEnum member, and .value's static type per kind.
    assert int(enum_kind_parameter__Kind.K1) == 2
    assert isinstance(enum_kind_parameter__Kind.K0.value, int)
    assert isinstance(enum_kind_parameter__Mode.M0.value, str)
    assert enum_kind_parameter__Sym.S0.value == 1
    assert isinstance(enum_kind_parameter__Sym.S0.value, int)


# ---- enum_erasure ----
# IntEnum/StrEnum erase to int/str (value-vs-reference.md §7): distinct types in
# the checker, with a one-way conversion, but no C++ type of their own.


class enum_erasure__MyInt(IntEnum):
    A0 = auto()
    A1 = auto()


class enum_erasure__MyStr(StrEnum):
    A0 = auto()
    A1 = auto()


class enum_erasure__Signed(IntEnum):
    NEG = -5
    ZERO = 0
    POS = 7


class enum_erasure__Alias(IntEnum):
    A = 1
    B = 1


def enum_erasure__spaced[T: StrEnum](e: T) -> str:
    return e.replace("a", "a-")


def test_enum_erasure() -> None:
    # An erased enum keys and fills ordinary containers, passing as its
    # underlying primitive.
    counts: dict[enum_erasure__MyInt, bool] = {}
    counts[enum_erasure__MyInt.A0] = True
    assert counts[enum_erasure__MyInt.A0]
    assert counts.get(enum_erasure__MyInt.A0)

    names: list[enum_erasure__MyStr] = [enum_erasure__MyStr.A0, enum_erasure__MyStr.A1]
    names[1] = enum_erasure__MyStr.A0
    r = enum_erasure__MyStr.A0
    r = names[1]
    assert r == enum_erasure__MyStr.A0

    # Because the value IS a str/int, every method of the underlying type works.
    assert enum_erasure__MyStr.A0.upper() == "A0"
    assert enum_erasure__MyStr.A0.startswith("a")
    assert enum_erasure__MyStr.A0.split(sep="0") == ["a", ""] and r.find("0", -1) == 1
    assert "-".join([part.upper() for part in r.split("0", maxsplit=1)]) == "A-"
    assert len(enum_erasure__MyStr.A0) == 2
    assert Priority.HIGH.bit_length() == 4
    assert enum_erasure__spaced(enum_erasure__MyStr.A0) == "a-0"

    # `.value` is the identity; `.name` needs the concrete class, which is known
    # statically here.
    assert enum_erasure__MyInt.A1.value == 2
    assert enum_erasure__MyInt.A1.name == "A1"
    assert enum_erasure__MyStr.A0.value == "a0"

    # str() matches CPython (IntEnum/StrEnum inherit int.__str__/str.__str__
    # since 3.11); repr() keeps the enum spelling.
    assert str(enum_erasure__MyInt.A1) == "2"
    assert str(enum_erasure__MyStr.A0) == "a0"
    assert repr(enum_erasure__MyInt.A0) == "<enum_erasure__MyInt.A0: 1>"

    # Negative member values, and CPython's alias rule (two names, one value ->
    # the first name wins).
    assert enum_erasure__Signed.NEG.value == -5
    assert enum_erasure__Signed.NEG.name == "NEG"
    assert [s.name for s in enum_erasure__Signed] == ["NEG", "ZERO", "POS"]
    assert [s.value for s in sorted(enum_erasure__Signed)] == [-5, 0, 7]
    assert enum_erasure__Alias.B.name == "A"
    assert enum_erasure__Alias.A == enum_erasure__Alias.B

    # Class-level views still work with no type behind them.
    assert len(list(enum_erasure__MyInt)) == 2
    assert sorted(enum_erasure__MyStr.__members__.keys()) == ["A0", "A1"]

    # isinstance against the underlying primitive is simply true -- no
    # divergence from CPython left for these two kinds.
    assert isinstance(enum_erasure__MyInt.A0, int)
    assert isinstance(enum_erasure__MyStr.A0, str)
    boxed: object = enum_erasure__MyStr.A0
    assert isinstance(boxed, str)


# ---- enum_construction_from_primitive ----
# `SomeIntEnum(expr)`/`SomeStrEnum(expr)` runtime construction/validation from
# an arbitrary primitive expression -- not a literal member access
# (`SomeEnum.MEMBER`, folded at compile time) and not an enum-member default
# argument (also compile-time-constant): a real call-syntax construction from
# a value only known at runtime, which must validate against the declared
# members and raise ValueError for an unrecognized one, matching real
# CPython's `IntEnum`/`StrEnum` construction.


class enum_construction_from_primitive__BlendMode(IntEnum):
    NONE = 0
    ADD = 1
    MOD = 2
    MUL = 3
    BLEND_PREMULTIPLIED = 4
    BLEND = 5


class enum_construction_from_primitive__Color(StrEnum):
    RED = 'red'
    GREEN = 'green'
    BLUE = 'blue'


def enum_construction_from_primitive__get_blend(raw: int) -> enum_construction_from_primitive__BlendMode:
    return enum_construction_from_primitive__BlendMode(raw)


def enum_construction_from_primitive__get_color(raw: str) -> enum_construction_from_primitive__Color:
    return enum_construction_from_primitive__Color(raw)


def test_enum_construction_from_primitive() -> None:
    # Valid-value construction from a genuinely runtime expression (a
    # function parameter, not a literal the compiler could fold), both
    # directly and through a bare-Name-callee wrapper function.
    b: enum_construction_from_primitive__BlendMode = enum_construction_from_primitive__BlendMode(2)
    assert b == enum_construction_from_primitive__BlendMode.MOD
    assert int(b) == 2
    assert enum_construction_from_primitive__get_blend(5) == enum_construction_from_primitive__BlendMode.BLEND
    assert enum_construction_from_primitive__get_blend(0) == enum_construction_from_primitive__BlendMode.NONE

    c: enum_construction_from_primitive__Color = enum_construction_from_primitive__Color('green')
    assert c == enum_construction_from_primitive__Color.GREEN
    assert str(c) == 'green'
    assert enum_construction_from_primitive__get_color('blue') == enum_construction_from_primitive__Color.BLUE

    # An unrecognized value raises ValueError, matching real CPython's
    # `IntEnum`/`StrEnum` construction -- not a silent fallback to a default.
    threw = False
    try:
        enum_construction_from_primitive__BlendMode(999)
    except ValueError:
        threw = True
    assert threw

    threw = False
    try:
        enum_construction_from_primitive__Color('purple')
    except ValueError:
        threw = True
    assert threw


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enum_intenum_arithmetic, test_enum_intenum_arithmetic.__name__)
    registry.add_test_method(test_enum_members_dict, test_enum_members_dict.__name__)
    registry.add_test_method(test_enum_mixed_values, test_enum_mixed_values.__name__)
    registry.add_test_method(test_enum_str_and_int_basics, test_enum_str_and_int_basics.__name__)
    registry.add_test_method(test_enum_strenum_interop, test_enum_strenum_interop.__name__)
    registry.add_test_method(test_enum_auto, test_enum_auto.__name__)
    registry.add_test_method(test_enum_class_iteration, test_enum_class_iteration.__name__)
    registry.add_test_method(test_enum_class_builtins, test_enum_class_builtins.__name__)
    registry.add_test_method(test_enum_kind_parameter, test_enum_kind_parameter.__name__)
    registry.add_test_method(test_enum_erasure, test_enum_erasure.__name__)
    registry.add_test_method(test_enum_construction_from_primitive, test_enum_construction_from_primitive.__name__)
