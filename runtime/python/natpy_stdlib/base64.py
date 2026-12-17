# Portions derived from CPython 3.14 (Lib/base64.py), Copyright (c) 2001 Python Software Foundation;
# All Rights Reserved. Used under the PSF License Agreement Version 2: see NOTICE.
"""base64 -- RFC 4648 data encodings (docs/05-stdlib/modules.md's `base64` row).

CPython 3.14's `Lib/base64.py` over `binascii`, ported to ordinary NatPy
Python: the Base64 family (``b64encode`` / ``b64decode`` with ``altchars``
and ``validate``, ``standard_b64encode`` / ``standard_b64decode``,
``urlsafe_b64encode`` / ``urlsafe_b64decode``, ``encodebytes`` /
``decodebytes``), Base32 (``b32encode`` / ``b32decode`` with ``casefold`` and
``map01``, ``b32hexencode`` / ``b32hexdecode``) and Base16 (``b16encode`` /
``b16decode``). Results are byte for byte CPython's, and a malformed input
raises ``binascii.Error`` (a ``ValueError``) with CPython's messages.

Encoders take ``bytes`` or ``bytearray`` and return ``bytes``; decoders also
take an ASCII ``str``, as in CPython. ``altchars`` and ``map01`` are ``bytes``
(CPython also takes an ASCII ``str``).

Not provided: Ascii85 and Base85 (``a85encode`` / ``b85encode`` and their
decoders), the file-based ``encode`` / ``decode`` and the ``main`` script; the
deprecated ``encodestring`` / ``decodestring`` are gone in CPython too.
"""
from __future__ import annotations

from typing import Final

import binascii


MAXLINESIZE: Final[int] = 76
MAXBINSIZE: Final[int] = (MAXLINESIZE // 4) * 3

_B32_ALPHABET: Final[bytes] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
_B32_HEX_ALPHABET: Final[bytes] = b"0123456789ABCDEFGHIJKLMNOPQRSTUV"


def _decode_data(s: bytes | bytearray | str) -> bytes:
    """*s* as `bytes`; a `str` must be ASCII (`ValueError` otherwise)."""
    if isinstance(s, str):
        try:
            return s.encode("ascii")
        except UnicodeEncodeError:
            raise ValueError("string argument should contain only ASCII characters")
    return bytes(s)


def _translate(data: bytes, source: bytes, target: bytes) -> bytes:
    """*data* with each byte found in *source* replaced by the byte at the same index of *target*."""
    out: bytearray = bytearray()
    for b in data:
        index: int = source.find(b)
        if index >= 0:
            out.append(target[index])
        else:
            out.append(b)
    return bytes(out)


def _check_altchars(altchars: bytes) -> None:
    if len(altchars) != 2:
        raise AssertionError(repr(altchars))


def b64encode(s: bytes | bytearray, altchars: bytes | None = None) -> bytes:
    """Encode *s* in Base64; *altchars* (two bytes) replaces `+` and `/`."""
    encoded: bytes = binascii.b2a_base64(s, False)
    if altchars is not None:
        alt: bytes = altchars
        _check_altchars(alt)
        return _translate(encoded, b"+/", alt)
    return encoded


def b64decode(s: bytes | bytearray | str, altchars: bytes | None = None, validate: bool = False) -> bytes:
    """Decode Base64 *s*. Without *validate*, characters outside the alphabet are discarded before the
    padding check; with it they are `binascii.Error`."""
    data: bytes = _decode_data(s)
    if altchars is not None:
        alt: bytes = altchars
        _check_altchars(alt)
        data = _translate(data, alt, b"+/")
    return binascii.a2b_base64(data, validate)


def standard_b64encode(s: bytes | bytearray) -> bytes:
    """Encode *s* in the standard Base64 alphabet."""
    return b64encode(s)


def standard_b64decode(s: bytes | bytearray | str) -> bytes:
    """Decode standard-alphabet Base64 *s* (non-alphabet characters are discarded)."""
    return b64decode(s)


def urlsafe_b64encode(s: bytes | bytearray) -> bytes:
    """Encode *s* in the URL- and filename-safe alphabet (`-` and `_` for `+` and `/`)."""
    return _translate(b64encode(s), b"+/", b"-_")


def urlsafe_b64decode(s: bytes | bytearray | str) -> bytes:
    """Decode URL-safe Base64 *s*."""
    data: bytes = _translate(_decode_data(s), b"-_", b"+/")
    return b64decode(data)


def _b32encode(alphabet: bytes, s: bytes | bytearray) -> bytes:
    raw: bytes = bytes(s)
    leftover: int = len(raw) % 5
    padded: bytearray = bytearray(raw)
    if leftover != 0:
        k: int = 0
        while k < 5 - leftover:
            padded.append(0)
            k += 1
    out: bytearray = bytearray()
    i: int = 0
    while i < len(padded):
        quantum: int = 0
        j: int = 0
        while j < 5:
            quantum = (quantum << 8) | padded[i + j]
            j += 1
        shift: int = 35
        while shift >= 0:
            out.append(alphabet[(quantum >> shift) & 31])
            shift -= 5
        i += 5
    keep: int = len(out)
    if leftover == 1:
        keep = len(out) - 6
    elif leftover == 2:
        keep = len(out) - 4
    elif leftover == 3:
        keep = len(out) - 3
    elif leftover == 4:
        keep = len(out) - 1
    result: bytearray = bytearray(out[:keep])
    k2: int = keep
    while k2 < len(out):
        result.append(61)
        k2 += 1
    return bytes(result)


def _b32decode(alphabet: bytes, s: bytes | bytearray | str, casefold: bool, map01: bytes | None) -> bytes:
    data: bytes = _decode_data(s)
    if len(data) % 8 != 0:
        raise binascii.Error("Incorrect padding")
    if map01 is not None:
        one: bytes = map01
        if len(one) != 1:
            raise AssertionError(repr(one))
        data = _translate(data, b"01", b"O" + one)
    if casefold:
        data = data.upper()
    total: int = len(data)
    data = data.rstrip(b"=")
    padchars: int = total - len(data)
    out: bytearray = bytearray()
    acc: int = 0
    i: int = 0
    while i < len(data):
        acc = 0
        j: int = i
        while j < i + 8 and j < len(data):
            index: int = alphabet.find(data[j])
            if index < 0:
                raise binascii.Error("Non-base32 digit found")
            acc = (acc << 5) + index
            j += 1
        # a full quantum is 40 bits; a short last one is completed below
        width: int = j - i
        if width == 8:
            b4: int = 4
            while b4 >= 0:
                out.append((acc >> (8 * b4)) & 255)
                b4 -= 1
        i += 8
    if total % 8 != 0 or (padchars != 0 and padchars != 1 and padchars != 3 and padchars != 4 and padchars != 6):
        raise binascii.Error("Incorrect padding")
    if padchars != 0 and len(data) > 0:
        # the last (partial) quantum: pad its bits to 40 and keep the leading bytes
        last: int = acc << (5 * padchars)
        leftover: int = (43 - 5 * padchars) // 8
        k: int = 0
        while k < leftover:
            out.append((last >> (8 * (4 - k))) & 255)
            k += 1
    return bytes(out)


def b32encode(s: bytes | bytearray) -> bytes:
    """Encode *s* in Base32."""
    return _b32encode(_B32_ALPHABET, s)


def b32decode(s: bytes | bytearray | str, casefold: bool = False, map01: bytes | None = None) -> bytes:
    """Decode Base32 *s*; *casefold* accepts lowercase, *map01* maps the digit 1 to `I` or `L` (and 0 to `O`)."""
    return _b32decode(_B32_ALPHABET, s, casefold, map01)


def b32hexencode(s: bytes | bytearray) -> bytes:
    """Encode *s* in the extended-hex Base32 alphabet."""
    return _b32encode(_B32_HEX_ALPHABET, s)


def b32hexdecode(s: bytes | bytearray | str, casefold: bool = False) -> bytes:
    """Decode extended-hex Base32 *s*."""
    return _b32decode(_B32_HEX_ALPHABET, s, casefold, None)


def b16encode(s: bytes | bytearray) -> bytes:
    """Encode *s* in Base16 (uppercase hexadecimal)."""
    return binascii.hexlify(s).upper()


def b16decode(s: bytes | bytearray | str, casefold: bool = False) -> bytes:
    """Decode Base16 *s*; *casefold* accepts lowercase digits."""
    data: bytes = _decode_data(s)
    if casefold:
        data = data.upper()
    for b in data:
        if not ((b >= 48 and b <= 57) or (b >= 65 and b <= 70)):
            raise binascii.Error("Non-base16 digit found")
    return binascii.unhexlify(data)


def encodebytes(s: bytes | bytearray) -> bytes:
    """Encode *s* as lines of at most 76 Base64 characters, each ending in a newline."""
    raw: bytes = bytes(s)
    out: bytearray = bytearray()
    i: int = 0
    while i < len(raw):
        out.extend(binascii.b2a_base64(raw[i:i + MAXBINSIZE]))
        i += MAXBINSIZE
    return bytes(out)


def decodebytes(s: bytes | bytearray) -> bytes:
    """Decode Base64 *s* (any line structure)."""
    return binascii.a2b_base64(s)
