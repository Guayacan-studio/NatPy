# natpy-test: kind=case expect=run
# summary: zipfile.ZipFile -- read-only ZIP_STORED/ZIP_DEFLATED reading,
#   namelist()/getinfo()/open()/read(), and traditional ZipCrypto password
#   decryption (setpassword). Every archive is constructed in-fixture as a
#   literal byte string produced by a real CPython session (verified there
#   to round-trip through real CPython's own zipfile module first), then
#   written to a real file on disk and read back through this module --
#   genuinely differential, since real CPython's zipfile can open the exact
#   same bytes.
# exercises: runtime/python/natpy_stdlib/zipfile.py (new module)

from __future__ import annotations
import os
import random
from io import FileIO
from zipfile import BadZipFile
from zipfile import ZipFile
from test_registry import ITestRegistry

_TEST_TAG: str = str(random.randint(0, 999999999))
_PLAIN_ZIP_PATH: str = "_zipfile_wave1_plain_" + _TEST_TAG + ".zip"
_ENCRYPTED_ZIP_PATH: str = "_zipfile_wave1_encrypted_" + _TEST_TAG + ".zip"
_BOGUS_ZIP_PATH: str = "_zipfile_wave1_bogus_" + _TEST_TAG + ".zip"

# A 3-member archive (STORED + DEFLATED + an empty STORED member), built by
# a real `python3` session running the same header-writing algorithm as
# `builder/utils.py::make_archive_with_password` (minus its encryption
# step) and verified there to open correctly under real CPython's own
# `zipfile.ZipFile`. Members: "hello.txt" (STORED, b"Hello, NatPy!"),
# "data.bin" (DEFLATED, 900 repeated bytes), "empty.txt" (STORED, b"").
PLAIN_ZIP: bytes = b'PK\x03\x04\x14\x00\x00\x00\x00\x00\x00\x00\x00\x00\xd6\x01\xd5\x80\r\x00\x00\x00\r\x00\x00\x00\t\x00\x00\x00hello.txtHello, NatPy!PK\x03\x04\x14\x00\x00\x00\x08\x00\x00\x00\x00\x00\xe6Jf\xb07\x00\x00\x00\x84\x03\x00\x00\x08\x00\x00\x00data.bin\x0b\xc9HU(,\xcdL\xceVH*\xca/\xcfSH\xcb\xafP\xc8*\xcd-(V\xc8/K-R(\x01J\xe7$VU*\xa4\xe4\xa7\xeb)\x84\x8c*\x1eU<\xaa\x98\xda\x8a\x01PK\x03\x04\x14\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\t\x00\x00\x00empty.txtPK\x01\x02\x14\x00\x14\x00\x00\x00\x00\x00\x00\x00\x00\x00\xd6\x01\xd5\x80\r\x00\x00\x00\r\x00\x00\x00\t\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00hello.txtPK\x01\x02\x14\x00\x14\x00\x00\x00\x08\x00\x00\x00\x00\x00\xe6Jf\xb07\x00\x00\x00\x84\x03\x00\x00\x08\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x004\x00\x00\x00data.binPK\x01\x02\x14\x00\x14\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\t\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x91\x00\x00\x00empty.txtPK\x05\x06\x00\x00\x00\x00\x03\x00\x03\x00\xa4\x00\x00\x00\xb8\x00\x00\x00\x00\x00'

# `b"..." * 20` isn't used here (no `bytes * int` repetition operator in
# NatPy's stdlib), so this is the same 20x-repeated content spelled out as a
# literal, matching what built PLAIN_ZIP's "data.bin" member above.
_DATA_BIN_CONTENT: bytes = b"The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. The quick brown fox jumps over the lazy dog. "

# A 1-member archive, "secret.txt" -> b"top secret asset bytes", DEFLATED
# and traditional-ZipCrypto-encrypted with password b"test-pw-123" --
# mirrors `make_archive_with_password`'s exact on-disk shape (local file
# header general-purpose flag bit 0 set, 12-byte encryption header
# prepended to the compressed payload). Also verified against real
# CPython's `zipfile.ZipFile.setpassword`/`.read()` before being embedded
# here as a literal.
ENCRYPTED_ZIP: bytes = b'PK\x03\x04\x14\x00\x01\x00\x08\x00\x00\x00\x00\x00\xb1\xfc\x11\x1c"\x00\x00\x00\x16\x00\x00\x00\n\x00\x00\x00secret.txt\xf6r\xfb1\x929-F\xd7z\x95\x98\xcb{\xc3\xedb\x82\xdb\xcb\x893\xb7\xd6RHz\xac\xb8\xc9\xb1\xae\xc4\x17PK\x01\x02\x14\x00\x14\x00\x01\x00\x08\x00\x00\x00\x00\x00\xb1\xfc\x11\x1c"\x00\x00\x00\x16\x00\x00\x00\n\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00secret.txtPK\x05\x06\x00\x00\x00\x00\x01\x00\x01\x008\x00\x00\x00J\x00\x00\x00\x00\x00'


def _write_file(path: str, data: bytes) -> None:
    f: FileIO = FileIO(path, "wb")
    f.write(data)
    f.close()


# Every test writes the archive it reads and removes it, so that each runs on its own (the harness runs the tests
# of a module in several processes, testing.md §5).
def _written(path: str, data: bytes) -> str:
    _write_file(path, data)
    return path


def _remove_if_present(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def test_namelist() -> None:
    zf: ZipFile = ZipFile(_written(_PLAIN_ZIP_PATH, PLAIN_ZIP))
    names: list[str] = zf.namelist()
    assert len(names) == 3
    assert names[0] == "hello.txt"
    assert names[1] == "data.bin"
    assert names[2] == "empty.txt"
    zf.close()
    _remove_if_present(_PLAIN_ZIP_PATH)


def test_read_stored_member() -> None:
    zf: ZipFile = ZipFile(_written(_PLAIN_ZIP_PATH, PLAIN_ZIP))
    f = zf.open("hello.txt")
    content: bytes = f.read()
    assert content == b"Hello, NatPy!"
    f.close()
    zf.close()
    _remove_if_present(_PLAIN_ZIP_PATH)


def test_read_deflated_member() -> None:
    zf: ZipFile = ZipFile(_written(_PLAIN_ZIP_PATH, PLAIN_ZIP))
    f = zf.open("data.bin")
    content: bytes = f.read()
    assert len(content) == len(_DATA_BIN_CONTENT)
    assert content == _DATA_BIN_CONTENT
    f.close()
    zf.close()
    _remove_if_present(_PLAIN_ZIP_PATH)


def test_read_empty_member() -> None:
    zf: ZipFile = ZipFile(_written(_PLAIN_ZIP_PATH, PLAIN_ZIP))
    f = zf.open("empty.txt")
    content: bytes = f.read()
    assert content == b""
    f.close()
    zf.close()
    _remove_if_present(_PLAIN_ZIP_PATH)


def test_read_partial_and_seek() -> None:
    zf: ZipFile = ZipFile(_written(_PLAIN_ZIP_PATH, PLAIN_ZIP))
    f = zf.open("hello.txt")
    first5: bytes = f.read(5)
    assert first5 == b"Hello"
    rest: bytes = f.read()
    assert rest == b", NatPy!"
    f.seek(0, 0)
    assert f.tell() == 0
    everything: bytes = f.read()
    assert everything == b"Hello, NatPy!"
    f.close()
    zf.close()
    _remove_if_present(_PLAIN_ZIP_PATH)


def test_getinfo_missing_raises() -> None:
    zf: ZipFile = ZipFile(_written(_PLAIN_ZIP_PATH, PLAIN_ZIP))
    raised: bool = False
    try:
        zf.getinfo("does_not_exist.txt")
    except KeyError:
        raised = True
    assert raised
    zf.close()
    _remove_if_present(_PLAIN_ZIP_PATH)


def test_open_write_mode_raises() -> None:
    zf: ZipFile = ZipFile(_written(_PLAIN_ZIP_PATH, PLAIN_ZIP))
    raised: bool = False
    try:
        zf.open("hello.txt", "w")
    except ValueError:
        raised = True
    assert raised
    zf.close()
    _remove_if_present(_PLAIN_ZIP_PATH)


def test_encrypted_member_with_correct_password() -> None:
    zf: ZipFile = ZipFile(_written(_ENCRYPTED_ZIP_PATH, ENCRYPTED_ZIP))
    zf.setpassword(b"test-pw-123")
    f = zf.open("secret.txt")
    content: bytes = f.read()
    assert content == b"top secret asset bytes"
    f.close()
    zf.close()
    _remove_if_present(_ENCRYPTED_ZIP_PATH)


def test_encrypted_member_without_password_raises() -> None:
    zf: ZipFile = ZipFile(_written(_ENCRYPTED_ZIP_PATH, ENCRYPTED_ZIP))
    raised: bool = False
    try:
        zf.open("secret.txt")
    except RuntimeError:
        raised = True
    assert raised
    zf.close()
    _remove_if_present(_ENCRYPTED_ZIP_PATH)


def test_encrypted_member_with_wrong_password_raises() -> None:
    zf: ZipFile = ZipFile(_written(_ENCRYPTED_ZIP_PATH, ENCRYPTED_ZIP))
    zf.setpassword(b"totally-wrong-password")
    raised: bool = False
    try:
        zf.open("secret.txt")
    except RuntimeError:
        raised = True
    assert raised
    zf.close()
    _remove_if_present(_ENCRYPTED_ZIP_PATH)


def test_not_a_zip_file_raises() -> None:
    _write_file(_BOGUS_ZIP_PATH, b"this is definitely not a zip file")
    raised: bool = False
    try:
        ZipFile(_BOGUS_ZIP_PATH)
    except BadZipFile:
        raised = True
    assert raised
    _remove_if_present(_BOGUS_ZIP_PATH)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_namelist, test_namelist.__name__)
    registry.add_test_method(test_read_stored_member, test_read_stored_member.__name__)
    registry.add_test_method(test_read_deflated_member, test_read_deflated_member.__name__)
    registry.add_test_method(test_read_empty_member, test_read_empty_member.__name__)
    registry.add_test_method(test_read_partial_and_seek, test_read_partial_and_seek.__name__)
    registry.add_test_method(test_getinfo_missing_raises, test_getinfo_missing_raises.__name__)
    registry.add_test_method(test_open_write_mode_raises, test_open_write_mode_raises.__name__)
    registry.add_test_method(test_encrypted_member_with_correct_password, test_encrypted_member_with_correct_password.__name__)
    registry.add_test_method(test_encrypted_member_without_password_raises, test_encrypted_member_without_password_raises.__name__)
    registry.add_test_method(test_encrypted_member_with_wrong_password_raises, test_encrypted_member_with_wrong_password_raises.__name__)
    registry.add_test_method(test_not_a_zip_file_raises, test_not_a_zip_file_raises.__name__)
