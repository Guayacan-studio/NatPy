# natpy-test: kind=case expect=run
# summary: uuid module -- UUID value type and uuid4() random-UUID generation
# exercises: 05-stdlib/modules.md §3 (uuid row)

from __future__ import annotations

import uuid
from test_registry import ITestRegistry

_HEX_DIGITS: str = "0123456789abcdef"


def _is_hex_digit(ch: str) -> bool:
    return ch in _HEX_DIGITS


# ---- uuid4_format ----
# str(uuid4()) is the canonical 36-character 8-4-4-4-12 lowercase dashed
# form. Deliberately checked via generic str indexing/`in`, not via a
# uuid-specific `.hex` accessor. This fixture is differential-tested against
# real CPython's own stdlib `uuid` module (the test harness's PYTHONPATH
# never puts natpy_stdlib on the CPython oracle's import path -- `import
# uuid` there really is the system `uuid`). This module's `UUID.hex` /
# `.urn` / `.version` / `.variant` are now `@property` exactly as CPython's
# are (`@property` getters are supported on a `@value_type`), so the
# dedicated `test_uuid_property_accessors` below exercises them directly and
# is real Python on both sides. This particular test still re-derives the
# "32 hex digits, no dashes" shape from `str()` via ordinary `str.replace`.


def test_uuid4_format() -> None:
    u: uuid.UUID = uuid.uuid4()
    s: str = str(u)
    assert len(s) == 36
    assert s[8] == "-"
    assert s[13] == "-"
    assert s[18] == "-"
    assert s[23] == "-"
    i: int = 0
    while i < 36:
        if i != 8 and i != 13 and i != 18 and i != 23:
            assert _is_hex_digit(s[i])
        i += 1


# ---- uuid4_version_and_variant ----
# RFC 4122 version 4: the first hex digit of the third dashed group (string
# index 14) is always '4'. RFC 4122 variant: the first hex digit of the
# fourth dashed group (string index 19) always has its top two bits set to
# '10', i.e. one of 8/9/a/b.


def test_uuid4_version_and_variant() -> None:
    u: uuid.UUID = uuid.uuid4()
    s: str = str(u)
    assert s[14] == "4"
    variant_ch: str = s[19]
    assert variant_ch == "8" or variant_ch == "9" or variant_ch == "a" or variant_ch == "b"


# ---- uuid4_distinct ----


def test_uuid4_distinct() -> None:
    a: uuid.UUID = uuid.uuid4()
    b: uuid.UUID = uuid.uuid4()
    assert a != b


# ---- uuid_hex_digits_match_str ----
# The dash-free digit content derived from str() is internally consistent:
# re-inserting dashes at the canonical 8-4-4-4-12 boundaries reproduces the
# exact same string. This is the "hex round-trips with str()'s digits"
# check from this module's own `hex()` method's contract, phrased through
# generic str operations only (see test_uuid4_format's comment above).


def test_uuid_hex_digits_match_str() -> None:
    u: uuid.UUID = uuid.uuid4()
    s: str = str(u)
    dashless: str = s.replace("-", "")
    assert len(dashless) == 32
    i: int = 0
    while i < 32:
        assert _is_hex_digit(dashless[i])
        i += 1
    rebuilt: str = (
        dashless[0:8] + "-" + dashless[8:12] + "-" + dashless[12:16] + "-"
        + dashless[16:20] + "-" + dashless[20:32]
    )
    assert rebuilt == s


# ---- uuid_eq_and_hash ----


def test_uuid_eq_and_hash() -> None:
    u: uuid.UUID = uuid.uuid4()
    v: uuid.UUID = u
    assert u == v
    assert hash(u) == hash(v)

    seen: set[uuid.UUID] = set()
    seen.add(u)
    assert u in seen

    lookup: dict[uuid.UUID, int] = {}
    lookup[u] = 1
    assert lookup[u] == 1

    other: uuid.UUID = uuid.uuid4()
    assert other not in seen


# ---- uuid_property_accessors ----
# `.hex` / `.urn` / `.version` / `.variant` are `@property` on both this
# module's `UUID` and CPython's, so bare (no-call) access is valid Python
# on both sides of the differential run.


def test_uuid_property_accessors() -> None:
    u: uuid.UUID = uuid.uuid4()
    s: str = str(u)
    h: str = u.hex
    assert len(h) == 32
    assert h == s.replace("-", "")
    assert u.urn == "urn:uuid:" + s
    assert u.version == 4
    assert u.variant == "specified in RFC 4122"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_uuid4_format, test_uuid4_format.__name__)
    registry.add_test_method(test_uuid_property_accessors, test_uuid_property_accessors.__name__)
    registry.add_test_method(test_uuid4_version_and_variant, test_uuid4_version_and_variant.__name__)
    registry.add_test_method(test_uuid4_distinct, test_uuid4_distinct.__name__)
    registry.add_test_method(test_uuid_hex_digits_match_str, test_uuid_hex_digits_match_str.__name__)
    registry.add_test_method(test_uuid_eq_and_hash, test_uuid_eq_and_hash.__name__)
