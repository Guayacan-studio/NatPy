# natpy-test: kind=case expect=run
# summary: refcount-elision + closures -- a value captured into a
#   threading.Thread target genuinely escapes the frame and is left owning,
#   so the worker still sees a live object after the spawning function has
#   returned into `.join()`.  (The complementary "captured only by a
#   synchronous stdlib HOF lambda -> does NOT escape" case is a codegen
#   assertion in test_refcount_analysis_e2e.py, since NatPy's
#   `sorted(..., key=lambda)` generic inference is a separate open gap.)
# exercises: refcount-elision.md, control-flow.md §2, concurrency.md

from __future__ import annotations
from test_registry import ITestRegistry
import threading


_seen: list[int] = []


class Payload:
    n: int
    def __init__(self, n: int) -> None:
        self.n = n


def run_worker(payload: Payload) -> int:
    def body() -> None:
        _seen.append(payload.n)
    t = threading.Thread(target=body)
    t.start()
    t.join()
    return len(_seen)


def test_thread_capture_kept_alive() -> None:
    before = len(_seen)
    assert run_worker(Payload(42)) == before + 1
    assert _seen[before] == 42
    assert run_worker(Payload(7)) == before + 2
    assert _seen[before + 1] == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_thread_capture_kept_alive, test_thread_capture_kept_alive.__name__)
