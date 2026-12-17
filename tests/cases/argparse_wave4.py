# natpy-test: kind=case expect=run
# summary: argparse (Wave 4 narrow subset) -- the portion whose observable
#   behavior is identical to real CPython `argparse`: format_usage /
#   format_help substrings, parse_known_args' extras list, `--` handling,
#   unambiguous / ambiguous long-option abbreviation, and every `error()`
#   path (missing required optional / missing required `nargs="+"`
#   positional / invalid choice / unrecognized argument) raising
#   SystemExit with code 2. The value-level result API (`Namespace.get_*`)
#   has no CPython counterpart, so it lives in argparse_wave4_native.py
#   (kind=native-only) instead.
# exercises: 05-stdlib/modules.md's `argparse` row (Wave 4)

from __future__ import annotations
import argparse
from test_registry import ITestRegistry

_EMPTY: list[str] = []


def test_format_usage_has_prog_and_options() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="prog")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("-n", "--name")
    p.add_argument("src")
    usage: str = p.format_usage()
    assert "prog" in usage
    assert "--verbose" in usage
    assert "src" in usage


def test_format_help_has_options() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="prog", description="do things")
    p.add_argument("--verbose", action="store_true")
    text: str = p.format_help()
    assert "prog" in text
    assert "--verbose" in text
    assert "-h" in text


def test_parse_known_args_returns_trailing_extras() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("--flag", action="store_true")
    result: tuple[argparse.Namespace, list[str]] = p.parse_known_args(["--flag", "leftover1", "leftover2"])
    extras: list[str] = result[1]
    assert len(extras) == 2
    assert extras[0] == "leftover1"
    assert extras[1] == "leftover2"


def test_parse_known_args_unknown_option_is_extra() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("--flag", action="store_true")
    result: tuple[argparse.Namespace, list[str]] = p.parse_known_args(["--flag", "--bogus"])
    extras: list[str] = result[1]
    assert len(extras) == 1
    assert extras[0] == "--bogus"


def test_double_dash_routes_rest_to_positional_no_extras() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("--flag", action="store_true")
    p.add_argument("rest", nargs="*")
    result: tuple[argparse.Namespace, list[str]] = p.parse_known_args(["--", "--flag", "x"])
    extras: list[str] = result[1]
    assert len(extras) == 0


def test_unambiguous_abbrev_consumes_option_no_extras() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("--verbose", action="store_true")
    result: tuple[argparse.Namespace, list[str]] = p.parse_known_args(["--verb"])
    extras: list[str] = result[1]
    assert len(extras) == 0


def test_valid_choice_leaves_no_extras() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("--mode", choices=["r", "w"])
    result: tuple[argparse.Namespace, list[str]] = p.parse_known_args(["--mode", "r"])
    extras: list[str] = result[1]
    assert len(extras) == 0


def test_missing_required_optional_exits_2() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("--need", required=True)
    code: int = -1
    try:
        p.parse_args(_EMPTY)
    except SystemExit as e:
        code = e.code
    assert code == 2


def test_missing_required_plus_positional_exits_2() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("items", nargs="+")
    code: int = -1
    try:
        p.parse_args(_EMPTY)
    except SystemExit as e:
        code = e.code
    assert code == 2


def test_invalid_choice_exits_2() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("--mode", choices=["r", "w"])
    code: int = -1
    try:
        p.parse_args(["--mode", "z"])
    except SystemExit as e:
        code = e.code
    assert code == 2


def test_unrecognized_argument_exits_2() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("--flag", action="store_true")
    code: int = -1
    try:
        p.parse_args(["boom"])
    except SystemExit as e:
        code = e.code
    assert code == 2


def test_ambiguous_abbrev_exits_2() -> None:
    p: argparse.ArgumentParser = argparse.ArgumentParser(prog="p")
    p.add_argument("--foo", action="store_true")
    p.add_argument("--force", action="store_true")
    code: int = -1
    try:
        p.parse_args(["--fo"])
    except SystemExit as e:
        code = e.code
    assert code == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_format_usage_has_prog_and_options, test_format_usage_has_prog_and_options.__name__)
    registry.add_test_method(test_format_help_has_options, test_format_help_has_options.__name__)
    registry.add_test_method(test_parse_known_args_returns_trailing_extras, test_parse_known_args_returns_trailing_extras.__name__)
    registry.add_test_method(test_parse_known_args_unknown_option_is_extra, test_parse_known_args_unknown_option_is_extra.__name__)
    registry.add_test_method(test_double_dash_routes_rest_to_positional_no_extras, test_double_dash_routes_rest_to_positional_no_extras.__name__)
    registry.add_test_method(test_unambiguous_abbrev_consumes_option_no_extras, test_unambiguous_abbrev_consumes_option_no_extras.__name__)
    registry.add_test_method(test_valid_choice_leaves_no_extras, test_valid_choice_leaves_no_extras.__name__)
    registry.add_test_method(test_missing_required_optional_exits_2, test_missing_required_optional_exits_2.__name__)
    registry.add_test_method(test_missing_required_plus_positional_exits_2, test_missing_required_plus_positional_exits_2.__name__)
    registry.add_test_method(test_invalid_choice_exits_2, test_invalid_choice_exits_2.__name__)
    registry.add_test_method(test_unrecognized_argument_exits_2, test_unrecognized_argument_exits_2.__name__)
    registry.add_test_method(test_ambiguous_abbrev_exits_2, test_ambiguous_abbrev_exits_2.__name__)
