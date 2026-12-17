# Process exit, in its own process: after `__main__` returns, executor workers drain and non-daemon threads finish
# before any `atexit` callback runs, as in CPython (shared-libraries.md I6, natpy_rt_process_shutdown). A callback
# may still start a thread but no longer submit to an executor. Each step waits for the previous one, so the output
# order is fixed.
from __future__ import annotations

import atexit
import threading
from concurrent.futures import ThreadPoolExecutor

main_returned: threading.Event = threading.Event()
thread_finished: threading.Event = threading.Event()


def late_thread() -> None:
    main_returned.wait()
    print("the non-daemon thread finishes after __main__ returns")
    thread_finished.set()


def late_task() -> None:
    thread_finished.wait()
    print("the queued executor task finishes after the thread")


def from_atexit() -> None:
    print("a thread started by an atexit callback runs")


def at_exit() -> None:
    print("the atexit callback runs last")
    late = threading.Thread(target=from_atexit)
    late.start()
    late.join()
    try:
        ThreadPoolExecutor(max_workers=1).submit(from_atexit)
        print("an executor accepted work after interpreter shutdown")
    except RuntimeError as e:
        print("RuntimeError:", e)


def __main__() -> int:
    atexit.register(at_exit)
    worker = threading.Thread(target=late_thread)
    worker.start()
    executor = ThreadPoolExecutor(max_workers=1)
    executor.submit(late_task)
    print("__main__ returns")
    main_returned.set()
    return 0
