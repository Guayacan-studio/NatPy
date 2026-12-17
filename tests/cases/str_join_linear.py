# natpy-test: kind=case expect=run
# summary: str.join builds its result in one pass (linear in the output) and keeps the codepoint count right; the
#   old `result + sep + part` loop copied the whole accumulated string for every part, which made joining the lines of a
#   100 KB file cost hundreds of MB of copying; str + str takes the result's length from its operands
# exercises: 02-runtime-library/strings.md
from __future__ import annotations
from test_registry import ITestRegistry


def test_join_basic_shapes() -> None:
    assert ",".join([]) == ""
    assert ",".join(["a"]) == "a"
    assert ",".join(["a", "b"]) == "a,b"
    assert "".join(["a", "b", "c"]) == "abc"
    assert ", ".join(["x", "", "y", ""]) == "x, , y, "
    assert "-".join(("p", "q", "r")) == "p-q-r"


def test_join_over_a_generator_and_a_set_of_one() -> None:
    assert "+".join(str(i) for i in range(5)) == "0+1+2+3+4"
    assert "+".join({"only"}) == "only"


def test_join_counts_codepoints_not_bytes() -> None:
    joined = "·".join(["ñandú", "中文", "😀", ""])
    assert joined == "ñandú·中文·😀·"
    assert len(joined) == 5 + 1 + 2 + 1 + 1 + 1
    assert joined[6:8] == "中文"
    assert joined[-1] == "·"
    assert len("é".join(["a", "b", "c"])) == 5


def test_a_hundred_thousand_parts_join_in_one_pass() -> None:
    # Quadratic copying of the accumulated string would be tens of GB here
    parts = ["0123456789"] * 100000
    joined = "\n".join(parts)
    assert len(joined) == 100000 * 10 + 99999
    assert joined.count("\n") == 99999
    assert joined[-10:] == "0123456789"


def test_add_keeps_the_length() -> None:
    a = "ñandú"
    b = "中文😀"
    c = a + b
    assert len(c) == 5 + 3
    assert c[5] == "中"
    assert len("" + a) == 5
    assert len(a + "") == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_join_basic_shapes, test_join_basic_shapes.__name__)
    registry.add_test_method(test_join_over_a_generator_and_a_set_of_one, test_join_over_a_generator_and_a_set_of_one.__name__)
    registry.add_test_method(test_join_counts_codepoints_not_bytes, test_join_counts_codepoints_not_bytes.__name__)
    registry.add_test_method(test_a_hundred_thousand_parts_join_in_one_pass, test_a_hundred_thousand_parts_join_in_one_pass.__name__)
    registry.add_test_method(test_add_keeps_the_length, test_add_keeps_the_length.__name__)
