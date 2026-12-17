# natpy-test: kind=case expect=run
# summary: builtins gap-filling -- hex/oct/bin, ord/chr, issubclass, callable,
#   ascii, and the missing exception types
# exercises: 05-stdlib/builtins.md, 05-stdlib/scope-triage.md

from __future__ import annotations
from test_registry import ITestRegistry


# ---- hex / oct / bin ----

def test_hex_oct_bin() -> None:
    assert hex(0) == "0x0"
    assert hex(255) == "0xff"
    assert hex(-255) == "-0xff"
    assert hex(16) == "0x10"
    assert oct(0) == "0o0"
    assert oct(8) == "0o10"
    assert oct(-8) == "-0o10"
    assert oct(64) == "0o100"
    assert bin(0) == "0b0"
    assert bin(5) == "0b101"
    assert bin(-5) == "-0b101"
    assert bin(255) == "0b11111111"


# ---- ord / chr ----

def test_ord_chr() -> None:
    assert ord("a") == 97
    assert ord("A") == 65
    assert ord("0") == 48
    assert ord(" ") == 32
    assert chr(97) == "a"
    assert chr(65) == "A"
    assert chr(48) == "0"
    assert chr(ord("z")) == "z"
    assert ord(chr(1000)) == 1000
    # non-ASCII round trip (multi-byte UTF-8)
    assert ord("é") == 233
    assert chr(233) == "é"
    assert ord("€") == 8364
    assert chr(8364) == "€"


# ---- issubclass ----

class Animal:
    pass


class Dog(Animal):
    pass


class Puppy(Dog):
    pass


class Cat(Animal):
    pass


def test_issubclass() -> None:
    assert issubclass(Dog, Animal)
    assert issubclass(Puppy, Animal)
    assert issubclass(Puppy, Dog)
    assert issubclass(Animal, Animal)
    assert not issubclass(Animal, Dog)
    assert not issubclass(Cat, Dog)
    assert not issubclass(Dog, Cat)


# ---- callable ----

class Adder:
    def __call__(self, a: int, b: int) -> int:
        return a + b


class NotCallable:
    pass


def test_callable() -> None:
    adder: Adder = Adder()
    nc: NotCallable = NotCallable()
    assert callable(adder)
    assert not callable(nc)


# ---- ascii ----

def test_ascii() -> None:
    assert ascii("hello") == "'hello'"
    assert ascii(42) == "42"
    assert ascii("café") == "'caf\\xe9'"
    assert ascii("€uro") == "'\\u20acuro'"


# ---- new exception types ----

def test_new_exceptions() -> None:
    threw: bool = False
    try:
        raise ImportError("no module")
    except ImportError:
        threw = True
    assert threw

    threw = False
    try:
        raise ModuleNotFoundError("nope")
    except ImportError:
        threw = True
    assert threw

    threw = False
    try:
        raise UnicodeError("bad codec")
    except ValueError:
        threw = True
    assert threw

    threw = False
    try:
        raise EOFError("eof")
    except EOFError:
        threw = True
    assert threw

    threw = False
    try:
        raise BufferError("buf")
    except Exception:
        threw = True
    assert threw

    threw = False
    try:
        raise ReferenceError("ref")
    except Exception:
        threw = True
    assert threw

    threw = False
    try:
        raise SystemError("sys")
    except Exception:
        threw = True
    assert threw

    threw = False
    try:
        raise FloatingPointError("fp")
    except ArithmeticError:
        threw = True
    assert threw

    threw = False
    try:
        raise UnboundLocalError("local")
    except NameError:
        threw = True
    assert threw


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_hex_oct_bin, test_hex_oct_bin.__name__)
    registry.add_test_method(test_ord_chr, test_ord_chr.__name__)
    registry.add_test_method(test_issubclass, test_issubclass.__name__)
    registry.add_test_method(test_callable, test_callable.__name__)
    registry.add_test_method(test_ascii, test_ascii.__name__)
    registry.add_test_method(test_new_exceptions, test_new_exceptions.__name__)
