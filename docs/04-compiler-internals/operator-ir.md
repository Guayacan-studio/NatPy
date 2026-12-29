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

- `a + b` in place of `natpy_iadd(a, b)` where the operands' ranges bound the
  result ([conversion-ir.md §6](conversion-ir.md));
- a comparison as doubles where the int converts exactly, a string literal as a
  view, a membership test against literals as `natpy_is_one_of`;
- under `-fnative-numbers` ([primitives.md §5](../01-type-system/primitives.md)),
  `Float` as `NativeFloat` and an `Int` `//`, `%` or `**` as `NativeInt`. The flag
  changes no interface, so the noexcept inference judges the recorded rule.

## See also

- [conversion-ir.md](conversion-ir.md): how each operand reaches the type the
  rule compares or computes in.
- [noexcept-inference.md](noexcept-inference.md): which rules may raise.
