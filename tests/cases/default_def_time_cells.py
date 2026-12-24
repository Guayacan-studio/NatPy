# natpy-test: kind=case expect=run
# summary: a parameter default is evaluated once, when its def runs, and every omitting call reads that one value -- a call default runs once, a module-variable default keeps the value it had at def time, a mutable default is shared, and an explicit None reaches a `T | None` parameter whose default is mutable
# exercises: functions-and-calls.md §2, §6

from __future__ import annotations

from dataclasses import dataclass

from test_registry import ITestRegistry

_dt_trace: list[str] = []
_dt_limit: int = 7


def _dt_note(tag: str, value: int) -> int:
    _dt_trace.append(tag)
    return value


def _dt_bump_limit() -> None:
    global _dt_limit
    _dt_limit = 99


def dt_counter(n: int = _dt_note("dt_counter.n", 1)) -> int:
    return n


def dt_read_limit(k: int = _dt_limit, j: int = _dt_limit + 1) -> int:
    return k * 1000 + j


@dataclass(frozen=True)
class DtPoint:
    x: int
    y: int


def dt_mixed(a: int, b: int = _dt_note("dt_mixed.b", 2), c: int = 3, *, d: list[int] = [],
             e: int = _dt_note("dt_mixed.e", 5)) -> str:
    d.append(a)
    return str(a) + "," + str(b) + "," + str(c) + "," + str(len(d)) + "," + str(e)


def dt_nullable(xs: list[int] | None = [7], p: DtPoint = DtPoint(_dt_note("dt_nullable.p", 1), 2)) -> int:
    if xs is None:
        return -1
    xs.append(len(xs))
    return len(xs) * 10 + p.x


def dt_acc(x: int, xs: list[int] = []) -> list[int]:
    xs.append(x)
    return xs


class DtNode:
    label: str
    kids: list[str]

    def __init__(self, label: str = str(_dt_note("DtNode.__init__.label", 9)), kids: list[str] = []) -> None:
        self.label = label
        self.kids = kids

    def tagged(self, suffix: str = str(_dt_note("DtNode.tagged.suffix", 8))) -> str:
        return self.label + suffix

    @staticmethod
    def make(n: int = _dt_note("DtNode.make.n", 4)) -> int:
        return n

    @classmethod
    def build(cls, n: int = _dt_note("DtNode.build.n", 6)) -> DtNode:
        return DtNode(str(n))


def test_defaults_evaluated_at_def_time() -> None:
    # Every default above ran exactly once, in source order, while the module was initialized.
    assert _dt_trace == ["dt_counter.n", "dt_mixed.b", "dt_mixed.e", "dt_nullable.p", "DtNode.__init__.label",
                         "DtNode.tagged.suffix", "DtNode.make.n", "DtNode.build.n"]
    assert dt_counter() == 1 and dt_counter() == 1 and dt_counter(5) == 5
    assert dt_mixed(1) == "1,2,3,1,5"
    assert dt_mixed(2, c=9) == "2,2,9,2,5"
    assert dt_mixed(3, e=0) == "3,2,3,3,0"
    assert dt_mixed(4, d=[1, 2]) == "4,2,3,3,5"
    a = DtNode()
    b = DtNode("b")
    a.kids.append("x")
    assert a.label == "9" and b.kids == ["x"] and a.kids is b.kids
    assert a.tagged() == "98" and a.tagged("!") == "9!"
    assert DtNode.make() == 4 and DtNode.build().label == "6"
    assert len(_dt_trace) == 8


def test_name_default_keeps_def_time_value() -> None:
    assert dt_read_limit() == 7008
    _dt_bump_limit()
    assert dt_read_limit() == 7008
    assert dt_read_limit(1, 2) == 1002


def test_mutable_default_shared_and_none_distinct() -> None:
    first = dt_acc(1)
    second = dt_acc(2)
    assert first is second and second == [1, 2]
    assert dt_acc(3, []) == [3]
    assert dt_nullable() == 21
    assert dt_nullable() == 31
    assert dt_nullable(None) == -1
    assert dt_nullable([1]) == 21


_dt_item_calls: list[str] = []


def _dt_items() -> list[int]:
    _dt_item_calls.append("items")
    return [1, 2]


def dt_either(xs: list[int] | list[str] = _dt_items()) -> int:
    return len(xs)


class DtEither:
    n: int

    def __init__(self, xs: list[int] | list[str] = _dt_items(), k: int = 2) -> None:
        self.n = len(xs) + k


def test_call_default_of_union_parameter() -> None:
    assert dt_either() == 2 and dt_either(["a"]) == 1 and dt_either([]) == 0
    assert DtEither().n == 4 and DtEither(["a"], 4).n == 5 and DtEither(k=9).n == 11
    assert len(_dt_item_calls) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_defaults_evaluated_at_def_time, test_defaults_evaluated_at_def_time.__name__)
    registry.add_test_method(test_name_default_keeps_def_time_value, test_name_default_keeps_def_time_value.__name__)
    registry.add_test_method(test_mutable_default_shared_and_none_distinct,
                             test_mutable_default_shared_and_none_distinct.__name__)
    registry.add_test_method(test_call_default_of_union_parameter, test_call_default_of_union_parameter.__name__)
