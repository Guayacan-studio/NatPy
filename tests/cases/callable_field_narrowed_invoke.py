# natpy-test: kind=case expect=run
# summary: calling a narrowed `Callable[...] | None`-typed FIELD (not a local) directly inside
#   the narrowed region -- `if self.__action: self.__action()`, and the `is not None` spelling --
#   failed to compile: "type 'std::optional<std::function<void ()>>' does not provide a call
#   operator". Two independent gaps, both required to make a real game's `Button.on_click`/
#   `NumericUpDown`'s value setter restore the bare `if self.__action: self.__action()` form the
#   PR reviewer asked for, instead of the `action = self.__action; if action is not None:
#   action()` local-binding workaround:
#   (1) checker.cpp's compute_narrowing only ever recognized a bare truthy narrowing test
#   (`if x:`) for a plain `Name`, never an `Attribute` chain -- `if self.__attr:` narrowed
#   nothing at all (no shadow declared), even though the equivalent `if self.__attr is not
#   None:` already worked (a dotted key via narrowing_key_for_expr's Compare-branch use).
#   (2) Even with a narrowed shadow declared (the already-working `is not None` case),
#   emit_source.cpp's "Regular instance method call" codegen (the path `has_receiver`-typed
#   Callable-FIELD calls actually take, checker.cpp's type_of_callable_field_call --
#   NOT the separate "unmodeled attribute-call" fallback path) never consulted it: `m ==
#   nullptr` (a field has no ResolvedFunction) still unconditionally emitted
#   `receiver_text->attr(args)`, re-reading the still-`std::optional<std::function<...>>`-typed
#   field directly instead of calling the already-unwrapped shadow.
# exercises: 01-type-system/nullability.md, 03-semantics/functions-and-calls.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


class Button:
    _action: Callable[[], None] | None

    def __init__(self, action: Callable[[], None] | None) -> None:
        self._action = action

    # Bare truthy narrowing (`if self.__attr:`) -- gap (1) above.
    def on_click(self) -> bool:
        if self._action:
            self._action()
            return True
        return False


class ButtonIsNotNone:
    _action: Callable[[], None] | None

    def __init__(self, action: Callable[[], None] | None) -> None:
        self._action = action

    # `is not None` narrowing -- already produced a shadow before this fix; gap (2) above is what
    # kept the call itself from actually using it.
    def on_click(self) -> bool:
        if self._action is not None:
            self._action()
            return True
        return False


class Adder:
    _combine: Callable[[int, int], int] | None

    def __init__(self, combine: Callable[[int, int], int] | None) -> None:
        self._combine = combine

    # Narrowed callable field call with real arguments and a non-None return value, not just a
    # zero-arg `-> None` callback -- exercises render_bound_args' args rendering unchanged by the
    # fix (only the callee text -- `shadow(...)` vs `this->attr(...)` -- should differ).
    def combine_or_zero(self, a: int, b: int) -> int:
        if self._combine:
            return self._combine(a, b)
        return 0


class NumericUpDown:
    _value_changed_callback: Callable[[NumericUpDown, int], None] | None
    last_old_value: int

    def __init__(self, cb: Callable[[NumericUpDown, int], None] | None) -> None:
        self._value_changed_callback = cb
        self.last_old_value = -1

    # `self` passed as an argument to a narrowed Callable-FIELD call (not a local): reaches
    # emit_call's "Regular instance method call" narrowed-shadow branch, whose `call_args` is
    # rendered via render_bound_args with `params=nullptr` (a field has no ResolvedFunction) --
    # unlike render_raw_args' Callable-local fallback, that path never applies self/cls boxing
    # when params is null, so bare `this` was passed where the `std::function`'s `Ref<T>`
    # parameter expects a boxed `Ref<T>`.
    def bump(self, old_value: int) -> None:
        if self._value_changed_callback:
            self._value_changed_callback(self, old_value)


def make_sum(a: int, b: int) -> int:
    return a + b


def test_truthy_narrowed_field_call_invoked() -> None:
    calls: list[str] = []

    def handler() -> None:
        calls.append("clicked")

    b = Button(handler)
    assert b.on_click()
    assert calls == ["clicked"]


def test_truthy_narrowed_field_call_none() -> None:
    b = Button(None)
    assert not b.on_click()


def test_is_not_none_narrowed_field_call_invoked() -> None:
    calls: list[str] = []

    def handler() -> None:
        calls.append("clicked")

    b = ButtonIsNotNone(handler)
    assert b.on_click()
    assert calls == ["clicked"]


def test_is_not_none_narrowed_field_call_none() -> None:
    b = ButtonIsNotNone(None)
    assert not b.on_click()


def test_narrowed_field_call_with_args_and_return() -> None:
    adder = Adder(make_sum)
    assert adder.combine_or_zero(3, 4) == 7


def test_narrowed_field_call_with_args_none() -> None:
    adder = Adder(None)
    assert adder.combine_or_zero(3, 4) == 0


def on_value_changed(n: NumericUpDown, old_value: int) -> None:
    n.last_old_value = old_value


def test_narrowed_field_call_with_self_as_argument() -> None:
    n = NumericUpDown(on_value_changed)
    n.last_old_value = -1
    n.bump(5)
    assert n.last_old_value == 5


def test_narrowed_field_call_with_self_as_argument_none() -> None:
    n = NumericUpDown(None)
    n.last_old_value = -1
    n.bump(5)
    assert n.last_old_value == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_truthy_narrowed_field_call_invoked, test_truthy_narrowed_field_call_invoked.__name__)
    registry.add_test_method(test_truthy_narrowed_field_call_none, test_truthy_narrowed_field_call_none.__name__)
    registry.add_test_method(
        test_is_not_none_narrowed_field_call_invoked, test_is_not_none_narrowed_field_call_invoked.__name__
    )
    registry.add_test_method(
        test_is_not_none_narrowed_field_call_none, test_is_not_none_narrowed_field_call_none.__name__
    )
    registry.add_test_method(
        test_narrowed_field_call_with_args_and_return, test_narrowed_field_call_with_args_and_return.__name__
    )
    registry.add_test_method(test_narrowed_field_call_with_args_none, test_narrowed_field_call_with_args_none.__name__)
    registry.add_test_method(
        test_narrowed_field_call_with_self_as_argument, test_narrowed_field_call_with_self_as_argument.__name__
    )
    registry.add_test_method(
        test_narrowed_field_call_with_self_as_argument_none,
        test_narrowed_field_call_with_self_as_argument_none.__name__,
    )
