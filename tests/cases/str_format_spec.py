# natpy-test: kind=case expect=run
# summary: Python's format-spec mini-language ({:.2f}, {:>10}, {:,}, {:#x}, ...) and
#   attribute/index access in replacement fields ({0.x}, {0[1]}, {p[key]}), across every
#   formatting entry point: a literal str.format() (lowered at compile time), a non-literal
#   str.format() template (runtime interpreter), f-strings, and the format() builtin.
#   Also !r/!s/!a conversions, nested {:{w}.{p}f} specs, float repr, and CPython's errors.
from __future__ import annotations
from test_registry import ITestRegistry


class Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def __repr__(self) -> str:
        return "Point(" + str(self.x) + ", " + str(self.y) + ")"

    def describe(self) -> str:
        return "{0.x},{0.y}".format(self)


class Segment:
    start: Point
    end: Point
    tags: list[str]

    def __init__(self, start: Point, end: Point) -> None:
        self.start = start
        self.end = end
        self.tags = ["a", "b"]


_calls: list[int] = []


def counted(v: int) -> int:
    _calls.append(v)
    return v


def test_int_specs() -> None:
    assert "{:5d}|{:<5}|{:^5}|{:>5}".format(42, 42, 42, 42) == "   42|42   | 42  |   42"
    assert "{:05d} {:+d} {: d} {:+d}".format(42, 42, 42, -42) == "00042 +42  42 -42"
    assert "{:,} {:_} {:010,}".format(1234567, 1234567, 1234) == "1,234,567 1_234_567 00,001,234"
    assert "{:b} {:o} {:x} {:X}".format(10, 64, 255, 255) == "1010 100 ff FF"
    assert "{:#b} {:#o} {:#x} {:#X} {:#010x}".format(10, 64, 255, 255, 255) == "0b1010 0o100 0xff 0XFF 0x000000ff"
    assert "{:_b} {:c} {:*^9}".format(255, 65, -7) == "1111_1111 A ***-7****"
    assert "{:=+6} {:.2f} {:e} {:%}".format(5, 5, 5, 1) == "+    5 5.00 5.000000e+00 100.000000%"
    assert "{:n} {:d}".format(1234, -0) == "1234 0"


def test_float_specs() -> None:
    assert "{:.2f} {:8.3f} {:<8.1f}|".format(3.14159, 2.5, 2.25) == "3.14    2.500 2.2     |"
    assert "{:,.2f} {:010,.2f}".format(1234567.891, 1.5) == "1,234,567.89 000,001.50"
    assert "{:e} {:.2E} {:g} {:g} {:G}".format(1234.5, 1234.5, 0.00001234, 123456789.0, 1e-10) == (
        "1.234500e+03 1.23E+03 1.234e-05 1.23457e+08 1E-10"
    )
    assert "{:#g} {:#.0f} {:#.0e}".format(1.5, 3.0, 3.0) == "1.50000 3. 3.e+00"
    assert "{:.1%} {:%}".format(0.256, 0.25) == "25.6% 25.000000%"
    assert "{:.3} {:.3} {:.3} {:.0} {}".format(5.0, 100.0, 1e20, 5.0, 1.0) == "5.0 1e+02 1e+20 5e+00 1.0"
    assert "{:z.2f} {:.2f} {:+.1f} {: .1f}".format(-0.0001, -0.0001, 1.0, 1.0) == "0.00 -0.00 +1.0  1.0"
    assert "{:10} {:<10}|".format(1.0, -2.5) == "       1.0 -2.5      |"
    inf: float = float("inf")
    nan: float = float("nan")
    assert "{:f} {:+F} {:010} {}".format(inf, inf, -inf, nan) == "inf +INF -000000inf nan"


def test_fractional_grouping() -> None:
    assert "{:.4_f}|{:._f}|{:,.7,f}".format(1234.56789, 1234.56789, 1234.5678912) == (
        "1234.567_9|1234.567_890|1,234.567,891,2"
    )
    assert f"{12.3456789:.6_e}|{0.123456789:.8_%}|{5:.3_f}" == "1.234_568e+01|12.345_678_90%|5.000"


def test_c_overflow() -> None:
    raised: bool = False
    try:
        format(-1, "c")
    except OverflowError as e:
        raised = str(e) == "%c arg not in range(0x110000)"
    assert raised


def test_float_repr() -> None:
    assert str(1e16) == "1e+16"
    assert str(123456789012345680.0) == "1.2345678901234568e+17"
    assert str(1e-5) == "1e-05"
    assert str(0.0001) == "0.0001"
    assert str(1234567.0) == "1234567.0"
    assert repr(-0.0) == "-0.0"
    assert str(0.1 + 0.2) == "0.30000000000000004"


def test_str_and_bool_specs() -> None:
    assert "[{:10}] [{:>10}] [{:^10}] [{:*<7}]".format("left", "right", "mid", "ab") == (
        "[left      ] [     right] [   mid    ] [ab*****]"
    )
    assert "{:.3} {:>6.2} {:05} {:s}".format("abcdef", "xyz", "ab", "s") == "abc     xy ab000 s"
    assert "{:*^9}|{:.2}".format("héllo", "héllo") == "**héllo**|hé"
    assert "{:→>5}".format("é") == "→→→→é"
    assert "{} {:>6} {:d} {:+}".format(True, True, False, True) == "True      1 0 +1"


def test_attribute_and_index_access() -> None:
    p: Point = Point(3, 4)
    assert "{0.x}-{0.y}".format(p) == "3-4"
    assert "({p.x}, {p.y})".format(p=p) == "(3, 4)"
    assert "{.x:>4}|{.y:<4}|".format(p, p) == "   3|4   |"
    xs: list[int] = [10, 20, 30]
    assert "{0[0]} {0[2]} {1[1]:03d}".format(xs, xs) == "10 30 020"
    d: dict[str, int] = {"a": 1, "b": 2}
    assert "{0[a]}+{0[b]}".format(d) == "1+2"
    assert "{m[b]:>3}".format(m=d) == "  2"
    t: tuple[str, int] = ("n", 7)
    assert "{0[0]}={0[1]}".format(t) == "n=7"
    s: Segment = Segment(Point(1, 2), Point(5, 6))
    assert "{0.start.x},{0.start.y}->{0.end.x},{0.end.y} {0.tags[1]}".format(s) == "1,2->5,6 b"
    grid: list[list[int]] = [[1, 2], [3, 4]]
    assert "{0[1][0]}".format(grid) == "3"
    assert p.describe() == "3,4"


def test_conversions() -> None:
    assert "{0!r} {0!s} {0}".format("hi") == "'hi' hi hi"
    assert "{!r:>8}|{!s:<4}|".format("a", 5) == "     'a'|5   |"
    assert "{0!a} {0!r}".format("é") == "'\\xe9' 'é'"
    p: Point = Point(1, 2)
    assert "{0!r}|{0.x!r}".format(p) == "Point(1, 2)|1"
    assert f"{p!r} {'x'!r:>5} {'é'!a}" == "Point(1, 2)   'x' '\\xe9'"


def test_nested_specs() -> None:
    assert "{:{}}|".format("ab", 5) == "ab   |"
    assert "{0:{w}.{p}f}".format(3.14159, w=8, p=3) == "   3.142"
    assert "{:{}{}{}}".format(42, "*", ">", 6) == "****42"
    w: int = 7
    prec: int = 2
    assert f"{2.71828:{w}.{prec}f}|{'x':{'^'}{w}}|" == "   2.72|   x   |"


def test_fstring_specs() -> None:
    v: float = 1234.5678
    n: int = 255
    s: str = "hi"
    assert f"{v:,.2f} {v:e} {v:10.1f}" == "1,234.57 1.234568e+03     1234.6"
    assert f"{n:#x} {n:08b} {n:,} {n:.1f}" == "0xff 11111111 255 255.0"
    assert f"{s:>5}|{s:^6}|{s!r}" == "   hi|  hi  |'hi'"
    assert f"{True} {1.0} {False:d} {0.5}" == "True 1.0 0 0.5"
    maybe: int | None = 12
    assert f"{maybe:>4}" == "  12"
    p: Point = Point(8, 9)
    assert f"{p.x:03d}" == "008"


def test_runtime_template() -> None:
    # A non-literal template goes through the runtime interpreter.
    templates: list[str] = ["{:>8.2f}|", "{0:,}-{0:#x}", "{name!r:^9}", "{:{}}|", "{{{0:03}}}"]
    assert templates[0].format(3.14159) == "    3.14|"
    assert templates[1].format(4096) == "4,096-0x1000"
    assert templates[2].format(name="ab") == "  'ab'   "
    assert templates[3].format("x", 4) == "x   |"
    assert templates[4].format(7) == "{007}"
    assert "{}-{}".replace("-", "+").format(1, 2) == "1+2"


def test_format_builtin() -> None:
    assert format(3.14159, ".3f") == "3.142"
    assert format(1234567, ",") == "1,234,567"
    assert format("ab", ">4") == "  ab"
    assert format(255, "#06x") == "0x00ff"
    assert format(2.5) == "2.5"
    assert format(True) == "True"
    o: object = 42
    assert format(o, "05") == "00042"
    o2: object = "s"
    assert format(o2, "^3") == " s "


def test_argument_evaluation() -> None:
    # Arguments are evaluated exactly once, in order, even when a field reads one
    # several times, out of order, or not at all.
    _calls.clear()
    assert "{1}{0}{1}".format(counted(1), counted(2), counted(3)) == "212"
    assert _calls == [1, 2, 3]
    _calls.clear()
    assert "{a}{b}{a}".format(b=counted(5), a=counted(6)) == "656"
    assert _calls == [5, 6]


def expect_error(template: str, value: object, spec: str) -> str:
    try:
        if template == "":
            format(value, spec)
        else:
            template.format(value)
    except ValueError as e:
        return "ValueError: " + str(e)
    except TypeError as e:
        return "TypeError: " + str(e)
    except IndexError as e:
        return "IndexError: " + str(e)
    return "no error"


def test_errors() -> None:
    assert expect_error("", 5, ".2") == "ValueError: Precision not allowed in integer format specifier"
    assert expect_error("", 5, "s") == "ValueError: Unknown format code 's' for object of type 'int'"
    assert expect_error("", 1.5, "d") == "ValueError: Unknown format code 'd' for object of type 'float'"
    assert expect_error("", "a", "+") == "ValueError: Sign not allowed in string format specifier"
    assert expect_error("", "a", "=5") == "ValueError: '=' alignment not allowed in string format specifier"
    assert expect_error("", "a", ",") == "ValueError: Cannot specify ',' with 's'."
    assert expect_error("", 5, ",x") == "ValueError: Cannot specify ',' with 'x'."
    assert expect_error("", 5, ",_") == "ValueError: Cannot specify both ',' and '_'."
    assert expect_error("", 5, "xx") == "ValueError: Invalid format specifier 'xx' for object of type 'int'"
    assert expect_error("", 5, ".") == "ValueError: Format specifier missing precision"
    assert expect_error("", 65, "+c") == "ValueError: Sign not allowed with integer format specifier 'c'"
    assert expect_error("", Point(1, 2), ">5") == "TypeError: unsupported format string passed to Point.__format__"
    assert expect_error("{:.2}", 5, "") == "ValueError: Precision not allowed in integer format specifier"
    assert expect_error("{", 1, "") == "ValueError: Single '{' encountered in format string"
    assert expect_error("}", 1, "") == "ValueError: Single '}' encountered in format string"
    assert expect_error("{0!x}", 1, "") == "ValueError: Unknown conversion specifier x"
    assert expect_error("{0:{0:{0}}}", 1, "") == "ValueError: Max string recursion exceeded"
    assert expect_error("{1}", 1, "") == "IndexError: Replacement index 1 out of range for positional args tuple"
    assert expect_error("{}{0}", 1, "") == (
        "ValueError: cannot switch from automatic field numbering to manual field specification"
    )
    missing: int | None = None
    raised: bool = False
    try:
        format(missing, ">5")
    except TypeError:
        raised = True
    assert raised
    assert format(missing) == "None"
    raised = False
    try:
        "{:d}".format("text")
    except ValueError:
        raised = True
    assert raised


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_int_specs, test_int_specs.__name__)
    registry.add_test_method(test_float_specs, test_float_specs.__name__)
    registry.add_test_method(test_float_repr, test_float_repr.__name__)
    registry.add_test_method(test_fractional_grouping, test_fractional_grouping.__name__)
    registry.add_test_method(test_c_overflow, test_c_overflow.__name__)
    registry.add_test_method(test_str_and_bool_specs, test_str_and_bool_specs.__name__)
    registry.add_test_method(test_attribute_and_index_access, test_attribute_and_index_access.__name__)
    registry.add_test_method(test_conversions, test_conversions.__name__)
    registry.add_test_method(test_nested_specs, test_nested_specs.__name__)
    registry.add_test_method(test_fstring_specs, test_fstring_specs.__name__)
    registry.add_test_method(test_runtime_template, test_runtime_template.__name__)
    registry.add_test_method(test_format_builtin, test_format_builtin.__name__)
    registry.add_test_method(test_argument_evaluation, test_argument_evaluation.__name__)
    registry.add_test_method(test_errors, test_errors.__name__)
