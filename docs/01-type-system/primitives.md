# C++ Primitive Types (`cython.*`)

> The Cython-style escape hatch: `cython.*` and `cython.libcpp.*` types map
> straight to raw C++ primitives and standard-library containers — no wrapper,
> no boxing, no reference counting.

NatPy mirrors Cython's `cython.*` modules as a
deliberate escape hatch into raw C++ types. These types are mapped **directly**
to C++ with **no wrapper**: a `cython.int` is literally a C++ `int` in the
emitted code — not a `Ref<>`, not a boxed `object`, not a runtime type object.
They exist for interop with hand-written C++ (the natural companion to the
`@__cpp_include__` / `__emit_cpp__` primitives of
[`cpp-glue.md`](../04-compiler-internals/cpp-glue.md)) and for
performance-critical native code that wants to bypass the runtime's type
machinery entirely.

Because these types have no Python-side counterpart, code that uses them is by
nature **NatPy-only**: a module annotated with `cython.int` can never run under
CPython. See the differential-testing note in [§2.5](#25-differential-testing-implication).

## 1. C++ primitive types

These types are mapped directly to C++ primitive types and do not require any
special wrapper.

| Python type                   | C++ type             | Category | Auto → int | From int | From float | From bool |
|-------------------------------|----------------------|----------|------------|---------|------------|-----------|
| `cython.short`                | `short`              | Numeric  | Yes        | Yes     | No         | No        |
| `cython.int`                  | `int`                | Numeric  | Yes        | Yes     | No         | No        |
| `cython.float`                | `float`              | Numeric  | Yes        | No      | Yes        | No        |
| `cython.double`               | `double`             | Numeric  | Yes        | No      | Yes        | No        |
| `cython.bint`                 | `bool`               | Logical  | Yes        | No      | No         | Yes       |
| `cython.long`                 | `long`               | Numeric  | Yes        | Yes     | No         | No        |
| `cython.longlong`             | `long long`          | Numeric  | Yes        | Yes     | No         | No        |
| `cython.ulong`                | `unsigned long`      | Numeric  | Yes        | No      | No         | No        |
| `cython.ulonglong`            | `unsigned long long` | Numeric  | No         | No      | No         | No        |
| `cython.char`                 | `char`               | Numeric  | Yes        | Yes     | No         | No        |
| `cython.void`                 | `void`               | —        | No         | No      | No         | No        |
| `cython.size_t`               | `size_t`             | Numeric  | No         | Yes     | No         | No        |
| `cython.pointer[T]`           | `T*`                 | —        | No         | No      | No         | No        |
| `cython.libc.stdint.int8_t`   | `int8_t`             | Numeric  | Yes        | Yes     | No         | No        |
| `cython.libc.stdint.int16_t`  | `int16_t`            | Numeric  | Yes        | Yes     | No         | No        |
| `cython.libc.stdint.int32_t`  | `int32_t`            | Numeric  | Yes        | Yes     | No         | No        |
| `cython.libc.stdint.int64_t`  | `int64_t`            | Numeric  | Yes        | Yes     | No         | No        |
| `cython.libc.stdint.uint8_t`  | `uint8_t`            | Numeric  | Yes        | Yes     | No         | No        |
| `cython.libc.stdint.uint16_t` | `uint16_t`           | Numeric  | Yes        | Yes     | No         | No        |
| `cython.libc.stdint.uint32_t` | `uint32_t`           | Numeric  | Yes        | Yes     | No         | No        |
| `cython.libc.stdint.uint64_t` | `uint64_t`           | Numeric  | Yes        | Yes     | No         | No        |

Column semantics:

- **Category** — `Numeric`/`Logical` for the arithmetic types; `cython.void`
  and `cython.pointer[T]` carry no numeric category.
- **Auto → int** — whether implicit conversion to Python int (`builtins.int`) is allowed.
- **From int / From float / From bool** — whether a value of Python's `int`,
  `float`, or `bool` may be converted to this type **implicitly**, without an
  explicit `cython.cast` (§4.1). A `No` cell means the conversion still works,
  but only through an explicit `cython.cast`.

`cython.void` maps to C++ `void` and is valid only where C++ `void` is valid.
Arithmetic on the numeric/`cython.bint` types computes in their own C++ types,
following C++'s usual arithmetic conversions, with the operator semantics of
§2.1. The **From** columns describe the intended contract; the checker does not
enforce them yet (see "Open design questions"), so today every Python ↔ native
scalar conversion at an assignment, argument or return is implicit. Everything else is
checked as any other type is: a native scalar converts only to and from a number (an
`object`, a `str` or a class is rejected either way, an `object` slot boxes it), and a
pointer, a `cython.libcpp` container or an iterator is assignable only to its own exact
type -- `vector[cython.int]` is neither a `vector[cython.double]` nor a `list[int]`, and
a pointer is not an integer (`cython.cast` converts one, §4.1).

`T | None` of any of these types is a `std::optional` of the C++ one, narrowed like any other nullable.

## 2. Semantic rules

### 2.1 Arithmetic with Python numbers

`builtins.int` is `int64_t`, `builtins.float` is `double` and `builtins.bool` is
`bool`. An arithmetic operator (`+ - * / // % **`, and `& | ^ << >>` on
integers) between two native scalars computes as C++ does: `cython.double` wins
over `cython.float`, which wins over any integer type, and `/` between two
integers is a Python `float` (§2.6). Two native integers follow C++'s integer
promotions and usual arithmetic conversions — anything narrower than 32 bits
becomes `int`, then the wider type wins and an unsigned type wins a tie in width
(`uint8_t + int32_t` is `int32_t`, `int32_t + cython.longlong` is
`cython.longlong`). A shift (`<<`, `>>`) has its promoted left operand's type,
and neither operand adopts the other's (`1 << n` is a Python `int` shift).
`cython.bint` is C++ `bool` and promotes like a Python `bool` (`b + 1` is an
`int`). `cython.long`/`cython.ulong` are 64 bits on LP64 targets but 32 on
Windows, so the checker treats them as 32-bit, the width every target has.

Between a native scalar `n` and a Python number `p`, the result is decided by the
operands' types (`checker.cpp`'s `native_mixed_result`):

| Python operand `p`                                   | Result                                   |
|------------------------------------------------------|------------------------------------------|
| an `int` or `float` **literal** `n` can hold (`2`, `0.5`, `-1.0`): an integer in a native integer's range (never negative for an unsigned one; `cython.long`/`cython.ulong` hold 32 bits and `cython.char` 0 to 127 for this, what every target guarantees), any integer next to a native float, a float only next to a native float and, for `cython.float`, only zero, an infinity or a value that rounds into its finite normal range (`3.4028235e38`, the largest float32, does) | `n`'s type; the literal is emitted in it (`2.0f`, `static_cast<int32_t>(...)`) |
| any `bool`, or an `int` next to a native float        | `n`'s type                               |
| a non-literal `float` (or a float literal next to a native integer) | Python `float` (`cython.double` when `n` is one) — C++'s `float * double` |
| a non-literal `int` next to a native integer          | Python `int` (an unsigned 64-bit `n` keeps its type) |

So float32 code stays float32 without casts at every literal, while mixing in
a genuine `double` widens exactly as the C++ it lowers to would:

```python
# Python (NatPy source)
x: cython.float = 1.5
y = x * 2.0 + 1          # cython.float
y += 0.25                # cython.float
s: float = 0.1
w = x * s                # float: a Python float variable promotes
i: int32_t = 7
j = i + 1                # int32_t
k = i + big              # int: big is a Python int variable
```

```cpp
// C++ (emitted)
float x = 1.5f;
float y = ((x * 2.0f) + 1.0f);
y = (y + 0.25f);
double s = 0.1;
double w = (x * s);
int32_t i = static_cast<int32_t>(INT64_C(7));
int32_t j = (i + static_cast<int32_t>(INT64_C(1)));
int64_t k = (i + big);
```

Operator semantics on a native result:

- **`/`** on a native floating result is plain IEEE division — `x / 0.0` is
  `inf`/`nan`, never `ZeroDivisionError` — so float32 math carries no branch per
  division. Between integers it is Python's true division in double (§2.6).
- **`//` and `%`** on native floats keep Python's sign rules (`-7.5 % 2.0 ==
  0.5`), computed in the native type (`natpy_native_ffloordiv<T>` /
  `natpy_native_fmod<T>`, `numeric.h`) and IEEE on a zero divisor. On native
  integers they are Python's floor division/modulo, converted back to the
  native type.
- **`**`** on native floats is `std::pow` in that type; on native integers it is
  rounded back to the integer type.
- **Augmented assignment** (`x += 1.0`) follows the same rules.
- **`abs`** keeps the native type; **`round(x)`** is an `int`, **`round(x, n)`**
  keeps a native float's type; **`pow`** mirrors `**`; **`min`/`max`** with two
  or more arguments widen their operands as `+` would and compare in the result
  type — except that a signed operand next to an unsigned integer narrower than
  64 bits compares as a Python `int`, so `max(-1, u32)` never wraps the `-1`, and
  a 64-bit unsigned integer next to a signed one (other than a non-negative
  literal) is a compile error, since no type holds both.

A literal that cannot be held is an ordinary Python operand: `i32 +
10000000000` is an `int` and `f32 * 1e300` a `float`. A float32 literal is the
literal's double rounded to `float` — what `cython.cast(cython.float, ...)`
gives — spelled as the shortest `float` literal.

A numeric literal flowing into a native scalar slot — an assignment, argument,
return or field — is emitted in that type too (`x: cython.float = 0.1` is
`float x = 0.1f`). A float literal outside `cython.float`'s finite normal range
(`1e40`, `1e-50`) cannot initialize a `cython.float`: that is a compile error
rather than a silent `inf` or `0`. Native scalar parameters pass by value.

On native integers `//` and `%` keep Python's floor semantics in the operand
width (an unsigned 64-bit value never passes through `int64_t`), `**` is exact
by repeated squaring and wraps like C++ unsigned arithmetic, and unsigned
subtraction wraps (`u32 - 6` with `u32 == 5` is `4294967295`).

### 2.1a Ternaries and `and`/`or` over native scalars

A ternary or an `and`/`or` chain is the branch that decided it
([operators-dunders.md §10](../03-semantics/operators-dunders.md)); when a branch is a
native scalar and another a number, their join is the one type that holds either value
unchanged (`checker.cpp`'s `native_numeric_join`) -- never C++'s `?:`/usual arithmetic
conversions, which can change a value:

| Branches | Join |
|---|---|
| an integer, a float or a bool next to a different one of the three (`i32 if c else 2.5`) | `object`, each branch boxed as it is (as `int`/`float` join) |
| a numeric literal the native branch holds (literal_fits_native, §2.1) | the native type; the literal is emitted in it (`f32 if c else 1.0` stays `cython.float`) |
| `cython.double` and a Python `float` | `cython.double` (the same double) |
| `cython.float` and a Python `float` value | Python `float` (the float32 widens exactly) |
| two native floats | the wider |
| two integers of the same signedness | the wider |
| a signed integer wider than an unsigned one | the signed one (`int32_t` holds every `uint16_t`) |
| any other signed/unsigned mix, or a native integer and a Python `int`, narrower than 64 bits | Python `int` (`int64_t`): `-3 if c else u32` stays `-3` |
| a 64-bit unsigned integer next to a signed value | `object` (no type holds both) |

Into a number slot each branch converts to the slot instead (operators-dunders.md §10),
so `return x if x < 1.0 else 1.0` in a `-> cython.double` function is a plain `double`
`?:`.

### 2.2 Calls, overloads and operator dunders

A native scalar converts implicitly at an ordinary call, as at an assignment.
When the callee is an `@overload` set
([functions-and-calls.md §11](../03-semantics/functions-and-calls.md)),
selection runs twice: first with native scalars matching only their exact type,
then, if nothing matched, letting a native scalar widen into a Python `float`
(an integer one into `int` as well) and a numeric literal adopt a native
parameter. That is what lets a stdlib function offer a float32 overload next to
its `float` one without capturing Python callers:

```python
@overload
def sqrt(x: cython.float) -> cython.float: ...
@overload
def sqrt(x: float) -> float: ...
def sqrt(x: cython.float | float) -> cython.float | float: ...

sqrt(f32)        # cython.float overload (exact)
sqrt(2.0)        # float overload: exact in the first pass
atan2(f32, 1.0)  # cython.float overload: the literal adopts it in the second pass
atan2(f32, d)    # float overload: f32 widens, d is a Python float variable
```

A binary operator dunder whose operand parameter is a native scalar accepts a
non-nullable Python number as an argument would: a native floating parameter
any number, a native integer parameter integers only (`Vector3F(...) * 2`
against `__mul__(self, s: cython.float)`).

Such an overload set is still usable as a value — `f = math.sqrt`,
`sorted(xs, key=math.fabs)`, `map(math.sqrt, xs)`. A `Callable` slot naming
one overload's exact signature selects it
([unions.md §6](unions.md)); otherwise, when exactly one overload has no native
scalar in its signature, that one is the value (`math.sqrt`'s
`(float) -> float`).

A `cython.double` overload next to a `float` one is legal even though both are
C++ `double`: the native one is emitted under a C++ name of its own, and a native
overload may have a body of its own instead of the implementation's — how a
native overload computes as C++ does while the `float` one keeps CPython's
errors ([functions-and-calls.md §11a](../03-semantics/functions-and-calls.md)).
`sqrt(d)` with `d: cython.double` binds the `cython.double` overload exactly in
the first pass, as `sqrt(f32)` binds the float32 one; so does every `float` of a
module that imports `from cython import double as float`.

### 2.3 float32 math in ordinary code

`cython.float` is not only an interop escape hatch. Reach for it in ordinary
code when the values are float32 at their destination anyway — GPU-facing
records, vertex and matrix data, anything that must be bit-identical between
two code paths that both build it — so the arithmetic is float32 end to end
instead of computed in double and rounded at the boundary. What makes that
practical:

- literals and Python `int`s adopt float32 (§2.1), so `x * 2.0 + 1` needs no
  casts;
- the hot `math` functions have float32 overloads, and `cython.double` ones
  next to them (`sqrt`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`,
  `exp`, `exp2`, `log`, `log2`, `log10`, `pow`, `cbrt`, `fabs`, `copysign`,
  `fmod`, `radians`, `degrees`, the hyperbolic functions, `log1p`, `expm1`),
  which compute as `<cmath>` does — IEEE-754, like native `/` (§2.1): a
  negative `sqrt` or an out-of-range `acos` is NaN, `log(0.0)` is `-inf`,
  `exp(1000.0)` is `inf`, with no domain check, no branch and no raise, and the
  overload is `noexcept`. Only the `float` overload has CPython's `ValueError`
  and `OverflowError`, so a NaN check is the caller's (`math.isnan(r)`);
- a float32 prints as its own shortest round-trip repr: `0.1f + 0.2f` prints
  `0.3` (in `print`, `str`, `repr`, f-strings and container reprs), where the
  same sum in double prints `0.30000000000000004`;
- a `@value_type` over `cython.float` fields (a `Vector3F`) is used from
  ordinary code like any other value type.

Keep three things in mind. A Python `float` *variable* — including a module
constant such as `math.pi` — widens the expression to double; write
`cython.cast(cython.float, math.pi)` once into a float32 constant to stay in
float32. Values computed in float32 differ from CPython's double results, so a
module using `cython.float` is NatPy-only (§2.5). And neither native `/` nor
a native `math` call raises: a zero divisor or a domain error is an IEEE value.

### 2.4 `pointer[T]` arithmetic

`cython.pointer[T]` maps to `T*` — a pointer to a C++ primitive type. It is
restricted to a deliberately small operation set:

- A `cython.pointer[T]` may only be **added to** or **subtracted from** an
  integer (`p + 2`, `p - 1`, `2 + p`).
- `pointer[T] - pointer[T]` yields a `cython.size_t` representing the number of
  `T` positions between the two pointers.
- Any other arithmetic on a pointer (`p + q`, `1 - p`, `p + 0.5`, a pointer
  difference of two pointee types) is a compile error.
- `pointer[T]` supports subscript, both read (`p[i]`) and write-through
  (`p[i] = x`), lowering to plain C++ pointer indexing (`p[i]`), with no
  bounds checking — same discipline as the raw C++ it stands in for.
- `pointer[T]` supports `==`/`!=`/`<`/`<=`/`>`/`>=`, falling through to a
  plain C++ pointer comparison (`p == q`, etc.) since neither operand
  resolves to a dunder-bearing reference class.
- `T` may also be a plain data `@value_type` (refcount-elision.md Phase 3c's plain data: numbers, nested plain data,
  no handle, no user construction): `cython.pointer[Particle]`, made with `cython.cast` from an address
  (`buffer_info()`, an ECS column), is a typed view of a column of records: `p[i].x` reads one field in place and
  `p[i].x = v` / `p[i] = Particle(...)` write it. A frozen region keeps such reads and writes (refcount-elision.md
  Phase 3f), so a loop over two columns compiles to two raw pointers. Nothing proves that two pointers do not
  overlap: that is the program's contract, as in C++.
- No dereference operator (`*p`) is exposed at the Python syntax level —
  `p[0]` is the spelling for "the value `p` points at". This is deliberately
  minimal: nothing yet demands a bare unary-`*` spelling in NatPy source.

```python
# Python (NatPy source)
p: cython.pointer[cython.int] = ...
q: cython.pointer[cython.int] = p + 2
n: cython.size_t = q - p
first: cython.int = p[0]
p[0] = 99
```

```cpp
// C++ (emitted)
int* p = ...;
int* q = p + 2;
size_t n = q - p;   // 2
int first = p[0];
p[0] = 99;
```

### 2.5 Differential-testing implication

`cython.*`/`cython.libcpp.*` features have no CPython-executable equivalent —
the `cython` namespace does not exist under CPython, so a fixture that uses it
cannot be run by the CPython oracle as-is. Follow the established convention for
NatPy-only features (the same approach used for `isinstance(x, Sequence[int])`,
which CPython rejects with `TypeError` — see [`generics.md`](generics.md) and
`tests/cases/classes_interfaces.py`): the CPython side of a differential
fixture either skips the `cython.*` assertions or substitutes a control-flow
no-op, so the oracle run stays a sanity check while only the NatPy-compiled
binary exercises the real behavior. See
[`testing.md`](../04-compiler-internals/testing.md).

### 2.6 Integer arithmetic

Native integers (`cython.int`, `cython.long`, `cython.size_t`, the
`cython.libc.stdint` types, ...) compute as C++ does, with every result defined,
and compare and convert as Python does. `cython.bint` is C++ `bool` and behaves
as a Python `bool`.

| Operation | Rule |
|---|---|
| `+` `-` `*` `&` `\|` `^` | C++'s integer promotions and usual arithmetic conversions decide the type (§2.1); `cython.long` is 64 bits there, as on the LP64 targets. A **signed** result wraps modulo 2**bits on overflow (`int32_t(2147483647) + 1 == -2147483648`), computed by `natpy_arith_add/sub/mul` (`numeric.h`) in `uint64_t` and narrowed, where C++ itself leaves signed overflow undefined. The helpers deduce the C++ type from their operands, so a `cython.long` operand is never narrowed whatever its platform width. An unsigned result wraps, as in C++. The same helpers carry `+`, `-`, `*` and unary `-` in a generic body, so an instantiation with a native integer wraps too. |
| `<<` `>>` | The promoted left operand's type. A negative count raises `ValueError("negative shift count")`, as in Python; a count of the type's width or more shifts every bit out — `0`, or `-1` for `>>` of a negative value — where C++ is undefined (`natpy_native_shl/shr<T>`). |
| unary `-` `~` `+`, `abs()` | The promoted type: `-u8` is an `int32_t`, `abs(int8_t(-128)) == 128`. Signed negation wraps (`-int32_t(-2147483648)` is itself); unsigned negation wraps, as in C++. |
| `/` | A Python `float` (double) with Python's `ZeroDivisionError`: exact up to 2**53, unlike a float32. |
| `//` `%` `divmod()` | Python's floor division and remainder in the promoted type, `ZeroDivisionError` on a zero divisor; an unsigned 64-bit value never passes through `int64_t`, and the one overflowing quotient, a signed minimum `// -1`, wraps to the minimum (`% -1` is `0`). |
| `**` | Exact repeated squaring in the result type, wrapping like `*`. |
| `==` `!=` `<` `<=` `>` `>=` | By value, as in Python: two integers of different signedness (native or Python `int`) compare through C++20's `std::cmp_equal`/`std::cmp_less`/... family (`natpy_int_eq`/`natpy_int_lt`/..., which first promote `cython.char`, whose signedness is the platform's), so `int32_t(-5) < uint32_t(3)` and `uint64_t(2**64 - 1) != -1`. Tuples with such a pair at any depth compare element by element (`natpy_value_compare`/`natpy_value_equal`): the first unequal pair decides with its own `<`, so a NaN pair makes every ordering `False`, and `==` never needs an ordering. `in`, `count()`, `index()` and dict membership on containers of native integers follow the rule (`456 in list[uint8_t]` is `False`), as do `min`/`max` (§2.1). |

A native integer next to a non-literal Python `int` computes as a Python `int`
(`int64_t`, §2.1) — `int64_t_value + int_var` is ordinary `int` arithmetic, whose
overflow is the open question below, not a native wrap. Its `+`, `-`, `*` and unary
`-` are C++'s own operators where the result provably fits in 64 bits, and
`natpy_iadd`/`isub`/`imul`/`ineg`, which wrap, everywhere else
([operator-ir.md §4](../04-compiler-internals/operator-ir.md#4-what-an-int-can-hold)):
`c = a + (b + 7)` after `a = 3` and `b = 4`, `i += 1` under `while i < n`, but
`natpy_iadd(total, x)` in a loop that sums.

Conversions:

- **A literal into a native integer slot** — an assignment, argument, return,
  field or display element — must fit: `x: uint8_t = 300`, `w: uint32_t = -1`
  and a float literal (`i: int32_t = 1.5`) are compile errors.
  `cython.cast(uint8_t, 300)` wraps explicitly. An integer literal past
  `int64_t` (`18446744073709551615`) is accepted only where it is exact: an
  unsigned 64-bit slot or comparison operand it fits, `-9223372036854775808` as
  a signed 64-bit value, or a float slot (its nearest double); anywhere else it
  is a compile error, since a Python `int` is 64 bits. In arithmetic, a literal that
  does not fit simply stays a Python `int` (§2.1).
- **A Python `int` variable into a narrower native slot** converts implicitly and
  wraps as C++ does (`x: int = 300; y: uint8_t = x` stores `44`): engine code
  narrows indices and counts constantly, and the value is decided at run time.
  A container display's elements convert the same way into a native element type
  wherever the display flows — an annotated variable, an argument, a return, an
  `extend()`/`+=` operand, a nested display (`[x, 2]` as a `list[uint8_t]`) — and
  its literals must fit it; a native element into a `list[int]`/`list[float]`
  widens. A tuple display's elements meet the target tuple's slots one by one.
- **A native integer into a Python `int` slot** converts implicitly when nothing
  can be lost. A 64-bit unsigned value (`uint64_t`, `cython.ulong`,
  `cython.ulonglong`) may not fit `int64_t`, so it is a compile error there;
  `int(x)` is the checked conversion and raises `OverflowError` past
  `2**63 - 1`. `cython.size_t` — what `cython.sizeof` and a container's `size()`
  return — converts implicitly: a size never exceeds `2**63 - 1`.
- **`cython.long` / `cython.ulong`** are 64 bits on LP64 targets and 32 on
  Windows, so a literal adopts them only when it fits 32 bits.

Native integers work wherever Python integers do:

- **As an index** of a `list`, `str`, `bytes`, `tuple[T, ...]` (`natpy_native_index`):
  an unsigned value past `int64_t` raises `IndexError`, as CPython does for an
  index that does not fit a `ssize_t`. A native integer is also a slice bound (but
  a 64-bit unsigned one is rejected there) and a key for a class's `int`-typed
  item dunder (`bytearray[k] = 65`).
- **In ordering:** `sorted`, `list.sort`, `min` and `max` order native lists in
  their own type.
- **In container comparisons:** two lists or two sets whose element types are
  different numbers (`list[uint8_t]` and `list[int]`) compare by value
  (`natpy_seq_compare`/`natpy_set_equal`), as Python's do: `[44, 3] == [300, 3]`
  is `False` and `<` is lexicographic. Containers of a native element type and a
  non-numeric one, or of different kinds (a list and a set), are a compile
  error. Membership converts the needle by value as well: `300.0 in
  list[uint8_t]` and `(257, 2) in set[tuple[uint8_t, int]]` are `False`.
- **As container elements and keys:** `list[uint8_t]`, `set[uint16_t]`,
  `dict[uint32_t, str]` store the raw values; a native integer hashes as the
  `int` it equals.
- **In f-strings:** every value formats exactly, including `uint64_t` values past
  `2**63 - 1`.

## 3. Special C++ types (`cython.libcpp.*`)

These types are mapped directly to the corresponding C++ standard-library
special types and do not require any special wrapper.

| Python type                                  | C++ type                             |
|----------------------------------------------|--------------------------------------|
| `cython.libcpp.vector[T]`                    | `std::vector<T>`                     |
| `cython.libcpp.vector_iterator[T]`           | `std::vector<T>::iterator`           |
| `cython.libcpp.unordered_map[K, V]`          | `std::unordered_map<K, V>`           |
| `cython.libcpp.unordered_map_iterator[K, V]` | `std::unordered_map<K, V>::iterator` |
| `cython.libcpp.unordered_set[K]`             | `std::unordered_set<K>`              |
| `cython.libcpp.unordered_set_iterator[K]`    | `std::unordered_set<K>::iterator`    |

The compiler must type-check against — and lower to — exactly the method
surfaces listed below.

Every `cython.*`/`cython.libcpp.*`/`cython.libc.stdint.*` *type* in this
document is shown in its fully-dotted spelling, the canonical form; a bare
name imported via `from cython.libcpp import vector` (optionally
`as`-aliased) resolves identically — construction, `__getitem__`/
`__setitem__`, and every method call above all work the same way regardless
of which spelling a fixture uses (`tests/cases/cython_native.py` exercises
both for the scalar/stdint/libcpp-container types). The native *functions*
(`cython.cast`/`cython.sizeof`/`cython.likely`/`cython.unlikely`/
`cython.address`, §4.1) are only exercised in their dotted form.

### 3.1 Methods of `cython.libcpp.vector[T]` and `cython.libcpp.vector_iterator[T]`

- `cython.libcpp.vector[T].push_back(self, x: T) -> None`
- `cython.libcpp.vector[T].pop_back(self) -> None`
- `cython.libcpp.vector[T].size(self) -> cython.size_t`
- `cython.libcpp.vector[T].capacity(self) -> cython.size_t`
- `cython.libcpp.vector[T].reserve(self, n: cython.size_t) -> None`
- `cython.libcpp.vector[T].clear(self) -> None`
- `cython.libcpp.vector[T].empty(self) -> cython.bint`
- `cython.libcpp.vector[T].front(self) -> T`, `cython.libcpp.vector[T].back(self) -> T`
- `cython.libcpp.vector[T].at(self, i: cython.size_t) -> T`
- `cython.libcpp.vector[T].resize(self, n: cython.size_t, x: T = T()) -> None`
- `cython.libcpp.vector[T].shrink_to_fit(self) -> None`
- `cython.libcpp.vector[T].insert(self, at: cython.libcpp.vector_iterator[T], x: T) -> cython.libcpp.vector_iterator[T]`
- `cython.libcpp.vector[T].erase(self, first: cython.libcpp.vector_iterator[T], last: ... = first + 1) -> cython.libcpp.vector_iterator[T]`
- `cython.libcpp.vector[T].swap(self, other: cython.libcpp.vector[T]) -> None`
- `cython.libcpp.vector[T].__getitem__(self, i: cython.size_t) -> T`
- `cython.libcpp.vector[T].__setitem__(self, i: cython.size_t, x: T) -> None`
- `cython.libcpp.vector[T].begin(self) -> cython.libcpp.vector_iterator[T]`
- `cython.libcpp.vector[T].end(self) -> cython.libcpp.vector_iterator[T]`
- `cython.libcpp.vector[T].data(self) -> cython.pointer[T]`
- `cython.libcpp.vector_iterator[T].__add__(self, i: int) -> cython.libcpp.vector_iterator[T]`

```python
# Python (NatPy source)
v: cython.libcpp.vector[cython.int] = cython.libcpp.vector[cython.int]()
v.push_back(10)
v.push_back(20)
x: cython.int = v[0]
v[1] = 30
n: cython.size_t = v.size()
it: cython.libcpp.vector_iterator[cython.int] = v.begin()
it2: cython.libcpp.vector_iterator[cython.int] = it + 1
p: cython.pointer[cython.int] = v.data()
first: cython.int = p[0]
```

```cpp
// C++ (emitted)
std::vector<int> v;
v.push_back(10);
v.push_back(20);
int x = v[0];
v[1] = 30;
size_t n = v.size();
std::vector<int>::iterator it = v.begin();
std::vector<int>::iterator it2 = it + 1;
int* p = v.data();
int first = p[0];
```

`.data()` is a thin binding onto `std::vector<T>::data()`: same caveats as
the C++ standard method (the returned pointer is invalidated by any
reallocating mutation of the vector, and calling it on an empty vector
yields an implementation-defined value — dereferencing/indexing that value
is undefined behavior, same as in C++). NatPy does not add any safety net
on top; this is a raw-interop primitive.

`vector[T]` (and other `cython.libcpp`/`cython.*` native-C++ types) can
also be used as a **class field** type, with the same semantics as a local
variable.

As a **parameter**, a `cython.libcpp` container is a value like a `@value_type`
([value-vs-reference.md §4a](value-vs-reference.md#4a-aggregate-parameters-always-const-t)):
the C++ parameter is `const std::vector<T>&`, and a body that changes it, or
needs it as a non-const C++ object, works on its own copy made on entry, so the
caller's container never changes. Besides a store (`v[i] = x`), that is every
container method other than the read-only accessors (`size`, `capacity`, `empty`,
`front`, `back`, `at`, `count`, `contains`, `__getitem__` of a `vector`): `push_back`,
`data()`, `begin()`, `find`, an `unordered_map` read `m[k]` (C++ `operator[]`
inserts a missing key), and `cython.address(v)`, whether on the parameter or a
chain rooted at it (`b.items.data()` on a `@value_type` parameter `b`). A
pointer `.data()` returns there points into that copy, valid until the function
returns.

Every method takes exactly the arguments listed here, by position; `it + i` exists on a `vector_iterator` only, as in
C++, where the iterators of a hash container just step.

### 3.2 Methods of `cython.libcpp.unordered_map[K, V]` and `cython.libcpp.unordered_map_iterator[K, V]`

- `cython.libcpp.unordered_map[K, V].insert(self, k: K, v: V) -> None`
- `cython.libcpp.unordered_map[K, V].erase(self, k: K) -> None`
- `cython.libcpp.unordered_map[K, V].find(self, k: K) -> cython.libcpp.unordered_map_iterator[K, V]`
- `cython.libcpp.unordered_map[K, V].size(self) -> cython.size_t`
- `cython.libcpp.unordered_map[K, V].clear(self) -> None`
- `cython.libcpp.unordered_map[K, V].empty(self) -> cython.bint`
- `cython.libcpp.unordered_map[K, V].count(self, k: K) -> cython.size_t`, `cython.libcpp.unordered_map[K, V].contains(self, k: K) -> cython.bint`
- `cython.libcpp.unordered_map[K, V].at(self, k: K) -> V`
- `cython.libcpp.unordered_map[K, V].reserve(self, n: cython.size_t) -> None`
- `cython.libcpp.unordered_map[K, V].swap(self, other: cython.libcpp.unordered_map[K, V]) -> None`
- `cython.libcpp.unordered_map[K, V].__getitem__(self, k: K) -> V`
- `cython.libcpp.unordered_map[K, V].__setitem__(self, k: K, v: V) -> None`
- `cython.libcpp.unordered_map[K, V].begin(self) -> cython.libcpp.unordered_map_iterator[K, V]`
- `cython.libcpp.unordered_map[K, V].end(self) -> cython.libcpp.unordered_map_iterator[K, V]`
- `cython.libcpp.unordered_map_iterator[K, V].first(self) -> K`
- `cython.libcpp.unordered_map_iterator[K, V].second(self) -> V`

```python
# Python (NatPy source)
m: cython.libcpp.unordered_map[cython.int, cython.float] = \
    cython.libcpp.unordered_map[cython.int, cython.float]()
m[1] = 3.14
m.insert(2, 1.5)
k: cython.int = 1
found: cython.libcpp.unordered_map_iterator[cython.int, cython.float] = m.find(k)
it: cython.libcpp.unordered_map_iterator[cython.int, cython.float] = m.begin()
key: cython.int = it.first()
val: cython.float = it.second()
```

```cpp
// C++ (emitted)
std::unordered_map<int, float> m;
m[1] = 3.14f;
m.insert({2, 1.5f});
int k = 1;
std::unordered_map<int, float>::iterator found = m.find(k);
std::unordered_map<int, float>::iterator it = m.begin();
int key = it->first;
float val = it->second;
```

### 3.3 Methods of `cython.libcpp.unordered_set[K]` and `cython.libcpp.unordered_set_iterator[K]`

- `cython.libcpp.unordered_set[K].insert(self, k: K) -> None`
- `cython.libcpp.unordered_set[K].erase(self, k: K) -> None`
- `cython.libcpp.unordered_set[K].size(self) -> cython.size_t`
- `cython.libcpp.unordered_set[K].count(self, k: K) -> cython.size_t`
- `cython.libcpp.unordered_set[K].clear(self) -> None`
- `cython.libcpp.unordered_set[K].empty(self) -> cython.bint`, `cython.libcpp.unordered_set[K].contains(self, k: K) -> cython.bint`
- `cython.libcpp.unordered_set[K].find(self, k: K) -> cython.libcpp.unordered_set_iterator[K]`
- `cython.libcpp.unordered_set[K].reserve(self, n: cython.size_t) -> None`
- `cython.libcpp.unordered_set[K].swap(self, other: cython.libcpp.unordered_set[K]) -> None`
- `cython.libcpp.unordered_set[K].begin(self) -> cython.libcpp.unordered_set_iterator[K]`
- `cython.libcpp.unordered_set[K].end(self) -> cython.libcpp.unordered_set_iterator[K]`

```python
# Python (NatPy source)
s: cython.libcpp.unordered_set[cython.int] = cython.libcpp.unordered_set[cython.int]()
s.insert(10)
s.insert(20)
present: cython.size_t = s.count(10)
n: cython.size_t = s.size()
s.erase(10)
```

```cpp
// C++ (emitted)
std::unordered_set<int> s;
s.insert(10);
s.insert(20);
size_t present = s.count(10);   // 1
size_t n = s.size();            // 2
s.erase(10);
```

## 4. C++ functions and expressions

These functions are mapped directly to C++ functions or expressions and do not
require any special wrapper.

### 4.1 Native functions

| Python function                                | C++ expression                  |
|------------------------------------------------|---------------------------------|
| `cython.cast(t: type[T], x) -> T`              | `static_cast<T>(x)`; integer ↔ pointer and pointer ↔ pointer through `reinterpret_cast` |
| `cython.sizeof(t: type) -> cython.size_t`      | `sizeof(t)`                     |
| `cython.offsetof(t: type, f: str) -> cython.size_t` | `offsetof(t, f)`           |
| `cython.likely(cond: bool) -> cython.bint`     | `static_cast<bool>(NATPY_BUILTIN_EXPECT(cond, 1))`; the whole test of an `if`: `if (cond) [[likely]]` |
| `cython.unlikely(cond: bool) -> cython.bint`   | `static_cast<bool>(NATPY_BUILTIN_EXPECT(cond, 0))`; the whole test of an `if`: `if (cond) [[unlikely]]` |
| `cython.address(v: T) -> cython.pointer[T]`    | `&v`                            |

`cython.cast` is the explicit conversion operator described in §2.1/§2.2 — it
lowers to C++ `static_cast` with no runtime type check (unlike `typing.cast` /
`unbox` on `object`, see [`value-vs-reference.md §6`](value-vs-reference.md#6-boxing-value-types-to-object)).
Between an integer (a Python `int` or a native integer) and a
`cython.pointer[T]`, and between two pointer types, it goes through
`reinterpret_cast` instead — the only C++ cast that converts them:
`reinterpret_cast<T*>(static_cast<std::uintptr_t>(x))` for an address into a
pointer, `static_cast<I>(reinterpret_cast<std::uintptr_t>(p))` for a pointer into
an integer. A pointer converts to nothing else: casting one to or from a
`cython.bint`, a float or any other type is a compile error. That is how an address from `buffer_info()` becomes a typed pointer
to write through:

```python
raw = bytearray(b"abcd")
addr, n = raw.buffer_info()
p: cython.pointer[uint8_t] = cython.cast(cython.pointer[uint8_t], addr)
p[1] = 90                      # raw is now bytearray(b"aZcd")
back: int = cython.cast(int, p)  # == addr
```

The pointer is valid only while the buffer is alive and not resized, as for
`buffer_info()` itself.
The type comes as an argument, never a subscript: `cython.sizeof[T]()` and the
other subscripted forms are check-time errors.

`cython.sizeof` takes a type or a value. An argument that resolves as a type is
that type: a class (`cython.sizeof(Light)`), a native or builtin type
(`cython.sizeof(cython.double)`, `cython.sizeof(int)`), a pointer, container or
tuple type, a generic instantiation (`cython.sizeof(Pair[cython.double])`) or a
type alias. A class is never its `type[T]` object. An argument whose root name is
a variable in scope is a value (`cython.sizeof(light)`). So `sizeof(T)` and
`sizeof(an instance of T)` agree. For a reference class both are the size of its
`Ref<T>` handle.

`cython.offsetof(T, "field")` is a field's byte offset inside a `@value_type`.
Use it to pin a C-layout record against its native or shader-side
declaration. `T` must be a non-generic `@value_type` or a concrete instantiation
of a generic one (`Pair[cython.double]`). The field name must be a string literal
naming one of `T`'s fields, inherited ones included. `T` must be standard-layout,
because C++ `offsetof` is only well-defined there. A `@value_type` is standard-layout
unless its fields are split between a `@value_type` base and a subclass, a field stores
a fixed tuple of two or more slots (a `std::tuple` of several slots is never
standard-layout, on any of the three C++ libraries) or a `Callable` (libstdc++'s
`std::function` is not), or a field stores such a type inline (directly, as `X | None` or in a tuple). This rule
(`value_type_is_standard_layout`) also decides where the emitted header asserts
`std::is_standard_layout_v`. Anything else is a check-time error.
The emitted `offsetof` goes through a local type alias, so a template-id's `,`
never splits the macro's arguments, and the field is the escaped C++ member
name.

```python
@dataclass(frozen=True)
@value_type
class GpuLight:
    position_x: cython.float
    position_y: cython.float
    position_z: cython.float
    range: cython.float
    color: cython.libc.stdint.uint32_t

assert cython.sizeof(GpuLight) == 20
assert cython.offsetof(GpuLight, "range") == 12
```

`int(x)`/`float(x)` convert any `cython.*` numeric scalar (`cython.size_t`,
`cython.float`, the `cython.libc.stdint` integers, ...) explicitly, like a
Python numeric primitive (a `static_cast`). An unsigned 64-bit value above
`2**63 - 1` raises `OverflowError` in `int()` instead of wrapping, because NatPy's
`int` is 64-bit. `print`/`str`/`repr` format every
native integer width. This is the explicit direction only; the implicit C++ →
Python matrix stays an open question below.

`cython.likely`/`cython.unlikely` lower to `NATPY_BUILTIN_EXPECT`
(`runtime/include/natpy_rt/natpy.h`), a portable macro wrapping GCC/Clang's
`__builtin_expect(!!(cond), expected)` branch-prediction hint — MSVC's
`cl.exe` has no equivalent *expression*-position builtin, so on MSVC the
macro expands to the condition unchanged (a pure perf-hint difference,
never an observable behavior difference). Codegen emits the portable macro
call rather than the GCC/Clang builtin directly, keeping generated C++
backend-agnostic (AGENTS.md's "no compiler-specific extensions required");
the compiler-specific choice is made once, in the runtime header every
generated translation unit already includes. The macro's `long` is cast back to
`bool`. When the hint is the whole test of an `if`/`elif`, the branch gets the
standard C++20 attribute instead (`if (i > 0) [[likely]] {`), which MSVC honors
too. The `natpy` shim's `likely()`/`unlikely()` are the same hints for code that
also runs under CPython ([cpp-glue.md](../04-compiler-internals/cpp-glue.md)).

```python
# Python (NatPy source)
x: cython.double = 3.7
i: cython.int = cython.cast(cython.int, x)
sz: cython.size_t = cython.sizeof(cython.int)
p: cython.pointer[cython.double] = cython.address(x)
if cython.likely(i > 0):
    pass
```

```cpp
// C++ (emitted)
double x = 3.7;
int i = static_cast<int>(x);
size_t sz = sizeof(int);
double* p = &x;
if (i > 0) [[likely]] {
}
```

### 4.2 `cython.libcpp.*` method-to-expression mappings

In the right-hand column, `v`, `m`, and `it` denote the bound receiver
expression (the object the method is called on).

| Python method | C++ expression |
|---|---|
| `cython.libcpp.vector[T].__getitem__(self, i: cython.size_t) -> T` | `v[i]` |
| `cython.libcpp.vector[T].__setitem__(self, i: cython.size_t, x: T) -> None` | `v[i] = x` |
| `cython.libcpp.vector_iterator[T].__add__(self, i: int) -> cython.libcpp.vector_iterator[T]` | `it + i` |
| `cython.libcpp.unordered_map[K, V].__getitem__(self, k: K) -> V` | `m[k]` |
| `cython.libcpp.unordered_map[K, V].__setitem__(self, k: K, v: V) -> None` | `m[k] = v` |
| `cython.libcpp.unordered_map_iterator[K, V].first(self) -> K` | `it->first` |
| `cython.libcpp.unordered_map_iterator[K, V].second(self) -> V` | `it->second` |

## 5. `-fnative-numbers`: Python numbers computed as native ones

`-fnative-numbers` (project key `native-numbers = true`, [cli.md](../04-compiler-internals/cli.md),
[project-config.md](../04-compiler-internals/project-config.md) §4.2) makes every module the build compiles compute
on its Python `float`s and `int`s as it would on `cython.double` and `cython.longlong` (§2.1, §2.6): what writing
`from cython import double as float` at the top of every module would do to its arithmetic. It is off by default.

### 5.1 What changes

| Operation | Without the option (Python) | With it (`cython.double` / `cython.longlong`) |
|---|---|---|
| `a / b`, a `float` operand | `ZeroDivisionError` on a zero divisor | IEEE division: `1.0 / 0.0` is `inf`, `0.0 / 0.0` is `nan` |
| `a / b`, two `int`s | true division, `ZeroDivisionError` | unchanged: `cython.longlong / cython.longlong` is Python's true division (§2.6) |
| `a // b`, `a % b`, `divmod`, a `float` operand | Python's signs, `ZeroDivisionError` | Python's signs in `double` (`natpy_native_ffloordiv` / `natpy_native_fmod`); IEEE on a zero divisor (`7.5 // 0.0` is `inf`, `7.5 % 0.0` is `nan`) |
| `a // b`, `a % b`, two `int`s | floor, `ZeroDivisionError` | unchanged (`natpy_arith_floordiv` / `natpy_arith_mod`) |
| `a ** b`, `pow(a, b)`, a `float` operand | `math.pow`'s rules: `ZeroDivisionError` for `0.0 ** -1`, `ValueError` for a negative base and a fractional exponent | `std::pow`: `0.0 ** -1.0` is `inf`, `(-8.0) ** (1/3)` is `nan` |
| `a ** b`, two `int`s | exact, `OverflowError` past 64 bits | wraps like `*` (`2 ** 64` is `0`) |
| a stdlib `math` function on a `float` | `ValueError` / `OverflowError` (`sqrt(-1.0)`, `log(0.0)`, `exp(1000.0)`) | its `cython.double` overload: IEEE, never raises (`nan`, `-inf`, `inf`), `noexcept` |
| `+`, `-`, `*`, unary `-`, comparisons, `abs`, `min`, `max`, `round`, `int()`, `float()`, formatting | | unchanged: Python's `float` is already a C++ `double` and Python's `int` already wraps (§2.6, open question "Python `int` overflow") |

A `math` function whose `float` overload returns another type than its `cython.double` one keeps the Python
overload: `math.floor(x)` is still an `int` and still raises `OverflowError` on `inf`. The option never changes a
type: see §5.2.

### 5.2 What does not change: types, interfaces, ABI

The option is a lowering choice, not a type alias. A `float` stays `builtins.float` and an `int` stays `builtins.int`
everywhere a type is written down: signatures, fields, module variables, container elements (`list[float]` is still a
`list[float]`, not a `list[cython.double]`), `isinstance(x, float)`, the boxed value of an `object`, the `.ntpi`
interface and its fingerprint. Both are the same C++ type as before (`double`, `int64_t`), so the ABI is unchanged too.
This is the one deliberate difference from literally writing `from cython import double as float`, which would
retype the module's signatures and containers and make its `list[float]` parameters invariant mismatches for every
caller without the alias.

It follows that the option is safe across every boundary:

- **Per compilation unit.** It applies to the modules this build emits, never to a library bundle it links: a
  bundle's code was emitted when the bundle was built. A library built with it links into a program built without
  it, and the reverse; each side computes as it was compiled (`tests/harness/test_native_numbers_bundle_e2e.py`).
- **Interfaces.** The `.ntpi` of a module is byte-identical with and without the option. S5.7's noexcept inference
  does not use it: a division stays "may throw" in the verdicts even where it cannot, so `nothrow` and `noexcept`
  do not depend on it.
- **Headers.** Code a consumer compiles from a bundle's header -- a generic function's template, an `@__inline__`
  body, a `Final` constant's `constexpr` initializer or the rendered value an importer inlines -- carries the
  arithmetic of the module that wrote it.
- **Flavor and manifest.** The option is not part of the flavor id and the bundle manifest does not record it: it
  changes nothing a consumer links against or must match ([library-bundles.md §4a](../04-compiler-internals/library-bundles.md)).
  A published bundle built with it says so in its own documentation.
- **Incremental builds.** It is part of the build-options key: turning it on or off rebuilds every module.

### 5.3 No width option

The option has no float32 width. Single precision would change the C++ type, so every signature, field, container
and value type the module declares, and with them the interface and the ABI that §5.2 keeps fixed; code that wants
float32 writes `cython.float` where the values are float32 (§2.3), field by field and local by local.

### 5.4 Deviations from Python

Every row of §5.1 marked as changing is a deviation from CPython: a program relying on `ZeroDivisionError`,
`ValueError` or `OverflowError` from float arithmetic or `math` gets an `inf` or a `nan` instead, and an integer
`**` past 64 bits wraps. A module compiled with the option is NatPy-only for those operations, like any module using
`cython.*` (§2.5); its fixtures are `native-only` (testing.md §2, `natpy-flags:`).

## Open design questions

- **`cython.bint` vs `bool`.** Is `cython.bint` a distinct nominal type or a
  compiler alias of Python `bool`/C++ `bool`? This decides whether `bint`
  values may mix with Python `bool` operands in expressions.
- **The rest of the conversion matrix.** §2.6 checks the conversions that lose
  a value silently and can be decided at compile time (an out-of-range literal,
  a 64-bit unsigned value into `int`) and keeps a Python `int` *variable* into a
  narrower native slot an implicit, wrapping conversion. Whether the §1 matrix's
  remaining `No` cells (a Python `float` into a native integer, a native float
  into `int`) should need a `cython.cast` is open; today C++ converts them
  implicitly.
- **Python `int` overflow.** A Python `int` is `int64_t` (and under `-fnative-numbers` its `**` wraps too, §5). Nothing it does is C++
  undefined behaviour: `+`/`-`/`*`/`<<` and unary `-` wrap modulo 2**64 like
  a native integer does (§2.6), as inline unsigned arithmetic wherever the result is not known to fit -- which keeps the
  low bits CPython's wider result has, so `(x << k) & mask` hashing/bit-packing
  code agrees -- a shift by 64 or more gives 0 (-1 for `>>` of a negative value),
  and a negative count raises `ValueError`. `**` (operators-dunders.md §5a),
  `-2**63 // -1`, and `int()` of a float or decimal string past the range raise
  `OverflowError`; `int()` of NaN/infinity raises as in CPython. Whether
  `+`/`-`/`*` should raise too, instead of wrapping, is open: checking every one
  costs a branch on the hot path and makes every integer expression a possible
  raise point for noexcept inference.
- **`pointer[T]` difference result type.** `pointer[T] - pointer[T]` returns
  `cython.size_t`; whether that should track C++'s `ptrdiff_t`/`size_t`
  semantics exactly, and the precise set of allowed arithmetic operators beyond
  `+`/`-` with integers, needs a decision.
## See also

- [value-vs-reference.md](value-vs-reference.md) — Python's value types and why
  the `cython.*` family is a separate, raw, wrapper-free family.
- [memory-model.md](memory-model.md) — `object`, `Ref<T>`, and where raw C++
  primitives sit entirely outside the reference-counted heap.
- [generics.md](generics.md) — PEP 695 type parameters; `cython.pointer[T]` and
  `cython.libcpp.vector[T]` reuse the same substitution machinery.
- [cpp-glue.md](../04-compiler-internals/cpp-glue.md) — `@__cpp_include__` /
  `__emit_cpp__`, the companion escape hatch into hand-written C++.
- [testing.md](../04-compiler-internals/testing.md) — differential testing and
  the NatPy-only-feature convention referenced in §2.5.
- [mapping-tables.md](../99-codegen-reference/mapping-tables.md) — consolidated
  quick-reference table for these mappings.
