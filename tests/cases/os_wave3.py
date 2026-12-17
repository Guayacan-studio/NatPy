# natpy-test: kind=case expect=run
# summary: os (Wave 3 narrow subset) -- getenv / getcwd / putenv / unsetenv /
#          environ (get/[]/in/[]=/del/keys/iter/len) / chdir failure
#          classification / getpid, every assertion against real-CPython
#          `os` behavior (differential).
# exercises: 05-stdlib/modules.md's `os` row (Wave 3), 05-stdlib/scope-triage.md

from __future__ import annotations
import os
from test_registry import ITestRegistry

# Every name used here IS real CPython `os` (getenv/getcwd/putenv/unsetenv/
# environ/chdir/getpid), so the whole file is oracle-differential.


def test_environ_setitem_getenv_roundtrip() -> None:
    os.environ["NATPY_OS_W3_A"] = "hello world"
    assert os.getenv("NATPY_OS_W3_A") == "hello world"
    assert os.environ["NATPY_OS_W3_A"] == "hello world"
    assert os.environ.get("NATPY_OS_W3_A") == "hello world"
    assert "NATPY_OS_W3_A" in os.environ


def test_getenv_missing_returns_default() -> None:
    assert os.getenv("NATPY_OS_W3_MISSING_XYZ") is None
    assert os.getenv("NATPY_OS_W3_MISSING_XYZ", "fallback") == "fallback"
    assert os.environ.get("NATPY_OS_W3_MISSING_XYZ") is None
    assert os.environ.get("NATPY_OS_W3_MISSING_XYZ", "d") == "d"
    assert "NATPY_OS_W3_MISSING_XYZ" not in os.environ


def test_environ_getitem_missing_raises_keyerror() -> None:
    raised: bool = False
    try:
        _ = os.environ["NATPY_OS_W3_MISSING_XYZ"]
    except KeyError:
        raised = True
    assert raised


def test_environ_overwrite_takes_last_value() -> None:
    os.environ["NATPY_OS_W3_B"] = "first"
    os.environ["NATPY_OS_W3_B"] = "second"
    assert os.environ["NATPY_OS_W3_B"] == "second"
    assert os.getenv("NATPY_OS_W3_B") == "second"


def test_environ_delitem_removes_var() -> None:
    os.environ["NATPY_OS_W3_C"] = "gone soon"
    assert "NATPY_OS_W3_C" in os.environ
    del os.environ["NATPY_OS_W3_C"]
    assert "NATPY_OS_W3_C" not in os.environ
    assert os.getenv("NATPY_OS_W3_C") is None


def test_environ_delitem_missing_raises_keyerror() -> None:
    raised: bool = False
    try:
        del os.environ["NATPY_OS_W3_MISSING_XYZ"]
    except KeyError:
        raised = True
    assert raised


def test_environ_keys_iter_len() -> None:
    os.environ["NATPY_OS_W3_D"] = "present"
    keys: list[str] = list(os.environ.keys())
    assert "NATPY_OS_W3_D" in keys
    assert len(os.environ) == len(keys)
    assert len(os.environ) >= 1
    seen: bool = False
    for k in os.environ:
        if k == "NATPY_OS_W3_D":
            seen = True
    assert seen


def test_chdir_to_dot_succeeds() -> None:
    # A no-op move (stays in the current directory) -- must not raise and
    # must not disturb any other bundled fixture's relative-path usage.
    os.chdir(".")


def test_chdir_missing_raises_filenotfounderror() -> None:
    raised: bool = False
    try:
        os.chdir("/natpy/no/such/directory/nope-xyzzy")
    except FileNotFoundError:
        raised = True
    assert raised


def test_getpid_is_positive() -> None:
    # Exact value differs per process, so only the invariant is checked
    # (the differential harness never compares the two runs' pids).
    assert os.getpid() > 0


def test_getcwd_roundtrip() -> None:
    orig: str = os.getcwd()
    assert len(orig) > 0
    assert os.getcwd() == orig          # stable across calls
    os.chdir(orig)                      # chdir to self is a no-op
    assert os.getcwd() == orig

    sub: str = "os_w3_gc_" + str(os.getpid())
    os.mkdir(sub)
    os.chdir(sub)
    here: str = os.getcwd()
    os.chdir(orig)                      # restore CWD BEFORE any fallible assert
    os.rmdir(sub)
    assert here != orig
    assert here.endswith(sub)           # ...<sep>os_w3_gc_<pid> on every platform


def test_putenv_not_seen_by_getenv_snapshot() -> None:
    # CPython AND NatPy: os.putenv is a bare C call that does NOT update
    # the os.environ snapshot, so os.getenv (which reads the snapshot)
    # can't see it. os.reload_environ() re-syncs.
    os.putenv("NATPY_OS_W3_PUT", "live")
    assert os.getenv("NATPY_OS_W3_PUT") is None
    assert "NATPY_OS_W3_PUT" not in os.environ
    os.reload_environ()
    assert os.getenv("NATPY_OS_W3_PUT") == "live"
    os.unsetenv("NATPY_OS_W3_PUT")
    assert os.getenv("NATPY_OS_W3_PUT") == "live"  # still stale after bare unsetenv
    os.reload_environ()
    assert os.getenv("NATPY_OS_W3_PUT") is None


def test_unsetenv_of_absent_var_is_a_noop() -> None:
    ok: bool = True
    try:
        os.unsetenv("NATPY_OS_W3_NEVER_SET_XYZ")
    except OSError:
        ok = False
    assert ok


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_environ_setitem_getenv_roundtrip, test_environ_setitem_getenv_roundtrip.__name__)
    registry.add_test_method(test_getenv_missing_returns_default, test_getenv_missing_returns_default.__name__)
    registry.add_test_method(test_environ_getitem_missing_raises_keyerror, test_environ_getitem_missing_raises_keyerror.__name__)
    registry.add_test_method(test_environ_overwrite_takes_last_value, test_environ_overwrite_takes_last_value.__name__)
    registry.add_test_method(test_environ_delitem_removes_var, test_environ_delitem_removes_var.__name__)
    registry.add_test_method(test_environ_delitem_missing_raises_keyerror, test_environ_delitem_missing_raises_keyerror.__name__)
    registry.add_test_method(test_environ_keys_iter_len, test_environ_keys_iter_len.__name__)
    registry.add_test_method(test_chdir_to_dot_succeeds, test_chdir_to_dot_succeeds.__name__)
    registry.add_test_method(test_chdir_missing_raises_filenotfounderror, test_chdir_missing_raises_filenotfounderror.__name__)
    registry.add_test_method(test_getpid_is_positive, test_getpid_is_positive.__name__)
    registry.add_test_method(test_getcwd_roundtrip, test_getcwd_roundtrip.__name__)
    registry.add_test_method(test_putenv_not_seen_by_getenv_snapshot, test_putenv_not_seen_by_getenv_snapshot.__name__)
    registry.add_test_method(test_unsetenv_of_absent_var_is_a_noop, test_unsetenv_of_absent_var_is_a_noop.__name__)
