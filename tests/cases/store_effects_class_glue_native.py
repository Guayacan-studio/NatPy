# natpy-test: kind=native-only expect=run
# summary: a class whose own `__emit_cpp__` block holds a value with a handle inside under a name that spells no
#   reference (`std::vector<Box>`, Box a `@value_type` with a `Trigger` field) releases that handle when it goes:
#   the store-effects pass must treat such a class as releasing anything (only native scalars and raw pointers are
#   inert), so a field receiver whose call drops the keeper stays alive. Native-only: CPython runs no glue, so
#   nothing would hold the trigger there.
# exercises: 04-compiler-internals/store-effects.md §2 (class glue)

from __future__ import annotations
from dataclasses import dataclass
from typing import final
from natpy import __cpp_include__, __emit_cpp__, value_type

_log: list[str] = []


class Part:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        _log.append("del " + self.tag)

    def reset_keeper(self, h: Holder) -> str:
        h.keeper = Keeper()                   # the old keeper's glue vector drops the trigger, which replaces us
        _log.append("reset " + self.tag)
        return self.tag


@final
class Trigger:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        _log.append("trigger " + self.tag)
        _registry[0].part = Part("r" + self.tag)


@value_type
@dataclass
class Box:
    t: Trigger


@final
@__cpp_include__("<vector>")
class Keeper:
    __emit_cpp__("public: std::vector<Box> _boxes;")

    def __init__(self) -> None:
        pass

    def keep(self, box: Box) -> None:
        __emit_cpp__("this->_boxes.push_back(box);")


class Holder:
    part: Part
    keeper: Keeper

    def __init__(self, tag: str) -> None:
        self.part = Part(tag)
        self.keeper = Keeper()


_registry: list[Holder] = []


def _force_collect() -> None:
    # The GC finalizes off-thread; twice, since a finalizer that replaces a field frees the old value next time.
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n"
                 "    sgcl::collector::force_collect(true);\n#endif")


def __main__() -> int:
    h = Holder("k1")
    _registry.append(h)
    h.keeper.keep(Box(Trigger("tk")))
    assert h.part.reset_keeper(h) == "k1"
    _force_collect()
    assert "trigger tk" in _log and "reset k1" in _log
    assert _log.index("reset k1") < _log.index("del k1") if "del k1" in _log else True
    assert h.part.tag == "rtk"
    _registry.clear()
    print("ok")
    return 0
