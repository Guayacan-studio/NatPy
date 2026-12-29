# natpy-test: kind=case expect=run
# summary: csv -- dialect options that are refused, escapes and line ends in every reader state, fields a writer must
#   quote or cannot write, and DictReader / DictWriter rows that do not match their columns
# exercises: runtime/python/natpy_stdlib/csv.py

from __future__ import annotations
import csv
import io
import threading
from typing import Callable
from test_registry import ITestRegistry


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except csv.Error as e:
        return "Error: " + str(e)
    except TypeError as e:
        return "TypeError: " + str(e)
    except ValueError as e:
        return "ValueError: " + str(e)
    return "nothing"


def test_refused_options() -> None:
    a: list[str] = ["a b"]
    print(_error(lambda: csv.reader(a, quoting=9)))
    print(_error(lambda: csv.reader(a, quoting=-1)))
    print(_error(lambda: csv.reader(a, delimiter="")))
    print(_error(lambda: csv.reader(a, delimiter="ab")))
    print(_error(lambda: csv.reader(a, quotechar="ab")))
    print(_error(lambda: csv.reader(a, escapechar="ab")))
    print(_error(lambda: csv.reader(a, delimiter="\n")))
    print(_error(lambda: csv.reader(a, delimiter="\r")))
    print(_error(lambda: csv.reader(a, escapechar=" ", skipinitialspace=True)))
    print(_error(lambda: csv.reader(a, escapechar=",")))
    print(_error(lambda: csv.reader(a, quotechar=",")))
    print(_error(lambda: csv.reader(a, escapechar='"')))
    print(_error(lambda: csv.reader(a, delimiter="x", lineterminator="x\n")))
    assert list(csv.reader(a, quotechar=" ")) == [["a b"]] and list(csv.reader(a, escapechar=" ")) == [["ab"]]


def _rows(lines: list[str], **options: bool) -> str:
    try:
        return repr(list(csv.reader(lines, escapechar="\\", strict=options.get("strict", False),
                                    doublequote=options.get("doublequote", True))))
    except csv.Error as e:
        return str(e)


def test_reader_states() -> None:
    for lines in (["\\,a,b\\,c"], ["a\\\n", "b,c"], ["a\\", "b,c"], ["a\\\n"], ["a\\"], ["\\\n"], ['"a\\"b",c'], ['"a\\', 'b"'],
                  ['"a\\\n', 'b"'], ['"a', 'b"'], ['"a"x,b'], ['"a""b"'], ['"a"\n', "b"], ['"a",b\r\n'], ["a\r\n\r\n", "b"],
                  ["\n", "\r\n", "", "a"], ["a,\n"], ["a\rb"], ["a\\\r\n", "b"], ["a\\\nb\n"], ["a\\\n,b\n"], ["a\\\n\\,b"], ['"'], [" a, b"]):
        print(repr(lines), _rows(lines), _rows(lines, strict=True), _rows(lines, doublequote=False))
    assert list(csv.reader(['"a",b\\,c'], quoting=csv.QUOTE_NONE, escapechar="\\")) == [['"a"', "b,c"]]
    assert list(csv.reader(["a,  b,  \" c\""], skipinitialspace=True)) == [["a", "b", " c"]]


def test_field_limit() -> None:
    before: int = csv.field_size_limit(3)
    message: str = _error(lambda: list(csv.reader(["abcd"])))
    assert csv.field_size_limit() == 3 and csv.field_size_limit(before) == 3
    assert message == "Error: field larger than field limit (3)"


def _written(row: list[object | None], quoting: int, delimiter: str = ",", escapechar: str = "\\",
             doublequote: bool = True, skipinitialspace: bool = False) -> str:
    out: io.StringIO = io.StringIO()
    try:
        csv.writer(out, delimiter=delimiter, quoting=quoting, escapechar=escapechar, doublequote=doublequote,
                   skipinitialspace=skipinitialspace, lineterminator="|\n").writerow(row)
    except csv.Error as e:
        return str(e)
    return repr(out.getvalue())


def test_writer() -> None:
    rows: list[list[object | None]] = [
        ["a,b", 'q"q', "e\\e", "n\nn", "r\rr", "t|t"], [None], [""], [None, ""], [True, 1, 2.5, "s", None], [],
    ]
    for mode in range(6):
        for row in rows:
            print(mode, _written(row, mode), _written(row, mode, doublequote=False))
            print(mode, _written(row, mode, delimiter=" ", skipinitialspace=True), _written(row, mode, delimiter=" "))
    out: io.StringIO = io.StringIO()
    assert _error(lambda: csv.writer(out, doublequote=False).writerow(['a"b'])) == \
        "Error: need to escape, but no escapechar set"


def test_dialect_names() -> None:
    csv.register_dialect("semi", delimiter=";")
    csv.register_dialect("semi", delimiter=";", quoting=csv.QUOTE_NONE, escapechar="\\")
    assert "semi" in csv.list_dialects() and csv.get_dialect("semi").delimiter == ";"
    assert list(csv.reader(['a;"b'], "semi")) == [["a", '"b']]
    csv.unregister_dialect("semi")
    assert _error(lambda: csv.unregister_dialect("semi")) == _error(lambda: csv.get_dialect("semi")) == "Error: unknown dialect"
    assert csv.list_dialects()[:3] == ["excel", "excel-tab", "unix"]
    csv.register_dialect("excel-tab", delimiter=":")
    assert list(csv.reader(["a:b"], "excel-tab")) == [["a", "b"]]
    csv.register_dialect("excel-tab", delimiter="\t")
    assert "semi" not in csv.list_dialects() and list(csv.reader(["a\tb"], "excel-tab")) == [["a", "b"]]


def test_registered_dialects_do_not_change() -> None:
    got: csv.Dialect = csv.get_dialect("excel")
    try:
        got.delimiter = ";"
    except AttributeError:
        pass
    assert list(csv.reader(["a,b;c"])) == [["a", "b;c"]] and csv.get_dialect("excel").delimiter == ","


def test_dialects_from_threads() -> None:
    bad: list[int] = []

    def work() -> None:
        for i in range(200):
            csv.register_dialect("t" + str(i % 7), delimiter=";")
            if list(csv.reader(["a,b"])) != [["a", "b"]]:
                bad.append(i)

    threads: list[threading.Thread] = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for i in range(7):
        csv.unregister_dialect("t" + str(i))
    assert bad == [] and csv.list_dialects()[:3] == ["excel", "excel-tab", "unix"]


def test_dict_rows() -> None:
    r: csv.DictReader = csv.DictReader(["a,b", "", "1,2", "3"], restval="-")
    rows = list(r)
    assert [row["a"] for row in rows] == ["1", "3"] and [row["b"] for row in rows] == ["2", "-"]
    assert list(csv.DictReader(["1,2"], fieldnames=("x", "y")))[0]["y"] == "2"
    assert _error(lambda: csv.DictWriter(io.StringIO(), ["a"], extrasaction="no")).startswith("ValueError: extrasaction (no)")
    out: io.StringIO = io.StringIO()
    w: csv.DictWriter = csv.DictWriter(out, ["a", "b"], restval="-", extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    w.writerow({"a": "1", "z": "9"})
    w.writerows([{"b": "2"}])
    assert out.getvalue() == "a,b\n1,-\n-,2\n"
    strict: csv.DictWriter = csv.DictWriter(out, ["a"])
    assert _error(lambda: strict.writerow({"a": "1", "z": "2"})).startswith("ValueError: dict contains fields not in")
    strict.writerow({"a": "1"})


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_refused_options, test_refused_options.__name__)
    registry.add_test_method(test_reader_states, test_reader_states.__name__)
    registry.add_test_method(test_field_limit, test_field_limit.__name__)
    registry.add_test_method(test_writer, test_writer.__name__)
    registry.add_test_method(test_dialect_names, test_dialect_names.__name__)
    registry.add_test_method(test_dict_rows, test_dict_rows.__name__)
    registry.add_test_method(test_registered_dialects_do_not_change, test_registered_dialects_do_not_change.__name__)
    registry.add_test_method(test_dialects_from_threads, test_dialects_from_threads.__name__)
