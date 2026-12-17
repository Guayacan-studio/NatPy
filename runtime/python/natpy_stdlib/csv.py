"""csv -- comma-separated-value reading and writing (docs/05-stdlib/modules.md's
`csv` row).

Ordinary stdlib Python, a port of CPython 3.14's `Modules/_csv.c` state
machines -- the reader's character scanner and the writer's field joiner --
over `str`'s existing methods; no C++ runtime primitive, no
`@__cpp_include__`. Where the API is the same it behaves the same, byte for
byte, which `tests/cases/csv_wave2.py` checks against the CPython oracle.

Surface: `reader`, `writer`, `DictReader`, `DictWriter`, `Dialect`,
`register_dialect`/`unregister_dialect`/`get_dialect`/`list_dialects`,
`field_size_limit`, `Error`, the six `QUOTE_*` constants, and the three
dialects CPython registers (`"excel"`, `"excel-tab"`, `"unix"`).

## Reading

``reader(csvfile, dialect="excel", delimiter=None, ...)`` accepts any
iterable of text lines: an open text file (which iterates its lines, line
terminators included), a `StringIO`, or a plain `list[str]` of lines with or
without terminators. A quoted field may span several physical lines -- the
reader pulls the next item from *csvfile* while a quote is open, exactly as
CPython's does -- so a cell holding line breaks arrives as one field with the
line breaks inside it (``'"a\\nb",c\\n'`` read from a file, or the same two
lines from a list, is ``['a\\nb', 'c']``). The scanner is CPython's: a field
is quoted only when *quotechar* is its first character; ``""`` inside quotes
is one quote when ``doublequote`` is true; characters after a closing quote
are appended literally unless ``strict``; ``escapechar`` makes the next
character literal; a blank line is a row with no fields; a line break seen
outside quotes ends the record (a lone ``\\r`` or ``\\n`` in the middle of an
unquoted line is `Error`, "new-line character seen in unquoted field",
unless it is the line's own terminator). The reader keeps `line_num` (the
number of lines consumed from *csvfile*) and `dialect`.

``next(reader)`` and a ``for`` loop share the one stream position: calling
``next`` for a header and then looping continues after it.

## Writing

``writer(csvfile, ...)`` takes any `io.Writer[str]` -- every `io` text stream
(`StringIO`, a `TextIOWrapper`) is one. ``writerow(row)`` joins the fields
with CPython's quoting rules (a field is quoted when it holds the delimiter,
the quote character, the escape character, a ``\\r``/``\\n`` or any
character of the line terminator; ``QUOTE_ALL``/``QUOTE_NONNUMERIC``/
``QUOTE_STRINGS``/``QUOTE_NOTNULL`` quote by type; a row of one empty field is
written ``""``), appends the dialect's `lineterminator` (``"\\r\\n"`` unless
the dialect says otherwise) and passes the line to ``csvfile.write``. A
field that is not a `str` is written as ``str(field)`` and ``None`` as an
empty field. ``writerows(rows)`` calls ``writerow`` per row.

## Deviations from CPython

1. **Row types.** `reader` yields `list[str]`, so the quoting modes whose
   reading converts or nulls fields (`QUOTE_NONNUMERIC`, `QUOTE_STRINGS`,
   `QUOTE_NOTNULL`) are `ValueError` for a reader (a writer takes all six).
   `writerow` takes an `Iterable[object | None]`: `list[str]`, `list[int]`,
   `list[float]` and a mixed list literal all convert to it.
2. **Overriding a dialect.** A keyword left at its default `None` keeps the
   dialect's own value, so `quotechar=None` / `escapechar=None` cannot
   *unset* a dialect's character (CPython treats `quotechar=None` as "no
   quoting"); pass ``quoting=QUOTE_NONE`` to turn quoting off. `Dialect` is a
   plain value class built from keywords (``Dialect(delimiter=";")``), not a
   class whose attributes a user subclass overrides; `register_dialect` takes
   the same keywords. A registered dialect name or a `Dialect` instance is
   accepted wherever CPython takes either.
3. **`DictReader`/`DictWriter`** work on `dict[str, str]` rows
   (`DictReader`) and `Mapping[str, object]` rows (`DictWriter`: a value cannot be `None`): a short
   row's missing keys take *restval*, which is the string ``""`` rather than
   `None`; `restkey` (collecting surplus values under one key) is not
   provided -- surplus values are ignored. A `dict` does not iterate in
   insertion order, so `DictReader` exposes `fieldnames` for the column order.
   Their `__init__` takes the dialect by *name* (`dialect: str`): a union
   `str | Dialect` parameter followed by defaulted ones in an `__init__` does
   not compile today (the expansion leaves a required parameter after
   defaulted ones), while the free functions `reader`/`writer` take both.
4. `csv.Sniffer`, `csv.excel` & co. as classes, and the pre-3.13 behaviors
   CPython itself dropped are not provided.
5. The `Error` raised for a malformed record is a plain `Exception`
   subclass (`csv.Error`); CPython's is `_csv.Error`, the same type.
"""
from __future__ import annotations

from typing import Final, Iterable, Iterator, Mapping, Sequence
from io import Writer as TextSink


QUOTE_MINIMAL: Final[int] = 0
QUOTE_ALL: Final[int] = 1
QUOTE_NONNUMERIC: Final[int] = 2
QUOTE_NONE: Final[int] = 3
QUOTE_STRINGS: Final[int] = 4
QUOTE_NOTNULL: Final[int] = 5

__version__: Final[str] = "1.0"

# Reader states, `_csv.c`'s ParserState.
_START_RECORD: Final[int] = 0
_START_FIELD: Final[int] = 1
_ESCAPED_CHAR: Final[int] = 2
_IN_FIELD: Final[int] = 3
_IN_QUOTED_FIELD: Final[int] = 4
_ESCAPE_IN_QUOTED_FIELD: Final[int] = 5
_QUOTE_IN_QUOTED_FIELD: Final[int] = 6
_EAT_CRNL: Final[int] = 7
_AFTER_ESCAPED_CRNL: Final[int] = 8


class Error(Exception):
    """Raised for a malformed record or a dialect value the writer cannot
    represent (CPython's `_csv.Error`)."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg)


_field_limit: int = 131072


def field_size_limit(new_limit: int | None = None) -> int:
    """Return the maximum field size the reader accepts; with an argument,
    set it first (the previous limit is what is returned)."""
    global _field_limit
    old: int = _field_limit
    if new_limit is not None:
        _field_limit = new_limit
    return old


class Dialect:
    """The options of a CSV dialect, validated like CPython's `_csv.Dialect`.

    ``escapechar`` and ``quotechar`` are ``None`` when unset. ``quotechar=None``
    with ``quoting`` left at its default means ``QUOTE_NONE``.
    """

    delimiter: str
    quotechar: str | None
    escapechar: str | None
    doublequote: bool
    skipinitialspace: bool
    lineterminator: str
    quoting: int
    strict: bool

    def __init__(
        self,
        delimiter: str = ",",
        quotechar: str | None = '"',
        doublequote: bool = True,
        skipinitialspace: bool = False,
        lineterminator: str = "\r\n",
        quoting: int | None = None,
        escapechar: str | None = None,
        strict: bool = False,
    ) -> None:
        mode: int = QUOTE_MINIMAL
        if quoting is not None:
            mode = quoting
        elif quotechar is None:
            mode = QUOTE_NONE
        if mode < QUOTE_MINIMAL or mode > QUOTE_NOTNULL:
            raise TypeError('bad "quoting" value')
        if len(delimiter) != 1:
            raise TypeError('"delimiter" must be a unicode character, not a string of length ' + str(len(delimiter)))
        if quotechar is not None and len(quotechar) != 1:
            raise TypeError(
                '"quotechar" must be a unicode character or None, not a string of length ' + str(len(quotechar))
            )
        if escapechar is not None and len(escapechar) != 1:
            raise TypeError(
                '"escapechar" must be a unicode character or None, not a string of length ' + str(len(escapechar))
            )
        if mode != QUOTE_NONE and quotechar is None:
            raise TypeError("quotechar must be set if quoting enabled")
        _check_char("delimiter", delimiter, lineterminator, True)
        if escapechar is not None:
            _check_char("escapechar", escapechar, lineterminator, not skipinitialspace)
        if quotechar is not None:
            _check_char("quotechar", quotechar, lineterminator, not skipinitialspace)
        if escapechar is not None and delimiter == escapechar:
            raise ValueError("bad delimiter or escapechar value")
        if quotechar is not None and delimiter == quotechar:
            raise ValueError("bad delimiter or quotechar value")
        if escapechar is not None and quotechar is not None and escapechar == quotechar:
            raise ValueError("bad escapechar or quotechar value")
        self.delimiter = delimiter
        self.quotechar = quotechar
        self.escapechar = escapechar
        self.doublequote = doublequote
        self.skipinitialspace = skipinitialspace
        self.lineterminator = lineterminator
        self.quoting = mode
        self.strict = strict


def _check_char(name: str, c: str, lineterminator: str, allowspace: bool) -> None:
    if c == "\r" or c == "\n" or (c == " " and not allowspace):
        raise ValueError("bad " + name + " value")
    if c in lineterminator:
        raise ValueError("bad " + name + " or lineterminator value")


_registry: dict[str, Dialect] = {}


def _registered(name: str) -> Dialect:
    if name == "excel":
        return Dialect()
    if name == "excel-tab":
        return Dialect(delimiter="\t")
    if name == "unix":
        return Dialect(lineterminator="\n", quoting=QUOTE_ALL)
    found: Dialect | None = _registry.get(name)
    if found is None:
        raise Error("unknown dialect")
    return found


def register_dialect(
    name: str,
    delimiter: str = ",",
    quotechar: str | None = '"',
    doublequote: bool = True,
    skipinitialspace: bool = False,
    lineterminator: str = "\r\n",
    quoting: int | None = None,
    escapechar: str | None = None,
    strict: bool = False,
) -> None:
    """Register a dialect under *name* (validated like `Dialect`)."""
    _registry[name] = Dialect(
        delimiter, quotechar, doublequote, skipinitialspace, lineterminator, quoting, escapechar, strict
    )


def unregister_dialect(name: str) -> None:
    """Forget a registered dialect; the three built-in names cannot be forgotten."""
    if name in _registry:
        del _registry[name]
    else:
        raise Error("unknown dialect")


def get_dialect(name: str) -> Dialect:
    """Return the dialect registered (or built in) under *name*."""
    return _registered(name)


def list_dialects() -> list[str]:
    """Return the names of every dialect, the built-in ones first."""
    names: list[str] = ["excel", "excel-tab", "unix"]
    for key in _registry:
        if key not in names:
            names.append(key)
    return names


def _resolve(
    base: Dialect,
    delimiter: str | None,
    quotechar: str | None,
    doublequote: bool | None,
    skipinitialspace: bool | None,
    lineterminator: str | None,
    quoting: int | None,
    escapechar: str | None,
    strict: bool | None,
) -> Dialect:
    """The dialect *base* with every keyword that is not `None` overriding it."""
    if (
        delimiter is None
        and quotechar is None
        and doublequote is None
        and skipinitialspace is None
        and lineterminator is None
        and quoting is None
        and escapechar is None
        and strict is None
    ):
        return base
    d: str = base.delimiter
    if delimiter is not None:
        d = delimiter
    q: str | None = base.quotechar
    if quotechar is not None:
        q = quotechar
    e: str | None = base.escapechar
    if escapechar is not None:
        e = escapechar
    dq: bool = base.doublequote
    if doublequote is not None:
        dq = doublequote
    sk: bool = base.skipinitialspace
    if skipinitialspace is not None:
        sk = skipinitialspace
    lt: str = base.lineterminator
    if lineterminator is not None:
        lt = lineterminator
    qm: int = base.quoting
    if quoting is not None:
        qm = quoting
    st: bool = base.strict
    if strict is not None:
        st = strict
    return Dialect(d, q, dq, sk, lt, qm, e, st)


class Reader:
    """The object `reader()` returns: iterate it (or call `next` on it) for
    one `list[str]` per record. See the module docstring."""

    dialect: Dialect
    line_num: int
    _source: Iterator[str]
    _state: int
    _fields: list[str]
    _chars: list[str]
    _delim: str
    _quote: str
    _escape: str
    _doublequote: bool
    _skipspace: bool
    _strict: bool
    _quote_none: bool

    def __init__(self, source: Iterator[str], dialect: Dialect) -> None:
        if dialect.quoting == QUOTE_NONNUMERIC or dialect.quoting == QUOTE_STRINGS or dialect.quoting == QUOTE_NOTNULL:
            raise ValueError("a csv reader yields list[str]: QUOTE_NONNUMERIC, QUOTE_STRINGS and QUOTE_NOTNULL are writer-only")
        self.dialect = dialect
        self.line_num = 0
        self._source = source
        self._state = _START_RECORD
        self._fields = []
        self._chars = []
        self._delim = dialect.delimiter
        self._quote = ""
        if dialect.quotechar is not None:
            self._quote = dialect.quotechar
        self._escape = ""
        if dialect.escapechar is not None:
            self._escape = dialect.escapechar
        self._doublequote = dialect.doublequote
        self._skipspace = dialect.skipinitialspace
        self._strict = dialect.strict
        self._quote_none = dialect.quoting == QUOTE_NONE

    def __iter__(self) -> Iterator[list[str]]:
        while True:
            row: list[str] | None = self._next_row()
            if row is None:
                return
            yield row

    def _save_field(self) -> None:
        self._fields.append("".join(self._chars))
        self._chars = []

    def _add_char(self, c: str) -> None:
        if len(self._chars) >= _field_limit:
            raise Error("field larger than field limit (" + str(_field_limit) + ")")
        self._chars.append(c)

    def _next_row(self) -> list[str] | None:
        self._fields = []
        self._chars = []
        self._state = _START_RECORD
        while True:
            line: str | None = next(self._source, None)
            if line is None:
                if len(self._chars) != 0 or self._state == _IN_QUOTED_FIELD:
                    if self._strict:
                        raise Error("unexpected end of data")
                    self._save_field()
                    return self._fields
                return None
            self.line_num += 1
            for ch in line:
                self._process(ch, False)
            self._process("", True)
            if self._state == _START_RECORD:
                return self._fields

    def _process(self, c: str, eol: bool) -> None:
        """`parse_process_char`: feed one character (`eol` is the end of a
        physical line, `c` then being empty)."""
        state: int = self._state
        newline: bool = (not eol) and (c == "\n" or c == "\r")
        if state == _START_RECORD:
            if eol:
                return
            if newline:
                self._state = _EAT_CRNL
                return
            self._state = _START_FIELD
            state = _START_FIELD
        if state == _START_FIELD:
            if newline or eol:
                self._save_field()
                self._state = _START_RECORD if eol else _EAT_CRNL
            elif c == self._quote and not self._quote_none:
                self._state = _IN_QUOTED_FIELD
            elif c == self._escape:
                self._state = _ESCAPED_CHAR
            elif c == " " and self._skipspace:
                pass
            elif c == self._delim:
                self._save_field()
            else:
                self._add_char(c)
                self._state = _IN_FIELD
        elif state == _ESCAPED_CHAR:
            if newline:
                self._add_char(c)
                self._state = _AFTER_ESCAPED_CRNL
            else:
                self._add_char("\n" if eol else c)
                self._state = _IN_FIELD
        elif state == _AFTER_ESCAPED_CRNL or state == _IN_FIELD:
            if state == _AFTER_ESCAPED_CRNL and eol:
                return
            if newline or eol:
                self._save_field()
                self._state = _START_RECORD if eol else _EAT_CRNL
            elif c == self._escape:
                self._state = _ESCAPED_CHAR
            elif c == self._delim:
                self._save_field()
                self._state = _START_FIELD
            else:
                self._add_char(c)
                self._state = _IN_FIELD
        elif state == _IN_QUOTED_FIELD:
            if eol:
                pass
            elif c == self._escape:
                self._state = _ESCAPE_IN_QUOTED_FIELD
            elif c == self._quote and not self._quote_none:
                if self._doublequote:
                    self._state = _QUOTE_IN_QUOTED_FIELD
                else:
                    self._state = _IN_FIELD
            else:
                self._add_char(c)
        elif state == _ESCAPE_IN_QUOTED_FIELD:
            self._add_char("\n" if eol else c)
            self._state = _IN_QUOTED_FIELD
        elif state == _QUOTE_IN_QUOTED_FIELD:
            if (not self._quote_none) and (not eol) and c == self._quote:
                self._add_char(c)
                self._state = _IN_QUOTED_FIELD
            elif (not eol) and c == self._delim:
                self._save_field()
                self._state = _START_FIELD
            elif newline or eol:
                self._save_field()
                self._state = _START_RECORD if eol else _EAT_CRNL
            elif not self._strict:
                self._add_char(c)
                self._state = _IN_FIELD
            else:
                raise Error("'" + self._delim + "' expected after '" + self._quote + "'")
        else:
            # _EAT_CRNL
            if newline:
                pass
            elif eol:
                self._state = _START_RECORD
            else:
                raise Error("new-line character seen in unquoted field - do you need to open the file with newline=''?")


def _dialect_of(
    dialect: str | Dialect,
    delimiter: str | None,
    quotechar: str | None,
    doublequote: bool | None,
    skipinitialspace: bool | None,
    lineterminator: str | None,
    quoting: int | None,
    escapechar: str | None,
    strict: bool | None,
) -> Dialect:
    base: Dialect
    if isinstance(dialect, str):
        base = _registered(dialect)
    else:
        base = dialect
    return _resolve(base, delimiter, quotechar, doublequote, skipinitialspace, lineterminator, quoting, escapechar, strict)


def reader(
    csvfile: Iterable[str],
    dialect: str | Dialect = "excel",
    delimiter: str | None = None,
    quotechar: str | None = None,
    doublequote: bool | None = None,
    skipinitialspace: bool | None = None,
    lineterminator: str | None = None,
    quoting: int | None = None,
    escapechar: str | None = None,
    strict: bool | None = None,
) -> Reader:
    """Return a reader over *csvfile*'s lines (see the module docstring)."""
    d: Dialect = _dialect_of(
        dialect, delimiter, quotechar, doublequote, skipinitialspace, lineterminator, quoting, escapechar, strict
    )
    return Reader(iter(csvfile), d)


class Writer:
    """The object `writer()` returns: `writerow`/`writerows` format records
    onto the stream it was built over."""

    dialect: Dialect
    _sink: TextSink[str]

    def __init__(self, sink: TextSink[str], dialect: Dialect) -> None:
        self.dialect = dialect
        self._sink = sink

    def _append(self, parts: list[str], field: str | None, quoted: bool, first: bool) -> bool:
        """`join_append`: add one field (None is the null field) to *parts*,
        returning whether anything was written for the field's text."""
        d: Dialect = self.dialect
        text: str = ""
        if field is not None:
            text = field
        needs_quote: bool = quoted
        if len(text) == 0 and d.delimiter == " " and d.skipinitialspace:
            if d.quoting == QUOTE_NONE or (field is None and (d.quoting == QUOTE_STRINGS or d.quoting == QUOTE_NOTNULL)):
                raise Error("empty field must be quoted if delimiter is a space and skipinitialspace is true")
            needs_quote = True
        quotechar: str = ""
        if d.quotechar is not None:
            quotechar = d.quotechar
        escapechar: str = ""
        if d.escapechar is not None:
            escapechar = d.escapechar
        out: list[str] = []
        for c in text:
            if (
                c == d.delimiter
                or c == escapechar
                or c == quotechar
                or c == "\n"
                or c == "\r"
                or c in d.lineterminator
            ):
                want_escape: bool = False
                if d.quoting == QUOTE_NONE:
                    want_escape = True
                else:
                    if c == quotechar:
                        if d.doublequote:
                            out.append(quotechar)
                        else:
                            want_escape = True
                    elif c == escapechar:
                        want_escape = True
                    if not want_escape:
                        needs_quote = True
                if want_escape:
                    if d.escapechar is None:
                        raise Error("need to escape, but no escapechar set")
                    out.append(escapechar)
            out.append(c)
        if not first:
            parts.append(d.delimiter)
        if needs_quote:
            parts.append(quotechar)
        parts.append("".join(out))
        if needs_quote:
            parts.append(quotechar)
        return needs_quote

    def writerow(self, row: Iterable[object | None]) -> int:
        """Write one record; returns what the stream's `write` returned."""
        d: Dialect = self.dialect
        parts: list[str] = []
        num_fields: int = 0
        null_field: bool = False
        for item in row:
            quoted: bool = False
            if d.quoting == QUOTE_NONNUMERIC:
                quoted = not _is_number(item)
            elif d.quoting == QUOTE_ALL:
                quoted = True
            elif d.quoting == QUOTE_STRINGS:
                quoted = isinstance(item, str)
            elif d.quoting == QUOTE_NOTNULL:
                quoted = item is not None
            null_field = item is None
            if item is None:
                self._append(parts, None, quoted, num_fields == 0)
            elif isinstance(item, str):
                self._append(parts, item, quoted, num_fields == 0)
            else:
                self._append(parts, str(item), quoted, num_fields == 0)
            num_fields += 1
        if num_fields > 0 and len("".join(parts)) == 0:
            if d.quoting == QUOTE_NONE or (null_field and (d.quoting == QUOTE_STRINGS or d.quoting == QUOTE_NOTNULL)):
                raise Error("single empty field record must be quoted")
            parts = []
            self._append(parts, None, True, True)
        parts.append(d.lineterminator)
        return self._sink.write("".join(parts))

    def writerows(
        self,
        rows: Iterable[list[str]]
        | Iterable[list[int]]
        | Iterable[list[float]]
        | Iterable[list[object]]
        | Iterable[list[object | None]],
    ) -> None:
        """Write every record of *rows*."""
        for row in rows:
            self.writerow(row)


def _is_number(item: object | None) -> bool:
    if item is None:
        return False
    return isinstance(item, bool) or isinstance(item, int) or isinstance(item, float)


def writer(
    csvfile: TextSink[str],
    dialect: str | Dialect = "excel",
    delimiter: str | None = None,
    quotechar: str | None = None,
    doublequote: bool | None = None,
    skipinitialspace: bool | None = None,
    lineterminator: str | None = None,
    quoting: int | None = None,
    escapechar: str | None = None,
    strict: bool | None = None,
) -> Writer:
    """Return a writer that formats records onto *csvfile* (anything with a
    ``write(str)``: every `io` text stream)."""
    d: Dialect = _dialect_of(
        dialect, delimiter, quotechar, doublequote, skipinitialspace, lineterminator, quoting, escapechar, strict
    )
    return Writer(csvfile, d)


class DictReader:
    """Read records as `dict[str, str]` keyed by the column names -- the
    *fieldnames* given, else the first record. A short record's missing
    columns take *restval*; surplus values are ignored."""

    line_num: int
    _reader: Reader
    _fieldnames: list[str] | None
    restval: str

    def __init__(
        self,
        f: Iterable[str],
        fieldnames: Sequence[str] | None = None,
        restval: str = "",
        dialect: str = "excel",
        delimiter: str | None = None,
        quotechar: str | None = None,
        doublequote: bool | None = None,
        skipinitialspace: bool | None = None,
        lineterminator: str | None = None,
        quoting: int | None = None,
        escapechar: str | None = None,
        strict: bool | None = None,
    ) -> None:
        self._reader = reader(
            f, dialect, delimiter, quotechar, doublequote, skipinitialspace, lineterminator, quoting, escapechar, strict
        )
        self.line_num = 0
        self.restval = restval
        self._fieldnames = None
        if fieldnames is not None:
            names: list[str] = []
            for n in fieldnames:
                names.append(n)
            self._fieldnames = names

    @property
    def fieldnames(self) -> list[str]:
        """The column names; reads the first record when none were given."""
        if self._fieldnames is None:
            header: list[str] = []
            for row in self._reader:
                header = row
                break
            self._fieldnames = header
            self.line_num = self._reader.line_num
        found: list[str] | None = self._fieldnames
        if found is None:
            return []
        return found

    def __iter__(self) -> Iterator[dict[str, str]]:
        names: list[str] = self.fieldnames
        for row in self._reader:
            self.line_num = self._reader.line_num
            if len(row) == 0:
                continue
            record: dict[str, str] = {}
            i: int = 0
            while i < len(names):
                if i < len(row):
                    record[names[i]] = row[i]
                else:
                    record[names[i]] = self.restval
                i += 1
            yield record


class DictWriter:
    """Write `dict` records as rows ordered by *fieldnames*. A missing key
    takes *restval*; a key not in *fieldnames* is `ValueError` when
    *extrasaction* is ``"raise"`` and ignored when it is ``"ignore"``."""

    fieldnames: list[str]
    restval: str
    extrasaction: str
    _writer: Writer

    def __init__(
        self,
        f: TextSink[str],
        fieldnames: Sequence[str],
        restval: str = "",
        extrasaction: str = "raise",
        dialect: str = "excel",
        delimiter: str | None = None,
        quotechar: str | None = None,
        doublequote: bool | None = None,
        skipinitialspace: bool | None = None,
        lineterminator: str | None = None,
        quoting: int | None = None,
        escapechar: str | None = None,
        strict: bool | None = None,
    ) -> None:
        if extrasaction != "raise" and extrasaction != "ignore":
            raise ValueError("extrasaction (" + extrasaction + ") must be 'raise' or 'ignore'")
        self.fieldnames = []
        for n in fieldnames:
            self.fieldnames.append(n)
        self.restval = restval
        self.extrasaction = extrasaction
        self._writer = writer(
            f, dialect, delimiter, quotechar, doublequote, skipinitialspace, lineterminator, quoting, escapechar, strict
        )

    def writeheader(self) -> int:
        """Write the column names as a record."""
        return self._writer.writerow(self.fieldnames)

    def writerow(self, rowdict: Mapping[str, object]) -> int:
        """Write one record, its values taken from *rowdict* in column order."""
        if self.extrasaction == "raise":
            wrong: list[str] = []
            for key in rowdict:
                if key not in self.fieldnames:
                    wrong.append(key)
            if len(wrong) != 0:
                raise ValueError("dict contains fields not in fieldnames: " + ", ".join(wrong))
        values: list[object | None] = []
        for name in self.fieldnames:
            if name in rowdict:
                values.append(rowdict[name])
            else:
                values.append(self.restval)
        return self._writer.writerow(values)

    def writerows(self, rowdicts: Iterable[dict[str, str]] | Iterable[dict[str, object]]) -> None:
        """Write every record of *rowdicts*."""
        for rowdict in rowdicts:
            self.writerow(rowdict)
