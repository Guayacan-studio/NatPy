# natpy-test: kind=case expect=run
# summary: a field or module-variable read that its own expression keeps using stays alive while something the
#   expression evaluates later stores into that field or rebinds that variable, as CPython's bound method and
#   evaluation stack keep it: a receiver whose argument replaces it (`h.part.merge(h.take(b))`), a method that
#   replaces the field it was called through, a chained receiver whose container is replaced, a module global
#   rebound by an argument or by the method, a borrowed argument read out of a field, an operator / property /
#   `str()` dunder that replaces its own operand's field, a virtual override that does it, a subscript or
#   property-setter store whose value replaces the receiver, augmented assignment on a global the right side
#   rebinds, and the neighbouring shapes that were already safe (a subscript receiver, `for` over a field, `with`
#   on a field); under --no-gc a premature release shows as a `__del__` logged before the call that still uses it
# exercises: 04-compiler-internals/store-effects.md, 03-semantics/control-flow.md, 01-type-system/memory-model.md

from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, final
from test_registry import ITestRegistry
from natpy import __emit_cpp__, value_type

_log: list[str] = []


def _force_collect() -> None:
    # The default (SGCL) backend finalizes later, off-thread; a blocking collection makes `__del__` observable.
    # No-op under --no-gc, where a release that reaches zero finalizes on the spot.
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


def _died_after(event: str, tag: str) -> bool:
    # The object `tag` is finalized (once) and only after `event` was logged: it outlived the call using it.
    _force_collect()
    dead = "del " + tag
    return _log.count(dead) == 1 and event in _log and _log.index(event) < _log.index(dead)


@value_type
@dataclass
class Vec:
    x: int
    y: int

    def dot_after(self, other: Vec, after: str) -> int:
        _log.append(after)
        return self.x * other.x + self.y * other.y


class Part:
    tag: str
    pos: Vec

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.pos = Vec(len(tag), 2)

    def __del__(self) -> None:
        _log.append("del " + self.tag)

    def merge(self, other: Part) -> str:
        _log.append("merge " + other.tag)
        return self.tag + "<" + other.tag

    def replace_in(self, h: Holder) -> str:
        h.part = Part("r" + self.tag)      # drops the holder's handle to `self`
        _log.append("replaced " + self.tag)
        return "replaced " + self.tag

    def __add__(self, h: Holder) -> str:
        h.part = Part("a" + self.tag)
        _log.append("add " + self.tag)
        return self.tag + "+"

    def __str__(self) -> str:
        _registry[0].part = Part("s" + self.tag)
        _log.append("str " + self.tag)
        return "<" + self.tag + ">"

    @property
    def label(self) -> str:
        _registry[0].part = Part("l" + self.tag)
        _log.append("label " + self.tag)
        return "label:" + self.tag

    @property
    def note(self) -> str:
        return self.tag

    @note.setter
    def note(self, value: str) -> None:
        _log.append("note " + self.tag + "=" + value)
        self.tag = value


class Inner:
    part: Part

    def __init__(self, tag: str) -> None:
        self.part = Part(tag)


class Holder:
    part: Part
    inner: Inner
    items: list[Part]

    def __init__(self, tag: str) -> None:
        self.part = Part(tag)
        self.inner = Inner(tag + "n")
        self.items = [Part(tag + "i")]

    def take(self, b: Part) -> Part:
        self.part = b
        return b

    def new_inner(self, tag: str) -> Part:
        self.inner = Inner(tag)
        return self.inner.part

    def reset_items(self, tag: str) -> Part:
        self.items = [Part(tag)]
        return self.items[0]

    def merge_own(self, b: Part) -> str:
        return self.part.merge(self.take(b))      # the receiver is this object's own field


@final
class Gem:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        _log.append("del " + self.tag)

    def span(self, n: int) -> str:
        _log.append("span " + self.tag + str(n))
        return self.tag * n


@final
class Rig:
    gem: Gem

    def __init__(self, tag: str) -> None:
        self.gem = Gem(tag)

    def count(self) -> int:       # stores nothing: the analysis does not pin `self.gem` next to it
        return len(self.gem.tag) + 1

    def swap(self, g: Gem) -> int:     # replaces the field the receiver was read from
        self.gem = g
        return 2

    def span_after_count(self) -> str:
        return self.gem.span(self.count())

    def span_after_swap(self, g: Gem) -> str:
        return self.gem.span(self.swap(g))

    def span_after_swap_kw(self, g: Gem) -> str:
        return self.gem.span(n=self.swap(g))


class Base:
    def poke(self, h: BaseHolder) -> str:
        return "base"


class Replacer(Base):
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        _log.append("del " + self.tag)

    def poke(self, h: BaseHolder) -> str:     # an override the call through `Base` cannot see statically
        h.base = Base()
        _log.append("poke " + self.tag)
        return "poked " + self.tag


class BaseHolder:
    base: Base

    def __init__(self, b: Base) -> None:
        self.base = b


_registry: list[Holder] = []
_current: Part = Part("g0")


def rebind_current(tag: str) -> Part:
    global _current
    _current = Part(tag)
    return _current


class Globalist:
    def rebind_self(self) -> str:
        global _current
        _current = Part("gm")
        _log.append("rebound")
        return "done"


def same_len(a: Part, b: Part) -> int:      # only reads its parameters: borrowed `Part*`
    _log.append("same_len " + a.tag)
    return len(a.tag) + len(b.tag)


def replace_then_read(p: Part, h: Holder) -> str:   # borrowed `p`, read after the holder dropped it
    h.part = Part("z")
    _log.append("replace_then_read " + p.tag)
    return p.tag


def tag_of(p: Part) -> str:
    return p.tag


class Hook:
    on_done: Callable[[], str]

    def __init__(self) -> None:
        self.on_done = _idle


def _idle() -> str:
    return "idle"


def arm(h: Hook, p: Part) -> None:
    def fire() -> str:
        h.on_done = _idle                  # drops the closure that is running, and the `p` it captured
        _log.append("fire " + p.tag)
        return "fired " + p.tag
    h.on_done = fire


_handler: Callable[[], str] = _idle


def install(p: Part) -> None:
    def run() -> str:
        global _handler
        _handler = _idle
        _log.append("run " + p.tag)
        return "ran " + p.tag
    global _handler
    _handler = run


# ---- tests ----

def test_receiver_released_by_its_arguments() -> None:
    _log.clear()
    h = Holder("p1")
    assert h.part.merge(h.take(Part("b1"))) == "p1<b1"
    assert _died_after("merge b1", "p1")
    assert h.part.tag == "b1"
    h2 = Holder("p2")
    assert h2.merge_own(Part("b2")) == "p2<b2"
    assert _died_after("merge b2", "p2")


def test_hoisted_operands_follow_the_analysis() -> None:
    # An argument with effects hoists the receiver read into a local (control-flow.md §5). That local retains the
    # field's object when an argument may replace the field, and only borrows it when nothing does: both run on the
    # object the field named before the arguments ran, which stays alive until the call has returned.
    _log.clear()
    r = Rig("ab")
    assert r.span_after_count() == "ababab"
    assert "span ab3" in _log and "del ab" not in _log
    assert r.span_after_swap(Gem("cd")) == "abab"
    assert _died_after("span ab2", "ab")
    assert r.gem.tag == "cd"
    _log.clear()
    assert r.span_after_swap_kw(Gem("ef")) == "cdcd"
    assert _died_after("span cd2", "cd")
    assert r.span_after_count() == "efefef"


def test_receiver_released_by_the_call() -> None:
    _log.clear()
    h = Holder("p3")
    assert h.part.replace_in(h) == "replaced p3"
    assert _died_after("replaced p3", "p3")
    assert h.part.tag == "rp3"
    bh = BaseHolder(Replacer("o1"))
    assert bh.base.poke(bh) == "poked o1"
    assert _died_after("poke o1", "o1")
    assert bh.base.poke(bh) == "base"


def test_chained_receiver() -> None:
    _log.clear()
    h = Holder("c1")
    assert h.inner.part.merge(Part("m1")) == "c1n<m1"
    assert h.inner.part.merge(h.new_inner("c2")) == "c1n<c2"
    assert _died_after("merge c2", "c1n")
    assert h.inner.part.pos.dot_after(Vec(1, 1), "dot") == 4
    assert h.inner.part.pos.dot_after(Vec(1, 1), h.new_inner("c33").tag) == 4   # runs on the old `c2` pos


def test_module_global_receiver() -> None:
    _log.clear()
    assert _current.merge(rebind_current("g1")) == "g0<g1"
    assert _died_after("merge g1", "g0")
    assert Globalist().rebind_self() == "done"
    _log.clear()
    rebind_current("g2")
    assert _current.replace_in(Holder("unused")) == "replaced g2"
    assert _current.merge(Part("g3")) == "g2<g3"


def test_borrowed_argument_from_a_field() -> None:
    _log.clear()
    h = Holder("f1")
    assert same_len(h.part, h.take(Part("b3"))) == 4
    # Arguments run in the C++ compiler's order (control-flow.md §5): left to right `same_len` reads f1, which then
    # outlives the call; right to left (MSVC) `take` replaces f1 first and `same_len` reads b3 -- memory-safe either way.
    assert _died_after("same_len f1", "f1") or ("same_len b3" in _log and _log.count("del f1") == 1)
    h2 = Holder("f2")
    assert replace_then_read(h2.part, h2) == "f2"
    assert _died_after("replace_then_read f2", "f2")


def test_dunders_and_properties_on_a_field() -> None:
    _log.clear()
    h = Holder("d1")
    _registry.clear()
    _registry.append(h)
    assert h.part + h == "d1+"
    assert _died_after("add d1", "d1")
    assert str(h.part) == "<ad1>"
    assert _died_after("str ad1", "ad1")
    assert h.part.label == "label:sad1"
    assert _died_after("label sad1", "sad1")
    _registry.clear()


def test_stores_whose_value_replaces_the_receiver() -> None:
    _log.clear()
    h = Holder("s1")
    h.items[0] = h.reset_items("s2")        # Python: the value first, then `h.items` (the new list)
    assert len(h.items) == 1 and h.items[0].tag == "s2"
    h2 = Holder("n1")
    h2.part.note = h2.take(Part("n2")).tag  # the value first: the setter runs on the new part
    assert h2.part.tag == "n2"
    assert "note n2=n2" in _log


def test_augmented_global_receiver() -> None:
    _log.clear()
    rebind_current("u1")
    keep = [_current]
    _current.tag += rebind_current("u2").tag   # stores into the object `_current` named first
    assert keep[0].tag == "u1u2" and _current.tag == "u2"
    _current.tag += rebind_current("u3").tag   # nothing else holds the old `u2` this time
    assert _current.tag == "u3"
    _force_collect()
    assert _log.count("del u2u3") == 1          # the store went to the old object, released after it


def test_already_safe_neighbours() -> None:
    _log.clear()
    h = Holder("k1")
    # A subscript receiver is an owning handle already.
    assert h.items[0].merge(h.reset_items("k2")) == "k1i<k2"
    assert _died_after("merge k2", "k1i")
    # `for` over a field iterates the list the loop started with.
    h.items = [Part("e1"), Part("e2")]
    seen: list[str] = []
    for p in h.items:
        seen.append(p.tag)
        h.items = []
    assert seen == ["e1", "e2"]
    # Reading a field into a local first.
    h3 = Holder("k3")
    p3 = h3.part
    assert p3.merge(h3.take(Part("k4"))) == "k3<k4"
    del p3
    assert tag_of(h3.part) == "k4"


def test_callable_replaced_while_it_runs() -> None:
    _log.clear()
    h = Hook()
    arm(h, Part("h1"))
    assert h.on_done() == "fired h1"
    assert _died_after("fire h1", "h1")
    assert h.on_done() == "idle"
    install(Part("h2"))
    assert _handler() == "ran h2"
    assert _died_after("run h2", "h2")
    assert _handler() == "idle"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_receiver_released_by_its_arguments,
                             test_receiver_released_by_its_arguments.__name__)
    registry.add_test_method(test_hoisted_operands_follow_the_analysis,
                             test_hoisted_operands_follow_the_analysis.__name__)
    registry.add_test_method(test_receiver_released_by_the_call, test_receiver_released_by_the_call.__name__)
    registry.add_test_method(test_chained_receiver, test_chained_receiver.__name__)
    registry.add_test_method(test_module_global_receiver, test_module_global_receiver.__name__)
    registry.add_test_method(test_borrowed_argument_from_a_field, test_borrowed_argument_from_a_field.__name__)
    registry.add_test_method(test_dunders_and_properties_on_a_field,
                             test_dunders_and_properties_on_a_field.__name__)
    registry.add_test_method(test_stores_whose_value_replaces_the_receiver,
                             test_stores_whose_value_replaces_the_receiver.__name__)
    registry.add_test_method(test_augmented_global_receiver, test_augmented_global_receiver.__name__)
    registry.add_test_method(test_already_safe_neighbours, test_already_safe_neighbours.__name__)
    registry.add_test_method(test_callable_replaced_while_it_runs, test_callable_replaced_while_it_runs.__name__)
