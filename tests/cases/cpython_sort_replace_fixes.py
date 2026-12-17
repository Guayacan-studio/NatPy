# natpy-test: kind=case expect=run
# summary: list.sort(reverse=True) keeps equal elements in their original order; str.replace with count 0 changes nothing
# exercises: 02-runtime-library/collections.md
from __future__ import annotations
from test_registry import ITestRegistry


class Card:
    rank: int
    tag: str

    def __init__(self, rank: int, tag: str) -> None:
        self.rank = rank
        self.tag = tag


def rank_of(c: Card) -> int:
    return c.rank


def test_sort_reverse_is_stable() -> None:
    cards = [Card(1, "a"), Card(2, "b"), Card(1, "c"), Card(2, "d"), Card(3, "e"), Card(1, "f")]
    cards.sort(key=rank_of, reverse=True)
    assert "".join([c.tag for c in cards]) == "ebdacf"
    cards.sort(key=rank_of)
    assert "".join([c.tag for c in cards]) == "acfbde"
    pairs = [(1, 9), (1, 8), (0, 7)]
    pairs.sort(key=lambda p: p[0], reverse=True)
    assert pairs == [(1, 9), (1, 8), (0, 7)]
    nums = [3, 1, 2, 3, 1]
    nums.sort(reverse=True)
    assert nums == [3, 3, 2, 1, 1]
    words = ["bb", "a", "cc", "d"]
    words.sort(key=len, reverse=True)
    assert words == ["bb", "cc", "a", "d"]


def test_replace_count_zero() -> None:
    assert "abc".replace("", "-", 0) == "abc"
    assert "abc".replace("b", "-", 0) == "abc"
    assert "abc".replace("", "-", 1) == "-abc"
    assert "abc".replace("", "-", 2) == "-a-bc"
    assert "abc".replace("", "-") == "-a-b-c-"
    assert "aaa".replace("a", "b", 2) == "bba"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sort_reverse_is_stable, test_sort_reverse_is_stable.__name__)
    registry.add_test_method(test_replace_count_zero, test_replace_count_zero.__name__)
