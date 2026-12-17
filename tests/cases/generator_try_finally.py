# natpy-test: kind=case expect=run
# summary: generator close on destruction runs finally blocks and bare except handlers (GeneratorExit)
# exercises: 03-semantics/control-flow.md, 02-runtime-library/exceptions.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Iterator

LOG: list[str] = []


# ---- yield in every clause ----

def in_body() -> Iterator[int]:
    try:
        LOG.append("body-start")
        yield 1
        yield 2
        LOG.append("body-end")
    finally:
        LOG.append("fin")


def in_handler() -> Iterator[int]:
    try:
        yield 1
        raise ValueError("boom")
    except ValueError:
        LOG.append("handler-start")
        LOG.append("handler-end")
    finally:
        LOG.append("fin")


def in_else() -> Iterator[int]:
    try:
        yield 1
    except ValueError:
        LOG.append("never")
    else:
        LOG.append("else-start")
        yield 2
        LOG.append("else-end")
    finally:
        LOG.append("fin")


def with_return() -> Iterator[int]:
    try:
        yield 1
        return
    finally:
        LOG.append("fin")
    yield 99


def sub_gen() -> Iterator[int]:
    try:
        yield 10
        yield 11
    finally:
        LOG.append("sub-fin")


def with_yield_from() -> Iterator[int]:
    try:
        yield 1
        yield from sub_gen()
        yield 2
    finally:
        LOG.append("outer-fin")


def nested() -> Iterator[int]:
    try:
        try:
            yield 1
            yield 2
        finally:
            LOG.append("inner-fin")
    finally:
        LOG.append("outer-fin")


def bare_except_returns() -> Iterator[int]:
    try:
        yield 1
        yield 2
    except:
        LOG.append("bare")
        return


def plain_except_ignores_close() -> Iterator[int]:
    try:
        yield 1
        yield 2
    except Exception:
        LOG.append("must-not-run")
    finally:
        LOG.append("fin")


def exception_then_bare_except() -> Iterator[int]:
    try:
        yield 1
        yield 2
    except Exception as e:
        LOG.append("exception " + str(e))
    except:
        LOG.append("bare-after-exception")
        return


def finally_raises() -> Iterator[int]:
    try:
        yield 1
    finally:
        LOG.append("fin")
        raise ValueError("from finally")


def no_protection() -> Iterator[int]:
    LOG.append("start")
    yield 1
    LOG.append("after")
    yield 2


def handler_reraise_after_close() -> Iterator[int]:
    try:
        yield 1
    except:
        LOG.append("bare-reraise")
        raise


# ---- a generator's own body may freely yield even when it is CALLED from
# lexically inside an except:/finally: of an unrelated (non-generator) try --
# yield_forbidden_depth_ resets at every function boundary (FunctionJumpScope,
# checker.cpp), so entering leaf_gen()'s own body walk starts back at 0. (A
# nested `def` cannot itself be a generator at all, independent of this rule
# -- see check_nested_functiondef's own "nested def cannot itself be a
# generator" diagnostic -- so this exercises a top-level generator instead.)

def leaf_gen() -> Iterator[int]:
    yield 1
    yield 2


def calls_generator_in_except() -> list[int]:
    out: list[int] = []
    try:
        raise ValueError("boom")
    except ValueError:
        for v in leaf_gen():
            out.append(v)
    return out


def calls_generator_in_finally() -> list[int]:
    out: list[int] = []
    try:
        pass
    finally:
        for v in leaf_gen():
            out.append(v)
    return out


def start_and_drop() -> None:
    g = in_body()
    assert next(g) == 1
    assert LOG == ["body-start"]


def never_started() -> None:
    h = in_body()


def test_exhaustion_runs_finally_once() -> None:
    LOG.clear()
    got: list[int] = []
    for x in in_body():
        got.append(x)
    assert got == [1, 2]
    assert LOG == ["body-start", "body-end", "fin"]

    LOG.clear()
    got = []
    for x in in_handler():
        got.append(x)
    assert got == [1]
    assert LOG == ["handler-start", "handler-end", "fin"]

    LOG.clear()
    got = []
    for x in in_else():
        got.append(x)
    assert got == [1, 2]
    assert LOG == ["else-start", "else-end", "fin"]

    LOG.clear()
    got = []
    for x in with_return():
        got.append(x)
    assert got == [1]
    assert LOG == ["fin"]


def test_break_while_suspended() -> None:
    got: list[int] = []
    LOG.clear()
    got = []
    for x in in_body():
        got.append(x)
        if len(got) == 1:
            break
    assert got == [1]
    assert LOG == ["body-start", "fin"]

    LOG.clear()
    got = []
    for x in in_else():
        got.append(x)
        if len(got) == 2:
            break
    assert got == [1, 2]
    assert LOG == ["else-start", "fin"]

    LOG.clear()
    got = []
    for x in with_return():
        got.append(x)
        if len(got) == 1:
            break
    assert got == [1]
    assert LOG == ["fin"]

    LOG.clear()
    got = []
    for x in nested():
        got.append(x)
        if len(got) == 1:
            break
    assert got == [1]
    assert LOG == ["inner-fin", "outer-fin"]


def test_yield_from_close() -> None:
    got: list[int] = []
    LOG.clear()
    got = []
    for x in with_yield_from():
        got.append(x)
        if len(got) == 2:
            break
    assert got == [1, 10]
    assert LOG == ["sub-fin", "outer-fin"]

    LOG.clear()
    got = []
    for x in with_yield_from():
        got.append(x)
    assert got == [1, 10, 11, 2]
    assert LOG == ["sub-fin", "outer-fin"]


def test_bare_except_on_close() -> None:
    got: list[int] = []
    LOG.clear()
    got = []
    for x in bare_except_returns():
        got.append(x)
        if len(got) == 1:
            break
    assert got == [1]
    assert LOG == ["bare"]

    LOG.clear()
    got = []
    for x in plain_except_ignores_close():
        got.append(x)
        if len(got) == 1:
            break
    assert got == [1]
    assert LOG == ["fin"]

    LOG.clear()
    got = []
    for x in handler_reraise_after_close():
        got.append(x)
        if len(got) == 1:
            break
    assert got == [1]
    assert LOG == ["bare-reraise"]

    # The close is no NatPy exception: `except Exception` lets it by, to the bare `except:` after it.
    LOG.clear()
    got = []
    for x in exception_then_bare_except():
        got.append(x)
        if len(got) == 1:
            break
    assert got == [1]
    assert LOG == ["bare-after-exception"]


def test_dropped_generators() -> None:
    got: list[int] = []
    LOG.clear()
    start_and_drop()
    assert LOG == ["body-start", "fin"]

    LOG.clear()
    never_started()
    assert LOG == []

    LOG.clear()
    got = []
    for x in no_protection():
        got.append(x)
        if len(got) == 1:
            break
    assert got == [1]
    assert LOG == ["start"]


def test_close_failures_are_unraisable() -> None:
    got: list[int] = []
    LOG.clear()
    got = []
    for x in finally_raises():
        got.append(x)
        if len(got) == 1:
            break
    assert got == [1]
    assert LOG == ["fin"]


def test_generator_call_in_except_or_finally() -> None:
    assert calls_generator_in_except() == [1, 2]
    assert calls_generator_in_finally() == [1, 2]


# ---- `except BaseException` / `except GeneratorExit` see the close, `except Exception` does not ----
def close_base() -> Iterator[int]:
    try:
        yield 1
        yield 2
    except BaseException:
        LOG.append("base")
        raise


def close_base_as() -> Iterator[int]:
    try:
        yield 1
    except BaseException as e:
        LOG.append("as " + type(e).__name__)
        raise


def close_generator_exit() -> Iterator[int]:
    try:
        yield 1
    except (KeyError, GeneratorExit):
        LOG.append("gexit")
        raise


def close_reraise_object() -> Iterator[int]:
    try:
        yield 1
    except GeneratorExit as e:
        LOG.append("reraise obj")
        raise e


def close_exception_only() -> Iterator[int]:
    try:
        yield 1
    except Exception:
        LOG.append("never")
    finally:
        LOG.append("fin")


def base_catches_ordinary() -> Iterator[int]:
    try:
        yield 1
        raise ValueError("v")
    except BaseException as e:
        LOG.append("caught " + type(e).__name__)
    yield 9


def test_base_exception_on_close() -> None:
    LOG.clear()
    for x in close_base():
        break
    assert LOG == ["base"]
    LOG.clear()
    for x in close_base_as():
        break
    assert LOG == ["as GeneratorExit"]
    LOG.clear()
    for x in close_generator_exit():
        break
    assert LOG == ["gexit"]
    LOG.clear()
    for x in close_reraise_object():
        break
    assert LOG == ["reraise obj"]
    LOG.clear()
    for x in close_exception_only():
        break
    assert LOG == ["fin"]
    LOG.clear()
    assert [x for x in base_catches_ordinary()] == [1, 9]
    assert LOG == ["caught ValueError"]


# ---- `del g` closes a generator local; a generator call passed straight to an Iterator parameter ----
def two_steps() -> Iterator[int]:
    try:
        yield 1
        yield 2
    finally:
        LOG.append("closed")


def del_after_first() -> None:
    g = two_steps()
    for x in g:
        LOG.append("got " + str(x))
        break
    del g
    LOG.append("after del")


def count_to(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def total(it: Iterator[int]) -> int:
    s = 0
    for x in it:
        s += x
    return s


def first_or(it: Iterator[int] | None, default: int) -> int:
    if it is None:
        return default
    return next(it)


def test_del_and_iterator_parameters() -> None:
    LOG.clear()
    del_after_first()
    assert LOG == ["got 1", "closed", "after del"]
    assert total(count_to(4)) == 6
    assert first_or(count_to(3), -1) == 0
    assert first_or(None, -1) == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_exhaustion_runs_finally_once, test_exhaustion_runs_finally_once.__name__)
    registry.add_test_method(test_break_while_suspended, test_break_while_suspended.__name__)
    registry.add_test_method(test_yield_from_close, test_yield_from_close.__name__)
    registry.add_test_method(test_bare_except_on_close, test_bare_except_on_close.__name__)
    registry.add_test_method(test_dropped_generators, test_dropped_generators.__name__)
    registry.add_test_method(test_close_failures_are_unraisable, test_close_failures_are_unraisable.__name__)
    registry.add_test_method(
        test_generator_call_in_except_or_finally, test_generator_call_in_except_or_finally.__name__
    )
    registry.add_test_method(test_base_exception_on_close, test_base_exception_on_close.__name__)
    registry.add_test_method(test_del_and_iterator_parameters, test_del_and_iterator_parameters.__name__)
