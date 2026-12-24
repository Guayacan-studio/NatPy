# JSON text to values and back.
from __future__ import annotations

import json
import time


def document(n: int) -> dict[str, object | None]:
    rows: list[object | None] = []
    for i in range(n):
        tags: list[object | None] = ["a", "b\n", None]
        row: dict[str, object | None] = {
            "id": i, "name": f"user {i}", "score": i * 0.25, "active": i % 2 == 0, "tags": tags
        }
        rows.append(row)
    return {"rows": rows, "total": n}


def run(rounds: int) -> str:
    text = json.dumps(document(1000), sort_keys=True)
    size = 0
    for _ in range(rounds):
        value = json.loads(text)
        size += len(json.dumps(value, sort_keys=True))
    return f"{len(text)} {size}"


def __main__() -> int:
    start = time.perf_counter()
    result = run(60)
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
