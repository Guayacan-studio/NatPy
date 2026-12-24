# Ownership in the typed IR

> Which reads give a value up, which only look at the object behind it, and which values wait in a temporary: facts on
> the typed nodes, decided before any C++ is written. Code generation (S6) spells them. It never searches, compares
> or edits C++ it already wrote to decide a move, a borrow or a temporary.

Source: `src/ir/typed_ir.h` (the facts), `src/analysis/refcount_elision.cpp` (S5.5), `src/analysis/store_effects.cpp`
(S5.8), `src/analysis/operand_use.{h,cpp}` (S5.9), `src/analysis/ownership_verify.{h,cpp}` (the check),
`src/codegen/evaluation_order.{h,cpp}` (which operands wait in a temporary), `src/codegen/emit_source.cpp` (the
spelling).

## 1. The model

A value on its way from its expression to its consumer has three independent properties. The conversion chain
([conversion-ir.md](conversion-ir.md)) says what *type* it takes; this document is about who *owns* it:

- **the read** — what reading the storage does to it: copy it, move it out, keep an extra owner for a while;
- **the use** — what the consumer needs: the object only, the whole value once, or anything;
- **the temporary** — whether the value waits in a local because something else must run before its consumer.

Each is an annotation on the value's own node. The order of the C++ around a value is always: the read, its ownership
(`std::move`, `natpy_copy`), the conversions, the temporary, the consumer.

## 2. The facts

| Annotation | Values | Decided by | C++ |
|---|---|---|---|
| `consume` | `Copy`; `Move`: the last use of an owned local; `Return`: a `Move` that is the whole operand of a `return` | S5.5; S5.9 for `Return` | `x`; `std::move(x)`, or `std::move(x).unwrap()` where the read unwraps; `return x;`, which C++ moves by itself or builds in place |
| `storage` | `Owned`, `Borrow` (a cursor) | S5.5, S5.8 for a field | a handle; a `T*` |
| `deref_borrow_read` | a nullable storage that stays put while its object is used | S5.5 (locals), S5.8 (fields) | `x.natpy_deref()` where the consumer dereferences, `x.unwrap()` elsewhere |
| `pin_read`, `pin_callee` | something in the expression may replace what is read | S5.8 | `natpy_copy(x)` |
| `use` | `Value`, `Object`, `Whole` (§3) | S5.9 | decides the form of a temporary (§4) |
| `closure_within_frame`, `closure_reads_self` | a closure ends with its frame; its body reads the receiver | S5.5, S5.9 | captures the raw `this`, or an owning handle when it reads `self` and may outlive the frame |

`ParamOwnership` ([refcount-elision.md](refcount-elision.md) Phase 4) is the same kind of fact for a parameter, on the
interface, because callers need it.

## 3. Uses

`use` says what the parent expression does with the value of an operand:

- `Object` — it only reaches the object: a method's receiver, a subscript's base, an argument of a borrowed parameter.
  A raw pointer is enough.
- `Whole` — it reads the value exactly once, as one piece, into something that takes it or only looks at it: an argument
  of an owning parameter, an element of a display. A temporary holding the value may be moved from there.
- `Value` — nothing is known; the consumer may read it several times. This is the default, and always correct.

S5.9 derives it from the parent's kind and from the callee the checker recorded. It is a whitelist: a lowering that reads
an operand twice must leave it `Value`. The fact is about the lowering and not about the program, so
S5.9 ignores `-fno-refcount-opt`.

A consumer that asks for the handle of an operand that is held as a pointer gets an owning handle made from it
(`natpy_borrow_to_owned`), so an imprecise `Object` costs a retain and never an error.

## 4. Temporaries

Python's evaluation order ([control-flow.md §5](../03-semantics/control-flow.md)) sometimes needs an operand evaluated
ahead of its expression. `EvaluationOrder::operands` decides it, from the typed IR alone, and gives every such operand
the form of its local before the expression is rendered:

| Form | When | Declaration → use |
|---|---|---|
| `Borrowed` | `use` is `Object`, and the operand reads a handle out of a field chain or a module variable that S5.8 did not pin | `auto __v0 = (this->hero).get();` → `__v0->advance(...)` |
| `Given` | `use` is `Whole` and the type is a handle; always for a generator, whose handle only moves | `auto __v0 = a();` → `f(std::move(__v0), b())` |
| `Held` | otherwise | `auto __v0 = a();` → `__v0 + b()` |

A `Given` local is empty after the expression, so it needs no block or lambda of its own to end its life.

**Why not a node.** A materialized temporary could be a `Let` node around the parent, with the operand replaced by a
reference to the local. The operand stays where it is instead, for three reasons:

- the checker, the analyses and S6 address operands by position, the reason a conversion is not a node either;
- the temporary has no identity beyond its operand: one definition, one consumer, no name in the program;
- a frozen region is written twice, with checked and with unchecked indexes
  ([refcount-elision.md](refcount-elision.md) Phase 3d). An unchecked read cannot raise, so the two copies of one
  expression need different temporaries. The order is therefore a function of the node and of the copy being written, asked
  as S6 writes it, like the ranges of conversion-ir.md §6. One node could not carry both answers.

**One spelling.** The text of a `Given` operand moves, so it may be written once; a hoisted operand that is not written
at all would lose its effects. The writer counts what it hands out. A mismatch is a natpy bug: with `NATPY_VERIFY_IR` it
stops the build, and without it the expression is written again with that operand `Held`, or with none hoisted.

## 5. Places

A **place** is an expression that names storage that outlives the statement: a local, a module variable, `self`, or a
chain of plain fields or constant tuple slots of one, read with no conversion but the unwrap of an optional. Lowerings
that need a value twice read a place where it is and put anything else in a local, because a reference into a temporary
(`make().n`) would dangle. `SourceEmitter::is_place` answers it from the node; a value that has no node (a slot of a
tuple being converted) carries the answer with it, and so does the source of an unpacking (`BoundFrom`: a variable, a
loop's item, a slot of one, or any other value).

The value of a container or a fold built by statements is in a local of its own (`Prelude::result`), which nothing
else reads. The code that renders it says so, and its one consumer moves it out.

## 6. The phases

1. S5 records the callees, the binding of arguments to parameters and the conversions.
2. S5.5 sets `consume`, `storage`, `deref_borrow_read` on locals, `closure_within_frame` and `ParamOwnership`.
3. S5.8 sets `pin_read`, `pin_callee`, `assign_value_first`, and the borrows that depend on what a call may store.
4. S5.9 sets `use`, `closure_reads_self` and `Return`, and takes back a move into a borrowed parameter, which takes
   nothing over. It is last because it reads `ParamOwnership` and the moves.
5. S6b asks `EvaluationOrder` for the temporaries and writes.

## 7. The check

With `NATPY_VERIFY_IR` set, S5.9 is followed by `verify_ownership`. It reports as an `internal error`:

- a `Move` or `Return` on anything but the read of a name, on a pinned read, or on a value type;
- a `Return` that is not the direct operand of a `return`, or that a conversion or a narrowing follows;
- a move out of a name that is a cursor, or out of one its statement reads a second time;
- a `use` other than `Value` on a node whose parent cannot have it, or on a value that is not a handle (`Object`);
- a `deref_borrow_read` that is also pinned.

The writer checks two more things: §4's one spelling, and that a closure which captures no receiver reads none.

## 8. The owner of an address

`addr = data.buffer_info()[0]` followed by `__emit_cpp__('...addr...')` never names `data` again, and nothing in the IR
links the two. It is safe because a local lives to the end of its C++ block and `buffer_info()` is no ownership sink:
its receiver is an `Object` use, so the read of `data` is not a move. Glue that is given the buffer itself as an argument
(`data=data`, [cpp-glue.md](cpp-glue.md)) has no such gap: the argument is a child of the glue's node, and its owner is
held until the C++ has run.

**Constraint.** If a pass ever destroys a local right after its last read, instead of letting it live to the end
of its block, the owner of an address must stay alive as long as the address: a local on which `buffer_info()`,
`cython.address` or any `__emit_cpp__` glue was used keeps its scope-long life. The same holds for what the lowering
itself keeps raw pointers into: the source of a cursor, a hoisted storage, a borrowed parameter's argument.

## 9. What S6 still reads from text

These are spelling, not ownership: they never decide who owns a value or whether there is a local.

- Parentheses, literal suffixes and redundant casts (`strip_one_paren_if_full`, `plain_int_literal`, `spells_type`,
  `drop_redundant_parens`, `without_optional`, `maybe_upcast_arg`'s test for a value already upcast).
- `this`: a bare receiver is rendered as the raw pointer, and a consumer that needs a handle or a value asks whether it
  got one. In a closure that owns its receiver, `retarget_this` writes the captured handle in its place;
  `closure_reads_self` decided the capture.
- The test for `(` that tells a None-valued call, which must still run, from a literal None (`after_running`), and for a
  leading `(void)` in the test of an `assert`.
- The C++ spelling of a *type* (`cpp_storage_type`), asked whether it is a handle or a `std::optional`: a loop binds an item
  of such a type by reference. That is a property of the type, not of code already written.
- Module names, `#line` directives and unused aliases of a whole file (`cpp_text.h`).

## See also

- [conversion-ir.md](conversion-ir.md): the types a value takes on the same way.
- [refcount-elision.md](refcount-elision.md): why each move and borrow is sound.
- [store-effects.md](store-effects.md): what may replace a field while it is read.
