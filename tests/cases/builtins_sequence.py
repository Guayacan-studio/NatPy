# natpy-test: kind=case expect=run
# summary: the Sequence[T]-based builtin functions (map/filter/sorted/zip/enumerate/...) plus name shadowing
# exercises: 05-stdlib/scope-triage.md, 05-stdlib/overview.md, 05-stdlib/builtins.md, 05-stdlib/module-resolution.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Sequence, Iterator, Callable, cast


# ---- builtins_sequence_functions ----

builtins_sequence_functions__nums: list[int] = [3, 1, 4, 1, 5, 9, 2, 6]


builtins_sequence_functions__nums_seq: Sequence[int] = builtins_sequence_functions__nums


ordered: list[int] = sorted(builtins_sequence_functions__nums_seq)


def test_builtins_sequence_functions() -> None:
    assert ordered[0] == 1
    assert ordered[1] == 1
    assert ordered[2] == 2
    assert ordered[len(ordered) - 1] == 9
    word: str = 'banana'
    word_chars: list[str] = []
    for wc in word:
        word_chars.append(wc)
    word_seq: Sequence[str] = word_chars
    ordered_chars: list[str] = sorted(word_seq)
    assert ordered_chars[0] == 'a'
    assert ordered_chars[len(ordered_chars) - 1] == 'n'
    unique_words: set[str] = {'pear', 'apple', 'kiwi'}
    unique_words_list: list[str] = []
    for w in unique_words:
        unique_words_list.append(w)
    unique_words_seq: Sequence[str] = unique_words_list
    ordered_words: list[str] = sorted(unique_words_seq)
    assert ordered_words[0] == 'apple'
    assert ordered_words[1] == 'kiwi'
    assert ordered_words[2] == 'pear'
    letters: list[str] = ['x', 'y', 'z']
    letters_seq: Sequence[str] = letters
    numbered: list[tuple[int, str]] = list(enumerate(letters_seq))
    letter_count: int = 0
    letter_index_sum: int = 0
    saw_first_letter: bool = False
    for pair in numbered:
        letter_count = letter_count + 1
        letter_index_sum = letter_index_sum + pair[0]
        if pair[0] == 0:
            saw_first_letter = pair[1] == 'x'
    assert letter_count == 3
    assert letter_index_sum == 0 + 1 + 2
    assert saw_first_letter
    greeting: str = 'hi'
    greeting_chars: list[str] = []
    for gc in greeting:
        greeting_chars.append(gc)
    greeting_seq: Sequence[str] = greeting_chars
    numbered_chars: list[tuple[int, str]] = list(enumerate(greeting_seq))
    numbered_chars_count: int = 0
    for _nc in numbered_chars:
        numbered_chars_count = numbered_chars_count + 1
    assert numbered_chars_count == 2
    names: list[str] = ['alice', 'bob']
    ages: list[int] = [30, 25]
    names_seq: Sequence[str] = names
    ages_seq: Sequence[int] = ages
    paired: list[tuple[str, int]] = list(zip(names_seq, ages_seq))
    zipped_count: int = 0
    age_total: int = 0
    for name_age in paired:
        zipped_count = zipped_count + 1
        age_total = age_total + name_age[1]
    assert zipped_count == 2
    assert age_total == 55
    short_list: list[int] = [1, 2]
    long_list: list[int] = [10, 20, 30, 40]
    short_seq: Sequence[int] = short_list
    long_seq: Sequence[int] = long_list
    uneven: list[tuple[int, int]] = list(zip(short_seq, long_seq))
    uneven_count: int = 0
    for _u in uneven:
        uneven_count = uneven_count + 1
    assert uneven_count == 2
    digits: list[int] = [1, 2, 3, 4]
    digits_seq: Sequence[int] = digits
    backwards: list[int] = []
    for d0 in reversed(digits_seq):
        backwards.append(d0)
    backwards_first: int = 0
    backwards_last: int = 0
    backwards_count: int = 0
    for d in backwards:
        if backwards_count == 0:
            backwards_first = d
        backwards_last = d
        backwards_count = backwards_count + 1
    assert backwards_count == 4
    assert backwards_first == 4
    assert backwards_last == 1
    phrase: str = 'abc'
    phrase_chars: list[str] = []
    for pc in phrase:
        phrase_chars.append(pc)
    phrase_seq: Sequence[str] = phrase_chars
    backwards_chars_list: list[str] = []
    for pc0 in reversed(phrase_seq):
        backwards_chars_list.append(pc0)
    backwards_chars: str = ''
    for ch in backwards_chars_list:
        backwards_chars = backwards_chars + ch
    assert backwards_chars == 'cba'


# ---- builtins_iter_and_reversed_str ----

def test_builtins_iter_and_reversed_str() -> None:
    nums: list[int] = [10, 20, 30]
    collected: list[int] = []
    for v in iter(nums):
        collected.append(v)
    assert len(collected) == 3
    assert collected[0] == 10
    assert collected[1] == 20
    assert collected[2] == 30

    # iter() on an Iterator[T] (not just an Iterable[T]) works too, since
    # every Iterator[T] here is itself Iterable (its __iter__ returns self).
    nums_iter: Iterator[int] = nums.__iter__()
    same_collected: list[int] = []
    for v in iter(nums_iter):
        same_collected.append(v)
    assert len(same_collected) == len(collected)
    assert same_collected[0] == collected[0]
    assert same_collected[1] == collected[1]
    assert same_collected[2] == collected[2]

    backwards: str = ''
    for ch in reversed('abc'):
        backwards = backwards + ch
    assert backwards == 'cba'

    empty_backwards: str = ''
    for ch in reversed(''):
        empty_backwards = empty_backwards + ch
    assert empty_backwards == ''

    # Non-ASCII: reversed() must walk whole codepoints, not bytes.
    unicode_backwards: str = ''
    for ch in reversed('héllo'):
        unicode_backwards = unicode_backwards + ch
    assert unicode_backwards == 'olléh'


# ---- builtins_sequence_functions_more ----

def is_positive(x: int) -> bool:
    return x > 0


def square(x: int) -> int:
    return x * x


builtins_sequence_functions_more__nums: list[int] = [-2, -1, 0, 1, 2, 3]


builtins_sequence_functions_more__nums_seq: Sequence[int] = builtins_sequence_functions_more__nums


square_fn: Callable[[int], int] = square


squares: list[int] = list(map(square_fn, builtins_sequence_functions_more__nums_seq))


def test_builtins_sequence_functions_more() -> None:
    squares_first: int = 0
    squares_last: int = 0
    squares_count: int = 0
    for sq in squares:
        if squares_count == 0:
            squares_first = sq
        squares_last = sq
        squares_count = squares_count + 1
    assert squares_count == 6
    assert squares_first == 4
    assert squares_last == 9
    positive_fn: Callable[[int], bool] = is_positive
    positives: list[int] = list(filter(positive_fn, builtins_sequence_functions_more__nums_seq))
    positives_count: int = 0
    positives_total: int = 0
    for p in positives:
        positives_count = positives_count + 1
        positives_total = positives_total + p
    assert positives_count == 3
    assert positives_total == 6
    uniques: set[int] = {5, 3, 8, 1, 8, 3}
    uniques_list: list[int] = []
    for v in uniques:
        uniques_list.append(v)
    uniques_seq: Sequence[int] = uniques_list
    assert sum(uniques_seq) == 17
    assert max(uniques_seq) == 8
    assert min(uniques_seq) == 1
    coords: tuple[int, int, int] = (7, 2, 9)
    coords_list: list[int] = []
    for c in coords:
        coords_list.append(cast(int, c))
    coords_seq: Sequence[int] = coords_list
    assert min(coords_seq) == 2
    assert max(coords_seq) == 9
    flags: list[bool] = [False, False, True]
    flags_seq: Sequence[bool] = flags
    assert any(flags_seq)
    assert not all(flags_seq)
    all_true: list[bool] = [True, True, True]
    all_true_seq: Sequence[bool] = all_true
    assert all(all_true_seq)
    no_true: list[bool] = [False, False]
    no_true_seq: Sequence[bool] = no_true
    assert not any(no_true_seq)
    empty: list[int] = []
    empty_seq: Sequence[int] = empty
    min_raised: bool = False
    try:
        min(empty_seq)
    except ValueError:
        min_raised = True
    assert min_raised
    max_raised: bool = False
    try:
        max(empty_seq)
    except ValueError:
        max_raised = True
    assert max_raised


# ---- builtins_sequence_functions_dict_range ----

scores: dict[str, int] = dict()


def test_builtins_sequence_functions_dict_range() -> None:
    scores['a'] = 3
    scores['b'] = 1
    scores['c'] = 2
    key_list: list[str] = list(scores.keys())
    assert len(key_list) == 3
    key_seq: Sequence[str] = key_list
    ordered_keys: list[str] = sorted(key_seq)
    assert ordered_keys[0] == 'a'
    assert ordered_keys[1] == 'b'
    assert ordered_keys[2] == 'c'
    value_list: list[int] = list(scores.values())
    assert len(value_list) == 3
    value_seq: Sequence[int] = value_list
    value_total: int = sum(value_seq)
    assert value_total == 6
    assert min(value_seq) == 1
    assert max(value_seq) == 3
    item_list: list[tuple[str, int]] = list(scores.items())
    assert len(item_list) == 3
    item_count: int = 0
    for entry in item_list:
        item_count = item_count + 1
    assert item_count == 3
    flags: dict[str, bool] = dict()
    flags['p'] = True
    flags['q'] = True
    flag_values: list[bool] = list(flags.values())
    flag_seq: Sequence[bool] = flag_values
    assert all(flag_seq)
    assert any(flag_seq)
    r: range = range(1, 6)
    r_list: list[int] = list(r)
    assert len(r_list) == 5
    r_seq: Sequence[int] = r_list
    assert sum(r_seq) == 15
    assert min(r_seq) == 1
    assert max(r_seq) == 5
    numbered: list[tuple[int, int]] = list(enumerate(r_seq))
    pair_count: int = 0
    first_index: int = 0
    first_value: int = 0
    saw_first: bool = False
    for pair in numbered:
        if not saw_first:
            first_index = pair[0]
            first_value = pair[1]
            saw_first = True
        pair_count = pair_count + 1
    assert pair_count == 5
    assert first_index == 0
    assert first_value == 1
    descending: range = range(10, 0, -2)
    descending_seq: Sequence[int] = list(descending)
    ordered_desc: list[int] = sorted(descending_seq)
    assert ordered_desc[0] == 2
    assert ordered_desc[len(ordered_desc) - 1] == 10
    empty_range: range = range(0)
    empty_seq: Sequence[int] = list(empty_range)
    assert len(empty_seq) == 0
    assert sum(empty_seq) == 0


# ---- builtins_sorted_key_reverse ----

builtins_sorted_key_reverse__nums: list[int] = [3, 1, 4, 1, 5, 9, 2, 6]


ascending: list[int] = sorted(builtins_sorted_key_reverse__nums)


def negate(x: int) -> int:
    return -x


def word_len(w: str) -> int:
    return len(w)


def letter_rank(w: str) -> int:
    if w == 'a':
        return 0
    if w == 'b':
        return 1
    return 2


def test_builtins_sorted_key_reverse() -> None:
    assert ascending[0] == 1
    assert ascending[1] == 1
    assert ascending[2] == 2
    assert ascending[len(ascending) - 1] == 9
    descending: list[int] = sorted(builtins_sorted_key_reverse__nums, reverse=True)
    assert descending[0] == 9
    assert descending[1] == 6
    assert descending[len(descending) - 1] == 1
    negate_fn: Callable[[int], int] = negate
    key_by_negate: Callable[[int], int] | None = negate_fn
    by_negated_key: list[int] = sorted(builtins_sorted_key_reverse__nums, key=key_by_negate)
    assert by_negated_key[0] == 9
    assert by_negated_key[1] == 6
    assert by_negated_key[len(by_negated_key) - 1] == 1
    words: list[str] = ['fig', 'apple', 'kiwi', 'date', 'banana']
    word_len_fn: Callable[[str], int] = word_len
    by_len_key: Callable[[str], int] | None = word_len_fn
    by_len: list[str] = sorted(words, key=by_len_key)
    assert by_len[0] == 'fig'
    assert by_len[len(by_len) - 1] == 'banana'
    by_len_desc: list[str] = sorted(words, key=by_len_key, reverse=True)
    assert by_len_desc[0] == 'banana'
    assert by_len_desc[len(by_len_desc) - 1] == 'fig'
    letters: list[str] = ['b', 'a', 'b', 'a', 'c', 'b', 'a']
    letter_rank_fn: Callable[[str], int] = letter_rank
    letter_rank_key: Callable[[str], int] | None = letter_rank_fn
    grouped: list[str] = sorted(letters, key=letter_rank_key)
    assert grouped[0] == 'a'
    assert grouped[1] == 'a'
    assert grouped[2] == 'a'
    assert grouped[3] == 'b'
    assert grouped[4] == 'b'
    assert grouped[5] == 'b'
    assert grouped[6] == 'c'


# ---- builtins_shadowing ----

class ZeroDivisionError:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag


def test_builtins_shadowing() -> None:
    z = ZeroDivisionError('shadowed')
    assert z.tag == 'shadowed'


class builtins_sequence_bare_empty_return__Base:
    pass


class builtins_sequence_bare_empty_return__Container:
    def get_children(self) -> Sequence[builtins_sequence_bare_empty_return__Base]:
        # A bare `[]` return value must infer its element type from a
        # `Sequence[Concrete]` return annotation, the same way it already
        # does against a `list[Concrete]` return annotation.
        return []


def test_builtins_sequence_bare_empty_return() -> None:
    c = builtins_sequence_bare_empty_return__Container()
    kids = c.get_children()
    assert len(kids) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_builtins_sequence_functions, test_builtins_sequence_functions.__name__)
    registry.add_test_method(test_builtins_iter_and_reversed_str, test_builtins_iter_and_reversed_str.__name__)
    registry.add_test_method(test_builtins_sequence_functions_more, test_builtins_sequence_functions_more.__name__)
    registry.add_test_method(test_builtins_sequence_functions_dict_range, test_builtins_sequence_functions_dict_range.__name__)
    registry.add_test_method(test_builtins_sorted_key_reverse, test_builtins_sorted_key_reverse.__name__)
    registry.add_test_method(test_builtins_shadowing, test_builtins_shadowing.__name__)
    registry.add_test_method(test_builtins_sequence_bare_empty_return, test_builtins_sequence_bare_empty_return.__name__)
