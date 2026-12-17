# struct.unpack returns a list[object], so it prints as a list where CPython prints a tuple.
# CPython prints: (258,) (1, -1)
# NatPy prints:   [258] [1, -1]
from __future__ import annotations
import struct


def __main__() -> int:
    print(struct.unpack(">H", b"\x01\x02"), struct.unpack("<hh", b"\x01\x00\xff\xff"))
    return 0
