# natpy-test: kind=case expect=run
# summary: PEP 750 t-strings -- `t"..."` evaluates to string.templatelib.Template (strings,
#   interpolations, values, iteration, +, repr), Interpolation fields (value, expression,
#   conversion, format_spec incl. nested {w} specs), convert(), direct Template(...) construction,
#   and single left-to-right evaluation of every interpolated expression.
from __future__ import annotations
from string.templatelib import Interpolation, Template, convert
from test_registry import ITestRegistry

_calls: list[int] = []


def tick(v: int) -> int:
    _calls.append(v)
    return v


def render(t: Template) -> str:
    out: str = ""
    for part in t:
        if isinstance(part, str):
            out = out + part
        elif isinstance(part, Interpolation):
            value: object | None = convert(part.value, part.conversion)
            out = out + format(value, part.format_spec)
    return out


def test_template_structure() -> None:
    x: int = 3
    name: str = "Bob"
    t: Template = t"Hello {name!r:>6} and {x}"
    assert repr(t) == (
        "Template(strings=('Hello ', ' and ', ''), interpolations=(Interpolation('Bob', 'name', 'r', '>6'), "
        "Interpolation(3, 'x', None, '')))"
    )
    assert t.strings == ("Hello ", " and ", "") and t.values == ("Bob", 3) and type(t).__name__ == "Template"
    i: Interpolation = t.interpolations[0]
    assert i.value == "Bob" and i.expression == "name" and i.conversion == "r" and i.format_spec == ">6"
    t2: Template = t"{x}"
    assert t2.strings == ("", "") and (t + t2).strings == ("Hello ", " and ", "", "")


def test_rendering_and_convert() -> None:
    x: float = 3.14159
    w: int = 10
    name: str = "é"
    assert t"{x:{w}}".interpolations[0].format_spec == "10"
    assert render(t"[{x:>{w}.2f}|{name!r}|{name!a}]") == "[      3.14|'é'|'\\xe9']"
    assert convert(5, "r") == "5" and convert("é", "a") == "'\\xe9'" and str(convert(5, None)) == "5"
    raised: bool = False
    try:
        convert(5, "x")
    except ValueError as e:
        raised = str(e) == "invalid conversion specifier: x"
    assert raised


def test_direct_construction_and_evaluation_order() -> None:
    built: Template = Template("a", "b", Interpolation(1, "one"), Interpolation(2, "two"))
    assert built.strings == ("ab", "", "") and built.values == (1, 2)
    _calls.clear()
    assert t"{tick(1)}-{tick(2)}".values == (1, 2) and _calls == [1, 2]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_template_structure, test_template_structure.__name__)
    registry.add_test_method(test_rendering_and_convert, test_rendering_and_convert.__name__)
    registry.add_test_method(
        test_direct_construction_and_evaluation_order, test_direct_construction_and_evaluation_order.__name__
    )
