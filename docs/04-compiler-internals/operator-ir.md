# Operators in the Typed IR

How an operator computes depends on what its operands are: `a / b` is a call of
`__truediv__`, a division that raises on zero, an exact quotient of two ints, or
the CPU's own division of two `cython.double`s. The checker (S5) decides which,
once the operands have their last types, and records it. The analyses judge that
answer and codegen (S6) spells it; neither looks at the operands' types to decide
it again. The decision is one file, `src/sema/operator_rules.{h,cpp}`.

## 1. Arithmetic

`TypedAnnotations::arithmetic` is set on a binary operator, on `-`, `+` and `~`,
on an augmented assignment without an in-place dunder, and on a call of `pow` or
`divmod`. It is unset where the operands were reported, and on a `%` that formats
([strings.md §8](../02-runtime-library/strings.md)):

| Rule | Operands | Specified in |
|---|---|---|
| `FixedTuple` | `+` of two fixed tuples, `*` of one and a constant | [tuple.md](../02-runtime-library/tuple.md) |
| `Dunder` | a class that declares the operator; `resolved_dunder` names the method | [operators-dunders.md](../03-semantics/operators-dunders.md) |
| `BoundDunder`, `BoundReflected` | a type parameter whose bound declares it, on the left or on the right | [generics.md §3](../01-type-system/generics.md) |
| `BoundOperator` | a type parameter bound to a Protocol that declares it: the instantiation may be a number | [generics.md §3](../01-type-system/generics.md) |
| `Generic` | another type parameter: each instantiation computes as its own type does | [generics.md §3](../01-type-system/generics.md) |
| `Bool` | `&`, `\|`, `^` of two bools | [operators-dunders.md](../03-semantics/operators-dunders.md) |
| `Int`, `IntQuotient`, `Float` | Python numbers; `IntQuotient` is `/` of two ints | [operators-dunders.md §5](../03-semantics/operators-dunders.md) |
| `NativeInt`, `NativeFloat` | the result is a `cython` number | [primitives.md §2.6](../01-type-system/primitives.md) |
| `Cpp` | anything else: C++'s operator is Python's | |

The rule comes from the result's type as much as from the operands': `a / b` of
two `cython.int`s kept as a `float` is a `Float`, and raises on a zero divisor.

## 2. Comparisons

Each pair of a comparison has an entry in `compare_pairs`, whose `rule` says how
it is answered ([operators-dunders.md §8](../03-semantics/operators-dunders.md)).
A class's dunder, a common class, two containers by value and an `object` are
decided while the pair is checked; `settle_compare_pair` decides the rest when
the whole comparison is typed, because an operand two pairs share may take its
last type from the second. `x is None` also records what is known of the answer
(`none`), and `in` how the container looks (`membership`).

## 3. What codegen still chooses

Only between spellings with the same answer:

- `a + b` in place of `natpy_iadd(a, b)` where what the operands can hold bounds
  the result (§4);
- a comparison as doubles where the int converts exactly, a string literal as a
  view, a membership test against literals as `natpy_is_one_of`;
- under `-fnative-numbers` ([primitives.md §5](../01-type-system/primitives.md)),
  `Float` as `NativeFloat` and an `Int` `//`, `%` or `**` as `NativeInt`. The flag
  changes no interface, so the noexcept inference judges the recorded rule.

## 4. What an int can hold

`natpy_iadd`, `natpy_isub`, `natpy_imul` and `natpy_ineg` wrap modulo 2**64,
because signed overflow is undefined in C++. S6b writes C++'s own operator
instead when every result is known to fit in 64 bits, from two things:

- **The expression's shape** (`src/codegen/int_range.{h,cpp}`): a literal, a
  `bool`, `len` (at most half the address space), `ord`, a byte of a `bytes`,
  `min`/`max`, and what `+ - * // % & << >> **` and a ternary make of them.
- **What its names hold where they are read** (`TypedAnnotations::int_values`),
  which S5.10 (`src/analysis/local_ints.{h,cpp}`) finds for each function.

S5.10 walks the structured body with an interval per `int` or `bool` local:

- an assignment (a tuple's items one by one, a walrus, an augmented one) gives
  the local the interval of its value; where paths meet, the intervals join;
- a loop's body is walked until what an iteration starts from stops growing. A
  bound that still moves on the third walk goes to 0 or to the longest a container
  can be, and then to none, so `total += x` keeps `natpy_iadd`. One more walk from
  there finds the bound that the loop's own test sets;
- a comparison of two ints narrows both on each outcome, through `and`, `or`,
  `not`, chains, `if`, `while`, `assert` and a comprehension's conditions: under
  `while i < n`, `i` is less than some int, and `i += 1` is plain;
- the variable of a `range` loop lies between its bounds, and the one that counts
  the items of an `enumerate` of a container within its length;
- a handler and a `finally` start from everything assigned since their `try`;
- a closure and a generator expression run at a moment the walk does not know:
  a captured local has every value it ever gets;
- a module-level `Final` with a constant value is that value, in other modules
  too (`ResolvedInterface::final_ints`).

Everything else is any int: a parameter until a comparison says more, a field, an
element, a call, a module variable, a value narrowed from `T | None` or `object`,
a native integer, a local that `__emit_cpp__` names or whose `cython.address` is
taken, and one that a walrus in a comprehension assigns.

An index guard of a frozen region ([refcount-elision.md](refcount-elision.md)) is
evaluated when the region starts, ahead of the tests around the index, so its text
never relies on what S5.10 found.

**Behind such a guard** the index itself is plain, whatever its names hold:
`natpy_index_box_ok` has computed it at every corner of its loops' box and found no
overflow. Each operation in it is affine in the loop variables, since a product
varies on one side at most (`i * i` has no guard), so its extremes are at those
corners and every value between them fits too. S5.5 marks the operations
(`TypedAnnotations::hoist_key`) and S6b writes them plain in the copy of the region
where the guard holds; the other copy keeps the wrapping ones:

```cpp
if (NATPY_BUILTIN_EXPECT(rt::natpy_index_box_ok<2>(...), 1)) {
    ... __lb_x[((r - 1) * w + c)] ...
} else {
    ... __lb_x[rt::natpy_normalize_and_check_index(rt::natpy_iadd(rt::natpy_imul(r - 1, w), c), ...)] ...
}
```

Only the index's own operations are marked. They run inside every loop of the box, so
a guard that holds because one of those loops is empty says nothing of anything that
runs. The same expression elsewhere in the body, or the right-hand side of a local
that the index reads (`at = r * w` before the loop that reads `d[at + c]`), may run
when that loop does not, and keeps what S5.10 knows of it.

```python
def first_over(xs: list[int], limit: int) -> int:
    i = 0
    total = 0
    while i < len(xs) and total <= limit:
        total += xs[i]
        i += 1
    return i * 2
```

```cpp
int64_t first_over(list<int64_t>* xs, int64_t limit) {
    int64_t i = 0;
    int64_t total = 0;
    while (i < rt::natpy_len(xs) && total <= limit) {
        total = rt::natpy_iadd(total, xs->getitem(i));
        i = i + 1;
    }
    return i * 2;
}
```

## See also

- [conversion-ir.md](conversion-ir.md): how each operand reaches the type the
  rule compares or computes in.
- [noexcept-inference.md](noexcept-inference.md): which rules may raise.
