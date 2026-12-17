"""locale -- the process locale and the user's default (docs/05-stdlib/modules.md's `locale` row).

The small, commonly used part of CPython's `locale`: the ``LC_*``
categories, ``setlocale`` (the C library's), ``getlocale``,
``getdefaultlocale``, ``getpreferredencoding`` and ``normalize`` of a locale
name. A NatPy program starts in the ``"C"`` locale (CPython switches
``LC_CTYPE`` to the user's setting at startup; NatPy does not), so
``getlocale()`` is ``(None, None)`` until ``setlocale(LC_ALL, "")`` is called.

``getdefaultlocale()`` reads the environment (``LC_ALL``, ``LC_CTYPE``,
``LANG``, ``LANGUAGE``) and, on Windows, the user's default locale name
(``en-US`` becomes ``en_US``); it returns ``(language code, encoding)`` where
the encoding is the part after the dot of the environment value, ``None`` when
there is none. This is the answer to "which language does the user's system
speak" for a program that picks its translation.

Deviations: ``getpreferredencoding`` is always ``"UTF-8"`` (NatPy text I/O
is UTF-8 on every platform); ``localeconv``, ``format_string``,
``currency``, ``atof`` / ``atoi``, ``strcoll`` / ``strxfrm`` and ``delocalize``
are not provided; ``normalize`` knows the spelling of the encoding part
(``utf8`` -> ``UTF-8``) but has no locale-alias table.
"""
from __future__ import annotations

from typing import Final

import os
from natpy import __cpp_include__, __emit_cpp__, __noexcept__


__cpp_include__("<natpy_rt/locale_native.h>")


LC_CTYPE: Final[int] = __emit_cpp__[int]("static_cast<int64_t>(LC_CTYPE)")
LC_NUMERIC: Final[int] = __emit_cpp__[int]("static_cast<int64_t>(LC_NUMERIC)")
LC_TIME: Final[int] = __emit_cpp__[int]("static_cast<int64_t>(LC_TIME)")
LC_COLLATE: Final[int] = __emit_cpp__[int]("static_cast<int64_t>(LC_COLLATE)")
LC_MONETARY: Final[int] = __emit_cpp__[int]("static_cast<int64_t>(LC_MONETARY)")
LC_ALL: Final[int] = __emit_cpp__[int]("static_cast<int64_t>(LC_ALL)")
CHAR_MAX: Final[int] = 127


class Error(Exception):
    """Raised for a locale setting the C library does not support."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg)


@__noexcept__
def _c_setlocale(category: int, name: str | None) -> str | None:
    """The C library's `setlocale`; `None` when it refuses (or, with *name* `None`, cannot answer)."""
    ok: bool = False
    text: str = ""
    if name is None:
        __emit_cpp__("""
        bool __ok = false;
        std::string __r = NatPy::rt::natpy_rt_setlocale(static_cast<int>(category), nullptr, __ok);
        ok = __ok;
        text = NatPy::rt::natpy_make_ref<str>(std::move(__r));
        """)
    else:
        wanted: str = name
        __emit_cpp__("""
        bool __ok = false;
        std::string __w(wanted->bytes());
        std::string __r = NatPy::rt::natpy_rt_setlocale(static_cast<int>(category), &__w, __ok);
        ok = __ok;
        text = NatPy::rt::natpy_make_ref<str>(std::move(__r));
        """)
    if not ok:
        return None
    return text


def setlocale(category: int, locale: str | None = None) -> str:
    """Set (or, with *locale* `None`, query) the locale of *category* and return the resulting locale name.
    ``""`` selects the user's default; `locale.Error` when the setting is not supported."""
    result: str | None = _c_setlocale(category, locale)
    if result is None:
        raise Error("unsupported locale setting")
    return result


def _encoding_name(raw: str) -> str:
    key: str = raw.lower().replace("-", "").replace("_", "")
    if key == "utf8":
        return "UTF-8"
    if key == "utf8sig":
        return "UTF-8-SIG"
    return raw


def normalize(localename: str) -> str:
    """The locale name with its encoding part in canonical spelling (``de_DE.utf8`` -> ``de_DE.UTF-8``)."""
    parts: tuple[str, str, str] = localename.partition(".")
    if parts[1] == "":
        return localename
    encoding: str = parts[2]
    modifier: str = ""
    at: tuple[str, str, str] = encoding.partition("@")
    if at[1] != "":
        encoding = at[0]
        modifier = "@" + at[2]
    return parts[0] + "." + _encoding_name(encoding) + modifier


def _parse(localename: str) -> tuple[str | None, str | None]:
    if localename == "" or localename == "C" or localename == "POSIX":
        return (None, None)
    text: str = normalize(localename)
    parts: tuple[str, str, str] = text.partition(".")
    language: str = parts[0]
    encoding: str | None = None
    if parts[1] != "":
        encoding = parts[2]
    return (language, encoding)


def getlocale(category: int = LC_CTYPE) -> tuple[str | None, str | None]:
    """``(language code, encoding)`` of the current locale of *category*; ``(None, None)`` in the C locale."""
    current: str | None = _c_setlocale(category, None)
    if current is None:
        return (None, None)
    return _parse(current)


def getdefaultlocale() -> tuple[str | None, str | None]:
    """``(language code, encoding)`` the user's environment selects (see the module docstring)."""
    for key in ["LC_ALL", "LC_CTYPE", "LANG", "LANGUAGE"]:
        value: str | None = os.getenv(key)
        if value is not None and value != "":
            first: str = value.split(":")[0]
            return _parse(first)
    tag: str = __emit_cpp__[str]("NatPy::rt::natpy_make_ref<str>(NatPy::rt::natpy_rt_user_default_locale())")
    if tag != "":
        return (tag.replace("-", "_"), None)
    return (None, None)


def getpreferredencoding(do_setlocale: bool = True) -> str:
    """The text encoding: always ``"UTF-8"`` here."""
    return "UTF-8"
