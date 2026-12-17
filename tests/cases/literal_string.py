# natpy-test: kind=case expect=run
# summary: typing.LiteralString (PEP 675) call-site acceptance: a plain string
#   literal, string concatenation of literals, and an f-string of only literals
#   all bind to a LiteralString-typed parameter -- and the parameter's body
#   reads the value as an ordinary str, since LiteralString has no distinct
#   runtime representation (literal-string.md). Repetition ("x" * 3) is PEP
#   675-literal too but untestable here: str has no __mul__ in NatPy's stdlib
#   yet, unrelated to this feature (see checker.cpp's is_literal_string_expr).
# exercises: 03-semantics/literal-string.md
from __future__ import annotations
from typing import LiteralString
from test_registry import ITestRegistry

def accept(msg: LiteralString) -> str:
    # msg is plain str inside the body -- no special lowering.
    return msg.upper()


def test_plain_literal() -> None:
    assert accept("hello") == "HELLO"


def test_concatenation_of_literals() -> None:
    assert accept("hello, " + "world") == "HELLO, WORLD"


def test_fstring_of_only_literals() -> None:
    assert accept(f"a{'b'}c") == "ABC"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_plain_literal, test_plain_literal.__name__)
    registry.add_test_method(test_concatenation_of_literals, test_concatenation_of_literals.__name__)
    registry.add_test_method(test_fstring_of_only_literals, test_fstring_of_only_literals.__name__)
