"""string -- string constants (scope-triage.md); no helper functions or classes (capwords, Formatter, Template)."""
from __future__ import annotations

from typing import Final

ascii_lowercase: Final[str] = "abcdefghijklmnopqrstuvwxyz"
ascii_uppercase: Final[str] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
ascii_letters: Final[str] = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
digits: Final[str] = "0123456789"
hexdigits: Final[str] = "0123456789abcdefABCDEF"
octdigits: Final[str] = "01234567"
punctuation: Final[str] = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
whitespace: Final[str] = " \t\n\r\v\f"
printable: Final[str] = (
    "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~ \t\n\r\v\f"
)
