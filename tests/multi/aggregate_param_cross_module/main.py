from __future__ import annotations

import geometry
from geometry import Meter, Span, Triangle, Vec, move_origin_then_read, perimeter_x, widen


class BiasedMeter(Meter):
    def measure(self, v: Vec, s: Span) -> float:
        v = Vec(v.x + 100.0, v.y, v.z)
        return v.x + float(s[0])


class Mesh:
    # An imported alias whose tuple holds @value_types, in a field, a container and a nullable slot: each
    # element stays the bare struct (`std::tuple<Vec, Vec, Vec>`), never a `Ref<Vec>`.
    first: Triangle
    all: list[Triangle]
    spare: Triangle | None

    def __init__(self, first: Triangle) -> None:
        self.first = first
        self.all = [first]
        self.spare = None


def mesh_x(tris: list[Triangle]) -> float:
    total = 0.0
    for t in tris:
        a, b, c = t
        total += a.x + b.x + c.x
    return total


def __main__() -> int:
    tri: Triangle = (Vec(1.0, 0.0, 0.0), Vec(2.0, 0.0, 0.0), Vec(3.0, 0.0, 0.0))
    other: Triangle = tri
    maybe: Triangle | None = None
    if other[0].x > 0.0:
        maybe = other
    mesh = Mesh(tri)
    mesh.all.append((Vec(10.0, 0.0, 0.0), Vec(0.0, 0.0, 0.0), Vec(0.0, 0.0, 0.0)))
    mesh.spare = maybe
    by_name: dict[str, Triangle] = {"t": tri}
    if maybe is not None and mesh.spare is not None:
        print(maybe[2].x + mesh.spare[1].x, mesh_x(mesh.all), by_name["t"][0].x + mesh.first[2].x)
    m: Meter = BiasedMeter()
    first = perimeter_x(tri)
    second = move_origin_then_read(geometry.ORIGIN)
    third = m.measure(Vec(1.0, 0.0, 0.0), (0, 0))
    fourth = Meter().measure(Vec(4.0, 0.0, 0.0), (1, 9))
    print(first, second, third, fourth)
    span: Span = (4, 3)
    wide = widen(span)
    print(span[0], wide, int(geometry.ORIGIN.x) // 50)
    return 0
