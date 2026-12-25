"""logging -- event logging, a statically-typed subset of CPython's package.

`modules.md` originally recommended a *flat, non-extensible* subset (module
-level ``debug``/``info``/... over one global level and one stream). This
implementation is deliberately broader -- it ports the real
logger/handler/formatter/filter object model -- but every piece that
CPython builds with a dynamic feature NatPy lacks (``setattr``/``getattr``,
``%``/``str.format``, ``sys.exc_info()``, ``**kwargs``, traceback objects,
value-captured closures only) is reworked into the static subset. The
deviations that follows from that are listed here in full and mirrored in
`modules.md`'s ``logging`` row.

## Implemented surface

* ``getLogger(name=None)`` -- the real dotted-name hierarchy with a
  ``Manager``, ``PlaceHolder`` nodes, parent fixup, ``propagate`` and an
  effective-level walk. ``getLogger(None)`` / ``getLogger("")`` /
  ``getLogger("root")`` return the root logger.
* Module-level ``debug``/``info``/``warning``/``error``/``critical``/
  ``exception``/``log`` -- call ``basicConfig()`` once if the root logger
  has no handlers, then delegate to the root logger.
* Level constants ``CRITICAL``/``FATAL``/``ERROR``/``WARNING``/``WARN``/
  ``INFO``/``DEBUG``/``NOTSET`` and ``getLevelName``/``addLevelName``/
  ``getLevelNamesMapping``.
* ``LogRecord``, ``Formatter``, ``Filter``, ``Handler``, ``StreamHandler``,
  ``NullHandler``, ``FileHandler``, ``BaseRotatingHandler``,
  ``RotatingFileHandler``, ``LoggerAdapter``.
* ``basicConfig`` (keyword-only args), ``disable``.

## Deliberate deviations from CPython

1. **A message formats with ``str.__mod__``**, as CPython's does: every
   conversion, flag, width and precision, and the ``%(key)s`` form when the
   only argument is a mapping. The extra arguments are collected as
   ``list[object | None]``. ``str.format`` / ``$``-style messages are not
   supported (there is no ``style=`` on the logging calls).

2. **``Formatter`` supports ``style='%'`` only**, over a *closed* set of
   ``LogRecord`` fields (``LogRecord._field`` below): ``name``,
   ``levelname``, ``levelno``, ``message``, ``msg``, ``asctime``,
   ``created``, ``msecs``, ``relativeCreated``, ``process``,
   ``processName``, ``thread``, ``threadName``, ``filename``, ``module``,
   ``funcName``, ``lineno``, ``pathname``. The format is applied with
   ``str.__mod__`` too, so widths and precisions work, an unknown field
   raises CPython's ``ValueError``, and a format without any field is
   refused by ``__init__``. ``Formatter()`` with no ``fmt`` or an empty one yields just
   ``"%(message)s"`` (CPython's ``PercentStyle.default_format``), NOT the
   richer ``BASIC_FORMAT``, which only ``basicConfig`` uses by default.
   ``{``- and ``$``-style formatting raise ``ValueError`` from
   ``__init__``. ``datefmt`` goes through ``time.strftime``; the default is
   ``"%Y-%m-%d %H:%M:%S"`` plus ``",<msecs as 3 digits>"``.

3. **No stack introspection.** NatPy has no frame objects, so
   ``filename`` / ``module`` / ``funcName`` / ``pathname`` are the fixed
   sentinel ``"<unknown>"`` and ``lineno`` is ``0``. ``process`` is a real
   ``os.getpid()``. ``thread`` is ``0`` and ``threadName`` is
   ``"MainThread"`` -- ``threading`` is not a dependency of this module.

4. **``exception(msg, exc=None)`` takes an explicit exception.** CPython's
   ``exception`` reads ``sys.exc_info()``, which does not exist here. Pass
   the caught exception explicitly: ``logging.exception("failed", exc=e)``.
   When ``exc`` is given, ``Formatter.format`` appends ``"\\n" + str(exc)``
   to the formatted line -- **no traceback** (there are no traceback
   objects). ``exc`` is typed ``Exception | None`` (NatPy has no
   ``BaseException``). ``exception`` takes no ``%``-args.

5. **``LoggerAdapter`` accepts ``extra`` but the built-in ``Formatter``
   ignores it.** The ``LogRecord`` field set is closed (deviation 2), so
   there is nowhere for arbitrary ``extra`` keys to land in the default
   format output. ``adapter.extra`` is stored and ``process(msg)`` is a
   plain override hook (returns ``msg`` unchanged by default); a subclass
   can fold ``extra`` into the message text itself.

6. **Locks are no-ops.** ``Handler.acquire`` / ``release`` /
   ``createLock`` do nothing and there is no module ``_lock`` -- the
   compiled target is single-threaded here (``threading`` is a later
   wave). Re-add real locking when ``threading.RLock`` exists.

7. **Filters must be ``Filter`` instances**, not bare callables
   (``hasattr``-based duck typing is gone). ``Filterer.filter`` /
   ``Handler.filter`` iterate ``filters`` and call ``f.filter(record)``.

8. **``getLevelName`` returns ``object``.** It is genuinely
   heterogeneous in CPython (``int``-or-``str``); callers narrow with
   ``cast(str, ...)`` / ``cast(int, ...)``. ``getLevelName(20) == "INFO"``
   and ``getLevelName("INFO") == 20`` still hold value-wise. The
   level-*setting* API (``setLevel`` / ``basicConfig(level=)`` /
   ``Handler(level=)`` / ``Logger.log`` / ``disable``) takes
   ``level: object`` and accepts either a number or a level *name*
   ``str`` directly, exactly like CPython -- ``_check_level`` normalizes
   it (``ValueError`` on an unknown name).

9. **``Handler.handleError`` reports an exception of ``emit`` to
   ``sys.stderr``** without a call stack, and there is no
   ``raiseExceptions`` switch: a subclass overrides ``handleError``.

10. **``RotatingFileHandler`` / ``BaseRotatingHandler`` live in ``logging``
   itself**, not a ``logging.handlers`` submodule (there is no submodule
   here). The hierarchy matches CPython:
   ``RotatingFileHandler(BaseRotatingHandler(FileHandler))``.

Deliberately NOT implemented: ``TimedRotatingFileHandler``,
``SocketHandler`` / ``SMTPHandler`` / ``SysLogHandler`` / other transport
handlers, ``config.fileConfig`` / ``dictConfig``, ``LogRecordFactory``
customization, ``captureWarnings``, ``makeLogRecord``, per-logger
``_cache`` memoization (the effective-level walk runs every call).

A namespace-scope module variable spelled like a reserved C++ keyword or a
curated object-like C macro is emitted with a ``_npy7`` suffix by the
general reserved-identifier mangler (``cpp_safe_identifier``,
``src/codegen/type_mapping.cpp``). None of the level names
(``ERROR`` / ``DEBUG`` / ``WARNING`` / ...) is in either set, and no
header that ``#define``\\s any of them (``<windows.h>``'s ``ERROR``,
notably) reaches this module's translation unit anyway -- ``io``/``os``
keep their platform headers in their own ``.cpp`` (``cpp_only``), and the
codegen prelude pulls only ``<cmath>``/``<string>``/... So
the constants are plain module-level ``int``\\s and
``import logging; logging.ERROR`` works (unlike ``signal``'s
import-by-name-only constants).
"""
from __future__ import annotations

import io
import os
import os.path
import sys
import time
import traceback

from natpy import __emit_cpp__
from typing import cast


# --- Level constants --------------------------------------------------

CRITICAL: int = 50
FATAL: int = 50
ERROR: int = 40
WARNING: int = 30
WARN: int = 30
INFO: int = 20
DEBUG: int = 10
NOTSET: int = 0


_levelToName: dict[int, str] = {
    50: "CRITICAL",
    40: "ERROR",
    30: "WARNING",
    20: "INFO",
    10: "DEBUG",
    0: "NOTSET",
}

_nameToLevel: dict[str, int] = {
    "CRITICAL": 50,
    "FATAL": 50,
    "ERROR": 40,
    "WARN": 30,
    "WARNING": 30,
    "INFO": 20,
    "DEBUG": 10,
    "NOTSET": 0,
}


# Process start, for `LogRecord.relativeCreated`. Read only inside
# `LogRecord.__init__` (a non-generic method), so `known-gaps.md`'s
# "module var invisible to a generic function" restriction does not bite.
_startTime: float = time.time()


def getLevelName(level: object) -> object:
    """CPython-compatible both directions: a number maps to its name, a
    name maps to its number, anything unknown becomes ``"Level <x>"``.
    Return type is ``object`` (deviation 8) -- narrow with ``cast``."""
    if isinstance(level, bool):
        return "Level " + str(level)
    if isinstance(level, int):
        return _level_text(cast(int, level))
    if isinstance(level, str):
        ls: str = cast(str, level)
        if ls in _nameToLevel:
            return _nameToLevel[ls]
        return "Level " + ls
    return "Level " + str(level)


def addLevelName(level: int, levelName: str) -> None:
    _levelToName[level] = levelName
    _nameToLevel[levelName] = level


def getLevelNamesMapping() -> dict[str, int]:
    return _nameToLevel.copy()


def _check_level(level: object) -> int:
    """CPython's ``_checkLevel``: a level given as a name maps to its
    number (``ValueError`` on an unknown name), a level given as a number
    is used as-is. The level-setting API (``setLevel`` /
    ``basicConfig(level=)`` / ``Handler(level=)`` / ``Logger.log`` /
    ``disable``) accepts either spelling and routes it through here."""
    if isinstance(level, str):
        name: str = cast(str, level)
        if name not in _nameToLevel:
            raise ValueError("Unknown level: " + repr(name))
        return _nameToLevel[name]
    return cast(int, level)


# --- LogRecord ------------------------------------------------------

class LogRecord:
    """A single logging event. The attribute set is closed (deviation 2)."""

    name: str
    msg: str
    args: list[object | None]
    levelname: str
    levelno: int
    created: float
    msecs: float
    relativeCreated: float
    process: int
    processName: str
    thread: int
    threadName: str
    filename: str
    module: str
    funcName: str
    lineno: int
    pathname: str
    exc: Exception | None
    message: str
    asctime: str

    def __init__(self, name: str, level: int, msg: str, args: list[object | None],
                 exc: Exception | None = None) -> None:
        # Every ``self.<field> = ...`` must form one unbroken leading run --
        # NatPy hoists exactly that prefix into the C++ member-initializer
        # list, and a non-default-constructible field (every ``str`` field
        # here) left in the body would fail to compile. So the timestamp is
        # read straight into ``self.created`` and the derived values read it
        # back, rather than going through a local.
        self.name = name
        self.msg = msg
        self.args = args
        self.levelno = level
        self.levelname = _level_text(level)
        self.created = time.time()
        self.msecs = (self.created - float(int(self.created))) * 1000.0
        self.relativeCreated = (self.created - _startTime) * 1000.0
        self.process = os.getpid()
        self.processName = "MainProcess"
        self.thread = 0
        self.threadName = "MainThread"
        self.filename = "<unknown>"
        self.module = "<unknown>"
        self.funcName = "<unknown>"
        self.lineno = 0
        self.pathname = "<unknown>"
        self.exc = exc
        self.message = ""
        self.asctime = ""

    def getMessage(self) -> str:
        if len(self.args) == 0:
            return self.msg
        if len(self.args) == 1 and "%(" in self.msg and not isinstance(self.args[0], tuple):
            return self.msg % self.args[0]
        return self.msg % tuple(self.args)

    def _field(self, key: str) -> object:
        """The value `%(key)s` names in a `Formatter`'s format."""
        if key == "name":
            return self.name
        if key == "levelname":
            return self.levelname
        if key == "levelno":
            return self.levelno
        if key == "message":
            return self.message
        if key == "msg":
            return self.msg
        if key == "asctime":
            return self.asctime
        if key == "created":
            return self.created
        if key == "msecs":
            return self.msecs
        if key == "relativeCreated":
            return self.relativeCreated
        if key == "process":
            return self.process
        if key == "processName":
            return self.processName
        if key == "thread":
            return self.thread
        if key == "threadName":
            return self.threadName
        if key == "filename":
            return self.filename
        if key == "module":
            return self.module
        if key == "funcName":
            return self.funcName
        if key == "lineno":
            return self.lineno
        if key == "pathname":
            return self.pathname
        raise ValueError("Formatting field not found in record: " + repr(key))

    # `fmt % record` looks each `%(key)` up here, so a format reads only the fields it names (strings.md §8).
    __emit_cpp__("""
    public: bool natpy_dynamic_percent_mapping(const std::string& key, NatPy::rt::NatpyPercentArg& out) override {
        out = NatPy::rt::natpy_percent_arg(this->_field(NatPy::rt::natpy_make_ref<NatPy::builtins::str>(key)));
        return true;
    }
    """)


def _level_text(level: int) -> str:
    if level in _levelToName:
        return _levelToName[level]
    return "Level " + str(level)


# --- Filter -------------------------------------------------------

class Filter:
    """Name-prefix filter. ``Filter("a.b")`` passes records logged by
    ``a.b`` and its dotted descendants; ``Filter("")`` passes everything."""

    name: str
    nlen: int

    def __init__(self, name: str = "") -> None:
        self.name = name
        self.nlen = len(name)

    def filter(self, record: LogRecord) -> bool:
        if self.nlen == 0:
            return True
        if self.name == record.name:
            return True
        return record.name.startswith(self.name) and record.name[self.nlen] == "."


class _Filterer:
    """Shared ``filters`` list for ``Logger`` and ``Handler`` (CPython's
    ``Filterer``)."""

    filters: list[Filter]

    def __init__(self) -> None:
        self.filters = []

    def addFilter(self, filt: Filter) -> None:
        if filt not in self.filters:
            self.filters.append(filt)

    def removeFilter(self, filt: Filter) -> None:
        if filt in self.filters:
            self.filters.remove(filt)

    def filter(self, record: LogRecord) -> bool:
        for f in self.filters:
            if not f.filter(record):
                return False
        return True


# --- Formatter ---------------------------------------------------

# `Formatter()` with no `fmt` -> just the message, matching CPython's
# `PercentStyle.default_format`. `basicConfig`'s own default is the
# richer `BASIC_FORMAT` below (also CPython's `logging.BASIC_FORMAT`).
_DEFAULT_FORMAT: str = "%(message)s"
BASIC_FORMAT: str = "%(levelname)s:%(name)s:%(message)s"
_DEFAULT_TIME_FORMAT: str = "%Y-%m-%d %H:%M:%S"


class Formatter:
    """``style='%'`` only, over a closed field set (deviation 2)."""

    _fmt: str
    datefmt: str | None
    _style: str

    def __init__(self, fmt: str | None = None, datefmt: str | None = None,
                 style: str = "%") -> None:
        # Field assignments lead (NatPy member-init hoist -- see
        # `LogRecord.__init__`); a ternary over a nullable is not narrowed,
        # so `fmt` is applied in a following `if`. The style guard trails,
        # still before any instance is handed back.
        self._fmt = _DEFAULT_FORMAT
        self.datefmt = datefmt
        self._style = style
        if fmt:
            self._fmt = fmt
        if style != "%":
            raise ValueError("Style must be '%' (only '%' is supported)")
        if "%(" not in self._fmt:
            raise ValueError("Invalid format '%s' for '%%' style" % self._fmt)

    def usesTime(self) -> bool:
        return self._fmt.find("%(asctime)") >= 0

    def formatTime(self, record: LogRecord, datefmt: str | None = None) -> str:
        lt: time.struct_time = time.localtime(record.created)
        if datefmt is not None:
            if len(datefmt) > 0:
                return time.strftime(datefmt, lt)
        base: str = time.strftime(_DEFAULT_TIME_FORMAT, lt)
        return "%s,%03d" % (base, record.msecs)

    def formatMessage(self, record: LogRecord) -> str:
        return self._fmt % record

    def formatException(self, exc: Exception) -> str:
        """The exception's text: NatPy has no traceback objects (deviation 4)."""
        return str(exc)

    def format(self, record: LogRecord) -> str:
        record.message = record.getMessage()
        if self.usesTime():
            record.asctime = self.formatTime(record, self.datefmt)
        s: str = self.formatMessage(record)
        ex: Exception | None = record.exc
        if ex is not None:
            if not s.endswith("\n"):
                s = s + "\n"
            s = s + self.formatException(ex)
        return s


# --- Handlers --------------------------------------------------

class Handler(_Filterer):
    """Base handler: level, optional formatter, filters, and the
    ``handle`` -> ``filter`` -> ``emit`` pipeline. ``emit`` is abstract in
    spirit -- the base raises."""

    level: int
    formatter: Formatter | None
    name: str | None

    def __init__(self, level: object = 0) -> None:
        super().__init__()
        self.level = _check_level(level)
        self.formatter = None
        self.name = None

    def setLevel(self, level: object) -> None:
        self.level = _check_level(level)

    def setFormatter(self, fmt: Formatter | None) -> None:
        self.formatter = fmt

    def format(self, record: LogRecord) -> str:
        fmt: Formatter
        if self.formatter is not None:
            fmt = self.formatter
        else:
            fmt = _defaultFormatter
        return fmt.format(record)

    def emit(self, record: LogRecord) -> None:
        raise NotImplementedError("emit() must be implemented by a Handler subclass")

    def handle(self, record: LogRecord) -> bool:
        rv: bool = self.filter(record)
        if rv:
            self.acquire()
            self.emit(record)
            self.release()
        return rv

    def handleError(self, record: LogRecord) -> None:
        """Reports the exception an ``emit`` handles to ``sys.stderr``, so that a wrong log call does not stop the
        program. Override it to do something else."""
        try:
            sys.stderr.write("--- Logging error ---\n" + traceback.format_exc()
                             + f"Message: {record.msg!r}\nArguments: {tuple(record.args)!r}\n")
        except OSError:
            pass

    def acquire(self) -> None:
        pass

    def release(self) -> None:
        pass

    def createLock(self) -> None:
        pass

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


class StreamHandler(Handler):
    """Writes ``format(record) + terminator`` to a text stream, defaulting
    to ``sys.stderr``. ``stream`` is typed as the abstract
    ``io.TextIOBase`` so a handler can target ``sys.stderr`` /
    ``sys.stdout`` (real ``io.TextIOWrapper``\\s) or an ``io.StringIO``
    (in-memory capture) interchangeably -- NatPy has no ``Protocol``, so
    the shared abstract base is the structural type.

    ``stream`` is left ``None`` (not eagerly bound to ``sys.stderr``) when
    no stream is passed: the module-level ``lastResort`` handler is
    constructed during ``logging``'s static initialization, and reading
    ``sys.stderr`` there is a static-init-order hazard. ``_resolve_stream``
    substitutes ``sys.stderr`` lazily at write time instead, matching
    CPython's ``lastResort`` (whose ``stream`` is a live property)."""

    stream: io.TextIOBase | None
    terminator: str

    def __init__(self, stream: io.TextIOBase | None = None) -> None:
        super().__init__(0)
        self.stream = stream
        self.terminator = "\n"

    def _resolve_stream(self) -> io.TextIOBase:
        s: io.TextIOBase | None = self.stream
        if s is not None:
            return s
        return sys.stderr

    def flush(self) -> None:
        self._resolve_stream().flush()

    def emit(self, record: LogRecord) -> None:
        try:
            self._resolve_stream().write(self.format(record) + self.terminator)
            self.flush()
        except Exception:
            self.handleError(record)

    def setStream(self, stream: io.TextIOBase) -> None:
        self.flush()
        self.stream = stream


class NullHandler(Handler):
    """Swallows every record (CPython's ``logging.NullHandler``)."""

    def emit(self, record: LogRecord) -> None:
        pass

    def handle(self, record: LogRecord) -> bool:
        return True


class FileHandler(StreamHandler):
    """Appends to a file. ``delay=True`` defers the open to the first
    ``emit``."""

    baseFilename: str
    mode: str
    encoding: str | None
    delay: bool
    _fh_stream: io.TextIOWrapper | None

    def __init__(self, filename: str, mode: str = "a", encoding: str | None = None,
                 delay: bool = False) -> None:
        # `super()` here is `StreamHandler.__init__`, which chains to
        # `Handler.__init__` and sets `stream`/`terminator`/`level`/... --
        # keeping it as the single leading statement lets the member-init
        # hoist see a clean base-ctor call followed by this class's own
        # straight-line field assignments.
        super().__init__(None)
        self.baseFilename = filename
        self.mode = mode
        self.encoding = encoding
        self.delay = delay
        self._fh_stream = None
        if not delay:
            self._fh_stream = self._open()

    def _open(self) -> io.TextIOWrapper:
        return io.open(self.baseFilename, self.mode, encoding=self.encoding)

    def _ensure_open(self) -> io.TextIOWrapper:
        existing: io.TextIOWrapper | None = self._fh_stream
        if existing is not None:
            return existing
        opened: io.TextIOWrapper = self._open()
        self._fh_stream = opened
        return opened

    def flush(self) -> None:
        s: io.TextIOWrapper | None = self._fh_stream
        if s is not None:
            s.flush()

    def close(self) -> None:
        s: io.TextIOWrapper | None = self._fh_stream
        if s is not None:
            s.flush()
            s.close()
            self._fh_stream = None

    def _emit_to_file(self, record: LogRecord) -> None:
        stream: io.TextIOWrapper = self._ensure_open()
        msg: str = self.format(record)
        stream.write(msg + self.terminator)
        stream.flush()

    def emit(self, record: LogRecord) -> None:
        try:
            self._emit_to_file(record)
        except Exception:
            self.handleError(record)


class BaseRotatingHandler(FileHandler):
    """Base for rotating handlers: ``emit`` checks ``shouldRollover`` and
    calls ``doRollover`` before writing. The base hooks are inert -- a
    subclass (``RotatingFileHandler``) supplies the real rollover policy."""

    def shouldRollover(self, record: LogRecord) -> bool:
        return False

    def doRollover(self) -> None:
        pass

    def rotation_filename(self, default_name: str) -> str:
        return default_name

    def emit(self, record: LogRecord) -> None:
        try:
            if self.shouldRollover(record):
                self.doRollover()
            self._emit_to_file(record)
        except Exception:
            self.handleError(record)


class RotatingFileHandler(BaseRotatingHandler):
    """Size-based rollover: when the file would exceed ``maxBytes``, rename
    ``foo.log`` -> ``foo.log.1`` -> ... up to ``backupCount`` and reopen.
    Overrides only ``shouldRollover`` / ``doRollover``; the rollover-aware
    ``emit`` loop is inherited from ``BaseRotatingHandler``."""

    maxBytes: int
    backupCount: int

    def __init__(self, filename: str, mode: str = "a", maxBytes: int = 0,
                 backupCount: int = 0, encoding: str | None = None,
                 delay: bool = False) -> None:
        # CPython forces append mode once rollover is in play (a rollover
        # renames the active file out from under the stream). The mode is
        # resolved inline so `super().__init__` stays the leading statement.
        super().__init__(filename, "a" if maxBytes > 0 else mode, encoding, delay)
        self.maxBytes = maxBytes
        self.backupCount = backupCount

    def shouldRollover(self, record: LogRecord) -> bool:
        if self.maxBytes <= 0:
            return False
        # The size of the open file: another process may have renamed or removed the name.
        size: int = self._ensure_open().seek(0, 2)
        # An empty file is never rolled over, however long the record is.
        return size > 0 and size + len(self.format(record)) + len(self.terminator) >= self.maxBytes

    def doRollover(self) -> None:
        open_stream: io.TextIOWrapper | None = self._fh_stream
        if open_stream is not None:
            open_stream.flush()
            open_stream.close()
            self._fh_stream = None
        if self.backupCount > 0:
            for i in range(self.backupCount - 1, 0, -1):
                sfn: str = self.rotation_filename("%s.%d" % (self.baseFilename, i))
                dfn: str = self.rotation_filename("%s.%d" % (self.baseFilename, i + 1))
                if os.path.exists(sfn):
                    os.replace(sfn, dfn)
            if os.path.exists(self.baseFilename):
                os.replace(self.baseFilename, self.rotation_filename(self.baseFilename + ".1"))
        self._fh_stream = self._open()


# --- Logger / Manager -------------------------------------------

class Logger(_Filterer):
    """A node in the dotted-name hierarchy."""

    name: str
    level: int
    parent: Logger | None
    propagate: bool
    handlers: list[Handler]
    disabled: bool

    def __init__(self, name: str, level: object = 0) -> None:
        super().__init__()
        self.name = name
        self.level = _check_level(level)
        self.parent = None
        self.propagate = True
        self.handlers = []
        self.disabled = False

    def setLevel(self, level: object) -> None:
        self.level = _check_level(level)

    def getEffectiveLevel(self) -> int:
        logger: Logger | None = self
        while logger is not None:
            if logger.level != 0:
                return logger.level
            logger = logger.parent
        return 0

    def isEnabledFor(self, level: int) -> bool:
        if self.disabled:
            return False
        if _manager.disable >= level:
            return False
        return level >= self.getEffectiveLevel()

    def getChild(self, suffix: str) -> Logger:
        # CPython compares ``self is self.manager.root``; the root logger is
        # the unique one named ``"root"``, and ``is`` between two object
        # references does not lower cleanly here, so match on the name.
        if self.name == "root":
            return getLogger(suffix)
        return getLogger(self.name + "." + suffix)

    def addHandler(self, hdlr: Handler) -> None:
        if hdlr not in self.handlers:
            self.handlers.append(hdlr)

    def removeHandler(self, hdlr: Handler) -> None:
        if hdlr in self.handlers:
            self.handlers.remove(hdlr)

    def hasHandlers(self) -> bool:
        c: Logger | None = self
        while c is not None:
            if len(c.handlers) > 0:
                return True
            if not c.propagate:
                return False
            c = c.parent
        return False

    def _dispatch(self, level: int, msg: str, args: list[object | None],
                  exc: Exception | None) -> None:
        if self.isEnabledFor(level):
            self._log(level, msg, args, exc)

    def _log(self, level: int, msg: str, args: list[object | None],
             exc: Exception | None) -> None:
        record: LogRecord = LogRecord(self.name, level, msg, args, exc)
        self.handle(record)

    def handle(self, record: LogRecord) -> None:
        if not self.disabled and self.filter(record):
            self.callHandlers(record)

    def callHandlers(self, record: LogRecord) -> None:
        c: Logger | None = self
        found: int = 0
        while c is not None:
            for hdlr in c.handlers:
                found += 1
                if record.levelno >= hdlr.level:
                    hdlr.handle(record)
            if not c.propagate:
                c = None
            else:
                c = c.parent
        if found == 0:
            if record.levelno >= lastResort.level:
                lastResort.handle(record)

    def debug(self, msg: str, *args: object | None) -> None:
        self._dispatch(DEBUG, msg, args, None)

    def info(self, msg: str, *args: object | None) -> None:
        self._dispatch(INFO, msg, args, None)

    def warning(self, msg: str, *args: object | None) -> None:
        self._dispatch(WARNING, msg, args, None)

    def error(self, msg: str, *args: object | None) -> None:
        self._dispatch(ERROR, msg, args, None)

    def critical(self, msg: str, *args: object | None) -> None:
        self._dispatch(CRITICAL, msg, args, None)

    def fatal(self, msg: str, *args: object | None) -> None:
        self._dispatch(CRITICAL, msg, args, None)

    def exception(self, msg: str, exc: Exception | None = None) -> None:
        self._dispatch(ERROR, msg, [], exc)

    def log(self, level: object, msg: str, *args: object | None) -> None:
        self._dispatch(_check_level(level), msg, args, None)


class RootLogger(Logger):
    def __init__(self, level: int) -> None:
        super().__init__("root", level)


class PlaceHolder:
    """A non-leaf node with no real ``Logger`` yet -- holds the child
    loggers that need re-parenting once a real logger appears at its name
    (CPython's ``PlaceHolder``; ``loggerMap`` here is a plain list, keyed
    by object identity)."""

    children: list[Logger]

    def __init__(self, alogger: Logger) -> None:
        self.children = [alogger]

    def append(self, alogger: Logger) -> None:
        self.children.append(alogger)


class Manager:
    """Owns the logger hierarchy. Ported from CPython's ``Manager`` --
    ``getLogger`` / ``_fixupParents`` / ``_fixupChildren``. CPython keeps
    real loggers and ``PlaceHolder``\\s in one ``loggerDict``; NatPy has no
    ``Logger | PlaceHolder`` value union, so they live in two dicts."""

    root: RootLogger
    disable: int
    loggerDict: dict[str, Logger]
    placeholders: dict[str, PlaceHolder]

    def __init__(self, root: RootLogger) -> None:
        self.root = root
        self.disable = 0
        self.loggerDict = {}
        self.placeholders = {}

    def getLogger(self, name: str) -> Logger:
        if name in self.loggerDict:
            return self.loggerDict[name]
        rv: Logger = Logger(name)
        self.loggerDict[name] = rv
        if name in self.placeholders:
            self._fixupChildren(self.placeholders[name], rv)
            del self.placeholders[name]
        self._fixupParents(rv)
        return rv

    def _fixupParents(self, alogger: Logger) -> None:
        name: str = alogger.name
        i: int = name.rfind(".")
        rv: Logger | None = None
        while i > 0 and rv is None:
            substr: str = name[0:i]
            if substr in self.loggerDict:
                rv = self.loggerDict[substr]
            elif substr in self.placeholders:
                self.placeholders[substr].append(alogger)
            else:
                self.placeholders[substr] = PlaceHolder(alogger)
            i = name.rfind(".", 0, i - 1)
        if rv is None:
            alogger.parent = self.root
        else:
            alogger.parent = rv

    def _fixupChildren(self, ph: PlaceHolder, alogger: Logger) -> None:
        name: str = alogger.name
        namelen: int = len(name)
        for c in ph.children:
            parent: Logger = cast(Logger, c.parent)
            if parent.name[0:namelen] != name:
                alogger.parent = parent
                c.parent = alogger


# --- LoggerAdapter --------------------------------------------

class LoggerAdapter:
    """Wraps a ``Logger`` and threads its calls through ``process`` (an
    override hook). ``extra`` is stored but ignored by the built-in
    ``Formatter`` (deviation 5)."""

    logger: Logger
    extra: dict[str, object] | None

    def __init__(self, logger: Logger, extra: dict[str, object] | None = None) -> None:
        self.logger = logger
        self.extra = extra

    def process(self, msg: str) -> str:
        return msg

    def debug(self, msg: str, *args: object | None) -> None:
        self.logger._dispatch(DEBUG, self.process(msg), args, None)

    def info(self, msg: str, *args: object | None) -> None:
        self.logger._dispatch(INFO, self.process(msg), args, None)

    def warning(self, msg: str, *args: object | None) -> None:
        self.logger._dispatch(WARNING, self.process(msg), args, None)

    def error(self, msg: str, *args: object | None) -> None:
        self.logger._dispatch(ERROR, self.process(msg), args, None)

    def critical(self, msg: str, *args: object | None) -> None:
        self.logger._dispatch(CRITICAL, self.process(msg), args, None)

    def exception(self, msg: str, exc: Exception | None = None) -> None:
        self.logger._dispatch(ERROR, self.process(msg), [], exc)

    def log(self, level: object, msg: str, *args: object | None) -> None:
        self.logger._dispatch(_check_level(level), self.process(msg), args, None)

    def isEnabledFor(self, level: int) -> bool:
        return self.logger.isEnabledFor(level)

    def setLevel(self, level: object) -> None:
        self.logger.setLevel(level)

    def getEffectiveLevel(self) -> int:
        return self.logger.getEffectiveLevel()

# --- Module state -------------------------------------------

class _StderrHandler(StreamHandler):
    """The ``lastResort`` handler: a ``WARNING``-level ``StreamHandler`` on
    ``sys.stderr``, used by ``callHandlers`` when a record reaches a logger
    tree with no handlers at all (CPython's ``logging.lastResort``)."""

    def __init__(self) -> None:
        # No stream argument -- `StreamHandler` keeps `stream` None and
        # resolves `sys.stderr` lazily at write time (constructed here
        # during `logging`'s static init, a `sys.stderr` read now would be
        # an init-order hazard).
        super().__init__(None)
        self.level = WARNING


_root: RootLogger = RootLogger(WARNING)
_manager: Manager = Manager(_root)
_defaultFormatter: Formatter = Formatter(None, None, "%")
lastResort: _StderrHandler = _StderrHandler()
root: RootLogger = _root


# --- Public functions --------------------------------------

def getLogger(name: str | None = None) -> Logger:
    if name is None:
        return _root
    if name == "" or name == "root":
        return _root
    return _manager.getLogger(name)


def basicConfig(*, level: object | None = None, format: str | None = None,
                datefmt: str | None = None, style: str = "%",
                stream: io.TextIOBase | None = None, filename: str | None = None,
                filemode: str = "a", handlers: list[Handler] | None = None,
                force: bool = False) -> None:
    """Configure the root logger with one handler and a ``Formatter``.
    Idempotent unless ``force=True``. Keyword-only, matching CPython."""
    if force:
        for old in _root.handlers:
            old.close()
        _root.handlers = []
    if len(_root.handlers) > 0:
        return
    chosen: list[Handler] = []
    if handlers is not None:
        chosen = handlers
    elif filename is not None:
        chosen.append(FileHandler(filename, filemode))
    else:
        chosen.append(StreamHandler(stream))
    the_formatter: Formatter = Formatter(BASIC_FORMAT if format is None else format, datefmt, style)
    for h in chosen:
        if h.formatter is None:
            h.setFormatter(the_formatter)
        _root.addHandler(h)
    if level is not None:
        _root.setLevel(level)


def disable(level: object = 50) -> None:
    _manager.disable = _check_level(level)


def _ensure_root_configured() -> None:
    if len(_root.handlers) == 0:
        basicConfig()


def debug(msg: str, *args: object | None) -> None:
    _ensure_root_configured()
    _root._dispatch(DEBUG, msg, args, None)


def info(msg: str, *args: object | None) -> None:
    _ensure_root_configured()
    _root._dispatch(INFO, msg, args, None)


def warning(msg: str, *args: object | None) -> None:
    _ensure_root_configured()
    _root._dispatch(WARNING, msg, args, None)


def error(msg: str, *args: object | None) -> None:
    _ensure_root_configured()
    _root._dispatch(ERROR, msg, args, None)


def critical(msg: str, *args: object | None) -> None:
    _ensure_root_configured()
    _root._dispatch(CRITICAL, msg, args, None)


def fatal(msg: str, *args: object | None) -> None:
    _ensure_root_configured()
    _root._dispatch(CRITICAL, msg, args, None)


def exception(msg: str, exc: Exception | None = None) -> None:
    _ensure_root_configured()
    _root._dispatch(ERROR, msg, [], exc)


def log(level: object, msg: str, *args: object | None) -> None:
    _ensure_root_configured()
    _root._dispatch(_check_level(level), msg, args, None)
