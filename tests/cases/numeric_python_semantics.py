# natpy-test: kind=case expect=run
# summary: Python int/float arithmetic edge cases against CPython -- exact `int ** int` (no double
#   rounding past 2**53), `int ** -literal` as a float, 3-argument `pow` (negative exponents, a negative
#   modulus), `int(s, base)` with prefixes/underscores/base 0 and its errors, `int()`/`round()` of NaN and
#   infinities, floor division and modulo signs for ints and floats, float `**` errors, `sum(..., start)`
#   and float `sum`, empty slice assignment/deletion and huge slice steps
# exercises: 03-semantics/operators-dunders.md §5, 01-type-system/primitives.md §4.1, 05-stdlib/builtins.md

from __future__ import annotations

import math

from test_registry import ITestRegistry


# ---- int power ----

def test_int_pow_exact() -> None:
    assert 3 ** 39 == 4052555153018976267
    assert (-3) ** 39 == -4052555153018976267
    assert 7 ** 22 == 3909821048582988049
    assert pow(2, 62) == 4611686018427387904
    assert 0 ** 0 == 1
    assert (-2) ** 3 == -8
    half = 2 ** -1
    assert half == 0.5
    assert (-2) ** -2 == 0.25
    assert 10 ** -3 == 0.001
    assert pow(10, -2) == 0.01


def test_pow_mod() -> None:
    assert pow(3, 4, 5) == 1
    assert pow(-3, 3, 7) == 1
    assert pow(3, -1, 7) == 5
    assert pow(3, 4, -5) == -4
    assert pow(-7, 2, -4) == -3
    assert pow(5, 0, 1) == 0
    assert pow(2, 62, 2 ** 62 + 1) == 2 ** 62
    assert pow(123456789, 987654321, 1000000007) == 652541198
    try:
        pow(2, 3, 0)
        assert False
    except ValueError as e:
        assert str(e) == "pow() 3rd argument cannot be 0"
    try:
        pow(2, -1, 4)
        assert False
    except ValueError as e:
        assert str(e) == "base is not invertible for the given modulus"


# ---- shifts ----

def test_int_shifts() -> None:
    big = 70
    assert 5 >> big == 0
    assert -5 >> big == -1
    assert 1 << 62 == 4611686018427387904
    assert -1 << 3 == -8
    assert -17 >> 1 == -9
    # Bits shifted past 64 are dropped, but the low bits a mask keeps agree with CPython's wider int.
    x = 0xFFFFFFFF
    assert (x << 40) & 0xFFFFFFFFFFFF == 0xFF0000000000
    assert ((x * 2654435761) << 13) & 0xFFFFFFFF == (((0xFFFFFFFF * 2654435761) << 13) & 0xFFFFFFFF)
    k = -1
    try:
        print(1 << k)
        assert False
    except ValueError as e:
        assert str(e) == "negative shift count"
    try:
        print(8 >> k)
        assert False
    except ValueError as e:
        assert str(e) == "negative shift count"


# ---- int(s, base) ----

def test_int_with_base() -> None:
    assert int("ff", 16) == 255
    assert int("0x1f", 0) == 31
    assert int("0X1F", 16) == 31
    assert int("-101", 2) == -5
    assert int("0o17", 8) == 15
    assert int("z", 36) == 35
    assert int("1_000", 0) == 1000
    assert int(" -0b1_1 ", 0) == -3
    assert int("0x_ff", 16) == 255
    assert int("000", 0) == 0
    assert int("Ff", base=16) == 255
    assert int("-9223372036854775808", 10) == -9223372036854775807 - 1
    bad: list[str] = []
    for text in ["08", "0x", "1__0", "_1", "g", "", "1_", "0b2"]:
        try:
            int(text, 0)
        except ValueError as e:
            bad.append(str(e))
    assert bad == [
        "invalid literal for int() with base 0: '08'",
        "invalid literal for int() with base 0: '0x'",
        "invalid literal for int() with base 0: '1__0'",
        "invalid literal for int() with base 0: '_1'",
        "invalid literal for int() with base 0: 'g'",
        "invalid literal for int() with base 0: ''",
        "invalid literal for int() with base 0: '1_'",
        "invalid literal for int() with base 0: '0b2'",
    ]
    try:
        int("12", 1)
        assert False
    except ValueError as e:
        assert str(e) == "int() base must be >= 2 and <= 36, or 0"


# ---- float -> int ----

def test_float_to_int_errors() -> None:
    assert int(2.9) == 2
    assert int(-2.9) == -2
    assert int(1e18) == 1000000000000000000
    assert round(2.5) == 2
    assert round(-2.5) == -2
    assert round(3.5) == 4
    messages: list[str] = []
    for f in [math.nan, math.inf, -math.inf]:
        try:
            int(f)
        except ValueError as e:
            messages.append("ValueError " + str(e))
        except OverflowError as e:
            messages.append("OverflowError " + str(e))
        try:
            round(f)
        except ValueError as e:
            messages.append("ValueError " + str(e))
        except OverflowError as e:
            messages.append("OverflowError " + str(e))
    assert messages == [
        "ValueError cannot convert float NaN to integer",
        "ValueError cannot convert float NaN to integer",
        "OverflowError cannot convert float infinity to integer",
        "OverflowError cannot convert float infinity to integer",
        "OverflowError cannot convert float infinity to integer",
        "OverflowError cannot convert float infinity to integer",
    ]


# ---- floor division and modulo ----

def test_floordiv_mod_signs() -> None:
    rows: list[str] = []
    for a in [7, -7, 0, 2 ** 62, -(2 ** 62)]:
        for b in [2, -2, 3, -3, 1, -1]:
            rows.append(f"{a // b} {a % b} {divmod(a, b)}")
    assert rows[1] == "-4 -1 (-4, -1)"
    assert rows[6] == "-4 1 (-4, 1)"
    assert rows[11] == "7 0 (7, 0)"
    assert rows[29] == "4611686018427387904 0 (4611686018427387904, 0)"
    assert 1.0 // 0.1 == 9.0
    assert 7.5 // 2 == 3.0
    assert -7.5 // 2 == -4.0
    assert -7.5 % 2 == 0.5
    assert 7.5 % -2 == -0.5
    assert str(-0.0 % 5.0) == "0.0"
    assert str(0.0 % -5.0) == "-0.0"
    assert str(6.0 % -3.0) == "-0.0"
    assert str(-1e-20 // 1.0) == "-1.0"


# ---- float power errors ----

def test_float_pow_errors() -> None:
    assert 2.0 ** 0.5 == math.sqrt(2.0)
    assert 4 ** -0.5 == 0.5
    outcomes: list[str] = []
    for a, b in [(0.0, -1.0), (10.0, 400.0), (-0.0, -3.0)]:
        try:
            outcomes.append(str(a ** b))
        except ZeroDivisionError:
            outcomes.append("ZeroDivisionError")
        except OverflowError:
            outcomes.append("OverflowError")
    assert outcomes == ["ZeroDivisionError", "OverflowError", "ZeroDivisionError"]
    assert str(math.inf ** -1.0) == "0.0"


# ---- sum ----

def test_sum_start_and_floats() -> None:
    assert sum([1, 2, 3]) == 6
    assert sum([1, 2], 5) == 8
    assert sum([1, 2], start=5) == 8
    # Close to CPython's compensated sum, not its bits (operators-dunders.md §5).
    assert math.isclose(sum([0.1] * 10), 1.0, rel_tol=1e-15) and math.isclose(sum([0.1, 0.2, 0.3]), 0.6, rel_tol=1e-15)
    assert math.isclose(sum(x * 0.1 for x in range(100)), 495.0, rel_tol=1e-14)
    assert sum([1.5, 2.5], 1.0) == 5.0
    assert sum([math.inf, 1.0]) == math.inf


# ---- empty slice stores, huge steps ----

def test_empty_slice_assignment_and_deletion() -> None:
    xs = list(range(10))
    xs[5:2] = [42]
    assert xs == [0, 1, 2, 3, 4, 42, 5, 6, 7, 8, 9]
    del xs[7:3]
    assert len(xs) == 11
    try:
        xs[::2] = [1, 2]
        assert False
    except ValueError as e:
        assert str(e) == "attempt to assign sequence of size 2 to extended slice of size 6"
    assert xs[:: 2 ** 62] == [0]
    assert xs[:: -(2 ** 62)] == [9]


# ---- rounding ----

def test_fused_products_stay_close() -> None:
    # `a * b + c` may be one operation with one rounding (operators-dunders.md §5): within a few ulps, never far off.
    for i in range(1, 60):
        x = i / 7.0
        exact = math.fsum([x * x, -x * 0.1, 0.3])
        assert math.isclose(x * x - x * 0.1 + 0.3, exact, rel_tol=2e-15)
        assert abs(x * x - x * x) <= 1e-15 * x * x
        a, b = x * 1.1, 0.37
        q, r = divmod(a, b)
        assert q == a // b and math.isclose(q * b + r, a, rel_tol=2e-15) and 0.0 <= a % b < b
        assert math.isclose(math.hypot(x * 1.1, x * 0.3), x * 1.140175425099138, rel_tol=2e-15)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_int_pow_exact, test_int_pow_exact.__name__)
    registry.add_test_method(test_pow_mod, test_pow_mod.__name__)
    registry.add_test_method(test_int_shifts, test_int_shifts.__name__)
    registry.add_test_method(test_int_with_base, test_int_with_base.__name__)
    registry.add_test_method(test_float_to_int_errors, test_float_to_int_errors.__name__)
    registry.add_test_method(test_floordiv_mod_signs, test_floordiv_mod_signs.__name__)
    registry.add_test_method(test_float_pow_errors, test_float_pow_errors.__name__)
    registry.add_test_method(test_sum_start_and_floats, test_sum_start_and_floats.__name__)
    registry.add_test_method(test_empty_slice_assignment_and_deletion,
                             test_empty_slice_assignment_and_deletion.__name__)
    registry.add_test_method(test_fused_products_stay_close, test_fused_products_stay_close.__name__)
