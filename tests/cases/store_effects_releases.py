# natpy-test: kind=case expect=run
# summary: a field receiver stays alive while its own call releases a value whose `__del__` replaces that field --
#   an argument the callee drops by rebinding its parameter (the release the call site accounts for with the
#   argument's static type), an `object` parameter released when the call returns, an exception caught and
#   released inside the call -- and a call that raises such an exception out of itself releases nothing before it
#   returns; under --no-gc a receiver released too early shows as its `__del__` logged before the call ends
# exercises: 04-compiler-internals/store-effects.md, 01-type-system/memory-model.md

from __future__ import annotations
from typing import final
from test_registry import ITestRegistry
from natpy import __emit_cpp__

_log: list[str] = []


def _force_collect() -> None:
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


def _died_after(event: str, tag: str) -> bool:
    # Twice under the GC: a finalizer that replaces a field releases the old value for the next collection.
    _force_collect()
    _force_collect()
    dead = "del " + tag
    return _log.count(dead) == 1 and event in _log and _log.index(event) < _log.index(dead)


class Part:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        _log.append("del " + self.tag)

    def drop(self, t: Trigger | None) -> str:
        t = None                              # may release the Trigger, whose __del__ replaces this part
        _log.append("dropped " + self.tag)
        return self.tag

    def take_any(self, o: object) -> str:
        _log.append("took " + self.tag)
        return self.tag

    def catch_inside(self) -> str:
        try:
            raise Boom("c")
        except Boom:
            pass
        _log.append("caught " + self.tag)
        return self.tag

    def fail(self) -> str:
        _log.append("failing " + self.tag)
        raise Boom("f")


@final
class Trigger:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        _log.append("trigger " + self.tag)
        _registry[0].part = Part("r" + self.tag)


class Boom(Exception):
    tag: str

    def __init__(self, tag: str) -> None:
        super().__init__(tag)
        self.tag = tag

    def __del__(self) -> None:
        _log.append("boom " + self.tag)
        _registry[0].part = Part("x" + self.tag)


class Holder:
    part: Part

    def __init__(self, tag: str) -> None:
        self.part = Part(tag)


_registry: list[Holder] = []


def _holder(tag: str) -> Holder:
    _registry.clear()
    h = Holder(tag)
    _registry.append(h)
    return h


def test_argument_released_inside_the_call() -> None:
    _log.clear()
    h = _holder("a1")
    assert h.part.drop(Trigger("ta")) == "a1"
    assert _died_after("dropped a1", "a1")
    assert h.part.tag == "rta"


def test_object_parameter_released_at_return() -> None:
    _log.clear()
    h = _holder("o1")
    assert h.part.take_any(Trigger("to")) == "o1"
    assert _died_after("took o1", "o1")
    assert h.part.tag == "rto"


def test_exception_released_inside_the_call() -> None:
    _log.clear()
    h = _holder("e1")
    assert h.part.catch_inside() == "e1"
    assert _died_after("caught e1", "e1")
    assert h.part.tag == "xc"


def test_exception_raised_out_of_the_call() -> None:
    _log.clear()
    h = _holder("f1")
    got = ""
    try:
        got = h.part.fail()
    except Boom as e:
        got = "raised " + e.tag
    assert got == "raised f"
    _force_collect()
    _force_collect()
    assert "failing f1" in _log
    assert h.part.tag == "xf"
    assert _log.count("del f1") == 1
    _registry.clear()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_argument_released_inside_the_call, test_argument_released_inside_the_call.__name__)
    registry.add_test_method(test_object_parameter_released_at_return,
                             test_object_parameter_released_at_return.__name__)
    registry.add_test_method(test_exception_released_inside_the_call,
                             test_exception_released_inside_the_call.__name__)
    registry.add_test_method(test_exception_raised_out_of_the_call, test_exception_raised_out_of_the_call.__name__)
