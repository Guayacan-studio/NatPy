# natpy-test: kind=error expect=error error-stage=resolve
# summary: a `T | None` parameter whose mutable default depends on a type parameter cannot tell an omitted argument from an explicit None -- rejected rather than silently replacing None with the default
# expect-error: accepts None and its default builds an object whose type depends on a type parameter
from __future__ import annotations


def collect[T](item: T, into: list[T] | None = []) -> int:
    if into is None:
        return -1
    into.append(item)
    return len(into)


def __main__() -> int:
    return collect(1)
