# natpy-test: kind=case expect=run
# summary: re's surface that needs no matching engine, against the CPython oracle: escape() (the exact character
#          set of CPython 3.7+), the flag constants' values, and re.Pattern / re.Match / re.error usable as names in
#          annotations
# exercises: runtime/python/natpy_stdlib/re.py
#
# There is no matching engine (see re_native.py for what calling one does); everything here is computed by CPython.

from __future__ import annotations
import re
from test_registry import ITestRegistry


def test_escape() -> None:
    assert re.escape('') == ''
    assert re.escape('plain') == 'plain'
    assert re.escape('a.b*c') == 'a\\.b\\*c'
    assert re.escape('(group)[class]{n}') == '\\(group\\)\\[class\\]\\{n\\}'
    assert re.escape('x+y?z|w') == 'x\\+y\\?z\\|w'
    assert re.escape('^start$end') == '\\^start\\$end'
    assert re.escape('back\\slash') == 'back\\\\slash'
    assert re.escape('a-b') == 'a\\-b'
    assert re.escape('a&b~c#d') == 'a\\&b\\~c\\#d'
    assert re.escape('tab\there') == 'tab\\\there'
    assert re.escape('new\nline') == 'new\\\nline'
    assert re.escape('sp ace') == 'sp\\ ace'
    assert re.escape('cr\rlf') == 'cr\\\rlf'
    assert re.escape('vt\x0bff\x0c') == 'vt\\\x0bff\\\x0c'
    assert re.escape('caf\xe9 \u4e2d') == 'caf\xe9\\ \u4e2d'
    assert re.escape('100%') == '100%'
    assert re.escape('a_b') == 'a_b'
    assert re.escape('1+1=2') == '1\\+1=2'
    assert re.escape('<>!@%=:;,\'"/') == '<>!@%=:;,\'"/'


def test_flag_values() -> None:
    assert re.IGNORECASE == 2
    assert re.I == 2
    assert re.MULTILINE == 8
    assert re.M == 8
    assert re.DOTALL == 16
    assert re.S == 16
    assert re.VERBOSE == 64
    assert re.X == 64
    assert re.ASCII == 256
    assert re.A == 256
    assert re.UNICODE == 32
    assert re.U == 32
    assert re.LOCALE == 4
    assert re.L == 4
    assert (re.I | re.M) == 10
    assert (re.I | re.S | re.X) == 82


def _takes_pattern(p: re.Pattern | None) -> bool:
    return p is None


def _takes_match(m: re.Match | None) -> bool:
    return m is None


def test_pattern_and_match_names_work_in_annotations() -> None:
    assert _takes_pattern(None)
    assert _takes_match(None)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_escape, test_escape.__name__)
    registry.add_test_method(test_flag_values, test_flag_values.__name__)
    registry.add_test_method(test_pattern_and_match_names_work_in_annotations, test_pattern_and_match_names_work_in_annotations.__name__)
