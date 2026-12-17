"""zlib -- checksums and one-shot DEFLATE compression/decompression
(05-stdlib/modules.md's `zlib` row).

A leaf compiler-native binding: CPython's `zlib` is C-only with no
pure-Python fallback, so this binds against vendored **miniz**
(`third_party/miniz/`, a permissively-licensed zlib-API-compatible
single-file library) rather than system `zlib` -- no `find_package(ZLIB)`,
so every CI worker behaves identically. See `third_party/miniz/README.md`
and `runtime/include/natpy_rt/zlib.h` (the C++ glue layer this module calls
through `__emit_cpp__`).

Surface:

- `crc32(data, value=0) -> int` and `adler32(data, value=1) -> int` --
  CPython signature/semantics, including initial-value chaining
  (`crc32(b, crc32(a)) == crc32(a + b)`); the results are unsigned 32-bit
  values in `[0, 2**32)`.
- `compress(data, level=-1, wbits=15) -> bytes` -- **one-shot** compression
  through miniz's DEFLATE encoder. `level` is zlib's (`-1` default = 6, `0`
  stores, `1`..`9`); `wbits` in `[8, 15]` writes a zlib stream (2-byte
  header + Adler-32 trailer, RFC 1950), `[-15, -8]` raw DEFLATE (RFC 1951).
  **The compressed bytes are not CPython's.** The output is a valid stream
  that `decompress` here, CPython's `zlib` and any other inflater read back
  to *data*, but miniz and zlib (and the zlib-ng that CPython 3.14's Windows
  build ships) use different match finders and block splitting, so equal
  inputs and levels give equal *decompressed* bytes and, in general,
  different *compressed* bytes (and different lengths). Compare round trips
  and checksums of the decompressed data, never the compressed bytes.
  `level` outside `[-1, 9]`, or a `wbits` outside `±[8, 15]` (gzip wrappers
  `16..31` and the auto-detect forms `32+` included), raise `error`.
- `decompress(data, wbits=15) -> bytes` -- **one-shot** decompression via
  miniz's `tinfl_decompress_mem_to_heap`. `wbits` has CPython's meaning for
  the supported range: a value in `[8, 15]` selects a zlib-wrapped stream, a
  value in `[-15, -8]` selects raw DEFLATE -- the format ZIP archive members
  store, so `zlib.decompress(member_bytes, -15)` is the shape
  `zipfile.py` needs. gzip-wrapped streams are rejected (`error`), not
  silently misdecoded.
- `error` -- a real `Exception` subclass, raised on corrupt/truncated input
  and on an unsupported `level`/`wbits`.
- The constants `DEFLATED`, `MAX_WBITS`, `DEF_MEM_LEVEL`, `Z_NO_COMPRESSION`,
  `Z_BEST_SPEED`, `Z_BEST_COMPRESSION`, `Z_DEFAULT_COMPRESSION`,
  `Z_DEFAULT_STRATEGY`.
- **Not implemented:** `compressobj`/`decompressobj` (no streaming
  `Compress`/`Decompress` objects), the `strategy`/`memLevel` knobs and
  `zdict`.
"""
from __future__ import annotations

from typing import Final

from natpy import __cpp_include__, __emit_cpp__


DEFLATED: Final[int] = 8
MAX_WBITS: Final[int] = 15
DEF_MEM_LEVEL: Final[int] = 8
Z_NO_COMPRESSION: Final[int] = 0
Z_BEST_SPEED: Final[int] = 1
Z_BEST_COMPRESSION: Final[int] = 9
Z_DEFAULT_COMPRESSION: Final[int] = -1
Z_DEFAULT_STRATEGY: Final[int] = 0


__cpp_include__("<natpy_rt/zlib.h>")


class error(Exception):
    """Raised on corrupt/truncated compressed data, or an unsupported `level`/`wbits`."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg)


def crc32(data: bytes, value: int = 0) -> int:
    """Return the CRC-32 checksum of *data*, chained from *value*.

    Matches CPython: `crc32(data)` starts a fresh checksum (`value`
    defaults to 0); `crc32(more, crc32(data))` continues one across
    successive chunks, so `crc32(a + b) == crc32(b, crc32(a))`.
    """
    n: int = len(data)
    if n == 0:
        # mz_crc32 of zero bytes leaves the running value unchanged --
        # returning early also sidesteps taking `&*data.begin()` of an
        # empty buffer (undefined behavior; std::vector's `end()`
        # iterator is not dereferenceable).
        return value & 0xFFFFFFFF
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::zlib::crc32("
        "&*data->begin(), static_cast<size_t>(n), static_cast<uint32_t>(value)))"
    )


def adler32(data: bytes, value: int = 1) -> int:
    """Return the Adler-32 checksum of *data*, chained from *value*
    (`adler32(more, adler32(data)) == adler32(data + more)`)."""
    n: int = len(data)
    if n == 0:
        return value & 0xFFFFFFFF
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::zlib::adler32("
        "&*data->begin(), static_cast<size_t>(n), static_cast<uint32_t>(value)))"
    )


def _decompress_into(data: bytes, n: int, wbits: int, out: bytearray) -> bool:
    """Raw glue: decompresses *data* via miniz and appends every output
    byte to *out* (`bytearray.append` is the only public entry point into
    its storage available outside its own class -- see collections.md §8;
    this module has no access to `bytearray`'s protected `_storage`, by
    design, same as any other stdlib module). Returns whether decoding
    succeeded.
    """
    ok: bool = False
    __emit_cpp__("""
    {
        unsigned char* buf = nullptr;
        size_t buf_len = 0;
        const unsigned char* src = (n > 0) ? &*data->begin() : nullptr;
        bool success = NatPy::rt::zlib::tinfl_decompress_buffer(
            src, static_cast<size_t>(n), static_cast<int>(wbits), &buf, &buf_len);
        if (success) {
            for (size_t i = 0; i < buf_len; ++i) {
                out->append(static_cast<int64_t>(buf[i]));
            }
            NatPy::rt::zlib::zlib_free(buf);
        }
        ok = success;
    }
    """)
    return ok


def _compress_into(data: bytes, n: int, level: int, wbits: int, out: bytearray) -> bool:
    """Raw glue: compresses *data* via miniz and appends every output byte
    to *out* (see `_decompress_into`). Returns whether encoding succeeded."""
    ok: bool = False
    __emit_cpp__("""
    {
        unsigned char* buf = nullptr;
        size_t buf_len = 0;
        const unsigned char* src = (n > 0) ? &*data->begin() : nullptr;
        bool success = NatPy::rt::zlib::deflate_buffer(
            src, static_cast<size_t>(n), static_cast<int>(level), static_cast<int>(wbits), &buf, &buf_len);
        if (success) {
            for (size_t i = 0; i < buf_len; ++i) {
                out->append(static_cast<int64_t>(buf[i]));
            }
            NatPy::rt::zlib::zlib_free(buf);
        }
        ok = success;
    }
    """)
    return ok


def compress(data: bytes, level: int = -1, wbits: int = 15) -> bytes:
    """Compress *data* in one shot. See the module docstring: the result
    round-trips through `decompress` but its bytes are not CPython's."""
    if level < -1 or level > 9:
        raise error("Bad compression level")
    absolute: int = wbits if wbits >= 0 else -wbits
    if absolute < 8 or absolute > 15:
        raise error("Invalid initialization option")
    out: bytearray = bytearray()
    if not _compress_into(data, len(data), level, wbits, out):
        raise error("Error while compressing data")
    return bytes(out)


def decompress(data: bytes, wbits: int = 15) -> bytes:
    """Decompress *data* (a complete DEFLATE/zlib stream) in one shot.

    See the module docstring for why this is one-shot only (no
    `decompressobj`), and for `wbits`' meaning. Raises `error` on
    corrupt/truncated input or an unsupported `wbits`.
    """
    out: bytearray = bytearray()
    if not _decompress_into(data, len(data), wbits, out):
        raise error("Error -3 while decompressing data: invalid or incomplete deflate stream")
    return bytes(out)
