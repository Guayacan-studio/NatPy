from __future__ import annotations
from kinds import BlendMode, Shade


def get_blend(raw: int) -> BlendMode:
    return BlendMode(raw)


def get_shade(raw: str) -> Shade:
    return Shade(raw)


def __main__() -> int:
    assert get_blend(2) == BlendMode.MOD
    assert int(get_blend(0)) == 0
    assert get_shade('dark') == Shade.DARK
    assert str(get_shade('light')) == 'light'

    threw = False
    try:
        get_blend(999)
    except ValueError:
        threw = True
    assert threw

    threw = False
    try:
        get_shade('purple')
    except ValueError:
        threw = True
    assert threw

    print("ok")
    return 0
