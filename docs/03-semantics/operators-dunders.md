# Operators and Dunder Methods

> How Python's dunder methods (`__eq__`, `__add__`, `__getitem__`, ...) map to
> C++ operator overloads for value types and reference types, including
> reflected operators, augmented assignment, division, subscripting, and
> dataclass equality.

Because NatPy enforces strict static typing, the C++ compiler resolves these
overloaded operators at compile time — there is no dynamic runtime method
resolution.

**No `NotImplemented` sentinel.** CPython's binary-operator protocol lets a
dunder return the `NotImplemented` singleton to tell the interpreter "I don't
know how to combine with this operand type," triggering a fallback to the
reflected method and eventually a `TypeError`. NatPy has no use for this: an
operand combination the dunder signatures don't cover is rejected by the C++
overload set at **compile time** (§3's "Compile-time error enforcement"),
before any code runs. There is no runtime type to check and therefore nothing
for `NotImplemented` to signal — a dunder's return type is always the
declared concrete type of the signature the operands select. A dunder that
accepts several operand types with different results (`timedelta / timedelta
-> float` next to `timedelta / int -> timedelta`) declares them as
`typing.overload` signatures; the operand types pick one statically,
first match in declaration order, forward before reflected
([functions-and-calls.md §11](functions-and-calls.md)). `NotImplemented` is not a recognized return
value anywhere in NatPy; returning it from a dunder is a compile-time type
error against the method's declared return type.

## 1. The mapping matrix: dunders → C++ operators

| Python dunder | C++ operator overload | Kind |
|---|---|---|
| `__eq__(self, other)` | `bool operator==(const T& other)` | Binary comparison |
| `__lt__(self, other)` | `bool operator<(const T& other)` | Binary comparison |
| `__gt__(self, other)` | `bool operator>(const T& other)` | Binary comparison |
| `__add__(self, other)` | `T operator+(const T& other)` | Binary arithmetic |
| `__sub__(self, other)` | `T operator-(const T& other)` | Binary arithmetic |
| `__mul__(self, other)` | `T operator*(const U& other)` | Binary arithmetic |
| `__and__(self, other)` | `T operator&(const U& other)` | Binary bitwise |
| `__or__(self, other)` | `T operator\|(const U& other)` | Binary bitwise |
| `__xor__(self, other)` | `T operator^(const U& other)` | Binary bitwise |
| `__lshift__(self, other)` | `T operator<<(const U& other)` | Binary bitwise |
| `__rshift__(self, other)` | `T operator>>(const U& other)` | Binary bitwise |
| `__truediv__(self, other)` | plain method (`__truediv__`), invoked from `/` | Binary arithmetic |
| `__floordiv__(self, other)` | plain method (`__floordiv__`), invoked from `//` | Binary arithmetic |
| `__mod__(self, other)` | plain method (`__mod__`), invoked from `%` | Binary arithmetic |
| `__pow__(self, other)` | plain method (`__pow__`), invoked from `**` | Binary arithmetic |
| `__matmul__(self, other)` | plain method (`__matmul__`), invoked from `@` | Binary arithmetic |
| `__divmod__(self, other)` | plain method (`__divmod__`), invoked by the `divmod()` builtin (§5) | Binary arithmetic |
| `__neg__(self)` | `T operator-()` | Unary arithmetic |
| `__pos__(self)` | `T operator+()` | Unary arithmetic |
| `__invert__(self)` | `T operator~()` | Unary bitwise |
| `__abs__(self)` | plain method (`__abs__`), invoked by the `abs()` builtin | Unary arithmetic |

`__and__`/`__or__`/`__xor__`/`__lshift__`/`__rshift__` follow exactly the same
value-type-member / reference-type-unrenamed-member-plus-glue-operator split
as `__add__`/`__sub__`/`__mul__` (§2–§3); they are listed separately here
only because C++ reserves distinct operator tokens (`&`, `|`, `^`, `<<`,
`>>`) for them, not because the lowering differs.

`__abs__` has no C++ operator token to bind to (there is no unary `abs`
operator), so `abs()` on a user-defined type does **not** lower to an
overloaded operator the way `-obj`/`~obj` do. Instead it follows the
`__len__`/`__contains__` shape (§6 and §5b): a plain named method
(kept as `__abs__`, not renamed, for both reference and value types) that
the `abs()` builtin call dispatches to by name, not through operator syntax.

**`__truediv__`/`__floordiv__`/`__mod__`/`__pow__`/`__matmul__`
(`/`, `//`, `%`, `**`, `@`) dispatch the same `__abs__`-style way**: none of
the five has a C++ operator token this project binds a glue-operator
overload to (`/` and `%` do exist in C++, but reusing them would mean also
maintaining a second glue-operator-overload set the way `__add__`/`__radd__`
does — the plain-by-name-method shape below is simpler and uniform with how
`abs()`/`round()`/`int()`/`float()`/the in-place family already dispatch),
so `checker.cpp`'s `type_of_binop_core`/`dunder_names_for_binop` resolve
these exactly like the operator-token family above, and `emit_source.cpp`'s
`emit_binop` emits a plain `lhs->__truediv__(rhs)`-shaped call (forward) or
`rhs->__rtruediv__(lhs)` (reflected — `dunder_reflected`) instead of an
operator expression. A numeric-primitive/numeric-primitive pair for these
four still takes NatPy's own native-math codegen path (§5/§5a's runtime
helpers — unaffected by any of this); a class-dispatched
operand pair is checked first, ahead of that native path, so the two never
conflict. `@`/`__matmul__` has genuinely no primitive meaning at all — like
CPython, `2 @ 3` is a compile-time "no matching operator overload" error,
not silently accepted as some other op (`type_of_binop_core` deliberately
excludes `MatMult` from the numeric-primitive fallthrough for exactly this
reason).

`__radd__` / `__rmul__` (reflected) map to **global non-member operators** with
flipped parameter order (see §3); the same reflected-operator treatment
applies uniformly to the bitwise family (`__rand__`, `__ror__`, `__rxor__`,
`__rlshift__`, `__rrshift__`) and, by-name rather than by operator, to
`__rtruediv__`/`__rfloordiv__`/`__rmod__`/`__rpow__`/`__rmatmul__`.

## 2. Implementation for `@value_type` dataclasses

For value types, operators are defined directly inside the C++ struct. They are
passed by constant reference (`const T&`), so the mapping is direct and highly
optimized.

```python
# Python (NatPy source)
@dataclass(frozen=True)
@value_type
class Coordinate:
    x: float
    y: float

    def __neg__(self) -> Coordinate:
        return Coordinate(-self.x, -self.y)

    def __lt__(self, other: Coordinate) -> bool:
        return (self.x + self.y) < (other.x + other.y)
```

```cpp
// C++ (emitted)
struct Coordinate {
    double x;
    double y;

    Coordinate(double x_val, double y_val) : x(x_val), y(y_val) {}

    // Mapping __neg__ → unary operator-.
    Coordinate operator-() const noexcept {
        return Coordinate(-x, -y);
    }

    // Mapping __lt__ → binary operator<.
    bool operator<(const Coordinate& other) const noexcept {
        return (x + y) < (other.x + other.y);
    }
};
```

## 3. Reflected operators (`__radd__`, `__rmul__`)

The left operand's dunder is asked first, except when the right operand's class derives from the left one's and redefines
the reflected one, as in CPython ([classes-inheritance.md §5e](../01-type-system/classes-inheritance.md)).

In C++ you cannot add a member function to an existing type like `int64_t` to
handle `5 + custom_obj`. NatPy therefore emits **global non-member operators**
with flipped parameter order, so external types may appear on the left-hand
side.

- `__add__(self, other: int)` → `Result operator+(const CustomType& lhs, int64_t rhs)`
- `__radd__(self, other: int)` → `Result operator+(int64_t lhs, const CustomType& rhs)`

### Value types

For value types, both standard mixed-type and reflected operations are
implemented as friend functions inside the struct.

```python
# Python (NatPy source)
@dataclass(frozen=True)
@value_type
class Scale:
    factor: float

    def __mul__(self, other: float) -> Scale:    # Scale * 2.0
        return Scale(self.factor * other)

    def __rmul__(self, other: float) -> Scale:   # 2.0 * Scale
        return Scale(other * self.factor)
```

```cpp
// C++ (emitted)
struct Scale {
    double factor;

    Scale(double f) : factor(f) {}

    // 1. Standard mixed-type: Scale * double.
    Scale operator*(double other) const noexcept {
        return Scale(this->factor * other);
    }

    // 2. Reflected: double * Scale (friend so double can be the left argument).
    friend Scale operator*(double other, const Scale& self) noexcept {
        return Scale(other * self.factor);
    }
};
```

### Reference types (`Ref<T>`)

For reference types, operators must unwrap the `Ref<T>` smart pointer. The
compiler emits virtual methods inside the class — kept under their own
literal dunder name (`__add__`, `__radd__`, ...), never renamed, since
they're never reached via real C++ operator syntax on `Ref<T>` itself (only
the glue operators below call them by name, so there's nothing to be
"faithful" to an operator token for, and no reflected-pair collision risk
the way there would be if both tried to share a real `operator+`) — plus
**global glue operators** that intercept `Ref<T>`, check for null, and
poly-dispatch.

```python
# Python (NatPy source)
class Vector:
    magnitude: int

    def __add__(self, other: int) -> Vector:
        return Vector(self.magnitude + other)

    def __radd__(self, other: int) -> Vector:
        return Vector(other + self.magnitude)
```

```cpp
// C++ (emitted)
class Vector : public object {
public:
    int64_t magnitude;

    Vector(int64_t m) : magnitude(m) {}

    // Virtual implementations, kept under their own literal dunder name
    // (not renamed to add_impl/radd_impl) -- preserve inheritance behavior.
    virtual Ref<Vector> __add__(int64_t other) const {
        return natpy_make_ref<Vector>(this->magnitude + other);
    }
    virtual Ref<Vector> __radd__(int64_t other) const {
        return natpy_make_ref<Vector>(other + this->magnitude);
    }
};

// GLUE OPERATOR 1: handles 'Ref<Vector> + int'.
inline Ref<Vector> operator+(const Ref<Vector>& lhs, int64_t rhs) {
    if (!lhs) natpy_raise(natpy_make_ref<NullPointerException>("binary op on None"));
    return lhs->__add__(rhs);
}

// GLUE OPERATOR 2 (reflected): handles 'int + Ref<Vector>'.
inline Ref<Vector> operator+(int64_t lhs, const Ref<Vector>& rhs) {
    if (!rhs) natpy_raise(natpy_make_ref<NullPointerException>("binary op on None"));
    return rhs->__radd__(lhs);
}
```

### Dunders with type parameters of their own

`def __rshift__[B](self, nxt: Pipe[B]) -> Pipe[B]` is a member template, so it has no glue operator: `p >> q` is emitted
as the call `p->__rshift__<B>(q)`, with the type arguments the checker bound from the operand. An operand flowing into a
`Callable` parameter (`p >> (lambda x: x + 1)`, `p >> parse`) is typed against it, as a call's argument is.

### Compile-time error enforcement

Because typing is strictly governed by the dunder signatures, the C++ compiler
rejects mismatched expressions at compile time. `bad_math = v + s` (where `v`
is a `Vector` and `s` is a `Scale`) falls through with no matching overload,
producing a clean static error. A numeric operand matches a numeric parameter
the way mypy assigns it: `int`/`bool` promote to `float` and `bool` to `int`,
never the reverse — `v * 1.5` against `__mul__(self, other: int)` is rejected
rather than silently truncating `1.5` in C++ (CPython would run the dunder on
the float). A reference-class operand of a single-signature dunder must be
exactly the declared class; an `@overload`-declared dunder accepts ordinary
assignability, subclasses included ([functions-and-calls.md
§11](functions-and-calls.md)).

## 4. Augmented assignment (`+=`, `*=`, ...)

NatPy does **not** emit in-place mutation for value types. Augmented assignment
generates an **assignment fallback** `x = x + y`, perfectly maintaining the
absolute immutability of frozen `@value_type` dataclasses without needing extra
code-generation paths.

```python
# Python (NatPy source)
buf[0] += 2.0      # Fallback: buf[0] = buf[0] + 2.0
```

```cpp
// C++ (emitted)
buf[0] = buf[0] + 2.0;
```

`__iadd__`/`__isub__`/`__imul__`/`__itruediv__`/`__ifloordiv__`/`__imod__`/
`__ipow__`/`__imatmul__`/`__iand__`/`__ior__`/`__ixor__`/`__ilshift__`/
`__irshift__` — the in-place counterpart of every operator §1 maps at all —
if explicitly defined on the target's class, are dispatched to directly
(`checker.cpp`'s `check_aug_assign`/`inplace_dunder_for`, `emit_source.cpp`'s
`emit_aug_assign` — a plain by-name method call, the same dispatch shape §1's
by-name-dispatched operators use, not a C++ compound-assignment operator
token): `x += y` lowers to `x = x.__iadd__(y)`, exactly mirroring CPython's
own augmented-assignment desugaring — the target is always rebound to
whatever the in-place dunder returns (typically `self`, but not required to
be). The fallback (`x = x OP y`) is what runs when no in-place dunder is
declared: `emit_aug_assign`'s fallback calls `emit_binop` on the same node,
reusing the exact same `type_of_binop_core`/`emit_binop` a real `BinOp`
expression goes through (not a separate, independently-maintained copy), so
`n //= 2` / `n **= 10` / `n /= 2` / `n %= 3` on a primitive get the same
float-cast / floor-division / sign-corrected-modulo handling a plain
`n = n // 2` / `n = n / 2` / `n = n % 2` gets.

The result is then assigned back under the rules of any assignment, so `n /= 2` on an `int` and `b += 1` on a
`bool` are compile errors, as `n = n / 2` is: a local keeps one type. The bitwise and shift operators have no
meaning on a `float`, augmented or not; `&`, `|` and `^` of two `bool`s give a `bool`.

**The target is evaluated once.** An attribute or subscript target is both
read and written, but — as in CPython — its receiver/container and index are
evaluated only once: `f().x += 1`, `obj.prop.x += 1` (a `@property` getter on
the way) and `f()[g()] += 1` hoist every sub-expression other than a bare
name or constant into a block-scoped local ahead of the read and the
write-back (a handle receiver is copied, keeping the object alive; a value
receiver is bound by reference so the write reaches the original; an index
is only ever read). A `@property` target reads through its getter and writes
back through its setter (classes-inheritance.md §7).

**In-place dunders on immutable types are a compile-time error.** `int`,
`float`, `bool`, `str`, `tuple[T0, ...]`, and frozen (`@dataclass(frozen=True)`)
`@value_type` dataclasses have no mutable storage an in-place operator could
write into — `x += y` on any of them already lowers to the assignment
fallback above, never to a mutating call, and there is no C++ member for an
in-place dunder body to mutate through (a frozen struct's fields are `const`;
`str`/`tuple` share structural, not exclusive, backing). Consequently, NatPy
rejects a user-defined `__iadd__`/`__isub__`/etc. method declared on any of
these immutable shapes at compile time, rather than silently accepting a body
that can never run (the assignment fallback always wins for these types) or
one that would need to violate the type's own immutability contract to do
anything meaningful. This is a deliberate restriction with no CPython
counterpart — CPython permits (if unusually) defining `__iadd__` on an
immutable type; it simply behaves like a normal binary operator returning a
new instance. NatPy's stricter check exists because immutability here is a
compiled, structural guarantee (`const` fields, value semantics), not a
convention, and a dunder that can never be dispatched to is far more likely
to be a mistake than an intentional pattern worth accommodating.

## 5. Division (`/`, `//`, and `%`)

C++ performs integer division when both operands are integers (`5 / 2 == 2`),
and its built-in `%` follows the sign of the *dividend*, not the *divisor*
(`-7 % 3 == -1` in C++). NatPy lowers the three operators to runtime helpers
(`natpy_rt/numeric.h`) that implement Python's rules exactly.

- **Float division (`/`):** both sides are cast to `double` before dividing; the
  result is always a `float` (`double`).
- **Floor division (`//`):** two `int`s divide exactly in 64-bit integers
  (`natpy_ifloordiv`, the truncated quotient corrected toward negative
  infinity); `-2**63 // -1`, whose quotient does not fit, raises
  `OverflowError` (C++ leaves it undefined). A `float` operand follows
  CPython's `float_divmod` (`natpy_ffloordiv`): the quotient is derived from
  the exact `fmod` remainder, so `1.0 // 0.1 == 9.0` where `floor(1.0 / 0.1)`
  would give 10.
- **Modulo (`%`):** Python's `%` follows the sign of the *divisor* (floor-based
  modulo) — `-7 % 3 == 2`, `7 % -3 == -2` — jointly defined with `//` by the
  identity `a == (a // b) * b + (a % b)`. `natpy_imod`/`natpy_fmod` compute
  C++'s `%`/`std::fmod` and add the divisor back when the remainder is nonzero
  and its sign disagrees with the divisor's; a zero float remainder takes the
  divisor's sign (`0.0 % -5.0 == -0.0`), and `x % -1` is 0 without evaluating
  C++'s `INT64_MIN % -1`.
- A zero divisor raises `ZeroDivisionError` for all three.

| User source | Transpiled C++ |
|---|---|
| `a / b` | `NatPy::rt::natpy_truediv(a, b)` (both cast to `double`) |
| `a // b` (both `int`) | `NatPy::rt::natpy_ifloordiv(a, b)` |
| `a // b` (either `float`) | `NatPy::rt::natpy_ffloordiv(a, b)` |
| `a % b` (both `int`) | `NatPy::rt::natpy_imod(a, b)` |
| `a % b` (either `float`) | `NatPy::rt::natpy_fmod(a, b)` |

### `divmod(a, b)`

`divmod(a, b) -> tuple[int, int]` (or `tuple[float, float]` if either operand
is `float`, mirroring `pow`'s int/float promotion rule in §5a below) returns
`(a // b, a % b)` as a single `std::make_tuple(...)` expression, reusing the
floor-division and modulo lowerings above directly rather than a separate
runtime function. It's a leaf compiler intrinsic (same category as `hash`/
`abs`/`round`/`pow`, [05-stdlib/builtins.md §4](../05-stdlib/builtins.md)),
not a `builtins.py` declaration.

When the operands aren't both numeric primitives, `divmod` dispatches like
CPython: the left operand's `__divmod__`, else the right operand's
`__rdivmod__`, through the same forward-then-reflected lookup (and "no
matching operator overload" diagnostic) a real binary operator gets
(`type_of_binop_core`, over the pseudo-operator `DivMod`), and the call
lowers to a by-name `a.__divmod__(b)`/`b.__rdivmod__(a)` like `/` does (§1).
A class defining only `__floordiv__`/`__mod__` does not support `divmod()`,
as in CPython. `divmod(td1, td2)` for two `timedelta`s is `timedelta`'s own
`__divmod__` (`tuple[int, timedelta]`).

For numeric operands the checker gives the call's own `tuple` result type real
`id.args` (`[quotient_type.id, remainder_type.id]`), not an argument-less bare
`tuple` — required for `advance, remaining = divmod(a, b)` (a 2-target
tuple-unpacking assignment) to type-check at all: `check_tuple_target_assign`
reads its expected arity straight off `id.args.size()` for any non-literal-
display tuple-typed RHS, and a bare `tuple` reads as 0 elements there.

```python
# Python (NatPy source)
d: tuple[int, int] = divmod(-7, 3)  # (-3, 2)
```

```cpp
// C++ (emitted)
std::tuple<int64_t, int64_t> d = rt::natpy_idivmod(-7, 3);  // natpy_ifloordiv and natpy_imod
```

### Rounding

`a * b + c` compiles to one fused multiply-add, with a single rounding, wherever the target's CPU has one: always on
arm64, on x86-64 with an `-march` that includes FMA (`x86-64-v3`). That is faster and closer to the exact value, but not
CPython's bits: `x * x - x * x` may give the rounding error of `x * x` instead of `0.0`, two spellings of one formula may
differ in the last bit, and so may two CPUs. Clang fuses across statements too (`-ffp-contract=fast`). A
discriminant that should be zero may come out slightly negative, so clamp what goes into `math.sqrt`, and compare
computed floats with a tolerance.

The runtime and the stdlib fuse like any other code, and `sum` of floats is a plain running sum: `sum([0.1] * 10)` is
`0.9999999999999999`, where CPython compensates it to `1.0` (`math.fsum` is exact). Only `random` is compiled without
fusion, so a seed gives the same floats on every CPU, CPython's.

`-ffp-contract=off` in a build's `ccflags`, or in those of one file group, rounds every operation as CPython does. MSVC's
`cl.exe` never fuses.

## 5a. Exponentiation (`**`)

C++ has no exponentiation operator; `**` and `pow()` lower to runtime helpers
(`natpy_rt/numeric.h`):

- **`int ** int`** is exact (`natpy_int_pow`, by squaring, never through
  `double`), so `3 ** 39 == 4052555153018976267`. A result past 64 bits raises
  `OverflowError` (CPython's would be a wider int, primitives.md §4.1). A
  negative exponent: when it is a negative int *literal* (`2 ** -1`,
  `10 ** -3`) the expression is a `float`, as in CPython and mypy; a negative
  exponent that only shows up at run time raises `ValueError`, since an
  `int`-typed expression cannot hold CPython's float result. A literal exponent
  of 2 or 3 is one or two checked multiplications (`natpy_int_power`).
- **A `float` operand** follows `math.pow`'s error rules (`natpy_float_pow`):
  `0.0 ** -1.0` raises `ZeroDivisionError`, a finite overflow raises
  `OverflowError`, and a negative base under a fractional exponent raises
  `ValueError` (CPython returns a `complex` number there, which NatPy does
  not have).
- **`pow(base, exp, mod)`** takes three `int`s (`natpy_int_pow_mod`): the
  result has `mod`'s sign, a negative exponent uses the modular inverse
  (`ValueError` when there is none), and `mod == 0` raises `ValueError`.
- A native (`cython.*`) operand keeps C++ semantics: `std::pow` for floating
  types, a wrapping exact power for integers (primitives.md §2.6).

| User source | Transpiled C++ |
|---|---|
| `a ** b` (both `int`) | `NatPy::rt::natpy_int_pow(a, b)` |
| `a ** 2`, `a ** 3` (`a: int`) | `NatPy::rt::natpy_int_power<2>(a)`, `natpy_int_power<3>(a)` |
| `a ** -3` (`a: int`) | `NatPy::rt::natpy_float_pow(a, -3)` |
| `a ** b` (either `float`) | `NatPy::rt::natpy_float_pow(a, b)` |
| `pow(a, b, m)` | `NatPy::rt::natpy_int_pow_mod(a, b, m)` |

## 5b. Membership testing (`in` / `not in`)

`x in s` / `x not in s` lowers differently per container, per the table
below — each of `set`/`frozenset`/`dict`/`str`/`list` dispatches to a real
containment check.

The left operand may be of **any** static type, as CPython's
`__contains__(self, key: object)` is: an element matches when Python `==` says so, and
a conversion that could change the operand's value is never taken instead
(`1.5 in set[int]` is `False`, not a truncation to `1`). How each container reduces a
foreign-typed operand is specified in [collections.md §6a](../02-runtime-library/collections.md).
`str` is the exception CPython also makes: a non-`str` operand is a compile-time error
there (CPython raises `TypeError` for it unconditionally).

| Operand type | `x in s` lowering |
|---|---|
| `set[T]` / `frozenset[T]` | `s->natpy_contains(x)` — a hashed lookup for an operand of the element type, and the §6a reduction for any other. |
| `dict[K, V]` / `OrderedDict[K, V]` | `s->natpy_contains(x)` — key presence, same reduction. |
| `str` | `s->bytes().find(x->bytes()) != std::string_view::npos` — UTF-8 byte-substring search; allocates nothing (`StringStorage::contains`, [strings.md](../02-runtime-library/strings.md) §5). Safe against false-positive matches because a UTF-8 continuation byte never opens a valid encoded sequence, so a byte-for-byte match of a complete substring can only land on a codepoint boundary. |
| `tuple[T0, ..., Tn]` (fixed shape) | `std::apply` over the `std::tuple` value, comparing each slot with `PythonEquator` — any tuple-typed expression, not only a display. The needle is evaluated first and a display's elements are all evaluated (in order) before any comparison, exactly like CPython. |
| `list[T]` / `tuple[T, ...]` | A linear scan (`natpy_seq_contains`, collections.h) using `PythonEquator` (`collections.md` §6) — identity comparison for reference-typed elements, content comparison for `str` elements, value comparison otherwise. Matches `set`/`dict`'s own equality-dispatch rule, so `in` on a `list` of custom reference-typed objects is identity-based unless the element type overrides `__eq__`. `list[T]` itself also declares `__eq__` (structural: same length, elementwise `PythonEquator`, matching real CPython's `[1, 2] == [1, 2]` being `True` for two distinct list objects) — so whole-list `==`/`!=` dispatch through §8 below like any other reference class that declares `__eq__`, rather than falling back to pointer identity. `bytes`/`bytearray` also declare a real, structural `__eq__` (raw byte-for-byte, `collections.md` §8), so no builtin reference type covered in this section falls back to identity comparison for `==`/`!=`. |

`x not in s` is the boolean negation of the corresponding `x in s` lowering
in every case. Each operand is evaluated exactly once (the `list` scan binds
its haystack to a local before walking `begin()`/`end()`), and a bare `self`
needle is compared as a `Ref<T>` value, not as the raw receiver pointer.

```python
# Python (NatPy source)
seen: set[int] = {1, 2, 3}
found: bool = 2 in seen
missing: bool = 9 not in seen

names: list[str] = ["a", "b"]
has_b: bool = "b" in names
```

```cpp
// C++ (emitted)
Set<int64_t> seen = /* ... */;
bool found   = seen->natpy_contains(2);
bool missing = !seen->natpy_contains(9);

List<Ref<builtins::str>> names = /* ... */;
bool has_b = NatPy::rt::natpy_seq_contains(names, natpy_make_ref<builtins::str>("b"));
```

## 6. Subscripting (`__getitem__` / `__setitem__`)

`__getitem__` maps to `operator[]` of a value type; `__setitem__` and `__delitem__`, which have no C++ operator that takes
their arguments, are members of those names on either kind of class, as `__getitem__` is on a reference type.

### Value types

```cpp
// @value_type class Grid: a view of a list, which its methods write to.
struct Grid {
    Ref<list<int64_t>> cells;

    int64_t operator[](int64_t i) const;               // g[i]
    void __setitem__(int64_t i, int64_t v) const;      // g[i] = v   ->  g.__setitem__(i, v)
    void __delitem__(int64_t i) const;                 // del g[i]   ->  g.__delitem__(i)
    bool __contains__(int64_t v) const;                // v in g     ->  g.__contains__(v)
};
```

### Reference types (`Ref<T>`)

Unlike every other overloadable operator, C++ requires `operator[]` to be a
**non-static member function** — there is no free-function-glue path the way
`__add__`/`__eq__`/etc. get (`operator[](const Ref<T>&, int64_t)` is
ill-formed). `Ref<T>` (`runtime/include/natpy_rt/detail/object_gc.h` /
`object_refcount.h`) *does* carry a generic member `operator[]`: a variadic
template, constrained by a `requires` clause on `T::__getitem__` being
callable with whatever arguments are given, so it works uniformly across
every `T` — a plain `int64_t` index, a `std::tuple<...>` for multi-dim
subscripting (below), whatever `T::__getitem__` itself declares — with a
null check before dispatching. This is what lets `ref_obj[i]` read syntax
exist for a reference type at all.

It's deliberately **read-only** — there's no matching mutable/assignable
overload. Unifying reads *and* writes into one `operator[]` the way a value
type's flat, directly-addressable storage naturally supports would need
`operator[]` to return something assignable-through (a `T&`, or a proxy
reference object, the `std::vector<bool>::reference` idiom), but
`__setitem__` is an independent virtual method that isn't guaranteed to be
"assign through what `__getitem__` returned" the way a value type's `T&`
is — nothing enforces the two dunders share that relationship. So the
compiler's own subscript-assignment codegen doesn't route through
`operator[]` at all; it keeps lowering `obj[i] = value` directly to a
`__setitem__` call, inserting the null check inline itself:

- `value = obj[i]` → `obj->__getitem__(i)` (direct dispatch, the same call
  the generic `operator[]` above would end up making anyway — the compiler's
  own subscript-read codegen doesn't route through `operator[]` either,
  since a bare `self`/`this` receiver inside a reference class's own method
  body needs the same this-vs-`*this` handling the value-type case does;
  `operator[]` is there as real, usable API surface — e.g. for hand-written
  C++ interop, or codegen sites where the receiver is never `this`, like
  `__reversed__`'s eager-indexing fallback in §8 — not something every
  subscript-read call site is rewritten to use)
- `obj[i] = value` → `obj->__setitem__(i, value)`

(`__getitem__`/`__setitem__` are kept under their own literal dunder name on
the class — not renamed — since, like the arithmetic/bitwise dunders above,
there's no *required* operator token on the reference-type side to be
faithful to.)

(This is the same shape the runtime collections use, e.g. `list_ref->getitem(i)`
in [collections.md](../02-runtime-library/collections.md).)

```python
# Python (NatPy source)
class Matrix:
    def __getitem__(self, index: int) -> float:
        return 0.0

    def __setitem__(self, index: int, value: float) -> None:
        pass
```

```cpp
// C++ (emitted)
class Matrix : public object {
public:
    virtual double __getitem__(int64_t index) const { return 0.0; }
    virtual void   __setitem__(int64_t index, double value) {}
};

// There is NO non-member operator[] (C++ forbids it). The compiler lowers the
// subscript expression directly at each use site, with an inline null check:
//
//   double v = matrix_ref[0];        ->  (assert matrix_ref) matrix_ref->__getitem__(0)
//   matrix_ref[0] = 3.5;             ->  (assert matrix_ref) matrix_ref->__setitem__(0, 3.5)
```

Index normalization and out-of-bounds safety are handled by
`natpy_normalize_and_check_index` in the runtime library — see
[collections.md](../02-runtime-library/collections.md).

### Multi-dimensional subscripting (`matrix[x, y]`)

A bare-comma subscript is, at the AST level, already a tuple index — the same
way NatPy treats `a, b = x, y` as tuple assignment. `matrix[x, y]` therefore
lowers the same way any other `__getitem__` call does (value types get a
member `operator[]`, reference types get the direct `__getitem__` lowering
above), just with a single `std::tuple<...>` argument instead of a scalar
one:

```python
# Python (NatPy source)
class Matrix:
    def __getitem__(self, index: tuple[int, int]) -> float:
        return 0.0
```

```cpp
// C++ (emitted)
class Matrix : public object {
public:
    virtual double __getitem__(std::tuple<int64_t, int64_t> index) const {
        return 0.0;
    }
};

// matrix_ref[0, 1]  ->  (assert matrix_ref) matrix_ref->__getitem__({0, 1})
```

For a value type, the same shape applies directly to `operator[]`:
`double operator[](std::tuple<int64_t, int64_t> index) const;`. This keeps
subscripting within `operator[]`'s single-argument form and requires no bump
past the project's C++20 baseline (C++23's multi-argument `operator[]` is not
needed).

## 7. Dataclass equality (`eq=True` / `eq=False`)

Python's `@dataclass` sets `eq=True` by default. NatPy synthesizes CPython's
field-wise `__eq__` for every dataclass -- reference (`class C : object`) and
`@value_type` alike -- together with CPython's `__hash__` rules and, for
`order=True`, its ordering; the full semantics (field selection with
`field(compare=...)`, the exact-class requirement, the `unsafe_hash`/`eq`/
`frozen` hash table) is in [classes-inheritance.md
§5a](../01-type-system/classes-inheritance.md).

- **`eq=True` (default):** a deep element-by-element equality operator. For
  reference-counted `str` fields it compares structural text contents, not
  pointer identity (see [strings.md](../02-runtime-library/strings.md)).
- **`eq=False`:** no comparison is synthesized. A reference dataclass then
  compares by identity like any class without `__eq__`; a `@value_type`
  (which has no identity) gets its comparison operators explicitly deleted,
  so any `==` on it is a compile-time error.

```python
# Python (NatPy source)
@dataclass(frozen=True)   # eq=True by default
@value_type
class Vector2D:
    x: float
    y: float
    label: str

@dataclass(frozen=True, eq=False)
@value_type
class LegacyToken:
    id: int
```

```cpp
// C++ (emitted)
#include <optional>

// Case 1: eq=True.
struct Vector2D {
    double x;
    double y;
    Ref<builtins::str> label; // immutable string reference type.

    Vector2D(double x_val, double y_val, Ref<builtins::str> lbl)
        : x(x_val), y(y_val), label(std::move(lbl)) {}

    // Generated automatically because eq=True.
    bool operator==(const Vector2D& other) const noexcept {
        return (x == other.x) &&
               (y == other.y) &&
               (label == other.label);  // triggers content-matching operator.
    }
};

// Case 2: eq=False.
struct LegacyToken {
    int64_t id;
    LegacyToken(int64_t id_val) : id(id_val) {}

    // Explicitly deleted to match Python's eq=False omission.
    bool operator==(const LegacyToken& other) const = delete;
};
```

### Nullable value types

Comparing two `std::optional<T>` works automatically: the C++ standard library
verifies both presence states before calling the payload's `operator==`. No
extra code generation is required.

```cpp
std::optional<Vector2D> optional_v1 = Vector2D(1.0, 2.0, natpy_make_ref<builtins::str>("B"));
std::optional<Vector2D> optional_v2 = std::nullopt; // None.

// Automatically safe: C++ checks presence first.
if (optional_v1 == optional_v2) { /* ... */ }
```

## 8. Reference-class `==`/`!=`/`<`/`<=`/`>`/`>=`: dunder dispatch, identity fallback, incompatible-type error

A reference-class instance (and a `type[C]` value, classes-inheritance.md's
"`type[C]`" section) compared with `==`/`!=`/`<`/`<=`/`>`/`>=` dispatches to
that operand's own `__eq__`/`__lt__`/`__le__`/`__gt__`/`__ge__` when its
static type declares one (via the ordinary dunder → `operator==`/`operator<`/
etc. mapping in §1); when it doesn't, `==`/`!=` dispatch at runtime through
`object`'s `natpy_dynamic_eq` dispatch (the `eq` entry of the most-derived
class's `NatpyDynOps`, [runtime-type-info.md §3a](../01-type-system/runtime-type-info.md))
— the runtime type's own `__eq__`
(a compiled class's, a `str`'s content, a boxed value's value: `1 == 1.0`
across `int`/`float`/`bool` as in CPython), else identity — and
`<`/`<=`/`>`/`>=` order two numbers or two strings held as `object`, or ask the ordering dunder of the left object's
class, declared or synthesized by `@dataclass(order=True)`, and then the reflected one of the right's (a generic class's is
not reached, nor is a `list`'s or a `tuple`'s order; two boxes of one `@value_type` compare by its own), and raise CPython's `TypeError` for
anything else (`natpy_dynamic_order`). The runtime hook casts `other` to the class `__eq__` declares as its parameter (a base such as
`bytes`/`bytearray`'s shared `_ByteSeq`, so sibling classes compare through it), and to the
class itself otherwise. `hash()` of an `object`-typed value dispatches the same way
(`natpy_dynamic_hash`), so equal boxed values hash equal. `str` and value types are
unaffected — their own content-equality/dataclass-equality `operator==`
families (and, for value types, an analogous per-dunder mapping) already
cover them.

An ordering whose left operand's class lacks the dunder asks the right one for the
**reflected** one, as CPython does: `a > b` is `b.__lt__(a)` when only `__lt__` is
declared, `a >= b` is `b.__le__(a)`, and the other way round. Nothing else is derived
(unlike `functools.total_ordering`): with `__lt__` alone, `<=` and `>=` raise `TypeError`. The generic `Ref<T>` operators decide
it at compile time; a `@value_type` struct gets the missing member (`bool operator>(const
M& other) const { return other < *this; }`), and, for a comparison declared on `other:
object`, one that takes the class itself and boxes it, which is what containers compare
with (and for `other: C | None` one that takes the class). Ordering a `@value_type` that has neither dunder is a compile error. `!=` is the one derived case, mirroring
CPython's own default `object.__ne__` (`not __eq__`) — a class with no
`__ne__` override still gets `!=` from `__eq__`'s negation, and one that declares `__ne__` is asked for it, also
through `object`.

**The right operand first.** CPython asks the right operand's reflected dunder before the left one's when its class
derives from the left one's. A comparison does the same, on the operands' dynamic classes, where a subclass of the common
class declares that dunder ([classes-inheritance.md §5e](../01-type-system/classes-inheritance.md)): `P() == S()` runs
`S.__eq__`. A dunder that only such a subclass declares is reached too. Where the subclass merely inherits the dunder the
left operand's runs first, which only a class whose `__lt__` and `__gt__` (or `a == b` and `b == a`) disagree can show.
Two operands typed `object`, and the elements a container compares by `==`, are asked left first, and the right one where
the left one's class has no answer (`natpy_objects_eq`): its `__eq__` is `object`'s own, or takes a class that the right
one is not an instance of. An answer of `False` is final. None is asked of a class whose `__eq__` takes it, so `None in xs`
may find an element that says it equals None. So `3 == e` through two `object`s runs `E.__eq__`. Two lists held as `object`, or as sequences of different
items, are equal when their items are, whatever their element types.

**One object against itself.** Where the static class declares no `__eq__`, and in a container, `==` and `!=` answer from
identity first and run no code: `o == o` with `o: object` is `True` without a call, where CPython asks the object's own
`__eq__`. Only an `__eq__` that prints, or that says an object differs from itself (a `nan` held as `object`), can show it.

A `@value_type` is copied, never the same object, so `v == v` compares its fields and calls the `__eq__` they have, where
CPython finds each field identical to itself first.

**A dataclass's synthesized `==` is final.** It answers `False` for an object of another class, where CPython's answers
`NotImplemented` and the right operand's `__eq__` is asked: a dataclass on the left of an object that says it equals
everything is not equal to it. Write an `__eq__` in the dataclass to say otherwise.

**A comparison dunder that returns no `bool`** (`def __lt__(self, v: object) -> Expr`, the shape of a query builder)
gives the comparison its declared type, `==` and `!=` included: `(col >= 18) & (col < 65)` is an `Expr`. It is called by
name (`ComparePair::result`), the right operand's first when its class derives from the left one's, as in CPython. As a
condition the value's truth decides, as for any other value; `a != b` through such an `__eq__` is `not (a == b)`. In a
chain (`a < b < c`) each comparison counts by its truth and the chain is a `bool`, where CPython gives the last value
evaluated. Containers compare their elements by a `bool`-returning `__eq__` only, and by identity without one.

**Ordering against an operand of another type.** A class whose `__lt__`/`__le__`/
`__gt__`/`__ge__` accepts an operand that is not of its own family (`def __lt__(self,
other: int)`, `other: Vec` for a `@value_type`) is ordered through that dunder, called
by name: `a < 3` is `a->operator<(3)`. With the class on the right, CPython's reflected
order applies -- a built-in left operand returns `NotImplemented` -- so `3 < a` is
`a.__gt__(3)` (`<=` reflects to `__ge__`, and so on), with `3` still evaluated first.
Against an operand typed `object`, a dunder declared on `other: object` is called the same way; without one the runtime
decides (`natpy_dynamic_order`).
A declared dunder that accepts neither operand is a compile error naming the pair
(checker.cpp's `resolve_compare_dunder`); an aggregate operand is bound as an
ordinary call's argument is (value-vs-reference.md §4a).

**A None operand of an arithmetic or bitwise operator.** `a + None` calls a `__add__` whose parameter admits None
(`other: A | None`), and `None + a` such a `__radd__`, also where a forward `__add__` leaves
the reflected operator out for two values of the class; any other is a compile error.
Any expression whose type is None is such an operand -- a variable, what a `-> None` call returns -- and is still evaluated.

**Against None.** `x == None` calls the class's `__eq__` when its parameter admits None
(`other: object | None`), and is what `x is None` answers otherwise: an `__eq__(self, other:
object)` has no way to receive None, where CPython would pass it. `!=` asks a `__ne__` that admits None first, and negates
the answer of `==` without one. An operand that turns out to be None (`a == b` with `b: C | None`, an element of a
container, an `object`) is answered alike at run time (`natpy_equals_none`); two Nones are equal.

**Compile-time "incompatible types" error.** The two operands must share a
common ancestor along the single-inheritance chain (either direction is
fine — `Circle <: Shape` makes `some_shape == some_circle` legal, common
type `Shape`) or be the exact same concrete type; two reference classes with
no such relationship (`Point == Tag` for unrelated classes) is a
compile-time error, not a runtime `False`. `type[C]` values are the one
exception: two `type[C]` values are always comparable regardless of their
`C`s' relationship (`type(pt) != type(some_list)`, or a bare
`SomeClass != OtherClass`) — every class object is itself an instance of the
same runtime `type`/metaclass, so comparing two class objects is always
well-typed in Python even when the classes they denote are unrelated, unlike
comparing two *instances* of unrelated classes. An `object`-typed operand is
always compatible with any reference type (the universal common ancestor).

```python
class Shape:
    pass

class Circle(Shape):
    def __eq__(self, other: Circle) -> bool:
        return True  # every Circle "equals" every other Circle here

class Tag:
    pass

s: Shape = Circle()
c: Circle = Circle()
assert s == c            # OK: common ancestor Shape; Circle's __eq__ still
                          # applies since it's viewed through Shape's own
                          # (virtual) operator== -- see classes-inheritance.md

p: Circle = Circle()
t: Tag = Tag()
p == t                    # compile-time error: no common ancestor
```

The same rule covers every pair of operands with no type relation at all:
`1 == "a"`, `"a" == [1]`, a `@value_type` against a `str` are compile-time
errors (`cannot compare incompatible types`). Numbers compare with numbers
(`1 == 1.0`), an `int` with a `float` by value even past 2**53, where a double cannot
hold every integer: `natpy_int_float_order` compares as doubles first and looks at the
integers only when those are equal, and an operand known to be small or a float literal
below 2**53 needs only the plain C++ operator. Equal numbers hash equal
(`hash(2) == hash(2.0)`). Two interfaces with no common ancestor compare for equality as
objects, since one class may implement both. Fixed tuples order by the first pair that is not `==`, as CPython's do; a tuple of numbers and strings only uses
std::tuple's own operator, which finds the same pair. An `object` operand against a `str` (or any class with no
identity-comparable common class) compares with Python's dynamic `==` over
the runtime objects (`NatPy::rt::natpy_py_eq`, reflected `__eq__` included);
an `object` against a flat value type still needs an explicit narrowing.
Ordering (`<` ...) between a number and a non-number, or a `str` and a
non-`str`, is rejected unless one side's class defines the ordering dunder.

Two containers of one kind but different element types (`list[object] ==
list[str]`, `dict[str, int] == dict[str, float]`, `set[int] <= set[object]`,
`OrderedDict` against `dict`, fixed tuples of different slots) are unrelated
C++ classes, so they compare by value, element by element, with Python's `==`
(`natpy_seq_equal`, `natpy_dict_equal`, `natpy_set_equal`,
`natpy_value_equal`). A sequence orders the same way when its paired elements
can be ordered (numbers, or classes sharing an ancestor that defines
`__lt__`); any other ordering, and any between two dicts of different types,
is a compile-time error. Two containers of different kinds are never equal
(`[1.0] == {1: 2}` is `False`). A container next to an interface over other
items (`list[int] == Sequence[float]`, `list[Cat] == Sequence[Animal]`,
`d.values() == some_set`) is a compile-time error: the one has no view as the
other, and what the interface holds may well be equal to it.

`is` between a bool or an enum member and a value of another type is a
compile-time error, as it is between numbers; next to an `object` or a
`T | None` of the same type it is the test it reads as.

See `dunder_concepts.h`'s `NatpyHasDunderEq`/`NatpyHasDunderLt`/
`NatpyHasDunderLe`/`NatpyHasDunderGt`/`NatpyHasDunderGe` concepts and the
generic `Ref<T>` comparison operators built on them for the runtime side;
`checker.cpp`'s `type_of_compare`/`common_comparable_type` for the
compile-time compatibility check.

## 9. `Callable[...]` `==`/`!=`: identity, not full closure equality

`Callable[[A, B], R]` lowers to `NatPy::rt::Function<R(A, B)>` (`natpy_rt/function.h`,
control-flow.md): a `std::function` plus the callable's identity (`NatpyCallableIdentity`), recorded
when the value is made. A bare `std::function` has no `operator==`, and recovering what it wraps
needs `std::function::target`, which is C++ RTTI (runtime-type-info.md §8). `==`/`!=` between two
`Callable`-typed operands (emit_source.cpp's `emit_compare_pair`) therefore route through
`PythonEquator` (`natpy_rt/collections.h`), which compares the identities, matching Python's own
identity-based callable equality:

- **A plain module-level function** compares by its function pointer. `Function` records it from
  either `R(*)(Args...)` or `R(*)(Args...) noexcept`: `noexcept` is part of the C++ function type,
  and a function the compiler emits `noexcept` (noexcept-inference.md) must compare and hash like
  any other. `f == f` is `True`, `f == g` is `False` for two different functions, exactly like
  CPython. `PythonHasher` hashes the same identity.
- **A bound method** (`c.method`) compares by its `(receiver, underlying method)` pair, mirroring
  CPython's own `instancemethod.__self__`/`__func__` equality: `c.method == c.method` is `True`
  (same receiver, same method) even though each read builds a logically fresh bound-method value;
  `a.method == b.method` is `False` for `a is not b`. `emit_bound_method` builds this through
  `natpy_make_bound_method<name hash, &Class::method, Recv, R, Args...>` (`collections.h`), which
  records the receiver object's address and a compile-time hash of the method's name as the
  `Function`'s identity. An object has one method of a given name, so `c.method` yields the same
  identity wherever it is written: at two source locations, as `self.method` inside the class, or
  through a base of a subclass that overrides it. No address of the method takes part, so the
  identity is also the same in every shared-library image.
- **A bound method of a `@value_type`** holds a copy of its receiver, which has no identity, so
  neither has the callable: comparing or hashing two raises `ValueError`, like closures below.
- **A `@staticmethod` or `@classmethod`** read through its class or an instance is the plain function.
- **A lambda or other closure** has no identity; comparing two of those raises `ValueError` at
  runtime rather than silently answering `False` for what may actually be the same callable. When
  only one side has an identity the answer is known (`False`), and so it is for one variable read twice
  (`f == f`, `f is f`: `True`).

A variance conversion between two `Callable` types (generic-variance.md) keeps the source's
identity, so the converted value still compares equal to the original.

```python
def twice(x: int) -> int:
    return x * 2

fn: Callable[[int], int] = twice
assert fn == twice          # plain function: pointer identity

class Counter:
    def add(self, x: int) -> int: ...

c = Counter()
m1: Callable[[int], int] = c.add
m2: Callable[[int], int] = c.add
assert m1 == m2              # bound method: (receiver, method) identity, not `m1 is m2`
```

This is the same "identity, not full closure equality" contract `list[Callable[...]]`'s
`.remove()`/`.index()`/`.count()`/`in` already relied on (they, too, dispatch through
`PythonEquator`) — `==`/`!=` on a bare `Callable` value now uses the identical machinery instead of
failing to compile. See `tests/cases/callable_equality.py`.

## 10. Conditional values: `a if c else b`, `a or b`, `a and b`

A ternary and an `and`/`or` chain whose *value* is used return the branch (the
operand) that decided them, never a synthetic `bool` (a chain read only for its
truth is a condition, [dunder-methods.md §3](dunder-methods.md) `__bool__`). Their static type is the **join** of the
branches (checker.cpp's `join_types`, tuple.md §4): the branches' shared type, their
nearest common class, a number both hold when one of them is a `cython.*` native
scalar ([primitives.md §2.1a](../01-type-system/primitives.md)), a `tuple[T, ...]` for fixed tuples of
different shapes ([tuple.md §6](../02-runtime-library/tuple.md)), else `object`, into
which each selected branch is boxed as it is -- `n or 2.5` is the `int` itself or `2.5`,
and prints as CPython does. A `None` branch makes the join nullable (`n or None`); a
chain of nothing but `None`s is None. A function's name is the `Callable` of its signature
(`cb or default`); operands of different signatures have no common one, and the name of a
generic function has no type of its own: compile errors outside a condition. In `a and b or c`, a falsy `a` is tested
again as the value of `a and b`, which only a `__bool__` with an effect can show; a condition tests it once.

Into a typed slot -- a return, an annotated local or field, an argument -- each
branch must fit the slot on its own (a ternary of an `int` and a `str` into an `int`
slot is rejected at the `str`). When the slot is a number or a fixed tuple and the
branches join to something else (`x: float = n if c else 0.5`, `(1, 2) if c else
(0.5, 1.5)` into `tuple[float, float]`, `(1, 2) if c else ()` into `Sequence[int]`), the expression takes the slot's type and every
branch converts to it, exactly as it would on its own (`adopt_slot_number_type`): no
`object` is built for a slot that holds a number. Each branch is converted explicitly
(`static_cast<T>`), never left to C++'s `?:`, whose usual arithmetic conversions would
turn a negative `int32_t` next to a `uint32_t` into a huge unsigned value.

## Open design questions

(none remaining in this document)

## See also

- [dunder-methods.md](dunder-methods.md) — the full dunder-method
  specification for every other category (construction, containers,
  iteration, context managers, ...).
- [collections.md](../02-runtime-library/collections.md) — `__getitem__` /
  `__setitem__` implementation on `list` / `dict`, negative indices, slicing.
- [strings.md](../02-runtime-library/strings.md) — the `str` `operator==` reused
  by dataclass equality.
- [value-vs-reference.md](../01-type-system/value-vs-reference.md) — value vs
  reference context for these operators.
