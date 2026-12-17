from __future__ import annotations
from base_mod import Base


# Real, hand-written __init__ (NOT a synthesized delegating constructor) whose
# super().__init__(...) call names only min_width and tab_index by keyword --
# tab_index is Base's LAST param, so emit_source.cpp's keyword-gap-fill logic must
# render an explicit default for the omitted max_width slot in between. That default
# (base_mod's Final constant) must resolve against base_mod's own module, not sub_mod's
# (this file has no Final constant of its own at all) -- mirrors a real game's
# Button(Panel) forwarding attached_properties (Panel's last param) while omitting
# max_width/max_height, which previously silently rendered 0.
class Sub(Base):
    def __init__(self, min_width: int, tab_index: int) -> None:
        super().__init__(min_width=min_width, tab_index=tab_index)
