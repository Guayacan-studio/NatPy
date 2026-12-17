from __future__ import annotations
from dataclasses import dataclass


@dataclass
class Packet:
    tag: bytes = b"\x01\xff"
    note: bytes = b"ab"


def header(magic: bytes = b"NP\x00\x7f", width: int = 2) -> bytes:
    return magic * width


def checksum(data: bytes = b"\x00\x01\x02") -> int:
    total: int = 0
    for b in data:
        total += b
    return total
