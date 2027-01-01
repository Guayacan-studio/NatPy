from __future__ import annotations

import store
from store import Entry, Store


class Logged(Store):
    """Overrides what another module awaits."""

    log: list[str]

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.log = []

    async def put(self, key: str, value: int = 1, *, twice: bool = False) -> Entry:
        self.log.append(key)
        return await super().put(key, value + 100, twice=twice)

    async def owner(self) -> Logged:
        return self


class Names(store.Loader):
    async def load(self, n: int) -> str:
        return f"n{n}"


def pending(s: store.Store) -> store.Entry | None:
    return None
