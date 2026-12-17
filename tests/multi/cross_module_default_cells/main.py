from __future__ import annotations

from cells_lib import Registry, calls, f


class Local(Registry):
    def __init__(self) -> None:
        super().__init__()


def __main__() -> int:
    print(calls)
    # One call per statement: the calls share the mutable `tags` default, and C++ leaves the order of a
    # call's own arguments unspecified (MSVC evaluates them right to left).
    r1 = f(1)
    r2 = f(1, c=5)
    r3 = f(2, 3)
    r4 = f(4, tags=["z"])
    print(r1, r2, r3, r4)
    a = Registry()
    b = Local()
    print(Registry.count, Local.count, a.count, Registry.names, Registry.origin, b.origin)
    at_a = a.add(7)
    at_b = b.add(8)
    print(at_a, at_b, a.shared is b.shared, b.shared)
    Registry.count = 40
    print(b.count, calls)
    return 0
