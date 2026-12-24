# Linked structures: nullable links narrowed and handed on, subclasses upcast, generators yielding objects.
from __future__ import annotations

import time
from collections.abc import Iterator


class Shape:
    def area(self) -> float:
        return 0.0


class Square(Shape):
    side: float

    def __init__(self, side: float) -> None:
        self.side = side

    def area(self) -> float:
        return self.side * self.side


class Circle(Shape):
    r: float

    def __init__(self, r: float) -> None:
        self.r = r

    def area(self) -> float:
        return 3.0 * self.r * self.r


def make_shape(i: int) -> Shape:
    if i % 2 == 0:
        s = Square(float(i % 10))
        return s
    c = Circle(float(i % 5))
    return c


class Node:
    shape: Shape
    next: Node | None

    def __init__(self, shape: Shape) -> None:
        self.shape = shape
        self.next = None


class Chain:
    head: Node | None
    tail: Node | None
    size: int

    def __init__(self) -> None:
        self.head = None
        self.tail = None
        self.size = 0

    def add(self, shape: Shape) -> None:
        n = Node(shape)
        t = self.tail
        if t is None:
            self.head = n
        else:
            t.next = n
        self.tail = n
        self.size += 1

    def pop(self) -> Node | None:
        n = self.head
        if n is None:
            return None
        self.head = n.next
        if self.head is None:
            self.tail = None
        self.size -= 1
        return n

    def nodes(self) -> Iterator[Node]:
        cur = self.head
        while cur is not None:
            yield cur
            cur = cur.next


def first(c: Chain) -> Node:
    n = c.pop()
    if n is None:
        raise ValueError("empty")
    return n


def shapes(n: int) -> list[Shape]:
    out: list[Shape] = []
    for i in range(n):
        out.append(make_shape(i))
    return list(sorted(out, key=lambda s: s.area()))


def insert(root: Tree | None, key: int) -> Tree:
    if root is None:
        return Tree(key)
    if key < root.key:
        root.left = insert(root.left, key)
    else:
        root.right = insert(root.right, key)
    return root


class Tree:
    key: int
    left: Tree | None
    right: Tree | None

    def __init__(self, key: int) -> None:
        self.key = key
        self.left = None
        self.right = None


def total(t: Tree | None) -> int:
    if t is None:
        return 0
    return t.key + total(t.left) + total(t.right)


def __main__() -> int:
    start = time.perf_counter()
    acc = 0.0
    for r in range(1000):
        c = Chain()
        for i in range(100):
            c.add(make_shape(i + r))
        for n in c.nodes():
            acc += n.shape.area()
        while c.size > 0:
            acc += first(c).shape.area()
        root: Tree | None = None
        x = r
        for i in range(100):
            x = (x * 1103515245 + 12345) % 2147483648
            root = insert(root, x % 1000)
        acc += float(total(root))
    acc += sum([s.area() for s in shapes(1000)])
    spent = time.perf_counter() - start
    print(f"{acc:.3f}")
    print(f"seconds {spent:.4f}")
    return 0
