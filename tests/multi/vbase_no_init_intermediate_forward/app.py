from __future__ import annotations
from node_mod import GameNode2D
from focus_mod import IFocusManager


# Cross-module concrete subclass with its own __init__ making a BARE super().__init__()
# call -- mirrors PresentationHostNode(IFocusManager) in
# game/engine/nodes/presentation_host_node.py. This exercises the
# no-own-__init__ intermediate hop (IFocusManager) together with a real subclass's own
# constructor forwarding through it to GameNode2D's further virtual ancestor,
# IGameNode2D -- the deep-chain walk fa6a688 fixed, now also covering a no-__init__ class
# that is itself directly instantiated with real arguments.
class ConcreteFocusManager(IFocusManager):
    def __init__(self) -> None:
        super().__init__()


def __main__() -> int:
    # Directly instantiate the no-__init__ intermediate class with real arguments: its
    # synthesized constructor must reach both GameNode2D and (two hops up) IGameNode2D.
    fm = IFocusManager(5, False, "focus")
    assert fm.x == 5
    assert fm.visible is False
    assert fm.name == "focus"

    # A real subclass below it, forwarding nothing (bare super().__init__()), must still
    # leave every virtual ancestor at its own correct default.
    cfm = ConcreteFocusManager()
    assert cfm.x == 0
    assert cfm.visible is True
    assert cfm.name == ""
    return 0
