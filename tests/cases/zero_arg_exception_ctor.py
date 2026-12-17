# natpy-test: kind=case expect=run
# summary: zero-argument construction of stdlib exceptions -- `raise NotImplementedError()` / `raise ValueError()` with no message, matching CPython's optional-message constructors
# exercises: 02-runtime-library/exceptions.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry


# ---- bare_not_implemented_error ----

# The canonical abstract-method body shape: an interface declares the method
# and raises with no message at all. `builtins.py`'s exception `__init__`s
# each default `msg` to `""`, so this needs no argument, same as CPython.
class IShape:
    def area(self) -> float:
        raise NotImplementedError()


class Square(IShape):
    side: float

    def __init__(self, side: float) -> None:
        self.side = side

    def area(self) -> float:
        return self.side * self.side


def test_bare_not_implemented_error() -> None:
    caught: bool = False
    base: IShape = IShape()
    try:
        base.area()
    except NotImplementedError:
        caught = True
    assert caught

    concrete: IShape = Square(3.0)
    assert concrete.area() == 9.0


def test_bare_not_implemented_error_catch_as_base() -> None:
    # NotImplementedError derives from RuntimeError, which derives from
    # Exception -- a zero-arg instance is a fully ordinary one and catches
    # at every level of the hierarchy.
    as_runtime: bool = False
    try:
        raise NotImplementedError()
    except RuntimeError:
        as_runtime = True
    assert as_runtime

    as_exception: bool = False
    try:
        raise NotImplementedError()
    except Exception:
        as_exception = True
    assert as_exception


def test_not_implemented_error_with_message_still_works() -> None:
    # The explicit-message form is unchanged by the default.
    caught: bool = False
    try:
        raise NotImplementedError("not done yet")
    except NotImplementedError:
        caught = True
    assert caught


# ---- user_subclass_forwards_its_message ----

# Exactly the shape natpy_stdlib/pickle.py's own `PickleError(Exception)`
# has: a user exception subclass whose `__init__` takes a message and
# forwards it to the base. The defaulted-`msg` constructor must not turn
# this into a zero-argument base call -- the base gets the real message, and
# a further subclass forwards it again through two hops.
class MessageForwardingError(Exception):
    def __init__(self, msg: str) -> None:
        super().__init__(msg)


class NestedForwardingError(MessageForwardingError):
    def __init__(self, msg: str) -> None:
        super().__init__(msg)


class TaggedForwardingError(Exception):
    tag: str

    def __init__(self, tag: str, msg: str) -> None:
        super().__init__(msg)
        self.tag = tag


def test_subclass_forwards_its_message_to_the_base() -> None:
    caught: bool = False
    try:
        raise MessageForwardingError("forwarded")
    except MessageForwardingError:
        caught = True
    assert caught

    nested: bool = False
    try:
        raise NestedForwardingError("two hops")
    except MessageForwardingError:
        nested = True
    assert nested

    seen_tag: str = ""
    try:
        raise TaggedForwardingError("T", "with a field too")
    except TaggedForwardingError as e:
        seen_tag = e.tag
    assert seen_tag == "T"


# ---- bare_other_stdlib_exceptions ----

def test_bare_value_error() -> None:
    caught: bool = False
    try:
        raise ValueError()
    except ValueError:
        caught = True
    assert caught


def test_bare_python_declared_exceptions() -> None:
    # Every exception declared in `builtins.py` (as opposed to the handful
    # implemented directly in the C++ runtime header) goes through the same
    # defaulted-`msg` constructor.
    hits: int = 0

    try:
        raise RuntimeError()
    except RuntimeError:
        hits = hits + 1

    try:
        raise LookupError()
    except LookupError:
        hits = hits + 1

    try:
        raise AttributeError()
    except AttributeError:
        hits = hits + 1

    try:
        raise ArithmeticError()
    except ArithmeticError:
        hits = hits + 1

    try:
        raise ZeroDivisionError()
    except ArithmeticError:
        hits = hits + 1

    try:
        raise StopIteration()
    except StopIteration:
        hits = hits + 1

    assert hits == 6


def test_bare_raise_is_distinguishable_from_sibling_types() -> None:
    # A zero-arg instance still carries its real runtime type: an
    # `except` for a sibling type does not catch it.
    caught_correct: bool = False
    try:
        try:
            raise NotImplementedError()
        except LookupError:
            assert False
    except NotImplementedError:
        caught_correct = True
    assert caught_correct


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bare_not_implemented_error, test_bare_not_implemented_error.__name__)
    registry.add_test_method(
        test_bare_not_implemented_error_catch_as_base, test_bare_not_implemented_error_catch_as_base.__name__
    )
    registry.add_test_method(
        test_not_implemented_error_with_message_still_works,
        test_not_implemented_error_with_message_still_works.__name__,
    )
    registry.add_test_method(
        test_subclass_forwards_its_message_to_the_base,
        test_subclass_forwards_its_message_to_the_base.__name__,
    )
    registry.add_test_method(test_bare_value_error, test_bare_value_error.__name__)
    registry.add_test_method(test_bare_python_declared_exceptions, test_bare_python_declared_exceptions.__name__)
    registry.add_test_method(
        test_bare_raise_is_distinguishable_from_sibling_types,
        test_bare_raise_is_distinguishable_from_sibling_types.__name__,
    )
