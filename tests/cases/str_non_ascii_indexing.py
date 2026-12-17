# natpy-test: kind=case expect=run
# summary: indexing and slicing a long non-ASCII `str` returns the right codepoints at every position (1- to 4-byte codepoints mixed) and stays fast -- a 200k-codepoint string is indexed and sliced 200k times
# exercises: 02-runtime-library/strings.md

from __future__ import annotations
from test_registry import ITestRegistry

PIECES: list[str] = ["a", "é", "€", "😀", "z", "Ж"]


def expected(start: int, stop: int) -> str:
    out = ""
    for i in range(start, stop):
        out += PIECES[i % 6]
    return out


def build(n: int) -> str:
    return "".join(PIECES) * (n // 6)


def test_every_index_matches() -> None:
    text = build(199998)
    assert len(text) == 199998
    for i in range(len(text)):
        assert text[i] == PIECES[i % 6]
    assert text[-1] == PIECES[(199998 - 1) % 6]
    assert text[-199998] == PIECES[0]
    assert text[-65] == PIECES[(199998 - 65) % 6]


def test_slices_match() -> None:
    text = build(199998)
    for i in range(0, 199000, 997):
        assert text[i : i + 5] == expected(i, i + 5)
        assert text[i : i + 130] == expected(i, i + 130)
    assert text[63:65] == expected(63, 65)
    assert text[64:128] == expected(64, 128)
    assert text[:3] == expected(0, 3)
    assert text[199990:] == expected(199990, 199998)
    assert text[-4:] == expected(199994, 199998)
    assert text[5:5] == ""
    assert text[10:5] == ""
    assert len(text[100:199900]) == 199800
    assert text[::50000] == PIECES[0] + PIECES[50000 % 6] + PIECES[100000 % 6] + PIECES[150000 % 6]
    assert text[199997:199990:-3] == PIECES[199997 % 6] + PIECES[199994 % 6] + PIECES[199991 % 6]
    reversed_text = text[::-1]
    assert len(reversed_text) == 199998
    assert reversed_text[0] == PIECES[199997 % 6]


def test_slice_results_are_strings_with_their_own_length() -> None:
    text = build(996)
    piece = text[100:700]
    assert len(piece) == 600
    assert piece[0] == PIECES[100 % 6]
    assert piece[599] == PIECES[699 % 6]
    assert piece[-1] == PIECES[699 % 6]
    assert piece + "x" == expected(100, 700) + "x"
    assert piece[10:20] == expected(110, 120)


def test_short_strings_and_boundaries() -> None:
    short = "café €😀"
    assert [short[i] for i in range(len(short))] == ["c", "a", "f", "é", " ", "€", "😀"]
    assert short[3:6] == "é €"
    assert short[-1] == "😀"
    caught = False
    try:
        short[7]
    except IndexError:
        caught = True
    assert caught
    big = build(300)
    caught = False
    try:
        big[300]
    except IndexError:
        caught = True
    assert caught
    assert big[299] == PIECES[299 % 6]


def test_index_and_find_on_long_text() -> None:
    text = build(1200)
    needle = expected(2, 5)
    assert text.find(needle) == 2
    assert text[text.find(needle) : text.find(needle) + 3] == needle
    assert text.count("z") == 200


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_every_index_matches, test_every_index_matches.__name__)
    registry.add_test_method(test_slices_match, test_slices_match.__name__)
    registry.add_test_method(test_slice_results_are_strings_with_their_own_length, test_slice_results_are_strings_with_their_own_length.__name__)
    registry.add_test_method(test_short_strings_and_boundaries, test_short_strings_and_boundaries.__name__)
    registry.add_test_method(test_index_and_find_on_long_text, test_index_and_find_on_long_text.__name__)
