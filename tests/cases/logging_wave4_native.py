# natpy-test: kind=native-only expect=run
# summary: logging (Wave 4) -- the parts whose signature/semantics
#   deliberately diverge from CPython and so cannot be oracle-differential:
#   `exception(msg, exc=...)` takes an explicit exception (no
#   sys.exc_info()) and the Formatter appends `str(exc)` with no traceback;
#   the module-level helpers configuring the root logger exactly once; and
#   the rotating handlers, which CPython keeps in `logging.handlers`.
# exercises: 05-stdlib/modules.md's `logging` row (Wave 4) -- deviations 4 and 8

from __future__ import annotations
import io
import logging
import os
import platform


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
    err: Exception = ValueError("boom")
    lg.exception("caught it", err)
    lg.exception("ends its own line\n", err)
    logging.LoggerAdapter(lg).exception("adapted", err)
    assert buf.getvalue() == "ERROR:caught it\nboom\nERROR:ends its own line\nboom\nERROR:adapted\nboom\n"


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
    logging.exception("third", ValueError("why"))
    assert len(logging.getLogger().handlers) == before
    assert buf.getvalue() == "WARNING:first\nERROR:second\nERROR:third\nwhy\n"


class _Quiet(logging.BaseRotatingHandler):
    """The base's own policy: never rolls over."""


def test_rotation_policies() -> None:
    base: str = "logging_wave4_policies_" + str(os.getpid()) + ".tmp"
    lg: logging.Logger = logging.getLogger("w4n.policies")
    lg.propagate = False

    def write(h: logging.Handler, texts: list[str]) -> None:
        lg.addHandler(h)
        for text in texts:
            lg.error(text)
        lg.removeHandler(h)
        h.close()

    quiet: _Quiet = _Quiet(base, "w")
    write(quiet, ["a", "b"])
    quiet.doRollover()
    assert _read_text(base) == "a\nb\n"
    # No size: "w" is honoured and nothing rolls.
    write(logging.RotatingFileHandler(base, "w", 0, 3), ["c", "d"])
    assert _read_text(base) == "c\nd\n" and not _exists(base + ".1")
    # A size without backups: the file only grows.
    write(logging.RotatingFileHandler(base, "w", 3, 0), ["e"])
    assert _read_text(base) == "c\nd\ne\n" and not _exists(base + ".1")
    # Each record rolls; the oldest of the backups goes. An empty file does not roll, however long the record.
    _rm(base)
    late: logging.RotatingFileHandler = logging.RotatingFileHandler(base, "a", 2, 2, None, True)
    write(late, ["1111", "2222", "3333", "4444"])
    assert _read_text(base) == "4444\n"
    assert _read_text(base + ".1") == "3333\n" and _read_text(base + ".2") == "2222\n"
    assert not _exists(base + ".3")
    late.doRollover()
    assert _read_text(base + ".1") == "4444\n" and _read_text(base) == ""
    late.close()
    for suffix in ("", ".1", ".2"):
        _rm(base + suffix)


def test_rotating_file_handler_rolls_over() -> None:
    # native-only: NatPy puts RotatingFileHandler in `logging` itself,
    # CPython in `logging.handlers`.
    base: str = "logging_wave4_rot_" + str(os.getpid()) + ".tmp"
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


def test_rotation_of_a_file_that_was_removed() -> None:
    base: str = "natpy_rot_gone_" + str(os.getpid()) + ".log"
    for name in [base, base + ".1", base + ".2"]:
        _rm(name)
    lg: logging.Logger = logging.getLogger("w4n.gone")
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    rh: logging.RotatingFileHandler = logging.RotatingFileHandler(base, "a", 20, 2)
    lg.addHandler(rh)
    lg.info("aaaaaaaa")
    os.remove(base)
    lg.info("bbbbbbbb")
    lg.info("cccccccc")
    lg.info("wrong %d", "x")
    lg.info("dddddddd")
    rh.close()
    lg.removeHandler(rh)
    assert _read_text(base) == "cccccccc\ndddddddd\n" and not _exists(base + ".1")
    _rm(base)


def __main__() -> int:
    if platform.system() != "Windows":  # which removes no file that is open
        test_rotation_of_a_file_that_was_removed()
    test_exception_appends_explicit_exc_text()
    test_exception_without_exc_is_plain_error()
    test_string_level_through_public_api()
    test_module_level_helpers_configure_root_once()
    test_rotation_policies()
    test_rotating_file_handler_rolls_over()
    return 0
