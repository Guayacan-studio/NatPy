from __future__ import annotations
from iface_mod import IThing


class Widget(IThing):
    note: str
    opt: str | None

    def __init__(self, label: str = "", tag: int = 0, note: str = "", opt: str | None = None) -> None:
        super().__init__(label, tag)
        self.note = note
        self.opt = opt


def __main__() -> int:
    # Virtual base `Base` is three levels up through a cross-module
    # pure-forwarding `IThing`; its ctor args must not be dropped.
    w = Widget("hello", 42, "n")
    assert w.label == "hello"
    assert w.tag == 42
    assert w.note == "n"
    assert w.opt is None

    # Sparse keyword call: omit `opt` (an `str | None = None` param) while
    # providing a later-position keyword.
    k = Widget(label="x", note="y")
    assert k.label == "x"
    assert k.tag == 0
    assert k.note == "y"
    assert k.opt is None

    k2 = Widget(tag=7, opt="present")
    assert k2.label == ""
    assert k2.tag == 7
    assert k2.opt == "present"
    return 0
