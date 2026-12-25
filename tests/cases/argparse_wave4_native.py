# natpy-test: kind=native-only expect=run
# summary: argparse (Wave 4 narrow subset) -- the value-level behavior of a
#   parsed result. kind=native-only because NatPy's `Namespace` has no
#   attribute access (`args.foo`); each value is read through
#   `ns.get(dest) -> object | None` and `cast` back to its declared type,
#   which has no CPython counterpart, so a byte-differential oracle run is
#   not available. Covers store_true present/absent, `--opt=v` / `--opt v`
#   / `-o v` / `-ov`, combined short flags `-abc`, `type="int"` success +
#   failure, nargs `*` / `+` / `?`, positionals, choices accept, default
#   fill-in, append, count (`-vvv`), long-option prefix abbreviation, the
#   `--` marker, `parse_known_args` extras, `-h` / `--version` exit codes,
#   and format_usage / format_help content.
# exercises: 05-stdlib/modules.md's `argparse` row (Wave 4)

from __future__ import annotations
import argparse
from typing import NoReturn, cast

_EMPTY: list[str] = []


def test_store_true_present_and_absent() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("-v", "--verbose", action="store_true")
    ns1: argparse.Namespace = p.parse_args(["-v"])
    assert cast(bool, ns1.get("verbose"))
    ns2: argparse.Namespace = p.parse_args(_EMPTY)
    assert not cast(bool, ns2.get("verbose"))


def test_long_opt_equals_and_space_forms() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("--opt")
    assert cast(str, p.parse_args(["--opt=hello"]).get("opt")) == "hello"
    assert cast(str, p.parse_args(["--opt", "world"]).get("opt")) == "world"


def test_short_opt_space_and_attached_forms() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("-o")
    assert cast(str, p.parse_args(["-o", "aaa"]).get("o")) == "aaa"
    assert cast(str, p.parse_args(["-obbb"]).get("o")) == "bbb"


def test_combined_short_flags() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("-a", action="store_true")
    p.add_argument("-b", action="store_true")
    p.add_argument("-c", action="store_true")
    ns: argparse.Namespace = p.parse_args(["-abc"])
    assert cast(bool, ns.get("a"))
    assert cast(bool, ns.get("b"))
    assert cast(bool, ns.get("c"))


def test_type_int_success() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("--num", type="int")
    assert cast(int, p.parse_args(["--num", "42"]).get("num")) == 42


def test_type_int_failure_exits_2() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("--num", type="int")
    code: int = -1
    try:
        p.parse_args(["--num", "notanumber"])
    except SystemExit as e:
        code = e.code
    assert code == 2


def test_nargs_star() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("files", nargs="*")
    got: list[object] = cast(list[object], p.parse_args(["a", "b", "c"]).get("files"))
    assert len(got) == 3
    assert cast(str, got[0]) == "a"
    assert cast(str, got[2]) == "c"
    assert len(cast(list[object], p.parse_args(_EMPTY).get("files"))) == 0


def test_nargs_plus() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("items", nargs="+")
    got: list[object] = cast(list[object], p.parse_args(["x"]).get("items"))
    assert len(got) == 1
    assert cast(str, got[0]) == "x"
    code: int = -1
    try:
        p.parse_args(_EMPTY)
    except SystemExit as e:
        code = e.code
    assert code == 2


def test_nargs_question() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("maybe", nargs="?", default="fallback")
    assert cast(str, p.parse_args(["given"]).get("maybe")) == "given"
    assert cast(str, p.parse_args(_EMPTY).get("maybe")) == "fallback"


def test_plain_positional() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("src")
    assert cast(str, p.parse_args(["file.txt"]).get("src")) == "file.txt"


def test_choices_accept() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("--mode", choices=["r", "w"])
    assert cast(str, p.parse_args(["--mode", "w"]).get("mode")) == "w"


def test_default_fill_in() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("--level", default="info")
    assert cast(str, p.parse_args(_EMPTY).get("level")) == "info"


def test_append_accumulates() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("--inc", action="append")
    got: list[object] = cast(list[object], p.parse_args(["--inc", "one", "--inc", "two"]).get("inc"))
    assert len(got) == 2
    assert cast(str, got[0]) == "one"
    assert cast(str, got[1]) == "two"


def test_count_repeated_short() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("-v", action="count")
    assert cast(int, p.parse_args(["-vvv"]).get("v")) == 3
    assert cast(int, p.parse_args(["-v", "-v"]).get("v")) == 2


def test_prefix_abbreviation() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("--verbose", action="store_true")
    assert cast(bool, p.parse_args(["--verb"]).get("verbose"))


def test_double_dash_marker() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("--flag", action="store_true")
    p.add_argument("rest", nargs="*")
    ns: argparse.Namespace = p.parse_args(["--", "--flag", "x"])
    assert not cast(bool, ns.get("flag"))
    rest: list[object] = cast(list[object], ns.get("rest"))
    assert len(rest) == 2
    assert cast(str, rest[0]) == "--flag"
    assert cast(str, rest[1]) == "x"


def test_parse_known_args_extras() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("--flag", action="store_true")
    result: tuple[argparse.Namespace, list[str]] = p.parse_known_args(["--flag", "trailing"])
    assert cast(bool, result[0].get("flag"))
    extras: list[str] = result[1]
    assert len(extras) == 1
    assert extras[0] == "trailing"


def test_help_action_exits_0() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    code: int = -1
    try:
        p.parse_args(["-h"])
    except SystemExit as e:
        code = e.code
    assert code == 0


def test_version_action_exits_0() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    p.add_argument("--version", action="version", version="t 1.2.3")
    code: int = -1
    try:
        p.parse_args(["--version"])
    except SystemExit as e:
        code = e.code
    assert code == 0


def test_format_usage_and_help_content() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="myprog", description="a tool")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("src")
    usage: str = p.format_usage()
    assert "myprog" in usage
    assert "--verbose" in usage
    assert "src" in usage
    help_text: str = p.format_help()
    assert "myprog" in help_text
    assert "a tool" in help_text
    assert "--verbose" in help_text
    assert "-h" in help_text


def test_argument_group_forwards() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="t")
    g = p.add_argument_group("group one")
    g.add_argument("--grouped", action="store_true")
    assert cast(bool, p.parse_args(["--grouped"]).get("grouped"))


class _Failure(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise _Failure(message)


def _failure(p: _Parser, argv: list[str]) -> str:
    try:
        p.parse_args(argv)
    except _Failure as e:
        return str(e)
    return ""


def _texts(value: object | None) -> str:
    return " ".join([str(v) for v in cast(list[object], value)])


def test_typed_values() -> None:
    p: _Parser = _Parser(prog="t")
    p.add_argument("--int", type="int")
    p.add_argument("--float", type="float")
    p.add_argument("--bool", type="bool")
    p.add_argument("--two", nargs="2", type="int")
    p.add_argument("--one", nargs="1")
    ns: argparse.Namespace = p.parse_args(["--int", "-5", "--float=2.5", "--bool=", "--two", "1", "2", "--one", "x"])
    assert ns.get("int") == -5 and ns.get("float") == 2.5 and ns.get("bool") == False
    assert _texts(ns.get("two")) == "1 2" and _texts(ns.get("one")) == "x"
    assert p.parse_args(["--bool", "False"]).get("bool") == True
    assert _failure(p, ["--int", "x"]) == "argument --int: invalid int value: 'x'"
    assert _failure(p, ["--float", "x"]) == "argument --float: invalid float value: 'x'"
    assert _failure(p, ["--two", "1"]) == "argument --two: expected 2 arguments"
    assert _failure(p, ["--one"]) == "argument --one: expected 1 argument"
    assert "--two TWO TWO" in p.format_help()


def test_defaults_and_constants() -> None:
    p: _Parser = _Parser(prog="t")
    p.add_argument("--off", action="store_false")
    p.add_argument("--const", action="store_const", const=7)
    p.add_argument("--maybe", nargs="?", default="d", const="c")
    p.add_argument("--bare", nargs="?", default="d")
    p.add_argument("--n", action="count", default=2)
    ns: argparse.Namespace = p.parse_args(_EMPTY)
    assert ns.get("off") == True and ns.get("const") is None and ns.get("maybe") == "d" and ns.get("n") == 2
    assert "const" in ns and "nothing" not in ns and ns.get("nothing") is None
    ns = p.parse_args(["--off", "--const", "--maybe", "--bare", "--n"])
    assert ns.get("off") == False and ns.get("const") == 7 and ns.get("maybe") == "c" and ns.get("n") == 3
    assert ns.get("bare") is None


def test_append_of_lists() -> None:
    start: list[object] = ["s"]
    p: _Parser = _Parser(prog="t")
    p.add_argument("--one", action="append", default=start)
    p.add_argument("--many", action="append", nargs="+")
    p.add_argument("--maybe", action="append", nargs="?")
    ns: argparse.Namespace = p.parse_args(["--one", "a", "--many", "b", "c", "--many", "d", "--maybe", "--maybe", "e"])
    assert _texts(ns.get("one")) == "s a" and len(start) == 1
    many: list[object] = cast(list[object], ns.get("many"))
    assert _texts(many[0]) == "b c" and _texts(many[1]) == "d"
    assert _texts(ns.get("maybe")) == "e"


def test_positionals_around_options() -> None:
    p: _Parser = _Parser(prog="t")
    p.add_argument("-f", action="store_true")
    p.add_argument("first")
    p.add_argument("rest", nargs="*")
    ns: argparse.Namespace = p.parse_args(["-f", "a", "b", "--", "-f"])
    assert ns.get("first") == "a" and _texts(ns.get("rest")) == "b -f"


def test_command_line_and_names() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser()
    assert p.prog != "" and "/" not in p.prog
    p.add_argument("--version", action="version")
    assert len(p.parse_known_args()[1]) == 0
    code: int = -1
    try:
        p.parse_args(["--version"])
    except SystemExit as e:
        code = e.code
    assert code == 0
    assert str(argparse.ArgumentError("a")) == argparse.ArgumentTypeError("a").message


def __main__() -> int:
    test_typed_values()
    test_defaults_and_constants()
    test_append_of_lists()
    test_positionals_around_options()
    test_command_line_and_names()
    test_store_true_present_and_absent()
    test_long_opt_equals_and_space_forms()
    test_short_opt_space_and_attached_forms()
    test_combined_short_flags()
    test_type_int_success()
    test_type_int_failure_exits_2()
    test_nargs_star()
    test_nargs_plus()
    test_nargs_question()
    test_plain_positional()
    test_choices_accept()
    test_default_fill_in()
    test_append_accumulates()
    test_count_repeated_short()
    test_prefix_abbreviation()
    test_double_dash_marker()
    test_parse_known_args_extras()
    test_help_action_exits_0()
    test_version_action_exits_0()
    test_format_usage_and_help_content()
    test_argument_group_forwards()
    print("argparse_wave4_native: all checks passed")
    return 0
