# natpy-test: kind=case expect=run
# summary: str.format(*args, **kwargs) placeholder basics -- explicit positional ("{0}",
#   "{0} {1}"), auto-numbered ("{} {}"), keyword ("{name}", including mixed with positional),
#   and literal "{{"/"}}" escapes. Format specs and {0.x}/{0[1]} field access are covered by
#   str_format_spec.py.
from __future__ import annotations
from test_registry import ITestRegistry


class Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def __repr__(self) -> str:
        return "Point(" + str(self.x) + ", " + str(self.y) + ")"


def test_single_placeholder() -> None:
    assert "hello {0}".format("world") == "hello world"


def test_two_placeholders() -> None:
    assert "{0} + {1} = {2}".format(1, 2, 3) == "1 + 2 = 3"


def test_repeated_placeholder() -> None:
    assert "{0}-{0}".format("x") == "x-x"


def test_reordered_placeholders() -> None:
    assert "{1} before {0}".format("a", "b") == "b before a"


def test_auto_numbered_placeholders() -> None:
    assert "{} and {}".format("a", "b") == "a and b"


def test_escaped_braces() -> None:
    assert "{{literal}} {0}".format("x") == "{literal} x"


def test_format_with_object_arg() -> None:
    p: Point = Point(3, 4)
    assert "point={0}".format(p) == "point=Point(3, 4)"


def test_format_with_int_and_float() -> None:
    assert "n={0} f={1}".format(5, 2.5) == "n=5 f=2.5"


def test_single_keyword_placeholder() -> None:
    assert "hello {name}".format(name="world") == "hello world"


def test_two_keyword_placeholders() -> None:
    assert "{a} + {b} = 3".format(a=1, b=2) == "1 + 2 = 3"


def test_repeated_keyword_placeholder() -> None:
    assert "{x}-{x}".format(x="y") == "y-y"


def test_mixed_positional_and_keyword_placeholders() -> None:
    assert "{0} {name}".format("hi", name="world") == "hi world"


def test_mixed_auto_and_keyword_placeholders() -> None:
    assert "{} said {name}".format("she", name="hello") == "she said hello"


def test_keyword_placeholder_with_object_arg() -> None:
    p: Point = Point(3, 4)
    assert "point={p}".format(p=p) == "point=Point(3, 4)"


def test_keyword_placeholder_missing_raises_key_error() -> None:
    raised: bool = False
    try:
        "hello {name}".format()
    except KeyError:
        raised = True
    assert raised


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_single_placeholder, test_single_placeholder.__name__)
    registry.add_test_method(test_two_placeholders, test_two_placeholders.__name__)
    registry.add_test_method(test_repeated_placeholder, test_repeated_placeholder.__name__)
    registry.add_test_method(test_reordered_placeholders, test_reordered_placeholders.__name__)
    registry.add_test_method(test_auto_numbered_placeholders, test_auto_numbered_placeholders.__name__)
    registry.add_test_method(test_escaped_braces, test_escaped_braces.__name__)
    registry.add_test_method(test_format_with_object_arg, test_format_with_object_arg.__name__)
    registry.add_test_method(test_format_with_int_and_float, test_format_with_int_and_float.__name__)
    registry.add_test_method(test_single_keyword_placeholder, test_single_keyword_placeholder.__name__)
    registry.add_test_method(test_two_keyword_placeholders, test_two_keyword_placeholders.__name__)
    registry.add_test_method(test_repeated_keyword_placeholder, test_repeated_keyword_placeholder.__name__)
    registry.add_test_method(
        test_mixed_positional_and_keyword_placeholders, test_mixed_positional_and_keyword_placeholders.__name__
    )
    registry.add_test_method(
        test_mixed_auto_and_keyword_placeholders, test_mixed_auto_and_keyword_placeholders.__name__
    )
    registry.add_test_method(
        test_keyword_placeholder_with_object_arg, test_keyword_placeholder_with_object_arg.__name__
    )
    registry.add_test_method(
        test_keyword_placeholder_missing_raises_key_error, test_keyword_placeholder_missing_raises_key_error.__name__
    )
