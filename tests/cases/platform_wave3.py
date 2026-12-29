# natpy-test: kind=case expect=run
# summary: platform.system() -- returns 'Windows' / 'Darwin' / 'Linux',
#          bit-identical to CPython on those three. Oracle-differential:
#          both runs execute on the same OS, so both return the same string.
# exercises: runtime/python/natpy_stdlib/platform.py

from __future__ import annotations
import platform
from test_registry import ITestRegistry


def test_system_is_one_of_the_three() -> None:
    s: str = platform.system()
    assert s == "Windows" or s == "Darwin" or s == "Linux"


def test_system_is_stable() -> None:
    assert platform.system() == platform.system()


def test_system_not_empty() -> None:
    assert len(platform.system()) > 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_system_is_one_of_the_three, test_system_is_one_of_the_three.__name__)
    registry.add_test_method(test_system_is_stable, test_system_is_stable.__name__)
    registry.add_test_method(test_system_not_empty, test_system_not_empty.__name__)
