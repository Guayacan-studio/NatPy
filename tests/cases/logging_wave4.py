# natpy-test: kind=case expect=run
# summary: logging (Wave 4) -- Logger hierarchy, getLogger identity,
#   level/effective-level filtering, propagation, Formatter %(key)s output,
#   %s/%d message args, Filter rejection, NullHandler, FileHandler
#   round-trip through a real file, LoggerAdapter delegation,
#   getLevelName/addLevelName both directions. Every assertion routes
#   output to an io.StringIO (or a temp file) and uses the SAME format
#   string a real python3 `logging` would, so it is fully
#   oracle-differential. (RotatingFileHandler + the exc= signature are in
#   logging_wave4_native.py -- they diverge from CPython's module layout /
#   signature.)
# exercises: 05-stdlib/modules.md's `logging` row (Wave 4)

from __future__ import annotations
import io
import logging
import os
from typing import cast
from test_registry import ITestRegistry

# Per-process CWD scratch file: the two backend oracle runs execute
# concurrently and must not race on a shared name (cf. io_wave2 / os_wave3).
_FH_PATH: str = "logging_wave4_fh_" + str(os.getpid()) + ".tmp"


def _read_text(path: str) -> str:
    rf: io.TextIOWrapper = io.TextIOWrapper(io.BufferedReader(io.FileIO(path, "rb")))
    data: str = rf.read()
    rf.close()
    return data


def _rm(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def test_get_logger_returns_same_instance() -> None:
    a: logging.Logger = logging.getLogger("w4.same")
    b: logging.Logger = logging.getLogger("w4.same")
    assert a is b


def test_get_logger_none_and_empty_are_root() -> None:
    r1: logging.Logger = logging.getLogger()
    r2: logging.Logger = logging.getLogger("")
    assert r1 is r2
    assert r1.name == "root"


def test_level_filtering_drops_below_threshold() -> None:
    buf: io.StringIO = io.StringIO()
    lg: logging.Logger = logging.getLogger("w4.filterlvl")
    lg.setLevel("INFO")
    lg.propagate = False
    h: logging.StreamHandler = logging.StreamHandler(buf)
    h.setFormatter(logging.Formatter("%(levelname)s:%(name)s:%(message)s"))
    lg.addHandler(h)
    lg.debug("dropped")
    lg.info("kept")
    assert buf.getvalue() == "INFO:w4.filterlvl:kept\n"


def test_default_formatter_shape() -> None:
    buf: io.StringIO = io.StringIO()
    lg: logging.Logger = logging.getLogger("w4.deffmt")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    h: logging.StreamHandler = logging.StreamHandler(buf)
    h.setFormatter(logging.Formatter())
    lg.addHandler(h)
    lg.warning("hello")
    # `Formatter()` with no fmt is just the message (CPython's
    # PercentStyle.default_format), not levelname:name:message.
    assert buf.getvalue() == "hello\n"


def test_percent_s_and_d_args() -> None:
    buf: io.StringIO = io.StringIO()
    lg: logging.Logger = logging.getLogger("w4.args")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    h: logging.StreamHandler = logging.StreamHandler(buf)
    h.setFormatter(logging.Formatter("%(message)s"))
    lg.addHandler(h)
    lg.info("val=%s n=%d", "x", 5)
    assert buf.getvalue() == "val=x n=5\n"


def test_percent_s_accepts_a_none_argument() -> None:
    buf: io.StringIO = io.StringIO()
    lg: logging.Logger = logging.getLogger("w4.noneargs")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    h: logging.StreamHandler = logging.StreamHandler(buf)
    h.setFormatter(logging.Formatter("%(message)s"))
    lg.addHandler(h)
    missing: str | None = None
    lg.info("focus: %s", missing)
    lg.warning("a=%s b=%r", None, None)
    assert buf.getvalue() == "focus: None\na=None b=None\n"


def test_child_propagates_to_parent_handler() -> None:
    buf: io.StringIO = io.StringIO()
    parent: logging.Logger = logging.getLogger("w4.prop")
    parent.setLevel(logging.DEBUG)
    parent.propagate = False
    h: logging.StreamHandler = logging.StreamHandler(buf)
    h.setFormatter(logging.Formatter("%(name)s:%(message)s"))
    parent.addHandler(h)
    child: logging.Logger = logging.getLogger("w4.prop.a.b")
    child.info("deep")
    assert buf.getvalue() == "w4.prop.a.b:deep\n"


def test_no_propagate_isolates_child() -> None:
    pbuf: io.StringIO = io.StringIO()
    cbuf: io.StringIO = io.StringIO()
    parent: logging.Logger = logging.getLogger("w4.iso")
    parent.setLevel(logging.DEBUG)
    parent.propagate = False
    ph: logging.StreamHandler = logging.StreamHandler(pbuf)
    ph.setFormatter(logging.Formatter("%(message)s"))
    parent.addHandler(ph)
    child: logging.Logger = logging.getLogger("w4.iso.c")
    child.setLevel(logging.DEBUG)
    child.propagate = False
    ch: logging.StreamHandler = logging.StreamHandler(cbuf)
    ch.setFormatter(logging.Formatter("%(message)s"))
    child.addHandler(ch)
    child.warning("child only")
    assert cbuf.getvalue() == "child only\n"
    assert pbuf.getvalue() == ""


def test_filter_rejects_non_matching_name() -> None:
    buf: io.StringIO = io.StringIO()
    parent: logging.Logger = logging.getLogger("w4.flt")
    parent.setLevel(logging.DEBUG)
    parent.propagate = False
    h: logging.StreamHandler = logging.StreamHandler(buf)
    h.setFormatter(logging.Formatter("%(message)s"))
    h.addFilter(logging.Filter("w4.flt.keep"))
    parent.addHandler(h)
    logging.getLogger("w4.flt.keep").warning("kept")
    logging.getLogger("w4.flt.other").warning("dropped")
    assert buf.getvalue() == "kept\n"


def test_null_handler_swallows() -> None:
    lg: logging.Logger = logging.getLogger("w4.null")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    lg.addHandler(logging.NullHandler())
    lg.error("no output, no crash")
    assert lg.hasHandlers()


def test_effective_level_walks_to_parent() -> None:
    parent: logging.Logger = logging.getLogger("w4.eff")
    parent.setLevel(logging.ERROR)
    child: logging.Logger = logging.getLogger("w4.eff.a")
    assert child.getEffectiveLevel() == logging.ERROR
    assert not child.isEnabledFor(logging.WARNING)
    assert child.isEnabledFor(logging.ERROR)


def test_get_level_name_both_directions() -> None:
    to_name: object = logging.getLevelName(cast(object, 20))
    assert cast(str, to_name) == "INFO"
    to_num: object = logging.getLevelName("INFO")
    assert cast(int, to_num) == 20
    assert cast(str, logging.getLevelName(cast(object, 40))) == "ERROR"


def test_get_level_name_unknown() -> None:
    unk: object = logging.getLevelName(cast(object, 999))
    assert cast(str, unk) == "Level 999"


def test_add_level_name() -> None:
    logging.addLevelName(25, "NOTICE")
    got: object = logging.getLevelName(cast(object, 25))
    assert cast(str, got) == "NOTICE"
    back: object = logging.getLevelName("NOTICE")
    assert cast(int, back) == 25


def test_basic_config_reaches_configured_stream() -> None:
    buf: io.StringIO = io.StringIO()
    logging.basicConfig(level="INFO", format="%(levelname)s:%(message)s",
                        stream=buf, force=True)
    logging.info("through basicConfig")
    logging.debug("below level")
    assert buf.getvalue() == "INFO:through basicConfig\n"


def test_file_handler_round_trip() -> None:
    path: str = _FH_PATH
    _rm(path)
    lg: logging.Logger = logging.getLogger("w4.file")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    fh: logging.FileHandler = logging.FileHandler(path, "w")
    fh.setFormatter(logging.Formatter("%(message)s"))
    lg.addHandler(fh)
    lg.info("line one")
    lg.info("line two")
    fh.close()
    lg.removeHandler(fh)
    assert _read_text(path) == "line one\nline two\n"
    _rm(path)


def test_logger_adapter_delegates() -> None:
    buf: io.StringIO = io.StringIO()
    lg: logging.Logger = logging.getLogger("w4.adapter")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    h: logging.StreamHandler = logging.StreamHandler(buf)
    h.setFormatter(logging.Formatter("%(levelname)s:%(message)s"))
    lg.addHandler(h)
    ad: logging.LoggerAdapter = logging.LoggerAdapter(lg, None)
    ad.info("via adapter")
    ad.warning("warn via adapter")
    assert ad.isEnabledFor(logging.INFO)
    assert buf.getvalue() == "INFO:via adapter\nWARNING:warn via adapter\n"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_get_logger_returns_same_instance, test_get_logger_returns_same_instance.__name__)
    registry.add_test_method(test_get_logger_none_and_empty_are_root, test_get_logger_none_and_empty_are_root.__name__)
    registry.add_test_method(test_level_filtering_drops_below_threshold, test_level_filtering_drops_below_threshold.__name__)
    registry.add_test_method(test_default_formatter_shape, test_default_formatter_shape.__name__)
    registry.add_test_method(test_percent_s_and_d_args, test_percent_s_and_d_args.__name__)
    registry.add_test_method(test_percent_s_accepts_a_none_argument, test_percent_s_accepts_a_none_argument.__name__)
    registry.add_test_method(test_child_propagates_to_parent_handler, test_child_propagates_to_parent_handler.__name__)
    registry.add_test_method(test_no_propagate_isolates_child, test_no_propagate_isolates_child.__name__)
    registry.add_test_method(test_filter_rejects_non_matching_name, test_filter_rejects_non_matching_name.__name__)
    registry.add_test_method(test_null_handler_swallows, test_null_handler_swallows.__name__)
    registry.add_test_method(test_effective_level_walks_to_parent, test_effective_level_walks_to_parent.__name__)
    registry.add_test_method(test_get_level_name_both_directions, test_get_level_name_both_directions.__name__)
    registry.add_test_method(test_get_level_name_unknown, test_get_level_name_unknown.__name__)
    registry.add_test_method(test_add_level_name, test_add_level_name.__name__)
    registry.add_test_method(test_basic_config_reaches_configured_stream, test_basic_config_reaches_configured_stream.__name__)
    registry.add_test_method(test_file_handler_round_trip, test_file_handler_round_trip.__name__)
    registry.add_test_method(test_logger_adapter_delegates, test_logger_adapter_delegates.__name__)
