# natpy-test: kind=native-only expect=run
# summary: urllib.parse.urlencode_pairs -- the list-of-pairs form of CPython's urlencode, a separate function here
#   because one static signature cannot take both a mapping and a list of pairs
# exercises: runtime/python/natpy_stdlib/urllib/parse.py

from __future__ import annotations
import urllib.parse as up


def __main__() -> int:
    pairs: list[tuple[str, str]] = [("x", "1"), ("x", "2"), ("y", "a b")]
    assert up.urlencode_pairs(pairs) == "x=1&x=2&y=a+b"
    assert up.urlencode_pairs([("a", "b c")], False, "", None, None, up.quote) == "a=b%20c"
    assert up.urlencode_pairs([("q", "caf\u00e9")]) == "q=caf%C3%A9"
    return 0
