# Entry module: `except (errs.NetError, errs.DiskError, LocalError)` mixes qualified and local members.
from __future__ import annotations
import errs


class LocalError(Exception):
    pass


def raiser(n: int) -> None:
    if n == 0:
        raise errs.NetError(7)
    if n == 1:
        raise errs.DiskError("d")
    if n == 2:
        raise LocalError("l")
    if n == 3:
        raise errs.NetTimeout(9)


def classify(n: int) -> str:
    try:
        raiser(n)
    except (errs.NetError, ValueError) as e:
        return "net:" + str(e)
    except (errs.DiskError, KeyError):
        return "disk"
    except (LocalError, errs.NetError):
        return "local"
    return "none"


def code_of(n: int) -> int:
    try:
        raiser(n)
    except (errs.NetError, errs.NetTimeout) as e:
        # `e` has the members' common class, errs.NetError, so its own field is reachable and holds the
        # code of whichever member was raised.
        return e.code
    except (errs.DiskError, LocalError):
        return -1
    return 0


def __main__() -> int:
    assert classify(0) == "net:net"
    assert classify(1) == "disk"
    assert classify(2) == "local"
    assert classify(3) == "net:net"
    assert classify(4) == "none"
    assert code_of(0) == 7
    assert code_of(3) == 9
    assert code_of(1) == -1
    assert code_of(2) == -1
    assert code_of(4) == 0
    return 0
