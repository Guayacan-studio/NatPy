from __future__ import annotations
from widgets import Button, Panel, TextBlock, Widget, joined


class Toolbar(Panel):
    # The base's `__init__` (and the base/subtype relationship) lives in the
    # OTHER module: `super().__init__(children=[...])` has to reach across
    # the boundary for the parameter type that makes this literal
    # `list[Widget]`.
    def __init__(self) -> None:
        super().__init__(children=[Button(), TextBlock(), Button()])


def __main__() -> int:
    assert joined([Button(), TextBlock()]) == "BT"

    p: Panel = Panel([Button(), TextBlock(), Button()])
    assert joined(p.children) == "BTB"

    nested: Panel = Panel(children=[Panel([Button()]), TextBlock()])
    assert joined(nested.children) == "PT"

    declared: list[Widget] = [TextBlock(), Button()]
    assert joined(declared) == "TB"

    t: Toolbar = Toolbar()
    assert joined(t.children) == "BTB"
    return 0
