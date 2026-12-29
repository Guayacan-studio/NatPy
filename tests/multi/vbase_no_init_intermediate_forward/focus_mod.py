from __future__ import annotations
from node_mod import GameNode2D


# No own __init__ at all, sitting between two virtual-inheritance-relevant classes (GameNode2D
# and, two hops up, IGameNode2D).
class IFocusManager(GameNode2D):
    pass
