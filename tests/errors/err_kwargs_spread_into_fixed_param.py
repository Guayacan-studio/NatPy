# natpy-test: kind=error expect=error
# summary: a call-site `**expr` spread cannot fill named parameters -- its keys aren't known at compile
#   time -- and is only accepted where the callee collects `**kwargs`. Must be a clear diagnostic, not a
#   silently dropped argument.
# exercises: docs/03-semantics/functions-and-calls.md §3/§8
# expect-error: cannot spread '**'
from __future__ import annotations


def f(a: int, b: int) -> int:
    return a + b


def __main__() -> int:
    opts: dict[str, int] = {"a": 1, "b": 2}
    return f(**opts)
