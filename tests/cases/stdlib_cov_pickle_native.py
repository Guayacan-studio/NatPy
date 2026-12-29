# natpy-test: kind=native-only expect=run
# summary: pickle -- what NatPy's subset refuses (cycles, unsupported values and protocols, class-building opcodes) and
#   its error for each malformed stream, which CPython reports as assorted other exceptions
# exercises: runtime/python/natpy_stdlib/pickle.py

from __future__ import annotations
import pickle


def _load_error(body: bytes) -> str:
    try:
        pickle.loads(body)
    except pickle.UnpicklingError as e:
        return str(e)
    return "nothing"


def _dump_error(value: object | None, protocol: int | None = None) -> str:
    try:
        pickle.dumps(value, protocol)
    except pickle.PicklingError as e:
        return "PicklingError " + str(e)
    except ValueError:
        return "ValueError"
    return "nothing"


def test_refused_values() -> None:
    items: list[object | None] = [1]
    twice: list[object | None] = [items, items]
    assert _dump_error(twice) == "nothing"
    items.append(items)
    assert _dump_error(items).startswith("PicklingError circular") and _dump_error((1, 2)).startswith("PicklingError Can't")
    assert _dump_error(1, 4) == "ValueError" and _dump_error(1, 2) == "nothing"


def test_malformed_streams() -> None:
    cut: str = "truncated pickle stream"
    empty: str = "malformed pickle stream: the stack is empty"
    mismatch: str = "malformed pickle stream: stack type mismatch"
    keys: str = "this module's dict decoding requires str keys"
    cases: list[tuple[bytes, str]] = [
        (b"", cut), (b"\x80", cut), (b"\x80\x02", cut), (b"\x80\x02J\x01", cut), (b"\x80\x02X\x05\x00\x00\x00a", cut),
        (b"K\x01.", "pickle stream does not start with a PROTO opcode"),
        (b"\x80\x02.", "malformed pickle stream: STOP with stack size != 1"),
        (b"\x80\x02K\x01K\x02.", "malformed pickle stream: STOP with stack size != 1"),
        (b"\x80\x02a", empty), (b"\x80\x02K\x01a", empty), (b"\x80\x02e", empty), (b"\x80\x02(e", empty),
        (b"\x80\x02q\x00", empty), (b"\x80\x02K\x01K\x02a", mismatch), (b"\x80\x02K\x01NNs", mismatch),
        (b"\x80\x02}K\x01K\x02s", keys), (b"\x80\x02}(NNu", keys),
        (b"\x80\x02}(Nu", "malformed pickle stream: SETITEMS with odd item count"),
        (b"\x80\x02h\x07", "pickle GET references an unknown memo index"),
        (b"\x80\x02\x8a\x09" + b"\x01" * 9, "pickled int exceeds supported 64-bit range"),
        (b"\x80\x02\x00", "unsupported pickle opcode"),
        (b"\x80\x02cposix\nsystem\n",
         "pickle opcode requires class-instance reconstruction, unsupported by this module"),
    ]
    for data, message in cases:
        assert _load_error(data) == message, message
    assert _load_error(b"\x80\x02).").startswith("pickled tuples are not supported")


def __main__() -> int:
    test_refused_values()
    test_malformed_streams()
    return 0
