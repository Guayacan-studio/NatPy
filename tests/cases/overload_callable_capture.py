# natpy-test: kind=case expect=run
# summary: capturing an @overload-declared (here, union-param-expansion-declared) function/method
#   as a VALUE, when the target slot's exact Callable[[...], R] shape names one signature (unions.md's
#   Callable-capture rule): a free function (annotated assignment), a @staticmethod (read off an
#   instance), a bound instance method, a nullable-parameter Callable target (the None arm calls the
#   first union-expanded overload, matching unions.md's `mtd(None)` first-match rule), and passing
#   the captured reference as a Callable-typed argument to a user higher-order function -- each
#   captured value is then called and its result checked.
# exercises: 01-type-system/unions.md, 03-semantics/functions-and-calls.md §11

from __future__ import annotations

from typing import Callable

from test_registry import ITestRegistry


class Animal:
    def sound(self) -> str:
        return "..."


class Cat(Animal):
    def sound(self) -> str:
        return "meow"


class Dog(Animal):
    def sound(self) -> str:
        return "woof"


# ---- free function, union param expansion ----

def describe(a: Cat | Animal | None) -> str:
    if a is None:
        return "none"
    return a.sound()


# ---- a class with a @staticmethod union-param overload ----

class Box:
    @staticmethod
    def make(a: Cat | Dog | None) -> str:
        if a is None:
            return "none"
        return a.sound()


# ---- a class with a bound-method union-param overload ----

class Mtd:
    def mtd(self, data: Cat | Dog | None) -> int:
        if data is None:
            return 0
        return len(data.sound())


# ---- a user higher-order function taking a Callable-typed parameter ----

def apply_to(f: Callable[[Cat | None], str], a: Cat | None) -> str:
    return f(a)


def test_free_function_capture() -> None:
    f: Callable[[Animal | None], str] = describe
    assert f(Animal()) == "..."
    assert f(None) == "none"


def test_staticmethod_capture() -> None:
    obj = Box()
    g: Callable[[Dog | None], str] = obj.make
    assert g(Dog()) == "woof"
    assert g(None) == "none"


def test_bound_method_capture() -> None:
    m = Mtd()
    h: Callable[[Cat | None], int] = m.mtd
    assert h(Cat()) == 4
    assert h(None) == 0


def test_nullable_param_target_first_match() -> None:
    # `describe`'s FIRST union-expanded overload (Cat | None, declaration order) is the one
    # `Callable[[Cat | None], str]` names -- `None` picks that first arm, mirroring
    # `describe(None)`'s own first-match call-site rule (unions.md).
    f: Callable[[Cat | None], str] = describe
    assert f(None) == "none"
    assert f(Cat()) == "meow"


def test_capture_passed_to_user_hof() -> None:
    assert apply_to(describe, Cat()) == "meow"
    assert apply_to(describe, None) == "none"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_free_function_capture, test_free_function_capture.__name__)
    registry.add_test_method(test_staticmethod_capture, test_staticmethod_capture.__name__)
    registry.add_test_method(test_bound_method_capture, test_bound_method_capture.__name__)
    registry.add_test_method(test_nullable_param_target_first_match, test_nullable_param_target_first_match.__name__)
    registry.add_test_method(test_capture_passed_to_user_hof, test_capture_passed_to_user_hof.__name__)
