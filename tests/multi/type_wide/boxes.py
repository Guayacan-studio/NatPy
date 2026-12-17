# `type_wide`: the generic-class module, used from several modules. `Box[T]`
# exposes its single type parameter as a `value` field plus get/set methods,
# and `make_box[T]` is a PEP 695 generic free function producing a concrete
# instantiation. The module's `__module__` for generic/other classes here is
# `"boxes"` under both CPython and NatPy.
from __future__ import annotations


class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value

    def set(self, value: T) -> None:
        self.value = value


# `Crate[T]` is a generic class carrying a *property* whose value type is the
# class's own type parameter `T` -- the cross-module twin of the single-file
# `property_generic_generic` case. Instance read/write round-trips the
# concrete T through the generic getter/setter.
class Crate[T]:
    _item: T

    def __init__(self, item: T) -> None:
        self._item = item

    @property
    def item(self) -> T:
        return self._item

    @item.setter
    def item(self, item: T) -> None:
        self._item = item


# `Tagged[T]` is a generic base class with a (non-generic-valued) `str`
# property, plus two generic subclasses: one that inherits the property
# unchanged and one that overrides its getter + setter. Together they exercise
# generic classes whose properties are inherited and overridden.
class Tagged[T]:
    _value: T
    _tag: str

    def __init__(self, value: T) -> None:
        self._value = value
        self._tag = "generic"

    @property
    def tag(self) -> str:
        return self._tag

    @tag.setter
    def tag(self, s: str) -> None:
        self._tag = s


class InheritedTagged[T](Tagged[T]):
    # NatPy doesn't synthesize an inherited constructor (see the natpy
    # generics_inheritance case), so the subclass spells __init__ explicitly.
    def __init__(self, value: T) -> None:
        super().__init__(value)


class OverriddenTagged[T](Tagged[T]):
    def __init__(self, value: T) -> None:
        super().__init__(value)

    @property
    def tag(self) -> str:
        return self._tag + "!sub"

    @tag.setter
    def tag(self, s: str) -> None:
        self._tag = s + "~"


# `GenShape[T]` / `GenCollider[T]` / `GenCircle[T]`: a 3-level *generic* class
# hierarchy mirroring the non-generic Shape <- Collider <- Circle, so the same
# virtual-dispatch + property battery runs against a generic base chain. `T`
# is carried as a typed `payload` field with a getter (so the classes stay
# genuinely generic) while property values / virtual-method returns stay
# oracle-friendly (`str` / `float`).
class GenShape[T]:
    _gname: str

    def __init__(self) -> None:
        self._gname = "gen-shape"

    @property
    def gname(self) -> str:
        return self._gname

    @gname.setter
    def gname(self, value: str) -> None:
        self._gname = value

    def magnitude(self) -> float:
        return 0.0


class GenCollider[T](GenShape[T]):
    _gc: int

    def __init__(self) -> None:
        super().__init__()
        self._gc = 0

    @property
    def collisions(self) -> int:
        return self._gc

    @collisions.setter
    def collisions(self, value: int) -> None:
        self._gc = value

    def perimeter(self) -> float:
        return 0.0


class GenCircle[T](GenCollider[T]):
    radius: float
    _payload: T

    def __init__(self, radius: float, payload: T) -> None:
        super().__init__()
        self.radius = radius
        self._payload = payload

    @property
    def gname(self) -> str:
        return "shape:" + self._gname

    @gname.setter
    def gname(self, value: str) -> None:
        self._gname = value

    @property
    def diameter(self) -> float:
        return 2.0 * self.radius

    @diameter.setter
    def diameter(self, value: float) -> None:
        self.radius = value / 2.0

    def magnitude(self) -> float:
        return 3.0 * self.radius * self.radius

    def perimeter(self) -> float:
        return 6.0 * self.radius

    def payload(self) -> T:
        return self._payload


def make_box[T](value: T) -> Box[T]:
    return Box(value)
