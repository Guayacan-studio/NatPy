# natpy-test: kind=case expect=run
# summary: base64 (b64/urlsafe/b32/b32hex/b16/encodebytes) and binascii (a2b_base64/b2a_base64/hexlify/unhexlify/
#          crc32) against the CPython oracle: the RFC 4648 vectors, binary payloads of every length class, alphabet
#          options (altchars, casefold, map01), strict and lenient decoding with CPython's exact error messages
# exercises: 05-stdlib/scope-triage.md's `base64` and `binascii` rows
#
# The literals are what a live CPython computes; the harness oracle re-runs the file under CPython as well.

from __future__ import annotations
import base64
import binascii
import zlib
from test_registry import ITestRegistry


def test_rfc4648_vectors() -> None:
    assert base64.b64encode(b'') == b''
    assert base64.b32encode(b'') == b''
    assert base64.b32hexencode(b'') == b''
    assert base64.b16encode(b'') == b''
    assert base64.b64decode(b'') == b''
    assert base64.b32decode(b'') == b''
    assert base64.b32hexdecode(b'') == b''
    assert base64.b16decode(b'') == b''
    assert base64.b64encode(b'f') == b'Zg=='
    assert base64.b32encode(b'f') == b'MY======'
    assert base64.b32hexencode(b'f') == b'CO======'
    assert base64.b16encode(b'f') == b'66'
    assert base64.b64decode(b'Zg==') == b'f'
    assert base64.b32decode(b'MY======') == b'f'
    assert base64.b32hexdecode(b'CO======') == b'f'
    assert base64.b16decode(b'66') == b'f'
    assert base64.b64encode(b'fo') == b'Zm8='
    assert base64.b32encode(b'fo') == b'MZXQ===='
    assert base64.b32hexencode(b'fo') == b'CPNG===='
    assert base64.b16encode(b'fo') == b'666F'
    assert base64.b64decode(b'Zm8=') == b'fo'
    assert base64.b32decode(b'MZXQ====') == b'fo'
    assert base64.b32hexdecode(b'CPNG====') == b'fo'
    assert base64.b16decode(b'666F') == b'fo'
    assert base64.b64encode(b'foo') == b'Zm9v'
    assert base64.b32encode(b'foo') == b'MZXW6==='
    assert base64.b32hexencode(b'foo') == b'CPNMU==='
    assert base64.b16encode(b'foo') == b'666F6F'
    assert base64.b64decode(b'Zm9v') == b'foo'
    assert base64.b32decode(b'MZXW6===') == b'foo'
    assert base64.b32hexdecode(b'CPNMU===') == b'foo'
    assert base64.b16decode(b'666F6F') == b'foo'
    assert base64.b64encode(b'foob') == b'Zm9vYg=='
    assert base64.b32encode(b'foob') == b'MZXW6YQ='
    assert base64.b32hexencode(b'foob') == b'CPNMUOG='
    assert base64.b16encode(b'foob') == b'666F6F62'
    assert base64.b64decode(b'Zm9vYg==') == b'foob'
    assert base64.b32decode(b'MZXW6YQ=') == b'foob'
    assert base64.b32hexdecode(b'CPNMUOG=') == b'foob'
    assert base64.b16decode(b'666F6F62') == b'foob'
    assert base64.b64encode(b'fooba') == b'Zm9vYmE='
    assert base64.b32encode(b'fooba') == b'MZXW6YTB'
    assert base64.b32hexencode(b'fooba') == b'CPNMUOJ1'
    assert base64.b16encode(b'fooba') == b'666F6F6261'
    assert base64.b64decode(b'Zm9vYmE=') == b'fooba'
    assert base64.b32decode(b'MZXW6YTB') == b'fooba'
    assert base64.b32hexdecode(b'CPNMUOJ1') == b'fooba'
    assert base64.b16decode(b'666F6F6261') == b'fooba'
    assert base64.b64encode(b'foobar') == b'Zm9vYmFy'
    assert base64.b32encode(b'foobar') == b'MZXW6YTBOI======'
    assert base64.b32hexencode(b'foobar') == b'CPNMUOJ1E8======'
    assert base64.b16encode(b'foobar') == b'666F6F626172'
    assert base64.b64decode(b'Zm9vYmFy') == b'foobar'
    assert base64.b32decode(b'MZXW6YTBOI======') == b'foobar'
    assert base64.b32hexdecode(b'CPNMUOJ1E8======') == b'foobar'
    assert base64.b16decode(b'666F6F626172') == b'foobar'


def _noise(n: int, seed: int) -> bytes:
    out: bytearray = bytearray()
    state: int = seed
    i: int = 0
    while i < n:
        state = (state * 1103515245 + 12345) % 2147483648
        out.append((state >> 16) & 0xFF)
        i += 1
    return bytes(out)


def test_binary_payloads() -> None:
    data: bytes = bytes(range(256))
    assert zlib.crc32(base64.b64encode(data)) == 3272327013
    assert zlib.crc32(base64.urlsafe_b64encode(data)) == 183306869
    assert zlib.crc32(base64.b32encode(data)) == 2853278864
    assert zlib.crc32(base64.b32hexencode(data)) == 839202935
    assert zlib.crc32(base64.b16encode(data)) == 3765254934
    assert zlib.crc32(base64.encodebytes(data)) == 4184293911
    assert zlib.crc32(binascii.hexlify(data)) == 1230614398
    assert base64.b64decode(base64.b64encode(data)) == data
    assert base64.urlsafe_b64decode(base64.urlsafe_b64encode(data)) == data
    assert base64.b32decode(base64.b32encode(data)) == data
    assert base64.b32hexdecode(base64.b32hexencode(data)) == data
    assert base64.b16decode(base64.b16encode(data)) == data
    assert base64.decodebytes(base64.encodebytes(data)) == data
    assert binascii.unhexlify(binascii.hexlify(data)) == data
    data: bytes = _noise(1000, 7)
    assert zlib.crc32(base64.b64encode(data)) == 2567296400
    assert zlib.crc32(base64.urlsafe_b64encode(data)) == 156171394
    assert zlib.crc32(base64.b32encode(data)) == 3278745652
    assert zlib.crc32(base64.b32hexencode(data)) == 1352240776
    assert zlib.crc32(base64.b16encode(data)) == 2528111221
    assert zlib.crc32(base64.encodebytes(data)) == 4113650724
    assert zlib.crc32(binascii.hexlify(data)) == 1434133491
    assert base64.b64decode(base64.b64encode(data)) == data
    assert base64.urlsafe_b64decode(base64.urlsafe_b64encode(data)) == data
    assert base64.b32decode(base64.b32encode(data)) == data
    assert base64.b32hexdecode(base64.b32hexencode(data)) == data
    assert base64.b16decode(base64.b16encode(data)) == data
    assert base64.decodebytes(base64.encodebytes(data)) == data
    assert binascii.unhexlify(binascii.hexlify(data)) == data
    data: bytes = _noise(999, 8)
    assert zlib.crc32(base64.b64encode(data)) == 755938442
    assert zlib.crc32(base64.urlsafe_b64encode(data)) == 3738566061
    assert zlib.crc32(base64.b32encode(data)) == 2640397376
    assert zlib.crc32(base64.b32hexencode(data)) == 1691007576
    assert zlib.crc32(base64.b16encode(data)) == 3104436534
    assert zlib.crc32(base64.encodebytes(data)) == 883290217
    assert zlib.crc32(binascii.hexlify(data)) == 594237111
    assert base64.b64decode(base64.b64encode(data)) == data
    assert base64.urlsafe_b64decode(base64.urlsafe_b64encode(data)) == data
    assert base64.b32decode(base64.b32encode(data)) == data
    assert base64.b32hexdecode(base64.b32hexencode(data)) == data
    assert base64.b16decode(base64.b16encode(data)) == data
    assert base64.decodebytes(base64.encodebytes(data)) == data
    assert binascii.unhexlify(binascii.hexlify(data)) == data
    data: bytes = _noise(1001, 9)
    assert zlib.crc32(base64.b64encode(data)) == 2077173015
    assert zlib.crc32(base64.urlsafe_b64encode(data)) == 1093320859
    assert zlib.crc32(base64.b32encode(data)) == 3046746244
    assert zlib.crc32(base64.b32hexencode(data)) == 2175131515
    assert zlib.crc32(base64.b16encode(data)) == 3734291724
    assert zlib.crc32(base64.encodebytes(data)) == 2776242915
    assert zlib.crc32(binascii.hexlify(data)) == 3706266310
    assert base64.b64decode(base64.b64encode(data)) == data
    assert base64.urlsafe_b64decode(base64.urlsafe_b64encode(data)) == data
    assert base64.b32decode(base64.b32encode(data)) == data
    assert base64.b32hexdecode(base64.b32hexencode(data)) == data
    assert base64.b16decode(base64.b16encode(data)) == data
    assert base64.decodebytes(base64.encodebytes(data)) == data
    assert binascii.unhexlify(binascii.hexlify(data)) == data
    data: bytes = b'\xff' * 7
    assert zlib.crc32(base64.b64encode(data)) == 3501006707
    assert zlib.crc32(base64.urlsafe_b64encode(data)) == 3587737104
    assert zlib.crc32(base64.b32encode(data)) == 1086368387
    assert zlib.crc32(base64.b32hexencode(data)) == 2760085381
    assert zlib.crc32(base64.b16encode(data)) == 2672325156
    assert zlib.crc32(base64.encodebytes(data)) == 4211837706
    assert zlib.crc32(binascii.hexlify(data)) == 1952450585
    assert base64.b64decode(base64.b64encode(data)) == data
    assert base64.urlsafe_b64decode(base64.urlsafe_b64encode(data)) == data
    assert base64.b32decode(base64.b32encode(data)) == data
    assert base64.b32hexdecode(base64.b32hexencode(data)) == data
    assert base64.b16decode(base64.b16encode(data)) == data
    assert base64.decodebytes(base64.encodebytes(data)) == data
    assert binascii.unhexlify(binascii.hexlify(data)) == data


def test_alphabets_and_options() -> None:
    data: bytes = b'\xfb\xff\xbe\x00\x01'
    assert base64.b64encode(data) == b'+/++AAE='
    assert base64.urlsafe_b64encode(data) == b'-_--AAE='
    assert base64.standard_b64encode(data) == base64.b64encode(data)
    assert base64.b64encode(data, b'-_') == base64.urlsafe_b64encode(data)
    assert base64.b64encode(data, b'*!') == b'*!**AAE='
    assert base64.b64decode(base64.b64encode(data, b'*!'), b'*!') == data
    assert base64.urlsafe_b64decode('-_--AAE=') == b'\xfb\xff\xbe\x00\x01'
    assert base64.b64decode('Zm9vYg==') == b'foob'
    assert base64.b64decode(bytearray(b'Zm9v')) == b'foo'
    assert base64.b16decode('abcdef', True) == b'\xab\xcd\xef'
    assert base64.b32decode('mzxw6===', True) == b'foo'
    assert base64.b32decode('MZXW6===') == b'foo'
    assert base64.b32decode('MZXW6YTBOI======') == b'foobar'
    assert base64.b32hexdecode('cpnmu===', True) == b'foo'
    assert base64.b32decode('0ZXW6===', False, b'I') == base64.b32decode('OZXW6===')
    assert base64.b32decode('1ZXW6===', False, b'L') == base64.b32decode('LZXW6===')
    assert base64.encodebytes(b'x' * 100) == b'eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4\neHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eA==\n'
    assert base64.decodebytes(b'eHh4\neHh4\n') == b'xxxxxx'
    assert binascii.hexlify(b'\x00\x0f\xf0\xff') == b'000ff0ff'
    assert binascii.unhexlify('000FF0ff') == b'\x00\x0f\xf0\xff'
    assert binascii.b2a_base64(b'foo') == b'Zm9v\n'
    assert binascii.b2a_base64(b'foo', newline=False) == b'Zm9v'
    assert binascii.crc32(b'hello') == 907060870
    assert binascii.crc32(b'world', binascii.crc32(b'hello ')) == binascii.crc32(b'hello world')


def _message(call: int, data: bytes) -> str:
    try:
        if call == 0:
            base64.b64decode(data)
        elif call == 1:
            base64.b64decode(data, None, True)
        elif call == 2:
            base64.b32decode(data)
        elif call == 3:
            base64.b16decode(data)
        elif call == 4:
            binascii.unhexlify(data)
        elif call == 5:
            base64.b32hexdecode(data)
    except binascii.Error as err:
        return str(err)
    return 'ok'


def test_decoding_errors_and_leniency() -> None:
    assert _message(0, b'Zm9') == 'Incorrect padding'
    assert _message(0, b'Zm9vY') == 'Invalid base64-encoded string: number of data characters (5) cannot be 1 more than a multiple of 4'
    assert _message(0, b'Z') == 'Invalid base64-encoded string: number of data characters (1) cannot be 1 more than a multiple of 4'
    assert _message(0, b'Zm9v!!!!') == 'ok'
    assert base64.b64decode(b'Zm9v!!!!') == b'foo'
    assert _message(0, b'Zm=9vYg==') == 'ok'
    assert base64.b64decode(b'Zm=9vYg==') == b'foob'
    assert _message(0, b'=Zm9v') == 'ok'
    assert base64.b64decode(b'=Zm9v') == b'foo'
    assert _message(0, b'Zm9vYg==') == 'ok'
    assert base64.b64decode(b'Zm9vYg==') == b'foob'
    assert _message(0, b'Zm9vYg') == 'Incorrect padding'
    assert _message(0, b'Zg=====') == 'ok'
    assert base64.b64decode(b'Zg=====') == b'f'
    # (lenient decoding of data after complete padding changed between 3.14.0 and 3.14.6, so it is not pinned)
    assert _message(0, b'Zm9v\nYmFy') == 'ok'
    assert base64.b64decode(b'Zm9v\nYmFy') == b'foobar'
    assert _message(0, b'  Z m 9 v  ') == 'ok'
    assert base64.b64decode(b'  Z m 9 v  ') == b'foo'
    assert _message(1, b'Zm9v!') == 'Only base64 data is allowed'
    assert _message(1, b'=Zm9v') == 'Leading padding not allowed'
    assert _message(1, b'Zm9vYg==') == 'ok'
    assert base64.b64decode(b'Zm9vYg==', None, True) == b'foob'
    assert _message(1, b'Zg=Z') == 'Discontinuous padding not allowed'
    assert _message(1, b'Zm9v\n') == 'Only base64 data is allowed'
    assert _message(1, b'Zm9vYg=a') == 'Discontinuous padding not allowed'
    assert _message(2, b'MZXW6') == 'Incorrect padding'
    assert _message(2, b'MZXW6===') == 'ok'
    assert base64.b32decode(b'MZXW6===') == b'foo'
    assert _message(2, b'MZXW6==') == 'Incorrect padding'
    assert _message(2, b'mzxw6===') == 'Non-base32 digit found'
    assert _message(2, b'MZXW1===') == 'Non-base32 digit found'
    assert _message(2, b'MZXW6YQ=') == 'ok'
    assert base64.b32decode(b'MZXW6YQ=') == b'foob'
    assert _message(3, b'ABC') == 'Odd-length string'
    assert _message(3, b'abcd') == 'Non-base16 digit found'
    assert _message(3, b'GG') == 'Non-base16 digit found'
    assert _message(3, b'0A') == 'ok'
    assert base64.b16decode(b'0A') == b'\n'
    assert _message(4, b'abc') == 'Odd-length string'
    assert _message(4, b'zz') == 'Non-hexadecimal digit found'
    assert _message(4, b'0g') == 'Non-hexadecimal digit found'
    assert _message(4, b'00ff') == 'ok'
    assert binascii.unhexlify(b'00ff') == b'\x00\xff'
    assert _message(5, b'CPNMU===') == 'ok'
    assert base64.b32hexdecode(b'CPNMU===') == b'foo'
    assert _message(5, b'CPNMU') == 'Incorrect padding'


def test_non_ascii_text_is_rejected() -> None:
    raised: bool = False
    try:
        base64.b64decode('caf\u00e9')
    except ValueError:
        raised = True
    assert raised


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_rfc4648_vectors, test_rfc4648_vectors.__name__)
    registry.add_test_method(test_binary_payloads, test_binary_payloads.__name__)
    registry.add_test_method(test_alphabets_and_options, test_alphabets_and_options.__name__)
    registry.add_test_method(test_decoding_errors_and_leniency, test_decoding_errors_and_leniency.__name__)
    registry.add_test_method(test_non_ascii_text_is_rejected, test_non_ascii_text_is_rejected.__name__)
