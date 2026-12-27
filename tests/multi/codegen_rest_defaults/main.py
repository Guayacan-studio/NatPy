from __future__ import annotations

from lib import Attributes, Box, Fields, Keyword, built, constants, empties, in_nullables, in_objects, members, negated


class Louder(Keyword):
    def m(self, *, a: int = 7, s: str = "s", o: object = -1, z: int = 1) -> str:
        return super().m(z=z + 1) + "!"


def __main__() -> int:
    assert constants(z=2) == "7 s 1.5 2 (1, 2) [1] 2"
    assert (
        in_objects(z=2) == "7 -3 -2.5 s text word True True () 2"
        and in_objects() == "7 -3 -2.5 s text word True True () 1"
    )
    assert in_nullables(z=2) == "s 1.5 0 True 2"
    assert empties(z=2) == 2
    assert members(z=2) == "Color.RED a 6 Color.RED 2"
    assert built(1, z=2) == "None True s False 1 3 0 None 40 2" and built("a") == "None True s False 1 3 0 None 40 1"
    assert Box[int]().m(z=2) == "None 7 2.5 o 2" and Box[str]().m("a") == "a 7 2.5 o 1"
    assert Box[int]().k(z=3) == -17 and Box[str]().k() == -19
    assert Keyword().m(z=2) == "7 s -1 2" and Louder().m(z=2) == "7 s -1 3!"
    assert (
        f"{Fields()} {Fields(s='z')}" == "Fields(a=-3, o=-4, s='q', t=(), e=()) Fields(a=-3, o=-4, s='z', t=(), e=())"
    )
    assert f"{Attributes().k} {Attributes().w} {Attributes.s} {Attributes.n}" == "-7 () text -4"
    assert negated(z=2) == -10 and negated(lambda n: n, z=2) == 2
    return 0
