# natpy-test: kind=case expect=run
# summary: `get(key, default)` with a non-None default of the value type is typed as the value type (not
#   `V | None`) on every mapping -- a dict, `os.environ` (a real `MutableMapping[str, str]`), a user `Mapping`
#   subclass and a `Mapping`-typed parameter -- and `os.getenv(key, default)` likewise; a nullable default or
#   value type keeps the result nullable; `os.environ` is accepted where a `Mapping[str, str]` is expected
# exercises: 02-runtime-library/collections.md, 05-stdlib/scope-triage.md
from __future__ import annotations

import os
from os import environ
from typing import Iterator, Mapping

from test_registry import ITestRegistry


def need(s: str) -> int:
    return len(s)


class Fixed(Mapping[str, int]):
    def __getitem__(self, key: str) -> int:
        if key != "one":
            raise KeyError(key)
        return 1

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key == "one"

    def __len__(self) -> int:
        return 1

    def __iter__(self) -> Iterator[str]:
        yield "one"

    def keys(self) -> Iterator[str]:
        yield "one"

    def items(self) -> Iterator[tuple[str, int]]:
        yield ("one", 1)

    def values(self) -> Iterator[int]:
        yield 1


def lookup(m: Mapping[str, str], key: str) -> str:
    return m.get(key, "?")


def test_dict_and_environ_get() -> None:
    d: dict[str, str] = {"k": "vv"}
    assert need(d.get("k", "")) == 2
    assert need(d.get("missing", "")) == 0
    assert need(environ.get("NATPY_MAPPING_GET_UNSET_VAR", "")) == 0
    assert need(os.environ.get("NATPY_MAPPING_GET_UNSET_VAR", "abc")) == 3
    assert need(os.getenv("NATPY_MAPPING_GET_UNSET_VAR", "de")) == 2
    assert os.getenv("NATPY_MAPPING_GET_UNSET_VAR") is None


def test_user_mapping_and_parameter() -> None:
    f = Fixed()
    assert f.get("one", 0) + 1 == 2
    assert f.get("two", 5) + 1 == 6
    assert f.get("two") is None
    assert lookup({"a": "b"}, "a") == "b"
    assert lookup(os.environ, "NATPY_MAPPING_GET_UNSET_VAR") == "?"


def test_nullable_default_or_value_stays_nullable() -> None:
    opt: str | None = None
    d: dict[str, str] = {}
    assert d.get("k", opt) is None
    n: dict[str, int | None] = {"a": None}
    assert n.get("a", 3) is None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_and_environ_get, test_dict_and_environ_get.__name__)
    registry.add_test_method(test_user_mapping_and_parameter, test_user_mapping_and_parameter.__name__)
    registry.add_test_method(test_nullable_default_or_value_stays_nullable,
                             test_nullable_default_or_value_stays_nullable.__name__)
