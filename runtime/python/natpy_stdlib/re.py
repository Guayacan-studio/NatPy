"""re -- regular expression support: the typed surface only, no matching engine.

NatPy's ``re`` module (scope-triage.md). Deferred, not dropped -- CPython's
matching engine (``_sre``) is C-only with no pure-Python fallback, and a
regular-expression engine is its own piece of work, not a scope-triage line
item. What exists here is the *type surface* so code that imports ``re`` and
annotates with ``re.Pattern`` / ``re.Match`` compiles:

- ``Pattern`` and ``Match`` are real classes with the signatures of
  CPython's (``Pattern.match`` / ``search`` / ``fullmatch`` / ``findall`` /
  ``finditer`` / ``sub`` / ``split``, ``Match.group`` / ``groups`` /
  ``start`` / ``end`` / ``span``); every one of their methods, and every
  module-level matching function (``compile``, ``match``, ``search``,
  ``fullmatch``, ``findall``, ``finditer``, ``sub``, ``split``), raises
  ``NotImplementedError`` when called.
- The flag constants carry CPython's values (``re.IGNORECASE == 2`` ...), as
  plain ``int`` constants.
- ``escape`` is real and byte for byte CPython's.

A program that needs matching today does it with ``str`` methods
(``find`` / ``split`` / ``startswith`` / ``replace``), by hand, or through an
engine API.
"""
from __future__ import annotations

from typing import Iterator, Final


IGNORECASE: Final[int] = 2
I: Final[int] = 2
LOCALE: Final[int] = 4
L: Final[int] = 4
MULTILINE: Final[int] = 8
M: Final[int] = 8
DOTALL: Final[int] = 16
S: Final[int] = 16
UNICODE: Final[int] = 32
U: Final[int] = 32
VERBOSE: Final[int] = 64
X: Final[int] = 64
ASCII: Final[int] = 256
A: Final[int] = 256

_NO_ENGINE: Final[str] = "the re module has no matching engine yet (see runtime/python/natpy_stdlib/re.py)"


class error(Exception):
    """Raised for an invalid pattern (CPython's `re.error`)."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg)


class Match:
    """A match of a `Pattern` against a string. Type surface only: no engine produces one."""

    string: str
    pos: int
    endpos: int
    lastindex: int | None

    def __init__(self, string: str) -> None:
        self.string = string
        self.pos = 0
        self.endpos = len(string)
        self.lastindex = None

    def group(self, index: int = 0) -> str:
        raise NotImplementedError(_NO_ENGINE)

    def groups(self) -> list[str]:
        raise NotImplementedError(_NO_ENGINE)

    def start(self, index: int = 0) -> int:
        raise NotImplementedError(_NO_ENGINE)

    def end(self, index: int = 0) -> int:
        raise NotImplementedError(_NO_ENGINE)

    def span(self, index: int = 0) -> tuple[int, int]:
        raise NotImplementedError(_NO_ENGINE)


class Pattern:
    """A compiled regular expression. Type surface only: `compile` raises."""

    pattern: str
    flags: int

    def __init__(self, pattern: str, flags: int = 0) -> None:
        self.pattern = pattern
        self.flags = flags

    def match(self, string: str, pos: int = 0, endpos: int = -1) -> Match | None:
        raise NotImplementedError(_NO_ENGINE)

    def search(self, string: str, pos: int = 0, endpos: int = -1) -> Match | None:
        raise NotImplementedError(_NO_ENGINE)

    def fullmatch(self, string: str, pos: int = 0, endpos: int = -1) -> Match | None:
        raise NotImplementedError(_NO_ENGINE)

    def findall(self, string: str, pos: int = 0, endpos: int = -1) -> list[str]:
        raise NotImplementedError(_NO_ENGINE)

    def finditer(self, string: str, pos: int = 0, endpos: int = -1) -> Iterator[Match]:
        raise NotImplementedError(_NO_ENGINE)

    def sub(self, repl: str, string: str, count: int = 0) -> str:
        raise NotImplementedError(_NO_ENGINE)

    def split(self, string: str, maxsplit: int = 0) -> list[str]:
        raise NotImplementedError(_NO_ENGINE)


def compile(pattern: str, flags: int = 0) -> Pattern:
    """Raises `NotImplementedError`: there is no matching engine."""
    raise NotImplementedError(_NO_ENGINE)


def match(pattern: str, string: str, flags: int = 0) -> Match | None:
    """Raises `NotImplementedError`: there is no matching engine."""
    raise NotImplementedError(_NO_ENGINE)


def search(pattern: str, string: str, flags: int = 0) -> Match | None:
    """Raises `NotImplementedError`: there is no matching engine."""
    raise NotImplementedError(_NO_ENGINE)


def fullmatch(pattern: str, string: str, flags: int = 0) -> Match | None:
    """Raises `NotImplementedError`: there is no matching engine."""
    raise NotImplementedError(_NO_ENGINE)


def findall(pattern: str, string: str, flags: int = 0) -> list[str]:
    """Raises `NotImplementedError`: there is no matching engine."""
    raise NotImplementedError(_NO_ENGINE)


def finditer(pattern: str, string: str, flags: int = 0) -> Iterator[Match]:
    """Raises `NotImplementedError`: there is no matching engine."""
    raise NotImplementedError(_NO_ENGINE)


def sub(pattern: str, repl: str, string: str, count: int = 0, flags: int = 0) -> str:
    """Raises `NotImplementedError`: there is no matching engine."""
    raise NotImplementedError(_NO_ENGINE)


def split(pattern: str, string: str, maxsplit: int = 0, flags: int = 0) -> list[str]:
    """Raises `NotImplementedError`: there is no matching engine."""
    raise NotImplementedError(_NO_ENGINE)


_SPECIAL_CHARS: Final[str] = "()[]{}?*+-|^$\\.&~# \t\n\r\v\f"


def escape(pattern: str) -> str:
    """Escape the characters of *pattern* that are special in a regular expression -- exactly the set
    CPython 3.7+ escapes: ``()[]{}?*+-|^$\\.&~#`` and whitespace."""
    out: list[str] = []
    for ch in pattern:
        if ch in _SPECIAL_CHARS:
            out.append("\\")
        out.append(ch)
    return "".join(out)
