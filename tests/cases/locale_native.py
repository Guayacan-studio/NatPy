# natpy-test: kind=native-only expect=run
# summary: locale -- the LC_* categories, setlocale/getlocale in the "C" locale, getdefaultlocale from the
#   environment, normalize of the encoding spelling and the fixed UTF-8 preferred encoding
# exercises: runtime/python/natpy_stdlib/locale.py

from __future__ import annotations
import locale
import os


def _is(pair: tuple[str | None, str | None], first: str | None, second: str | None) -> bool:
    return pair[0] == first and pair[1] == second


def _check_categories() -> None:
    cats: list[int] = [
        locale.LC_CTYPE, locale.LC_NUMERIC, locale.LC_TIME, locale.LC_COLLATE, locale.LC_MONETARY, locale.LC_ALL,
    ]
    i: int = 0
    while i < len(cats):
        j: int = i + 1
        while j < len(cats):
            assert cats[i] != cats[j]
            j += 1
        i += 1


def _check_c_locale() -> None:
    assert locale.setlocale(locale.LC_ALL, "C") == "C"
    assert locale.setlocale(locale.LC_ALL) == "C"
    assert _is(locale.getlocale(), None, None)
    assert _is(locale.getlocale(locale.LC_TIME), None, None)
    refused: bool = False
    try:
        locale.setlocale(locale.LC_ALL, "no-such-locale-name")
    except locale.Error:
        refused = True
    assert refused


def _check_default_locale() -> None:
    saved: str | None = os.getenv("LC_ALL")
    os.environ["LC_ALL"] = "de_DE.utf8"
    assert _is(locale.getdefaultlocale(), "de_DE", "UTF-8")
    os.environ["LC_ALL"] = "fr_FR"
    assert _is(locale.getdefaultlocale(), "fr_FR", None)
    os.environ["LC_ALL"] = "C"
    assert _is(locale.getdefaultlocale(), None, None)
    if saved is None:
        del os.environ["LC_ALL"]
    else:
        os.environ["LC_ALL"] = saved


def _check_normalize() -> None:
    assert locale.normalize("de_DE.utf8") == "de_DE.UTF-8"
    assert locale.normalize("de_DE.UTF-8") == "de_DE.UTF-8"
    assert locale.normalize("de_DE.utf-8@euro") == "de_DE.UTF-8@euro"
    assert locale.normalize("de_DE") == "de_DE"
    assert locale.getpreferredencoding() == "UTF-8"


def __main__() -> int:
    _check_categories()
    _check_c_locale()
    _check_default_locale()
    _check_normalize()
    return 0
