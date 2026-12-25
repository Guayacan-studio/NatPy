# natpy-test: kind=native-only expect=run
# summary: stdlib parts only NatPy has or answers in its own way -- markers held as values, the re and
#   unittest placeholders, names tempfile tries again, and arguments a static signature refuses
# exercises: 05-stdlib/modules.md, 05-stdlib/scope-triage.md

from __future__ import annotations
import abc
import binascii
import os
import re
import sys
import tempfile
import typing
import unittest
import uuid
from array import array
from typing import Callable
from urllib.parse import urlencode, urlencode_pairs


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except NotImplementedError:
        return "NotImplementedError"
    except ValueError as e:
        return "ValueError: " + str(e)
    except FileExistsError:
        return "FileExistsError"
    except FileNotFoundError:
        return "FileNotFoundError"
    return "nothing"


def test_markers_as_values() -> None:
    x: object = 3
    markers: list[Callable[[object], object]] = [
        abc.abstractmethod, abc.abstractproperty, typing.final, typing.overload, typing.runtime_checkable,
    ]
    for marker in markers:
        assert marker(x) is x


def test_placeholders() -> None:
    p: re.Pattern = re.Pattern("a")
    m: re.Match = re.Match("ab")
    case: unittest.TestCase = unittest.TestCase()
    suite: unittest.TestSuite = unittest.TestSuite()
    case.setUp()
    case.tearDown()
    assert m.endpos == 2 and m.lastindex is None
    calls: list[Callable[[], object | None]] = [
        lambda: p.search("a"), lambda: p.fullmatch("a"), lambda: p.findall("a"), lambda: p.split("a"),
        lambda: next(p.finditer("a"), None), lambda: m.group(), lambda: m.groups(), lambda: m.start(), lambda: m.end(),
        lambda: _none(m.span), lambda: _none(lambda: case.assertEqual(1, 1)), lambda: _none(lambda: case.assertNotEqual(1, 1)),
        lambda: _none(lambda: case.assertTrue(True)), lambda: _none(lambda: case.assertFalse(True)),
        lambda: _none(lambda: case.assertIsNone(1)), lambda: _none(lambda: case.assertIsNotNone(1)),
        lambda: _none(lambda: suite.addTest(case)),
    ]
    for call in calls:
        assert _error(call) == "NotImplementedError"


def _none[T](run: Callable[[], T]) -> object | None:
    run()
    return None


def test_names_tried_again() -> None:
    tempfile._tempdir.clear()
    os.environ["TMPDIR"] = ""
    os.environ["TEMP"] = "/no/such/directory"
    assert os.path.isdir(tempfile.gettempdir())
    where: str = tempfile.mkdtemp()
    tempfile._rng.seed(1)
    first: str = tempfile.mkdtemp(dir=where)
    tempfile._rng.seed(1)
    fd, second = tempfile.mkstemp(dir=where)
    os.close(fd)
    assert second != first and os.path.exists(second)
    tempfile._rng.seed(1)
    assert tempfile.mktemp(dir=where) not in (first, second)
    tempfile._rng.seed(2)
    for _ in range(tempfile._ATTEMPTS):
        tempfile.mkdtemp(dir=where)
    tempfile._rng.seed(2)
    assert _error(lambda: tempfile.mkdtemp(dir=where)) == "FileExistsError"
    for name in os.listdir(where):
        path: str = os.path.join(where, name)
        if os.path.isdir(path):
            os.rmdir(path)
        else:
            os.remove(path)
    os.rmdir(where)


def test_base64_after_its_padding() -> None:
    """CPython reads what follows the padding since 3.14.11 only."""
    strict: dict[bytes, str] = {b"YW==Y": "Excess data after padding", b"YW===": "Excess padding not allowed",
                                b"YWJ=YWJj": "Excess data after padding"}
    for data in strict:
        assert _padding_error(data, True) == strict[data]
    assert _padding_error(b"YW==Y", False) == _padding_error(b"YWJ=YWJj", False) == "Incorrect padding"
    assert _padding_error(b"YW===", False) == "b'a'"


def _padding_error(data: bytes, strict: bool) -> str:
    try:
        return repr(binascii.a2b_base64(data, strict_mode=strict))
    except binascii.Error as e:
        return str(e)


def test_static_signatures() -> None:
    pairs: list[tuple[str, str]] = [("a", "1")]
    assert _error(lambda: urlencode({"a": "b"}, doseq=True)) == "ValueError: urlencode(doseq=True) is not supported"
    assert _error(lambda: urlencode_pairs(pairs, doseq=True)) == "ValueError: urlencode(doseq=True) is not supported"
    assert urlencode_pairs(pairs, encoding="latin-1", errors="strict") == "a=1"
    assert _error(lambda: array[float]("i", [1.0])).startswith("ValueError: typecode 'i' does not match")
    nil: uuid.UUID = uuid.UUID()
    assert nil.variant == "reserved for NCS compatibility" and uuid.uuid4().variant == "specified in RFC 4122"
    assert nil == uuid.UUID() and nil != uuid.uuid4()
    assert sys.executable == sys.argv[0]


def __main__() -> int:
    test_markers_as_values()
    test_placeholders()
    test_names_tried_again()
    test_base64_after_its_padding()
    test_static_signatures()
    return 0
