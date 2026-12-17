# natpy-test: kind=case expect=run
# summary: try/except hierarchy (LookupError over KeyError/IndexError), exception chaining (explicit and implicit, cycle cut), the identity of a caught or re-raised exception, isinstance-based catch binding, and builtin exception types
# exercises: exceptions.md, exceptions.md §5, memory-model.md's isinstance downcasting, 05-stdlib/scope-triage.md, 05-stdlib/overview.md

from __future__ import annotations
from test_registry import ITestRegistry


# ---- exceptions ----

my_dict: dict[str, int] = dict()


class ValidationError(Exception):
    field: str

    def __init__(self, field: str, msg: str) -> None:
        super().__init__(msg)
        self.field = field


def test_exceptions() -> None:
    caught: bool = False
    try:
        val: int = my_dict['missing_key']
    except KeyError:
        caught = True
    assert caught
    validation_caught: bool = False
    seen_field: str = ''
    try:
        raise ValidationError('age', 'must be positive')
    except ValidationError as e:
        validation_caught = True
        seen_field = e.field
    assert validation_caught
    assert seen_field == 'age'


# ---- exception_chaining ----

class InnerError(Exception):
    tag: str

    def __init__(self, tag: str, msg: str) -> None:
        super().__init__(msg)
        self.tag = tag


class OuterError(Exception):
    tag: str

    def __init__(self, tag: str, msg: str) -> None:
        super().__init__(msg)
        self.tag = tag


def test_exception_chaining() -> None:
    cause_reachable: bool = False
    outer_tag: str = ''
    try:
        try:
            raise InnerError('inner', 'root cause')
        except InnerError as inner:
            raise OuterError('outer', 'wrapped') from inner
    except OuterError as outer:
        outer_tag = outer.tag
        cause_reachable = outer.__cause__ is not None
    assert cause_reachable
    assert outer_tag == 'outer'
    context_reachable: bool = False
    try:
        try:
            raise InnerError('first', 'first failure')
        except InnerError as first_error:
            raise OuterError('second', 'second failure')
    except OuterError as second_error:
        context_reachable = second_error.__context__ is not None
    assert context_reachable
    plain_cause_reachable: bool = True
    try:
        raise InnerError('plain', 'no chaining here')
    except InnerError as plain_error:
        plain_cause_reachable = plain_error.__cause__ is not None
    assert not plain_cause_reachable
    # The chaining fields are writable, on a caught exception and on a handle alike.
    try:
        raise ValueError('v')
    except ValueError as caught:
        caught.__cause__ = KeyError('k')
        assert caught.__cause__ is not None
        caught.__cause__ = None
        assert caught.__cause__ is None
    made = InnerError('made', 'by hand')
    made.__context__ = TypeError('t')
    assert made.__context__ is not None and made.__cause__ is None


# ---- exceptions_isinstance_catch_bound ----

def test_exceptions_isinstance_catch_bound() -> None:
    checked: bool = False
    try:
        raise ZeroDivisionError('boom')
    except ArithmeticError as e:
        checked = True
        assert isinstance(e, ArithmeticError)
        assert isinstance(e, Exception)
        assert not isinstance(e, KeyError)
    assert checked
    print('isinstance on catch-bound ok')


# ---- builtins_exceptions ----

def risky(n: int) -> int:
    if n == 0:
        raise ZeroDivisionError('cannot divide by zero')
    return 100 // n


def unsupported() -> None:
    raise NotImplementedError('not implemented yet')


def test_builtins_exceptions() -> None:
    caught: bool = False
    try:
        risky(0)
        assert False
    except ArithmeticError:
        caught = True
    assert caught
    assert risky(5) == 20
    unsupported_caught: bool = False
    try:
        unsupported()
    except RuntimeError:
        unsupported_caught = True
    assert unsupported_caught


# ---- builtins_std_exceptions ----

items: list[int] = [1, 2, 3]


class RangeError(IndexError):
    context: str

    def __init__(self, context: str) -> None:
        super().__init__(context)
        self.context = context


def test_builtins_std_exceptions() -> None:
    index_caught: bool = False
    try:
        items[10]
    except IndexError:
        index_caught = True
    assert index_caught
    value_caught: bool = False
    try:
        items[0:3:0]
    except ValueError:
        value_caught = True
    assert value_caught
    assertion_caught: bool = False
    try:
        assert 1 == 2
    except AssertionError:
        assertion_caught = True
    assert assertion_caught
    generic_caught_count: int = 0
    try:
        items[10]
    except Exception:
        generic_caught_count = generic_caught_count + 1
    try:
        assert False
    except Exception:
        generic_caught_count = generic_caught_count + 1
    assert generic_caught_count == 2
    subclass_caught: bool = False
    try:
        raise RangeError('bounds check')
    except IndexError:
        subclass_caught = True
    assert subclass_caught


def test_except_base_exception() -> None:
    try:
        raise ValueError("boom")
    except BaseException as e:
        assert type(e).__name__ == "ValueError"
        assert str(e) == "boom"
        assert isinstance(e, ValueError)
        assert not isinstance(e, KeyError)
    caught: bool = False
    try:
        items: list[int] = [1]
        items[5]
    except BaseException:
        caught = True
    assert caught
    try:
        raise RangeError("bounds")
    except BaseException as e2:
        assert isinstance(e2, IndexError)


# ---- exception_identity_and_implicit_chaining ----

class DiskError(Exception):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("disk " + str(code))
        self.code = code


class NetError(Exception):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("net " + str(code))
        self.code = code


def describe(e: Exception) -> str:
    return type(e).__name__ + ":" + str(e)


def raise_in_helper() -> None:
    raise KeyError("helper")


def reraise_current() -> None:
    raise


def test_exception_identity() -> None:
    # A handler binds the raised object itself: a bare `raise`, `raise e` and a handler that does not match all pass
    # the same object on, and storing or passing `e` keeps it.
    original = DiskError(1)
    seen: list[Exception] = []
    try:
        try:
            try:
                raise original
            except NetError:
                assert False
        except DiskError as e:
            seen.append(e)
            assert e is original
            raise
    except DiskError as outer:
        assert outer is original
        assert outer is seen[0]
        assert describe(outer) == "DiskError:disk 1"
    try:
        try:
            raise original
        except DiskError as again:
            raise again
    except DiskError as twice:
        assert twice is original
        assert twice.__context__ is None
    # One handler body serves every member of a tuple, bound with their nearest common class.
    codes: list[int] = []
    for failure in [DiskError(2), NetError(3)]:
        try:
            raise failure
        except (DiskError, NetError) as either:
            assert either is failure
            codes.append(len(str(either)))
    assert codes == [6, 5]
    # A bare `raise` in a function a handler calls re-raises the exception being handled.
    try:
        try:
            raise original
        except DiskError:
            reraise_current()
    except DiskError as from_callee:
        assert from_callee is original
    reraised_nothing: bool = False
    try:
        reraise_current()
    except RuntimeError as nothing:
        reraised_nothing = str(nothing) == "No active exception to reraise"
    assert reraised_nothing


def test_implicit_chaining() -> None:
    # Any raise while an exception is handled -- in the handler, without a bound name, or in a function it calls --
    # records the handled exception as `__context__`; `raise X from Y` records both.
    try:
        try:
            raise ValueError("first")
        except ValueError:
            raise KeyError("second")
    except KeyError as second:
        assert isinstance(second.__context__, ValueError)
        assert str(second.__context__) == "first"
    try:
        try:
            raise DiskError(4)
        except DiskError as handled:
            raise_in_helper()
    except KeyError as from_helper:
        assert isinstance(from_helper.__context__, DiskError)
    cause = NetError(5)
    try:
        try:
            raise DiskError(6)
        except DiskError:
            raise ValueError("wrapped") from cause
    except ValueError as wrapped:
        assert wrapped.__cause__ is cause
        assert isinstance(wrapped.__context__, DiskError)
    try:
        items: list[int] = []
        try:
            raise DiskError(7)
        except DiskError:
            items[3]
    except IndexError as runtime_raised:
        assert isinstance(runtime_raised.__context__, DiskError)
    # Raising an exception that already sits in the handled one's context chain cuts the link that would close a
    # cycle, as CPython does.
    try:
        try:
            raise DiskError(8)
        except DiskError as a:
            raise NetError(9)
    except NetError as b:
        first = b.__context__
        assert isinstance(first, DiskError)
        try:
            raise first
        except DiskError as a2:
            assert a2 is first
            assert a2.__context__ is b
            assert b.__context__ is None


class MissingName(LookupError):
    pass


def lookup_kind(e: LookupError) -> str:
    return type(e).__name__


def test_lookup_error_hierarchy() -> None:
    d: dict[str, int] = {}
    caught: list[str] = []
    try:
        d["x"]
    except LookupError as e:
        caught.append(lookup_kind(e) + ":" + repr(e))
    try:
        items[10]
    except LookupError as e:
        caught.append(lookup_kind(e))
    try:
        raise MissingName("n")
    except LookupError as e:
        caught.append(lookup_kind(e) + ":" + str(e))
    try:
        raise LookupError("plain")
    except (ValueError, LookupError) as e:
        caught.append(type(e).__name__ + ":" + str(e))
    try:
        try:
            d["y"]
        except ValueError:
            caught.append("wrong")
    except KeyError as e:
        caught.append("outer " + repr(e))
    assert caught == ["KeyError:KeyError('x')", "IndexError", "MissingName:n", "LookupError:plain", "outer KeyError('y')"]
    held: LookupError = KeyError("k")
    assert isinstance(held, KeyError) and not isinstance(held, IndexError)
    assert isinstance(IndexError("i"), LookupError)
    assert issubclass(KeyError, LookupError) and issubclass(IndexError, LookupError)
    assert issubclass(LookupError, Exception) and not issubclass(LookupError, KeyError)
    t: type[LookupError] = IndexError
    assert t.__name__ == "IndexError" and issubclass(t, LookupError)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_exceptions, test_exceptions.__name__)
    registry.add_test_method(test_exception_chaining, test_exception_chaining.__name__)
    registry.add_test_method(test_exceptions_isinstance_catch_bound, test_exceptions_isinstance_catch_bound.__name__)
    registry.add_test_method(test_builtins_exceptions, test_builtins_exceptions.__name__)
    registry.add_test_method(test_builtins_std_exceptions, test_builtins_std_exceptions.__name__)
    registry.add_test_method(test_except_base_exception, test_except_base_exception.__name__)
    registry.add_test_method(test_exception_identity, test_exception_identity.__name__)
    registry.add_test_method(test_implicit_chaining, test_implicit_chaining.__name__)
    registry.add_test_method(test_lookup_error_hierarchy, test_lookup_error_hierarchy.__name__)
