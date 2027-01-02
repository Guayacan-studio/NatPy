# natpy-test: kind=case expect=run
# summary: `for b in data` and comprehensions over a `bytes` or a `bytearray` read its storage directly: every byte value,
#   an empty one, `break`, `continue`, `else`, a name rebound in the body, a target bound before the loop, a call or a field
#   as the iterable, and a bytearray the body grows, shrinks, clears or writes, which is read as it is at each step
# exercises: control-flow.md, collections.md
from __future__ import annotations

from test_registry import ITestRegistry


class Packet:
    body: bytes
    log: bytearray

    def __init__(self, body: bytes) -> None:
        self.body = body
        self.log = bytearray()

    def payload(self) -> bytes:
        self.log.append(len(self.body))
        return self.body

    def replay(self) -> int:
        n = 0
        for b in self.log:
            n = n * 10 + b
            self.log = bytearray(b"\x09\x09\x09")
        return n


def checksum(data: bytes) -> int:
    n = 0
    for b in data:
        n = (n * 31 + b) % 65521
    return n


def maybe(data: bytes | None) -> int:
    n = 0
    if data is not None:
        for b in data:
            n += b
    return n


def test_bytes() -> None:
    assert checksum(bytes(range(256))) == 23280
    assert checksum(b"") == 0 and maybe(None) == 0 and maybe(b"\xff\x01") == 256
    seen: list[int] = []
    for b in b"a\x00\xff":
        seen.append(b)
    assert seen == [97, 0, 255]
    b = -1
    for b in b"xyz":
        if b == 121:
            continue
        if b == 122:
            break
    else:
        assert False
    assert b == 122
    for b in b"":
        pass
    else:
        b = 5
    assert b == 5
    data = b"abc"
    n = 0
    for c in data:
        data = b"z" * 10
        n += c
    assert n == 294 and len(data) == 10
    packet = Packet(b"\x01\x02")
    for c in packet.payload():
        n += c
        packet.body = b"none of it"
    assert n == 297 and list(packet.log) == [2]
    assert packet.replay() == 2 and len(packet.log) == 3


def test_comprehensions() -> None:
    data = b"\x01\x02\xfe"
    assert [b * 2 for b in data] == [2, 4, 508]
    assert [b for b in bytearray(data) if b > 1] == [2, 254]
    assert sum(b for b in data) == 257 and max(b for b in data[:2]) == 2
    assert {b: chr(b + 64) for b in data[:2]} == {1: "A", 2: "B"}
    assert [(a, b) for a in data[:2] for b in bytearray(b"\x07\x08")] == [(1, 7), (1, 8), (2, 7), (2, 8)]
    assert any(b == 2 for b in data) and not all(b == 2 for b in data)


def test_bytearray_changed_by_the_body() -> None:
    buf = bytearray(b"\x01\x02\x03")
    n = 0
    for b in buf:
        n += b
        if len(buf) < 6:
            buf.append(b + 10)
    assert n == 42 and list(buf) == [1, 2, 3, 11, 12, 13]
    steps = 0
    for b in buf:
        buf.pop()
        steps += 1
    assert steps == 3 and list(buf) == [1, 2, 3]
    for b in buf:
        buf.clear()
        steps += 1
    assert steps == 4 and len(buf) == 0
    buf = bytearray(b"\x05\x05\x05")
    total = 0
    for b in buf:
        total += b
        buf[2] = 200
        alias = buf
        buf = bytearray(b"\x01")
        buf = alias
    assert total == 210


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bytes, test_bytes.__name__)
    registry.add_test_method(test_comprehensions, test_comprehensions.__name__)
    registry.add_test_method(test_bytearray_changed_by_the_body, test_bytearray_changed_by_the_body.__name__)
