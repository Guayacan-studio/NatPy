"""zipfile -- read-only ZIP archive access, scoped to a real game's real use.

docs/05-stdlib/modules.md's `zipfile` row. Unlike most stdlib modules here,
CPython's `zipfile` has no single C primitive to bind against -- it is
built from scratch in ordinary NatPy Python, the same way as `struct.py`,
over the two building blocks that already exist: `struct` (binary header
packing/unpacking) and `zlib` (`crc32`/one-shot raw-DEFLATE `decompress`,
`natpy_stdlib/zlib.py`, whose own docstring already anticipated this:
"the format ZIP archive members actually store, so
`zlib.decompress(member_bytes, -15)` is the shape `engine/zipfile.py`
needs").

Scope, deliberately narrow -- derived from a real game's actual (and only)
consumer, `game/engine/datafile.py`, and from how its one real archive
(`assets.pak`) is produced (`builder/utils.py::make_archive_with_password`,
which runs on the *host* machine under real CPython, never through this
module):

- **Read-only.** No `write`/`writestr`, no write-mode constructor --
  `Loader._open` (a real game's only caller reachable through `DataFile`)
  already rejects any non-`"r"` mode before it would ever reach here, so a
  write path would be permanently dead code.
- **`ZIP_STORED` and `ZIP_DEFLATED` only.** `make_archive_with_password`
  hardcodes `ZIP_DEFLATED` (method 8) for every member; `ZIP_STORED` is
  supported too since it is the trivial pass-through case, but
  `ZIP_BZIP2`/`ZIP_LZMA` are not implemented -- no known producer ever
  emits them.
- **No zip64.** `make_archive_with_password` never emits a zip64
  end-of-central-directory record or locator, so this module parses only
  the plain (< 4 GiB, < 65535 entries, no archive comment) end-of-central-
  directory record.
- **Traditional ZipCrypto password decryption only** (`setpassword`),
  matching `make_archive_with_password`'s own `_ZipCrypto` encryptor --
  no AES.
- **Filenames are always decoded as UTF-8**, regardless of the general-
  purpose "language encoding" flag bit -- `make_archive_with_password`
  never sets that bit, and every real member name it writes is a plain
  ASCII relative path, which decodes identically under UTF-8 or cp437
  anyway. A cp437 codec is not implemented.
- **Each member is decompressed in one shot** on `open()`, not streamed --
  `zlib.decompress` is one-shot only (no `decompressobj`/`.flush()`
  protocol), which fits `assets.pak` members (individual game assets, not
  multi-gigabyte streams). The returned file object is a real `RawIOBase`
  (so a real game's own `BufferedReader`/`BufferedRandom`/`TextIOWrapper`
  wrapping in `datafile.py` keeps working) backed by the fully-decompressed
  bytes in memory, supporting `read`/`seek`/`tell`.
"""
from __future__ import annotations

from typing import cast

import struct
import zlib
from io import FileIO
from io import RawIOBase
from io import UnsupportedOperation

ZIP_STORED: int = 0
ZIP_DEFLATED: int = 8

_SIG_END_ARCH: bytes = b"PK\x05\x06"
_SIG_CENT_DIR: bytes = b"PK\x01\x02"
_SIG_FILE_HDR: bytes = b"PK\x03\x04"

_SZ_END_ARCH: int = 22
_SZ_CENT_DIR: int = 46
_SZ_FILE_HDR: int = 30

_EOCD_FMT: str = "<4sHHHHIIH"
_CENT_DIR_FMT: str = "<4sHHHHHHIIIHHHHHII"
_FILE_HDR_FMT: str = "<4sHHHHHIIIHH"

_MASK_ENCRYPTED: int = 1 << 0
_MASK_UTF_FILENAME: int = 1 << 11


def _bytes_slice(data: bytes, start: int, end: int) -> bytes:
    """`data[start:end]`, spelled without slice syntax -- `bytes`/`bytearray`
    only support plain integer indexing at the codegen level, never slicing
    (`docs/02-runtime-library/collections.md` §8), so every byte-range
    extraction in this module goes through this loop instead (the same
    per-byte-append idiom `struct.py`'s own `unpack_from` uses for its `s`
    format character)."""
    result: bytearray = bytearray()
    i: int = start
    while i < end:
        result.append(data[i])
        i += 1
    return bytes(result)


class BadZipFile(Exception):
    def __init__(self, msg: str) -> None:
        super().__init__(msg)


class ZipInfo:
    """Metadata for one archive member, as read from the central directory."""

    filename: str
    compress_type: int
    compress_size: int
    file_size: int
    header_offset: int
    flag_bits: int
    crc: int

    def __init__(self, filename: str) -> None:
        self.filename = filename
        self.compress_type = ZIP_STORED
        self.compress_size = 0
        self.file_size = 0
        self.header_offset = 0
        self.flag_bits = 0
        self.crc = 0


# ============================================================
# Traditional ZipCrypto decryption -- mirrors builder/utils.py's `_ZipCrypto`
# encryptor (both sides of the same well-known, non-cryptographically-strong
# ZIP algorithm; see PKWARE's APPNOTE.TXT §6.1).
# ============================================================


def _build_crc_table() -> list[int]:
    table: list[int] = []
    i: int = 0
    while i < 256:
        crc: int = i
        j: int = 0
        while j < 8:
            if crc & 1:
                crc = (crc >> 1) ^ 0xEDB88320
            else:
                crc = crc >> 1
            j += 1
        table.append(crc)
        i += 1
    return table


_CRC_TABLE: list[int] = _build_crc_table()


class _ZipDecrypter:
    """Maintains ZipCrypto's three 32-bit key state variables."""

    _key0: int
    _key1: int
    _key2: int

    def __init__(self, pwd: bytes) -> None:
        self._key0 = 305419896
        self._key1 = 591751049
        self._key2 = 878082192
        n: int = len(pwd)
        i: int = 0
        while i < n:
            self._update_keys(pwd[i])
            i += 1

    def _update_keys(self, byte: int) -> None:
        self._key0 = (self._key0 >> 8) ^ _CRC_TABLE[(self._key0 ^ byte) & 0xFF]
        self._key1 = (self._key1 + (self._key0 & 0xFF)) & 0xFFFFFFFF
        self._key1 = (self._key1 * 134775813 + 1) & 0xFFFFFFFF
        self._key2 = (self._key2 >> 8) ^ _CRC_TABLE[(self._key2 ^ (self._key1 >> 24)) & 0xFF]

    def decrypt(self, data: bytes) -> bytes:
        """Decrypts *data*, advancing the internal key state one byte at a time."""
        result: bytearray = bytearray()
        n: int = len(data)
        i: int = 0
        while i < n:
            k: int = self._key2 | 2
            c: int = data[i] ^ (((k * (k ^ 1)) >> 8) & 0xFF)
            result.append(c)
            self._update_keys(c)
            i += 1
        return bytes(result)


# ============================================================
# _ZipExtFile -- read-only in-memory file-like object for a decompressed member
# ============================================================


class _ZipExtFile(RawIOBase):
    """A `RawIOBase` over one member's already fully-decompressed bytes.

    Unlike CPython's real `zipfile.ZipExtFile`, this never decompresses
    incrementally -- `ZipFile.open()` already did that in one shot before
    constructing this, per the module docstring's scope note.
    """

    _data: bytes
    _pos: int
    _closed: bool
    name: str

    def __init__(self, data: bytes, name: str) -> None:
        self._data = data
        self._pos = 0
        self._closed = False
        self.name = name

    def _check_closed(self) -> None:
        if self._closed:
            raise ValueError("I/O operation on closed file.")

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        self._closed = True

    def readable(self) -> bool:
        self._check_closed()
        return True

    def writable(self) -> bool:
        self._check_closed()
        return False

    def seekable(self) -> bool:
        self._check_closed()
        return True

    def write(self, data: bytes) -> int:
        raise UnsupportedOperation("write")

    def tell(self) -> int:
        self._check_closed()
        return self._pos

    def seek(self, pos: int, whence: int = 0) -> int:
        self._check_closed()
        new_pos: int
        if whence == 0:
            new_pos = pos
        elif whence == 1:
            new_pos = self._pos + pos
        elif whence == 2:
            new_pos = len(self._data) + pos
        else:
            raise ValueError("invalid whence")
        if new_pos < 0:
            new_pos = 0
        self._pos = new_pos
        return self._pos

    def read(self, size: int = -1) -> bytes:
        self._check_closed()
        n: int = len(self._data)
        if size < 0:
            result: bytes = _bytes_slice(self._data, self._pos, n)
            self._pos = n
            return result
        end: int = self._pos + size
        if end > n:
            end = n
        result = _bytes_slice(self._data, self._pos, end)
        self._pos = end
        return result

    def flush(self) -> None:
        self._check_closed()

    def truncate(self, size: int | None = None) -> int:
        self._check_closed()
        raise UnsupportedOperation("truncate")


# ============================================================
# ZipFile -- read-only archive access
# ============================================================


class ZipFile:
    """Read-only ZIP archive with optional traditional-encryption support.

    See the module docstring for the exact supported subset (`ZIP_STORED`/
    `ZIP_DEFLATED`, no zip64, ZipCrypto only).
    """

    _fp: FileIO
    _entries: dict[str, ZipInfo]
    _names: list[str]
    _pwd: bytes | None
    _closed: bool

    def __init__(self, path: str) -> None:
        self._fp = FileIO(path, "rb")
        self._entries = {}
        self._names = []
        self._pwd = None
        self._closed = False
        try:
            self._read_central_directory()
        except Exception:
            self._fp.close()
            self._closed = True
            raise

    def __enter__(self) -> ZipFile:
        return self

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.close()

    def close(self) -> None:
        if not self._closed:
            self._fp.close()
            self._closed = True

    def setpassword(self, pwd: bytes) -> None:
        self._pwd = pwd if len(pwd) > 0 else None

    def namelist(self) -> list[str]:
        return list(self._names)

    def getinfo(self, name: str) -> ZipInfo:
        info: ZipInfo | None = self._entries.get(name)
        if info is None:
            raise KeyError("There is no item named " + repr(name) + " in the archive")
        return info

    def _read_central_directory(self) -> None:
        self._fp.seek(0, 2)
        file_size: int = self._fp.tell()
        if file_size < _SZ_END_ARCH:
            raise BadZipFile("File is not a zip file")

        self._fp.seek(-_SZ_END_ARCH, 2)
        eocd: bytes = self._fp.read(_SZ_END_ARCH)
        if len(eocd) != _SZ_END_ARCH:
            raise BadZipFile("File is not a zip file")

        fields: tuple[object, ...] = struct.unpack(_EOCD_FMT, eocd)
        if cast(bytes, fields[0]) != _SIG_END_ARCH:
            raise BadZipFile("File is not a zip file (or has a trailing comment, unsupported)")
        entry_count: int = cast(int, fields[4])
        cd_size: int = cast(int, fields[5])
        cd_offset: int = cast(int, fields[6])

        self._fp.seek(cd_offset, 0)
        cd_bytes: bytes = self._fp.read(cd_size)

        pos: int = 0
        i: int = 0
        while i < entry_count:
            if pos + _SZ_CENT_DIR > len(cd_bytes):
                raise BadZipFile("Truncated central directory")

            header: tuple[object, ...] = struct.unpack_from(_CENT_DIR_FMT, cd_bytes, pos)
            if cast(bytes, header[0]) != _SIG_CENT_DIR:
                raise BadZipFile("Bad magic number for central directory")

            flag_bits: int = cast(int, header[3])
            compress_type: int = cast(int, header[4])
            crc: int = cast(int, header[7])
            compress_size: int = cast(int, header[8])
            file_size_entry: int = cast(int, header[9])
            fname_len: int = cast(int, header[10])
            extra_len: int = cast(int, header[11])
            comment_len: int = cast(int, header[12])
            header_offset: int = cast(int, header[16])

            body_start: int = pos + _SZ_CENT_DIR
            fname_bytes: bytes = _bytes_slice(cd_bytes, body_start, body_start + fname_len)
            filename: str = fname_bytes.decode("utf-8")

            info: ZipInfo = ZipInfo(filename)
            info.compress_type = compress_type
            info.compress_size = compress_size
            info.file_size = file_size_entry
            info.header_offset = header_offset
            info.flag_bits = flag_bits
            info.crc = crc
            self._names.append(filename)
            self._entries[filename] = info

            pos = body_start + fname_len + extra_len + comment_len
            i += 1

    def open(self, name: str, mode: str = "r") -> RawIOBase:
        if mode != "r":
            raise ValueError('open() requires mode "r"')
        if self._closed:
            raise ValueError("Attempt to use ZIP archive that was already closed")

        info: ZipInfo = self.getinfo(name)
        self._fp.seek(info.header_offset, 0)
        lfh: bytes = self._fp.read(_SZ_FILE_HDR)
        if len(lfh) != _SZ_FILE_HDR:
            raise BadZipFile("Bad magic number for file header")

        fields: tuple[object, ...] = struct.unpack(_FILE_HDR_FMT, lfh)
        if cast(bytes, fields[0]) != _SIG_FILE_HDR:
            raise BadZipFile("Bad magic number for file header")
        fname_len: int = cast(int, fields[9])
        extra_len: int = cast(int, fields[10])
        self._fp.seek(fname_len + extra_len, 1)

        raw: bytes = self._fp.read(info.compress_size)
        if len(raw) != info.compress_size:
            raise BadZipFile("Truncated file data for " + repr(name))

        if info.flag_bits & _MASK_ENCRYPTED:
            pwd_opt: bytes | None = self._pwd
            if pwd_opt is None:
                raise RuntimeError("File " + repr(name) + " is encrypted, password required for extraction")
            pwd: bytes = pwd_opt
            decrypter: _ZipDecrypter = _ZipDecrypter(pwd)
            plain: bytes = decrypter.decrypt(raw)
            check_byte: int = (info.crc >> 24) & 0xFF
            if plain[11] != check_byte:
                raise RuntimeError("Bad password for file " + repr(name))
            raw = _bytes_slice(plain, 12, len(plain))

        data: bytes
        if info.compress_type == ZIP_STORED:
            data = raw
        elif info.compress_type == ZIP_DEFLATED:
            data = zlib.decompress(raw, -15)
        else:
            raise NotImplementedError("compression type " + str(info.compress_type))

        if zlib.crc32(data) != info.crc:
            raise BadZipFile("Bad CRC-32 for file " + repr(name))

        return _ZipExtFile(data, name)
