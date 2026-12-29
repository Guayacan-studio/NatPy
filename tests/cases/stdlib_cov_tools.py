# natpy-test: kind=case expect=run
# summary: itertools, string.templatelib, concurrent.futures, tempfile, locale and traceback at their edges --
#   refused counts, empty inputs, unnamed files, locale variables that are empty and the default streams
# exercises: runtime/python/natpy_stdlib/itertools.py, runtime/python/natpy_stdlib/concurrent/futures.py, runtime/python/natpy_stdlib/tempfile.py, runtime/python/natpy_stdlib/locale.py, runtime/python/natpy_stdlib/traceback.py

from __future__ import annotations
import itertools
import locale
import os
import platform
import tempfile
import traceback
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from string.templatelib import Interpolation, Template, convert
from threading import Event
from typing import Callable, cast
from test_registry import ITestRegistry


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except ValueError as e:
        return "ValueError: " + str(e)
    except TypeError as e:
        return "TypeError: " + str(e)
    except TimeoutError:
        return "TimeoutError"
    return "nothing"


def test_itertools() -> None:
    few: list[int] = [1, 0, 2]
    none: list[int] = []
    assert _error(lambda: list(itertools.product(few, repeat=-1))) == "ValueError: repeat argument cannot be negative"
    assert _error(lambda: list(itertools.permutations(few, -1))) == "ValueError: r must be non-negative"
    assert _error(lambda: list(itertools.combinations_with_replacement(few, -1))) == "ValueError: r must be non-negative"
    assert _error(lambda: list(itertools.batched(few, 0))) == "ValueError: n must be at least one"
    assert list(itertools.pairwise(none)) == [] and list(itertools.filterfalse(None, few)) == [0]
    assert list(itertools.islice(few, 2, 1)) == [] and list(itertools.islice(few, 0, 9, 2)) == [1, 2]


def test_templates() -> None:
    value: int = 5
    t: Template = t"{value!s:>3}{value}" + t"" + t"x"
    assert len(t.strings) == 3 and [i.conversion for i in t.interpolations] == ["s", None]
    built: Template = Template("a", "b", Interpolation(1, "one"), Interpolation(2, "two"))
    assert built.strings == ("ab", "", "") and len(list(built)) == 3
    odd: object = 7
    assert convert(5, "s") == "5" and convert(5, None) == 5 and convert("\u00e9", "a") == "'\\xe9'"
    assert _error(lambda: Template(odd)).startswith("TypeError: Template.__new__ *args need to be of type 'str' or 'Interpolation'")


def test_futures() -> None:
    assert _error(lambda: ThreadPoolExecutor(0)) == "ValueError: max_workers must be greater than 0"
    gate: Event = Event()
    with ThreadPoolExecutor() as pool:
        running = pool.submit(lambda: gate.wait(20.0))
        while not running.running():
            pass
        assert _error(lambda: running.result(timeout=0.01)) == "TimeoutError"
        # One is done and none has failed, so FIRST_EXCEPTION has nothing to report before its timeout.
        quick = pool.submit(lambda: True)
        assert quick.result(timeout=20.0)
        done, not_done = wait([running, quick], timeout=0.01, return_when=FIRST_EXCEPTION)
        assert done == {quick} and not_done == {running}
        gate.set()
        assert running.result(timeout=20.0) and running.exception() is None
        assert list(pool.map(lambda x: x + 1, [1, 2], timeout=20.0)) == [2, 3]


def test_tempfile() -> None:
    where: str = tempfile.mkdtemp(suffix=".d", prefix="cov")
    fd, path = tempfile.mkstemp(suffix=None, prefix=None, dir=where)
    os.close(fd)
    text_fd, text_path = tempfile.mkstemp(".t", "n", where, True)
    os.close(text_fd)
    assert os.path.basename(path).startswith("tmp") and os.path.basename(text_path)[0] == "n" and text_path.endswith(".t")
    assert not os.path.exists(tempfile.mktemp(dir=where)) and len(os.listdir(where)) == 2
    os.remove(path)
    os.remove(text_path)
    holder = tempfile.TemporaryDirectory(dir=where)
    os.rmdir(holder.name)
    os.rmdir(where)
    holder.cleanup()
    assert not os.path.exists(where)


def test_locale() -> None:
    if platform.system() == "Windows":  # CPython asks Windows alone there, NatPy the environment first
        return
    saved: dict[str, str] = {}
    for key in ("LC_ALL", "LC_CTYPE", "LANG", "LANGUAGE"):
        if key in os.environ:
            saved[key] = os.environ[key]
            del os.environ[key]
    os.environ["LC_ALL"] = ""
    os.environ["LANG"] = "C"
    print(_default())
    os.environ["LANG"] = "de_DE.UTF-8"
    print(_default())
    for value in ("POSIX", "de_DE.ISO8859-1", "de_DE.UTF-8:fr", ""):
        os.environ["LANG"] = value
        print(_default())
    for key in ("LC_ALL", "LANG"):
        del os.environ[key]
    for key, value in saved.items():
        os.environ[key] = value


def _default() -> str:
    language, encoding = locale.getdefaultlocale()
    return f"{language} {encoding}"


def test_traceback_streams() -> None:
    try:
        raise ValueError("to stderr")
    except ValueError as e:
        traceback.print_exc()
        traceback.print_exception(e)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_itertools, test_itertools.__name__)
    registry.add_test_method(test_templates, test_templates.__name__)
    registry.add_test_method(test_futures, test_futures.__name__)
    registry.add_test_method(test_tempfile, test_tempfile.__name__)
    registry.add_test_method(test_locale, test_locale.__name__)
    registry.add_test_method(test_traceback_streams, test_traceback_streams.__name__)
