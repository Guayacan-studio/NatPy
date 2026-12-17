# natpy-test: kind=error expect=error
# summary: a destructuring `for` target whose name count doesn't match the
#          arity of the tuple the iterated expression yields is rejected --
#          `dict.items()` yields tuple[K, V] (two slots), so three targets
#          have nothing to bind to
# exercises: control-flow.md §1b
# expect-error: cannot unpack 2 tuple value(s) into 3 target(s)
from __future__ import annotations


def f() -> None:
    d: dict[str, int] = dict()
    for k, v, extra in d.items():
        pass
