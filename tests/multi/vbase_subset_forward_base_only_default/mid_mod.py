from __future__ import annotations
from base_mod import Base


# Pure by-name forwarding of `label`/`tag`, plus an own-only param (`extra`,
# not part of `Base`'s signature) -- and `Base`'s own `weight` param is never
# named here at all, so it must be left at `Base`'s own default (7) by a
# statically-provable hop, not treated as unforwardable.
class Mid(Base):
    def __init__(self, x: int, label: str = "", tag: int = 0, extra: str = "") -> None:
        super().__init__(label=label, tag=tag)
