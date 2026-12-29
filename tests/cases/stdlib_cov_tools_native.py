# natpy-test: kind=native-only expect=run
# summary: stdlib parts only NatPy has or answers in its own way -- markers held as values, the re and
#   unittest placeholders, names tempfile tries again, and arguments a static signature refuses
# exercises: 05-stdlib/scope-triage.md

from __future__ import annotations
import abc
import binascii
import locale
import os
import platform
import re
import sys
import tempfile
import typing
import unittest
import uuid
from array import array
from collections import OrderedDict
from collections.abc import ItemsView, Iterator, KeysView, Mapping, ValuesView
from typing import Callable, cast
from urllib.parse import urlencode, urlencode_pairs

from natpy import value_type


@value_type
class Size:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def _boxed[T](x: T) -> object:
    return x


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


def test_directory_nothing_is_made_in() -> None:
    root: str = "stdlib_cov_closed_" + str(os.getpid())
    os.mkdir(root, 0o500)
    try:
        fd, path = tempfile.mkstemp(dir=root)
        os.close(fd)  # Windows has no such mode, and root may do anything
        os.unlink(path)
    except PermissionError as e:
        assert e.errno == 13
    os.rmdir(root)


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


class _Counted:
    n: int

    def __init__(self) -> None:
        self.n = 1

    @property
    def value(self) -> int:
        return self.n

    @value.deleter
    def value(self) -> None:
        self.n = -1


def test_refusals_of_static_types() -> None:
    """What CPython takes: a complex power, a key of any type, an errno of any type."""
    eighth: float = 1.0 / 3.0
    assert _error(lambda: (-8.0) ** eighth) == "ValueError: negative number cannot be raised to a fractional power"
    numbers: dict[int, int] = {}
    ordered: OrderedDict[int, int] = OrderedDict()
    assert _type_error(lambda: numbers.update(a=1)) and _type_error(lambda: ordered.update(a=1))
    error: OSError = OSError("a", "b")
    assert error.errno is None and error.strerror == "b" and OSError(None, "b").errno is None
    assert [OSError(n, "b").errno for n in _numbers()] == [2, None]
    assert [OSError(name, "b").strerror for name in _names()] == ["b", "b"]
    assert [str(OSError(name)) for name in _names()] == ["a", "None"]
    c: _Counted = _Counted()
    _Counted.value.__delete__(c)
    assert c.value == -1


def _numbers() -> list[int | None]:
    return [2, None]


def _names() -> list[str | None]:
    return ["a", None]


def _type_error(run: Callable[[], None]) -> bool:
    try:
        run()
    except TypeError as e:
        return str(e) == "keywords must be strings"
    return False


def test_locale_names() -> None:
    assert locale.normalize("de_DE.utf_8_sig") == "de_DE.UTF-8-SIG"
    saved: dict[str, str] = {}
    for key in ("LC_ALL", "LC_CTYPE", "LANG", "LANGUAGE"):
        if key in os.environ:
            saved[key] = os.environ[key]
            del os.environ[key]
    language, encoding = locale.getdefaultlocale()
    # Windows itself says, without an encoding; elsewhere there is only the environment.
    assert encoding is None and (language is not None) == (platform.system() == "Windows")
    os.environ["LANG"] = ":x"
    assert locale.getdefaultlocale() == (None, None)
    del os.environ["LANG"]
    for key, value in saved.items():
        os.environ[key] = value


def test_items_whose_value_has_no_hash() -> None:
    items = {"a": Size(3)}.items()
    assert [v.n for _, v in items] == [3] and len(items) == 1
    pair = _boxed(("a", Size(3)))
    raised = False
    try:
        hash(pair)
    except TypeError as e:
        raised = str(e) == "unhashable type in a tuple"
    assert raised


class Table(Mapping[str, int]):
    data: dict[str, int]

    def __init__(self, data: dict[str, int]) -> None:
        self.data = data

    def __getitem__(self, k: str) -> int:
        return self.data[k]

    def __iter__(self) -> Iterator[str]:
        return iter(self.data)

    def __len__(self) -> int:
        return len(self.data)


# The harness's `cast` under CPython takes no parameterized generic.
def test_views_of_a_mapping() -> None:
    m = Table({"a": 1})
    ks = cast(KeysView[str], m.keys())
    vs = cast(ValuesView[int], m.values())
    pairs = cast(ItemsView[str, int], m.items())
    assert len(ks) == 1 and len(vs) == 1 and len(pairs) == 1 and "a" in ks and "b" not in ks and 1 in vs and 2 not in vs
    assert ("a", 1) in pairs and ("a", 2) not in pairs


def __main__() -> int:
    test_views_of_a_mapping()
    test_items_whose_value_has_no_hash()
    test_markers_as_values()
    test_placeholders()
    test_names_tried_again()
    test_directory_nothing_is_made_in()
    test_base64_after_its_padding()
    test_static_signatures()
    test_refusals_of_static_types()
    test_locale_names()
    return 0
