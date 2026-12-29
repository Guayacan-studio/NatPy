# natpy-test: kind=case expect=run
# summary: csv.reader/writer/DictReader/DictWriter against the CPython oracle -- basic/quoted/escaped/empty
#          fields, quoted fields spanning physical lines (list of lines and text streams), CRLF, dialects and
#          dialect knobs, errors, line_num/next(), writer quoting modes, dict rows
# exercises: runtime/python/natpy_stdlib/csv.py

from __future__ import annotations
import csv
import io
from test_registry import ITestRegistry


def _rows(lines: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in csv.reader(lines):
        rows.append(row)
    return rows


def _written(rows: list[list[str]]) -> str:
    out: io.StringIO = io.StringIO()
    w = csv.writer(out)
    w.writerows(rows)
    return out.getvalue()


# ---- basic comma-separated rows ----

def test_basic_rows() -> None:
    rows: list[list[str]] = _rows(["a,b,c", "1,2,3"])
    assert rows == [["a", "b", "c"], ["1", "2", "3"]]


# ---- quoted fields, including a comma embedded inside quotes ----

def test_quoted_field_with_embedded_comma() -> None:
    rows: list[list[str]] = _rows(['"hello, world",foo', "plain,row"])
    assert rows == [["hello, world", "foo"], ["plain", "row"]]


# ---- escaped double-quotes ("" inside a quoted field) ----

def test_escaped_double_quote() -> None:
    assert _rows(['"quoted""inside",val']) == [['quoted"inside', "val"]]


# ---- a bare quote char mid-unquoted-field is literal (not an escape) ----

def test_unquoted_field_literal_quotes() -> None:
    assert _rows(['say ""hi"" there,end']) == [['say ""hi"" there', "end"]]
    # characters after a closing quote are appended literally
    assert _rows(['"ab"cd,ef']) == [["abcd", "ef"]]


# ---- empty fields (leading, middle, trailing) and a fully-blank line ----

def test_empty_fields_and_blank_line() -> None:
    rows: list[list[str]] = _rows(["a,,b", ",x,", ""])
    assert rows == [["a", "", "b"], ["", "x", ""], []]
    # a blank line yields a row with zero fields, not one empty-string field
    assert len(rows[2]) == 0


# ---- custom delimiter / quote character ----

def test_custom_delimiter_and_quotechar() -> None:
    rows: list[list[str]] = []
    for row in csv.reader(["a;b;c"], delimiter=";"):
        rows.append(row)
    assert rows == [["a", "b", "c"]]
    quoted: list[list[str]] = []
    for row in csv.reader(["'a,b',c"], quotechar="'"):
        quoted.append(row)
    assert quoted == [["a,b", "c"]]


# ---- trailing \r\n line terminators are stripped before parsing ----

def test_trailing_line_terminator_stripped() -> None:
    assert _rows(["a,b\r\n", "c,d\n"]) == [["a", "b"], ["c", "d"]]


# ---- a quoted field spanning physical lines: the reader pulls the next line while a quote is open ----

def test_multiline_quoted_field_from_lines() -> None:
    rows: list[list[str]] = _rows(['"a\n', 'b",c\n', "d\n"])
    assert rows == [["a\nb", "c"], ["d"]]
    # the line break inside the cell keeps its own spelling
    assert _rows(['"a\r\n', 'b",c\r\n']) == [["a\r\nb", "c"]]
    # a line without a terminator contributes no break
    assert _rows(['"a', 'b",c']) == [["ab", "c"]]
    # a blank physical line inside quotes stays inside the cell
    assert _rows(['"a\n', "\n", 'b",c\n']) == [["a\n\nb", "c"]]
    # doubled quotes next to the break
    assert _rows(['"say ""hi""\n', 'there",x\n']) == [['say "hi"\nthere', "x"]]
    # three physical lines, two of them cells
    assert _rows(['x,"p\n', 'q\n', 'r",y\n', "z,w\n"]) == [["x", "p\nq\nr", "y"], ["z", "w"]]


def test_multiline_quoted_field_from_text_stream() -> None:
    text: str = 'id,text\r\n1,"first line\r\nsecond line"\r\n2,plain\r\n3,"a\r\n\r\nb"\r\n'
    rows: list[list[str]] = []
    for row in csv.reader(io.StringIO(text)):
        rows.append(row)
    assert rows == [["id", "text"], ["1", "first line\r\nsecond line"], ["2", "plain"], ["3", "a\r\n\r\nb"]]
    # newline='' semantics: a stream that yields lines whole (terminator kept) reads the same way
    assert [len(r) for r in rows] == [2, 2, 2, 2]


def test_end_of_data_inside_quotes() -> None:
    # a quote left open at the end of the data yields the partial field
    assert _rows(['a,"b\n', "c"]) == [["a", "b\nc"]]
    raised: bool = False
    try:
        for row in csv.reader(['a,"b\n'], strict=True):
            pass
    except csv.Error:
        raised = True
    assert raised


# ---- dialect knobs ----

def test_dialects_and_knobs() -> None:
    tab: list[list[str]] = []
    for row in csv.reader(["a\tb\tc"], dialect="excel-tab"):
        tab.append(row)
    assert tab == [["a", "b", "c"]]
    esc: list[list[str]] = []
    for row in csv.reader(['a\\,b,c\\"d'], escapechar="\\", quoting=csv.QUOTE_NONE):
        esc.append(row)
    assert esc == [["a,b", 'c"d']]
    sk: list[list[str]] = []
    for row in csv.reader(['a, b, "c d"'], skipinitialspace=True):
        sk.append(row)
    assert sk == [["a", "b", "c d"]]
    dq: list[list[str]] = []
    for row in csv.reader(['"x"y,z'], doublequote=False):
        dq.append(row)
    assert dq == [["xy", "z"]]
    csv.register_dialect("semi", delimiter=";", quotechar="'")
    reg: list[list[str]] = []
    for row in csv.reader(["a;'b;c'"], dialect="semi"):
        reg.append(row)
    assert reg == [["a", "b;c"]]
    assert csv.get_dialect("semi").delimiter == ";"
    assert "semi" in csv.list_dialects()
    csv.unregister_dialect("semi")
    assert "semi" not in csv.list_dialects()


# ---- errors ----

def test_reader_errors() -> None:
    unquoted_newline: bool = False
    try:
        _rows(["a\rb"])
    except csv.Error:
        unquoted_newline = True
    assert unquoted_newline
    strict_quote: bool = False
    try:
        for row in csv.reader(['"a"b'], strict=True):
            pass
    except csv.Error:
        strict_quote = True
    assert strict_quote
    unknown: bool = False
    try:
        csv.reader(["a"], dialect="no-such-dialect")
    except csv.Error:
        unknown = True
    assert unknown
    old: int = csv.field_size_limit(4)
    too_big: bool = False
    try:
        _rows(["abcde,f"])
    except csv.Error:
        too_big = True
    assert too_big
    assert csv.field_size_limit(old) == 4
    bad_delim: bool = False
    try:
        csv.reader(["a"], delimiter="ab")
    except TypeError:
        bad_delim = True
    assert bad_delim


# ---- line_num and next() share the one stream position ----

def test_line_num_and_next() -> None:
    r = csv.reader(["h1,h2\n", '1,"a\n', 'b"\n', "3,4\n"])
    assert next(r) == ["h1", "h2"]
    assert r.line_num == 1
    rest: list[list[str]] = []
    for row in r:
        rest.append(row)
    assert rest == [["1", "a\nb"], ["3", "4"]]
    assert r.line_num == 4


# ---- writer ----

def test_writer_minimal_quoting() -> None:
    out: io.StringIO = io.StringIO()
    w = csv.writer(out)
    w.writerow(["a", "b c", "d,e", 'f"g', "h\ni", ""])
    w.writerow([1, 2.5, True, None, "x"])
    w.writerow([""])
    w.writerow([])
    w.writerows([["p", "q"], ["r", "s"]])
    assert out.getvalue() == 'a,b c,"d,e","f""g","h\ni",\r\n1,2.5,True,,x\r\n""\r\n\r\np,q\r\nr,s\r\n'


def test_writer_quoting_modes() -> None:
    out: io.StringIO = io.StringIO()
    csv.writer(out, quoting=csv.QUOTE_NONNUMERIC, lineterminator="\n").writerow(["a", 1, 2.5, None, "z"])
    csv.writer(out, dialect="unix").writerow(["a", 1, None])
    csv.writer(out, delimiter="\t", quoting=csv.QUOTE_NONE, escapechar="\\", lineterminator="\n").writerow(
        ["a\tb", "c\\d", "e"]
    )
    csv.writer(out, quoting=csv.QUOTE_STRINGS, lineterminator="\n").writerow(["a", 1, None, ""])
    csv.writer(out, quoting=csv.QUOTE_NOTNULL, lineterminator="\n").writerow(["a", 1, None, ""])
    csv.writer(out, lineterminator="|").writerow(["x|y", "z"])
    csv.writer(out, doublequote=False, escapechar="\\", lineterminator="\n").writerow(['q"r'])
    assert out.getvalue() == (
        '"a",1,2.5,"","z"\n'
        + '"a","1",""\n'
        + "a\\\tb\tc\\\\d\te\n"
        + '"a",1,,""\n'
        + '"a","1",,""\n'
        + '"x|y",z|'
        + 'q\\"r\n'
    )


def test_writer_errors() -> None:
    out: io.StringIO = io.StringIO()
    no_escape: bool = False
    try:
        csv.writer(out, quoting=csv.QUOTE_NONE).writerow(["a,b"])
    except csv.Error:
        no_escape = True
    assert no_escape
    single_empty: bool = False
    try:
        csv.writer(out, quoting=csv.QUOTE_NONE).writerow([""])
    except csv.Error:
        single_empty = True
    assert single_empty


def test_roundtrip_through_a_stream() -> None:
    rows: list[list[str]] = [
        ["id", "text"],
        ["1", "first line\nsecond line"],
        ["2", 'He said "hi", twice'],
        ["3", "tab\there"],
        ["4", ""],
        ["5", "\r\nleading break"],
    ]
    text: str = _written(rows)
    back: list[list[str]] = []
    for row in csv.reader(io.StringIO(text)):
        back.append(row)
    assert back == rows


# ---- dict rows ----

def test_dict_reader_and_writer() -> None:
    src: io.StringIO = io.StringIO('name,age\r\n"Ann\r\nB",3\r\nCy,4\r\n')
    dr = csv.DictReader(src)
    assert dr.fieldnames == ["name", "age"]
    names: list[str] = []
    ages: list[str] = []
    for rec in dr:
        names.append(rec["name"])
        ages.append(rec["age"])
    assert names == ["Ann\r\nB", "Cy"]
    assert ages == ["3", "4"]
    given: list[str] = []
    for rec in csv.DictReader(io.StringIO("1,2\n3,4\n"), ["x", "y"]):
        given.append(rec["x"] + rec["y"])
    assert given == ["12", "34"]
    out: io.StringIO = io.StringIO()
    dw = csv.DictWriter(out, ["k", "v"])
    dw.writeheader()
    dw.writerow({"k": "a", "v": "1"})
    dw.writerows([{"k": "b", "v": "2"}, {"v": "3", "k": "c"}])
    assert out.getvalue() == "k,v\r\na,1\r\nb,2\r\nc,3\r\n"
    extra: bool = False
    try:
        dw.writerow({"k": "a", "zzz": "1"})
    except ValueError:
        extra = True
    assert extra


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_basic_rows, test_basic_rows.__name__)
    registry.add_test_method(test_quoted_field_with_embedded_comma, test_quoted_field_with_embedded_comma.__name__)
    registry.add_test_method(test_escaped_double_quote, test_escaped_double_quote.__name__)
    registry.add_test_method(test_unquoted_field_literal_quotes, test_unquoted_field_literal_quotes.__name__)
    registry.add_test_method(test_empty_fields_and_blank_line, test_empty_fields_and_blank_line.__name__)
    registry.add_test_method(test_custom_delimiter_and_quotechar, test_custom_delimiter_and_quotechar.__name__)
    registry.add_test_method(test_trailing_line_terminator_stripped, test_trailing_line_terminator_stripped.__name__)
    registry.add_test_method(test_multiline_quoted_field_from_lines, test_multiline_quoted_field_from_lines.__name__)
    registry.add_test_method(
        test_multiline_quoted_field_from_text_stream, test_multiline_quoted_field_from_text_stream.__name__
    )
    registry.add_test_method(test_end_of_data_inside_quotes, test_end_of_data_inside_quotes.__name__)
    registry.add_test_method(test_dialects_and_knobs, test_dialects_and_knobs.__name__)
    registry.add_test_method(test_reader_errors, test_reader_errors.__name__)
    registry.add_test_method(test_line_num_and_next, test_line_num_and_next.__name__)
    registry.add_test_method(test_writer_minimal_quoting, test_writer_minimal_quoting.__name__)
    registry.add_test_method(test_writer_quoting_modes, test_writer_quoting_modes.__name__)
    registry.add_test_method(test_writer_errors, test_writer_errors.__name__)
    registry.add_test_method(test_roundtrip_through_a_stream, test_roundtrip_through_a_stream.__name__)
    registry.add_test_method(test_dict_reader_and_writer, test_dict_reader_and_writer.__name__)
