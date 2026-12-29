# natpy-test: kind=case expect=run
# summary: argparse's grammar at its edges -- which tokens are options, negative numbers, abbreviations, clusters of
#   short options, `--` among positionals, how many arguments each positional gets, and the text of every error
# exercises: runtime/python/natpy_stdlib/argparse.py

from __future__ import annotations
import argparse
from typing import NoReturn
from test_registry import ITestRegistry


class _Failure(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    """Raises what CPython and NatPy would print before they exit."""

    def __init__(self, add_help: bool = False, allow_abbrev: bool = True) -> None:
        super().__init__(prog="p", add_help=add_help, allow_abbrev=allow_abbrev)

    def error(self, message: str) -> NoReturn:
        raise _Failure(message)


def _run(p: _Parser, line: str) -> str:
    """The extras of *line* split at spaces (`_` stands for a space), or the error."""
    argv: list[str] = [a.replace("_", " ") for a in line.split(" ")] if line != "" else []
    try:
        return " ".join(p.parse_known_args(argv)[1])
    except _Failure as e:
        return "error: " + str(e)


def test_tokens() -> None:
    p: _Parser = _Parser()
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("-n", "--name")
    p.add_argument("--number", nargs="?")
    assert _run(p, "-v --verbose --verb --na x -nx -n=x --name=x --number") == ""
    assert _run(p, "-") == "-" and _run(p, "-x --other") == "-x --other" and _run(p, "-a_b") == "-a b"
    assert _run(p, "-5 -.5 -1x -.") == "-5 -.5 -1x -."
    assert _run(p, "-n -5") == "" and _run(p, "-n -x") == "error: argument -n/--name: expected one argument"
    assert _run(p, "-n") == "error: argument -n/--name: expected one argument"
    assert _run(p, "-n -- x") == "error: argument -n/--name: expected one argument"
    assert _run(p, "--n x") == "error: ambiguous option: --n could match --name, --number"
    assert _run(p, "--verbose=1") == "error: argument -v/--verbose: ignored explicit argument '1'"
    assert _run(p, "--verb=1") == "error: argument -v/--verbose: ignored explicit argument '1'"
    assert _run(p, "--na=") == "" and _run(p, "--zz=1") == "--zz=1"
    assert _run(p, "") == "" and _run(p, "-- a -v") == "-- a -v"


def test_clusters() -> None:
    p: _Parser = _Parser()
    p.add_argument("-a", action="store_true")
    p.add_argument("-b", action="count")
    p.add_argument("-c")
    assert _run(p, "-abbcx y") == "y" and _run(p, "-abc x") == "" and _run(p, "-ac=x") == ""
    assert _run(p, "-abz1") == "-z1"
    assert _run(p, "-a=1") == "error: argument -a: ignored explicit argument '1'"
    assert _run(p, "-ab=1") == "error: argument -b: ignored explicit argument '1'"
    assert _run(p, "-ab=") == "error: argument -b: ignored explicit argument ''"
    assert _run(p, "-a-b") == "error: argument -a: ignored explicit argument '-b'"
    assert _run(p, "-a=") == "error: argument -a: ignored explicit argument ''"


def test_options_like_numbers() -> None:
    p: _Parser = _Parser()
    p.add_argument("-1", action="store_true", dest="one")
    p.add_argument("--opt")
    assert _run(p, "-1 -2 x") == "-2 x"
    assert _run(p, "--opt -2") == "error: argument --opt: expected one argument"


def test_abbreviations() -> None:
    p: _Parser = _Parser()
    p.add_argument("-verbose", action="store_true")
    p.add_argument("-x", action="store_true")
    assert _run(p, "-verb") == "" and _run(p, "-xe") == "-e"
    q: _Parser = _Parser(allow_abbrev=False)
    q.add_argument("--verbose", action="store_true")
    q.add_argument("-o")
    assert _run(q, "--verb") == "--verb" and _run(q, "-ofile") == "" and _run(q, "--verbose") == ""


def test_positionals() -> None:
    p: _Parser = _Parser()
    p.add_argument("--flag", action="store_true")
    p.add_argument("first")
    p.add_argument("second", metavar="SECOND")
    assert _run(p, "a --flag b") == "" and _run(p, "a b c --flag d") == "c d"
    assert _run(p, "a -- --flag c") == "c" and _run(p, "a b -- c") == "c"
    assert _run(p, "a") == "error: the following arguments are required: SECOND"
    assert _run(p, "--flag") == "error: the following arguments are required: first, SECOND"

    q: _Parser = _Parser()
    q.add_argument("-f", action="store_true")
    q.add_argument("head")
    q.add_argument("many", nargs="*")
    q.add_argument("last")
    assert _run(q, "a b c d") == "" and _run(q, "a -- b") == "" and _run(q, "a b -f c") == "c"
    assert _run(q, "a -f b") == ""

    r: _Parser = _Parser()
    r.add_argument("-f", action="store_true")
    r.add_argument("maybe", nargs="?")
    r.add_argument("some", nargs="+")
    assert _run(r, "a") == "" and _run(r, "a b c") == "" and _run(r, "a -f b") == "b"
    assert _run(r, "") == "error: the following arguments are required: some"
    s: _Parser = _Parser()
    s.add_argument("-f", action="store_true")
    s.add_argument("one", nargs="?")
    assert _run(s, "a -f -- b") == "-- b" and _run(s, "-f a -- b") == "b" and _run(s, "a b -- c") == "b -- c"


def test_positionals_around_options() -> None:
    p: _Parser = _Parser()
    p.add_argument("-v", action="store_true")
    p.add_argument("-n")
    p.add_argument("src")
    p.add_argument("maybe", nargs="?")
    p.add_argument("rest", nargs="*")
    for line in ["a -v b c", "a b -v c", "a b c -v d", "a -v -n 1 b", "a -n 1 -- -x b", "-v a", "a -v", "-v a -n 1 b -v c", "a -v b -v c d"]:
        print(line, "=>", _run(p, line))
    q: _Parser = _Parser()
    q.add_argument("-v", action="store_true")
    q.add_argument("rest", nargs="*", default="none")
    q.add_argument("last")
    for line in ["a -v", "a -v b", "-v a b", "a b -v c"]:
        print(line, "=>", _run(q, line))


def test_required_choices_and_groups() -> None:
    p: _Parser = _Parser()
    p.add_argument("-r", "--req", required=True, choices=["x", "y"])
    p.add_argument("--more", nargs="+")
    group = p.add_argument_group("group")
    group.add_argument("--in-group", action="store_true")
    p.add_mutually_exclusive_group().add_argument("--alone", action="store_true")
    assert _run(p, "") == "error: the following arguments are required: -r/--req"
    # CPython quotes the choices since 3.14.11
    refused: str = _run(p, "-r z").replace("from x, y", "from 'x', 'y'")
    assert refused == "error: argument -r/--req: invalid choice: 'z' (choose from 'x', 'y')"
    assert _run(p, "-r x --more a b --in-group --alone") == ""
    assert _run(p, "-r x --more") == "error: argument --more: expected at least one argument"
    assert _run(p, "-r x --more -r y") == "error: argument --more: expected at least one argument"
    result: str = ""
    try:
        p.parse_args(["-r", "x", "b", "--c"])
    except _Failure as e:
        result = str(e)
    assert result == "unrecognized arguments: b --c"


def test_refused_declarations() -> None:
    p: _Parser = _Parser(add_help=True)
    refused: list[str] = []
    try:
        p.add_argument("x", action="nope")
    except ValueError:
        refused.append("action")
    try:
        p.add_argument("x", dest="y")
    except TypeError:
        refused.append("dest")
    assert refused == ["action", "dest"]


def _code(p: argparse.ArgumentParser, argv: list[str]) -> str:
    try:
        p.parse_args(argv)
    except SystemExit as e:
        return str(e.code)
    return "none"


def test_exits() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("--version", action="version", version="p 1.2")
    assert _code(p, ["--version"]) == "0" and _code(p, ["--nope"]) == "2" and _code(p, []) == "none"
    codes: list[str] = []
    try:
        p.exit(3, "leaving\n")
    except SystemExit as e:
        codes.append(str(e.code))
    try:
        p.exit()
    except SystemExit as e:
        codes.append(str(e.code))
    assert codes == ["3", "0"]
    argparse.ArgumentParser(prog="only", add_help=False).print_usage()
    assert "options:" not in argparse.ArgumentParser(prog="only", add_help=False).format_help()


def test_help_names_everything() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p", description="Does it.", epilog="The end.")
    p.add_argument("--level", metavar="LVL", help="how much", required=True)
    p.add_argument("--any", nargs="*")
    p.add_argument("--maybe", nargs="?")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("files", nargs="+", help="what to read")
    text: str = p.format_help()
    for part in ("Does it.", "The end.", "--level LVL", "how much", "[ANY ...]", "[--maybe [MAYBE]]", "[--quiet]",
                 "files [files ...]", "what to read"):
        assert part in text


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tokens, test_tokens.__name__)
    registry.add_test_method(test_clusters, test_clusters.__name__)
    registry.add_test_method(test_options_like_numbers, test_options_like_numbers.__name__)
    registry.add_test_method(test_abbreviations, test_abbreviations.__name__)
    registry.add_test_method(test_positionals, test_positionals.__name__)
    registry.add_test_method(test_required_choices_and_groups, test_required_choices_and_groups.__name__)
    registry.add_test_method(test_refused_declarations, test_refused_declarations.__name__)
    registry.add_test_method(test_exits, test_exits.__name__)
    registry.add_test_method(test_help_names_everything, test_help_names_everything.__name__)
    registry.add_test_method(test_positionals_around_options, test_positionals_around_options.__name__)
