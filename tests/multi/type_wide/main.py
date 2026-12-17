# `type_wide` entry module: exercises the `type`/class surface end-to-end
# across several modules -- cross-module generics, a 3-level cross-module
# class hierarchy with virtual overrides and upcasting, properties at each
# inheritance level (including getter/setter dispatch through a middle-class
# reference and its descriptor, and generic-class properties that are
# inherited / overridden), `__name__`/`__module__`, `type(x)`/`x.__class__`,
# class-name-as-value, and a transitive reachability chain
# main -> {leaf, middle, base} -> {limits}.
#
# NOTE on generic type values: this is a differential fixture (the CPython
# oracle must agree), and CPython's generics are erasure-based `GenericAlias`
# objects -- `type(Box(5)) == Box[int]` is False under the oracle, and a bare
# subscripted generic is not a resolvable value expression under NatPy either.
# So cross-module generics are exercised through instance values and a generic
# function; the non-generic classes below carry the full `type` surface checks.
from __future__ import annotations
from typing import cast
from base import Shape
from middle import Collider
from leaf import Circle
from boxes import (
    Box,
    make_box,
    Crate,
    Tagged,
    InheritedTagged,
    OverriddenTagged,
    GenShape,
    GenCollider,
    GenCircle,
)

# --- 3-level cross-module inheritance: Shape <- Collider <- Circle ---
c: Circle = Circle(2.0)

c2: Circle = Circle(3.0)

def __main__() -> int:
    # type(x) / x.__class__ resolve to the leaf class and agree across instances.
    assert type(c) == Circle
    assert c.__class__ == Circle
    assert type(c) == type(c2)
    assert c.__class__ == c2.__class__

    # Virtual dispatch through upcasted base references (vtable) -- the dynamic
    # type observed via type()/__class__ stays the concrete Circle.
    mid: Collider = c
    up: Shape = c
    assert mid.area() == 12.0       # Circle.area through the middle reference
    assert mid.perimeter() == 12.0  # Circle.perimeter through the middle reference
    assert up.area() == 12.0        # Circle.area through the Shape reference
    assert type(up) == Circle
    assert up.__class__ == Circle

    # The three inherited levels are all real classes/instances.
    assert isinstance(c, Circle)
    assert isinstance(c, Collider)
    assert isinstance(c, Shape)

    # Reachability: Circle.area() calls `circle_area` from `limits`, which main
    # never imports directly -- proving the transitive import/init chain ran.
    assert c.area() == 12.0

    # --- __name__ / __module__ on the class and on instances (submodule classes) ---
    # Note: CPython does NOT resolve `instance.__name__` (AttributeError), only
    # `instance.__module__` falls through to the class -- so `__name__` is checked
    # on the class / type(c), and `__module__` on both class and instance.
    assert Circle.__name__ == "Circle"
    assert type(c).__name__ == "Circle"
    assert Circle.__module__ == "leaf"
    assert type(c).__module__ == "leaf"
    assert c.__module__ == "leaf"
    assert Collider.__module__ == "middle"
    assert Shape.__module__ == "base"

    # --- class-name-as-value for non-generic classes ---
    k = Circle
    assert k == Circle
    assert k.__name__ == "Circle"
    t: type = Circle
    assert t == Circle
    assert t.__name__ == "Circle"
    assert Circle == Circle
    assert Circle != Shape
    assert Collider != Shape

    # --- properties at each inheritance level ---
    # (1) leaf's own property (read + write).
    assert c.diameter == 4.0
    c.diameter = 10.0
    assert c.radius == 5.0
    assert c.diameter == 10.0
    # (2) base's `name` property, overridden in the leaf (getter + setter).
    assert c.name == "shape:shape"   # base init gives _name == "shape"
    c.name = "renamed"
    assert c.name == "shape:renamed"
    # (3) middle's `collisions` property, inherited unchanged by the leaf.
    assert c.collisions == 0
    c.collisions = 7
    assert c.collisions == 7
    # Class-attribute descriptor reads are non-null at each level.
    assert Shape.name is not None
    assert Collider.collisions is not None
    assert Circle.name is not None
    assert Circle.diameter is not None

    # --- cross-module generics ---
    bi: Box[int] = Box(5)
    assert bi.get() == 5
    bi.set(6)
    assert bi.value == 6
    # A generic free function from another module, producing a concrete instance.
    bs: Box[str] = make_box("hi")
    assert bs.get() == "hi"

    # --- cross-module generic class with a property (value type == type param) ---
    ci: Crate[int] = Crate(1)
    assert ci.item == 1
    ci.item = 9
    assert ci.item == 9
    assert ci._item == 9
    cs: Crate[str] = Crate("a")
    assert cs.item == "a"
    cs.item = "z"
    assert cs.item == "z"

    # --- generic class with a property, inherited unchanged and overridden ---
    # Base owns the property; read/write on a generic base instance.
    tg: Tagged[int] = Tagged(3)
    assert tg.tag == "generic"
    tg.tag = "renamed"
    assert tg.tag == "renamed"
    assert tg._value == 3

    # Subclass that declares no property of its own: inherits base's getter/setter.
    it: InheritedTagged[str] = InheritedTagged("x")
    assert it.tag == "generic"
    it.tag = "inherited"
    assert it.tag == "inherited"

    # Subclass that overrides both getter and setter.
    ov: OverriddenTagged[str] = OverriddenTagged("x")
    assert ov.tag == "generic!sub"   # override getter appends "!sub"
    ov.tag = "hi"                    # override setter stores "hi~"
    assert ov.tag == "hi~!sub"

    # Virtual dispatch of the overridden generic property through a generic-base
    # reference: the getter/setter are virtual members, so the base ref routes to
    # the subclass overrides.
    gref: Tagged[str] = ov
    assert gref.tag == "hi~!sub"
    gref.tag = "boo"                 # virtual setter stores "boo~"
    assert gref.tag == "boo~!sub"    # virtual getter appends "!sub"
    assert ov.tag == "boo~!sub"
    assert ov._tag == "boo~"

    # --- property getter/setter virtual dispatch through a middle-class ref and
    #     the leaf descriptor, ensuring the leaf override runs via the vtable ---
    # `name` is declared in base, overridden in leaf; `area`/`perimeter` are
    # virtual methods overridden in leaf. Accessing `name` through a Collider
    # (middle) reference must still resolve to the *leaf's* getter/setter via the
    # vtable.
    fresh: Circle = Circle(2.0)
    midname: Collider = fresh
    assert midname.name == "shape:shape"     # leaf getter through middle reference
    midname.name = "via-mid"                 # leaf setter through middle reference
    assert midname.name == "shape:via-mid"
    # Descriptor access (the synthesized `__<Class>_prop_name` descriptor's
    # __get__/__set__, which call `instance->__natpy_get_name()` /
    # `__natpy_set_name()` -- virtual members) dispatches to the leaf override.
    assert cast(str, Circle.name.__get__(midname)) == "shape:via-mid"
    Circle.name.__set__(midname, "via-desc")
    assert midname.name == "shape:via-desc"
    # The typed descriptor also exposes NatPy's `fget`/`fset` directly (the
    # `Property[I, V]` abstract methods), which likewise vtable-dispatch to the
    # leaf override -- and because they take the concrete owning type `Circle`,
    # they resolve to the same underlying object as the instance access.
    assert Circle.name.fget(fresh) == "shape:via-desc"
    Circle.name.fset(fresh, "via-fset")
    assert fresh.name == "shape:via-fset"
    # Writing through the *upcasted* middle-class reference mutates the same
    # underlying `fresh` object (it is the same heap object, not a shadow/copy) --
    # the setter skips up to the leaf storage, so `fresh` observes the write.
    midname.name = "via-mid-set"
    assert midname.name == "shape:via-mid-set"
    assert fresh.name == "shape:via-mid-set"    # fresh sees the write through midname
    # The upcasted reference is still the leaf at runtime, so its own virtual
    # methods (not the property) dispatch to the leaf too.
    assert midname.area() == 12.0
    assert midname.perimeter() == 12.0
    assert type(midname) == Circle

    # --- the same virtual-dispatch + property battery, but across the *generic*
    #     3-level chain GenShape[T] <- GenCollider[T] <- GenCircle[T] ---
    # Type-surface checks (type()==, isinstance, __name__/__module__) are omitted
    # for generics because CPython erases them to the (unparameterized) class and
    # the oracle must agree (see the NOTE at the top of this module); the
    # behavioral parts -- virtual dispatch, per-level properties, descriptors and
    # same-object identity through upcasted references -- reproduce identically.
    gc: GenCircle[int] = GenCircle(2.0, 7)
    ggmid: GenCollider[int] = gc     # upcast to the generic middle reference
    ggbase: GenShape[int] = gc       # upcast to the generic base reference

    # Virtual dispatch of the generic-chain methods through upcasted refs.
    assert ggmid.perimeter() == 12.0    # GenCircle.perimeter through middle ref
    assert ggbase.magnitude() == 12.0   # GenCircle.magnitude through base ref
    assert ggmid.magnitude() == 12.0
    assert gc.magnitude() == 12.0
    assert gc.perimeter() == 12.0
    # The generic payload round-trips the concrete T through the leaf reference.
    assert gc.payload() == 7

    # Properties at each generic level: leaf's own (diameter), read + write.
    assert gc.diameter == 4.0
    gc.diameter = 10.0
    assert gc.radius == 5.0
    assert gc.diameter == 10.0
    # base's `gname`, overridden in the generic leaf (getter + setter).
    assert gc.gname == "shape:gen-shape"
    gc.gname = "renamed"
    assert gc.gname == "shape:renamed"
    # middle's `collisions`, inherited unchanged by the generic leaf.
    assert gc.collisions == 0
    gc.collisions = 7
    assert gc.collisions == 7

    # Virtual getter/setter dispatch through the generic middle reference -- the
    # leaf override runs, and it mutates the SAME underlying `gc` object.
    ggmid.gname = "via-generic-mid"
    assert ggmid.gname == "shape:via-generic-mid"
    assert gc.gname == "shape:via-generic-mid"
    assert ggbase.gname == "shape:via-generic-mid"

    # Generic-leaf descriptor access (__get__/__set__) and the typed fget/fset.
    assert cast(str, GenCircle[int].gname.__get__(gc)) == "shape:via-generic-mid"
    GenCircle[int].gname.__set__(gc, "via-desc")
    assert gc.gname == "shape:via-desc"
    assert GenCircle[int].gname.fget(gc) == "shape:via-desc"
    GenCircle[int].gname.fset(gc, "via-fset")
    assert gc.gname == "shape:via-fset"

    # Writing through the upcasted generic *base* reference mutates the same heap
    # object the leaf and middle references see.
    ggbase.gname = "via-generic-base"
    assert gc.gname == "shape:via-generic-base"
    assert ggmid.gname == "shape:via-generic-base"
    assert ggbase.gname == "shape:via-generic-base"
    return 0
