# natpy-test: kind=case expect=run
# summary: dict/set literals take their key/value/element types from the known use-site type (dict[K, object], Mapping[K, object], nested values, base classes) in every target position
# exercises: 01-type-system/generics.md, 02-runtime-library/collections.md

from __future__ import annotations
from collections.abc import Mapping
from dataclasses import dataclass, field
from test_registry import ITestRegistry


class dlt__Base:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag


class dlt__Left(dlt__Base):
    def __init__(self) -> None:
        super().__init__("L")


class dlt__Right(dlt__Base):
    def __init__(self) -> None:
        super().__init__("R")


def dlt__take_dict(d: dict[str, object]) -> int:
    return len(d)


def dlt__take_mapping(d: Mapping[str, object]) -> int:
    return len(d)


def dlt__take_kw(*, d: dict[str, object], n: int = 0) -> int:
    return len(d) + n


def dlt__take_bases(d: dict[str, dlt__Base]) -> str:
    out: str = ""
    for k in sorted(d.keys()):
        out = out + d[k].tag

    return out


def dlt__take_nested(d: dict[str, dict[str, object]]) -> int:
    return len(d["a"])


def dlt__take_list_values(d: dict[str, list[dlt__Base]]) -> int:
    return len(d["a"])


def dlt__take_set_object(s: set[object]) -> int:
    return len(s)


def dlt__take_set_bases(s: set[dlt__Base]) -> int:
    return len(s)


def dlt__ret_dict() -> dict[str, object]:
    return {"a": 2, "b": "x"}


def dlt__ret_mapping() -> Mapping[str, object]:
    return {"a": 2}


class dlt__Holder:
    n: int

    def __init__(self, d: Mapping[str, object] | None = None) -> None:
        self.n = 0 if d is None else len(d)

    def method(self, d: dict[str, object]) -> int:
        return len(d)


class dlt__Child(dlt__Holder):
    def __init__(self) -> None:
        super().__init__({"a": 1, "b": 2.5})


@dataclass
class dlt__Data:
    d: dict[str, object] = field(default_factory=lambda: {"a": 1})


def test_call_args() -> None:
    assert dlt__take_dict({"a": 2}) == 1
    assert dlt__take_dict({"a": 2, "b": "x", "c": 1.5}) == 3
    assert dlt__take_mapping({"a": 2, "b": True}) == 2
    assert dlt__take_kw(d={"a": 2}, n=3) == 4
    assert dlt__take_bases({"x": dlt__Left(), "y": dlt__Right()}) == "LR"
    assert dlt__take_bases({"x": dlt__Left()}) == "L"


def test_nested_values() -> None:
    assert dlt__take_nested({"a": {"k": 1, "j": "s"}}) == 2
    assert dlt__take_list_values({"a": [dlt__Left(), dlt__Right()]}) == 2


def test_sets() -> None:
    assert dlt__take_set_object({1, 2, 3}) == 3
    assert dlt__take_set_bases({dlt__Left(), dlt__Right()}) == 2


def test_return_and_annotated() -> None:
    assert len(dlt__ret_dict()) == 2
    assert len(dlt__ret_mapping()) == 1
    a: dict[str, object] = {"a": 2, "b": "x"}
    assert len(a) == 2
    b: Mapping[str, object] = {"a": 2}
    assert len(b) == 1
    c: dict[str, dlt__Base] = {"l": dlt__Left(), "r": dlt__Right()}
    assert c["r"].tag == "R"
    s: set[object] = {1, "a"}
    assert len(s) == 2


def test_constructors_and_methods() -> None:
    h: dlt__Holder = dlt__Holder({"a": 1, "b": "z"})
    assert h.n == 2
    assert h.method({"q": 1}) == 1
    assert dlt__Child().n == 2
    assert len(dlt__Data({"a": 1, "b": 2}).d) == 2


def test_comprehensions() -> None:
    assert dlt__take_dict({k: 1 for k in ["a", "b"]}) == 2
    assert dlt__take_set_bases({dlt__Left() for _ in range(2)}) == 2


def dlt__take_optional_values(d: dict[str, object | None]) -> int:
    return len(d)


def dlt__take_dicts(ds: list[dict[str, object]]) -> int:
    return len(ds[0]) + len(ds[1])


def dlt__take_object_keys(d: dict[object, object]) -> int:
    return len(d)


def dlt__take_mapping_of_mapping(d: Mapping[str, Mapping[str, object]]) -> int:
    return len(d["a"])


class dlt__Store:
    props: dict[str, object]
    bases: list[dlt__Base]

    def __init__(self) -> None:
        self.props = {"a": 1, "b": "two"}
        self.bases = []

    def reset(self, flag: bool) -> None:
        if flag:
            self.bases = [dlt__Left(), dlt__Right()]
            self.props = {"z": 1.5, "y": True}
        else:
            self.bases = []
            self.props = {}


def test_more_targets() -> None:
    assert dlt__take_optional_values({"a": 1, "b": None}) == 2
    assert dlt__take_dicts([{"a": 1}, {"b": "x", "c": 2}]) == 3
    assert dlt__take_object_keys({1: "one", "two": 2}) == 2
    assert dlt__take_mapping_of_mapping({"a": {"k": 1, "j": "s"}}) == 2
    s: dlt__Store = dlt__Store()
    assert len(s.props) == 2
    s.reset(True)
    assert len(s.props) == 2
    s.reset(False)
    assert len(s.props) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_more_targets, test_more_targets.__name__)
    registry.add_test_method(test_call_args, test_call_args.__name__)
    registry.add_test_method(test_nested_values, test_nested_values.__name__)
    registry.add_test_method(test_sets, test_sets.__name__)
    registry.add_test_method(test_return_and_annotated, test_return_and_annotated.__name__)
    registry.add_test_method(test_constructors_and_methods, test_constructors_and_methods.__name__)
    registry.add_test_method(test_comprehensions, test_comprehensions.__name__)
