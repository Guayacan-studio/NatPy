# Conversions in the typed IR

> How a value of one type reaches a slot of another. The checker (S5) decides
> it, once, and records it as a chain of explicit steps on the value's typed
> node; code generation (S6) spells the steps and decides nothing.

Source: `src/ir/conversion.{h,cpp}` (the chain), `src/sema/checker.cpp`
(`maybe_mark_box`, which decides it), `src/sema/settle_conversions.{h,cpp}`
(displays and branches, once every body is checked), `src/analysis/conversion_verify.{h,cpp}` (the check),
`src/codegen/emit_source.cpp` (`apply_steps`, which spells it).

## 1. Values and slots

A **slot** is a place with a declared type that a value flows into: an
annotated or already typed variable, a field, a parameter, a `return`, a
`yield`, an element of a container display. The rules of a flow do not depend
on which of them it is: `x = f()` and `g(f())` convert `f()`'s result the same
way, or reject it with the same diagnostic.

Two facts describe a flow, both on the value's `TypedAnnotations`:

- `slot` — the slot's type.
- `conversions` — the steps from the node's own `type` to the slot's.

The node's `type` stays the type of the expression itself, before any step.
A step is attached to its value and is not a node wrapped around it: the
checker, the analyses and codegen address operands by position and by node
kind, and the refcount pass's `std::move` applies to the value inside every
step.

A value that is read or unpacked at another type than the one it is stored at
has the steps between the two as well:

- `narrowing` — from `narrowed_from`, the declared type of the key that control
  flow narrowed, to the node's `type`. These steps come before `conversions`.
- On an unpacking's target (`a, b = f()`), `conversions` goes from
  `unpacked_from`, the type of the element it receives, to the node's `type`.

A value that flows into more than one place has a `Flow` (a chain and its
slot) for each:

- `join` — a branch of a conditional value (`a if c else b`, `a or b`) into the
  type of the whole, after the branch's own steps.
- `compare_pairs` — one entry for each pair of a comparison, with the flow of
  its left and of its right operand. In `1 < 2 in xs`, with `xs` a
  `list[object]`, the 2 is a number for the first pair and a box for the second.
  The entry's `rule` says how the pair is then compared: C++'s own operator, two
  references at the class they share, two containers by value, Python's
  dynamic `==`, `==` against None as `is`, or a comparison dunder with its parameter's type and passing
  ([operators-dunders.md §8](../03-semantics/operators-dunders.md)).

An empty chain means that C++ takes the value as it is: the types are the same,
or C++ converts implicitly between them (§4 lists the cases).

## 2. The steps

A chain holds at most one step of each kind, always in this order:

| Step | From → to | Specified in |
|---|---|---|
| `Unbox` | `object` → the target of a `cast` | [value-vs-reference.md §6](../01-type-system/value-vs-reference.md) |
| `Unwrap` | a `T \| None` → `T`, where the value is known not to be None: an `or`'s operand that tested true, a narrowed read | [nullability.md](../01-type-system/nullability.md) |
| `Iterator` | the coroutine a generator call gives → the object that iterates it, as the slot's `Iterator[T]` or `Iterable[T]` | [control-flow.md §3](../03-semantics/control-flow.md) |
| `FromObject` | an `object` → the value type, fixed tuple or type parameter a test proved it holds | [value-vs-reference.md §6](../01-type-system/value-vs-reference.md) |
| `Downcast` | a handle → a class a test proved, checked again at the read | [nullability.md §4](../01-type-system/nullability.md) |
| `Tuple` | a fixed tuple → `tuple[T, ...]` or a fixed tuple of other slots; a `range` → its sequence view | [tuple.md §6](../02-runtime-library/tuple.md) |
| `Variance` | one instantiation of a generic class or `Callable` → another that its variance licenses; `from` is the instantiation of the target's class the value derives from | [generic-variance.md §6](../03-semantics/generic-variance.md) |
| `Number` | a number → a wider one, where C++ would not convert it by itself: a display's element, a branch | [value-vs-reference.md](../01-type-system/value-vs-reference.md) |
| `Box` | any value → `object`, None staying None; of a type parameter's value, whatever the instantiation needs | [value-vs-reference.md §6](../01-type-system/value-vs-reference.md) |
| `Upcast` | a non-null `Sub` → `Base`, where C++ does not get there by itself (§3) | [classes-inheritance.md](../01-type-system/classes-inheritance.md) |
| `ExactCast` | an argument → exactly the selected overload's parameter type | [functions-and-calls.md §11](../03-semantics/functions-and-calls.md) |
| `NoneResult` | a `-> None` callable → one whose result is `_NoneType` or a nullable type | [generics.md §7a](../01-type-system/generics.md) |
| `NoneToSlot` | a None, the literal or any other None-typed value once it ran → the None of a nullable slot | [nullability.md §1](../01-type-system/nullability.md) |

## 3. Who decides

`maybe_mark_box(value, slot)` is the one function a flow into a slot goes through. It
rejects the flow or records the slot and the steps.

A **display** (`[1, "a"]`, `{"k": v}`) or a comprehension has no type of its own until its slot is
known, and that slot can change while an enclosing call is resolved. A comprehension is judged as a display of its one
element (its key and its value): both are new containers, so `f([x for x in xs])` builds the `list[int | None]` that `f`
takes. A lambda inside either takes its parameters' types from the slot it ends up in (`expect_lambdas`). So:

1. When the display's elements all fit the element types its slot asks for, the
   display is built with those types, and they are its `type`
   (`build_display_as`). `xs: list[str | None] = ["a"]` is a
   `list[str | None]`, never a `list[str]` that something converts later.
2. When every body of the module is checked, `settle_conversions` gives each
   element its final slot and the `Box` or `Number` step it needs, and each
   branch of a conditional value its `join`. A tuple display's elements get their
   slots here too; their steps were decided when it was placed
   (`place_tuple_display`).

`conversion_steps(from, to)` is the one function that turns two types into
steps for those flows, and codegen uses it for the slots of a tuple it takes
apart.

**None** is decided in one place too. The checker gives a None-typed value its slot like any other value, and the end of
S5 (`settle_into_slots`) sets `NoneToSlot` on each one whose slot is nullable, wherever it stands: an assignment, one target
of several, a branch, an unpacking's target, a comparison's operand. C++ has no one spelling of it: `natpy_none`
converts to a `std::optional` of a tuple with one nullable item in two ways, since the tuple can be built from a None
as well. So the step names the slot's type and `none_in_slot` (`src/codegen/type_mapping.cpp`), the one function that
writes a None into a slot, a default argument's too, spells it from that type's storage.

**Upcasts** are decided there as well, from the value's type and its slot's (`upcast_target`). C++ takes a `Ref<Sub>` as a
`Ref<Base>` by itself, so the step stands only where it does not:

- the slot is `Base | None`: C++ does not chain `Ref<Sub>` → `Ref<Base>` → `NullableRef<Base>`;
- the value is one branch of a `?:`, whose two must be one C++ type;
- the argument's C++ type decides what is called (`TypedAnnotations::slot_use`): a template deduces its type arguments
  from it unless the call spells them, and an overload, a keyword-only bundle and a default the callee builds take their
  exact type.

Code that reads an argument in place, such as a loop over what `list(xs)` was given, reads it at its own class and leaves
the step out, so the calls it makes stay direct ones.

**A generator** starts its chain with `Iterator` there too, whatever the slot: an assignment, an argument, a display's
element, a function's result. A generator nothing names a slot for stays a coroutine and is driven as one.

`flow_into(value, slot)` is `maybe_mark_box` and then the types of the containers the value builds there.

The operand of a binary dunder (`a + b`, `a += b`, `divmod(a, b)`) is the
argument of a call whose overload is already chosen: `dunder_argument_flow`
gives it the parameter as its slot, and a display is built with that slot's
types (`floats + [3]`). An operand compared by a dunder or probed by `in` goes
through `maybe_mark_box`, into its pair's `Flow` (`operand_flow`).

## 4. The check

With `NATPY_VERIFY_IR` set, S5.4 is followed by a pass over every typed node
that has a slot. It starts from the node's type, applies the steps, and
requires the result to be a type C++ holds in the slot unaided:

- the same type, or its nullable form;
- a number into a wider one (`bool` → `int` → `float`), an `IntEnum` member
  into a number, a `StrEnum` member into `str`;
- a class into a base it derives from at that very instantiation;
- a fixed tuple into another, slot by slot.

A branch is judged against the type of the whole, and an operand of a comparison
against the slot of its pair. A narrowed read and an unpacking's target are
judged against their own type. A branch's `Unwrap` is accepted only on an `or`'s operand
before the last.

A None, or a non-null handle of another class, that reaches a nullable slot without a step fails the check, a type
parameter's slot included. So does a generator that reaches any slot without `Iterator` or `Box`.

A builtin container whose type leaves out its type arguments fails the check wherever it stands, but in the body of a
lambda with no type of its own, which each call completes.

Anything else is an `internal error` diagnostic that names the value's type, the
slot and the steps: the checker let through a flow that codegen would have to
guess about, or that the C++ compiler would reject. Types that only an
instantiation or C++ settles (type parameters, `cython.*` types)
are not judged.

The same pass requires every node but a `Block` and a dict display's `**src` slots to point at its syntax, which the
analyses and codegen read without a test.

The check is off by default, because it judges natpy and not the program. The
test harness and the stdlib build turn it on, so a new flow that bypasses §3
fails the battery even where the emitted C++ happens to compile.

Who owns the value on the same way is checked apart ([ownership-ir.md §7](ownership-ir.md)).

## 5. What is still decided elsewhere

- The callee of a call through a narrowed `Callable | None`
  (`callee_narrowed_from`): it is no typed node of its own, and its one possible
  conversion is the unwrap.
- A numeric literal at a `cython.*` slot (`literal_native_type`): no conversion,
  since the literal itself is written in that type.

## 6. Simplification

No pass rewrites the IR. What to simplify is decided apart from the text it becomes, by two modules that read the typed
IR and the facts the analyses left on it and that S6b asks as it writes: `src/codegen/evaluation_order.{h,cpp}` (which
operands must run ahead of an expression, and where statements may stand ahead of it, control-flow.md §5) and
`src/codegen/int_range.{h,cpp}` (what values an `int` expression can take). S6b then picks the plainest C++ that means the
same:

| Python | C++ | when |
|---|---|---|
| operands Python evaluates in order | the operands in place, no lambda | no order they run in can be told apart ([control-flow.md §5](../03-semantics/control-flow.md)) |
| `a + b`, `a - b`, `a * b`, `-a` on `int` | `a + b`, ...; `natpy_iadd(a, b)`, ... | the operands' shapes bound the result to 64 bits (a range loop's variable, a `len`, a `%` by a constant); otherwise. Constants are folded |
| `0 <= i < n` | `((0 <= i) && (i < n))` | the operands in the middle are names or literals |
| `x in ("a", "b")` | `natpy_is_one_of(x, ...)` | every element is a literal of `x`'s type |
| `a or b`, `a and b`, `a < b < c` | a conditional expression, `&&` | always; an operand read twice that is not a name is held in a local first |
| `for i in range(...)` | a `for` over `i` itself | the body never rebinds `i` |
| a comprehension, `sum`/`any`/`all`/`min`/`max`/`join` over one, `list(it)`, `set(it)`, `[*xs, y]` | plain loops ahead of the statement | the expression is a leading operand (control-flow.md §5); a lambda otherwise |
| `for i, x in enumerate(xs)`, `for a, b in zip(xs, ys)` | an index loop over the lists | every source is a list |
| an f-string | one concatenation of string views | always; a constant spec is not built at run time |

What is left out would change what a program shows: Python's evaluation order,
and the moment each object dies, both of which a removed temporary can change.

## Open design questions

- Whether a step should become a node of its own once the analyses stop
  addressing operands by position.
- Whether the check should run in every build. Its cost has not been measured
  on a large project.
