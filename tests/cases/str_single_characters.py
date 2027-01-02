# natpy-test: kind=case expect=run
# summary: strings of one character from every expression that gives one (an index, an iteration, a slice, split, strip,
#   partition, chr, str of a digit): equal, hashed and ordered alike whatever gave them, NUL and the characters of more
#   than one byte included, and asked for first by several threads at once
# exercises: 02-runtime-library/strings.md
from __future__ import annotations

import threading
from functools import partial

from test_registry import ITestRegistry


def test_every_ascii_character() -> None:
    text = "".join([chr(i) for i in range(128)])
    assert len(text) == 128
    seen: dict[str, int] = {}
    for i, c in enumerate(text):
        assert len(c) == 1 and ord(c) == i and c == chr(i) and c == text[i] and c == text[i - 128] and c == text[i : i + 1]
        assert hash(c) == hash(text[i])
        seen[c] = i
    assert len(seen) == 128
    for i in range(128):
        assert seen[text[i]] == i
    assert "".join([c for c in text]) == text and "".join(list(text)) == text
    assert "".join(reversed("a\0b")) == "b\0a"
    print([c for c in text[:40]])


def test_pieces_of_one_character() -> None:
    assert "a b  c dd".split(" ") == ["a", "b", "", "c", "dd"]
    assert "a b c".split() == ["a", "b", "c"]
    assert " x ".strip() == "x" and "x ".rstrip() == "x" and " x".lstrip() == "x" and "x".strip() == "x"
    assert "k=v".partition("=") == ("k", "=", "v") and "k=v".rpartition("=") == ("k", "=", "v")
    assert "hello"[1:2] == "e" and "hello"[4:] == "o" and "hello"[::4] == "ho" and "hello"[3:1:-2] == "l"
    assert "hello"[2:2] == "" and "hello"[9:10] == ""
    assert [str(i) for i in range(-2, 12)] == ["-2", "-1", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11"]


def test_characters_of_more_bytes() -> None:
    text = "aé√😀z"
    assert [c for c in text] == ["a", "é", "√", "😀", "z"]
    assert text[0] == "a" and text[1] == "é" and text[-2] == "😀" and text[4:] == "z" and text[1:2] == "é"
    assert [chr(ord(c)) for c in text] == list(text)
    assert [ord(c) for c in "\x7f\x80\xff"] == [127, 128, 255]
    assert "".join(reversed(text)) == "z😀√éa"


def test_out_of_range() -> None:
    for i in (3, -4):
        try:
            print("abc"[i])
            assert False
        except IndexError as e:
            assert str(e) == "string index out of range"


def test_threads() -> None:
    counts: list[int] = [0] * 4

    def count(at: int) -> None:
        n = 0
        for c in "the quick brown fox jumps over the lazy dog" * 20:
            if c == "o" or c == chr(117):
                n += 1
        counts[at] = n

    threads = [threading.Thread(target=partial(count, i)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert counts == [120] * 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_threads, test_threads.__name__)
    registry.add_test_method(test_every_ascii_character, test_every_ascii_character.__name__)
    registry.add_test_method(test_pieces_of_one_character, test_pieces_of_one_character.__name__)
    registry.add_test_method(test_characters_of_more_bytes, test_characters_of_more_bytes.__name__)
    registry.add_test_method(test_out_of_range, test_out_of_range.__name__)
