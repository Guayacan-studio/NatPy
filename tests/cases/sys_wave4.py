# natpy-test: kind=case expect=run
# summary: sys -- argv (>= 1 entry), platform (one of darwin/linux/win32),
#   maxsize (2**63-1), byteorder (little/big), and the standard streams as
#   real io.TextIOWrapper instances. Oracle-differential: both runs are on
#   the same 64-bit OS, so every assertion below holds identically under a
#   real python3.
# exercises: 05-stdlib/modules.md's `sys` row (Wave 4)

from __future__ import annotations
import sys
from io import TextIOWrapper
from test_registry import ITestRegistry


def test_argv_has_at_least_the_program_name() -> None:
    assert len(sys.argv) >= 1


def test_argv_entries_are_str() -> None:
    for a in sys.argv:
        assert isinstance(a, str)


def test_platform_is_one_of_the_three() -> None:
    assert sys.platform == "darwin" or sys.platform == "linux" or sys.platform == "win32"


def test_maxsize_is_int64_max() -> None:
    assert sys.maxsize == 9223372036854775807


def test_byteorder_is_little_or_big() -> None:
    assert sys.byteorder == "little" or sys.byteorder == "big"


def test_executable_is_str() -> None:
    assert isinstance(sys.executable, str)


def test_stdout_is_a_textiowrapper() -> None:
    assert isinstance(sys.stdout, TextIOWrapper)
    assert isinstance(sys.stderr, TextIOWrapper)
    assert isinstance(sys.stdin, TextIOWrapper)


def test_stdout_is_open_and_writable() -> None:
    assert not sys.stdout.closed
    assert sys.stdout.writable()
    assert not sys.stdout.readable()
    # Writing the empty string is a no-op that still returns the count 0 --
    # keeps this fixture from perturbing the differential stdout compare.
    assert sys.stdout.write("") == 0
    assert sys.stderr.write("") == 0


def test_stdin_is_readable_not_writable() -> None:
    assert sys.stdin.readable()
    assert not sys.stdin.writable()


def test_version_is_nonempty() -> None:
    assert len(sys.version) > 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_argv_has_at_least_the_program_name, test_argv_has_at_least_the_program_name.__name__)
    registry.add_test_method(test_argv_entries_are_str, test_argv_entries_are_str.__name__)
    registry.add_test_method(test_platform_is_one_of_the_three, test_platform_is_one_of_the_three.__name__)
    registry.add_test_method(test_maxsize_is_int64_max, test_maxsize_is_int64_max.__name__)
    registry.add_test_method(test_byteorder_is_little_or_big, test_byteorder_is_little_or_big.__name__)
    registry.add_test_method(test_executable_is_str, test_executable_is_str.__name__)
    registry.add_test_method(test_stdout_is_a_textiowrapper, test_stdout_is_a_textiowrapper.__name__)
    registry.add_test_method(test_stdout_is_open_and_writable, test_stdout_is_open_and_writable.__name__)
    registry.add_test_method(test_stdin_is_readable_not_writable, test_stdin_is_readable_not_writable.__name__)
    registry.add_test_method(test_version_is_nonempty, test_version_is_nonempty.__name__)
