# natpy-test: kind=case expect=run
# summary: assigning a bare top-level function directly to a Callable[[...], ...]-typed slot,
#   where a parameter is reference-typed (a plain class), used to fail C++ compilation: "no viable
#   conversion from 'void (Elem *)' to 'std::function<void (NatPy::rt::Ref<Elem>)>'". A real
#   top-level function's own reference-typed parameter is a refcount-elided raw pointer
#   (param_signature_cpp_type's Borrowed branch, e.g. `Elem*`), but the target Callable's
#   std::function always uses the uniform owning storage type (cpp_storage_type, e.g.
#   `NatPy::rt::Ref<Elem>`) -- std::function's own implicit-conversion check has no Ref<T>->T*
#   rule, so it rejected the plain function pointer outright. A lambda with the identical
#   signature always worked fine (it isn't a raw C++ function pointer), and a Callable with only
#   primitive-typed parameters (list_of_callables.py) also always worked, since a primitive
#   parameter's real and Callable-storage types coincide. Fixed by emit_name (emit_source.cpp)
#   wrapping a bare free-function-reference Callable value in an explicit adapter lambda
#   (emit_function_value_adapter) that converts each Ref<T>/NullableRef<T> lambda parameter down
#   to the real function's own expected type via `.operator->()` before forwarding the call.
# exercises: 03-semantics/functions-and-calls.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


class Elem:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def describe(e: Elem) -> str:
    return "elem:" + e.name


def combine(a: Elem, b: Elem) -> str:
    return a.name + "+" + b.name


def maybe_describe(e: Elem | None) -> str:
    return "none" if e is None else describe(e)


def test_single_ref_param_assigned_directly() -> None:
    f: Callable[[Elem], str] = describe
    assert f(Elem("x")) == "elem:x"


def test_multiple_ref_params_assigned_directly() -> None:
    g: Callable[[Elem, Elem], str] = combine
    assert g(Elem("a"), Elem("b")) == "a+b"


def test_nullable_ref_param_assigned_directly() -> None:
    h: Callable[[Elem | None], str] = maybe_describe
    assert h(Elem("y")) == "elem:y"
    assert h(None) == "none"


def apply_to_elem(cb: Callable[[Elem], str], e: Elem) -> str:
    return cb(e)


def test_ref_param_function_passed_as_call_argument() -> None:
    assert apply_to_elem(describe, Elem("z")) == "elem:z"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_single_ref_param_assigned_directly, test_single_ref_param_assigned_directly.__name__)
    registry.add_test_method(test_multiple_ref_params_assigned_directly, test_multiple_ref_params_assigned_directly.__name__)
    registry.add_test_method(test_nullable_ref_param_assigned_directly, test_nullable_ref_param_assigned_directly.__name__)
    registry.add_test_method(test_ref_param_function_passed_as_call_argument, test_ref_param_function_passed_as_call_argument.__name__)
