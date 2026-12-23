# natpy-test: kind=error expect=error error-stage=check
# summary: what isinstance proved of a variable about an unrelated class is gone once it is rebound, and in the false
#   branch; and it does not make the variable assignable to that class
# expect-error: 'Actor' object has no attribute 'draw'
# expect-error: incompatible type: 'Actor' is not assignable to 'Drawable'
from abc import ABC, abstractmethod


class Drawable(ABC):
    @abstractmethod
    def draw(self) -> str: ...


class Actor:
    name: str = "n"


class Ship(Actor, Drawable):
    def draw(self) -> str:
        return "^" + self.name


def use(d: Drawable) -> str:
    return d.draw()


def rebind(a: Actor) -> str:
    if isinstance(a, Drawable):
        a = Actor()
        return a.draw()
    return a.draw()


def arg(a: Actor) -> str:
    if isinstance(a, Drawable):
        return use(a)
    return ""


def __main__() -> int:
    return len(rebind(Actor()) + arg(Ship()))
