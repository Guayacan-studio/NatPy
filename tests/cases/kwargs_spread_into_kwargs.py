# natpy-test: kind=case expect=run
# summary: a call-site `**mapping` spread is merged into the callee's `**kwargs` collection -- alone, mixed
#   with named keywords and other spreads (every entry kept), forwarded from one
#   `**kwargs` to another, and into `str.format` -- instead of being dropped.
# exercises: docs/03-semantics/functions-and-calls.md §8 (variadic parameters), docs/02-runtime-library/strings.md §8

from __future__ import annotations

from test_registry import ITestRegistry


def kwargs_spread__count(**kw: object) -> int:
    return len(kw)


def kwargs_spread__join(**kw: int) -> str:
    keys: list[str] = sorted(kw.keys())
    out: str = ""
    for key in keys:
        out += key + "=" + str(kw[key]) + ";"

    return out


def kwargs_spread__forward(**kwargs: int) -> str:
    return kwargs_spread__join(**kwargs)


def kwargs_spread__render(msg: str, **kwargs: object) -> str:
    return msg.format(**kwargs)


def test_spread_alone() -> None:
    opts: dict[str, object] = {"a": 1, "b": 2, "c": 3}
    assert kwargs_spread__count(**opts) == 3
    empty: dict[str, object] = {}
    assert kwargs_spread__count(**empty) == 0


def test_spread_mixed_with_named_keywords() -> None:
    opts: dict[str, int] = {"x": 1, "y": 2}
    assert kwargs_spread__join(**opts, z=3) == "x=1;y=2;z=3;"
    assert kwargs_spread__join(a=0, **opts) == "a=0;x=1;y=2;"


def test_two_spreads() -> None:
    first: dict[str, int] = {"k": 1, "m": 2}
    second: dict[str, int] = {"n": 9}
    assert kwargs_spread__join(**first, **second) == "k=1;m=2;n=9;"


def test_forwarded_from_another_kwargs() -> None:
    assert kwargs_spread__forward(p=4, q=5) == "p=4;q=5;"
    assert kwargs_spread__forward() == ""


def test_spread_into_str_format() -> None:
    assert kwargs_spread__render("hello {name}", name="bob") == "hello bob"
    assert kwargs_spread__render("{a}+{b}", a=1, b=2) == "1+2"
    assert kwargs_spread__render("plain") == "plain"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_spread_alone, test_spread_alone.__name__)
    registry.add_test_method(test_spread_mixed_with_named_keywords, test_spread_mixed_with_named_keywords.__name__)
    registry.add_test_method(test_two_spreads, test_two_spreads.__name__)
    registry.add_test_method(test_forwarded_from_another_kwargs, test_forwarded_from_another_kwargs.__name__)
    registry.add_test_method(test_spread_into_str_format, test_spread_into_str_format.__name__)
