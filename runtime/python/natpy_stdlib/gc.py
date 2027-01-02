"""gc -- the garbage collector interface.

Implemented surface:

* ``collect(generation: int = 2) -> int`` -- on the default SGCL backend
  (memory-model.md), forces a full collection cycle and waits for it to
  finish (``sgcl::collector::force_collect(true)``), so every object
  unreachable at the call -- reference cycles included -- is reclaimed and
  its ``__del__`` has run by the time it returns. Under ``--no-gc`` there is
  no cycle collector: it destroys what releases of large structures left for
  later (memory-model.md, section 4b), the calling thread's and what no thread
  has taken on, so that memory nothing uses is free when it returns.
  A ``generation`` outside ``0..2`` raises ``ValueError``, as in CPython.

Deviations from CPython:

* **The return value is always ``0``.** CPython returns the number of
  unreachable objects it found; SGCL does not report one. SGCL is not
  generational either, so every ``generation`` performs the same full cycle.
"""
from __future__ import annotations

from typing import Callable

from natpy import __emit_cpp__


def _run() -> None:
    __emit_cpp__("""
#if !defined(NATPY_RT_NO_GC)
    sgcl::collector::force_collect(true);
#else
    NatPy::rt::release::everything();
#endif
""")


# Called through a variable, as code that may store anything (store-effects.md, section 2): a collection runs the
# ``__del__`` of any class.
_collection: Callable[[], None] = _run


def collect(generation: int = 2) -> int:
    if generation < 0 or generation > 2:
        raise ValueError("invalid generation")
    _collection()
    return 0
