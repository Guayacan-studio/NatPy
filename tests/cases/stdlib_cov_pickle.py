# natpy-test: kind=case expect=run
# summary: pickle -- the bytes of every integer width and of floats, and reading the memo, single-item and long opcodes
# exercises: runtime/python/natpy_stdlib/pickle.py

from __future__ import annotations
import io
import pickle
from typing import cast
from test_registry import ITestRegistry


def test_number_bytes() -> None:
    edges: list[int] = [0, 255, 256, 65535, 65536, -1, 0x7FFFFFFF, -0x80000000]
    for bits in (31, 32, 39, 40, 47, 55, 62):
        edges.extend([1 << bits, (1 << bits) - 1, -(1 << bits), -(1 << bits) - 1])
    edges.extend([0x7FFFFFFFFFFFFFFF, -0x7FFFFFFFFFFFFFFF - 1])
    for n in edges:
        data: bytes = pickle.dumps(n, 2)
        print(n, data.hex())
        assert cast(int, pickle.loads(data)) == n
    for x in (0.0, -0.0, 1.5, -2.25e300):
        print(x, pickle.dumps(x, 2).hex())


def _shown(data: bytes) -> str:
    return repr(pickle.loads(data))


def test_opcodes() -> None:
    assert _shown(b"\x80\x02]q\x00K\x01a.") == "[1]"
    assert _shown(b"\x80\x02](X\x01\x00\x00\x00aq\x01h\x01r\x05\x01\x00\x00j\x05\x01\x00\x00e.") == "['a', 'a', 'a']"
    assert _shown(b"\x80\x04]\x94(C\x02ab\x94h\x01M\x01\x02\x8a\x00\x8a\x01\xffNe.") == "[b'ab', b'ab', 513, 0, -1, None]"
    assert _shown(b"\x80\x02}X\x01\x00\x00\x00kK\x05s.") == "{'k': 5}"
    long: bytes = b"\x80\x03B\x2c\x01\x00\x00" + b"z" * 300 + b"."
    assert cast(bytes, pickle.loads(long)) == b"z" * 300 and cast(bytes, pickle.loads(pickle.dumps(b"y" * 256))) == b"y" * 256
    assert cast(int, pickle.loads(b"\x80\x02\x8a\x0a\x05" + b"\x00" * 9 + b".")) == 5
    assert cast(int, pickle.load(io.BytesIO(b"\x80\x02K\x07."))) == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_number_bytes, test_number_bytes.__name__)
    registry.add_test_method(test_opcodes, test_opcodes.__name__)
