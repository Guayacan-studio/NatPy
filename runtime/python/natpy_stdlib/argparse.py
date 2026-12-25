# Portions derived from CPython 3.14 (Lib/argparse.py), Copyright (c) 2001 Python Software Foundation;
# All Rights Reserved. Used under the PSF License Agreement Version 2: see NOTICE.
"""argparse -- command-line parsing, a deliberately narrow static subset.

`docs/05-stdlib/modules.md`'s `argparse` row asks for a **(c)**
reimplementation covering "only positional/optional string+bool flags ...
not full argparse parity (subparsers, nargs, custom types, etc.)". This
module goes a little further than bare bool flags -- it covers the
option/positional grammar `main_test_runner.py`-shaped callers actually
need -- but it is not, and does not try to be, CPython `argparse`.

CPython's `argparse` leans on dynamic Python throughout: `Namespace` is a
`setattr` attribute bag, `add_argument(**kwargs)` forwards an open-ended
keyword dict into per-`action` `Action` subclasses, `type=` is an
arbitrary callable whose return type is only known at runtime, and
`nargs` mixes `int` and the sentinel strings `"?"`/`"*"`/`"+"`. None of
that survives NatPy's static model (no `setattr`/`getattr`, no dynamic
attributes, no heterogeneous `**kwargs`, no way to recover a `Callable`'s
return type, invariant `list[T]`). The subset below keeps the *parsing
algorithm* faithful (ported from CPython 3.14's `Lib/argparse.py`
`_parse_known_args`) while replacing every dynamic seam with a static one.

## Implemented surface

* ``ArgumentParser(prog="", description="", epilog="", add_help=True,
  allow_abbrev=True)``. ``prog`` defaults to the basename of
  ``sys.argv[0]``.
* ``parser.add_argument(name_or_flag, alt="", *, action="store", nargs="",
  const=None, default=None, type="str", choices=None, required=False,
  help="", metavar="", dest="", version="")`` -- ``action`` onward are
  ``*``-marked keyword-only parameters, as in CPython (see deviation 12).
* ``parser.parse_args(args=None) -> Namespace`` and
  ``parser.parse_known_args(args=None) -> tuple[Namespace, list[str]]``.
  ``args=None`` defaults to ``sys.argv[1:]``.
* ``parser.error(message) -> None`` -- usage + ``"{prog}: error: {msg}"``
  to ``sys.stderr``, then ``sys.exit(2)``.
* ``parser.print_help()`` / ``format_help() -> str`` /
  ``parser.print_usage()`` / ``format_usage() -> str``.
* ``parser.add_argument_group(title="", description="") -> _ArgumentGroup``
  and ``parser.add_mutually_exclusive_group(required=False) ->
  _ArgumentGroup`` -- both return an object whose ``.add_argument``
  forwards to the parser. Grouping is **display-only and currently not
  even rendered as separate sections**, and mutual exclusivity is **not
  enforced** (see deviations).
* ``-h`` / ``--help`` auto-added when ``add_help`` -> prints help, exits 0.
* ``add_argument("--version", action="version", version="...")`` -> prints
  the version string, exits 0.
* ``action`` values: ``"store"``, ``"store_true"``, ``"store_false"``,
  ``"store_const"``, ``"append"``, ``"count"``, ``"help"``, ``"version"``.
* ``nargs`` values: ``""`` (exactly one), ``"?"``, ``"*"``, ``"+"``, or a
  stringified non-negative integer (``"2"``).
* ``ArgumentError(Exception)`` and ``ArgumentTypeError(Exception)``, each
  carrying ``.message``.
* Parsing handles ``--opt=value``, ``--opt value``, ``-o value``,
  ``-ovalue``, combined short flags ``-abc``, the ``--`` end-of-options
  marker, unambiguous prefix abbreviation of long options when
  ``allow_abbrev``, positional ``nargs`` consumption, ``required``
  optionals, ``choices`` validation, and ``default`` fill-in.

## Deviations from CPython (all forced by NatPy's static model)

1. **No attribute access on the result.** CPython's ``args.foo`` is a
   ``setattr`` bag; NatPy has no dynamic attributes. ``Namespace`` instead
   stores a ``dict[str, object]`` and is read through ``ns.get(dest) ->
   object | None`` -- the caller ``cast``s the boxed value back to the
   type it declared (``cast(int, ns.get("n"))``, ``cast(list[object],
   ns.get("files"))``, ...). ``dest in ns`` reports whether an argument has
   that name. This is the primary, structural deviation.
2. **One name/flag per call, plus an optional second alias.**
   ``add_argument`` takes a single ``name_or_flag`` and an optional
   positional ``alt`` (so ``add_argument("-v", "--verbose")`` works), not
   CPython's fully variadic ``*name_or_flags``. Three or more aliases for
   one option are unsupported.
3. **``type`` is a string selector, not CPython's ``type`` callable.**
   ``"str"`` / ``"int"`` / ``"float"`` / ``"bool"`` only. There is
   no way to pass an arbitrary ``Callable`` and recover its return type in
   NatPy's type system. A conversion failure routes through
   ``parser.error(...)`` (exit 2), the same as CPython's own
   ``invalid <type> value`` path. ``type="bool"``
   uses CPython's ``bool(str)`` semantics -- any non-empty string is
   ``True`` (so ``--flag=False`` yields ``True``), matching what
   ``argparse`` actually does with ``type=bool``.
4. **``nargs`` is always a string.** ``""`` stands in for CPython's
   ``None`` (exactly one value); ``"?"`` / ``"*"`` / ``"+"`` are the
   literal characters; an explicit count is the decimal string ``"2"``,
   not the ``int`` ``2``. NatPy has no ``int | str`` parameter that could
   carry both.
5. **``default`` and ``const`` are ``object | None``**; the caller casts
   what comes back out of the ``Namespace``. A ``default`` that is a
   string is **not** run through ``type`` conversion (CPython does convert
   a string default) -- it is stored verbatim.
6. **``choices`` is ``list[str]`` only**, compared against the *string*
   form of each argument before type conversion (CPython compares the
   post-conversion value against an arbitrary container).
7. **Multi-value results carry the converted element type.** A
   ``nargs`` list or an ``append`` accumulation is stored as
   ``list[object]`` internally, which cannot hold the ``None`` CPython
   appends for a ``"?"`` without a value or ``const``; the caller ``cast``s it back
   (``cast(list[object], ns.get("files"))``) and ``cast``s each element.
   ``append`` with a ``nargs`` that produces multiple values appends a
   nested ``list[object]`` (matching CPython).
8. **``add_argument_group`` / ``add_mutually_exclusive_group`` are
   forwarders.** A group's ``.add_argument`` just calls the parser's.
   Groups do **not** segment the help text, and a mutually-exclusive
   group does **not** enforce exclusivity -- both are accepted for
   source-compatibility only.
9. **Out of scope entirely** (each needs machinery the subset omits):
   ``add_subparsers`` / subparsers, ``parents=``,
   ``fromfile_prefix_chars``, a custom ``formatter_class``,
   ``argument_default``, ``conflict_handler``, prefix abbreviation of
   *short* options (only long-option prefixes abbreviate), and the
   ``Action``-subclass extension point (``action="extend"`` and custom
   action classes).
10. **``SystemExit`` is ``Exception``-derived** here (via ``sys.exit``),
    not ``BaseException``-derived -- an ``except Exception:`` around
    ``parse_args`` catches the ``-h`` / ``--version`` / ``error()`` exits.
11. **Help/usage text layout is close to but not byte-identical to
    CPython's** (no column wrapping, simpler grouping). Callers that need
    to assert on it should check for substrings (the ``prog`` name, an
    option string), not the whole block.
12. **``add_argument``'s options (``action`` onward) are ``*``-marked
    keyword-only parameters**, matching CPython. They are bundled into
    the synthesized presence-bitmask struct
    (`docs/03-semantics/functions-and-calls.md`'s keyword-only-parameter
    section) even though a defaulted positional-or-keyword parameter
    (``alt``) precedes the ``*`` marker.

No C++ glue: this is ordinary NatPy Python over ``str`` / ``list`` /
``dict`` and the ``sys`` module.
"""
from __future__ import annotations

import os.path
import sys
from typing import NoReturn, cast

_NARGS_INF: int = 1000000
_ACTIONS: list[str] = ["store", "store_true", "store_false", "store_const", "append", "count", "help", "version"]


def _is_negative_like(s: str) -> bool:
    """Whether *s*, which starts with `-`, reads as a negative number: CPython's `-\\.?\\d` prefix."""
    digits: str = s[2:] if s.startswith("-.") else s[1:]
    return digits[:1].isdigit()


# --- exceptions ---------------------------------------------------------

class ArgumentError(Exception):
    """An error from creating or using an argument. Kept as a public name
    for source-compatibility with CPython's ``argparse``."""

    message: str

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ArgumentTypeError(Exception):
    """Raised by a ``type=`` conversion to signal a bad value. Kept as a
    public name; this subset's own conversion failures go through
    ``parser.error`` instead."""

    message: str

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# --- Action -----------------------------------------------------------------

class _Action:
    """One registered argument. Replaces CPython's ``Action`` subclass
    hierarchy with a single struct whose ``action`` field selects the
    behavior at parse time."""

    option_strings: list[str]
    dest: str
    nargs: str
    const: object | None
    default: object | None
    type: str
    choices: list[str] | None
    required: bool
    help: str
    metavar: str
    action: str
    version: str
    is_positional: bool
    # How many arguments it takes.
    fewest: int
    most: int

    def __init__(self) -> None:
        self.option_strings = []
        self.dest = ""
        self.nargs = ""
        self.const = None
        self.default = None
        self.type = "str"
        self.choices = None
        self.required = False
        self.help = ""
        self.metavar = ""
        self.action = "store"
        self.version = ""
        self.is_positional = False
        self.fewest = 0
        self.most = 0

    def names(self) -> str:
        """What an error message calls the argument."""
        if self.is_positional:
            return self.metavar if self.metavar != "" else self.dest
        return "/".join(self.option_strings)

    def count_values(self) -> None:
        if self.action != "store" and self.action != "append":
            return
        if self.nargs == "" or self.nargs == "+":
            self.fewest = 1
        elif self.nargs != "?" and self.nargs != "*":
            self.fewest = int(self.nargs)
        if self.nargs == "*" or self.nargs == "+":
            self.most = _NARGS_INF
        else:
            self.most = max(self.fewest, 1)


class _OptMatch:
    """One reading of a token as an optional: its option string and the text attached to it. `action` is `None` for
    an unknown option; `separate` tells `-a=b` from `-ab`."""

    action: _Action | None
    option_string: str
    separate: bool
    explicit: str | None

    def __init__(self, action: _Action | None, option_string: str, separate: bool, explicit: str | None) -> None:
        self.action = action
        self.option_string = option_string
        self.separate = separate
        self.explicit = explicit


# --- Namespace ------------------------------------------------------------

class Namespace:
    """The parsed-argument result. NatPy has no ``setattr``/dynamic
    attributes, so values live in a ``dict[str, object]`` read through
    ``get`` -- see the module docstring's deviation (1). Everything is
    stored boxed as ``object``; the caller ``cast``s each value back to
    the type it declared."""

    _values: dict[str, object | None]

    def __init__(self) -> None:
        self._values = {}

    def get(self, dest: str) -> object | None:
        """The raw boxed value for *dest*: ``None`` for an absent optional
        without a default, and for a name no argument has."""
        return self._values.get(dest)

    def __contains__(self, dest: str) -> bool:
        return dest in self._values

    def _set(self, dest: str, value: object | None) -> None:
        self._values[dest] = value


# --- ArgumentParser -----------------------------------------------------

class ArgumentParser:
    """A command-line parser. See the module docstring for the exact scope
    and every deviation from CPython's ``argparse.ArgumentParser``."""

    prog: str
    description: str
    epilog: str
    add_help: bool
    allow_abbrev: bool
    _actions: list[_Action]
    _optionals: list[_Action]
    _positionals: list[_Action]
    _option_index: dict[str, _Action]
    _has_negative_like_options: bool

    def __init__(self, prog: str = "", description: str = "", epilog: str = "",
                 add_help: bool = True, allow_abbrev: bool = True) -> None:
        self.prog = prog if prog != "" else os.path.basename(sys.argv[0])
        self.description = description
        self.epilog = epilog
        self.add_help = add_help
        self.allow_abbrev = allow_abbrev
        self._actions = []
        self._optionals = []
        self._positionals = []
        self._option_index = {}
        self._has_negative_like_options = False
        if add_help:
            self.add_argument("-h", "--help", action="help",
                              help="show this help message and exit")

    # -- registration --------------------------------------------------

    def add_argument(self, name_or_flag: str, alt: str = "", *,
                     action: str = "store", nargs: str = "",
                     const: object | None = None, default: object | None = None,
                     type: str = "str", choices: list[str] | None = None,
                     required: bool = False, help: str = "",
                     metavar: str = "", dest: str = "", version: str = "") -> None:
        if action not in _ACTIONS:
            raise ValueError(f"unknown action {action!r}")
        a: _Action = _Action()
        a.action = action
        a.nargs = nargs
        a.const = const
        a.default = default
        a.type = type
        a.choices = choices
        a.help = help
        a.metavar = metavar
        a.version = version

        a.is_positional = not name_or_flag.startswith("-")
        a.count_values()
        self._actions.append(a)
        if a.is_positional:
            if dest != "":
                raise TypeError("dest supplied twice for positional argument, did you mean metavar?")
            a.dest = name_or_flag
            a.required = nargs != "?" and nargs != "*"
            self._positionals.append(a)
            return

        a.option_strings = [name_or_flag] if alt == "" else [name_or_flag, alt]
        a.required = required
        a.dest = dest if dest != "" else self._derive_dest(a.option_strings)
        self._optionals.append(a)
        for flag in a.option_strings:
            self._option_index[flag] = a
            if _is_negative_like(flag):
                self._has_negative_like_options = True

    def _derive_dest(self, flags: list[str]) -> str:
        chosen: str = flags[0]
        for flag in flags:
            if flag.startswith("--"):
                chosen = flag
                break
        return chosen.lstrip("-").replace("-", "_")

    def add_argument_group(self, title: str = "", description: str = "") -> _ArgumentGroup:
        """Return a group whose ``.add_argument`` forwards here. The group
        does not segment the help output (deviation 8)."""
        return _ArgumentGroup(self, title, description)

    def add_mutually_exclusive_group(self, required: bool = False) -> _ArgumentGroup:
        """Return a forwarding group. Mutual exclusivity is **not**
        enforced (deviation 8)."""
        return _ArgumentGroup(self, "", "")

    # -- parsing entry points -------------------------------------------

    def parse_args(self, args: list[str] | None = None) -> Namespace:
        result: tuple[Namespace, list[str]] = self.parse_known_args(args)
        if len(result[1]) > 0:
            self.error("unrecognized arguments: " + " ".join(result[1]))
        return result[0]

    def parse_known_args(self, args: list[str] | None = None) -> tuple[Namespace, list[str]]:
        argv: list[str] = sys.argv[1:] if args is None else args
        ns: Namespace = Namespace()
        for a in self._actions:
            self._seed_default(a, ns)
        seen: list[_Action] = []
        extras: list[str] = []
        self._run_parse(argv, ns, extras, seen)
        missing: list[str] = [a.names() for a in self._actions if a.required and a not in seen]
        if len(missing) > 0:
            self.error("the following arguments are required: " + ", ".join(missing))
        return (ns, extras)

    def _seed_default(self, a: _Action, ns: Namespace) -> None:
        if a.action == "help" or a.action == "version":
            return
        value: object | None = a.default
        if value is None:
            if a.action == "store_true" or a.action == "store_false":
                value = a.action == "store_false"
            elif a.is_positional and a.nargs == "*":
                nothing: list[object] = []
                value = nothing
        ns._set(a.dest, value)

    # -- main loop -------------------------------------------------------

    def _run_parse(self, argv: list[str], ns: Namespace, extras: list[str], seen: list[_Action]) -> None:
        pending: list[_Action] = list(self._positionals)
        run: list[str] = []
        i: int = 0
        while i < len(argv):
            arg: str = argv[i]
            if arg == "--":
                self._consume_positionals(run + argv[i + 1:], len(run), False, pending, ns, extras, seen)
                return
            matches: list[_OptMatch] = self._parse_optional(arg)
            if len(matches) == 0:
                run.append(arg)
                i += 1
                continue
            if len(run) > 0:
                self._consume_positionals(run, -1, True, pending, ns, extras, seen)
                run = []
            if len(matches) > 1:
                self.error("ambiguous option: " + arg + " could match "
                           + ", ".join([m.option_string for m in matches]))
            i = self._consume_optional(matches[0], argv, i, ns, seen, extras)
        self._consume_positionals(run, -1, False, pending, ns, extras, seen)

    # -- token classification ------------------------------------------

    def _parse_optional(self, arg: str) -> list[_OptMatch]:
        """Every way to read *arg* as an optional; none when it is a positional (CPython's `_parse_optional`)."""
        if not arg.startswith("-"):
            return []
        if arg in self._option_index:
            return [_OptMatch(self._option_index[arg], arg, False, None)]
        if arg == "-":
            return []
        name, sep, text = arg.partition("=")
        explicit: str | None = text if sep != "" else None
        if name in self._option_index:
            return [_OptMatch(self._option_index[name], name, True, explicit)]

        matches: list[_OptMatch] = []
        long: bool = arg.startswith("--")
        for a in self._optionals:
            for option in a.option_strings:
                if not long and option == arg[:2]:
                    matches.append(_OptMatch(a, option, False, arg[2:]))
                elif self.allow_abbrev and option.startswith(name):
                    matches.append(_OptMatch(a, option, sep != "", explicit))
        if len(matches) > 0:
            return matches
        if " " in arg or (_is_negative_like(arg) and not self._has_negative_like_options):
            return []
        return [_OptMatch(None, arg, False, None)]

    # -- optional consumption ----------------------------------------------

    def _consume_optional(self, m: _OptMatch, argv: list[str], i: int, ns: Namespace,
                          seen: list[_Action], extras: list[str]) -> int:
        """Applies the optional at *i* and returns the index of the next token."""
        found: _Action | None = m.action
        if found is None:
            extras.append(argv[i])
            return i + 1
        action: _Action = found
        option: str = m.option_string
        separate: bool = m.separate
        explicit: str | None = m.explicit

        # `-abc` is `-a -b -c` for as long as the options take no value.
        while explicit is not None and action.most == 0:
            if separate or explicit.startswith("-"):
                self.error(f"argument {action.names()}: ignored explicit argument {explicit!r}")
            self._apply(action, [], ns, seen)
            option = "-" + explicit[:1]
            if option not in self._option_index:
                extras.append("-" + explicit)
                return i + 1
            action = self._option_index[option]
            separate = explicit[1:2] == "="
            explicit = explicit[2:] if separate else explicit[1:]
            if explicit == "" and not separate:
                explicit = None

        values: list[str] = []
        if explicit is not None:
            values.append(explicit)
        else:
            for candidate in argv[i + 1:]:
                if len(values) == action.most or candidate == "--" or len(self._parse_optional(candidate)) > 0:
                    break
                values.append(candidate)
        if len(values) < action.fewest:
            self.error("argument " + action.names() + ": expected " + self._expected_phrase(action))
        self._apply(action, values, ns, seen)
        return i + 1 if explicit is not None else i + 1 + len(values)

    def _expected_phrase(self, a: _Action) -> str:
        if a.nargs == "":
            return "one argument"
        if a.nargs == "+":
            return "at least one argument"
        return a.nargs + (" argument" if a.fewest == 1 else " arguments")

    # -- positional consumption --------------------------------------------

    def _consume_positionals(self, run: list[str], dashes: int, before_option: bool, pending: list[_Action],
                             ns: Namespace, extras: list[str], seen: list[_Action]) -> None:
        """Hands *run* to as many of the *pending* positionals as it is enough for, each taking all it can; what is
        left goes to *extras*. A `--` stood before `run[dashes]`; it belongs to the positionals that reach it. The
        last ones that got nothing stay pending when *before_option*: arguments for them may follow the option."""
        needed: int = 0
        matched: int = 0
        for a in pending:
            if needed + a.fewest > len(run):
                break
            needed += a.fewest
            matched += 1
        at: int = 0
        served: int = 0
        for i, a in enumerate(pending[:matched]):
            needed -= a.fewest
            take: int = min(a.most, len(run) - at - needed)
            if take > 0:
                self._apply(a, run[at:at + take], ns, seen)
                served = i + 1
            at += take
        del pending[:served if before_option and at == len(run) else matched]
        if dashes > at or (dashes == at and matched == 0):
            extras.extend(run[at:dashes])
            extras.append("--")
            at = dashes
        extras.extend(run[at:])

    # -- value conversion ------------------------------------------------

    def _convert(self, a: _Action, text: str) -> object:
        value: object = text
        try:
            if a.type == "int":
                value = int(text)
            elif a.type == "float":
                value = float(text)
            elif a.type == "bool":
                value = text != ""
        except (ValueError, OverflowError):
            self.error(f"argument {a.names()}: invalid {a.type} value: {text!r}")
        choices: list[str] | None = a.choices
        if choices is not None and text not in choices:
            self.error(f"argument {a.names()}: invalid choice: {text!r} (choose from {', '.join([repr(c) for c in choices])})")
        return value

    # -- effects -------------------------------------------------------

    def _apply(self, a: _Action, texts: list[str], ns: Namespace, seen: list[_Action]) -> None:
        if a not in seen:
            seen.append(a)
        if a.action == "help":
            self.print_help()
            sys.exit(0)
        if a.action == "version":
            sys.stdout.write((a.version if a.version != "" else self.prog) + "\n")
            sys.exit(0)

        value: object | None = None
        if a.action == "store_true" or a.action == "store_false":
            value = a.action == "store_true"
        elif a.action == "count":
            before: object | None = ns.get(a.dest)
            value = 1 if before is None else cast(int, before) + 1
        elif a.action == "store_const" or (a.nargs == "?" and len(texts) == 0):
            value = a.const
        elif a.nargs == "" or a.nargs == "?":
            value = self._convert(a, texts[0])
        else:
            value = [self._convert(a, text) for text in texts]

        if a.action == "append":
            grown: list[object] = []
            earlier: object | None = ns.get(a.dest)
            if earlier is not None:
                grown.extend(cast(list[object], earlier))
            if value is not None:
                grown.append(value)
            value = grown
        ns._set(a.dest, value)

    # -- errors / exit -----------------------------------------------------

    def error(self, message: str) -> NoReturn:
        """Print usage and ``"{prog}: error: {message}"`` to stderr, then
        ``sys.exit(2)`` (which raises ``SystemExit``)."""
        sys.stderr.write(self.format_usage())
        sys.stderr.write(self.prog + ": error: " + message + "\n")
        sys.exit(2)

    def exit(self, status: int = 0, message: str = "") -> NoReturn:
        sys.stderr.write(message)
        sys.exit(status)

    # -- help / usage text -----------------------------------------------

    def print_usage(self) -> None:
        sys.stdout.write(self.format_usage())

    def print_help(self) -> None:
        sys.stdout.write(self.format_help())

    def format_usage(self) -> str:
        parts: list[str] = ["usage:", self.prog]
        for a in self._optionals:
            body: str = a.option_strings[0] + self._values_text(a)
            parts.append(body if a.required else "[" + body + "]")
        for a in self._positionals:
            parts.append(self._values_text(a).lstrip())
        return " ".join(parts) + "\n"

    def format_help(self) -> str:
        out: str = self.format_usage() + "\n"
        if len(self.description) > 0:
            out += self.description + "\n\n"
        if len(self._positionals) > 0:
            out += "positional arguments:\n"
            for a in self._positionals:
                out += "  " + self._metavar_for(a) + "\n" + self._help_text(a)
        if len(self._optionals) > 0:
            out += "\noptions:\n"
            for a in self._optionals:
                out += "  " + ", ".join(a.option_strings) + self._values_text(a) + "\n" + self._help_text(a)
        if len(self.epilog) > 0:
            out += "\n" + self.epilog + "\n"
        return out

    def _help_text(self, a: _Action) -> str:
        return "    " + a.help + "\n" if a.help != "" else ""

    def _metavar_for(self, a: _Action) -> str:
        if a.metavar != "":
            return a.metavar
        return a.dest if a.is_positional else a.dest.upper()

    def _values_text(self, a: _Action) -> str:
        """The values *a* takes as usage shows them, each after a space; nothing for one that takes none."""
        name: str = self._metavar_for(a)
        if a.nargs == "?":
            return " [" + name + "]"
        if a.nargs == "*":
            return " [" + name + " ...]"
        if a.nargs == "+":
            return " " + name + " [" + name + " ...]"
        return (" " + name) * a.most


# --- argument groups ----------------------------------------------------

class _ArgumentGroup:
    """A thin forwarder returned by ``add_argument_group`` /
    ``add_mutually_exclusive_group``. Every method just calls through to
    the owning parser -- grouping is display-only (and currently not
    rendered separately), and mutual exclusivity is not enforced. See the
    module docstring's deviation (8)."""

    title: str
    description: str
    _parser: ArgumentParser

    def __init__(self, parser: ArgumentParser, title: str, description: str) -> None:
        self._parser = parser
        self.title = title
        self.description = description

    def add_argument(self, name_or_flag: str, alt: str = "", *,
                     action: str = "store", nargs: str = "",
                     const: object | None = None, default: object | None = None,
                     type: str = "str", choices: list[str] | None = None,
                     required: bool = False, help: str = "",
                     metavar: str = "", dest: str = "", version: str = "") -> None:
        self._parser.add_argument(name_or_flag, alt, action=action, nargs=nargs,
                                  const=const, default=default, type=type,
                                  choices=choices, required=required, help=help,
                                  metavar=metavar, dest=dest, version=version)
