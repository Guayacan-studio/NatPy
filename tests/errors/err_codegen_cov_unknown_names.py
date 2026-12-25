# natpy-test: kind=error expect=error error-stage=resolve
# summary: an unknown name with type arguments is as unknown as one without: rejected, not left to the C++ compiler
# expect-error: unresolved type name 'Sequence'
# expect-error: unresolved type name 'Missing'
from __future__ import annotations


def take(items: Sequence[int]) -> int:
    return 0


def nested(items: list[Missing[int]]) -> int:
    return 0


def __main__() -> int:
    return take([1])
