# natpy-test: kind=native-only expect=run
# summary: C-layout records -- a @value_type over cython.* fields measured with
#   cython.sizeof(T) / cython.offsetof(T, "field") (a plain class, an escaped
#   field name, generic instantiations with one and two type arguments, a
#   field-less @value_type base, a value type embedding a field-split one),
#   sizeof of native/builtin/pointer/container/tuple types and of a type alias,
#   records stored contiguously in a libcpp vector and in a list (read back
#   through list.buffer_info()), and cython.size_t printed and converted through
#   int()/float() (OverflowError past int64). Not CPython-importable (cython.*
#   has no real-Python meaning).
# exercises: 01-type-system/primitives.md, 01-type-system/value-vs-reference.md

from dataclasses import dataclass

import cython
from cython import offsetof, sizeof
from cython.libc.stdint import uint16_t, uint32_t, uint64_t
from cython.libcpp import vector
from natpy import value_type


@dataclass(frozen=True)
@value_type
class GpuLight:
    position_x: cython.float
    position_y: cython.float
    position_z: cython.float
    range: cython.float
    color: uint32_t
    _leave: uint32_t


@dataclass(frozen=True)
@value_type
class Pair[T]:
    first: T
    second: T


@dataclass(frozen=True)
@value_type
class KeyValue[K, V]:
    key: K
    value: V


@dataclass(frozen=True)
@value_type
class Marker:
    pass


@dataclass(frozen=True)
@value_type
class Tagged(Marker):
    tag: uint16_t
    weight: cython.double


@dataclass(frozen=True)
@value_type
class Vec2:
    x: cython.float
    y: cython.float


@dataclass(frozen=True)
@value_type
class Vec3(Vec2):
    z: cython.float


@dataclass(frozen=True)
@value_type
class Particle:
    position: Vec3
    age: cython.float


type LightAlias = GpuLight


def light(i: int) -> GpuLight:
    return GpuLight(1.0, 2.0, 3.0, 4.0, i, i + 1)


def __main__() -> int:
    assert cython.sizeof(GpuLight) == 24
    assert cython.offsetof(GpuLight, "position_x") == 0
    assert cython.offsetof(GpuLight, "position_z") == 8
    assert cython.offsetof(GpuLight, "range") == 12
    assert cython.offsetof(GpuLight, "color") == 16
    assert cython.offsetof(GpuLight, "_leave") == 20

    one: GpuLight = light(7)
    assert cython.sizeof(one) == cython.sizeof(GpuLight)

    assert cython.sizeof(Pair[cython.double]) == 16
    assert cython.offsetof(Pair[cython.double], "second") == 8
    assert offsetof(Pair[uint16_t], "second") == 2
    assert offsetof(KeyValue[uint32_t, cython.double], "value") == 8
    assert sizeof(KeyValue[uint32_t, cython.double]) == 16

    assert offsetof(Tagged, "tag") == 0
    assert offsetof(Tagged, "weight") == 8

    lights: vector[GpuLight] = vector[GpuLight]()
    lights.push_back(light(1))
    lights.push_back(light(2))
    assert lights.size() == 2
    assert lights[1].color == 2
    assert lights[1]._leave == 3

    assert cython.sizeof(cython.double) == 8
    assert cython.sizeof(cython.char) == 1
    assert cython.sizeof(uint64_t) == 8
    assert cython.sizeof(int) == 8
    assert cython.sizeof(float) == 8
    assert cython.sizeof(cython.pointer[GpuLight]) == cython.sizeof(cython.pointer[cython.char])
    assert cython.sizeof(tuple[cython.float, cython.float]) == 8
    assert cython.sizeof(vector[GpuLight]) == cython.sizeof(vector[cython.int])
    assert cython.sizeof(LightAlias) == 24
    wide: cython.double = 1.5
    assert cython.sizeof(wide) == 8
    assert cython.sizeof(Particle) == 16

    table: list[GpuLight] = [light(1), light(2), light(3)]
    info: tuple[int, int] = table.buffer_info()
    assert info[0] != 0
    assert info[1] == 3
    flags: list[bool] = [True]
    try:
        flags.buffer_info()
        assert False
    except TypeError:
        pass

    big: cython.ulonglong = cython.cast(cython.ulonglong, -1)
    try:
        int(big)
        assert False
    except OverflowError:
        pass
    small: cython.ulonglong = 42
    assert int(small) == 42

    color_offset: int = int(cython.offsetof(GpuLight, "color"))
    assert color_offset == 16
    stride: float = float(cython.sizeof(GpuLight))
    assert stride == 24.0
    print(cython.sizeof(GpuLight), cython.offsetof(GpuLight, "range"))
    return 0
