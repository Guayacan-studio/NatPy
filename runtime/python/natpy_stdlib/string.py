"""string -- string constants and helper functions.

NatPy's ``string`` module (scope-triage.md).  Only constants are provided
for now; helper functions and classes (capwords, Formatter, Template) are
reserved for a future pass when the compiler has a stable backend.  The
module exists purely so user code can import from it without triggering an
unresolved-import error.
"""
from __future__ import annotations

from typing import Final

ascii_letters: Final[str] = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
ascii_lowercase: Final[str] = "abcdefghijklmnopqrstuvwxyz"
ascii_uppercase: Final[str] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
digits: Final[str] = "0123456789"
hex_digits: Final[str] = "0123456789abcdefABCDEF"
octal_digits: Final[str] = "01234567"
printable: Final[str] = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ!\"#$%&\\'()*+,-./:;<=>?@[\\\\]^_`{|}~ \t\n\r"
whitespace: Final[str] = " \t\n\r\f\v"
