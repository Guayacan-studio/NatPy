# natpy-test: kind=case expect=run
# summary: keyword-only parameters (the `*` marker) -- the synthesized
#   presence-bitmask struct/bitfield lowering, exercised for free functions,
#   mixed positional+keyword-only signatures (including a required
#   keyword-only parameter after a defaulted ordinary one -- the ordering
#   C++ trailing default arguments alone cannot express), and an instance
#   method; overrides of keyword-only methods (concrete, abstract and
#   generic bases), called through base and derived references and through
#   `super()` with keywords
# exercises: 03-semantics/functions-and-calls.md's keyword-only-parameter
#   section; src/sema/binding.cpp (keyword-only params never positionally
#   fillable); src/codegen/emit_header.cpp/emit_source.cpp (struct/bitfield
#   lowering)

from __future__ import annotations
from abc import ABC, abstractmethod
from enum import Enum
from test_registry import ITestRegistry


class Mode(Enum):
    SLOW = 1
    FAST = 2


class Engine:
    # A keyword-only parameter whose default is an *enum member*
    # (`Mode.FAST`), assigned into a field. The synthesized "absent" branch
    # of the presence-bit ternary must spell the member, not an invalid `{}`.
    mode: Mode
    gear: int

    def __init__(self, *, mode: Mode = Mode.FAST, gear: int = 3) -> None:
        self.mode = mode
        self.gear = gear


def all_kwonly(*, a: int = 1, b: int = 2, c: int = 3) -> int:
    return a * 100 + b * 10 + c


# The specific ordering CPython allows and NatPy's earlier "kwonly is just a
# trailing default param" workaround could not: a *defaulted*
# positional-or-keyword parameter (`a`) followed by a *required*
# keyword-only parameter (`b`) -- illegal for ordinary C++ default
# arguments (defaults must be a trailing suffix), fine once `b` is bundled
# into its own order-independent struct instead.
def mixed_required_after_default(a: int = 1, *, b: str) -> str:
    return str(a) + b


def required_kwonly(x: int, *, y: int) -> int:
    return x + y


# A *defaulted* positional-or-keyword parameter (`b`) ahead of the `*`
# marker, with only defaulted keyword-only parameters after it. The tricky
# call shape is one that omits `b` AND passes no keyword-only argument:
# codegen must still fill `b`'s slot with its own C++ default so the
# trailing keyword-only bundle struct lands in the final argument position
# (regression: it used to shift left into `b`'s slot and fail to convert).
def mixed_all_defaulted(a: str, b: str = "bee", *, k1: str = "kay", k2: int = 0) -> str:
    return a + "|" + b + "|" + k1 + "|" + str(k2)


def many_kwonly(*, p1: int = 1, p2: int = 2, p3: int = 3, p4: int = 4, p5: int = 5) -> int:
    return p1 + p2 * 10 + p3 * 100 + p4 * 1000 + p5 * 10000


class Widget:
    factor: int

    def __init__(self, factor: int) -> None:
        self.factor = factor

    # `self` binding alongside the synthesized trailing struct parameter.
    def scale(self, x: int, *, offset: int = 0, extra: int = 1) -> int:
        return x * self.factor + offset + extra

    @staticmethod
    def make_zero(*, label: str = "zero") -> Widget:
        w = Widget(0)
        return w

    # Same shape as `mixed_all_defaulted`, as an instance method: a
    # defaulted positional-or-keyword parameter (`b`) ahead of `*`, only
    # defaulted keyword-only parameters after it.
    def blend(self, a: str, b: str = "bee", *, k1: str = "kay", k2: int = 0) -> str:
        return str(self.factor) + ":" + a + "|" + b + "|" + k1 + "|" + str(k2)


def test_all_kwonly_defaults() -> None:
    assert all_kwonly() == 123
    assert all_kwonly(a=9) == 923
    assert all_kwonly(b=9) == 193
    assert all_kwonly(c=9) == 129
    assert all_kwonly(a=9, b=9, c=9) == 999


def test_mixed_ordering() -> None:
    assert mixed_required_after_default(b="x") == "1x"
    assert mixed_required_after_default(5, b="y") == "5y"
    assert mixed_required_after_default(a=7, b="z") == "7z"


def test_required_kwonly() -> None:
    assert required_kwonly(3, y=4) == 7
    assert required_kwonly(x=3, y=4) == 7
    assert required_kwonly(y=4, x=3) == 7


def test_many_kwonly_combinations() -> None:
    # Verifies every *omitted* keyword-only parameter really gets its own
    # real default (not a zero-initialized/garbage value), across several
    # different provided/omitted combinations -- exercises more than one
    # bitfield bit meaningfully.
    assert many_kwonly() == 54321
    assert many_kwonly(p1=9) == 54329
    assert many_kwonly(p3=9) == 54921
    assert many_kwonly(p1=9, p5=9) == 94329
    assert many_kwonly(p2=0, p4=0) == 50301
    assert many_kwonly(p1=0, p2=0, p3=0, p4=0, p5=0) == 0
    assert many_kwonly(p1=9, p2=9, p3=9, p4=9, p5=9) == 99999


def test_kwonly_out_of_order() -> None:
    # Keyword-only arguments matched by name, not position -- calling in a
    # different order than declared must work.
    assert all_kwonly(c=7, a=1, b=2) == 127
    assert many_kwonly(p5=1, p1=2, p3=3) == 14322


def test_defaulted_positional_before_star() -> None:
    # Free function: omit `b`, pass no keyword-only arg -> `b` must be
    # "bee", `k1` "kay", `k2` 0.
    assert mixed_all_defaulted("x") == "x|bee|kay|0"
    # Omit `b`, pass one keyword-only arg.
    assert mixed_all_defaulted("x", k1="zed") == "x|bee|zed|0"
    # Pass `b` explicitly + a keyword-only arg.
    assert mixed_all_defaulted("x", "prov", k2=9) == "x|prov|kay|9"

    # Same three call forms through an instance method.
    g = Widget(2)
    assert g.blend("x") == "2:x|bee|kay|0"
    assert g.blend("x", k1="zed") == "2:x|bee|zed|0"
    assert g.blend("x", "prov", k2=9) == "2:x|prov|kay|9"


def test_method_kwonly() -> None:
    w = Widget(3)
    assert w.scale(10) == 31          # 10*3 + 0 + 1
    assert w.scale(10, offset=5) == 36
    assert w.scale(10, extra=2, offset=1) == 33
    assert w.scale(x=2, extra=0, offset=0) == 6

    z = Widget.make_zero(label="ignored")
    assert z.factor == 0


def test_kwonly_enum_member_default() -> None:
    e = Engine()
    assert e.mode == Mode.FAST
    assert e.gear == 3

    slow = Engine(mode=Mode.SLOW)
    assert slow.mode == Mode.SLOW
    assert slow.gear == 3

    geared = Engine(gear=5)
    assert geared.mode == Mode.FAST
    assert geared.gear == 5


class Runner:
    log: list[str]

    def __init__(self) -> None:
        self.log = []

    def run_frame(self, *, frames: int = 1, label: str = "base") -> int:
        self.log.append("Runner:" + label + ":" + str(frames))
        return frames


class FastRunner(Runner):
    def run_frame(self, *, frames: int = 1, label: str = "base") -> int:
        self.log.append("Fast:" + label)
        return super().run_frame(frames=frames * 2, label=label) + 1


class FastestRunner(FastRunner):
    def run_frame(self, *, frames: int = 1, label: str = "base") -> int:
        return super().run_frame(label="top", frames=frames) * 10


class Stepper(ABC):
    @abstractmethod
    def step(self, x: int, *, by: int = 1) -> int: ...


class DoubleStepper(Stepper):
    def step(self, x: int, *, by: int = 1) -> int:
        return x + 2 * by


class Cell[T]:
    def put(self, value: T, *, times: int = 1) -> str:
        return "Cell" + str(times)


class IntCell(Cell[int]):
    def put(self, value: int, *, times: int = 1) -> str:
        return "IntCell" + str(value) + ":" + super().put(value, times=times + 1)


class EchoCell[T](Cell[T]):
    def put(self, value: T, *, times: int = 1) -> str:
        return "Echo" + str(value) + ":" + super().put(value, times=times)


def test_kwonly_override() -> None:
    fast = FastRunner()
    assert fast.run_frame() == 3
    assert fast.run_frame(frames=4, label="d") == 9
    assert fast.log == ["Fast:base", "Runner:base:2", "Fast:d", "Runner:d:8"]

    as_base: Runner = FastRunner()
    assert as_base.run_frame(label="b") == 3
    assert as_base.run_frame(frames=5) == 11
    assert as_base.log == ["Fast:b", "Runner:b:2", "Fast:base", "Runner:base:10"]

    top: Runner = FastestRunner()
    assert top.run_frame(frames=3) == 70
    assert top.log == ["Fast:top", "Runner:top:6"]

    stepper: Stepper = DoubleStepper()
    assert stepper.step(1) == 3
    assert stepper.step(1, by=5) == 11
    assert DoubleStepper().step(0, by=2) == 4

    cell: Cell[int] = IntCell()
    assert cell.put(7) == "IntCell7:Cell2"
    assert cell.put(7, times=4) == "IntCell7:Cell5"
    echo: Cell[str] = EchoCell[str]()
    assert echo.put("a", times=3) == "Echoa:Cell3"
    assert EchoCell[str]().put("b") == "Echob:Cell1"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_kwonly_override, test_kwonly_override.__name__)
    registry.add_test_method(test_kwonly_enum_member_default, test_kwonly_enum_member_default.__name__)
    registry.add_test_method(test_all_kwonly_defaults, test_all_kwonly_defaults.__name__)
    registry.add_test_method(test_mixed_ordering, test_mixed_ordering.__name__)
    registry.add_test_method(test_required_kwonly, test_required_kwonly.__name__)
    registry.add_test_method(test_many_kwonly_combinations, test_many_kwonly_combinations.__name__)
    registry.add_test_method(test_kwonly_out_of_order, test_kwonly_out_of_order.__name__)
    registry.add_test_method(test_defaulted_positional_before_star, test_defaulted_positional_before_star.__name__)
    registry.add_test_method(test_method_kwonly, test_method_kwonly.__name__)
