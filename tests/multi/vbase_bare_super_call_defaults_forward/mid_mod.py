from __future__ import annotations
from base_mod import Base


# Pure by-name forward of its own params to `Base`.
class Mid(Base):
    def __init__(self, label: str = "mid-default", tag: int = 9) -> None:
        super().__init__(label=label, tag=tag)
