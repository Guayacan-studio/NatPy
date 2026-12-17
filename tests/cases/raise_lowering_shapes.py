# natpy-test: kind=case expect=run
# summary: every shape `raise E(...)` / `assert c, m` lowers from -- a builtin exception with a literal message, a formatted one, several arguments, none, a user subclass with its own __init__ -- keeps str(), repr(), .args, __context__ and __cause__
# exercises: 02-runtime-library/exceptions.md, 99-codegen-reference/mapping-tables.md

from __future__ import annotations
from test_registry import ITestRegistry


class FieldError(ValueError):
    field: str

    def __init__(self, field: str, msg: str) -> None:
        super().__init__(msg)
        self.field = field


class PlainError(Exception):
    pass


def raise_literal() -> None:
    raise IndexError("literal message")


def raise_formatted(n: int) -> None:
    raise ValueError(f"bad value {n}")


def raise_concat(name: str) -> None:
    raise KeyError("missing " + name)


def raise_several() -> None:
    raise TypeError("a", 2, "c")


def raise_none() -> None:
    raise RuntimeError()


def raise_empty_string() -> None:
    raise ValueError("")


def raise_non_string(n: int) -> None:
    raise LookupError(n)


def raise_user_subclass() -> None:
    raise FieldError("age", "must be positive")


def raise_inherited_ctor() -> None:
    raise PlainError("inherited", 7)


def calls(log: list[str], tag: str) -> str:
    log.append(tag)
    return tag


def raise_order(log: list[str]) -> None:
    raise ValueError(calls(log, "first"), calls(log, "second"))


def test_literal_message() -> None:
    try:
        raise_literal()
        assert False
    except IndexError as e:
        assert str(e) == "literal message"
        assert repr(e) == "IndexError('literal message')"
        assert len(e.args) == 1


def test_formatted_and_concatenated_message() -> None:
    try:
        raise_formatted(42)
        assert False
    except ValueError as e:
        assert str(e) == "bad value 42"
        assert repr(e) == "ValueError('bad value 42')"
    try:
        raise_concat("k")
        assert False
    except KeyError as e:
        assert str(e) == "'missing k'"


def test_several_none_and_empty_arguments() -> None:
    try:
        raise_several()
        assert False
    except TypeError as e:
        assert len(e.args) == 3
        assert str(e) == "('a', 2, 'c')"
        assert repr(e) == "TypeError('a', 2, 'c')"
    try:
        raise_none()
        assert False
    except RuntimeError as e:
        assert str(e) == ""
        assert repr(e) == "RuntimeError()"
        assert len(e.args) == 0
    try:
        raise_empty_string()
        assert False
    except ValueError as e:
        assert str(e) == ""
        assert repr(e) == "ValueError('')"
        assert len(e.args) == 1
    try:
        raise_non_string(5)
        assert False
    except LookupError as e:
        assert str(e) == "5"


def test_user_exception_classes() -> None:
    try:
        raise_user_subclass()
        assert False
    except FieldError as e:
        assert e.field == "age"
        assert str(e) == "must be positive"
    try:
        raise_inherited_ctor()
        assert False
    except PlainError as e:
        assert str(e) == "('inherited', 7)"
        assert len(e.args) == 2


def test_argument_evaluation_order() -> None:
    log: list[str] = []
    try:
        raise_order(log)
        assert False
    except ValueError as e:
        assert len(log) == 2
        assert log[0] == "first" and log[1] == "second"
        assert str(e) == "('first', 'second')"


def test_implicit_context_and_explicit_cause() -> None:
    try:
        try:
            raise_literal()
        except IndexError:
            raise_formatted(1)
        assert False
    except ValueError as outer:
        assert outer.__context__ is not None
        assert outer.__cause__ is None
        assert str(outer.__context__) == "literal message"
    try:
        try:
            raise_literal()
        except IndexError as inner:
            raise RuntimeError("wrapped") from inner
        assert False
    except RuntimeError as outer2:
        assert outer2.__cause__ is not None
        assert str(outer2.__cause__) == "literal message"
        assert str(outer2) == "wrapped"


def test_assert_with_and_without_message() -> None:
    n: int = 3
    try:
        assert n > 5, "n too small"
        assert False
    except AssertionError as e:
        assert str(e) == "n too small"
        assert repr(e) == "AssertionError('n too small')"
    try:
        assert n > 5, f"n={n}"
        assert False
    except AssertionError as e:
        assert str(e) == "n=3"
    try:
        assert n > 5
        assert False
    except AssertionError as e:
        assert str(e) == ""
        assert len(e.args) == 0
    try:
        assert n > 5, ("x", n)
        assert False
    except AssertionError as e:
        assert len(e.args) == 1


def test_runtime_index_errors_still_raise() -> None:
    items: list[int] = [1, 2, 3]
    s: str = "abc"
    i: int = 10
    try:
        print(items[i])
        assert False
    except IndexError as e:
        assert str(e) == "list index out of range"
    try:
        print(s[i])
        assert False
    except IndexError as e:
        assert str(e) == "string index out of range"
    t: tuple[int, int] = (1, 2)
    try:
        print(t[i])
        assert False
    except IndexError as e:
        assert str(e) == "tuple index out of range"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_literal_message, test_literal_message.__name__)
    registry.add_test_method(
        test_formatted_and_concatenated_message, test_formatted_and_concatenated_message.__name__
    )
    registry.add_test_method(
        test_several_none_and_empty_arguments, test_several_none_and_empty_arguments.__name__
    )
    registry.add_test_method(test_user_exception_classes, test_user_exception_classes.__name__)
    registry.add_test_method(test_argument_evaluation_order, test_argument_evaluation_order.__name__)
    registry.add_test_method(
        test_implicit_context_and_explicit_cause, test_implicit_context_and_explicit_cause.__name__
    )
    registry.add_test_method(
        test_assert_with_and_without_message, test_assert_with_and_without_message.__name__
    )
    registry.add_test_method(
        test_runtime_index_errors_still_raise, test_runtime_index_errors_still_raise.__name__
    )
