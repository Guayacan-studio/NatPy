# Field-heavy micro-benchmark for the store-effects pass (docs/04-compiler-internals/store-effects.md).
#
# The loop is the shape of an engine's update: method calls on `@final` fields, list appends and clears, a
# `@value_type` field's math, a dict lookup, iteration over a field. None of it can replace the fields it reads, so
# the pass leaves every receiver raw. bench/run_store_effects_ab.sh builds it three ways -- the analysis as shipped,
# every candidate read pinned (`NATPY_STORE_EFFECTS_AB=all`, what retaining every field receiver would cost) and no
# pins at all (`NATPY_STORE_EFFECTS_AB=none`, the code before the pass) -- and times each.
from __future__ import annotations
from dataclasses import dataclass
from typing import final
from natpy import value_type


@value_type
@dataclass
class Vec2:
    x: float
    y: float

    def add(self, o: Vec2) -> Vec2:
        return Vec2(self.x + o.x, self.y + o.y)

    def length2(self) -> float:
        return self.x * self.x + self.y * self.y


@final
class Body:
    pos: Vec2
    vel: Vec2
    name: str
    hits: int

    def __init__(self, name: str, vx: float) -> None:
        self.pos = Vec2(0.0, 0.0)
        self.vel = Vec2(vx, 1.0)
        self.name = name
        self.hits = 0

    def step(self, dt: float) -> None:
        self.pos = self.pos.add(Vec2(self.vel.x * dt, self.vel.y * dt))

    def touch(self) -> int:
        self.hits += 1
        return self.hits


@final
class Batch:
    drawn: list[Body]
    count: int

    def __init__(self) -> None:
        self.drawn = []
        self.count = 0

    def draw(self, b: Body) -> None:
        self.drawn.append(b)
        self.count += 1

    def flush(self) -> int:
        n = len(self.drawn)
        self.drawn.clear()
        return n


@final
class World:
    hero: Body
    bodies: list[Body]
    by_name: dict[str, Body]
    batch: Batch
    ticks: int

    def __init__(self, n: int) -> None:
        self.hero = Body("hero", 2.0)
        self.bodies = []
        self.by_name = {}
        self.batch = Batch()
        self.ticks = 0
        i = 0
        while i < n:
            b = Body("b" + str(i), float(i))
            self.bodies.append(b)
            self.by_name[b.name] = b
            i += 1

    def update(self, dt: float) -> float:
        self.ticks += 1
        self.hero.step(dt)
        self.hero.touch()
        total = self.hero.pos.length2()
        for b in self.bodies:
            b.step(dt)
            self.batch.draw(b)
            self.batch.draw(self.hero)
            total += b.pos.length2() + self.hero.vel.length2()
        found = self.by_name.get(self.hero.name)
        if found is not None:
            total += 1.0
        total += float(self.batch.flush())
        return total


def __main__() -> int:
    w = World(64)
    checksum = 0.0
    frame = 0
    while frame < 20000:
        checksum += w.update(0.001)
        frame += 1
    print(int(checksum) % 1000003, w.hero.hits)
    return 0
