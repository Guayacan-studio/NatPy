# natpy-test: kind=case expect=run
# summary: module-level comprehensions, parameter defaults and class-variable defaults whose element holds an
#   evaluation-order lambda or another comprehension -- a call with several computed arguments, a power, a nested
#   generator -- read the outer loop variables from inside a nested lambda. A default's outermost lambdas lose their
#   capture-default; the lambdas nested in their bodies keep theirs (strip_capture_default, src/codegen/cpp_text.h).
# exercises: 03-semantics/modules.md, 03-semantics/control-flow.md, 03-semantics/functions-and-calls.md
from __future__ import annotations
from dataclasses import dataclass
from functools import partial
from typing import Callable, Final

from test_registry import ITestRegistry


@dataclass
class Spec:
    kind: str
    depth: float
    color: str


def color_of(depth: float, index: int) -> str:
    return f"{depth}:{index}"


DEPTHS: Final[tuple[float, ...]] = (1.0, 2.0, 4.0)
SPECS: Final[tuple[Spec, ...]] = tuple(
    Spec(kind="chest", depth=depth, color=color_of(depth, index)) for index, depth in enumerate(DEPTHS)
)
STEP: Final = 2.0
HARDNESS: Final[tuple[float, ...]] = tuple(1.0 / STEP ** float(layer) for layer in range(4))
TABLE: Final[list[list[int]]] = [[row * 10 + column for column in range(row + 1)] for row in range(3)]
LABELS: Final[dict[str, str]] = {f"k{index}": color_of(float(index), index * 2) for index in range(3)}


def scaled(base: float, by: float) -> float:
    return base * by


SCALE: Final[Callable[[float], float]] = partial(scaled, sum(STEP ** float(layer) for layer in range(3)))


def weights(values: tuple[float, ...] = tuple(1.0 / STEP ** float(layer) for layer in range(3))) -> float:
    return sum(values)


class Palette:
    shades: list[str] = [color_of(STEP ** float(layer), layer) for layer in range(2)]


def test_a_call_with_computed_arguments_reads_the_loop_variables() -> None:
    assert len(SPECS) == 3
    assert SPECS[0].color == "1.0:0"
    assert SPECS[2].color == "4.0:2"
    assert SPECS[1].depth == 2.0


def test_a_power_reads_the_loop_variable() -> None:
    assert HARDNESS == (1.0, 0.5, 0.25, 0.125)


def test_a_nested_comprehension_reads_the_outer_variable() -> None:
    assert TABLE == [[0], [10, 11], [20, 21, 22]]


def test_a_dict_comprehension_reads_the_loop_variable() -> None:
    assert LABELS["k0"] == "0.0:0"
    assert LABELS["k2"] == "2.0:4"


def test_a_partial_binds_a_comprehension_over_the_loop_variable() -> None:
    assert SCALE(2.0) == 14.0


def test_a_parameter_default_reads_the_loop_variable() -> None:
    assert weights() == 1.75
    assert weights((1.0,)) == 1.0


def test_a_class_variable_default_reads_the_loop_variable() -> None:
    assert Palette.shades == ["1.0:0", "2.0:1"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_a_call_with_computed_arguments_reads_the_loop_variables,
        test_a_call_with_computed_arguments_reads_the_loop_variables.__name__,
    )
    registry.add_test_method(test_a_power_reads_the_loop_variable, test_a_power_reads_the_loop_variable.__name__)
    registry.add_test_method(
        test_a_nested_comprehension_reads_the_outer_variable,
        test_a_nested_comprehension_reads_the_outer_variable.__name__,
    )
    registry.add_test_method(
        test_a_dict_comprehension_reads_the_loop_variable, test_a_dict_comprehension_reads_the_loop_variable.__name__
    )
    registry.add_test_method(
        test_a_partial_binds_a_comprehension_over_the_loop_variable,
        test_a_partial_binds_a_comprehension_over_the_loop_variable.__name__,
    )
    registry.add_test_method(
        test_a_parameter_default_reads_the_loop_variable, test_a_parameter_default_reads_the_loop_variable.__name__
    )
    registry.add_test_method(
        test_a_class_variable_default_reads_the_loop_variable,
        test_a_class_variable_default_reads_the_loop_variable.__name__,
    )
