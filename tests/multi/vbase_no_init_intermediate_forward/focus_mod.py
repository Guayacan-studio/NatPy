from __future__ import annotations
from node_mod import GameNode2D


# Mirrors a real game's IFocusManager(GameNode2D) (game/engine/keyboard.py): no own
# __init__ at all, sitting between two virtual-inheritance-relevant classes (GameNode2D
# and, two hops up, IGameNode2D).
class IFocusManager(GameNode2D):
    pass
