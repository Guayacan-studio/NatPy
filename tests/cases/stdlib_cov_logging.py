# natpy-test: kind=case expect=run
# summary: logging -- message and Formatter `%` conversions, every record field, levels by number and by name, the
#   logger tree built child first, filters, handlers added twice and removed, FileHandler's modes and delay, adapters,
#   basicConfig's targets and lastResort
# exercises: runtime/python/natpy_stdlib/logging.py

from __future__ import annotations
import io
import logging
import os
from typing import Callable
from test_registry import ITestRegistry


def _read(path: str) -> str:
    with io.open(path, encoding="utf-8") as f:
        return f.read()


def _error(run: Callable[[], None]) -> str:
    try:
        run()
    except ValueError as e:
        return "ValueError: " + str(e)
    except TypeError as e:
        return "TypeError: " + str(e)
    except NotImplementedError:
        return "NotImplementedError"
    return "nothing"


class _Capture:
    """A logger of its own that writes to a buffer."""

    logger: logging.Logger
    handler: logging.StreamHandler
    buf: io.StringIO

    def __init__(self, name: str, fmt: str | None = None) -> None:
        self.buf = io.StringIO()
        self.handler = logging.StreamHandler(self.buf)
        self.handler.setFormatter(logging.Formatter(fmt))
        self.logger = logging.getLogger(name)
        self.logger.setLevel(logging.DEBUG)
        self.logger.propagate = False
        self.logger.addHandler(self.handler)

    def take(self) -> str:
        text: str = self.buf.getvalue()
        self.buf.seek(0)
        self.buf.truncate(0)
        return text


def test_message_conversions() -> None:
    cap: _Capture = _Capture("cov.message")
    log: logging.Logger = cap.logger
    log.info("%5d|%-5s|%05.1f|%x|%r|%%|%c", 42, "ab", 2.25, 255, "q", "z")
    assert cap.take() == "   42|ab   |002.2|ff|'q'|%|z\n"
    log.info("%d %i %f", 3.9, -7, 1.5)
    assert cap.take() == "3 -7 1.500000\n"
    fields: dict[str, object] = {"who": "ann", "n": 3}
    log.info("%(who)s has %(n)03d", fields)
    assert cap.take() == "ann has 003\n"
    log.info("100% literal without arguments")
    assert cap.take() == "100% literal without arguments\n"


class _Records(logging.Handler):
    """Keeps the records it is given."""

    records: list[logging.LogRecord]

    def __init__(self, level: object = 0) -> None:
        super().__init__(level)
        self.records = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def test_message_errors() -> None:
    log: logging.Logger = logging.getLogger("cov.errors")
    log.propagate = False
    keep: _Records = _Records()
    log.addHandler(keep)
    log.error("%s %s", 1)
    log.error("%d", None)
    log.error("%x", "a")
    log.error("%(a)s", 5)
    log.error("none", 1)
    log.error("%(a)s", None)
    assert [_message_error(r) for r in keep.records] == [
        "TypeError: not enough arguments for format string",
        "TypeError: %d format: a real number is required, not NoneType",
        "TypeError: %x format: an integer is required, not str",
        "TypeError: format requires a mapping",
        "TypeError: not all arguments converted during string formatting",
        "TypeError: format requires a mapping",
    ]


def _discard(text: str) -> None:
    pass


def _message_error(record: logging.LogRecord) -> str:
    return _error(lambda: _discard(record.getMessage()))


def test_formatter_fields() -> None:
    log: logging.Logger = logging.getLogger("cov.fields")
    log.propagate = False
    keep: _Records = _Records()
    log.addHandler(keep)
    log.log(35, "m=%s", 1)
    record: logging.LogRecord = keep.records[0]

    def text(fmt: str) -> str:
        return logging.Formatter(fmt).format(record)

    assert text("%(name)s|%(levelname)-10s|%(levelno)05d") == "cov.fields|Level 35  |00035"
    assert text("%(message)s|%(msg)s|100%%") == "m=1|m=%s|100%"
    assert text("%(created)f") == "%f" % record.created
    assert text("%(msecs)03d") == "%03d" % record.msecs
    assert text("%(relativeCreated)d") == "%d" % record.relativeCreated
    assert text("%(process)d") == str(os.getpid())
    assert text("%(processName)s/%(threadName)s") == "MainProcess/MainThread"
    # What these hold needs stack frames, or a thread's identifier.
    for fmt in ("%(thread)d", "%(filename)s", "%(module)s", "%(funcName)s", "%(lineno)d", "%(pathname)s"):
        assert text(fmt) != ""
    assert _error(lambda: _discard(text("%(nothing)s"))) == \
        "ValueError: Formatting field not found in record: 'nothing'"
    assert _error(lambda: _discard(logging.Formatter("no field").format(record))) == \
        "ValueError: Invalid format 'no field' for '%' style"
    assert _error(lambda: _discard(logging.Formatter("x", style="?").format(record))).startswith("ValueError: Style must be")


def test_formatter_time() -> None:
    log: logging.Logger = logging.getLogger("cov.time")
    log.propagate = False
    keep: _Records = _Records()
    log.addHandler(keep)
    log.error("x")
    record: logging.LogRecord = keep.records[0]
    default: str = logging.Formatter("%(asctime)s %(message)s").format(record)
    assert len(default) == len("2024-01-02 03:04:05,678 x") and default[19] == ","
    assert default[20:23] == "%03d" % record.msecs
    assert logging.Formatter("%(asctime)s", "%Y").format(record) == default[0:4]
    assert logging.Formatter("%(asctime)s", "").format(record) == default[0:23]


def test_levels() -> None:
    assert logging.getLevelName(True) == "Level True" or logging.getLevelName(True) == "Level 1"
    assert logging.getLevelName(33) == "Level 33"
    assert logging.getLevelName("no such level") == "Level no such level"
    assert logging.getLevelName(2.5) == "Level 2.5"
    names: dict[str, int] = logging.getLevelNamesMapping()
    assert names["WARN"] == names["WARNING"] == logging.WARNING
    names["WARN"] = 1
    assert logging.getLevelNamesMapping()["WARN"] == 30

    log: logging.Logger = logging.getLogger("cov.levels")
    log.setLevel("INFO")
    assert log.level == logging.INFO
    assert _error(lambda: log.setLevel("LOUD")) == "ValueError: Unknown level: 'LOUD'"
    handler: logging.Handler = logging.Handler("ERROR")
    assert handler.level == logging.ERROR
    handler.setLevel(logging.DEBUG)
    assert handler.level == logging.DEBUG

    logging.disable("INFO")
    assert not log.isEnabledFor(logging.INFO) and log.isEnabledFor(logging.WARNING)
    logging.disable(logging.NOTSET)
    assert log.isEnabledFor(logging.INFO)
    log.disabled = True
    assert not log.isEnabledFor(logging.CRITICAL)
    log.disabled = False


def test_tree_built_child_first() -> None:
    leaf: logging.Logger = logging.getLogger("covtree.a.b.c")
    other: logging.Logger = logging.getLogger("covtree.a.x")
    assert leaf.parent is logging.getLogger()
    middle: logging.Logger = logging.getLogger("covtree.a.b")
    assert leaf.parent is middle and other.parent is logging.getLogger()
    top: logging.Logger = logging.getLogger("covtree.a")
    assert middle.parent is top and other.parent is top and leaf.parent is middle
    assert top.getChild("b.c") is leaf
    assert logging.getLogger().getChild("covtree.a") is top

    top.setLevel(logging.ERROR)
    assert leaf.getEffectiveLevel() == logging.ERROR
    keep: _Records = _Records()
    top.addHandler(keep)
    assert leaf.hasHandlers() and middle.hasHandlers()
    middle.propagate = False
    assert not leaf.hasHandlers()
    middle.propagate = True
    top.removeHandler(keep)
    top.propagate = False
    assert not top.hasHandlers()
    assert logging.getLogger("root") is logging.getLogger()


def test_no_level_anywhere() -> None:
    root: logging.Logger = logging.getLogger()
    before: int = root.level
    root.setLevel(logging.NOTSET)
    assert logging.getLogger("cov.nolevel").getEffectiveLevel() == logging.NOTSET
    root.setLevel(before)


def test_filters_and_handlers() -> None:
    cap: _Capture = _Capture("covf.a")
    log: logging.Logger = cap.logger
    exact: logging.Filter = logging.Filter("covf.a")
    parent: logging.Filter = logging.Filter("covf")
    sibling: logging.Filter = logging.Filter("cov")
    everything: logging.Filter = logging.Filter()
    for f in (exact, parent, everything, exact):
        log.addFilter(f)
    assert len(log.filters) == 3
    log.info("passes")
    assert cap.take() == "passes\n"
    log.addFilter(sibling)
    log.info("the name continues without a dot")
    assert cap.take() == ""
    log.removeFilter(sibling)
    log.removeFilter(sibling)
    assert len(log.filters) == 3

    cap.handler.addFilter(logging.Filter("elsewhere"))
    log.info("refused by the handler")
    assert cap.take() == ""

    log.addHandler(cap.handler)
    assert len(log.handlers) == 1
    keep: _Records = _Records(logging.ERROR)
    log.addHandler(keep)
    log.warning("below the handler's level")
    log.fatal("above")
    assert len(keep.records) == 1 and keep.records[0].levelname == "CRITICAL"
    log.disabled = True
    log.handle(keep.records[0])
    log.disabled = False
    assert len(keep.records) == 1
    log.removeHandler(cap.handler)
    log.removeHandler(cap.handler)
    assert len(log.handlers) == 1

    base: logging.Handler = logging.Handler()
    base.flush()
    base.close()
    assert _error(lambda: base.emit(keep.records[0])) == "NotImplementedError"
    assert base.format(keep.records[0]) == "above"


def test_streams() -> None:
    cap: _Capture = _Capture("cov.streams")
    second: io.StringIO = io.StringIO()
    cap.handler.setStream(second)
    cap.logger.critical("moved")
    assert cap.take() == "" and second.getvalue() == "moved\n"
    to_stderr: logging.StreamHandler = logging.StreamHandler()
    to_stderr.flush()
    null: logging.NullHandler = logging.NullHandler()
    keep: _Records = _Records()
    cap.logger.addHandler(keep)
    cap.logger.error("x")
    null.emit(keep.records[0])
    null.createLock()


def test_file_handler() -> None:
    path: str = "stdlib_cov_logging_" + str(os.getpid()) + ".tmp"
    log: logging.Logger = logging.getLogger("cov.file")
    log.propagate = False
    late: logging.FileHandler = logging.FileHandler(path, encoding="utf-8", delay=True)
    late.flush()
    late.close()
    late = logging.FileHandler(path, encoding="utf-8", delay=True)
    assert not os.path.exists(path)
    log.addHandler(late)
    log.error("first \u00e9")
    log.error("second")
    log.removeHandler(late)
    late.close()
    assert _read(path) == "first \u00e9\nsecond\n"
    over: logging.FileHandler = logging.FileHandler(path, "w", "utf-8")
    log.addHandler(over)
    log.error("alone")
    over.flush()
    log.removeHandler(over)
    over.close()
    assert _read(path) == "alone\n"
    os.remove(path)


class _Tagged(logging.LoggerAdapter):
    def __init__(self, logger: logging.Logger) -> None:
        super().__init__(logger, {})


def test_adapter() -> None:
    cap: _Capture = _Capture("cov.adapter", "%(levelname)s %(message)s")
    adapter: logging.LoggerAdapter = _Tagged(cap.logger)
    adapter.debug("d%d", 1)
    adapter.info("i")
    adapter.warning("w")
    adapter.error("e")
    adapter.critical("c")
    adapter.log(logging.INFO, "l%s", 2)
    assert cap.take() == "DEBUG d1\nINFO i\nWARNING w\nERROR e\nCRITICAL c\nINFO l2\n"
    adapter.setLevel(logging.ERROR)
    assert adapter.getEffectiveLevel() == logging.ERROR and not adapter.isEnabledFor(logging.INFO)


def _clear_root() -> None:
    root: logging.Logger = logging.getLogger()
    while len(root.handlers) > 0:
        root.removeHandler(root.handlers[0])


def test_basic_config() -> None:
    root: logging.Logger = logging.getLogger()
    _clear_root()
    keep: _Records = _Records()
    own: _Records = _Records()
    own.setFormatter(logging.Formatter("own %(message)s"))
    logging.basicConfig(handlers=[keep, own], level="DEBUG", format="given %(message)s")
    logging.debug("d")
    logging.info("i%d", 1)
    logging.warning("w")
    logging.error("e")
    logging.critical("c")
    logging.fatal("f")
    logging.log(logging.INFO, "l")
    assert [r.getMessage() for r in keep.records] == ["d", "i1", "w", "e", "c", "f", "l"]
    assert keep.format(keep.records[0]) == "given d" and own.format(own.records[0]) == "own d"
    logging.basicConfig(level="ERROR")
    assert root.level == logging.DEBUG

    path: str = "stdlib_cov_logging_basic_" + str(os.getpid()) + ".tmp"
    logging.basicConfig(filename=path, filemode="w", level=logging.WARNING, force=True)
    logging.warning("to the file")
    logging.info("too low")
    assert _read(path) == "WARNING:root:to the file\n"
    logging.basicConfig(force=True)
    assert len(root.handlers) == 1
    os.remove(path)
    _clear_root()


class _Counting(logging.StreamHandler):
    failed: list[str]

    def __init__(self, stream: io.StringIO) -> None:
        super().__init__(stream)
        self.failed = []

    def handleError(self, record: logging.LogRecord) -> None:
        self.failed.append(record.msg)


def test_wrong_calls_are_reported() -> None:
    cap: _Capture = _Capture("cov.wrong")
    log: logging.Logger = cap.logger
    log.info("few %s", "x", 9)
    log.info("bad %d", "x")
    log.info("fine")
    assert cap.take() == "fine\n"
    buf: io.StringIO = io.StringIO()
    counting: _Counting = _Counting(buf)
    log.removeHandler(cap.handler)
    log.addHandler(counting)
    log.info("few %s", "x", 9)
    log.info("fine %s", 1)
    assert counting.failed == ["few %s"] and buf.getvalue() == "fine 1\n"
    base: str = "stdlib_cov_logging_wrong_" + str(os.getpid()) + ".log"
    fh: logging.FileHandler = logging.FileHandler(base, "w")
    log.addHandler(fh)
    log.info("bad %d", "x")
    log.info("fine")
    fh.close()
    log.removeHandler(fh)
    assert _read(base) == "fine\n"
    os.remove(base)


def test_percent_before_a_name() -> None:
    cap: _Capture = _Capture("cov.percent")
    cap.logger.info("50%%(x) %s", (1, 2))
    cap.logger.info("50%%(x) %s", "a")
    cap.logger.info("50%%(x) %(x)s", {"x": 1})
    assert cap.take() == "50%(x) (1, 2)\n50%(x) a\n50%(x) 1\n"


def test_empty_format() -> None:
    cap: _Capture = _Capture("cov.empty", "")
    cap.logger.info("text")
    assert cap.take() == "text\n"
    root: logging.Logger = logging.getLogger()
    _clear_root()
    buf: io.StringIO = io.StringIO()
    logging.basicConfig(format="", stream=buf)
    logging.warning("text")
    assert buf.getvalue() == "text\n"
    _clear_root()


def test_unconfigured() -> None:
    root: logging.Logger = logging.getLogger()
    _clear_root()
    log: logging.Logger = logging.getLogger("cov.lastresort")
    log.warning("written to stderr by lastResort")
    log.info("dropped")
    log.setLevel(logging.DEBUG)
    log.info("below lastResort's level")
    assert len(root.handlers) == 0 and not log.hasHandlers()
    logging.info("configures the root logger")
    assert len(root.handlers) == 1
    _clear_root()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_message_conversions, test_message_conversions.__name__)
    registry.add_test_method(test_message_errors, test_message_errors.__name__)
    registry.add_test_method(test_formatter_fields, test_formatter_fields.__name__)
    registry.add_test_method(test_formatter_time, test_formatter_time.__name__)
    registry.add_test_method(test_levels, test_levels.__name__)
    registry.add_test_method(test_tree_built_child_first, test_tree_built_child_first.__name__)
    registry.add_test_method(test_no_level_anywhere, test_no_level_anywhere.__name__)
    registry.add_test_method(test_filters_and_handlers, test_filters_and_handlers.__name__)
    registry.add_test_method(test_streams, test_streams.__name__)
    registry.add_test_method(test_file_handler, test_file_handler.__name__)
    registry.add_test_method(test_adapter, test_adapter.__name__)
    registry.add_test_method(test_basic_config, test_basic_config.__name__)
    registry.add_test_method(test_unconfigured, test_unconfigured.__name__)
    registry.add_test_method(test_wrong_calls_are_reported, test_wrong_calls_are_reported.__name__)
    registry.add_test_method(test_percent_before_a_name, test_percent_before_a_name.__name__)
    registry.add_test_method(test_empty_format, test_empty_format.__name__)
