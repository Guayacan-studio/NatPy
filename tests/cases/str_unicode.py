# natpy-test: kind=case expect=run
# summary: str.upper/lower/casefold/title/capitalize/swapcase and str.isalpha/isdecimal/isdigit/isnumeric/isalnum/
#          isspace/isupper/islower/istitle/isprintable and repr()'s escaping of non-printable characters on non-ASCII text against the CPython oracle: hand-picked
#          samples (Latin-1/Extended, Greek with the final-sigma rule, Cyrillic, Armenian, Georgian, Cherokee,
#          Deseret, digraphs, ligatures, special casing such as the sharp s) plus pinned checksums over every
#          non-surrogate code point
# exercises: 05-stdlib/modules.md's `str` row
#
# The literals are what CPython 3.14.0 computes (Unicode 16.0.0); the harness oracle re-runs the file under CPython too.

from __future__ import annotations
from test_registry import ITestRegistry


def test_sample_case_mappings() -> None:
    assert 'hello World'.upper() == 'HELLO WORLD'
    assert 'hello World'.lower() == 'hello world'
    assert 'hello World'.casefold() == 'hello world'
    assert 'hello World'.title() == 'Hello World'
    assert 'hello World'.capitalize() == 'Hello world'
    assert 'hello World'.swapcase() == 'HELLO wORLD'
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.upper() == '\xc0\xc9\xce\xd5\xdc \xc0\xc9\xce\xd5\xdc \u0178 \u0178 SS'
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.lower() == '\xe0\xe9\xee\xf5\xfc \xe0\xe9\xee\xf5\xfc \xff \xff \xdf'
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.casefold() == '\xe0\xe9\xee\xf5\xfc \xe0\xe9\xee\xf5\xfc \xff \xff ss'
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.title() == '\xc0\xe9\xee\xf5\xfc \xc0\xe9\xee\xf5\xfc \u0178 \u0178 Ss'
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.capitalize() == '\xc0\xe9\xee\xf5\xfc \xe0\xe9\xee\xf5\xfc \xff \xff \xdf'
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.swapcase() == '\xe0\xe9\xee\xf5\xfc \xc0\xc9\xce\xd5\xdc \u0178 \xff SS'
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.upper() == 'STRASSE S \u02bcN J\u030c \u0399\u0308\u0301 \u03a5\u0308\u0301 \u0535\u0552 H\u0331 T\u0308 W\u030a Y\u030a A\u02be'
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.lower() == 'stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.casefold() == 'strasse s \u02bcn j\u030c \u03b9\u0308\u0301 \u03c5\u0308\u0301 \u0565\u0582 h\u0331 t\u0308 w\u030a y\u030a a\u02be'
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.title() == 'Stra\xdfe S \u02bcN J\u030c \u0399\u0308\u0301 \u03a5\u0308\u0301 \u0535\u0582 H\u0331 T\u0308 W\u030a Y\u030a A\u02be'
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.capitalize() == 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.swapcase() == 'sTRASSE S \u02bcN J\u030c \u0399\u0308\u0301 \u03a5\u0308\u0301 \u0535\u0552 H\u0331 T\u0308 W\u030a Y\u030a A\u02be'
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.upper() == 'FF FI FL FFI FFL ST ST \u0544\u0546 \u0544\u0535 \u0544\u053b \u054e\u0546 \u0544\u053d'
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.lower() == '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.casefold() == 'ff fi fl ffi ffl st st \u0574\u0576 \u0574\u0565 \u0574\u056b \u057e\u0576 \u0574\u056d'
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.title() == 'Ff Fi Fl Ffi Ffl St St \u0544\u0576 \u0544\u0565 \u0544\u056b \u054e\u0576 \u0544\u056d'
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.capitalize() == 'Ff \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.swapcase() == 'FF FI FL FFI FFL ST ST \u0544\u0546 \u0544\u0535 \u0544\u053b \u054e\u0546 \u0544\u053d'
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".upper() == "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' A\u03a3B \u03a3.\u0391"
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".lower() == "\u03bf\u03b4\u03bf\u03c2 \u03c3\u03b1\u03c2 \u03c3 \u03b1\u03c2. \u03c3 \u03b1\u03c3\u03b1 '\u03c3' a\u03c3b \u03c3.\u03b1"
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".casefold() == "\u03bf\u03b4\u03bf\u03c3 \u03c3\u03b1\u03c3 \u03c3 \u03b1\u03c3. \u03c3 \u03b1\u03c3\u03b1 '\u03c3' a\u03c3b \u03c3.\u03b1"
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".title() == "\u039f\u03b4\u03bf\u03c2 \u03a3\u03b1\u03c2 \u03a3 \u0391\u03c2. \u03a3 \u0391\u03c3\u03b1 '\u03a3' A\u03c3b \u03a3.\u0391"
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".capitalize() == "\u039f\u03b4\u03bf\u03c2 \u03c3\u03b1\u03c2 \u03c3 \u03b1\u03c2. \u03c3 \u03b1\u03c3\u03b1 '\u03c3' a\u03c3b \u03c3.\u03b1"
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".swapcase() == "\u03bf\u03b4\u03bf\u03c2 \u03c3\u03b1\u03c2 \u03c3 \u03b1\u03c2. \u03c3 \u03b1\u03c3\u03b1 '\u03c3' A\u03c3B \u03c3.\u03b1"
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.upper() == '\u041f\u0420\u0418\u0412\u0415\u0422, \u041c\u0418\u0420! \u0401\u0401 \u0400\u0400 \u040e\u040e'
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.lower() == '\u043f\u0440\u0438\u0432\u0435\u0442, \u043c\u0438\u0440! \u0451\u0451 \u0450\u0450 \u045e\u045e'
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.casefold() == '\u043f\u0440\u0438\u0432\u0435\u0442, \u043c\u0438\u0440! \u0451\u0451 \u0450\u0450 \u045e\u045e'
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.title() == '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0438\u0440! \u0401\u0451 \u0400\u0450 \u040e\u045e'
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.capitalize() == '\u041f\u0440\u0438\u0432\u0435\u0442, \u043c\u0438\u0440! \u0451\u0451 \u0450\u0450 \u045e\u045e'
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.swapcase() == '\u043f\u0420\u0418\u0412\u0415\u0422, \u043c\u0438\u0440! \u0401\u0451 \u0400\u0450 \u040e\u045e'
    assert '\u0130stanbul \u0131I i\u0130'.upper() == '\u0130STANBUL II I\u0130'
    assert '\u0130stanbul \u0131I i\u0130'.lower() == 'i\u0307stanbul \u0131i ii\u0307'
    assert '\u0130stanbul \u0131I i\u0130'.casefold() == 'i\u0307stanbul \u0131i ii\u0307'
    assert '\u0130stanbul \u0131I i\u0130'.title() == '\u0130stanbul Ii Ii\u0307'
    assert '\u0130stanbul \u0131I i\u0130'.capitalize() == '\u0130stanbul \u0131i ii\u0307'
    assert '\u0130stanbul \u0131I i\u0130'.swapcase() == 'i\u0307STANBUL Ii Ii\u0307'
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.upper() == '\u01c4\u01c4\u01c4 \u01c7\u01c7\u01c7\u01ca\u01ca\u01ca \u01f1\u01f1\u01f1 \u1f08\u0399\u1f08\u0399\u1f08\u0399 \u0391\u0399\u0391\u0399 \u0397\u0399\u0397\u0399 \u03a9\u0399\u03a9\u0399'
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.lower() == '\u01c6\u01c6\u01c6 \u01c9\u01c9\u01c9\u01cc\u01cc\u01cc \u01f3\u01f3\u01f3 \u1f80\u1f80\u1f80 \u1fb3\u1fb3 \u1fc3\u1fc3 \u1ff3\u1ff3'
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.casefold() == '\u01c6\u01c6\u01c6 \u01c9\u01c9\u01c9\u01cc\u01cc\u01cc \u01f3\u01f3\u01f3 \u1f00\u03b9\u1f00\u03b9\u1f00\u03b9 \u03b1\u03b9\u03b1\u03b9 \u03b7\u03b9\u03b7\u03b9 \u03c9\u03b9\u03c9\u03b9'
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.title() == '\u01c5\u01c6\u01c6 \u01c8\u01c9\u01c9\u01cc\u01cc\u01cc \u01f2\u01f3\u01f3 \u1f88\u1f80\u1f80 \u1fbc\u1fb3 \u1fcc\u1fc3 \u1ffc\u1ff3'
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.capitalize() == '\u01c5\u01c6\u01c6 \u01c9\u01c9\u01c9\u01cc\u01cc\u01cc \u01f3\u01f3\u01f3 \u1f80\u1f80\u1f80 \u1fb3\u1fb3 \u1fc3\u1fc3 \u1ff3\u1ff3'
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.swapcase() == '\u01c6\u01c5\u01c4 \u01c9\u01c8\u01c7\u01cc\u01cb\u01ca \u01f3\u01f2\u01f1 \u1f08\u0399\u1f88\u1f88 \u0391\u0399\u1fbc \u0397\u0399\u1fcc \u03a9\u0399\u1ffc'
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.upper() == '\u2160\u2161\u2162 \u2160\u2161\u2162 \u24b6\u24b6 \uff21\uff22\uff23 \uff21\uff22\uff23'
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.lower() == '\u2170\u2171\u2172 \u2170\u2171\u2172 \u24d0\u24d0 \uff41\uff42\uff43 \uff41\uff42\uff43'
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.casefold() == '\u2170\u2171\u2172 \u2170\u2171\u2172 \u24d0\u24d0 \uff41\uff42\uff43 \uff41\uff42\uff43'
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.title() == '\u2160\u2171\u2172 \u2160\u2171\u2172 \u24b6\u24d0 \uff21\uff42\uff43 \uff21\uff42\uff43'
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.capitalize() == '\u2160\u2171\u2172 \u2170\u2171\u2172 \u24d0\u24d0 \uff41\uff42\uff43 \uff41\uff42\uff43'
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.swapcase() == '\u2160\u2161\u2162 \u2170\u2171\u2172 \u24b6\u24d0 \uff21\uff22\uff23 \uff41\uff42\uff43'
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.upper() == '\U00010400\U00010400 \U00010426 \U0001e900\U0001e900 \U000118a0\U000118a0'
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.lower() == '\U00010428\U00010428 \U0001044e \U0001e922\U0001e922 \U000118c0\U000118c0'
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.casefold() == '\U00010428\U00010428 \U0001044e \U0001e922\U0001e922 \U000118c0\U000118c0'
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.title() == '\U00010400\U00010428 \U00010426 \U0001e900\U0001e922 \U000118a0\U000118c0'
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.capitalize() == '\U00010400\U00010428 \U0001044e \U0001e922\U0001e922 \U000118c0\U000118c0'
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.swapcase() == '\U00010400\U00010428 \U00010426 \U0001e900\U0001e922 \U000118a0\U000118c0'
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.upper() == '\u13e3\u13b3\u13a9 \u13a0\u13a1 \u13a0 \u13a1'
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.lower() == '\uabb3\uab83\uab79 \uab70\uab71 \uab70 \uab71'
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.casefold() == '\u13e3\u13b3\u13a9 \u13a0\u13a1 \u13a0 \u13a1'
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.title() == '\u13e3\uab83\uab79 \u13a0\uab71 \u13a0 \u13a1'
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.capitalize() == '\u13e3\uab83\uab79 \uab70\uab71 \uab70 \uab71'
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.swapcase() == '\uabb3\uab83\uab79 \u13a0\u13a1 \uab70 \uab71'
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.upper() == '\u0531\u0532\u0533\u0534 \u054b \u0544\u0546'
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.lower() == '\u0561\u0562\u0563\u0564 \u057b \ufb13'
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.casefold() == '\u0561\u0562\u0563\u0564 \u057b \u0574\u0576'
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.title() == '\u0531\u0562\u0563\u0564 \u054b \u0544\u0576'
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.capitalize() == '\u0531\u0562\u0563\u0564 \u057b \ufb13'
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.swapcase() == '\u0561\u0532\u0533\u0564 \u054b \u0544\u0546'
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.upper() == '\u1c90 \u1c91 \u1c90 \u1c91 \u1c90\u1c91'
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.lower() == '\u10d0 \u10d1 \u10d0 \u10d1 \u10d0\u10d1'
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.casefold() == '\u10d0 \u10d1 \u10d0 \u10d1 \u10d0\u10d1'
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.title() == '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u10d1'
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.capitalize() == '\u10d0 \u10d1 \u10d0 \u10d1 \u10d0\u10d1'
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.swapcase() == '\u1c90 \u1c91 \u10d0 \u10d1 \u10d0\u10d1'
    assert 'a\u0301e\u0300 A\u0301 \u0345'.upper() == 'A\u0301E\u0300 A\u0301 \u0399'
    assert 'a\u0301e\u0300 A\u0301 \u0345'.lower() == 'a\u0301e\u0300 a\u0301 \u0345'
    assert 'a\u0301e\u0300 A\u0301 \u0345'.casefold() == 'a\u0301e\u0300 a\u0301 \u03b9'
    assert 'a\u0301e\u0300 A\u0301 \u0345'.title() == 'A\u0301E\u0300 A\u0301 \u0399'
    assert 'a\u0301e\u0300 A\u0301 \u0345'.capitalize() == 'A\u0301e\u0300 a\u0301 \u0345'
    assert 'a\u0301e\u0300 A\u0301 \u0345'.swapcase() == 'A\u0301E\u0300 a\u0301 \u0399'
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".upper() == "HELLO WORLD, IT'S A DOG'S LIFE; DON'T-STOP 3RD 1ST"
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".lower() == "hello world, it's a dog's life; don't-stop 3rd 1st"
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".casefold() == "hello world, it's a dog's life; don't-stop 3rd 1st"
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".title() == "Hello World, It'S A Dog'S Life; Don'T-Stop 3Rd 1St"
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".capitalize() == "Hello world, it's a dog's life; don't-stop 3rd 1st"
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".swapcase() == "HELLO WORLD, IT'S A DOG'S LIFE; DON'T-STOP 3RD 1ST"
    assert '\u01c5ungla \u01c6 \u01c4'.upper() == '\u01c4UNGLA \u01c4 \u01c4'
    assert '\u01c5ungla \u01c6 \u01c4'.lower() == '\u01c6ungla \u01c6 \u01c6'
    assert '\u01c5ungla \u01c6 \u01c4'.casefold() == '\u01c6ungla \u01c6 \u01c6'
    assert '\u01c5ungla \u01c6 \u01c4'.title() == '\u01c5ungla \u01c5 \u01c5'
    assert '\u01c5ungla \u01c6 \u01c4'.capitalize() == '\u01c5ungla \u01c6 \u01c6'
    assert '\u01c5ungla \u01c6 \u01c4'.swapcase() == '\u01c5UNGLA \u01c4 \u01c6'
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.upper() == '\xc0\xc0 \xc0\xc0 \xc0\xc0'
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.lower() == '\xe0\xe0 \xe0\xe0 \xe0\xe0'
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.casefold() == '\xe0\xe0 \xe0\xe0 \xe0\xe0'
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.title() == '\xc0\xe0 \xc0\xe0 \xc0\xe0'
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.capitalize() == '\xc0\xe0 \xe0\xe0 \xe0\xe0'
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.swapcase() == '\xe0\xe0 \xc0\xc0 \xe0\xc0'
    assert '\xdf SS ss Ss'.upper() == 'SS SS SS SS'
    assert '\xdf SS ss Ss'.lower() == '\xdf ss ss ss'
    assert '\xdf SS ss Ss'.casefold() == 'ss ss ss ss'
    assert '\xdf SS ss Ss'.title() == 'Ss Ss Ss Ss'
    assert '\xdf SS ss Ss'.capitalize() == 'Ss ss ss ss'
    assert '\xdf SS ss Ss'.swapcase() == 'SS ss SS sS'
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.upper() == 'MIXED \u0391\u0392\u0393\u0394 \u0395\u0396\u0397\u0398'
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.lower() == 'mixed \u03b1\u03b2\u03b3\u03b4 \u03b5\u03b6\u03b7\u03b8'
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.casefold() == 'mixed \u03b1\u03b2\u03b3\u03b4 \u03b5\u03b6\u03b7\u03b8'
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.title() == 'Mixed \u0391\u03b2\u03b3\u03b4 \u0395\u03b6\u03b7\u03b8'
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.capitalize() == 'Mixed \u03b1\u03b2\u03b3\u03b4 \u03b5\u03b6\u03b7\u03b8'
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.swapcase() == 'MIXED \u03b1\u0392\u03b3\u0394 \u03b5\u0396\u03b7\u0398'
    assert ''.upper() == ''
    assert ''.lower() == ''
    assert ''.casefold() == ''
    assert ''.title() == ''
    assert ''.capitalize() == ''
    assert ''.swapcase() == ''
    assert '   '.upper() == '   '
    assert '   '.lower() == '   '
    assert '   '.casefold() == '   '
    assert '   '.title() == '   '
    assert '   '.capitalize() == '   '
    assert '   '.swapcase() == '   '
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.upper() == '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.lower() == '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.casefold() == '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.title() == '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.capitalize() == '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.swapcase() == '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.upper() == '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.lower() == '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u217b'
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.casefold() == '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u217b'
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.title() == '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.capitalize() == '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u217b'
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.swapcase() == '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u217b'
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.upper() == 'ABC123 ABC \xc0B1 \xc0B\u0663 \u01c4'
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.lower() == 'abc123 abc \xe0b1 \xe0b\u0663 \u01c6'
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.casefold() == 'abc123 abc \xe0b1 \xe0b\u0663 \u01c6'
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.title() == 'Abc123 Abc \xc0b1 \xc0b\u0663 \u01c5'
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.capitalize() == 'Abc123 abc \xe0b1 \xe0b\u0663 \u01c6'
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.swapcase() == 'ABC123 abc \xe0b1 \xc0B\u0663 \u01c5'


def test_sample_predicates() -> None:
    assert 'hello World'.isalpha() == False
    assert 'hello World'.isdecimal() == False
    assert 'hello World'.isdigit() == False
    assert 'hello World'.isnumeric() == False
    assert 'hello World'.isalnum() == False
    assert 'hello World'.isspace() == False
    assert 'hello World'.isupper() == False
    assert 'hello World'.islower() == False
    assert 'hello World'.istitle() == False
    assert 'hello World'.isprintable() == True
    assert 'hello World'.isascii() == True
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.isalpha() == False
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.isdecimal() == False
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.isdigit() == False
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.isnumeric() == False
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.isalnum() == False
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.isspace() == False
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.isupper() == False
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.islower() == False
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.istitle() == False
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.isprintable() == True
    assert '\xc0\xc9\xce\xd5\xdc \xe0\xe9\xee\xf5\xfc \xff \u0178 \xdf'.isascii() == False
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.isalpha() == False
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.isdecimal() == False
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.isdigit() == False
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.isnumeric() == False
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.isalnum() == False
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.isspace() == False
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.isupper() == False
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.islower() == False
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.istitle() == False
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.isprintable() == True
    assert 'Stra\xdfe \u017f \u0149 \u01f0 \u0390 \u03b0 \u0587 \u1e96 \u1e97 \u1e98 \u1e99 \u1e9a'.isascii() == False
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.isalpha() == False
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.isdecimal() == False
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.isdigit() == False
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.isnumeric() == False
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.isalnum() == False
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.isspace() == False
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.isupper() == False
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.islower() == True
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.istitle() == False
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.isprintable() == True
    assert '\ufb00 \ufb01 \ufb02 \ufb03 \ufb04 \ufb05 \ufb06 \ufb13 \ufb14 \ufb15 \ufb16 \ufb17'.isascii() == False
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".isalpha() == False
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".isdecimal() == False
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".isdigit() == False
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".isnumeric() == False
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".isalnum() == False
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".isspace() == False
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".isupper() == False
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".islower() == False
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".istitle() == False
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".isprintable() == True
    assert "\u039f\u0394\u039f\u03a3 \u03a3\u0391\u03a3 \u03a3 \u0391\u03a3. \u03a3 \u0391\u03a3\u0391 '\u03a3' a\u03a3b \u03a3.\u0391".isascii() == False
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.isalpha() == False
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.isdecimal() == False
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.isdigit() == False
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.isnumeric() == False
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.isalnum() == False
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.isspace() == False
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.isupper() == False
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.islower() == False
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.istitle() == False
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.isprintable() == True
    assert '\u041f\u0440\u0438\u0432\u0435\u0442, \u041c\u0418\u0420! \u0451\u0401 \u0450\u0400 \u045e\u040e'.isascii() == False
    assert '\u0130stanbul \u0131I i\u0130'.isalpha() == False
    assert '\u0130stanbul \u0131I i\u0130'.isdecimal() == False
    assert '\u0130stanbul \u0131I i\u0130'.isdigit() == False
    assert '\u0130stanbul \u0131I i\u0130'.isnumeric() == False
    assert '\u0130stanbul \u0131I i\u0130'.isalnum() == False
    assert '\u0130stanbul \u0131I i\u0130'.isspace() == False
    assert '\u0130stanbul \u0131I i\u0130'.isupper() == False
    assert '\u0130stanbul \u0131I i\u0130'.islower() == False
    assert '\u0130stanbul \u0131I i\u0130'.istitle() == False
    assert '\u0130stanbul \u0131I i\u0130'.isprintable() == True
    assert '\u0130stanbul \u0131I i\u0130'.isascii() == False
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.isalpha() == False
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.isdecimal() == False
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.isdigit() == False
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.isnumeric() == False
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.isalnum() == False
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.isspace() == False
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.isupper() == False
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.islower() == False
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.istitle() == False
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.isprintable() == True
    assert '\u01c4\u01c5\u01c6 \u01c7\u01c8\u01c9\u01ca\u01cb\u01cc \u01f1\u01f2\u01f3 \u1f80\u1f88\u1f88 \u1fb3\u1fbc \u1fc3\u1fcc \u1ff3\u1ffc'.isascii() == False
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.isalpha() == False
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.isdecimal() == False
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.isdigit() == False
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.isnumeric() == False
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.isalnum() == False
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.isspace() == False
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.isupper() == False
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.islower() == False
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.istitle() == False
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.isprintable() == True
    assert '\u2170\u2171\u2172 \u2160\u2161\u2162 \u24d0\u24b6 \uff41\uff42\uff43 \uff21\uff22\uff23'.isascii() == False
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.isalpha() == False
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.isdecimal() == False
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.isdigit() == False
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.isnumeric() == False
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.isalnum() == False
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.isspace() == False
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.isupper() == False
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.islower() == False
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.istitle() == False
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.isprintable() == True
    assert '\U00010428\U00010400 \U0001044e \U0001e922\U0001e900 \U000118c0\U000118a0'.isascii() == False
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.isalpha() == False
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.isdecimal() == False
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.isdigit() == False
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.isnumeric() == False
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.isalnum() == False
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.isspace() == False
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.isupper() == False
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.islower() == False
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.istitle() == False
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.isprintable() == True
    assert '\u13e3\u13b3\u13a9 \uab70\uab71 \u13a0 \u13a1'.isascii() == False
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.isalpha() == False
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.isdecimal() == False
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.isdigit() == False
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.isnumeric() == False
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.isalnum() == False
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.isspace() == False
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.isupper() == False
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.islower() == False
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.istitle() == False
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.isprintable() == True
    assert '\u0531\u0562\u0563\u0534 \u057b \ufb13'.isascii() == False
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.isalpha() == False
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.isdecimal() == False
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.isdigit() == False
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.isnumeric() == False
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.isalnum() == False
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.isspace() == False
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.isupper() == False
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.islower() == False
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.istitle() == False
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.isprintable() == True
    assert '\u10d0 \u10d1 \u1c90 \u1c91 \u1c90\u1c91'.isascii() == False
    assert 'a\u0301e\u0300 A\u0301 \u0345'.isalpha() == False
    assert 'a\u0301e\u0300 A\u0301 \u0345'.isdecimal() == False
    assert 'a\u0301e\u0300 A\u0301 \u0345'.isdigit() == False
    assert 'a\u0301e\u0300 A\u0301 \u0345'.isnumeric() == False
    assert 'a\u0301e\u0300 A\u0301 \u0345'.isalnum() == False
    assert 'a\u0301e\u0300 A\u0301 \u0345'.isspace() == False
    assert 'a\u0301e\u0300 A\u0301 \u0345'.isupper() == False
    assert 'a\u0301e\u0300 A\u0301 \u0345'.islower() == False
    assert 'a\u0301e\u0300 A\u0301 \u0345'.istitle() == False
    assert 'a\u0301e\u0300 A\u0301 \u0345'.isprintable() == True
    assert 'a\u0301e\u0300 A\u0301 \u0345'.isascii() == False
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".isalpha() == False
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".isdecimal() == False
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".isdigit() == False
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".isnumeric() == False
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".isalnum() == False
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".isspace() == False
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".isupper() == False
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".islower() == True
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".istitle() == False
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".isprintable() == True
    assert "hello world, it's a dog's life; don't-stop 3rd 1st".isascii() == True
    assert '\u01c5ungla \u01c6 \u01c4'.isalpha() == False
    assert '\u01c5ungla \u01c6 \u01c4'.isdecimal() == False
    assert '\u01c5ungla \u01c6 \u01c4'.isdigit() == False
    assert '\u01c5ungla \u01c6 \u01c4'.isnumeric() == False
    assert '\u01c5ungla \u01c6 \u01c4'.isalnum() == False
    assert '\u01c5ungla \u01c6 \u01c4'.isspace() == False
    assert '\u01c5ungla \u01c6 \u01c4'.isupper() == False
    assert '\u01c5ungla \u01c6 \u01c4'.islower() == False
    assert '\u01c5ungla \u01c6 \u01c4'.istitle() == False
    assert '\u01c5ungla \u01c6 \u01c4'.isprintable() == True
    assert '\u01c5ungla \u01c6 \u01c4'.isascii() == False
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.isalpha() == False
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.isdecimal() == False
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.isdigit() == False
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.isnumeric() == False
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.isalnum() == False
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.isspace() == False
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.isupper() == False
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.islower() == False
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.istitle() == False
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.isprintable() == True
    assert '\xc0\xc0 \xe0\xe0 \xc0\xe0'.isascii() == False
    assert '\xdf SS ss Ss'.isalpha() == False
    assert '\xdf SS ss Ss'.isdecimal() == False
    assert '\xdf SS ss Ss'.isdigit() == False
    assert '\xdf SS ss Ss'.isnumeric() == False
    assert '\xdf SS ss Ss'.isalnum() == False
    assert '\xdf SS ss Ss'.isspace() == False
    assert '\xdf SS ss Ss'.isupper() == False
    assert '\xdf SS ss Ss'.islower() == False
    assert '\xdf SS ss Ss'.istitle() == False
    assert '\xdf SS ss Ss'.isprintable() == True
    assert '\xdf SS ss Ss'.isascii() == False
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.isalpha() == False
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.isdecimal() == False
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.isdigit() == False
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.isnumeric() == False
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.isalnum() == False
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.isspace() == False
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.isupper() == False
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.islower() == False
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.istitle() == False
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.isprintable() == True
    assert 'mixed \u0391\u03b2\u0393\u03b4 \u0395\u03b6\u0397\u03b8'.isascii() == False
    assert ''.isalpha() == False
    assert ''.isdecimal() == False
    assert ''.isdigit() == False
    assert ''.isnumeric() == False
    assert ''.isalnum() == False
    assert ''.isspace() == False
    assert ''.isupper() == False
    assert ''.islower() == False
    assert ''.istitle() == False
    assert ''.isprintable() == True
    assert ''.isascii() == True
    assert '   '.isalpha() == False
    assert '   '.isdecimal() == False
    assert '   '.isdigit() == False
    assert '   '.isnumeric() == False
    assert '   '.isalnum() == False
    assert '   '.isspace() == True
    assert '   '.isupper() == False
    assert '   '.islower() == False
    assert '   '.istitle() == False
    assert '   '.isprintable() == True
    assert '   '.isascii() == True
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.isalpha() == False
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.isdecimal() == False
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.isdigit() == False
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.isnumeric() == False
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.isalnum() == False
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.isspace() == True
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.isupper() == False
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.islower() == False
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.istitle() == False
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.isprintable() == False
    assert '\t\n\r\x0b\x0c\x1c\x1d\x1e\x1f \x85\xa0\u1680\u2000\u2003\u200a\u2028\u2029\u202f\u205f\u3000'.isascii() == False
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.isalpha() == False
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.isdecimal() == False
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.isdigit() == False
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.isnumeric() == False
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.isalnum() == False
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.isspace() == False
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.isupper() == True
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.islower() == False
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.istitle() == True
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.isprintable() == True
    assert '123 \u0661\u0662\u0663 \xb2 \xbd \u2153 \u0663 \u4e00\u4e8c\u4e09 \u32bf \u216b'.isascii() == False
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.isalpha() == False
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.isdecimal() == False
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.isdigit() == False
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.isnumeric() == False
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.isalnum() == False
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.isspace() == False
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.isupper() == False
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.islower() == False
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.istitle() == False
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.isprintable() == True
    assert 'abc123 ABC \xc0B1 \xe0b\u0663 \u01c5'.isascii() == False


def _mix(acc: int, text: str) -> int:
    for ch in text:
        acc = (acc * 1000003 + ord(ch)) % 4294967291
    return acc


# The code points are checked in ranges, one test each, so that the test battery can run them in parallel
# (testing.md §5): [upper, lower, casefold, title, capitalize, swapcase] checksums of the non-surrogates in [lo, hi).
def _case_mapping_checksums(lo: int, hi: int) -> list[int]:
    upper_sum: int = 0
    lower_sum: int = 0
    fold_sum: int = 0
    title_sum: int = 0
    cap_sum: int = 0
    swap_sum: int = 0
    cp: int = lo
    while cp < hi:
        if cp < 0xD800 or cp > 0xDFFF:
            ch: str = chr(cp)
            upper_sum = _mix(upper_sum, ch.upper())
            lower_sum = _mix(lower_sum, ch.lower())
            fold_sum = _mix(fold_sum, ch.casefold())
            title_sum = _mix(title_sum, ch.title())
            cap_sum = _mix(cap_sum, ch.capitalize())
            swap_sum = _mix(swap_sum, ch.swapcase())
        cp += 1
    return [upper_sum, lower_sum, fold_sum, title_sum, cap_sum, swap_sum]


def test_every_code_point_case_mapping_0() -> None:
    assert _case_mapping_checksums(0, 0x22000) == [3612808572, 2063864786, 1923317191, 1012845908, 1012845908, 1685979368]


def test_every_code_point_case_mapping_1() -> None:
    assert _case_mapping_checksums(0x22000, 0x44000) == [1631322650, 1631322650, 1631322650, 1631322650, 1631322650, 1631322650]


def test_every_code_point_case_mapping_2() -> None:
    assert _case_mapping_checksums(0x44000, 0x66000) == [4174114895, 4174114895, 4174114895, 4174114895, 4174114895, 4174114895]


def test_every_code_point_case_mapping_3() -> None:
    assert _case_mapping_checksums(0x66000, 0x88000) == [2421939849, 2421939849, 2421939849, 2421939849, 2421939849, 2421939849]


def test_every_code_point_case_mapping_4() -> None:
    assert _case_mapping_checksums(0x88000, 0xaa000) == [669764803, 669764803, 669764803, 669764803, 669764803, 669764803]


def test_every_code_point_case_mapping_5() -> None:
    assert _case_mapping_checksums(0xaa000, 0xcc000) == [3212557048, 3212557048, 3212557048, 3212557048, 3212557048, 3212557048]


def test_every_code_point_case_mapping_6() -> None:
    assert _case_mapping_checksums(0xcc000, 0xee000) == [1460382002, 1460382002, 1460382002, 1460382002, 1460382002, 1460382002]


def test_every_code_point_case_mapping_7() -> None:
    assert _case_mapping_checksums(0xee000, 0x110000) == [4003174247, 4003174247, 4003174247, 4003174247, 4003174247, 4003174247]


def test_every_code_point_predicates() -> None:
    alpha: int = 0
    decimal: int = 0
    digit: int = 0
    numeric: int = 0
    alnum: int = 0
    space: int = 0
    upper: int = 0
    lower: int = 0
    title: int = 0
    printable: int = 0
    cp: int = 0
    while cp < 0x110000:
        if cp < 0xD800 or cp > 0xDFFF:
            ch: str = chr(cp)
            if ch.isalpha():
                alpha += 1
            if ch.isdecimal():
                decimal += 1
            if ch.isdigit():
                digit += 1
            if ch.isnumeric():
                numeric += 1
            if ch.isalnum():
                alnum += 1
            if ch.isspace():
                space += 1
            if ch.isupper():
                upper += 1
            if ch.islower():
                lower += 1
            if ch.istitle():
                title += 1
            if ch.isprintable():
                printable += 1
        cp += 1
    assert alpha == 141028
    assert decimal == 760
    assert digit == 888
    assert numeric == 2002
    assert alnum == 142939
    assert space == 29
    assert upper == 1978
    assert lower == 2569
    assert title == 2009
    assert printable == 154810


def test_repr_escapes_non_printable() -> None:
    # What str.isprintable() rejects is escaped as \xNN / \uNNNN / \UNNNNNNNN; the rest is kept as written.
    assert repr("\xa0") == "'\\xa0'"
    assert repr("a\xadb") == "'a\\xadb'"
    assert repr("\u2028\u2029\u200b") == "'\\u2028\\u2029\\u200b'"
    assert repr("\x85\x9f\x80") == "'\\x85\\x9f\\x80'"
    assert repr("\U000e0001\U0010ffff") == "'\\U000e0001\\U0010ffff'"
    assert repr("\U0001f600 é 中 ñ") == "'\U0001f600 é 中 ñ'"
    assert repr("it's\xa0") == '"it\'s\\xa0"'
    assert repr(["\xa0", "ok"]) == "['\\xa0', 'ok']"
    assert f"{'x\u2028'!r}" == "'x\\u2028'"
    assert ascii("\xa0é") == "'\\xa0\\xe9'"


# The checksum of repr() of every non-surrogate in [lo, hi), in ranges like _case_mapping_checksums.
def _repr_checksum(lo: int, hi: int) -> int:
    acc: int = 0
    cp: int = lo
    while cp < hi:
        if cp < 0xD800 or cp > 0xDFFF:
            acc = _mix(acc, repr(chr(cp)))
        cp += 1
    return acc


def test_repr_of_every_code_point_0() -> None:
    assert _repr_checksum(0, 0x44000) == 3693757813


def test_repr_of_every_code_point_1() -> None:
    assert _repr_checksum(0x44000, 0x88000) == 120440891


def test_repr_of_every_code_point_2() -> None:
    assert _repr_checksum(0x88000, 0xcc000) == 2712430441


def test_repr_of_every_code_point_3() -> None:
    assert _repr_checksum(0xcc000, 0x110000) == 3999839545


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sample_case_mappings, test_sample_case_mappings.__name__)
    registry.add_test_method(test_sample_predicates, test_sample_predicates.__name__)
    registry.add_test_method(test_every_code_point_case_mapping_0, test_every_code_point_case_mapping_0.__name__)
    registry.add_test_method(test_every_code_point_case_mapping_1, test_every_code_point_case_mapping_1.__name__)
    registry.add_test_method(test_every_code_point_case_mapping_2, test_every_code_point_case_mapping_2.__name__)
    registry.add_test_method(test_every_code_point_case_mapping_3, test_every_code_point_case_mapping_3.__name__)
    registry.add_test_method(test_every_code_point_case_mapping_4, test_every_code_point_case_mapping_4.__name__)
    registry.add_test_method(test_every_code_point_case_mapping_5, test_every_code_point_case_mapping_5.__name__)
    registry.add_test_method(test_every_code_point_case_mapping_6, test_every_code_point_case_mapping_6.__name__)
    registry.add_test_method(test_every_code_point_case_mapping_7, test_every_code_point_case_mapping_7.__name__)
    registry.add_test_method(test_every_code_point_predicates, test_every_code_point_predicates.__name__)
    registry.add_test_method(test_repr_escapes_non_printable, test_repr_escapes_non_printable.__name__)
    registry.add_test_method(test_repr_of_every_code_point_0, test_repr_of_every_code_point_0.__name__)
    registry.add_test_method(test_repr_of_every_code_point_1, test_repr_of_every_code_point_1.__name__)
    registry.add_test_method(test_repr_of_every_code_point_2, test_repr_of_every_code_point_2.__name__)
    registry.add_test_method(test_repr_of_every_code_point_3, test_repr_of_every_code_point_3.__name__)
