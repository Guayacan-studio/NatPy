# natpy-test: kind=case expect=run
# summary: a Callable-typed local invoked with `self` as its argument (a constructor parameter,
#   not a nested `def`/lambda) failed to compile whenever the call itself had no resolvable
#   ResolvedParam list to bind against -- the "Callable local" fallback in emit_call
#   (render_raw_args) rendered every argument through plain emit_expr with no self/cls special
#   case, unlike render_bound_args' params-based call path. `self` always lowers to a bare `this`
#   there, which never converts to the `std::function<R(Ref<T>)>` parameter's expected `Ref<T>`
#   argument type -- "no known conversion from 'T*' to 'const Ref<T>&'". Confirmed nesting-depth
#   independent: reproduces identically whether `callback(self)` sits directly in a conditional
#   expression assigned to a field, or nested several calls deep (conditional expression, inside a
#   list literal, inside another function's own call argument). Fixed by giving render_raw_args the
#   same is_bare_self_or_cls_name boxing render_vararg_collection/emit_assign already have.
# exercises: 03-semantics/functions-and-calls.md
from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


class Elem:
    label: str

    def __init__(self, label: str) -> None:
        self.label = label


class Owner:
    value: int

    def __init__(self, callback: Callable[[Owner], int] | None = None) -> None:
        # Shallowest possible trigger: `self` is a direct argument to a Callable-typed
        # local, nested only inside the conditional expression that picks it.
        self.value = callback(self) if callback is not None else 0


def wrap_elems(elems: list[Elem]) -> list[Elem]:
    return elems


class NestedOwner:
    picked_len: int

    def __init__(self, callback: Callable[[NestedOwner], Elem] | None = None) -> None:
        # Deeper trigger matching the real-world shape: `self` passed to a Callable call
        # nested inside a conditional expression, inside a list literal, inside another
        # (real, resolved-signature) function's own call argument. Stored as a primitive
        # (not a reference-typed field) to keep this fixture isolated to the self-boxing
        # bug under test rather than any separate deferred-field-initialization gap.
        picked = wrap_elems([callback(self) if callback is not None else Elem("default")])[0]
        self.picked_len = len(picked.label)


def make_value(o: Owner) -> int:
    return 42


def make_elem(o: NestedOwner) -> Elem:
    return Elem("from_callback")


def test_self_as_shallow_callable_argument() -> None:
    o = Owner(make_value)
    assert o.value == 42


def test_self_as_shallow_callable_argument_default() -> None:
    o = Owner(None)
    assert o.value == 0


def test_self_as_nested_callable_argument() -> None:
    n = NestedOwner(make_elem)
    assert n.picked_len == len("from_callback")


def test_self_as_nested_callable_argument_default() -> None:
    n = NestedOwner(None)
    assert n.picked_len == len("default")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_self_as_shallow_callable_argument, test_self_as_shallow_callable_argument.__name__)
    registry.add_test_method(
        test_self_as_shallow_callable_argument_default, test_self_as_shallow_callable_argument_default.__name__
    )
    registry.add_test_method(test_self_as_nested_callable_argument, test_self_as_nested_callable_argument.__name__)
    registry.add_test_method(
        test_self_as_nested_callable_argument_default, test_self_as_nested_callable_argument_default.__name__
    )
