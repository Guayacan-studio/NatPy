from __future__ import annotations
from defs import Base


# A bare `super().__init__()` call: `Base`'s own `items` param falls back to its declared
# default (`None`), rendered from `Base`'s own param in terms of `Base<int64_t>`.
class BareSubclass(Base[int]):
    def __init__(self) -> None:
        super().__init__()


# A real forwarded value: `items` is a plain Name forward from `ForwardingSubclass`'s own
# param into `Base`'s.
class ForwardingSubclass(Base[str]):
    def __init__(self, items: list[str]) -> None:
        super().__init__(items)


def __main__() -> int:
    seeded: ForwardingSubclass = ForwardingSubclass(["a", "b", "c"])
    assert len(seeded) == 3
    assert seeded[0] == "a"
    assert seeded[2] == "c"
    seeded.append("d")
    assert len(seeded) == 4
    assert seeded[3] == "d"
    bare = BareSubclass()
    assert len(bare) == 0
    return 0
