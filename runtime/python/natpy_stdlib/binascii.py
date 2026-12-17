# Portions derived from CPython 3.14 (Modules/binascii.c), Copyright (c) 2001 Python Software Foundation;
# All Rights Reserved. Used under the PSF License Agreement Version 2: see NOTICE.
"""binascii -- conversions between binary data and ASCII (docs/05-stdlib/modules.md's
`binascii` row).

The subset `base64` and hex-digest code need, ported from CPython 3.14.6's
`Modules/binascii.c` (lenient decoding of data after complete padding differs from 3.14.0's) in ordinary NatPy Python (no C++ glue): ``a2b_base64`` /
``b2a_base64``, ``hexlify`` / ``unhexlify`` (and their ``b2a_hex`` / ``a2b_hex``
aliases) and ``crc32``. ``a2b_base64`` follows CPython's scanner exactly -- the
lenient mode drops characters outside the alphabet and tolerates stray or
missing padding the way CPython does, ``strict_mode=True`` rejects them with
the same messages -- and ``Error`` is a ``ValueError`` as in CPython.

Arguments are ``bytes`` or ``bytearray`` (and, for the decoders, an ASCII
``str``, as CPython accepts). Deviations: ``hexlify`` takes no ``sep`` /
``bytes_per_sep``, ``b2a_base64`` / ``a2b_base64`` take ``newline`` /
``strict_mode`` as ordinary (positional-or-keyword) parameters, and the
uuencode, quoted-printable, binhex and CRC-hqx functions are not provided.
"""
from __future__ import annotations

from typing import Final

import zlib


class Error(ValueError):
    """Raised on malformed input (CPython's `binascii.Error`, a `ValueError`)."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg)


class Incomplete(Exception):
    """CPython's `binascii.Incomplete`; part of the surface, never raised here."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg)


_BASE64: Final[bytes] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_HEXDIGITS: Final[bytes] = b"0123456789abcdef"


def _as_bytes(data: bytes | bytearray | str) -> bytes:
    """*data* as `bytes`; a `str` must be ASCII."""
    if isinstance(data, str):
        try:
            return data.encode("ascii")
        except UnicodeEncodeError:
            raise ValueError("string argument should contain only ASCII characters")
    return bytes(data)


def _base64_value(c: int) -> int:
    """The 6-bit value of base64 character code *c*, or 64 when it is not one."""
    if c >= 65 and c <= 90:
        return c - 65
    if c >= 97 and c <= 122:
        return c - 71
    if c >= 48 and c <= 57:
        return c + 4
    if c == 43:
        return 62
    if c == 47:
        return 63
    return 64


def b2a_base64(data: bytes | bytearray, newline: bool = True) -> bytes:
    """Base64-encode *data*, with a trailing newline unless *newline* is false."""
    raw: bytes = bytes(data)
    out: bytearray = bytearray()
    n: int = len(raw)
    i: int = 0
    while i + 2 < n:
        triple: int = (raw[i] << 16) | (raw[i + 1] << 8) | raw[i + 2]
        out.append(_BASE64[triple >> 18])
        out.append(_BASE64[(triple >> 12) & 63])
        out.append(_BASE64[(triple >> 6) & 63])
        out.append(_BASE64[triple & 63])
        i += 3
    if n - i == 1:
        last: int = raw[i]
        out.append(_BASE64[last >> 2])
        out.append(_BASE64[(last & 3) << 4])
        out.append(61)
        out.append(61)
    elif n - i == 2:
        pair: int = (raw[i] << 8) | raw[i + 1]
        out.append(_BASE64[pair >> 10])
        out.append(_BASE64[(pair >> 4) & 63])
        out.append(_BASE64[(pair & 15) << 2])
        out.append(61)
    if newline:
        out.append(10)
    return bytes(out)


def a2b_base64(data: bytes | bytearray | str, strict_mode: bool = False) -> bytes:
    """Decode base64 *data*. CPython's `binascii.a2b_base64`: in the default mode characters outside
    the alphabet are skipped and padding is lenient; with *strict_mode* they are `Error`."""
    raw: bytes = _as_bytes(data)
    out: bytearray = bytearray()
    quad_pos: int = 0
    leftchar: int = 0
    pads: int = 0
    n: int = len(raw)
    i: int = 0
    while i < n:
        ch: int = raw[i]
        if ch == 61:
            pads += 1
            if quad_pos >= 2 and quad_pos + pads <= 4:
                i += 1
                continue
            if not strict_mode:
                i += 1
                continue
            if quad_pos == 1:
                break
            if quad_pos == 0 and i == 0:
                raise Error("Leading padding not allowed")
            raise Error("Excess padding not allowed")
        value: int = _base64_value(ch)
        if value >= 64:
            if strict_mode:
                raise Error("Only base64 data is allowed")
            i += 1
            continue
        if pads > 0 and strict_mode:
            if quad_pos + pads == 4:
                raise Error("Excess data after padding")
            raise Error("Discontinuous padding not allowed")
        pads = 0
        if quad_pos == 0:
            quad_pos = 1
            leftchar = value
        elif quad_pos == 1:
            quad_pos = 2
            out.append(((leftchar << 2) | (value >> 4)) & 255)
            leftchar = value & 15
        elif quad_pos == 2:
            quad_pos = 3
            out.append(((leftchar << 4) | (value >> 2)) & 255)
            leftchar = value & 3
        else:
            quad_pos = 0
            out.append(((leftchar << 6) | value) & 255)
            leftchar = 0
        i += 1
    if quad_pos == 1:
        raise Error(
            "Invalid base64-encoded string: number of data characters ("
            + str(len(out) // 3 * 4 + 1)
            + ") cannot be 1 more than a multiple of 4"
        )
    if quad_pos != 0 and quad_pos + pads < 4:
        raise Error("Incorrect padding")
    return bytes(out)


def hexlify(data: bytes | bytearray) -> bytes:
    """The lowercase hexadecimal representation of *data*, as `bytes`."""
    raw: bytes = bytes(data)
    out: bytearray = bytearray()
    for b in raw:
        out.append(_HEXDIGITS[b >> 4])
        out.append(_HEXDIGITS[b & 15])
    return bytes(out)


def b2a_hex(data: bytes | bytearray) -> bytes:
    """Alias of `hexlify`."""
    return hexlify(data)


def _hex_value(c: int) -> int:
    if c >= 48 and c <= 57:
        return c - 48
    if c >= 97 and c <= 102:
        return c - 87
    if c >= 65 and c <= 70:
        return c - 55
    return -1


def unhexlify(hexstr: bytes | bytearray | str) -> bytes:
    """The binary data a hexadecimal string (either case) stands for; an odd length or a non-hex digit is `Error`."""
    raw: bytes = _as_bytes(hexstr)
    n: int = len(raw)
    if n % 2 != 0:
        raise Error("Odd-length string")
    out: bytearray = bytearray()
    i: int = 0
    while i < n:
        high: int = _hex_value(raw[i])
        low: int = _hex_value(raw[i + 1])
        if high < 0 or low < 0:
            raise Error("Non-hexadecimal digit found")
        out.append((high << 4) | low)
        i += 2
    return bytes(out)


def a2b_hex(hexstr: bytes | bytearray | str) -> bytes:
    """Alias of `unhexlify`."""
    return unhexlify(hexstr)


def crc32(data: bytes | bytearray, crc: int = 0) -> int:
    """The CRC-32 of *data*, chained from *crc* (`zlib.crc32`)."""
    return zlib.crc32(bytes(data), crc)
