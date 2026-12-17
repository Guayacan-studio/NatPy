# natpy-test: kind=case expect=run
# summary: html.escape writes &#x27; and honors quote=False; html.unescape follows CPython's character-reference rules
#   (numeric, hex, invalid and out-of-range references, entities with and without the semicolon)
# exercises: 05-stdlib/scope-triage.md
from __future__ import annotations
import html
from test_registry import ITestRegistry


def test_escape() -> None:
    assert html.escape("a & b < c > d \" e ' f") == "a &amp; b &lt; c &gt; d &quot; e &#x27; f"
    assert html.escape("\"'<", quote=False) == "\"'&lt;"
    assert html.escape("") == ""


def test_unescape_named() -> None:
    assert html.unescape("&amp; &lt; &gt; &quot; &apos;") == "& < > \" '"
    assert html.unescape("&copy; &copy &eacute;") == "© © é"
    assert html.unescape("&ampx") == "&x"
    assert html.unescape("&notit; &nosuchname; &") == "¬it; &nosuchname; &"
    assert html.unescape("no references") == "no references"
    assert html.unescape("a&b&c;&;&&amp;") == "a&b&c;&;&&"


def test_unescape_numeric() -> None:
    assert html.unescape("&#39; &#x27; &#X41; &#65") == "' ' A A"
    assert html.unescape("&#128512;&#x1F600;") == "\U0001f600\U0001f600"
    assert html.unescape("&#0; &#128; &#x81; &#13;") == "� € \x81 \r"
    assert html.unescape("&#xD800; &#1114112; &#99999999999999999999;") == "� � �"
    assert html.unescape("&#1; &#x7f; &#xfdd0;") == "  "
    assert html.unescape("&#; &#x; &#xg") == "&#; &#x; &#xg"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_escape, test_escape.__name__)
    registry.add_test_method(test_unescape_named, test_unescape_named.__name__)
    registry.add_test_method(test_unescape_numeric, test_unescape_numeric.__name__)
