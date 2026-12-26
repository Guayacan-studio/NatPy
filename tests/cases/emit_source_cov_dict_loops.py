# natpy-test: kind=case expect=run
# summary: loops over a dict whose target is a tuple, a starred name, an attribute or an element; over the dict a call
#   returns, the call's own arguments left alone; over methods named like a dict's views; over empty displays
# exercises: 03-semantics/control-flow.md, 04-compiler-internals/refcount-elision.md
from __future__ import annotations

from test_registry import ITestRegistry


class Holder:
    c: str
    d: dict[str, int]

    def __init__(self) -> None:
        self.c = ""
        self.d = {"m": 5}

    def of(self, d: dict[str, int]) -> dict[str, int]:
        return self.d

    def items(self) -> dict[str, int]:
        return self.d

    def values(self) -> dict[str, int]:
        return self.d


def targets() -> list[str]:
    out: list[str] = []
    d = {("a", "b"): "x"}
    e = {"k": ("p", "q")}
    for (x, y), v in d.items():
        out.append(x + y + v)
    for a, b in d:
        out.append(a + b)
    for a2, b2 in d.keys():
        out.append(a2 + b2)
    for k, *w in e.items():
        out.append(k + str(w))
    for *k3, w3 in e.items():
        out.append(str(k3) + str(w3))
    for k4, (p, q) in e.items():
        out.append(k4 + p + q)
    for p2, q2 in e.values():
        out.append(p2 + q2)
    out += [x + y + v for (x, y), v in d.items()] + [a for a, b in d] + [k + str(w) for k, *w in e.items()]
    out += [p for p, q in e.values()] + [z for (z, *r), v in d.items()] + [str(z) for (*z, r), v in d.items()]
    out += list({x: v for (x, y), v in d.items()}) + [q for k, (p, q) in e.items()]
    return out


def places() -> list[str]:
    out: list[str] = []
    d = {"a": "x"}
    h = Holder()
    xs = ["", ""]
    for h.c, xs[1] in d.items():
        out.append(h.c + str(xs))
    for h.c in d:
        out.append(h.c)
    for xs[0] in d.values():
        out.append(str(xs))
    for [k, v] in d.items():
        out.append(k + v)
    for it in d.items():
        out.append(str(it))
    return out


def made(n: int) -> dict[str, int]:
    return {"k": n}


def none() -> dict[str, int]:
    return {"w": 1}


def other(d: dict[str, int]) -> dict[str, int]:
    r: dict[str, int] = {}
    for k in d:
        r[k + "z"] = 2
    return r


def calls() -> list[str]:
    out: list[str] = []
    d = {"a": 1}
    h = Holder()
    for k in made(1):
        out.append(k)
    for k in none():
        out.append(k)
    for k in other(d):
        out.append(k)
    for k in h.of(d):
        out.append(k)
    for k in h.items():
        out.append(k)
    for k in Holder().values():
        out.append(k)
    for k in dict(d):
        out.append(k)
    for k, v in made(4).items():
        out.append(k + str(v))
    for v in other(d).values():
        out.append(str(v))
    for k in other(d).keys():
        out.append(k)
    nested = {"q": {"r": 1}}
    for k in nested.get("q", {"z": 1}):
        out.append(k)
    out += [k for k in made(1)] + [k for k in other(d)] + [k for k in h.of(d)] + [k for k in none()]
    out += [str(v) for v in other(d).values()] + [k for k in h.items()]
    return out


def empty() -> list[int]:
    n = 0
    for x in {}:
        n += 1
    for x2 in []:
        n += 1
    for x3 in ():
        n += 1
    for x4 in {}.values():
        n += 1
    for k, v in {}.items():
        n += 1
    return [n] + [1 for x in {}] + [1 for _ in {}] + [1 for x in ()] + [1 for k, v in {}.items()]


def test_dict_loops() -> None:
    assert str(targets()) == (
        "['abx', 'ab', 'ab', \"k[('p', 'q')]\", \"['k']('p', 'q')\", 'kpq', 'pq', 'abx', 'a', \"k[('p', 'q')]\", "
        "'p', 'a', \"['a']\", 'a', 'q']")
    assert str(places()) == "[\"a['', 'x']\", 'a', \"['x', 'x']\", 'ax', \"('a', 'x')\"]"
    assert str(calls()) == ("['k', 'w', 'az', 'm', 'm', 'm', 'a', 'k4', '2', 'az', 'r', 'k', 'az', 'm', 'w', '2', 'm']")
    assert str(empty()) == "[0]"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_loops, test_dict_loops.__name__)
