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
   ns.get("files"))``, ...). ``dest in ns`` reports whether a value was
   stored. This is the primary, structural deviation.
2. **One name/flag per call, plus an optional second alias.**
   ``add_argument`` takes a single ``name_or_flag`` and an optional
   positional ``alt`` (so ``add_argument("-v", "--verbose")`` works), not
   CPython's fully variadic ``*name_or_flags``. Three or more aliases for
   one option are unsupported.
3. **``type`` is a string selector, not CPython's ``type`` callable.**
   ``"str"`` / ``"int"`` / ``"float"`` / ``"bool"`` only. The parameter
   keeps CPython's name ``type`` (a class data member / parameter / local
   named ``type`` no longer collides with the per-class nested
   type-descriptor, which codegen now mangles to ``type_npy7``). There is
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
   ``list[object]`` internally; the caller ``cast``s it back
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

``_Action``'s value fields and the ``add_argument`` parameters are named
``const`` / ``default`` verbatim -- both are C++ keywords, but the general
reserved-identifier mangler (``cpp_safe_identifier``,
``src/codegen/type_mapping.cpp``) emits every such field / parameter /
local with a ``_npy7`` suffix, so no defensive renaming is needed.

No C++ glue: this is ordinary NatPy Python over ``str`` / ``list`` /
``dict`` and the ``sys`` module.
"""
from __future__ import annotations

import sys
from typing import NoReturn, cast

_NARGS_INF: int = 1000000


# --- object boxing --------------------------------------------------------
#
# `Namespace` stores everything as `object` in one `dict[str, object]`.
# `object` is non-nullable in NatPy, so an absent value is simply a missing
# key (`dict.get` then returns `None`), never a stored `None`.

def _box_str(x: str) -> object:
    v: object = x
    return v


def _box_int(x: int) -> object:
    v: object = x
    return v


def _box_float(x: float) -> object:
    v: object = x
    return v


def _box_bool(x: bool) -> object:
    v: object = x
    return v


def _box_list(x: list[object]) -> object:
    v: object = x
    return v


def _is_digit_char(c: str) -> bool:
    o: int = ord(c)
    return o >= 48 and o <= 57


def _basename(p: str) -> str:
    cut: int = 0
    i: int = 0
    n: int = len(p)
    while i < n:
        c: str = p[i]
        if c == "/" or c == "\\":
            cut = i + 1
        i += 1
    return p[cut:]


def _default_prog() -> str:
    a: list[str] = sys.argv
    p: str = ""
    if len(a) > 0:
        p = a[0]
    return _basename(p)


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


class _OptMatch:
    """Result of classifying one token as an optional. ``action is None``
    means "looks like an option but is unknown" (goes to the extras list);
    ``ambiguous`` means a prefix matched more than one long option."""

    action: _Action | None
    option_string: str
    explicit_arg: str
    has_explicit: bool
    ambiguous: bool

    def __init__(self, action: _Action | None, option_string: str,
                 explicit_arg: str, has_explicit: bool, ambiguous: bool) -> None:
        self.action = action
        self.option_string = option_string
        self.explicit_arg = explicit_arg
        self.has_explicit = has_explicit
        self.ambiguous = ambiguous


# --- Namespace ------------------------------------------------------------

class Namespace:
    """The parsed-argument result. NatPy has no ``setattr``/dynamic
    attributes, so values live in a ``dict[str, object]`` read through
    ``get`` -- see the module docstring's deviation (1). Everything is
    stored boxed as ``object``; the caller ``cast``s each value back to
    the type it declared."""

    _values: dict[str, object]

    def __init__(self) -> None:
        self._values = {}

    def get(self, dest: str) -> object | None:
        """The raw boxed value for *dest*, or ``None`` if it was never
        set (an absent optional with no default, ``nargs='?'`` with no
        ``const``, ...)."""
        if dest not in self._values:
            return None
        return self._values[dest]

    def __contains__(self, dest: str) -> bool:
        return dest in self._values

    def _set(self, dest: str, value: object) -> None:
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
    _has_neg_number_opts: bool

    def __init__(self, prog: str = "", description: str = "", epilog: str = "",
                 add_help: bool = True, allow_abbrev: bool = True) -> None:
        self.prog = prog if len(prog) > 0 else _default_prog()
        self.description = description
        self.epilog = epilog
        self.add_help = add_help
        self.allow_abbrev = allow_abbrev
        self._actions = []
        self._optionals = []
        self._positionals = []
        self._option_index = {}
        self._has_neg_number_opts = False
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

        is_pos: bool = not name_or_flag.startswith("-")
        if is_pos:
            a.is_positional = True
            a.option_strings = []
            a.dest = dest if len(dest) > 0 else name_or_flag
            self._actions.append(a)
            self._positionals.append(a)
            return

        flags: list[str] = [name_or_flag]
        if len(alt) > 0:
            flags.append(alt)
        a.is_positional = False
        a.required = required
        a.option_strings = flags
        if len(dest) > 0:
            a.dest = dest
        else:
            a.dest = self._derive_dest(flags)

        self._actions.append(a)
        self._optionals.append(a)
        fi: int = 0
        while fi < len(flags):
            f: str = flags[fi]
            self._option_index[f] = a
            if len(f) >= 2 and f[0] == "-" and _is_digit_char(f[1]):
                self._has_neg_number_opts = True
            fi += 1
        return

    def _derive_dest(self, flags: list[str]) -> str:
        chosen: str = flags[0]
        fi: int = 0
        while fi < len(flags):
            if flags[fi].startswith("--"):
                chosen = flags[fi]
                break
            fi += 1
        while chosen.startswith("-"):
            chosen = chosen[1:]
        return chosen.replace("-", "_")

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
        ns: Namespace = result[0]
        extras: list[str] = result[1]
        if len(extras) > 0:
            self.error("unrecognized arguments: " + " ".join(extras))
        return ns

    def parse_known_args(self, args: list[str] | None = None) -> tuple[Namespace, list[str]]:
        argv: list[str] = []
        if args is not None:
            argv = args
        else:
            argv = sys.argv[1:]
        ns: Namespace = Namespace()
        seen: list[str] = []
        extras: list[str] = []

        ai: int = 0
        while ai < len(self._actions):
            self._seed_default(self._actions[ai], ns)
            ai += 1

        self._run_parse(argv, ns, extras, seen)

        missing: list[str] = []
        mi: int = 0
        while mi < len(self._actions):
            act: _Action = self._actions[mi]
            mi += 1
            if act.action == "help" or act.action == "version":
                continue
            if act.dest in seen:
                continue
            if act.is_positional:
                if act.nargs == "?" or act.nargs == "*":
                    continue
                missing.append(self._action_name(act))
            elif act.required:
                missing.append(self._action_name(act))
        if len(missing) > 0:
            self.error("the following arguments are required: " + ", ".join(missing))

        return (ns, extras)

    # -- default seeding ---------------------------------------------------

    def _seed_default(self, a: _Action, ns: Namespace) -> None:
        if a.action == "help" or a.action == "version":
            return
        dv: object | None = a.default
        if dv is not None:
            ns._set(a.dest, dv)
            return
        if a.action == "store_true":
            ns._set(a.dest, _box_bool(False))
            return
        if a.action == "store_false":
            ns._set(a.dest, _box_bool(True))
            return
        if a.is_positional and a.nargs == "*":
            empty: list[object] = []
            ns._set(a.dest, _box_list(empty))
            return
        # `store`/`append`/`count`/`store_const` with no explicit default:
        # leave the key absent so `ns.get(...)` reports `None`, exactly as
        # CPython leaves the attribute at its `None` default.

    # -- main loop -------------------------------------------------------

    def _run_parse(self, argv: list[str], ns: Namespace,
                   extras: list[str], seen: list[str]) -> None:
        pending: list[_Action] = []
        pi: int = 0
        while pi < len(self._positionals):
            pending.append(self._positionals[pi])
            pi += 1

        i: int = 0
        n: int = len(argv)
        double_dash: bool = False
        while i < n:
            arg: str = argv[i]
            if not double_dash and arg == "--":
                double_dash = True
                i += 1
                continue
            if double_dash:
                run: list[str] = []
                while i < n:
                    run.append(argv[i])
                    i += 1
                self._consume_positionals(run, pending, ns, extras, seen)
                break

            m: _OptMatch | None = self._parse_optional(arg)
            if m is None:
                prun: list[str] = []
                while i < n:
                    a2: str = argv[i]
                    if a2 == "--":
                        break
                    if self._parse_optional(a2) is not None:
                        break
                    prun.append(a2)
                    i += 1
                self._consume_positionals(prun, pending, ns, extras, seen)
                continue

            if m.ambiguous:
                self.error("ambiguous option: " + arg)
                return
            if m.action is None:
                extras.append(arg)
                i += 1
                continue
            i += self._consume_optional(m, argv, i, ns, seen, extras)
        return

    # -- token classification ------------------------------------------

    def _parse_optional(self, arg: str) -> _OptMatch | None:
        if len(arg) == 0 or arg[0] != "-":
            return None
        if arg == "-":
            return None
        if arg == "--":
            return None

        if arg in self._option_index:
            return _OptMatch(self._option_index[arg], arg, "", False, False)

        if "=" in arg:
            parts: tuple[str, str, str] = arg.partition("=")
            head: str = parts[0]
            tail: str = parts[2]
            if head in self._option_index:
                return _OptMatch(self._option_index[head], head, tail, True, False)
            if self.allow_abbrev and head.startswith("--"):
                am: _OptMatch | None = self._abbrev_match(head, tail, True)
                if am is not None:
                    return am

        if self.allow_abbrev and arg.startswith("--"):
            am2: _OptMatch | None = self._abbrev_match(arg, "", False)
            if am2 is not None:
                return am2

        if len(arg) >= 2 and arg[0] == "-" and arg[1] != "-":
            shortopt: str = arg[0:2]
            if shortopt in self._option_index:
                rest: str = arg[2:]
                return _OptMatch(self._option_index[shortopt], shortopt, rest, len(rest) > 0, False)

        if self._is_negative_number(arg) and not self._has_neg_number_opts:
            return None

        # Starts with '-', matches nothing: an unknown optional. Reported
        # as an extra by the caller (parse_known_args) or as
        # "unrecognized arguments" (parse_args).
        return _OptMatch(None, arg, "", False, False)

    def _abbrev_match(self, prefix: str, tail: str, has_explicit: bool) -> _OptMatch | None:
        matched_actions: list[_Action] = []
        matched_strings: list[str] = []
        for key in self._option_index.keys():
            if not key.startswith("--"):
                continue
            if not key.startswith(prefix):
                continue
            act: _Action = self._option_index[key]
            already: bool = False
            j: int = 0
            while j < len(matched_actions):
                if matched_actions[j] is act:
                    already = True
                j += 1
            if not already:
                matched_actions.append(act)
                matched_strings.append(key)
        if len(matched_actions) == 1:
            return _OptMatch(matched_actions[0], matched_strings[0], tail, has_explicit, False)
        if len(matched_actions) > 1:
            return _OptMatch(None, prefix, "", False, True)
        return None

    def _is_negative_number(self, s: str) -> bool:
        if len(s) < 2 or s[0] != "-":
            return False
        seen_dot: bool = False
        seen_digit: bool = False
        i: int = 1
        while i < len(s):
            c: str = s[i]
            if c == ".":
                if seen_dot:
                    return False
                seen_dot = True
            elif _is_digit_char(c):
                seen_digit = True
            else:
                return False
            i += 1
        return seen_digit

    def _looks_like_option(self, s: str) -> bool:
        if len(s) == 0 or s[0] != "-":
            return False
        if s == "-":
            return False
        if s in self._option_index:
            return True
        if self._is_negative_number(s) and not self._has_neg_number_opts:
            return False
        if " " in s:
            return False
        return True

    # -- optional consumption ----------------------------------------------

    def _consume_optional(self, m: _OptMatch, argv: list[str], i: int,
                          ns: Namespace, seen: list[str], extras: list[str]) -> int:
        action: _Action = cast(_Action, m.action)
        optstr: str = m.option_string
        explicit_val: str = m.explicit_arg
        has_explicit: bool = m.has_explicit

        # Peel a combined short-flag cluster: `-abc` arrives as
        # (action for -a, "-a", "bc", True). Each zero-arg short option in
        # the tail is applied in turn.
        while self._takes_no_value(action) and has_explicit and len(optstr) == 2 and optstr[1] != "-":
            self._apply(action, [], ns, seen)
            nxt: str = "-" + explicit_val
            m2: _OptMatch | None = self._parse_optional(nxt)
            if m2 is None or m2.action is None:
                extras.append(nxt)
                return 1
            action = cast(_Action, m2.action)
            optstr = m2.option_string
            explicit_val = m2.explicit_arg
            has_explicit = m2.has_explicit

        if self._takes_no_value(action):
            if has_explicit:
                self.error("argument " + optstr + ": ignored explicit argument '" + explicit_val + "'")
                return 1
            self._apply(action, [], ns, seen)
            return 1

        lo: int = self._nargs_min(action)
        hi: int = self._nargs_max(action)
        values: list[str] = []
        consumed: int = 1
        if has_explicit:
            values.append(explicit_val)
        else:
            j: int = i + 1
            while j < len(argv) and len(values) < hi:
                cand: str = argv[j]
                if cand == "--":
                    break
                if self._looks_like_option(cand):
                    break
                values.append(cand)
                j += 1
            consumed = j - i

        if len(values) == 0 and action.nargs == "?":
            if action.dest not in seen:
                seen.append(action.dest)
            cv0: object | None = action.const
            if cv0 is not None:
                ns._set(action.dest, cv0)
            return consumed

        if len(values) < lo:
            self.error("argument " + optstr + ": expected " + self._expected_phrase(lo, hi))
            return consumed

        converted: list[object] = []
        vi: int = 0
        while vi < len(values):
            converted.append(self._convert(action, optstr, values[vi]))
            vi += 1
        self._apply(action, converted, ns, seen)
        return consumed

    def _takes_no_value(self, a: _Action) -> bool:
        act: str = a.action
        return (act == "store_true" or act == "store_false" or act == "store_const"
                or act == "count" or act == "help" or act == "version")

    def _nargs_min(self, a: _Action) -> int:
        ng: str = a.nargs
        if ng == "" or ng == "+":
            return 1
        if ng == "?" or ng == "*":
            return 0
        return int(ng)

    def _nargs_max(self, a: _Action) -> int:
        ng: str = a.nargs
        if ng == "":
            return 1
        if ng == "?":
            return 1
        if ng == "*" or ng == "+":
            return _NARGS_INF
        return int(ng)

    def _expected_phrase(self, lo: int, hi: int) -> str:
        if lo == 1 and hi == 1:
            return "one argument"
        if lo == hi:
            return str(lo) + " arguments"
        if lo == 1:
            return "at least one argument"
        return "at least " + str(lo) + " arguments"

    # -- positional consumption --------------------------------------------

    def _consume_positionals(self, run: list[str], pending: list[_Action],
                             ns: Namespace, extras: list[str], seen: list[str]) -> None:
        idx: int = 0
        while len(pending) > 0 and idx < len(run):
            action: _Action = pending[0]
            remaining: int = len(run) - idx
            later_min: int = 0
            k: int = 1
            while k < len(pending):
                later_min += self._pos_min(pending[k])
                k += 1
            take: int = self._decide_take(action, remaining, later_min)
            if take < self._pos_min(action):
                break
            vals: list[str] = []
            vi: int = 0
            while vi < take:
                vals.append(run[idx + vi])
                vi += 1
            idx += take
            converted: list[object] = []
            ci: int = 0
            name: str = self._action_name(action)
            while ci < len(vals):
                converted.append(self._convert(action, name, vals[ci]))
                ci += 1
            self._apply_positional(action, converted, ns, seen)
            pending.pop(0)
        while idx < len(run):
            extras.append(run[idx])
            idx += 1
        return

    def _pos_min(self, a: _Action) -> int:
        ng: str = a.nargs
        if ng == "" or ng == "+":
            return 1
        if ng == "?" or ng == "*":
            return 0
        return int(ng)

    def _decide_take(self, a: _Action, remaining: int, later_min: int) -> int:
        ng: str = a.nargs
        if ng == "" or ng == "?":
            return 1 if remaining - later_min >= 1 else 0
        if ng == "*" or ng == "+":
            t: int = remaining - later_min
            return t if t > 0 else 0
        return int(ng)

    def _apply_positional(self, a: _Action, converted: list[object],
                          ns: Namespace, seen: list[str]) -> None:
        if a.dest not in seen:
            seen.append(a.dest)
        if a.nargs == "" or a.nargs == "?":
            if len(converted) > 0:
                ns._set(a.dest, converted[0])
        else:
            ns._set(a.dest, _box_list(converted))

    # -- value conversion ------------------------------------------------

    def _convert(self, a: _Action, name: str, text: str) -> object:
        chopt: list[str] | None = a.choices
        if chopt is not None:
            ch: list[str] = cast(list[str], chopt)
            if text not in ch:
                self.error("argument " + name + ": invalid choice: '" + text
                           + "' (choose from " + ", ".join(ch) + ")")
        t: str = a.type
        if t == "int":
            iv: int = 0
            try:
                iv = int(text)
            except ValueError:
                self.error("argument " + name + ": invalid int value: '" + text + "'")
            return _box_int(iv)
        if t == "float":
            fv: float = 0.0
            try:
                fv = float(text)
            except ValueError:
                self.error("argument " + name + ": invalid float value: '" + text + "'")
            return _box_float(fv)
        if t == "bool":
            return _box_bool(len(text) > 0)
        return _box_str(text)

    # -- effects -------------------------------------------------------

    def _apply(self, a: _Action, converted: list[object],
               ns: Namespace, seen: list[str]) -> None:
        if a.dest not in seen:
            seen.append(a.dest)
        act: str = a.action

        if act == "store_true":
            ns._set(a.dest, _box_bool(True))
            return
        if act == "store_false":
            ns._set(a.dest, _box_bool(False))
            return
        if act == "store_const":
            cv: object | None = a.const
            if cv is not None:
                ns._set(a.dest, cv)
            return
        if act == "count":
            cur: object | None = ns.get(a.dest)
            base: int = 0
            if cur is not None:
                base = cast(int, cur)
            ns._set(a.dest, _box_int(base + 1))
            return
        if act == "help":
            self.print_help()
            sys.exit(0)
            return
        if act == "version":
            v: str = a.version if len(a.version) > 0 else self.prog
            sys.stdout.write(v + "\n")
            sys.exit(0)
            return
        if act == "append":
            cur2: object | None = ns.get(a.dest)
            lst: list[object] = []
            if cur2 is not None:
                lst = cast(list[object], cur2)
            if a.nargs == "" or a.nargs == "?":
                if len(converted) > 0:
                    lst.append(converted[0])
            else:
                sub: list[object] = []
                si: int = 0
                while si < len(converted):
                    sub.append(converted[si])
                    si += 1
                lst.append(_box_list(sub))
            ns._set(a.dest, _box_list(lst))
            return

        # plain "store"
        if a.nargs == "" or a.nargs == "?":
            ns._set(a.dest, converted[0])
        else:
            ns._set(a.dest, _box_list(converted))

    def _action_name(self, a: _Action) -> str:
        if a.is_positional:
            return a.metavar if len(a.metavar) > 0 else a.dest
        fi: int = 0
        while fi < len(a.option_strings):
            if a.option_strings[fi].startswith("--"):
                return a.option_strings[fi]
            fi += 1
        return a.option_strings[0]

    # -- errors / exit -----------------------------------------------------

    def error(self, message: str) -> NoReturn:
        """Print usage and ``"{prog}: error: {message}"`` to stderr, then
        ``sys.exit(2)`` (which raises ``SystemExit``)."""
        sys.stderr.write(self.format_usage())
        sys.stderr.write(self.prog + ": error: " + message + "\n")
        sys.exit(2)

    def exit(self, status: int = 0, message: str = "") -> NoReturn:
        if len(message) > 0:
            sys.stderr.write(message)
        sys.exit(status)

    # -- help / usage text -----------------------------------------------

    def print_usage(self) -> None:
        sys.stdout.write(self.format_usage())

    def print_help(self) -> None:
        sys.stdout.write(self.format_help())

    def format_usage(self) -> str:
        parts: list[str] = ["usage:", self.prog]
        oi: int = 0
        while oi < len(self._optionals):
            parts.append(self._format_optional_usage(self._optionals[oi]))
            oi += 1
        pi: int = 0
        while pi < len(self._positionals):
            parts.append(self._format_positional_usage(self._positionals[pi]))
            pi += 1
        return " ".join(parts) + "\n"

    def format_help(self) -> str:
        out: str = self.format_usage() + "\n"
        if len(self.description) > 0:
            out += self.description + "\n\n"
        if len(self._positionals) > 0:
            out += "positional arguments:\n"
            pi: int = 0
            while pi < len(self._positionals):
                a: _Action = self._positionals[pi]
                out += "  " + self._metavar_for(a) + "\n"
                if len(a.help) > 0:
                    out += "    " + a.help + "\n"
                pi += 1
        if len(self._optionals) > 0:
            out += "\noptions:\n"
            oi: int = 0
            while oi < len(self._optionals):
                a2: _Action = self._optionals[oi]
                line: str = "  " + ", ".join(a2.option_strings)
                if not self._takes_no_value(a2):
                    line += " " + self._nargs_metavar(a2, self._metavar_for(a2))
                out += line + "\n"
                if len(a2.help) > 0:
                    out += "    " + a2.help + "\n"
                oi += 1
        if len(self.epilog) > 0:
            out += "\n" + self.epilog + "\n"
        return out

    def _metavar_for(self, a: _Action) -> str:
        if len(a.metavar) > 0:
            return a.metavar
        if a.is_positional:
            return a.dest
        return a.dest.upper()

    def _nargs_metavar(self, a: _Action, mv: str) -> str:
        ng: str = a.nargs
        if ng == "?":
            return "[" + mv + "]"
        if ng == "*":
            return "[" + mv + " ...]"
        if ng == "+":
            return mv + " [" + mv + " ...]"
        if ng == "":
            return mv
        count: int = int(ng)
        pieces: list[str] = []
        c: int = 0
        while c < count:
            pieces.append(mv)
            c += 1
        return " ".join(pieces)

    def _format_optional_usage(self, a: _Action) -> str:
        opt: str = a.option_strings[0]
        body: str = opt
        if not self._takes_no_value(a):
            body = opt + " " + self._nargs_metavar(a, self._metavar_for(a))
        if a.required:
            return body
        return "[" + body + "]"

    def _format_positional_usage(self, a: _Action) -> str:
        return self._nargs_metavar(a, self._metavar_for(a))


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
