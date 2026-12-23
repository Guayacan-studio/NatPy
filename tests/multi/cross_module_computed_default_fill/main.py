from __future__ import annotations

from shapes import (
    arithmetic,
    attribute,
    computed_ctor,
    concatenation,
    display_with_name,
    keyword_ctor,
    negated_name,
    subscript,
    ternary,
)


def __main__() -> int:
    total = arithmetic(last=1)
    total += int(attribute(last=1))
    total += keyword_ctor(last=1)
    total += computed_ctor(last=1)
    total += display_with_name(last=1)
    total += negated_name(last=1)
    total += subscript(last=1)
    total += ternary(last=1)
    total += concatenation(last=1)
    print(total)
    return 0
