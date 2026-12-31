# `match` against the `if` chain written by hand for the same work: an expression tree, a chain of integers, a chain of
# strings and a list of tokens. Each pair computes the same number; any argument prints the time of each.
from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from enum import Enum


class Op(Enum):
    ADD = 1
    SUB = 2
    MUL = 3
    MAX = 4


class Expr:
    pass


@dataclass
class Num(Expr):
    value: int


@dataclass
class Var(Expr):
    slot: int


@dataclass
class Neg(Expr):
    arg: Expr


@dataclass
class Bin(Expr):
    op: Op
    left: Expr
    right: Expr


def tree_match(e: Expr, env: list[int]) -> int:
    match e:
        case Num(value):
            return value
        case Var(slot):
            return env[slot]
        case Neg(Num(value)):
            return -value
        case Neg(arg):
            return -tree_match(arg, env)
        case Bin(Op.ADD, left, right):
            return tree_match(left, env) + tree_match(right, env)
        case Bin(Op.SUB, left, right):
            return tree_match(left, env) - tree_match(right, env)
        case Bin(Op.MUL, left, right):
            return tree_match(left, env) * tree_match(right, env) % 1000003
        case Bin(Op.MAX, left, right):
            return max(tree_match(left, env), tree_match(right, env))
        case _:
            return 0


def tree_if(e: Expr, env: list[int]) -> int:
    if isinstance(e, Num):
        return e.value
    if isinstance(e, Var):
        return env[e.slot]
    if isinstance(e, Neg):
        if isinstance(e.arg, Num):
            return -e.arg.value
        return -tree_if(e.arg, env)
    if isinstance(e, Bin):
        if e.op == Op.ADD:
            return tree_if(e.left, env) + tree_if(e.right, env)
        if e.op == Op.SUB:
            return tree_if(e.left, env) - tree_if(e.right, env)
        if e.op == Op.MUL:
            return tree_if(e.left, env) * tree_if(e.right, env) % 1000003
        if e.op == Op.MAX:
            return max(tree_if(e.left, env), tree_if(e.right, env))
    return 0


def opcode_match(code: int, a: int, b: int) -> int:
    match code:
        case 0:
            return a + b
        case 1:
            return a - b
        case 2:
            return a * b & 65535
        case 3:
            return a ^ b
        case 4:
            return a | b
        case 5:
            return a & b
        case 6 | 7:
            return a + 7
        case 8:
            return b + 3
        case 9:
            return a - 11
        case 10:
            return b * 5 & 65535
        case _:
            return a


def opcode_if(code: int, a: int, b: int) -> int:
    if code == 0:
        return a + b
    elif code == 1:
        return a - b
    elif code == 2:
        return a * b & 65535
    elif code == 3:
        return a ^ b
    elif code == 4:
        return a | b
    elif code == 5:
        return a & b
    elif code == 6 or code == 7:
        return a + 7
    elif code == 8:
        return b + 3
    elif code == 9:
        return a - 11
    elif code == 10:
        return b * 5 & 65535
    else:
        return a


WORDS: list[str] = ["get", "put", "post", "head", "delete", "options", "patch", "trace", "connect", "link", "unlink", "purge",
                    "lock", "unlock", "copy", "move", "nothing"]


def word_match(w: str) -> int:
    match w:
        case "get":
            return 1
        case "put":
            return 2
        case "post":
            return 3
        case "head":
            return 4
        case "delete":
            return 5
        case "options":
            return 6
        case "patch":
            return 7
        case "trace":
            return 8
        case "connect":
            return 9
        case "link":
            return 10
        case "unlink":
            return 11
        case "purge":
            return 12
        case "lock":
            return 13
        case "unlock":
            return 14
        case "copy":
            return 15
        case "move":
            return 16
        case _:
            return 0


WORD_CODES: dict[str, int] = {w: i + 1 for i, w in enumerate(["get", "put", "post", "head", "delete", "options", "patch", "trace",
                                                              "connect", "link", "unlink", "purge", "lock", "unlock", "copy",
                                                              "move"])}


def word_dict(w: str) -> int:
    return WORD_CODES.get(w, 0)


def tokens_match(t: list[int]) -> int:
    match t:
        case [1, x]:
            return x
        case [2, x, y]:
            return x + y
        case [3, first, *_, last]:
            return first * last
        case [_, x]:
            return -x
        case _:
            return 0


def tokens_if(t: list[int]) -> int:
    n = len(t)
    if n == 2 and t[0] == 1:
        return t[1]
    elif n == 3 and t[0] == 2:
        return t[1] + t[2]
    elif n >= 3 and t[0] == 3:
        return t[1] * t[-1]
    elif n == 2:
        return -t[1]
    else:
        return 0


def build(depth: int, seed: int) -> Expr:
    if depth == 0:
        return Num(seed % 17) if seed % 3 else Var(seed % 4)
    ops = [Op.ADD, Op.SUB, Op.MUL, Op.MAX]
    if seed % 5 == 0:
        return Neg(build(depth - 1, seed * 7 + 1))
    return Bin(ops[seed % 4], build(depth - 1, seed * 3 + 1), build(depth - 1, seed * 5 + 2))


def report(name: str, result: int, started: float) -> None:
    spent = time.perf_counter() - started
    print(name, result, f"{spent * 1000:.1f} ms" if len(sys.argv) > 1 else "")


def __main__() -> int:
    begun = time.perf_counter()
    tree = build(14, 1)
    env = [3, 5, 7, 11]
    started = time.perf_counter()
    total = 0
    for i in range(40):
        env[0] = i
        total += tree_match(tree, env)
    report("tree match", total, started)
    started = time.perf_counter()
    total = 0
    for i in range(40):
        env[0] = i
        total += tree_if(tree, env)
    report("tree if", total, started)

    codes = [(i * 7919) % 12 for i in range(4096)]
    started = time.perf_counter()
    a = 1
    for _ in range(600):
        for c in codes:
            a = opcode_match(c, a, c)
    report("opcode match", a, started)
    started = time.perf_counter()
    a = 1
    for _ in range(600):
        for c in codes:
            a = opcode_if(c, a, c)
    report("opcode if", a, started)

    words = [WORDS[(i * 7919) % 17] for i in range(4096)]
    started = time.perf_counter()
    n = 0
    for _ in range(200):
        for w in words:
            n += word_match(w)
    report("word match", n, started)
    started = time.perf_counter()
    n = 0
    for _ in range(200):
        for w in words:
            n += word_dict(w)
    report("word dict", n, started)

    rows = [[1, 5], [2, 3, 4], [3, 2, 0, 9], [4, 6], [5], [3, 7, 8]]
    tokens = [rows[(i * 7919) % 6] for i in range(4096)]
    started = time.perf_counter()
    n = 0
    for _ in range(300):
        for t in tokens:
            n += tokens_match(t)
    report("tokens match", n, started)
    started = time.perf_counter()
    n = 0
    for _ in range(300):
        for t in tokens:
            n += tokens_if(t)
    report("tokens if", n, started)
    print(f"seconds {time.perf_counter() - begun:.4f}")
    return 0
