# natpy-test: kind=case expect=run
# summary: bytes/bytearray as real Sequence[int] siblings -- constructors, literals, indexing and slicing, membership, ordering, hashing, truthiness, iteration
# exercises: collections.md §8, builtins.md, unions.md §2, operators-dunders.md

from __future__ import annotations
from dataclasses import dataclass
from test_registry import ITestRegistry
from typing import Iterable, Sequence


LITERAL: bytes = b"AB\x00\xffz"


def total_of(values: Iterable[int]) -> int:
    total: int = 0
    for v in values:
        total += v
    return total


def first_of(values: Sequence[int]) -> int:
    return values[0]


def with_default(data: bytes = b"\x01\x02") -> int:
    return len(data) * 100 + data[1]


@dataclass
class Packet:
    payload: bytes = b"xy"
    tag: bytes = b""


# ---- literals ----

def test_bytes_literals() -> None:
    assert len(LITERAL) == 5
    assert LITERAL[0] == 65 and LITERAL[2] == 0 and LITERAL[3] == 255 and LITERAL[-1] == 122
    assert len(b"") == 0
    assert b"\x00\x00" == bytes(2)
    assert repr(b"") == "b''"
    assert repr(LITERAL) == "b'AB\\x00\\xffz'"
    assert repr(b"a'b") == 'b"a\'b"'
    assert repr(b"a\"b") == "b'a\"b'"
    assert repr(b"a'\"b") == "b'a\\'\"b'"
    assert repr(b"\t\n\r\\") == "b'\\t\\n\\r\\\\'"
    assert repr(bytearray(b"hi\x01")) == "bytearray(b'hi\\x01')"
    assert str(b"ok") == "b'ok'"
    assert f"{LITERAL!r}" == "b'AB\\x00\\xffz'"


# ---- constructors ----

def test_bytes_constructors() -> None:
    assert len(bytes()) == 0
    assert bytes(3) == b"\x00\x00\x00"
    assert bytes([1, 2, 3]) == b"\x01\x02\x03"
    assert bytes(range(4)) == b"\x00\x01\x02\x03"
    assert bytes(b"ab") == b"ab"
    assert bytes(bytearray(b"ab")) == b"ab"
    assert bytes("héllo", "utf-8") == b"h\xc3\xa9llo"
    assert bytes("abc", encoding="utf-8") == b"abc"
    assert bytearray() == bytearray(b"")
    assert bytearray(2) == bytearray(b"\x00\x00")
    assert bytearray([7, 8]) == bytearray(b"\x07\x08")
    assert bytearray(b"xy") == bytearray(b"xy")
    assert bytearray("é", "utf-8") == bytearray(b"\xc3\xa9")
    gen: bytes = bytes(i * 2 for i in range(3))
    assert gen == b"\x00\x02\x04"
    caught: bool = False
    try:
        bytes([256])
    except ValueError:
        caught = True
    assert caught
    caught = False
    try:
        bytes(-1)
    except ValueError:
        caught = True
    assert caught
    caught = False
    try:
        bytes("no encoding")
    except TypeError:
        caught = True
    assert caught


# ---- indexing and slicing ----

def test_bytes_indexing_and_slicing() -> None:
    data: bytes = b"abcdef"
    assert data[0] == 97 and data[5] == 102 and data[-1] == 102 and data[-6] == 97
    assert data[1:3] == b"bc"
    assert data[:2] == b"ab"
    assert data[4:] == b"ef"
    assert data[::2] == b"ace"
    assert data[::-1] == b"fedcba"
    assert data[-3:-1] == b"de"
    assert data[10:] == b""
    assert data[1:5:2] == b"bd"
    ba: bytearray = bytearray(b"abcdef")
    assert ba[1:3] == bytearray(b"bc")
    assert ba[::-1] == bytearray(b"fedcba")
    assert isinstance(data[1:3], bytes)
    caught: bool = False
    try:
        print(data[6])
    except IndexError:
        caught = True
    assert caught
    caught = False
    try:
        print(ba[-7])
    except IndexError:
        caught = True
    assert caught
    key: slice = slice(1, 4)
    assert data[key] == b"bcd"


# ---- membership, ordering, equality, hashing ----

def test_bytes_membership_ordering_hashing() -> None:
    data: bytes = b"AB\x00\xffz"
    assert 65 in data and 255 in data and 0 in data
    assert 3 not in data
    assert b"B\x00" in data
    assert b"Bz" not in data
    assert b"" in data
    assert bytearray(b"B") in data
    assert b"a" < b"b" and b"a" < b"ab" and b"b" > b"ab" and b"a" <= b"a" and b"a" >= b"a"
    assert b"" < b"\x00"
    assert bytearray(b"a") < b"b"
    assert b"ab" == bytearray(b"ab") and bytearray(b"ab") == b"ab"
    assert b"ab" != b"ac"
    assert hash(b"ab") == hash(bytes(bytearray(b"ab")))
    table: dict[bytes, int] = {b"one": 1}
    table[b"two"] = 2
    table[bytes([111, 110, 101])] = 11
    assert table[b"one"] == 11 and len(table) == 2
    members: set[bytes] = {b"a", b"b", b"a"}
    assert len(members) == 2 and b"a" in members
    caught: bool = False
    try:
        print(hash(bytearray(b"k")))
    except TypeError:
        caught = True
    assert caught
    bad_table: dict[bytearray, int] = {}
    caught = False
    try:
        bad_table[bytearray(b"k")] = 1
    except TypeError:
        caught = True
    assert caught and len(bad_table) == 0
    assert isinstance(b"", bytes)
    assert not isinstance(b"", bytearray)
    assert not isinstance(bytearray(b""), bytes)


# ---- operators, truthiness ----

def test_bytes_operators_and_truthiness() -> None:
    assert b"ab" + b"cd" == b"abcd"
    assert b"ab" + bytearray(b"cd") == b"abcd"
    assert bytearray(b"ab") + b"cd" == bytearray(b"abcd")
    assert isinstance(b"ab" + bytearray(b"cd"), bytes)
    assert b"ab" * 3 == b"ababab" and 2 * b"ab" == b"abab" and b"ab" * 0 == b"" and b"ab" * -1 == b""
    assert bytearray(b"ab") * 2 == bytearray(b"abab")
    truthy: int = 0
    if b"x":
        truthy += 1
    if bytearray(b"y"):
        truthy += 1
    if b"":
        truthy += 100
    if bytearray():
        truthy += 100
    if not bytes():
        truthy += 10
    assert truthy == 12
    assert bool(b"a") and not bool(b"") and bool(bytearray(1)) and not bool(bytearray())


# ---- iteration and Sequence[int] conformance ----

def test_bytes_iteration_and_sequences() -> None:
    data: bytes = b"\x01\x02\x03"
    total: int = 0
    for value in data:
        total += value << 40
    assert total == (1 + 2 + 3) << 40
    assert total_of(data) == 6 and total_of(bytearray(data)) == 6 and total_of([1, 2]) == 3
    assert first_of(data) == 1 and first_of(bytearray(b"\x09")) == 9
    assert sum(data) == 6
    assert sorted(b"cab") == [97, 98, 99]
    assert max(data) == 3 and min(data) == 1
    pairs: list[tuple[int, int]] = list(zip(data, b"\x0a\x0b\x0c"))
    assert pairs[2] == (3, 12)
    numbered: list[tuple[int, int]] = list(enumerate(data))
    assert numbered[1] == (1, 2)
    backwards: list[int] = list(reversed(data))
    assert backwards == [3, 2, 1]
    assert list(data) == [1, 2, 3]
    assert [v * 2 for v in data] == [2, 4, 6]
    assert {v for v in data} == {1, 2, 3}
    assert any(v == 2 for v in data) and all(v > 0 for v in data)
    as_seq: Sequence[int] = data
    assert as_seq[1] == 2 and len(as_seq) == 3
    assert as_seq.index(3) == 2 and as_seq.count(2) == 1
    assert data.index(3) == 2 and data.count(2) == 1
    assert data.find(2) == 1 and data.find(9) == -1 and data.rfind(1) == 0
    assert data.find(3, -1) == 2 and data.find(1, 1) == -1
    assert data.hex() == "010203"


# ---- defaults and dataclass fields ----

def test_bytes_defaults_and_fields() -> None:
    assert with_default() == 202
    assert with_default(b"\x05\x06") == 206
    packet: Packet = Packet()
    assert packet.payload == b"xy" and packet.tag == b""
    other: Packet = Packet(b"q", b"t")
    assert other.payload == b"q" and other.tag == b"t"
    assert packet == Packet(b"xy", b"")


# ---- repetition ----

def test_bytes_repetition() -> None:
    for n in range(-1, 70):
        k = max(n, 0)
        r = b"ab\x00" * n
        assert len(r) == 3 * k and r.count(b"ab\x00") == k
        assert n * b"z" == bytes([122] * k)
        ba = bytearray(b"\xffq") * n
        assert len(ba) == 2 * k and ba.count(b"\xffq") == k
    assert b"" * (1 << 62) == b"" and bytearray() * (1 << 62) == b""


def test_bytearray_repetition_in_place() -> None:
    ba = bytearray(b"xy")
    alias = ba
    ba *= 3
    assert alias is ba and alias == b"xyxyxy"
    ba *= 1
    assert alias == b"xyxyxy"
    other = ba * 1
    assert other is not ba and other == ba
    ba *= 0
    assert alias is ba and len(alias) == 0


def test_bytes_repetition_too_long() -> None:
    message = ""
    try:
        b"ab" * (1 << 62)
    except OverflowError as e:
        message = str(e)
    assert message == "repeated bytes are too long"
    raised = 0
    ba = bytearray(b"ab")
    try:
        ba * (1 << 62)
    except MemoryError:
        raised += 1
    try:
        ba *= 1 << 62
    except MemoryError:
        raised += 1
    assert raised == 2 and ba == b"ab"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bytes_literals, test_bytes_literals.__name__)
    registry.add_test_method(test_bytes_constructors, test_bytes_constructors.__name__)
    registry.add_test_method(test_bytes_indexing_and_slicing, test_bytes_indexing_and_slicing.__name__)
    registry.add_test_method(test_bytes_membership_ordering_hashing, test_bytes_membership_ordering_hashing.__name__)
    registry.add_test_method(test_bytes_operators_and_truthiness, test_bytes_operators_and_truthiness.__name__)
    registry.add_test_method(test_bytes_iteration_and_sequences, test_bytes_iteration_and_sequences.__name__)
    registry.add_test_method(test_bytes_defaults_and_fields, test_bytes_defaults_and_fields.__name__)
    registry.add_test_method(test_bytes_repetition, test_bytes_repetition.__name__)
    registry.add_test_method(test_bytearray_repetition_in_place, test_bytearray_repetition_in_place.__name__)
    registry.add_test_method(test_bytes_repetition_too_long, test_bytes_repetition_too_long.__name__)
