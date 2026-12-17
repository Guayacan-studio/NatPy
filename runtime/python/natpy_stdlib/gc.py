"""gc -- the garbage collector interface.

Implemented surface:

* ``collect(generation: int = 2) -> int`` -- on the default SGCL backend
  (memory-model.md), forces a full collection cycle and waits for it to
  finish (``sgcl::collector::force_collect(true)``), so every object
  unreachable at the call -- reference cycles included -- is reclaimed and
  its ``__del__`` has run by the time it returns. Under ``--no-gc`` it is a
  no-op: intrusive refcounting already reclaims every acyclic object the
  moment its last reference drops, and it has no cycle collector.
  A ``generation`` outside ``0..2`` raises ``ValueError``, as in CPython.

Deviations from CPython:

* **The return value is always ``0``.** CPython returns the number of
  unreachable objects it found; SGCL does not report one. SGCL is not
  generational either, so every ``generation`` performs the same full cycle.
"""
from __future__ import annotations

from natpy import __emit_cpp__


def collect(generation: int = 2) -> int:
    if generation < 0 or generation > 2:
        raise ValueError("invalid generation")
    __emit_cpp__("""
#if !defined(NATPY_RT_NO_GC)
    sgcl::collector::force_collect(true);
#endif
""")
    return 0
