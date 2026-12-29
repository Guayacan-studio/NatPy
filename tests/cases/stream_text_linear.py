# natpy-test: kind=case expect=run
# summary: StringIO, json and html.escape handle a long text in one pass; StringIO.write copied the whole buffer for
#   every write, StringIO.readline and json's string scanner appended one character at a time to a growing str, and
#   html.escape joined its pieces by repeated concatenation, so a 200 KB string cost tens of GB of copying
# exercises: 05-stdlib/scope-triage.md
from __future__ import annotations
import html
import io
import json
import os
from test_registry import ITestRegistry


def test_stringio_write_and_read_back() -> None:
    sio = io.StringIO()
    assert sio.write("héllo") == 5
    assert sio.write(" wörld\n") == 7
    assert sio.tell() == 12
    assert sio.getvalue() == "héllo wörld\n"
    assert sio.tell() == 12
    sio.seek(0)
    assert sio.read(5) == "héllo"
    assert sio.read() == " wörld\n"
    assert sio.read() == ""


def test_stringio_write_in_the_middle_and_past_the_end() -> None:
    sio = io.StringIO("abcdef")
    sio.seek(2)
    sio.write("XY")
    assert sio.getvalue() == "abXYef"
    sio.seek(0, 2)
    sio.write("!")
    assert sio.getvalue() == "abXYef!"
    sio.seek(10)
    sio.write("z")
    assert sio.getvalue() == "abXYef!" + "\x00" * 3 + "z"
    assert sio.tell() == 11


def test_stringio_queued_writes_meet_seek_truncate_and_readline() -> None:
    sio = io.StringIO()
    sio.write("one\n")
    sio.write("two\n")
    assert sio.seek(0, 2) == 8
    sio.write("three")
    sio.truncate(6)
    assert sio.getvalue() == "one\ntw"
    sio.seek(6)
    sio.write("o\nfour")
    sio.seek(0)
    assert sio.readline() == "one\n"
    assert sio.readline(2) == "tw"
    assert sio.readline() == "o\n"
    assert sio.readline() == "four"
    assert sio.readline() == ""
    sio.seek(0)
    assert [line for line in sio] == ["one\n", "two\n", "four"]


def test_stringio_readline_size_and_non_ascii() -> None:
    sio = io.StringIO("ñandú\n中文\nend")
    assert sio.readline(3) == "ñan"
    assert sio.readline() == "dú\n"
    assert sio.readline(100) == "中文\n"
    assert sio.readline() == "end"
    assert sio.readline() == ""


def test_stringio_many_small_writes() -> None:
    sio = io.StringIO()
    for i in range(100000):
        sio.write("abcdefghi\n")
    assert sio.tell() == 1000000
    text = sio.getvalue()
    assert len(text) == 1000000
    assert text.count("\n") == 100000


def test_stringio_one_very_long_line() -> None:
    sio = io.StringIO("a" * 300000 + "\nrest")
    line = sio.readline()
    assert len(line) == 300001
    assert line[-1] == "\n"
    assert sio.readline() == "rest"


def test_bytesio_readline() -> None:
    bio = io.BytesIO(b"one\ntwo\r\nthree")
    assert bio.readline() == b"one\n"
    assert bio.readline(2) == b"tw"
    assert bio.readline() == b"o\r\n"
    assert bio.readline() == b"three"
    assert bio.readline() == b""
    bio.seek(0)
    assert [line for line in bio] == [b"one\n", b"two\r\n", b"three"]
    assert io.BytesIO(b"").readline() == b""
    big = io.BytesIO(b"abcdefghi\n" * 50000)
    total = 0
    for line in big:
        assert len(line) == 10
        total += 1
    assert total == 50000


def test_textiowrapper_tell_after_each_readline() -> None:
    payload = ("ñandú\n" + "abcdefghi\n" * 30000).encode("utf-8")
    wrapper = io.TextIOWrapper(io.BytesIO(payload), encoding="utf-8")
    consumed = 0
    first = wrapper.readline()
    consumed += len(first.encode("utf-8"))
    assert wrapper.tell() == consumed
    for i in range(30000):
        line = wrapper.readline()
        consumed += len(line.encode("utf-8"))
        assert wrapper.tell() == consumed
    assert wrapper.readline() == ""
    assert consumed == len(payload)


def test_json_strings_round_trip() -> None:
    samples = ["", "plain", 'quo"te', "back\\slash", "tab\tnl\nff\fbs\b", "ñandú 中文 😀", "ctl\x01\x1f"]
    for s in samples:
        assert json.loads(json.dumps(s)) == s
        assert json.loads(json.dumps(s, ensure_ascii=False)) == s
    assert json.dumps("ñ\"\n") == '"\\u00f1\\"\\n"'
    assert json.dumps("a😀b") == '"a\\ud83d\\ude00b"'
    assert json.dumps("ñ😀", ensure_ascii=False) == '"ñ😀"'
    assert json.loads('"a\\u00f1\\n\\"b\\/c"') == 'añ\n"b/c'
    assert json.loads('"\\ud83d\\ude00x"') == "😀x"
    assert json.dumps(json.loads('["ab", "c\\td", "ñ"]')) == '["ab", "c\\td", "\\u00f1"]'


def test_json_long_strings() -> None:
    long_text = "abcdefghij" * 20000
    encoded = json.dumps(long_text)
    assert len(encoded) == 200002
    assert json.loads(encoded) == long_text
    mixed = ("ab\n\"c" + "ñ" * 10) * 10000
    again = json.loads(json.dumps(mixed))
    assert again == mixed
    record: dict[str, object | None] = {"k": long_text}
    assert json.dumps(record, sort_keys=True) == '{"k": "' + long_text + '"}'


def test_json_string_errors_keep_their_position() -> None:
    try:
        json.loads('"abc')
        assert False
    except ValueError as e:
        assert "Unterminated string" in str(e)
    try:
        json.loads('"ab\x01c"')
        assert False
    except ValueError as e:
        assert "Invalid control character" in str(e)
        assert "char 3" in str(e)


def test_html_escape() -> None:
    assert html.escape("<a href=\"x\">&</a>") == "&lt;a href=&quot;x&quot;&gt;&amp;&lt;/a&gt;"
    assert html.escape("ñ中") == "ñ中"
    assert html.escape("") == ""


def test_html_escape_a_long_text() -> None:
    text = "a<b>&" * 40000
    out = html.escape(text)
    assert len(out) == 40000 * (1 + 4 + 1 + 4 + 5)
    assert out[:15] == "a&lt;b&gt;&amp;"


def test_popen_output_is_read_back() -> None:
    out = os.popen("echo natpy_popen_linear").read()
    assert out == "natpy_popen_linear\n"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_stringio_write_and_read_back, test_stringio_write_and_read_back.__name__)
    registry.add_test_method(test_stringio_write_in_the_middle_and_past_the_end, test_stringio_write_in_the_middle_and_past_the_end.__name__)
    registry.add_test_method(test_stringio_queued_writes_meet_seek_truncate_and_readline, test_stringio_queued_writes_meet_seek_truncate_and_readline.__name__)
    registry.add_test_method(test_stringio_readline_size_and_non_ascii, test_stringio_readline_size_and_non_ascii.__name__)
    registry.add_test_method(test_stringio_many_small_writes, test_stringio_many_small_writes.__name__)
    registry.add_test_method(test_stringio_one_very_long_line, test_stringio_one_very_long_line.__name__)
    registry.add_test_method(test_bytesio_readline, test_bytesio_readline.__name__)
    registry.add_test_method(test_textiowrapper_tell_after_each_readline, test_textiowrapper_tell_after_each_readline.__name__)
    registry.add_test_method(test_json_strings_round_trip, test_json_strings_round_trip.__name__)
    registry.add_test_method(test_json_long_strings, test_json_long_strings.__name__)
    registry.add_test_method(test_json_string_errors_keep_their_position, test_json_string_errors_keep_their_position.__name__)
    registry.add_test_method(test_html_escape, test_html_escape.__name__)
    registry.add_test_method(test_html_escape_a_long_text, test_html_escape_a_long_text.__name__)
    registry.add_test_method(test_popen_output_is_read_back, test_popen_output_is_read_back.__name__)
