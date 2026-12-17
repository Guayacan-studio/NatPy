# natpy-test: kind=error expect=error error-stage=check
# summary: `isinstance(obj, list)` on an `object` operand cannot name the element type the C++ container needs -- a diagnostic, not a `dynamic_cast<list*>` build error (alone or inside a class tuple)
# exercises: 01-type-system/generics.md, 03-semantics/control-flow.md
# expect-error: isinstance() against bare 'list' needs an operand typed as that container
# expect-error: isinstance() against bare 'dict' needs an operand typed as that container
from __future__ import annotations


def classify(x: object) -> int:
    if isinstance(x, list):
        return 1
    if isinstance(x, (list, dict)):
        return 2
    return 0


def __main__() -> int:
    return classify([1])
