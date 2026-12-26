# The program returns while its thread sleeps: the exit has to wait for it (concurrency.md).
from __future__ import annotations

import time
from threading import Thread


def _work() -> None:
    time.sleep(0.2)
    print("thread ends")


def __main__() -> int:
    Thread(target=_work).start()
    print("main ends")
    return 0
