# natpy-test: kind=error expect=error error-stage=check
# summary: reassigning a narrowed local back to a full `T | None`-typed expression (not just a bare
#   `None` literal) must also re-flag it possibly-None -- the narrowing must not stick around just
#   because the second assignment isn't a literal `None`.
# expect-error: cannot use a possibly-None value
from __future__ import annotations


class Widget:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


class Holder:
    cached: Widget | None

    def __init__(self) -> None:
        self.cached = None


def get(h: Holder) -> Widget:
    w: Widget | None = h.cached
    w = Widget(1)     # narrows `w`
    w = h.cached       # re-widens `w`: `h.cached`'s static type is `Widget | None` again
    return w           # still possibly-None here: must be rejected
