from __future__ import annotations
from base_mod import _INT_H_MAX
from sub_mod import Sub


def __main__() -> int:
    s = Sub(min_width=20, tab_index=3)
    assert s.min_width == 20
    assert s.tab_index == 3
    # max_width was never mentioned by Sub's super().__init__() call at all -- must
    # fall through to Base's own default, resolved from base_mod's Final constant.
    assert s.max_width == _INT_H_MAX
    return 0
