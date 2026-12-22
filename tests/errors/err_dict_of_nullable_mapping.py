# natpy-test: kind=error expect=error error-stage=check
# summary: `dict(d)` copies a mapping, so a possibly-None one must be narrowed first; `dict({})` has no more
#   element types than the `{}` it copies
# expect-error: cannot build a 'dict' from a possibly-None value of type 'dict[str, int] | None'
# expect-error: cannot infer element type of empty dict literal
from __future__ import annotations


def copy_of(d: dict[str, int] | None) -> dict[str, int]:
    return dict(d)


def __main__() -> int:
    untyped = dict({})
    print(untyped)
    return len(copy_of({"a": 1}))
