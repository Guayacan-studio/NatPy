# natpy-test: kind=case expect=run
# summary: concurrent.futures -- ThreadPoolExecutor.map/submit/shutdown/`with`, Future
#          result/exception/done (an exception keeps its class across the thread, and every result() raises it), a
#          result(timeout) TimeoutError on a task blocked by an Event, wait() with
#          ALL_COMPLETED/FIRST_COMPLETED/FIRST_EXCEPTION, as_completed(), `-> None` callables
#          (map yields Nones, a `Future[None]` annotation, `is None`/`== None` on their results),
#          an executor whose last reference dies inside its own task, shutdown(wait=False)
#          returning before a blocked task, and a parallel sum over disjoint ranges of an array('f').
#          Oracle-differential: every check is order-independent or ordered by map itself.
# exercises: runtime/python/natpy_stdlib/concurrent/futures.py; docs/03-semantics/concurrency.md

from __future__ import annotations

from array import array
from concurrent.futures import (ALL_COMPLETED, FIRST_COMPLETED, FIRST_EXCEPTION, Future, ThreadPoolExecutor,
                                as_completed, wait)
import time
from threading import Event, Lock
from typing import Callable

from test_registry import ITestRegistry


_touched: list[int] = [0]


def _square(x: int) -> int:
    return x * x


def _label(x: int) -> str:
    return "item-" + str(x)


def _fail_on_three(x: int) -> int:
    if x == 3:
        raise KeyError("three")
    return x


def _square_job(x: int) -> Callable[[], int]:
    return lambda: _square(x)


def _touch(x: int) -> None:
    _touched[0] = _touched[0] + x


def test_map_preserves_order() -> None:
    with ThreadPoolExecutor(max_workers=1) as one:
        assert list(one.map(_square, range(6))) == [0, 1, 4, 9, 16, 25]
    with ThreadPoolExecutor(max_workers=4) as four:
        assert list(four.map(_square, range(50))) == [i * i for i in range(50)]
        assert list(four.map(_label, [3, 1, 2])) == ["item-3", "item-1", "item-2"]
        offset: int = 10
        assert list(four.map(lambda v: v + offset, [1, 2, 3])) == [11, 12, 13]


def test_map_reraises_at_the_failing_item() -> None:
    seen: list[int] = []
    with ThreadPoolExecutor(max_workers=3) as ex:
        results = ex.map(_fail_on_three, [1, 2, 3, 4])
        try:
            for r in results:
                seen.append(r)
            assert False
        except KeyError as e:
            assert str(e) == "'three'"
    assert seen == [1, 2]


def test_submit_result_exception_done() -> None:
    ex = ThreadPoolExecutor(max_workers=2)
    ok = ex.submit(lambda: _square(7))
    bad = ex.submit(lambda: _fail_on_three(3))
    assert ok.result() == 49
    assert ok.exception() is None
    assert ok.done()
    assert not ok.cancelled()
    err = bad.exception()
    assert err is not None
    assert isinstance(err, KeyError)
    try:
        bad.result()
        assert False
    except KeyError:
        pass
    ex.shutdown()
    try:
        ex.submit(lambda: 1)
        assert False
    except RuntimeError as e:
        assert str(e) == "cannot schedule new futures after shutdown"


def test_an_error_reaches_every_handler() -> None:
    with ThreadPoolExecutor(1) as ex:
        bad = ex.submit(lambda: _fail_on_three(3))
        caught = 0
        for _ in range(3):
            try:
                bad.result()
            except KeyError as e:
                assert e is bad.exception()
                caught += 1

        # A clause that does not match passes it on.
        try:
            try:
                bad.result()
            except ValueError:
                assert False
        except Exception:
            caught += 1

        try:
            bad.result()
        except (ValueError, KeyError):
            caught += 1

    assert caught == 5


def test_none_returning_callables() -> None:
    _touched[0] = 0
    guard = Lock()

    def add(x: int) -> None:
        with guard:
            _touch(x)

    with ThreadPoolExecutor(max_workers=4) as ex:
        nones = list(ex.map(add, range(1, 11)))
        assert len(nones) == 10
        assert str(nones[0]) == "None"
        f = ex.submit(lambda: add(100))
        assert str(f.result()) == "None"
    assert _touched[0] == 155


def test_result_timeout() -> None:
    gate = Event()
    with ThreadPoolExecutor(max_workers=1) as ex:
        blocked = ex.submit(lambda: gate.wait(5.0))
        try:
            blocked.result(timeout=0.05)
            assert False
        except TimeoutError:
            pass
        assert not blocked.done()
        gate.set()
        assert blocked.result() == True


def test_wait_modes() -> None:
    gate = Event()
    with ThreadPoolExecutor(max_workers=3) as ex:
        quick = ex.submit(lambda: 1)
        slow = ex.submit(lambda: 2 if gate.wait(5.0) else 0)
        done, not_done = wait([quick, slow], return_when=FIRST_COMPLETED)
        assert quick in done
        assert slow in not_done
        bad = ex.submit(lambda: _fail_on_three(3))
        done2, not_done2 = wait([bad, slow], return_when=FIRST_EXCEPTION)
        assert bad in done2
        assert slow in not_done2
        done3, not_done3 = wait([slow], timeout=0.05)
        assert len(done3) == 0
        assert len(not_done3) == 1
        gate.set()
        done4, not_done4 = wait([quick, slow, bad], return_when=ALL_COMPLETED)
        assert len(done4) == 3
        assert len(not_done4) == 0


def test_as_completed() -> None:
    with ThreadPoolExecutor(max_workers=4) as ex:
        fs: list[Future[int]] = [ex.submit(_square_job(n)) for n in range(5)]
        values: list[int] = []
        for f in as_completed(fs):
            values.append(f.result())
        assert sorted(values) == [0, 1, 4, 9, 16]
    gate = Event()
    with ThreadPoolExecutor(max_workers=1) as ex2:
        stuck = ex2.submit(lambda: gate.wait(5.0))
        try:
            for _ in as_completed([stuck], timeout=0.05):
                pass
            assert False
        except TimeoutError as e:
            assert str(e) == "1 (of 1) futures unfinished"
        gate.set()


def test_parallel_range_sum() -> None:
    data = array("f", [float(i % 7) for i in range(4000)])
    chunk: int = 1000

    def partial(start: int) -> float:
        total: float = 0.0
        for i in range(start, start + chunk):
            total += data[i]
        return total

    with ThreadPoolExecutor(max_workers=4) as ex:
        parts = list(ex.map(partial, range(0, 4000, chunk)))
    assert len(parts) == 4
    assert sum(parts) == float(sum(i % 7 for i in range(4000)))


def _noop() -> None:
    pass


def test_none_futures_compare_as_none() -> None:
    with ThreadPoolExecutor(max_workers=2) as ex:
        f: Future[None] = ex.submit(_noop)
        r = f.result()
        assert r is None
        assert not (r is not None)
        assert r == None
        assert not (r != None)
        fs: list[Future[None]] = [ex.submit(_noop) for _ in range(3)]
        assert [str(x.result()) for x in fs] == ["None", "None", "None"]


class _Holder:
    ex: ThreadPoolExecutor | None

    def __init__(self) -> None:
        self.ex = None


def _submit_self_dropping(h: _Holder) -> Future[int]:
    ex = ThreadPoolExecutor(2)
    h.ex = ex

    def body() -> int:
        time.sleep(0.01)
        e = h.ex
        h.ex = None
        return 1 if e is not None else 0

    return ex.submit(body)


def test_executor_dropped_by_its_own_task() -> None:
    total: int = 0
    for _ in range(20):
        h = _Holder()
        total += _submit_self_dropping(h).result()
        time.sleep(0.02)
    assert total == 20


def _start_unjoined(ev: Event) -> Future[bool]:
    ex = ThreadPoolExecutor(1)
    f = ex.submit(lambda: ev.wait(5.0))
    ex.shutdown(wait=False)
    return f


def test_shutdown_without_wait_returns() -> None:
    ev = Event()
    f = _start_unjoined(ev)
    assert not f.done()
    ev.set()
    assert f.result() == True


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_none_futures_compare_as_none, test_none_futures_compare_as_none.__name__)
    registry.add_test_method(test_executor_dropped_by_its_own_task, test_executor_dropped_by_its_own_task.__name__)
    registry.add_test_method(test_shutdown_without_wait_returns, test_shutdown_without_wait_returns.__name__)
    registry.add_test_method(test_map_preserves_order, test_map_preserves_order.__name__)
    registry.add_test_method(test_map_reraises_at_the_failing_item, test_map_reraises_at_the_failing_item.__name__)
    registry.add_test_method(test_submit_result_exception_done, test_submit_result_exception_done.__name__)
    registry.add_test_method(test_an_error_reaches_every_handler, test_an_error_reaches_every_handler.__name__)
    registry.add_test_method(test_none_returning_callables, test_none_returning_callables.__name__)
    registry.add_test_method(test_result_timeout, test_result_timeout.__name__)
    registry.add_test_method(test_wait_modes, test_wait_modes.__name__)
    registry.add_test_method(test_as_completed, test_as_completed.__name__)
    registry.add_test_method(test_parallel_range_sum, test_parallel_range_sum.__name__)
