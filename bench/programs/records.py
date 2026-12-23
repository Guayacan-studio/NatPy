# Records through comprehensions, any/all/sum/max/join over generator expressions, and sorting.
from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass
class Order:
    id: int
    customer: str
    amount: float
    tags: list[str]
    note: str | None


def orders(n: int) -> list[Order]:
    tags = ["new", "paid", "late", "gift"]
    return [
        Order(i, f"c{i * 7919 % 211}", (i * 37 % 1000) / 10, tags[: i % 5], "x" if i % 3 == 0 else None)
        for i in range(n)
    ]


def report(items: list[Order]) -> str:
    paid = [o for o in items if any(t == "paid" for t in o.tags)]
    by_customer: dict[str, list[Order]] = {}
    for o in paid:
        by_customer.setdefault(o.customer, []).append(o)
    totals = {name: sum(o.amount for o in group) for name, group in by_customer.items()}
    ranking = sorted(totals, key=lambda name: (-totals[name], name))
    noted = sum(1 for o in items if (o.note or "") != "")
    clean = all(o.amount >= 0 for o in items)
    names = {o.customer for o in items if o.amount > 50}
    lines = [f"{name}:{totals[name]:.1f}" for name in ranking[:3]]
    return f"{','.join(lines)} {noted} {clean} {len(names)} {max(o.amount for o in paid):.1f}"


def run(rounds: int) -> str:
    items = orders(20000)
    out = ""
    for _ in range(rounds):
        out = report(items)
    return out


def __main__() -> int:
    start = time.perf_counter()
    result = run(40)
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
