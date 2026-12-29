# natpy-test: kind=case expect=run
# summary: zlib.crc32 / zlib.adler32 (oracle-differential vectors, chaining),
#          zlib.decompress (streams made by real CPython's `zlib.compress`, both
#          zlib-wrapped and raw-DEFLATE/wbits=-15, an empty-output stream, a
#          corrupt-input-raises-`zlib.error` case) and zlib.compress (round trips
#          at every level and wbits, validation; the compressed bytes themselves
#          are miniz's, not CPython's, so they are never compared)
# exercises: runtime/python/natpy_stdlib/zlib.py, 04-compiler-internals/cpp-glue.md

from __future__ import annotations
import zlib
from test_registry import ITestRegistry


# ---- crc32: CRC-32 test vectors, verified against a real `python3 -c
# "import zlib; zlib.crc32(...)"` session -- CRC-32 is pure deterministic
# integer arithmetic (no platform-dependent floating point), so an exact
# `==` oracle-differential assertion is safe here (implement-stdlib-module
# skill §4's floating-point caveat does not apply).

def test_crc32_vectors() -> None:
    assert zlib.crc32(b"") == 0
    assert zlib.crc32(b"hello") == 907060870
    assert zlib.crc32(b"The quick brown fox jumps over the lazy dog") == 1095738169
    assert zlib.crc32(b"\x00\x01\x02\xffNatPy") == 4248538331


def test_crc32_initial_value_chaining() -> None:
    # crc32(data, value=0) starts fresh; crc32(more, crc32(data)) continues
    # the running checksum across chunks -- must equal the one-shot crc32
    # of the concatenation.
    assert zlib.crc32(b"Nat") == 2932577819
    assert zlib.crc32(b"Py", zlib.crc32(b"Nat")) == zlib.crc32(b"NatPy")
    # An explicit initial value of 0 is identical to the omitted default.
    assert zlib.crc32(b"hello", 0) == zlib.crc32(b"hello")
    # crc32 of zero bytes leaves a chained running value unchanged.
    assert zlib.crc32(b"", 12345) == 12345


# ---- decompress: round-trip against real CPython-`zlib.compress` output --
# COMP is `zlib.compress(DATA, 6)` (zlib-wrapped, RFC 1950, wbits=15
# default); RAW is the same payload compressed via
# `zlib.compressobj(6, zlib.DEFLATED, -15)` (raw DEFLATE, RFC 1951, no
# header/trailer -- the shape ZIP archive members store, per this module's
# docstring). Both are fixed test vectors embedded verbatim, produced by a
# real `python3 -c "import zlib"` session.

DATA: bytes = b"The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. "

COMP: bytes = b"\x78\x9c\x0b\xc9\x48\x55\x28\x2c\xcd\x4c\xce\x56\x48\x2a\xca\x2f\xcf\x53\x48\xcb\xaf\x50\xc8\x2a\xcd\x2d\x28\x56\xc8\x2f\x4b\x2d\x52\x28\x01\x4a\xe7\x24\x56\x55\x2a\xa4\xe4\xa7\xeb\x29\x84\x8c\x2a\x1e\x55\x3c\xaa\x98\xda\x8a\x01\x47\xa5\x43\x1c"

RAW: bytes = b"\x0b\xc9\x48\x55\x28\x2c\xcd\x4c\xce\x56\x48\x2a\xca\x2f\xcf\x53\x48\xcb\xaf\x50\xc8\x2a\xcd\x2d\x28\x56\xc8\x2f\x4b\x2d\x52\x28\x01\x4a\xe7\x24\x56\x55\x2a\xa4\xe4\xa7\xeb\x29\x84\x8c\x2a\x1e\x55\x3c\xaa\x98\xda\x8a\x01"

TRUNCATED: bytes = b"\x78\x9c\x0b\xc9\x48\x55\x28\x2c\xcd\x4c\xce\x56\x48\x2a\xca\x2f\xcf\x53\x48\xcb"


def test_decompress_zlib_wrapped_roundtrip() -> None:
    result: bytes = zlib.decompress(COMP)
    assert len(result) == len(DATA)
    assert (result == DATA)
    # Explicit default wbits=15 is identical to the omitted default.
    assert (zlib.decompress(COMP, 15) == DATA)


def test_decompress_raw_deflate_roundtrip() -> None:
    # wbits=-15: raw DEFLATE, no zlib header/trailer -- the ZIP-member shape.
    result: bytes = zlib.decompress(RAW, -15)
    assert len(result) == len(DATA)
    assert (result == DATA)


def test_decompress_corrupt_data_raises() -> None:
    raised: bool = False
    try:
        zlib.decompress(TRUNCATED)
    except zlib.error:
        raised = True
    assert raised


def test_decompress_empty_raises() -> None:
    # Matches real CPython: zlib.decompress(b"") raises (no valid stream to
    # parse), it does not silently return b"".
    raised: bool = False
    try:
        zlib.decompress(b"")
    except zlib.error:
        raised = True
    assert raised


def test_crc32_of_compressed_bytes() -> None:
    # Sanity: crc32 over an arbitrary binary (non-ASCII-heavy) buffer, not
    # just short ASCII strings.
    assert zlib.crc32(COMP) == 1013291846


HELLO: bytes = b"hello hello hello hello"
FOX3: bytes = b"The quick brown fox jumps over the lazy dog. " * 3

# Streams a live CPython 3.14 `zlib.compress(HELLO/FOX3, level)` produced; the encoder differs from miniz's, the
# format is the same, so decoding them checks the inflater against another deflater's block types.
HELLO_L0: bytes = bytes.fromhex("7801011700e8ff68656c6c6f2068656c6c6f2068656c6c6f2068656c6c6f680308b1")
HELLO_L1: bytes = bytes.fromhex("7801cb48cdc9c957c02001680308b1")
HELLO_L9: bytes = bytes.fromhex("78dacb48cdc9c957c8402701680308b1")
FOX3_L1: bytes = bytes.fromhex(
    "78010bc94855282ccd4cce56482aca2fcf5348cbaf50c82acd2d2856c82f4b2d5228c94855c849acaa5448c94fd753a09d6200f93c3076"
)
FOX3_L9: bytes = bytes.fromhex(
    "78da0bc94855282ccd4cce56482aca2fcf5348cbaf50c82acd2d2856c82f4b2d5228014ae72456552aa4e4a7eb2984d04c3100f93c3076"
)
FOX3_RAW6: bytes = bytes.fromhex(
    "0bc94855282ccd4cce56482aca2fcf5348cbaf50c82acd2d2856c82f4b2d5228c94855c849acaa5448c94fd75308a1996200"
)
EMPTY_ZLIB: bytes = bytes.fromhex("789c030000000001")


def test_adler32_vectors() -> None:
    assert zlib.adler32(b"") == 1
    assert zlib.adler32(b"hello") == 103547413
    assert zlib.adler32(b"hello world") == 436929629
    assert zlib.adler32(b"x" * 100000) == 2116691386
    assert zlib.adler32(bytes(range(256)) * 50) == 1035724905
    # chaining: adler32(more, adler32(first)) is the checksum of the concatenation
    assert zlib.adler32(b"world", zlib.adler32(b"hello ")) == zlib.adler32(b"hello world")
    assert zlib.adler32(b"", 12345) == 12345


def test_decompress_streams_from_another_deflater() -> None:
    assert zlib.decompress(HELLO_L0) == HELLO
    assert zlib.decompress(HELLO_L1) == HELLO
    assert zlib.decompress(HELLO_L9) == HELLO
    assert zlib.decompress(FOX3_L1) == FOX3
    assert zlib.decompress(FOX3_L9) == FOX3
    assert zlib.decompress(FOX3_RAW6, -15) == FOX3


def test_decompress_stream_with_empty_output() -> None:
    # a valid stream that decodes to zero bytes is b"", not an error
    assert zlib.decompress(EMPTY_ZLIB) == b""
    assert zlib.decompress(zlib.compress(b"")) == b""


def _noise(n: int, seed: int) -> bytes:
    # deterministic, poorly compressible bytes (an LCG), the same on both sides
    out: bytearray = bytearray()
    state: int = seed
    i: int = 0
    while i < n:
        state = (state * 1103515245 + 12345) % 2147483648
        out.append((state >> 16) & 0xFF)
        i += 1
    return bytes(out)


def test_compress_roundtrips() -> None:
    samples: list[bytes] = [
        b"",
        b"a",
        HELLO,
        FOX3,
        b"x" * 5000,
        bytes(range(256)) * 20,
        _noise(300, 1),
        _noise(70000, 2),
        (b"abcabcabc" * 4000) + _noise(4000, 3) + (b"zyx" * 9000),
    ]
    for sample in samples:
        for level in [-1, 0, 1, 3, 6, 9]:
            packed: bytes = zlib.compress(sample, level)
            assert zlib.decompress(packed) == sample
            # a zlib stream: the CMF byte is 0x78 and the header is a multiple of 31
            assert packed[0] == 0x78
            assert (packed[0] * 256 + packed[1]) % 31 == 0
            # the trailer is the Adler-32 of the data
            tail: int = (packed[-4] << 24) | (packed[-3] << 16) | (packed[-2] << 8) | packed[-1]
            assert tail == zlib.adler32(sample)
        raw: bytes = zlib.compress(sample, 6, -15)
        assert zlib.decompress(raw, -15) == sample
        assert zlib.decompress(zlib.compress(sample, 6, 12), 12) == sample


def test_compress_sizes() -> None:
    redundant: bytes = b"The quick brown fox jumps over the lazy dog. " * 200
    assert len(zlib.compress(redundant, 6)) < len(redundant) // 10
    assert len(zlib.compress(redundant, 1)) < len(redundant) // 10
    stored: bytes = zlib.compress(redundant, 0)
    assert len(stored) > len(redundant)
    assert len(stored) < len(redundant) + 64
    noise: bytes = _noise(4000, 9)
    assert len(zlib.compress(noise, 9)) < len(noise) + 64
    # known sizes where any DEFLATE encoder must agree: the empty stream and a stored block
    assert zlib.compress(b"", 6) == EMPTY_ZLIB
    assert zlib.compress(HELLO, 0) == HELLO_L0


def test_compress_validation() -> None:
    bad_level: bool = False
    try:
        zlib.compress(b"abc", 10)
    except zlib.error:
        bad_level = True
    assert bad_level
    bad_level_low: bool = False
    try:
        zlib.compress(b"abc", -2)
    except zlib.error:
        bad_level_low = True
    assert bad_level_low
    assert zlib.DEFLATED == 8
    assert zlib.MAX_WBITS == 15
    assert zlib.Z_BEST_SPEED == 1
    assert zlib.Z_BEST_COMPRESSION == 9
    assert zlib.Z_DEFAULT_COMPRESSION == -1
    assert zlib.Z_NO_COMPRESSION == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_crc32_vectors, test_crc32_vectors.__name__)
    registry.add_test_method(test_crc32_initial_value_chaining, test_crc32_initial_value_chaining.__name__)
    registry.add_test_method(test_decompress_zlib_wrapped_roundtrip, test_decompress_zlib_wrapped_roundtrip.__name__)
    registry.add_test_method(test_decompress_raw_deflate_roundtrip, test_decompress_raw_deflate_roundtrip.__name__)
    registry.add_test_method(test_decompress_corrupt_data_raises, test_decompress_corrupt_data_raises.__name__)
    registry.add_test_method(test_decompress_empty_raises, test_decompress_empty_raises.__name__)
    registry.add_test_method(test_crc32_of_compressed_bytes, test_crc32_of_compressed_bytes.__name__)
    registry.add_test_method(test_adler32_vectors, test_adler32_vectors.__name__)
    registry.add_test_method(test_decompress_streams_from_another_deflater, test_decompress_streams_from_another_deflater.__name__)
    registry.add_test_method(test_decompress_stream_with_empty_output, test_decompress_stream_with_empty_output.__name__)
    registry.add_test_method(test_compress_roundtrips, test_compress_roundtrips.__name__)
    registry.add_test_method(test_compress_sizes, test_compress_sizes.__name__)
    registry.add_test_method(test_compress_validation, test_compress_validation.__name__)
