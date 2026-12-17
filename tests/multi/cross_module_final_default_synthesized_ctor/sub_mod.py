from __future__ import annotations
from typing import final

from base_mod import Base


# No own __init__: relies on the synthesized delegating constructor
# (find_inherited_init, emit_header.cpp/emit_source.cpp) to reach Base.__init__,
# whose max_width defaults to a Final constant declared in base_mod, a DIFFERENT
# module than this one -- mirrors a real game's Block(FrameworkElement).
@final
class Sub(Base):
    pass
