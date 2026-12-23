# The program of test_library_bundle_shared_e2e.py: links library A, library B (built against A) and the stdlib, all
# shared, and checks what crosses their boundaries. Prints one line per check; the script compares them.
from __future__ import annotations

import atexit
import gc

from sharedliba.core import Box, LibError, bump, finalized, make_box, start_worker
from sharedlibb.ext import Derived, make_cycles, make_derived, read_counter, reraise


def at_exit() -> None:
    print("atexit ran")


def __main__() -> int:
    atexit.register(at_exit)
    try:
        reraise()
    except LibError as e:
        print("caught", e)
    made = make_derived()
    print(isinstance(made, Derived), made.name())
    print(made.describe())
    box = make_box(3)
    # A generic's descriptor is one object per process (the registry), wherever the instance was made.
    print(type(box) is type(Box[int](5)), box.item)
    bump()
    bump()
    print("counter", read_counter())
    results: list[int] = []
    worker = start_worker(results)
    worker.join()
    print("worker", results)
    make_cycles(50)
    for _ in range(4):
        gc.collect()
    print("finalized", len(finalized))
    return 0
