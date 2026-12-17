from __future__ import annotations

from framing import Packet, checksum, header


def __main__() -> int:
    assert header() == b"NP\x00\x7fNP\x00\x7f"
    assert header(b"x", 3) == b"xxx"
    # A skipped bytes default is filled in from the producer's literal.
    assert header(width=3) == b"NP\x00\x7f" * 3
    assert header(width=0) == b""
    assert checksum() == 3
    assert checksum(b"\xff\xff") == 510
    p = Packet()
    assert p.tag == b"\x01\xff"
    assert p.note == b"ab"
    q = Packet(b"z")
    assert q.tag == b"z"
    assert Packet(b"a", b"b").note == b"b"
    return 0
