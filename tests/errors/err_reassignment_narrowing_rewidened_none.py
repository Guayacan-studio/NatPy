# natpy-test: kind=error expect=error error-stage=check
# summary: reassignment-narrowing (checker.cpp's check_single_assign_target) must not narrow a
#   local FOREVER -- reassigning it back to None after a narrowing reassignment must re-flag it
#   possibly-None, exactly like re-widening after an `assert x is not None` would.
# expect-error: cannot use a possibly-None value
from __future__ import annotations


class Widget:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def get(maybe: Widget | None) -> Widget:
    w: Widget | None = maybe
    w = Widget(1)   # narrows `w`
    w = None        # re-widens `w` back to possibly-None
    return w        # still possibly-None here: must be rejected, not silently accepted
