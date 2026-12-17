from __future__ import annotations
from base_mod import Base


# Pure-forwarding interface: its own parameters go straight to
# super().__init__() in order, and its body is not visible from `app`.
class IThing(Base):
    def __init__(self, label: str = "", tag: int = 0) -> None:
        super().__init__(label, tag)
