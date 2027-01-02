# natpy-test: kind=case expect=run
# summary: displays of many string literals, which are written as one table: a list, a set, and dicts whose keys, values or
#   both are literals. Each evaluation gives a container of its own with the items in order and the last value of a repeated
#   key; NUL, escapes, non-ASCII and long texts survive; the other column of a dict is evaluated in order
# exercises: strings.md, collections.md
from __future__ import annotations

import asyncio
from typing import Final

from test_registry import ITestRegistry

WORDS: list[str] = [
    "alpha", "beta", "gamma", "delta", "épsilon", "zeta",
    "eta", "theta", "iota", "kappa", "lambda", "mu",
    "nu", "xi", "omicron", "pi", "rho", "sigma",
    "tau", "upsilon", "phi", "chi", "psi", "omega",
    "", "a\0b", "tab\there", "quote\"d", "\u221a\U0001F600", "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    "nul\0", "line\n", "beta", "A", "B", "C",
]
SIZES: Final[dict[str, int]] = {
    "size 0": 0, "size 1": 1, "size 2": 4, "size 3": 9, "size 4": 16, "size 5": 25,
    "size 6": 36, "size 7": 49, "size 8": 64, "size 9": 81, "size 10": 100, "size 11": 121,
    "size 12": 144, "size 13": 169, "size 14": 196, "size 15": 225, "size 16": 256, "size 17": 289,
    "size 18": 324, "size 19": 361, "size 20": 400, "size 21": 441, "size 22": 484, "size 23": 529,
    "size 24": 576, "size 25": 625, "size 26": 676, "size 27": 729, "size 28": 784, "size 29": 841,
    "size 30": 900, "size 31": 961, "size 32": 1024, "size 33": 1089, "size 34": 1156, "size 35": 1225,
    "size 36": 1296, "size 37": 1369, "size 38": 1444, "size 39": 1521,
}


class Steps:
    n: int

    def __init__(self) -> None:
        self.n = 0

    def next(self) -> int:
        self.n += 1
        if self.n == 41:
            raise ValueError("no more")
        return self.n


def words() -> list[str]:
    return [
        "alpha", "beta", "gamma", "delta", "épsilon", "zeta",
        "eta", "theta", "iota", "kappa", "lambda", "mu",
        "nu", "xi", "omicron", "pi", "rho", "sigma",
        "tau", "upsilon", "phi", "chi", "psi", "omega",
        "", "a\0b", "tab\there", "quote\"d", "\u221a\U0001F600", "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
        "nul\0", "line\n", "beta", "A", "B", "C",
    ]


def unique() -> set[str]:
    return {
        "alpha", "beta", "gamma", "delta", "épsilon", "zeta",
        "eta", "theta", "iota", "kappa", "lambda", "mu",
        "nu", "xi", "omicron", "pi", "rho", "sigma",
        "tau", "upsilon", "phi", "chi", "psi", "omega",
        "", "a\0b", "tab\there", "quote\"d", "\u221a\U0001F600", "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
        "nul\0", "line\n", "beta", "A", "B", "C",
    }


def counted(steps: Steps) -> dict[str, int]:
    return {
        "k0": steps.next(), "k1": steps.next(), "k2": steps.next(), "k3": steps.next(), "k4": steps.next(), "k5": steps.next(),
        "k6": steps.next(), "k7": steps.next(), "k8": steps.next(), "k9": steps.next(), "k10": steps.next(), "k11": steps.next(),
        "k12": steps.next(), "k13": steps.next(), "k14": steps.next(), "k15": steps.next(), "k16": steps.next(), "k17": steps.next(),
        "k18": steps.next(), "k19": steps.next(), "k20": steps.next(), "k21": steps.next(), "k22": steps.next(), "k23": steps.next(),
        "k24": steps.next(), "k25": steps.next(), "k26": steps.next(), "k27": steps.next(), "k28": steps.next(), "k29": steps.next(),
        "k30": steps.next(), "k31": steps.next(), "k32": steps.next(), "k33": steps.next(), "k34": steps.next(), "k0": steps.next(),
    }


def names() -> dict[int, str]:
    return {
        0: "n0", 3: "n1", 6: "n2", 9: "n3", 12: "n4", 15: "n5",
        18: "n6", 21: "n7", 24: "n8", 27: "n9", 30: "n10", 33: "n11",
        36: "n12", 39: "n13", 42: "n14", 45: "n15", 48: "n16", 51: "n17",
        54: "n18", 57: "n19", 60: "n20", 63: "n21", 66: "n22", 69: "n23",
        72: "n24", 75: "n25", 78: "n26", 81: "n27", 84: "n28", 87: "n29",
        90: "n30", 93: "n31", 96: "n32",
    }


def pairs() -> dict[str, str]:
    return {
        "p0": "q0", "p1": "q1", "p2": "q2", "p3": "q3", "p4": "q4", "p5": "q5",
        "p6": "q6", "p7": "q7", "p8": "q8", "p9": "q9", "p10": "q10", "p11": "q11",
        "p12": "q12", "p13": "q13", "p14": "q14", "p15": "q15", "p16": "q16", "p17": "q17",
        "p18": "q18", "p19": "q19", "p20": "q20", "p21": "q21", "p22": "q22", "p23": "q23",
        "p24": "q24", "p25": "q25", "p26": "q26", "p27": "q27", "p28": "q28", "p29": "q29",
        "p30": "q30", "p31": "q31", "p32": "q32",
    }


def maybe() -> list[str | None]:
    return [
        "m0", "m1", "m2", "m3", "m4", "m5",
        "m6", "m7", "m8", "m9", "m10", "m11",
        "m12", "m13", "m14", "m15", "m16", "m17",
        "m18", "m19", "m20", "m21", "m22", "m23",
        "m24", "m25", "m26", "m27", "m28", "m29",
        "m30", "m31", "m32", None,
    ]


def with_a_name(name: str) -> list[str]:
    return ["t0", "t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8", "t9", "t10", "t11", "t12", "t13", "t14", "t15",
            "t16", "t17", "t18", "t19", "t20", "t21", "t22", "t23", "t24", "t25", "t26", "t27", "t28", "t29", "t30", "t31", name]


def test_lists_and_sets() -> None:
    assert len(WORDS) == 36 and WORDS == words() and WORDS[4] == "\u00e9psilon" and len(WORDS[4]) == 7
    assert WORDS[25] == "a" + chr(0) + "b" and len(WORDS[30]) == 4 and WORDS[29] == "x" * 60 and len(WORDS[28]) == 2
    mine = words()
    mine.append("more")
    mine[0] = "changed"
    assert len(words()) == 36 and words()[0] == "alpha" and "".join(words()) == "".join(WORDS)
    print(WORDS)
    some = unique()
    assert len(some) == 35 and sorted(some) == sorted(set(WORDS)) and "omega" in some
    some.clear()
    assert len(unique()) == 35
    assert with_a_name("me")[30:] == ["t30", "t31", "me"]
    optional = maybe()
    assert len(optional) == 34 and optional[0] == "m0" and optional[33] is None


def test_dicts() -> None:
    assert len(SIZES) == 40 and SIZES["size 7"] == 49 and sum(SIZES.values()) == 20540
    steps = Steps()
    first = counted(steps)
    assert steps.n == 36 and len(first) == 35 and first["k0"] == 36 and first["k1"] == 2 and first["k34"] == 35
    try:
        counted(steps)
        assert False
    except ValueError as e:
        assert str(e) == "no more" and steps.n == 41
    assert len(names()) == 33 and names()[96] == "n32" and pairs()["p32"] == "q32" and len(pairs()) == 33


async def later(steps: Steps) -> int:
    await asyncio.sleep(0)
    return steps.next()


async def awaited(steps: Steps) -> dict[str, int]:
    found = {
        "a0": await later(steps), "a1": await later(steps), "a2": await later(steps), "a3": await later(steps),
        "a4": await later(steps), "a5": await later(steps), "a6": await later(steps), "a7": await later(steps),
        "a8": await later(steps), "a9": await later(steps), "a10": await later(steps), "a11": await later(steps),
        "a12": await later(steps), "a13": await later(steps), "a14": await later(steps), "a15": await later(steps),
    }
    return found


def test_in_a_coroutine() -> None:
    found = asyncio.run(awaited(Steps()))
    assert [found[f"a{i}"] for i in range(16)] == list(range(1, 17))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_lists_and_sets, test_lists_and_sets.__name__)
    registry.add_test_method(test_in_a_coroutine, test_in_a_coroutine.__name__)
    registry.add_test_method(test_dicts, test_dicts.__name__)
