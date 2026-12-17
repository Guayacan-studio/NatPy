from __future__ import annotations

from deflib.framing import Frame, Pair, header, label, swap


def __main__() -> int:
    # Omitted trailing arguments take the bundle header's C++ default arguments.
    assert header() == b"NP\x00NP\x00."
    assert header(b"x") == b"xx."
    assert header(b"x", 3) == b"xxx."
    assert label() == "n"
    assert label("ab", 2) == "abab"
    f = Frame()
    assert f.render() == b"\x01|ab"
    assert f.render(b"-", 2) == b"\x01-ab\x01-ab"
    assert Frame(b"z").body == b"ab"
    # A generic alias exported by the bundle resolves at the consumer (`Pair[int]` -> tuple[int, int]).
    pair: Pair[int] = (1, 2)
    assert swap(pair) == (2, 1)
    other: Pair[str] = ("a", "b")
    assert other[1] == "b"
    print(len(header()) + len(f.render()))
    return 0
