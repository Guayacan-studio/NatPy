# natpy-test: kind=case expect=run
# summary: str content equality, concatenation, unicode, f-strings, and print/str/repr dispatch
# exercises: strings.md, memory-model.md, strings.md §4, strings.md §5, modules.md §7, 05-stdlib/scope-triage.md

from __future__ import annotations
from test_registry import ITestRegistry


# ---- strings ----

strings__a: str = 'foo'


strings__b: str = 'foo'


def test_strings() -> None:
    assert strings__a == strings__b
    c: str = strings__a + 'bar'
    assert c == 'foobar'
    assert strings__b == 'foo'
    assert strings__a == 'foo'
    assert isinstance(strings__a, str)


# ---- strings_concat_chain ----

strings_concat_chain__a: str = 'foo'


strings_concat_chain__b: str = 'bar'


c: str = 'baz'


d: str = 'qux'


result: str = strings_concat_chain__a + strings_concat_chain__b + c + d


def test_strings_concat_chain() -> None:
    assert result == 'foobarbazqux'
    with_literal: str = strings_concat_chain__a + '-' + strings_concat_chain__b + '-' + c
    assert with_literal == 'foo-bar-baz'


# ---- strings_unicode ----

word: str = 'café'


def test_strings_unicode() -> None:
    assert len(word) == 4
    assert word[0] == 'c'
    assert word[1] == 'a'
    assert word[2] == 'f'
    assert word[3] == 'é'
    assert word[-1] == 'é'
    assert word[-4] == 'c'
    assert word[1:] == 'afé'
    assert word[:2] == 'ca'
    assert word[1:3] == 'af'
    assert word[::-1] == 'éfac'
    count: int = 0
    seen: str = ''
    for ch in word:
        assert len(ch) == 1
        seen = seen + ch
        count = count + 1
    assert count == 4
    assert seen == 'café'
    greeting: str = 'héllo'
    assert len(greeting) == 5
    assert greeting[1] == 'é'
    assert greeting[2:] == 'llo'
    assert 'café' + ' ' + '☕' == 'café ☕'
    assert 'café' > 'cafe'
    assert 'café' != 'cafe'
    assert 'café'[0] == 'c'
    assert str('café') == 'café'
    assert repr('café') == "'café'"
    a = repr('café')
    assert a == "'café'"


# ---- fstrings ----

name: str = 'World'


count: int = 3


literal_only: str = f'just text'


def test_fstrings() -> None:
    assert literal_only == 'just text'
    one_interp: str = f'Hello, {name}!'
    assert one_interp == 'Hello, World!'
    with_spec: str = f'Hello, {name}! ({count:03d})'
    assert with_spec == 'Hello, World! (003)'
    with_braces: str = f'{{literal braces}} and {name}'
    assert with_braces == '{literal braces} and World'
    unicode_interp: str = f'héllo, {name} ☕'
    assert unicode_interp == 'héllo, World ☕'
    unicode_literal_and_interp: str = f'{name} — café'
    assert unicode_literal_and_interp == 'World — café'


# ---- builtins_print_str_repr ----

class Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def __repr__(self) -> str:
        return 'Point(' + str(self.x) + ', ' + str(self.y) + ')'


def test_builtins_print_str_repr() -> None:
    print(1, 2.5, True, 'hello')
    assert str(42) == '42'
    assert str(3.5) == '3.5'
    assert str(1.0) == '1.0'
    assert str(True) == 'True'
    assert str(False) == 'False'
    assert str('already a string') == 'already a string'
    assert repr("it's fine") == '"it\'s fine"'
    assert repr(42) == '42'
    assert str('café') == 'café'
    assert repr('café') == "'café'"
    assert str('naïve ☕') == 'naïve ☕'
    items: list[int] = [1, 2, 3]
    assert str(items) == '[1, 2, 3]'
    pair: tuple[int, str] = (1, 'a')
    assert str(pair) == "(1, 'a')"
    mapping: dict[str, int] = {'a': 1}
    assert str(mapping) == "{'a': 1}"
    p: Point = Point(1, 2)
    assert str(p) == 'Point(1, 2)'
    assert repr(p) == 'Point(1, 2)'
    print('done:', p)


def test_strings_control_bytes() -> None:
    # A NUL is an ordinary codepoint, not a terminator, anywhere in the
    # source -> AST -> codegen -> emitted-literal path.
    nul: str = 'a\x00b'
    assert len(nul) == 3
    assert nul[0] == 'a'
    assert nul[2] == 'b'
    assert nul != 'a'
    assert nul + 'c' == 'a\x00bc'
    ctrl: str = 'x\x01\x1f\x7fy'
    assert len(ctrl) == 5
    assert ctrl[1] == '\x01'
    assert ctrl[3] == '\x7f'
    # A control byte adjacent to a digit must not be absorbed into the
    # escape the literal is emitted as.
    adjacent: str = '\x0107'
    assert len(adjacent) == 3
    assert adjacent[1] == '0'
    # repr() must escape C0 controls and DEL as \xNN, matching CPython
    # exactly for the ASCII range -- these are not the passthrough named
    # escapes (\n/\r/\t) above.
    assert repr('\x00') == "'\\x00'"
    assert repr('a\x01\x1f\x7fb') == "'a\\x01\\x1f\\x7fb'"
    assert repr('tab\ttab') == "'tab\\ttab'"


# ---- strings_ascii_and_mixed_indexing ----

def test_strings_ascii_and_mixed_indexing() -> None:
    # Pure-ASCII string: every codepoint is one byte, exercising the
    # codepoint-index == byte-index fast path for both indexing and slicing.
    ascii_word: str = 'hello world'
    assert ascii_word[0] == 'h'
    assert ascii_word[6] == 'w'
    assert ascii_word[-1] == 'd'
    assert ascii_word[-5] == 'w'
    assert ascii_word[0:5] == 'hello'
    assert ascii_word[6:] == 'world'
    assert ascii_word[::2] == 'hlowrd'
    assert ascii_word[::-1] == 'dlrow olleh'
    assert ascii_word[-5:-1] == 'worl'

    # Iteration, index and count over a long non-ASCII string, where every
    # codepoint is multi-byte and no byte offset equals its codepoint index.
    # A per-step decode walk would give the same answers, so this checks
    # traversal correctness rather than its cost; the length is what makes a
    # quadratic regression show up as a visibly slower run.
    long_unicode: str = ''
    build_i: int = 0
    while build_i < 4000:
        long_unicode = long_unicode + 'é'
        build_i = build_i + 1
    walked: int = 0
    for ch in long_unicode:
        walked = walked + len(ch)
    assert walked == 4000
    assert long_unicode.index('é') == 0
    assert long_unicode.count('é') == 4000

    # ASCII except for exactly one trailing multi-byte codepoint: must take
    # the general (decode-walk) path, not the ASCII fast path, and still
    # produce codepoint-correct results.
    mixed: str = 'hello' + 'é'
    assert len(mixed) == 6
    assert mixed[5] == 'é'
    assert mixed[-1] == 'é'
    assert mixed[3:] == 'loé'
    assert mixed[::-1] == 'éolleh'


def test_strings_repeat() -> None:
    # `str * int` / `int * str` repetition (__mul__/__rmul__): CPython
    # semantics -- repeat N times, N<=0 yields the empty string. Checked
    # against list[T]'s own __mul__/__rmul__ (already implemented) for
    # parity, since both are the same "repeat this sequence N times" idea.
    assert ' ' * 4 == '    '
    assert 'ab' * 0 == ''
    assert 'ab' * 3 == 'ababab'
    assert 3 * 'xy' == 'xyxyxy'
    negative: int = -2
    assert 'z' * negative == ''

    int_list: list[int] = [1, 2] * 3
    assert int_list == [1, 2, 1, 2, 1, 2]
    empty_repeat: list[int] = [1, 2] * 0
    assert len(empty_repeat) == 0
    doubled: list[int] = 2 * [7]
    assert doubled == [7, 7]


def test_source_cpython_only_warns_about() -> None:
    assert len("\d") == 2
    assert "\d\w" == "\\d\\w"
    assert len(b"\q") == 2
    n: int = 3
    assert (1if n > 2else 0) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_strings, test_strings.__name__)
    registry.add_test_method(test_strings_concat_chain, test_strings_concat_chain.__name__)
    registry.add_test_method(test_strings_unicode, test_strings_unicode.__name__)
    registry.add_test_method(test_fstrings, test_fstrings.__name__)
    registry.add_test_method(test_builtins_print_str_repr, test_builtins_print_str_repr.__name__)
    registry.add_test_method(test_strings_control_bytes, test_strings_control_bytes.__name__)
    registry.add_test_method(test_strings_ascii_and_mixed_indexing, test_strings_ascii_and_mixed_indexing.__name__)
    registry.add_test_method(test_strings_repeat, test_strings_repeat.__name__)
    registry.add_test_method(
        test_source_cpython_only_warns_about, test_source_cpython_only_warns_about.__name__
    )
