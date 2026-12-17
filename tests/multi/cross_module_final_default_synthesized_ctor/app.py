from __future__ import annotations
from base_mod import _INT_H_MAX
from sub_mod import Sub


def __main__() -> int:
    # Only min_width passed -- max_width must fall through to Base.__init__'s own
    # default, resolved from base_mod's Final constant, not the {}/0 the synthesized
    # constructor's declaration (a different module, sub_mod) previously fell back to.
    s = Sub(min_width=20)
    assert s.min_width == 20
    assert s.max_width == _INT_H_MAX

    # Both omitted: same cross-module default resolution for min_width too (0 is
    # itself a literal default, unaffected by this bug, but exercised here for
    # completeness against the same synthesized declaration).
    default_s = Sub()
    assert default_s.min_width == 0
    assert default_s.max_width == _INT_H_MAX
    return 0
