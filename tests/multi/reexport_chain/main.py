# Entry module: reaches every symbol two re-export hops away from `origin`.
from __future__ import annotations
from relay import Widget, make_widget, DEFAULT_SIZE, WidgetPair

w: Widget = make_widget(DEFAULT_SIZE)


def first_of(pair: WidgetPair) -> Widget:
    return pair[0]


def __main__() -> int:
    assert w.area() == 16
    assert DEFAULT_SIZE == 4
    pair: WidgetPair = (w, Widget(2))
    assert first_of(pair).area() == 16
    assert isinstance(w, Widget)
    return 0
