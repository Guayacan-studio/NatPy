# natpy-test: kind=case expect=run
# summary: a lambda body may call len() on a parameter typed by the callee's own type parameter
# exercises: generics.md, control-flow.md

from __future__ import annotations
from test_registry import ITestRegistry


def test_lambda_key_builtin_call() -> None:
    # `w` here is typed with `sorted`'s own `T`, which this call site binds but
    # the lambda body does not declare -- generics.md §3 leaves such a type
    # parameter unchecked, so `len(w)` must not be rejected.
    words: list[str] = ["bbb", "a", "cc"]
    assert sorted(words, key=lambda w: len(w)) == ["a", "cc", "bbb"]

    rows: list[list[int]] = [[2, 3], [4]]
    assert len(sorted(rows, key=lambda r: len(r))) == 2

    # The same body shape through max()/min().
    assert max(words, key=lambda w: len(w)) == "bbb"
    assert min(words, key=lambda w: len(w)) == "a"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_lambda_key_builtin_call, test_lambda_key_builtin_call.__name__)
