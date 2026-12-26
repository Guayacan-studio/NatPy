#!/usr/bin/env python3
"""What the coverage gate reads from the sources themselves: the code Clang keeps no counters for, and which line of a
`.py` each line of the C++ that natpy generated for it stands for. See testing.md section 11.4.

Clang has counters only for what a program instantiates, so a template nobody uses is missing from its export instead of
uncovered. `CppSource` finds function bodies, their code lines and their conditions in the text, for exactly those
places; wherever Clang measured a line, Clang's word is the one that counts.
"""
from __future__ import annotations

import ast
import bisect
import re
from dataclasses import dataclass, field

_LITERAL_OR_COMMENT = re.compile(
    r"""//(?:\\\n|[^\n])*|/\*.*?\*/|(?:u8|[uUL])?R"(?P<tag>[^()\\\s]{0,16})\(.*?\)(?P=tag)"|"(?:\\.|[^"\\\n])*\""""
    r"""|(?<![0-9A-Za-z_])(?:u8|[uUL])?'(?:\\.|[^'\\\n])+'""", re.DOTALL)
_DIRECTIVE = re.compile(r"^[ \t]*#[ \t]*(\w+)((?:\\\n|[^\n])*)", re.MULTILINE)
_NOT_AN_INITIALIZER = re.compile(r"(?:\)|\]|\b(?:const|noexcept|override|final|mutable|try|volatile)|[\w>*&]\s*&&?|"
                                 r"->[^;{}]*)$")


def _blank(match: re.Match) -> str:
    """Spaces of the same shape. A literal leaves its quotes, so that it still reads as an operand."""
    text = match.group()
    blanked = re.sub(r"[^\n]", " ", text)
    return blanked if text.startswith("/") else '"' + blanked[1:-1] + '"'


@dataclass
class Arm:
    """The lines between two directives of one `#if` group, with the condition that selects them."""
    condition: str
    first: int
    last: int = 0


@dataclass
class CppSource:
    """`bodies` are the outermost function bodies as (first line, last line); a condition is named by where it starts."""
    text: str
    code: str = ""
    bodies: list[tuple[int, int]] = field(default_factory=list)
    code_lines: set[int] = field(default_factory=set)
    arms: list[Arm] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.code = _LITERAL_OR_COMMENT.sub(_blank, self.text)
        self._starts = [0, *(m.end() for m in re.finditer("\n", self.text))]
        self._read_directives()
        self.code = _DIRECTIVE.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), self.code)
        self.code_lines = {n for n, line in enumerate(self.code.split("\n"), 1) if self._has_code(line)}
        self._spans: list[tuple[int, int]] = []
        self._scan(0, len(self.code))
        self.bodies = [(self.line_of(a), self.line_of(b)) for a, b in self._spans]

    @staticmethod
    def _has_code(line: str) -> bool:
        """Whether the line says more than an assertion, or than which arm of an `if constexpr` follows."""
        if re.match(r"\s*(?:static_)?assert\s*\(", line):
            return False
        head = re.match(r"\s*(?:\}\s*)?(?:else\s*)?(?:if\s+constexpr\s*\(.*\))?\s*\{?\s*$", line)
        return bool(line.strip()) and not (head and "constexpr" in line)

    def line_of(self, offset: int) -> int:
        return bisect.bisect_right(self._starts, offset)

    def _read_directives(self) -> None:
        open_arms: list[Arm] = []
        for match in _DIRECTIVE.finditer(self.code):
            name, line = match.group(1), self.line_of(match.start(1))
            if name in ("elif", "else", "endif", "elifdef", "elifndef") and open_arms:
                open_arms[-1].last = line - 1
                self.arms.append(open_arms.pop())
            if name.startswith(("if", "el")):
                condition = " ".join(f"#{name}{match.group(2)}".replace("\\\n", " ").split())
                open_arms.append(Arm(condition, self.line_of(match.end()) + 1))

    def _close(self, at: int, end: int) -> int:
        """The offset of the brace, parenthesis or bracket that closes the one at `at`."""
        depth = 0
        for match in re.compile(r"[{}()\[\]]").finditer(self.code, at, end):
            depth += 1 if match.group() in "{([" else -1
            if depth == 0:
                return match.start()
        return end

    def _scan(self, at: int, end: int) -> None:
        """Finds the function bodies of a namespace or class whose text is [at, end)."""
        head = ""            # the declaration so far, without what its parentheses hold
        while at < end:
            char = self.code[at]
            if char in "([":
                close = self._close(at, end)
                head += "()" if char == "(" else "[]"
                at = close + 1
                continue
            if char in ";}":
                head = ""
            elif char == ":" and re.search(r"\b(?:public|private|protected)\s*$", head):
                head = ""
            elif char == "{":
                close = self._close(at, end)
                kind = self._kind(head)
                if kind == "scope":
                    self._scan(at + 1, close)
                elif kind == "body":
                    self._spans.append((at, close))
                head = head + "{}" if kind == "part" else ""
                at = close + 1
                continue
            else:
                head += char
            at += 1

    @staticmethod
    def _kind(head: str) -> str:
        head = re.sub(r"\boperator\s*(?:\(\)|\[\]|[^\w\s(]+)", "operator_", head)
        previous = None
        while previous != head:                       # template <...>, innermost angle brackets first
            previous, head = head, re.sub(r"<[^<>;{}]*>", " ", head)
        plain = re.sub(r"^\s*(?:template\b\s*)*(?:requires\s*\(\)\s*)?", "", head).strip()
        if re.search(r"\bnamespace\b|^extern\s*\"", plain):
            return "scope"
        if "=" in plain:
            return "body" if re.search(r"\[\]\s*(?:\(\)[^=]*)?$", plain) else "part"
        if re.search(r"\brequires\s*(?:\(\))?$", plain):
            return "part"
        if re.search(r"^(?:[^()]*\s)?(?:class|struct|union)\b", plain):
            return "scope"
        if "()" not in plain or re.search(r"^(?:[^()]*\s)?enum\b", plain):
            return "part"
        initializers = re.search(r"\)[^:]*(?<!:):(?!:)", plain)
        if initializers and not _NOT_AN_INITIALIZER.search(plain) and not plain.endswith("{}"):
            return "part"
        return "skip" if re.search(r"\bconsteval\b", plain) else "body"       # that one runs in the compiler only

    def conditions(self, first: int, last: int) -> list[tuple[int, int, int, int]]:
        """The leaf conditions Clang would list for the lines, as (line, column, end line, end column)."""
        found: list[tuple[int, int]] = []
        start = self._starts[first - 1]
        end = self._starts[last] if last < len(self._starts) else len(self.code)
        for match in re.compile(r"\b(if|while|for)\s*\(").finditer(self.code, start, end):
            open_at = match.end() - 1
            close = self._close(open_at, len(self.code))
            if match.group(1) == "for":
                parts = self._split(open_at + 1, close, (";",))
                if len(parts) == 3:
                    self._leaves(*parts[1], found)
                else:
                    ranged = re.compile(r"[^:]*(?:::[^:]*)*(?<!:):(?!:)").match(self.code, *parts[-1])
                    if ranged:
                        found.append((ranged.end() - 1, ranged.end()))
                continue
            begin = self._split(open_at + 1, close, (";",))[-1][0]
            declared = re.compile(r"\s*(?:[\w:<>,]|[*&]|\s)+?[\s*&](?=\w+\s*=[^=])").match(self.code, begin, close)
            if declared:
                found.append((declared.end(), close))
            else:
                self._leaves(begin, close, found)
        for match in re.compile(r"\bcase\b[^;{}?]*?(?<!:):(?!:)").finditer(self.code, start, end):
            found.append((match.start(), match.end()))
        for match in re.compile(r"\s(&&|\|\||\?)\s").finditer(self.code, start, end):
            begin, finish = self._operand_bounds(match.start(1), start, end)
            if self.code[match.start(1)] == "?":
                finish = match.start(1)
            self._leaves(begin, finish, found)
        for match in re.compile(r"\bif\s+constexpr\s*\(").finditer(self.code, start, end):
            close = self._close(match.end() - 1, len(self.code))
            found = [span for span in found if not match.end() <= span[0] < close]
        result = []
        for a, b in sorted(set(found)):
            a_line, b_line = self.line_of(a), self.line_of(b)
            if first <= a_line <= last and self.code[a:b] not in ("true", "false"):
                result.append((a_line, len(self.text[self._starts[a_line - 1]:a].encode("utf-8")) + 1,
                               b_line, len(self.text[self._starts[b_line - 1]:b].encode("utf-8")) + 1))
        return result

    def _split(self, at: int, end: int, separators: tuple[str, ...]) -> list[tuple[int, int]]:
        parts, begin = [], at
        while at < end:
            if self.code[at] in "([{":
                at = self._close(at, end) + 1
                continue
            hit = next((s for s in separators if self.code.startswith(s, at)), None)
            if hit and (len(hit) == 1 or (self.code[at - 1].isspace() and self.code[at + len(hit)].isspace())):
                parts.append((begin, at))
                at = begin = at + len(hit)
                continue
            at += 1
        return [*parts, (begin, end)]

    def _operand_bounds(self, at: int, start: int, end: int) -> tuple[int, int]:
        """The expression around the operator at `at`: up to an unbalanced bracket, a separator or an assignment."""
        depth, begin = 0, at - 1
        while begin >= start:
            char = self.code[begin]
            if char in ")]}":
                if char == "}" and depth == 0:
                    break
                depth += 1
            elif char in "([{":
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and (char in ";,?" or (char == ":" and ":" not in (self.code[begin - 1], self.code[begin + 1]))
                                 or (char == "=" and self.code[begin - 1] not in "=!<>" and self.code[begin + 1] != "=")
                                 or re.compile(r"\breturn\b").match(self.code, begin)):
                begin += 5 if char == "r" else 0
                break
            begin -= 1
        finish, depth = at, 0
        while finish < end:
            char = self.code[finish]
            if char in "([{":
                finish = self._close(finish, end)
            elif char in ")]};," or (char == "?" and finish > at):
                break
            elif char == ":" and finish > at and ":" not in (self.code[finish - 1], self.code[finish + 1]):
                break
            finish += 1
        return begin + 1, finish

    def _leaves(self, at: int, end: int, found: list[tuple[int, int]]) -> None:
        while at < end and self.code[at].isspace():
            at += 1
        while end > at and self.code[end - 1].isspace():
            end -= 1
        if at >= end:
            return
        parts = self._split(at, end, ("&&", "||"))
        if len(parts) > 1:
            for part in parts:
                self._leaves(*part, found)
            return
        inner = at + 1 if self.code[at] == "!" else at
        if inner < end and self.code[inner] == "(" and self._close(inner, end) == end - 1 and (
                len(self._split(inner + 1, end - 1, ("&&", "||"))) > 1):
            self._leaves(inner + 1, end - 1, found)
            return
        if len(self._split(at, end, ("?",))) == 1:
            found.append((at, end))


# --- generated code -------------------------------------------------------------
_LINE = re.compile(r'#line (\d+)(?: "([^"]*)")?$')


def python_lines(generated: str) -> list[tuple[str, int] | None]:
    """For each line of a file natpy generated (index 0 is line 1), the `.py` and line it was generated for, or None.

    A `#line` starts a run of lines numbered one by one, which is right only while each statement takes one line. Where
    a statement took more, the next directive goes back: what the run numbered at or beyond that is the tail of the last
    statement before it."""
    lines = generated.split("\n")
    result: list[tuple[str, int] | None] = [None] * len(lines)
    name, number = "", 0
    run: list[int] = []      # indexes of the current run

    def end_run(limit: int | None) -> None:
        if limit is None:
            return
        kept = None
        for index in run:
            here = result[index]
            if here is not None and here[1] >= limit and index != run[0]:
                result[index] = kept
            else:
                kept = here

    for index, line in enumerate(lines):
        match = _LINE.match(line)
        if match:
            # Windows spells `os/path.py` as "os\\path.py" there.
            new_name = match.group(2).replace("\\\\", "/") if match.group(2) is not None else name
            new_number = int(match.group(1))
            end_run(new_number if new_name == name else None)
            run, name, number = [], new_name, new_number
            continue
        if name.endswith(".py"):
            result[index] = (name, number)
            run.append(index)
        number += 1
    return result


_NOT_EXECUTED = (ast.FunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom, ast.Pass, ast.Global, ast.Nonlocal)


def python_code_lines(source: str) -> set[int]:
    """The lines of a `.py` that are items: those a statement starts on, and those of a literal given to `__emit_cpp__`,
    each of which is a line of C++."""
    result: set[int] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.stmt) and not isinstance(node, _NOT_EXECUTED):
            result.add(node.lineno)
        elif isinstance(node, ast.Call):
            callee = node.func.value if isinstance(node.func, ast.Subscript) else node.func
            if isinstance(callee, ast.Name) and callee.id == "__emit_cpp__":
                for argument in node.args:
                    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                        result.update(range(argument.lineno, (argument.end_lineno or argument.lineno) + 1))
    return result


# What natpy writes to drive a loop or to sort out a caught exception: no condition of the Python source.
_OWN_CONDITION = re.compile(r"\b__(?:it|iter|li|natpy_exc|natpy_thrown)\w*\b|^:$")


def is_own_condition(text: str) -> bool:
    return _OWN_CONDITION.search(text) is not None
