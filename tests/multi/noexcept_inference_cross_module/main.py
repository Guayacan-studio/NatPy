# The importing side: every call that may raise is caught, so a wrong noexcept would terminate the run.
from __future__ import annotations

from shapes import Gauge, Panel, Settings, ratio, scale


class WidePanel(Panel):
    @property
    def width(self) -> int:
        return self._w * 2


class BrokenPanel(Panel):
    @property
    def title(self) -> str:
        raise RuntimeError("no title")


def width_of(p: Panel) -> int:
    return p.width


def title_of(p: Panel) -> str:
    return p.title


def safe_ratio(x: int, k: int) -> int:
    try:
        return ratio(x, k)
    except ZeroDivisionError:
        return -1


def make_gauge(level: int) -> int:
    try:
        return Gauge(level).bumped()
    except ValueError:
        return -1


def __main__() -> int:
    assert scale(3, 4) == 12
    assert safe_ratio(8, 0) == -1
    assert safe_ratio(8, 2) == 4
    assert width_of(Panel(3)) == 3
    assert width_of(WidePanel(3)) == 6
    assert title_of(Panel(1)) == "panel"
    raised = False
    try:
        title_of(BrokenPanel(1))
    except RuntimeError:
        raised = True
    assert raised
    assert make_gauge(-1) == -1
    assert make_gauge(1) == 2
    s = Settings()
    assert s.retries == 3 and s.name == "default"
    print("noexcept cross-module ok")
    return 0
