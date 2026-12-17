# natpy-test: kind=case expect=run
# summary: the shapes a game's raises take -- under an `a != b and c != d` condition in a method, an isinstance-narrowed branch, a property getter after `is None`, concatenated / f-string / call-argument messages, `from err`, inside an except handler, a user subclass and a spread -- all lower out of line and behave as before (str, repr, args, __context__, __cause__, evaluation order)
# exercises: 02-runtime-library/exceptions.md, 99-codegen-reference/mapping-tables.md

from __future__ import annotations
from test_registry import ITestRegistry

_KIND_NONE: int = 0
_KIND_A: int = 1
_KIND_B: int = 2


class UserError(ValueError):
    field: str

    def __init__(self, field: str, msg: str) -> None:
        super().__init__(msg)
        self.field = field


class Batch:
    _kind: int
    _shapes: int
    _name: str | None

    def __init__(self) -> None:
        self._kind = _KIND_NONE
        self._shapes = 0
        self._name = None

    def begin(self, kind: int, capacity: int) -> None:
        if self._kind != kind and self._kind != _KIND_NONE:
            raise AssertionError("batch kind changed before flush")
        if self._shapes >= capacity:
            raise IndexError("shape batch capacity exceeded")
        self._kind = kind
        self._shapes += 1

    def begin_assert(self, kind: int) -> None:
        assert self._kind == kind or self._kind == _KIND_NONE, "kind mismatch " + str(kind)
        self._kind = kind

    @property
    def name(self) -> str:
        if self._name is None:
            raise ValueError("name is not set")
        return self._name

    def set_name(self, name: str) -> None:
        self._name = name


def describe(value: object | None) -> str:
    if value is None:
        raise ValueError("no value")
    if isinstance(value, int):
        if value < 0:
            raise ValueError("negative " + str(value))
        return "int"
    if isinstance(value, str):
        raise TypeError(f"unsupported str {value}")
    raise KeyError(value)


def overworld(x: str) -> str:
    if x == "":
        raise ValueError("Invalid overworld_" + x)
    if x == "zz":
        raise ValueError("Invalid overworld_" + x + "!", len(x))
    return x


def tagged(log: list[str], tag: str) -> str:
    log.append(tag)
    return tag


def raise_non_literal(log: list[str], n: int) -> None:
    raise ValueError(tagged(log, "first") + "-" + str(n), tagged(log, "second"), n)


def raise_from(err: Exception) -> None:
    raise RuntimeError("wrapped: " + str(err)) from err


def raise_from_literal(err: Exception) -> None:
    raise RuntimeError("wrapped") from err


def raise_in_except(n: int) -> None:
    try:
        overworld("")
    except ValueError:
        raise KeyError("while handling " + str(n))


def raise_user() -> None:
    raise UserError("age", "must be positive")


def raise_spread(items: list[str]) -> None:
    raise ValueError(*items)


def raise_assert_f(n: int) -> None:
    assert n > 10, f"n={n} is too small"


def test_batch_conditions() -> None:
    b = Batch()
    b.begin(_KIND_A, 2)
    b.begin(_KIND_A, 2)
    try:
        b.begin(_KIND_A, 2)
        assert False
    except IndexError as e:
        assert str(e) == "shape batch capacity exceeded"
        assert repr(e) == "IndexError('shape batch capacity exceeded')"
        assert len(e.args) == 1
        assert e.__context__ is None
    try:
        b.begin(_KIND_B, 9)
        assert False
    except AssertionError as e2:
        assert str(e2) == "batch kind changed before flush"
        assert repr(e2) == "AssertionError('batch kind changed before flush')"
    b.begin_assert(_KIND_A)
    try:
        b.begin_assert(_KIND_B)
        assert False
    except AssertionError as e3:
        assert str(e3) == "kind mismatch 2"


def test_property_getter() -> None:
    b = Batch()
    try:
        print(b.name)
        assert False
    except ValueError as e:
        assert str(e) == "name is not set"
    b.set_name("n")
    assert b.name == "n"


def test_narrowed_branches() -> None:
    values: list[object | None] = [None, 5, -3, "s", 2.5]
    out: list[str] = []
    for v in values:
        try:
            out.append(describe(v))
        except ValueError as e:
            out.append("V:" + str(e))
        except TypeError as e2:
            out.append("T:" + str(e2))
        except KeyError as e3:
            out.append("K:" + str(e3))
    assert out == ["V:no value", "int", "V:negative -3", "T:unsupported str s", "K:2.5"]


def test_concatenated_messages() -> None:
    try:
        overworld("")
        assert False
    except ValueError as e:
        assert str(e) == "Invalid overworld_"
    try:
        overworld("zz")
        assert False
    except ValueError as e2:
        assert str(e2) == "('Invalid overworld_zz!', 2)"
        assert len(e2.args) == 2
    assert overworld("ok") == "ok"


def test_non_literal_arguments_order() -> None:
    log: list[str] = []
    try:
        raise_non_literal(log, 7)
        assert False
    except ValueError as e:
        assert log == ["first", "second"]
        assert str(e) == "('first-7', 'second', 7)"
        assert repr(e) == "ValueError('first-7', 'second', 7)"


def test_from_and_context() -> None:
    try:
        overworld("")
    except ValueError as err:
        try:
            raise_from(err)
            assert False
        except RuntimeError as e:
            assert e.__cause__ is err
            assert e.__context__ is err
            assert str(e) == "wrapped: Invalid overworld_"
        try:
            raise_from_literal(err)
            assert False
        except RuntimeError as e2:
            assert e2.__cause__ is err
            assert str(e2) == "wrapped"
    try:
        raise_in_except(3)
        assert False
    except KeyError as e3:
        assert e3.__cause__ is None
        assert e3.__context__ is not None
        assert str(e3.__context__) == "Invalid overworld_"
        assert str(e3) == "'while handling 3'"


def test_user_and_spread() -> None:
    try:
        raise_user()
        assert False
    except UserError as e:
        assert e.field == "age"
        assert str(e) == "must be positive"
    try:
        raise_spread(["a", "b"])
        assert False
    except ValueError as e2:
        assert str(e2) == "('a', 'b')"
        assert len(e2.args) == 2
    try:
        raise_spread([])
        assert False
    except ValueError as e3:
        assert str(e3) == ""


def test_asserts() -> None:
    try:
        raise_assert_f(3)
        assert False
    except AssertionError as e:
        assert str(e) == "n=3 is too small"
    raise_assert_f(11)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_batch_conditions, test_batch_conditions.__name__)
    registry.add_test_method(test_property_getter, test_property_getter.__name__)
    registry.add_test_method(test_narrowed_branches, test_narrowed_branches.__name__)
    registry.add_test_method(test_concatenated_messages, test_concatenated_messages.__name__)
    registry.add_test_method(
        test_non_literal_arguments_order, test_non_literal_arguments_order.__name__
    )
    registry.add_test_method(test_from_and_context, test_from_and_context.__name__)
    registry.add_test_method(test_user_and_spread, test_user_and_spread.__name__)
    registry.add_test_method(test_asserts, test_asserts.__name__)
