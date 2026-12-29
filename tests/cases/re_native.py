# natpy-test: kind=native-only expect=run
# summary: re has no matching engine -- compile/match/search/fullmatch/findall/finditer/sub/split and the Pattern
#   methods raise NotImplementedError with one message that says so
# exercises: runtime/python/natpy_stdlib/re.py

from __future__ import annotations
import re


def _raises(which: int) -> bool:
    pattern: re.Pattern = re.Pattern("a", 0)
    try:
        if which == 0:
            re.compile("a+")
        elif which == 1:
            re.match("a", "a")
        elif which == 2:
            re.search("a", "a")
        elif which == 3:
            re.fullmatch("a", "a")
        elif which == 4:
            re.findall("a", "a")
        elif which == 5:
            re.finditer("a", "a")
        elif which == 6:
            re.sub("a", "b", "a")
        elif which == 7:
            re.split(",", "a,b")
        elif which == 8:
            pattern.match("a")
        elif which == 9:
            pattern.sub("b", "a")
    except NotImplementedError:
        return True
    return False


def __main__() -> int:
    which: int = 0
    while which < 10:
        assert _raises(which)
        which += 1
    pattern: re.Pattern = re.Pattern("a", 0)
    assert pattern.pattern == "a" and pattern.flags == 0
    return 0
