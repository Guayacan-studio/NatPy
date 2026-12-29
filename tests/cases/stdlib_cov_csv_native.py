# natpy-test: kind=native-only expect=run
# summary: csv.Dialect as NatPy has it: a value built from keywords and passed to a reader; a reader of the
#   quoting modes that would convert fields is refused; an empty file has no field names
# exercises: runtime/python/natpy_stdlib/csv.py

from __future__ import annotations
import csv
import io


def _refused(quoting: int) -> bool:
    try:
        csv.reader(["a"], quoting=quoting)
    except ValueError:
        return True
    return False


def __main__() -> int:
    semi: csv.Dialect = csv.Dialect(delimiter=";", quotechar=None)
    assert semi.quoting == csv.QUOTE_NONE and list(csv.reader(['"a;b'], semi)) == [['"a', "b"]]
    out: io.StringIO = io.StringIO()
    csv.writer(out, semi, escapechar="\\").writerow(["a", 'b"', ";"])
    assert out.getvalue() == 'a;b";\\;\r\n'
    refused: bool = False
    try:
        csv.Dialect(quotechar=None, quoting=csv.QUOTE_ALL)
    except TypeError:
        refused = True
    assert refused
    assert _refused(csv.QUOTE_NONNUMERIC) and _refused(csv.QUOTE_STRINGS) and _refused(csv.QUOTE_NOTNULL)
    assert csv.DictReader([]).fieldnames == []
    return 0
