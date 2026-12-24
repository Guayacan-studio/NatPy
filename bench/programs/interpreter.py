# A tokenizer, a recursive parser and a tree of virtual evaluations.
from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass
class Token:
    kind: str
    text: str


class Node:
    def evaluate(self, env: dict[str, float]) -> float:
        raise NotImplementedError


class Number(Node):
    value: float

    def __init__(self, value: float) -> None:
        self.value = value

    def evaluate(self, env: dict[str, float]) -> float:
        return self.value


class Name(Node):
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def evaluate(self, env: dict[str, float]) -> float:
        return env[self.name]


class Binary(Node):
    op: str
    left: Node
    right: Node

    def __init__(self, op: str, left: Node, right: Node) -> None:
        self.op = op
        self.left = left
        self.right = right

    def evaluate(self, env: dict[str, float]) -> float:
        a = self.left.evaluate(env)
        b = self.right.evaluate(env)
        if self.op == "+":
            return a + b
        if self.op == "-":
            return a - b
        if self.op == "*":
            return a * b
        return a / b


def tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    while i < len(source):
        c = source[i]
        if c.isspace():
            i += 1
        elif c.isdigit():
            start = i
            while i < len(source) and (source[i].isdigit() or source[i] == "."):
                i += 1
            tokens.append(Token("number", source[start:i]))
        elif c.isalpha():
            start = i
            while i < len(source) and source[i].isalnum():
                i += 1
            tokens.append(Token("name", source[start:i]))
        else:
            tokens.append(Token("op", c))
            i += 1
    return tokens


class Parser:
    tokens: list[Token]
    at: int

    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.at = 0

    def peek(self) -> str:
        return self.tokens[self.at].text if self.at < len(self.tokens) else ""

    def expression(self) -> Node:
        left = self.term()
        while self.peek() in ("+", "-"):
            op = self.peek()
            self.at += 1
            left = Binary(op, left, self.term())
        return left

    def term(self) -> Node:
        left = self.factor()
        while self.peek() in ("*", "/"):
            op = self.peek()
            self.at += 1
            left = Binary(op, left, self.factor())
        return left

    def factor(self) -> Node:
        token = self.tokens[self.at]
        self.at += 1
        if token.kind == "number":
            return Number(float(token.text))
        if token.kind == "name":
            return Name(token.text)
        inner = self.expression()
        self.at += 1
        return inner


def run(rounds: int) -> str:
    source = "(x + 3.5) * y - 12 / (z + 1) + alpha * (beta - 7) * (x + y * (z - 2)) - 100 / 8"
    env = {"x": 1.5, "y": 2.0, "z": 3.0, "alpha": 0.5, "beta": 9.0}
    total = 0.0
    for i in range(rounds):
        env["x"] = float(i % 17)
        tree = Parser(tokenize(source)).expression()
        for _ in range(10):
            total += tree.evaluate(env)
    return f"{total:.3f}"


def __main__() -> int:
    start = time.perf_counter()
    result = run(20000)
    spent = time.perf_counter() - start
    print(result)
    print(f"seconds {spent:.4f}")
    return 0
