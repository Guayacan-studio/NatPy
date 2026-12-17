from __future__ import annotations
from limits_mod import _COUNT
from consumer_mod import Widget


def __main__() -> int:
    # Declaration-site: n omitted entirely, must resolve to consumer_mod's
    # imported-not-declared _COUNT, not {}/0.
    w = Widget(a=1)
    assert w.a == 1
    assert w.n == _COUNT
    assert w.extra == 0

    # Call-site fill: a sparse keyword call that skips the defaulted `n` but
    # supplies the later `extra` -- exercises emit_source.cpp's render_bound_args
    # having to fill in the omitted middle argument explicitly.
    w2 = Widget(a=2, extra=5)
    assert w2.a == 2
    assert w2.n == _COUNT
    assert w2.extra == 5

    # Explicit override still works, unaffected either way.
    w3 = Widget(a=3, n=99)
    assert w3.n == 99
    return 0
