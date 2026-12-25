from __future__ import annotations


class Tag:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def label(t: Tag) -> str:
    return f"tag {t.n}"
