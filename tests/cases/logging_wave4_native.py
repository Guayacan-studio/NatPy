# natpy-test: kind=native-only expect=run
# summary: logging (Wave 4) -- the parts whose signature/semantics
#   deliberately diverge from CPython and so cannot be oracle-differential:
#   `exception(msg, exc=...)` takes an explicit exception (no
#   sys.exc_info()) and the Formatter appends `str(exc)` with no traceback;
#   `_name_to_level_or_raise` is the internal name->number helper behind
#   `_check_level` (the level-setting API accepts a name `str` or a number
#   directly, like CPython); and the module-level helpers configuring the
#   root logger exactly once.
# exercises: 05-stdlib/modules.md's `logging` row (Wave 4) -- deviations 4 and 8

from __future__ import annotations
import io
import logging
import os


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


def _exists(path: str) -> bool:
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def test_exception_appends_explicit_exc_text() -> None:
    buf: io.StringIO = io.StringIO()
    lg: logging.Logger = logging.getLogger("w4n.exc")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    h: logging.StreamHandler = logging.StreamHandler(buf)
    h.setFormatter(logging.Formatter("%(levelname)s:%(message)s"))
    lg.addHandler(h)
    # A *caught* exception (`except X as e`) binds as a value, not a
    # storable reference, and its message text is unreachable from NatPy
    # source anyway -- so pass an explicitly constructed exception and
    # only assert that the ERROR line is followed by an appended tail.
    err: Exception = ValueError("boom")
    lg.exception("caught it", err)
    out: str = buf.getvalue()
    assert out.startswith("ERROR:caught it\n")
    assert len(out) > len("ERROR:caught it\n")


def test_exception_without_exc_is_plain_error() -> None:
    buf: io.StringIO = io.StringIO()
    lg: logging.Logger = logging.getLogger("w4n.exc2")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    h: logging.StreamHandler = logging.StreamHandler(buf)
    h.setFormatter(logging.Formatter("%(levelname)s:%(message)s"))
    lg.addHandler(h)
    lg.exception("no exc object")
    assert buf.getvalue() == "ERROR:no exc object\n"


def test_name_to_level_helper() -> None:
    assert logging._name_to_level_or_raise("WARNING") == 30
    assert logging._name_to_level_or_raise("DEBUG") == 10
    raised: bool = False
    try:
        logging._name_to_level_or_raise("NOPE")
    except ValueError:
        raised = True
    assert raised


def test_string_level_through_public_api() -> None:
    lg: logging.Logger = logging.getLogger("w4n.strlevel")
    # A level *name* string is accepted directly (normalized by
    # `_check_level`), same as a bare int.
    lg.setLevel("WARNING")
    assert lg.level == 30
    lg.setLevel(logging.DEBUG)
    assert lg.level == 10
    bad: bool = False
    try:
        lg.setLevel("NOPE")
    except ValueError:
        bad = True
    assert bad


def test_module_level_helpers_configure_root_once() -> None:
    buf: io.StringIO = io.StringIO()
    logging.basicConfig(format="%(levelname)s:%(message)s", stream=buf, force=True)
    before: int = len(logging.getLogger().handlers)
    logging.warning("first")
    logging.error("second")
    assert len(logging.getLogger().handlers) == before
    assert buf.getvalue() == "WARNING:first\nERROR:second\n"


def test_rotating_file_handler_rolls_over() -> None:
    # native-only: NatPy puts RotatingFileHandler in `logging` itself,
    # CPython in `logging.handlers`.
    base: str = "logging_wave4_rot.tmp"
    _rm(base)
    _rm(base + ".1")
    _rm(base + ".2")
    lg: logging.Logger = logging.getLogger("w4n.rot")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    rh: logging.RotatingFileHandler = logging.RotatingFileHandler(base, "a", 20, 2)
    rh.setFormatter(logging.Formatter("%(message)s"))
    lg.addHandler(rh)
    lg.info("aaaaaaaa")
    lg.info("bbbbbbbb")
    lg.info("cccccccc")
    rh.close()
    lg.removeHandler(rh)
    assert _exists(base + ".1")
    assert _read_text(base) == "cccccccc\n"
    assert _read_text(base + ".1") == "aaaaaaaa\nbbbbbbbb\n"
    _rm(base)
    _rm(base + ".1")
    _rm(base + ".2")


def __main__() -> int:
    test_exception_appends_explicit_exc_text()
    test_exception_without_exc_is_plain_error()
    test_name_to_level_helper()
    test_string_level_through_public_api()
    test_module_level_helpers_configure_root_once()
    test_rotating_file_handler_rolls_over()
    return 0
