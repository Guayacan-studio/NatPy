from __future__ import annotations


class IGameNode2D:
    _visible: bool
    _name: str

    def __init__(self, visible: bool = True, name: str = "") -> None:
        self._visible = visible
        self._name = name

    @property
    def visible(self) -> bool:
        return self._visible

    @property
    def name(self) -> str:
        return self._name


class GameNode2D(IGameNode2D):
    _x: int

    def __init__(self, x: int = 0, visible: bool = True, name: str = "") -> None:
        super().__init__(visible, name)
        self._x = x

    @property
    def x(self) -> int:
        return self._x
