# Object-heavy code in the style of a game: fields read into locals, handles passed on, nullable links, events with destructors.
from __future__ import annotations

import time
from typing import final


@final
class Vec2:
    x: float
    y: float

    def __init__(self, x: float, y: float) -> None:
        self.x = x
        self.y = y


@final
class Body:
    pos: Vec2
    vel: Vec2
    mass: float

    def __init__(self, x: float, y: float, m: float) -> None:
        self.pos = Vec2(x, y)
        self.vel = Vec2(1.0, 0.5)
        self.mass = m

    def push(self, fx: float, fy: float) -> None:
        self.vel.x += fx / self.mass
        self.vel.y += fy / self.mass


@final
class Entity:
    body: Body
    target: Entity | None
    hp: int

    def __init__(self, i: int) -> None:
        self.body = Body(float(i), float(i * 2 % 7), 1.0 + float(i % 3))
        self.target = None
        self.hp = 10

    def step(self, dt: float) -> None:
        body = self.body
        pos = body.pos
        vel = body.vel
        pos.x += vel.x * dt
        pos.y += vel.y * dt
        if pos.x > 100.0:
            pos.x = 0.0
        if pos.y > 100.0:
            pos.y = 0.0

    def chase(self) -> float:
        t = self.target
        if t is None:
            return 0.0
        d = t.body.pos.x - self.body.pos.x
        body = self.body
        body.push(d * 0.001, 0.0)
        return d


class Event:
    who: Entity
    amount: int

    def __init__(self, who: Entity, amount: int) -> None:
        self.who = who
        self.amount = amount

    def __del__(self) -> None:
        pass


class Queue:
    items: list[Event]

    def __init__(self) -> None:
        self.items = []

    def _store(self, e: Event) -> None:
        self.items.append(e)

    def post(self, e: Event) -> None:
        self._store(e)

    def drain(self) -> list[Event]:
        out = self.items
        self.items = []
        return out


class World:
    entities: list[Entity]
    queue: Queue

    def __init__(self, n: int) -> None:
        self.entities = [Entity(i) for i in range(n)]
        self.queue = Queue()
        for i in range(n):
            self.entities[i].target = self.entities[(i * 7 + 3) % n]

    def nearest(self, e: Entity) -> Entity | None:
        best: Entity | None = None
        best_d = 1e18
        for o in self.entities:
            if o is e:
                continue
            d = abs(o.body.pos.x - e.body.pos.x)
            if d < best_d:
                best_d = d
                best = o
        if best is not None:
            return best
        return None

    def emit(self, who: Entity, amount: int) -> None:
        ev = Event(who, amount)
        self.queue.post(ev)

    def apply(self) -> int:
        total = 0
        for ev in self.queue.drain():
            who = ev.who
            who.hp += ev.amount
            total += who.hp
        return total

    def tick(self) -> float:
        acc = 0.0
        for e in self.entities:
            e.step(0.016)
            acc += e.chase()
            n = self.nearest(e)
            if n is not None:
                self.emit(n, 1 if n.hp < 20 else -1)
        return acc + float(self.apply())


def __main__() -> int:
    start = time.perf_counter()
    w = World(60)
    acc = 0.0
    for _ in range(1000):
        acc += w.tick()
    spent = time.perf_counter() - start
    print(f"{acc:.6f}")
    print(f"seconds {spent:.4f}")
    return 0
