# Small immutable vectors created by operators, behind an abstract shape.
from __future__ import annotations

import math
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Vec:
    x: float
    y: float
    z: float

    def __add__(self, o: Vec) -> Vec:
        return Vec(self.x + o.x, self.y + o.y, self.z + o.z)

    def __sub__(self, o: Vec) -> Vec:
        return Vec(self.x - o.x, self.y - o.y, self.z - o.z)

    def scale(self, k: float) -> Vec:
        return Vec(self.x * k, self.y * k, self.z * k)

    def dot(self, o: Vec) -> float:
        return self.x * o.x + self.y * o.y + self.z * o.z


class Shape:
    def hit(self, origin: Vec, direction: Vec) -> float | None:
        raise NotImplementedError

    def normal(self, at: Vec) -> Vec:
        raise NotImplementedError


class Sphere(Shape):
    centre: Vec
    radius: float

    def __init__(self, centre: Vec, radius: float) -> None:
        self.centre = centre
        self.radius = radius

    def hit(self, origin: Vec, direction: Vec) -> float | None:
        to = self.centre - origin
        along = to.dot(direction)
        d2 = to.dot(to) - along * along
        r2 = self.radius * self.radius
        if d2 > r2:
            return None
        t = along - math.sqrt(r2 - d2)
        return t if t > 1e-4 else None

    def normal(self, at: Vec) -> Vec:
        return (at - self.centre).scale(1.0 / self.radius)


class Floor(Shape):
    def hit(self, origin: Vec, direction: Vec) -> float | None:
        if direction.y >= -1e-6:
            return None
        return -(origin.y + 1.0) / direction.y

    def normal(self, at: Vec) -> Vec:
        return Vec(0.0, 1.0, 0.0)


def shade(shapes: list[Shape], origin: Vec, direction: Vec, depth: int) -> float:
    nearest: Shape | None = None
    distance = 1e30
    for shape in shapes:
        t = shape.hit(origin, direction)
        if t is not None and t < distance:
            distance = t
            nearest = shape
    if nearest is None:
        return 0.2
    at = origin + direction.scale(distance)
    normal = nearest.normal(at)
    light = max(0.0, normal.dot(Vec(0.577, 0.577, -0.577)))
    if depth == 0:
        return light
    mirrored = direction - normal.scale(2.0 * direction.dot(normal))
    return light * 0.7 + 0.3 * shade(shapes, at, mirrored, depth - 1)


def run(size: int) -> str:
    shapes: list[Shape] = [Sphere(Vec(i - 2.0, 0.0, 5.0 + i % 2), 0.8) for i in range(5)]
    shapes.append(Floor())
    origin = Vec(0.0, 0.0, 0.0)
    total = 0.0
    for py in range(size):
        for px in range(size):
            d = Vec((px - size / 2) / size, (size / 2 - py) / size, 1.0)
            total += shade(shapes, origin, d.scale(1.0 / math.sqrt(d.dot(d))), 2)
    return f"{total:.4f}"


def __main__() -> int:
    start = time.perf_counter()
    result = run(250)
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
