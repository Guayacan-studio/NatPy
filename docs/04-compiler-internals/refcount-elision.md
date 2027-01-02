# Refcount Elision — Ownership / Borrow Analysis (S5.5)

> How NatPy recovers the cost of automatic memory management statically: an
> analysis + lowering pass that replaces `Ref<T>` copies with `std::move` at
> a value's last use, passes non-owning `T&`/`T*` parameters where the callee
> only reads its argument, and drops the handle entirely for a local that
> only borrows a longer-lived value. Inside a loop that cannot change any list, a list's storage and length
> are read once and a local bound as `x = L[k]` holds the element's raw pointer; byte sequences, arrays (dispatched on
> their typecode once) and sequences read through fields are hoisted the same way, and an affine index is proven with
> one guard at the loop's entry. A frame-bound `NullableRef` local read only through `->` is
> dereferenced in place instead of through a retaining `unwrap()`, and so is a field nothing can store meanwhile; a local
> bound to such a field borrows what it holds. The same lowering serves both
> memory-model backends ([memory-model.md](../01-type-system/memory-model.md));
> the emitted `.h`/`.cpp` stay byte-identical across them.

Enabled by default. `-fno-refcount-opt` disables it and emits literal handle
traffic (a `retain` per copy, a `release` per drop, a by-value +1/−1 per
reference parameter) — useful when diffing generated code or stepping in a
debugger. The flag is one of the build options an incremental build's state is
keyed by, next to the content of the natpy executable, so a change to the flag
or to the pass rebuilds everything ([pipeline.md §7](pipeline.md)).

## Where it runs

A new stage **S5.5**, in the driver between S5 (body check + lowering,
[pipeline.md](pipeline.md)) and S6 (emit). Inputs: every module's Typed
Module IR (`src/ir/typed_ir.h`) and the whole build's `ResolvedInterface`s.
Outputs: `TypedAnnotations` fields on expression/declaration nodes that S6b
consumes, and — Phase 4 — `ParamOwnership` on `ResolvedParam` (which is
folded into `FP_iface`, serialized into `.natpylib` bundles, and so is a
genuine interprocedural artifact).

The pass never throws: any function it cannot analyze is left exactly as S5
produced it — the same "never crash, degrade to no-op" bar S5 itself holds
to.

## Soundness bar

**When an object dies is not part of the bar.** An object may be destroyed at any moment after its last use, whatever
its destructor does ([memory-model.md §4](../01-type-system/memory-model.md), "Object lifetime"). A transform may
therefore make a release earlier or later, or drop it, without asking whether the type has a `__del__`, is a lock or a
file, or has hand-written C++. What it must keep:

- **No use after free.** Nothing the program can still reach is destroyed, and no raw pointer the lowering keeps (a
  cursor, a borrowed parameter, a hoisted storage) outlives what it points into.
- **A release may run user code.** Under `--no-gc` it runs `__del__` on the spot, and that code may store to a field,
  rebind a module variable or clear a list. A transform that relies on nothing changing such state over a region must
  know that no release inside the region can change it (`release_safe`, Phase 3c; [store-effects.md](store-effects.md)).
  That is a question about memory, not about timing, and it stays.
- **`with` holds its resource.** The context manager stays owned until `__exit__` has returned.

`--no-gc` is the strict case, since it destroys synchronously; what is sound there is sound under `gc`, which is what
lets one emission path serve both.

There is no GIL ([concurrency.md](../03-semantics/concurrency.md)): the
atomic counter is what makes an object safe to share across threads. A
transform that relies on "some other handle keeps this alive" is sound only
when that handle is on the current thread and provably live across the whole
region. Escape into another thread happens by value-capture into
`threading.Thread(target=...)`; the escape analysis (below) treats a closure
capture of a tracked value as an escape *unless* the closure provably stays
within the frame, such as the `key=` lambda of `sorted` / `min` / `max` /
`list.sort`, which consume their callable inline and never retain it.

## The analysis (Phase 1)

### CFG

A per-function control-flow graph over `TypedFunctionBody::body`, one builder
per function. Basic-block "instructions" are `const TypedNode*` in evaluation
order down to sub-expression granularity (a statement `f(x, g(x))` has two
reads of `x`; a move attaches to the *last*). Edges follow the structured
`TypedNodeKind`s — `If`/`While`/`For`/`Try`/`Break`/`Continue`/`Return`/
`Raise`. `Yield`/`YieldFrom` are throw points (a suspended generator can be
resumed with `GeneratorExit`, which unwinds like an exception).

`finally` is modeled as it is emitted: handlers and `else:` also route to
their own `finally`; `return`/`break`/`continue` chain through every `finally`
between the jump and its target (each `finally` records its resume targets);
and a `finally`'s exit reaches the join only if a fall-through path entered it,
plus the recorded resume targets and the enclosing handlers' exception edges.
Inside a `try`, a block is split (a `.cont` block) before a definition that
follows a node with a wired exception edge, so `a = f(x)` is not yet assigned
on `f`'s throw edge.

**Exception edges are load-bearing, not a precision nicety.** Every
statement that may raise inside a `try` body gets an edge to each
syntactically-enclosing handler entry, and every such statement anywhere gets
an edge to the abnormal function-exit. Without them, backward liveness cannot
see that a value read only on an exceptional path is still live, and the pass
would move or borrow it away — leaving the handler to run on a moved-from,
nulled handle. The verdict is S5.7's on the whole statement
([noexcept-inference.md](noexcept-inference.md) §6,
`TypedAnnotations::may_throw`), so it covers what no expression node shows --
the truth test of an `if`, an unpacking's length check, an augmented
assignment's dunder, a conversion to the slot's type -- and a call to a
function proven unable to raise gets no edge. Without a verdict
(`-fno-noexcept-inference`) every statement may raise, which only costs missed
optimizations. An unpacking or a `for` binds its names one by one: each is a
definition, and a store through a base among them (`a, xs[i] = ...`,
`for p.n in ...`) reads the base and may raise with the earlier names bound.

### Pruned SSA

SSA construction (Braun et al., *Simple and Efficient SSA Construction* — no
separate dominator pass; blocks seal in a single structured walk, loop
headers get incomplete φs filled on seal) restricted to `Ref<T>` /
`NullableRef<T>` values. Primitives, value types and control predicates are
never versioned, so φ population stays small. Output: every reference-typed
read node maps to an SSA value with a single def and an ordered use list. A narrowed read (nullability.md §4) is a read
of the same value, converted where it is read.

### Liveness / last use

Backward dataflow over the CFG keyed on SSA values, including exception and
abnormal-exit successors. A **true last use** of `v` is a read `u` with `v`
dead on every successor edge of `u`. Single-def SSA makes this unambiguous.

### Escape helper

`escapes(value)` — the SSA value, or anything derived from it by aliasing /
upcast / trivial rewrap, flows to a field/global/container store, a
container-literal element or `natpy_box()` argument that is itself stored/returned,
a `return`, an escaping closure capture, a `natpy_self_ref`-style adoption,
or (Phase 4) an `Owned` parameter slot of another call. Shared by the move,
cursor, and borrowed-parameter phases.

A closure literal's captures are *not* an escape when the closure value
itself provably cannot outlive the current frame: it is (1) immediately
invoked (`(lambda: ...)()`, never bound to a name), (2) bound to a local
whose every other use is the callee position of a `Call` (never returned,
stored, passed as an argument, or captured by an escaping closure), or (3)
the `key=` argument of the builtin `sorted` / `min` / `max` or of `sort` on a
`list` (a user method named `sort` may keep its key). A call of a nested
`async def` gives a coroutine that holds the closure, so (2) needs every such call
to be awaited on the spot. `map` and `filter` are
lazy: the iterator they return keeps the callable, so their closures escape. The
CFG builder then walks the closure's body in the enclosing block instead of
emitting `ClosureCapture` reads — role-aware for a `Lambda` (so
`bias.base` inside `sorted(xs, key=lambda r: r.key + bias.base)` reads
`bias` as an ordinary deref, keeping it borrow-eligible), flat `Plain`
reads for a nested `def` (coarser: still move/cursor-eligible, but not
`AttrBase` / `MethodReceiver`-shaped, so a def-captured parameter does not
earn Phase 4's borrowed `T*` the way a lambda-captured one does). Everything
else — returned, stored in a field/global/container, passed to a call
outside that allowlist (`threading.Thread(target=...)`, `functools.partial`,
callback registration), or captured by an escaping closure — still
escapes.

The same proof decides how a closure or bound method reaches `self`
(control-flow.md §2): `closures_within_frame` (`cfg.h`) marks the ones that stay
within the call that creates them (`TypedAnnotations::closure_within_frame`),
which read the raw `this`; every other one owns the receiver. For `self`, forms
(1) and (3) count at any closure depth, since the enclosing closure keeps the
object alive meanwhile. With `-fno-refcount-opt` nothing is marked and every
closure owns.

## The transforms

### Phase 2 — move insertion

`TypedAnnotations::consume = Consume::Move` on the read node that is a true
last use of an owned reference value feeding an *ownership sink* — the RHS of
an assignment / decl-init (`AssignRHS`), a by-value call argument (`CallArg`),
`return` (`ReturnValue`), or a container element / `append`-style argument
(`ContainerElement`). S6b's `emit_expr` wraps the rendered text in
`std::move(...)`, riding `Ref<T>`'s move constructor and the Phase 0
move-assignment operator.

A read moves only when it is its statement's one read of the name: `f(p.name, p)` and `print(p, [p])` may read `p` through
a reference after C++ has built the later argument. The value stored by `obj.f = x` and the one a `yield` hands out are
sinks too, and `__emit_cpp__` glue counts as a read of every name its text mentions,
or of its arguments when it has any.

**A loop holds what it reads through.** The last use of a name on a way out of a loop -- before a `break`, in a
`return` -- is no move when the loop, without binding the name itself, iterates it or subscripts it
(`collect_loop_held_reads`): a cursor, a hoisted storage or a borrowed element (Phases 3b to 3f) may still be read after
it, when `hold = [t]` has already died with everything in `t`.

**Narrowed and deferred locals** move like any other. Their read is `x.unwrap()`, and the move goes inside it:
`return std::move(best).unwrap()` takes the reference out of the `NullableRef`.

**Arguments evaluated ahead.** An operand that control-flow.md §5 evaluates into a local before its expression is given
up where the expression reads it, once and whole: `make_init<Tree>(std::move(__v0), build(d - 1))`. The local is empty
afterwards, so it needs no block or lambda to end its life. S5.9 finds those operands
([ownership-ir.md §3-4](ownership-ir.md)) whatever the flag, so `-fno-refcount-opt` keeps it.

**What the facts look like.** `consume`, `storage`, `deref_borrow_read` and the uses S5.9 adds, how S6 spells each, and the
check that they agree: [ownership-ir.md](ownership-ir.md).

**The handles do their part** (`natpy_rt/detail/object_refcount.h`): an upcast, `Ref<T>` into `NullableRef<T>`, an
assignment and `unwrap()` each have a form for a temporary or a moved handle that takes its reference over, so
`self.next = Node()` or `return Square()` from a function that returns a `Shape` counts nothing.

The type of the value does not matter: a `CallArg` or a `ContainerElement` may drop the object before the frame exits,
and an object with a `__del__` moves like any other (Soundness bar). So the list of any `tuple(xs)` that is the last
use of `xs` gives the tuple its storage ([tuple.md](../02-runtime-library/tuple.md) §6), and so does `list(xs)`, `sorted(xs)`
included ([collections.md](../02-runtime-library/collections.md) §4). A reference **parameter** in a
`CallArg` position is left for Phase 4 to borrow (a better lowering); once Phase 4 has settled that the parameter stays
owning, its last use there moves (`ParamMove`), unless a cursor reads through it.

### Phase 3 — cursor inference

`TypedAnnotations::storage = Storage::Borrow` on a local declaration whose
single binding is a bare reference **parameter** (`c = p`) that is never
reassigned, never moved-from, never narrowed, does not escape
(Phase 1e — a capture into a synchronous-HOF `key=` lambda is not an
escape), and every read of which is a bare `->`
dereference (roles `MethodReceiver` / `AttrBase` / `SubscriptBase` / `IterSource`) or an operand of `is` / `is not`
(`Identity`), which compares the pointer. S6b
emits `T* c = p.get();` (or `T* c = this;` for `self`) — no handle, no
counter traffic; every `c->...` read is unchanged. Disabled in the
bodies of generators and `async def`s (a borrow into the coroutine frame can dangle after suspension).

When the parameter is *not* reused, Phase 2's `std::move` into the local
wins instead — equally good.

### Phase 3b — frozen list loops, loop cursors and deferred ownership

**Frozen list loop.** A `for x in <list>` over a body that provably cannot
change any list — whatever the element type — reads the storage's start and
the length once: it is a range-based `for (T x : *src)`, with no
index normalization or bounds check (`TypedAnnotations::list_loop_frozen`,
control-flow.md §1a). Under SGCL both reads go through the storage's GC cell,
a relaxed atomic word the C++ compiler never hoists by itself, so without this
every iteration of a one-field sum reloaded the cell five times and the
length twice, and checked the index twice, around its one useful load; with it, a `list` of `@value_type` records or `float`s
sums at the speed of a C array.

**Loop cursor.** A frozen loop's target that is bound nowhere else, read only
through `->` inside the body (never after the loop, never escaping except as
below), reads the element in place: S6b emits `T* x = __e.get();`
— no handle copy and no bounds check per element. "Cannot change the list" is
a conservative allowlist over the body (`LoopBodyScan`): operators, comparisons
and truth tests only on `int`/`float`/`bool`/`str`; field (not property) reads
and stores, and augmented assignments to a plain field or a local of inert type (any other type may have an in-place
dunder: `ys *= 2` grows the list `ys` names); subscripts of builtin sequences (and of a
`dict` with an inert key); `len`/`abs`/`min`/`max`/`int`/`float`/`bool`/`str`/`round`/`range`/
`print`/`isinstance` over inert arguments; the stdlib `math` module's numeric functions (`math.sqrt`, ...) over
inert arguments; `str` methods; nested `for` over a
builtin sequence or `range`; a store only when the value it drops is safe to release (below). Anything else — a
method call on a user class, a dunder, a property, a subscript store, `del`, a rebinding of the source — keeps the
live length and the owning `getitem` read. Cursors are disabled in generator bodies.

Every builtin in that list is recognized by what the checker resolved, never by its spelling: a `len`, `range` or
`list` call counts only when the name still denotes the builtin (`TypedAnnotations::callee_name_rebound` is false:
no local, parameter, nested `def`, module-level `def`/variable/class or import binds it — `from helpers import
grow as len` is `helpers.grow`, [builtins.md §1](../05-stdlib/builtins.md)), and a `math` function only when the
module is the stdlib's own (`ResolvedInterface::from_stdlib`, set when the driver loads the `natpy_stdlib` bundle):
a project's `math.py` shadows the stdlib's under the same name ([module-resolution.md](../05-stdlib/module-resolution.md)),
and its `sqrt` may append to the very list the loop reads.

**Filling another container.** This scan answers for the one list the loop reads, so a body may also append to a list
that is another one, store into a `dict` (an inert key, values whose release runs nothing) or add an inert value to a
`set`. A list is another one when its element type is a different builtin type, or when it is a local that no other name
can reach: bound once, to a display, a comprehension or a `list()`/`dict()` call, and used only as the receiver of a method call (no dunder: `__iadd__` returns the list itself), subscripted, iterated,
compared, returned, or passed to a builtin that only reads it (`FreshBindings::unaliased`). `out.append(f(x))` and
`counts[k] = counts.get(k, 0) + 1` keep their loops frozen; two names of one list do not. Regions (Phase 3c), whose
hoists cover several lists, accept none of this.

A frozen loop's target that is no cursor but is bound nowhere else is a `const auto&` to the element, when it holds a
handle or a tuple of handles and numbers: copying it is left to the uses that keep it. A `@value_type` element is
copied, since the body may store to the copy's fields.

**Releases are judged strictly**, as in Phase 3c: by `release_safe` of the value a store *drops*, never by the
static type's own members. Under `--no-gc` the drop runs the old value's `__del__` on the spot, and
that value's dynamic class may be any subclass of the declared one, declared in a module this compilation never
sees: a `__del__` that empties the iterated list (a module-level list, say) would leave `__lb` and the cursor
pointing into freed storage. So a field store (`h.slot = spare`) needs the field's declared type, and a store to a
local both the local's and the value's types, to be a builtin scalar or container of such values or a class
nothing can subclass (`@final`, `@value_type`) with no `__del__`. The loop's own target is held to the same rule
for its per-iteration rebinding: its previous value may predate the loop (`x = Emptier(); for x in L:`). Exempt
are the bindings that drop nothing inside the loop:

- the target when it is a cursor (a raw `T*`), or when it is bound by the `for` alone and declared in the loop
  body in the emitted C++ (`count_name_bindings`, `local_decl_plan.h`): each iteration's handle holds an element
  the list still holds;
- a cursor copy into a deferred-ownership local (`best = e` below): the local's old value is dropped after the loop;
- a fresh binding in Phase 3c's sense (`y = L[k]`, or a nested loop's target, over a frame-local list).

The deferred-ownership shape thus keeps working with a non-`@final` element class. A loop over objects of a class
that could be subclassed and whose body stores one into a field of that class's type, or rebinds a local declared
before the loop, is no longer frozen; it reads the list live, as CPython does.

**Deferred ownership.** A reference local `X` bound before the loop, never
read inside it, and written there only as `X = x` (the cursor) holds a raw
`T*` shadow for the whole loop and is re-owned once after it, still inside
the loop's block (so the source list is alive):
`if (X__natpy_borrow != nullptr) X = natpy_borrow_to_owned(X__natpy_borrow);`
— one retain instead of one per iteration. The conversion covers the normal
exit and `break` (both leave through the same point); an exception exit
needs none, since `X` dies with the frame. Dropping `X`'s previous value is
delayed to that conversion, whatever `X`'s type; a loop with an `else:` clause is excluded. With several such locals
every shadow is owned before the first is stored: the store releases an old value, whose `__del__` may empty the list
that alone keeps the others.

**Loop-carried liveness.** A read is a true last use unless another read of
the *same dynamic value* can follow it: a later read reached only by passing
back through the value's own defining block reads a new instance (a loop
body redefines its locals before reading them again), so the loop variable
itself moves at its last use (`last = std::move(x)`).

**Iteration source.** A `for` statement's iterable is a `ReadRole::
IterSource` read: dereference-only (`->len()`, `->getitem()`,
`->__iter__()`), so an iterated parameter stays a Phase 4 borrow candidate.
A list source that is a local the loop never rebinds is bound by reference
(`auto&& __list_src = xs;`); anything else is still pinned by an owning copy.

### Phase 3c — frozen regions: hoisted list storage and borrowed elements

**The cost.** An index loop over a list of objects — the n-body pair loop — paid, per element read
`bj = bodies[j]`, an index normalization, a bounds check, an owning copy (an atomic increment) and, at the end
of the iteration, an atomic decrement that may run a destructor: an opaque call that alone stops the C++
compiler from unrolling or vectorizing the loop. Under SGCL the storage pointer and the length also sit behind
a GC cell it cannot hoist (Phase 3b).

**The region.** A *frozen region* is a `for` statement — over `range(...)` (no keywords) or over a builtin
`list` / `tuple` / `str` local — whose body and `else:` clause, nested loops included, pass `LoopBodyScan`
in its **strict** mode (below). Nothing in it can change any list, run user code, or release a value whose
release could. `LoopBodyScan` itself accepts two more shapes than it used to, for every frozen loop: an
augmented assignment to a plain field whose declared type is inert (`b.vx += dx * m` on a `float` field), and a
call of one of the stdlib `math` module's numeric functions over inert arguments (`math.sqrt(d2)`,
recognized by the call's resolved callee, `math::<name>`). A `cython.*` numeric scalar (`cython.double`,
`cython.int`, `cython.libc.stdint.uint32_t`, ...; not a pointer, container, iterator or `void`) is as inert as a
Python `float` (`is_native_numeric_id`): a module that writes `from cython import double as float` -- every `float`
a native `double`, `/` plain IEEE division (primitives.md §1) -- keeps its frozen loops, regions and borrows.

*Strict mode* judges every release by `release_safe`: a store may release its
old value only when that value's type is a builtin scalar, a builtin or native container of such values, a raw
pointer, or a class nothing can subclass (`@final`, `@value_type`) that has, every base included, no `__del__`, no
`__emit_cpp__` members and only such fields. The
type that counts is the *old* value's — a field's declared type, not the stored value's. A subclass declared in
a module that imports this one may add a `__del__` no compilation of this module can see (store-effects.md §2),
and that `__del__` could clear the list mid-region. The one exemption is a *fresh binding*: a name bound by
exactly that one statement in the whole function (`count_name_bindings`), declared afresh there in the emitted
C++ (`local_decl_plan.h` plans no earlier declaration — the analysis runs the very plan S6b uses), to an element
`L[k]` (or, as a `for` target, to the elements of `L`) of a list that the region never rebinds. It has no
previous value, and the handle its block drops at the end holds an element the list still holds.

**Hoisting.** Walking each function top-down, the outermost region that indexes a list `L` (`L[k]`, an `int`
index, not a slice) hoists it when `L` is a reference local or parameter of this frame (tracked by the CFG, not
`global` / `nonlocal`, never narrowed, not nullable), never bound inside the region, and read there only
through `->` (`L[k]`, `len(L)`, an iteration — never copied, moved, passed or stored). The `for` gets
`TypedAnnotations::region_hoisted_lists`; S6b wraps it in a block that reads both once, the same mechanism and
the same `natpy_cbegin()` a frozen list loop uses (so the `.h`/`.cpp` stay byte-identical across backends):

```cpp
{
    const auto __lb_bodies = bodies->natpy_cbegin();
    [[maybe_unused]] const size_t __ln_bodies = bodies->len();
    for (...) { ... }   // the region, unchanged
}
```

Each `L[k]` inside the region gets `list_index_hoisted` and reads `__lb_L[...]`. The read is
**unchecked** (`list_index_in_range`, `__lb_L[k]`) only when `k` is provably in `[0, len(L))`:

- `k` is the target of a `range(stop)` / `range(start, stop)` loop (no step) that is the region itself or nested
  in it, and that loop's body never binds `k` again;
- `start` is absent, a non-negative `int` literal, or a target of an enclosing range loop with the same
  property, plus a non-negative literal (`range(i + 1, n)`), recursively;
- `stop` is `len(L)`, or a local bound exactly once in the function, to `len(L)`, by a statement of the same
  statement list as the region, before it, with every statement in between passing the strict scan with `L`
  as its source (none can change a list or rebind `L`). `n = len(bodies)` followed by the loop is the shape.

Anything else — a `Final` constant bound, `n - 1 - i`, `-i`, a loop variable the body rebinds, a length read
before a `pop`, a start that may be negative — stays checked, against the hoisted length and with `getitem`'s
own normalization and `IndexError`:
`__lb_L[NatPy::rt::natpy_normalize_and_check_index(k, __ln_L, "list index out of range")]`.

**Borrowed elements.** An assignment `x = L[k]` whose read is hoisted (checked or not) marks `x`
`Storage::Borrow` when the element type is a non-nullable borrowable reference, `x` is a tracked local (not a
parameter, never narrowed), bound by that one statement in the whole function, not pre-declared by the local
declaration plan, and every read of it is inside the region and a `->` dereference (the Phase 3 roles: field
reads and stores, method receivers, subscripts, iteration). The Phase 3 emission does the rest:
`Body* bj = __lb_bodies[j].get();` — no handle and no counter traffic. A read of `x` after the loop, an
escape (a store to a field or container, a `return`, an argument), or a second binding keeps `x` owning; the
hoisted read stays.

**Soundness.** The raw `T*` is valid while the list holds the element and the list is alive. Inside the region
no statement can remove or replace an element of any list holding references (no subscript store but a plain data one, below, `del`, method call on a list,
user code, or release that could run any of them), `L` is not rebound and its handle is not moved (its reads
are all dereferences), and a parameter `L` is held by the caller for the whole call (a field or module variable
passed to it is pinned by store-effects.md when the call may store it). `x` is declared in the region's own
block, so no pointer survives the region. The hoisted start and length are those the list has for the whole
region for the same reasons. Exceptions only leave the region. Generators are excluded (a suspension inside the
region would outlive the pointer and the hoisted storage); so is any closure, since the scan rejects lambdas,
nested defs and comprehensions. As with frozen list loops, a list mutated concurrently by another thread is a
data race in the program, not something either lowering defends against.

**Element stores of plain data.** A region may also overwrite elements of a list of *plain data* with
`L[k] = v` (`LoopBodyScan::elem_store`, set only for regions: never for a Phase 3b list loop nor for the statements
`at_most_len` scans). Plain data (`plain_data_id`) is `int`, `float`, `bool`, a `cython.*` numeric scalar, a fixed `tuple` of plain data, or a
`@value_type` that is not an enum and not generic, has no `__emit_cpp__` members, no `__init__`, `__post_init__`
or `__del__` (in it or its bases), and only plain data fields, recursively; `str`, containers, native
C++ types and references are not. The store must be to a builtin, non-nullable `list` of plain data at a
non-nullable `int` index (not a slice). Such a store copies bytes into an existing slot: the old element holds
nothing to release and the list keeps its storage and length, which is all the region needs. With `elem_store` set
the scan also accepts the synthesized constructor of a plain data class (`CalleeRef::SynthesizedDataclassCtor`)
called with every field positionally, so no field default runs, over inert or plain data arguments: `Body(x, y,
vx + dx * m)`. Everything else that could change a list stays rejected: `append`, `insert`, `pop`, `del`,
`clear`, `extend`, a slice store, `L += ...`, and
any user call — passing the list to a function included. A list rebound inside the region is not hoisted
(`hoistable_list`). An alias of the same list that stores elements too changes nothing: no store reallocates, and
the hoisted pointer of either name sees each store, as Python's alias does.

A written list is collected like a read one (`collect_indexed_lists`) and its region gets it in
`TypedAnnotations::region_mutable_lists` as well; S6b reads its storage as a mutable `begin()` instead of
`natpy_cbegin()`. Each store gets `list_index_hoisted` / `list_index_in_range` by the same rule as a read and
writes the hoisted storage — `__lb_L[k] = v;` when the index is proven in range, else
`__lb_L[NatPy::rt::natpy_normalize_and_check_index(k, __ln_L, "list assignment index out of range")] = v;`
(setitem's normalization and message). C++17 sequences the right operand of `=` first, so the value is evaluated
before the index, as in CPython; a value with side effects next to an index with side effects keeps
`emit_subscript_assign`'s temporary. A value type read into a local (`bi = bodies[i]`) is a copy, so a later
store into that slot does not change it — Python's old object stays the old object. This bumped `NATPY_REFCOUNT_OPT_VER` to 4.

**Updates and swaps.** `L[k] op= v` over inert values is such a store too: the element is read and written through the
one hoisted storage, the index evaluated once, each half checked with its own message unless the index is proven.
An assignment of one tuple display to another, neither with a star, is judged target by target
against the item it gets (`LoopBodyScan::pairwise`): `L[i], L[j] = L[j], L[i]` evaluates every item into a tuple and
then stores them from left to right, so a store that raises leaves the earlier ones. `NATPY_REFCOUNT_OPT_VER` is 8.

**Not done here.** A stepped `range`; `tuple` / `_VarTuple` element borrows. A constant bound is Phase 3d; a
`while` region, a symbolic bound (`n - 1 - i`, `i * 12 + k`) and a list read through a field (`self.items[k]`)
are Phase 3f.

### Phase 3d — guarded indexes and unrolled constant loops

Phase 3c proves an index in range only against `len(L)` itself. A loop written against a constant —
`for i in range(N)` with `N: Final = 5`, the shape of an n-body over a fixed set of bodies — kept every check,
and the checks are throw points: they pin the order of the stores around them, so clang neither unrolls the pair
loops nor schedules two pairs together. Rust's version has no check at all, because LLVM sees the length of its
`Vec` after inlining. Measured on n-body (`@value_type` bodies, `from cython import double as float`, `--no-gc`,
M4 Max): 1.42 s with the checks, 1.55 s unchecked but rolled, **0.95 s** unchecked and unrolled, against Rust's
1.00 s.

**Guarded indexes.** In `FrozenRegions::index_in_range`, an index whose range loop starts at a provable `>= 0`
and stops at a compile-time constant C — an int literal, or a name the function neither binds nor takes as a
parameter that is one of its own module's `Final` int constants with a literal initializer
(`ResolvedInterface::literal_final_values`; a `Final` bool is no constant) — is `Guarded` instead of `Unknown`:
it is in range exactly when `C <= len(L)`. The subscript gets `list_index_guarded` and the region that hoists
`L` collects `(L, C)` in `region_len_guards`, keeping the largest C per list. S6b emits, after the hoists,

```cpp
if (NATPY_BUILTIN_EXPECT(INT64_C(5) <= static_cast<int64_t>(__ln_bodies), 1)) {
    <the region loop, guarded indexes unchecked: __lb_bodies[i]>
} else {
    <the region loop as Phase 3c emits it: natpy_normalize_and_check_index(i, __ln_bodies, ...)>
}
```

The test runs once, after the storage and length are read, and the length cannot change inside the region, so
when it holds every guarded index is in `[0, C) ⊆ [0, len(L))`. When it does not, the checked copy runs the same
statements in the same order and raises `IndexError` at the same index, after the same stores, as CPython — the
guard never raises anything itself. `guarded_hoists_` names the hoists whose guard holds in the branch being
emitted. The cost is code size: the region body is emitted twice.

**Unrolled constant loops.** A range loop gets `unroll_full` when it is a region (`is_region`: its body
has no user call and changes no list), has no step, its stop is a constant in `[1, 8]`, and its start is a
literal `>= 0` or the target of an enclosing `unroll_full` loop, alone or plus a literal `>= 0`
(`FrozenRegions::unrollable`). Its trip count is then a small constant once the enclosing loops are unrolled:
`range(N)` and the nested `range(i + 1, N)` of a pair loop both qualify. S6b emits `NATPY_UNROLL_FULL` before
the `for`; `natpy.h` spells it `_Pragma("clang loop unroll(full)")` under clang, `_Pragma("GCC unroll 8")` under
GCC, and nothing under MSVC, which has no equivalent. Without it clang left the nested pair loop rolled (its trip
count varies with `i`) even with the checks gone. `NATPY_REFCOUNT_OPT_VER` is 5.

**Fixed tuples.** A NatPy tuple's length is part of its type (`tuple[Body, Body, Body]`; not `tuple[T, ...]`), so
`const_int` also folds `len(t)` of a fixed tuple, and a local bound exactly once to it (`n = len(bodies)`), to the
arity. That makes `range(len(t))` and the nested `range(i + 1, n)` unrollable. A read `t[k]` whose index loop
starts at a provable `>= 0` and stops at a constant of at most the arity needs no guard at all — the comparison
is made at compile time — and gets `tuple_index_in_range`:

- a homogeneous tuple's slot is read in place, by reference: `natpy_tuple_slot<E>(t, k)` (`tuple.h`), which an
  unrolled loop folds to `std::get<k>`;
- a heterogeneous tuple's slot is still converted to the join, without the check:
  `natpy_tuple_getitem_unchecked<T>(t, k)`;
- a constant above the arity keeps `natpy_tuple_getitem` and CPython's `IndexError`.

The tuple is immutable, so no region is needed to keep its slots. `x = t[k]` of a homogeneous tuple local or
parameter that the loop around the statement never rebinds may hold the raw `T*` (`maybe_borrow`), and counts as a
fresh binding for the strict scan (`fresh_binding`): the tuple holds the element for the whole loop. A tuple that
holds one object twice changes nothing — the borrowed pointers alias, as Python's names do.

Measured on n-body with five reference-class bodies in a `tuple[Body, Body, Body, Body, Body]` (`--no-gc`, IEEE):
2.33 s → 1.59 s, against Rust's 0.98 s. What is left is aliasing: two slots may be the same object, so clang
reloads and rewrites the velocities at every pair. A `@value_type` list (0.93 s) has no aliases.

### Phase 3e — function-frozen lists

A list local bound once in the whole function, by a statement of the function's top-level block, to a **fresh**
list, and afterwards only indexed (`L[k]` with a non-nullable `int` key), stored into with plain data element by
element (`L[k] = v`, `L[k] op= v`, Phase 3c's `plain_elem_store`), measured with the builtin `len(L)` or iterated
(`for x in L`) has its storage and length read once, right after the binding, for the rest of the function
(`frozen_uses`). Any other use — a call or method call that receives it, an `append`, an alias, a return, a
closure, a slice, `del`, a second binding — keeps the ordinary lowering.

*Fresh* means a list nobody else holds, and it is judged by what the checker resolved, never by the shape
(`fresh_list_value`): a display or a list comprehension; `xs * n` / `n * xs` whose operator resolved to the
builtin list's own `list.__mul__` / `list.__rmul__` — `[0] * r` with a class whose
`__rmul__` accepts the list runs that `__rmul__`, which may return a list someone else holds; or a call of the
builtin `list` constructor (not a `list` rebound by an import or a module-level `def`). A list that is not fresh can
grow under the function — a shared list the callee appends to — and its storage read once would dangle.

**Constant indexes.** When the fresh list is a display of `n` elements (no `*` unpacking), a literal index in
`[0, n)` needs no check: nothing may change the list's length, so `xs[2]` is `__lb_xs[2]`. A negative literal keeps
the normalizing check.

**Stack lists.** A function-frozen display of `int`, `float` or `bool` values whose every use is a subscript `xs[k]`
(no `len`, no iteration) never needs the list object: S6b emits it as a `std::array<T, n>` on the stack, with the
same `__lb_xs` / `__ln_xs` names, and never declares `xs` (`TypedAnnotations::function_frozen_list_stack`). The
elements are evaluated in order by the braced initializer, as the display would be; there is nothing to release.
`xs = [x, x + w, ...]; ... xs[2] - xs[1]` is two loads with no allocation.

### Phase 3f — byte sequences, arrays, field chains, `while` regions and box guards

Phase 3c hoists only bare-name `list`s, only around a `for`, and proves an index only against `len(L)` or a
constant. Engine code indexes `array`s and `bytearray`s, reads lists out of fields (`self.shadow[base + w]`), runs
`while` loops and computes its indexes (`y * pitch + x * 4 + 3`); each of those kept the owning copy of the field,
the normalization, the bounds check and, for an `array`, a switch over its twelve typecodes per element -- a branch
that alone stops vectorization.

**More regions.** A `while` whose test is inert and whose body passes the strict scan is a region like a `for` (it
has no loop variable of its own). The scan (`LoopBodyScan`) also accepts, everywhere it runs: subscripts and `len()`
of `bytes`, `bytearray` and the stdlib's `array` (by origin, `ResolvedInterface::from_stdlib`: a project's own
`array.py` is any other class); element stores into a `bytearray` or an `array` at an `int` index (a number replaces
a number; the storage keeps its size); reads and stores through a `cython.pointer[T]` to a number or a plain data
`@value_type` (primitives.md §2.4); and calls of loop-safe functions (Phase 3g). It records every attribute name the
region stores (`LoopBodyScan::stored_attrs`).

**Its lists.** A `while` region hoists its bare-name lists as a `for` does, those its test indexes included: the test
runs for every iteration, over the same storage. What bounds an index in the body says nothing of one in the test, so
the latter stays checked against the hoisted length. `NATPY_REFCOUNT_OPT_VER` is 9.

**More hoists.** Besides its bare-name lists, a region hoists (`TypedAnnotations::region_hoists`, a `RegionHoist`
each) every sequence it indexes with an `int` that is

- a bare-name `bytes`, `bytearray` or `array` local or parameter, by the same rule as a list (`hoistable_list`), or
- a list, `bytes`, `bytearray` or `array` read through a chain of plain fields (`self.items`, `a.b.data`; non-nullable
  links, member kind "field") rooted at a parameter, `self` or a local the region never binds nor narrows, none of
  whose link names the region stores (`hoistable_chain`). Nothing else can store them: the region calls only
  loop-safe functions, which store no attribute. The field keeps the sequence alive, the root keeps the field's
  object alive.

S6b reads, once, at the region's entry: a list's storage and length as in Phase 3c (`__lb_self_items_f0`); a byte
sequence's `natpy_cdata()` (`natpy_data()` when the region writes it) and `len()`; an array's raw bytes, its length
and its element kind (`natpy_kind()`: one of ten C types, the typecode's by width and signedness). Each subscript
of a hoist gets `hoist_key` and reads `static_cast<int64_t>(__lb_b[i])` (a byte sequence) or the list element. A
bytearray store checks the byte range first, then the index, as `setitem` does (`ValueError` before `IndexError`).

**Typecode dispatch.** An array is read through its raw storage only inside a copy of the region specialized for its
element kind: S6b wraps the loop in `switch (__tk_a)`, one `case` per kind the region specializes, each a copy of the
loop where `a[i]` is `static_cast<T>(natpy_raw_load<C>(__lb_a, i))` and `a[i] = v` is the C type's range check
(`natpy_range_status_for<C>`, the array's cold `_range_error` on failure: `OverflowError`, as `setitem`) and a
`natpy_raw_store<C>`. `natpy_raw_load` / `natpy_raw_store` are a `memcpy`, which compilers lower to one load or store
and vectorize. The kinds specialized are both floating ones for an `array[float]` and `B`, `i`, `I`, `q` (uint8,
int32, uint32, int64) for an `array[int]`; any other kind, and any array past a budget of 8 copies per region, takes
the `default:` copy, which reads through the array's own checked `getitem` / `setitem`. The copies cost code size:
that budget keeps a region with two integer arrays at one specialized array.

**Box guards.** An index Phase 3c/3d cannot prove may still be *affine* in loop variables of the region: built from
literals, the variables of range loops inside the region (no step, both bounds affine in nothing the region varies),
values the region never changes (an `int` name it never binds, an `int` field chain it never stores, `len()` of a
sequence it never rebinds), `+`, `-`, unary `-` and `*` with at most one side varying (`AffineIndex`). A local bound
once, by an `x = <rhs>` that precedes the read in a block of the region enclosing it (`at = y * out_pitch + x * 4`,
then `pixels[at + 3]`), stands for its right-hand side: every value the read can see is the right-hand side at some
point of the same box. Over the box its variables span, an affine function and each of its sub-expressions take
their extremes at the corners, so one test at the region's entry,

```cpp
NatPy::rt::natpy_index_box_ok<2>(static_cast<int64_t>(__ln_pixels), {INT64_C(0), INT64_C(0)},
    {static_cast<int64_t>(height), static_cast<int64_t>(width)},
    [&](const NatPy::rt::natpy_ck* __v) { return (__v[0] * natpy_ck(out_pitch)) + (__v[1] * natpy_ck(INT64_C(4))); })
```

evaluating the index at the `2^K` corners with overflow detection (`natpy_ck`, `loops.h`), proves every index the
loops can reach in `[0, len)` with no wrap: the wrapping arithmetic the loop computes then equals the exact one, and the
index's own operations are written as C++'s (`__lb_x[((r - 1) * w + c)]`, [operator-ir.md §4](operator-ir.md#4-what-an-int-can-hold)). A
loop that never runs reaches no point (true). Up to 8 guards per region, 3 variables per guard. The guards join the
Phase 3d constants in the region's single test (`region_box_guards`); the copy where they hold reads the guarded
indexes unchecked, the other copy is the checked loop. A failed guard therefore never raises: the checked copy
raises CPython's `IndexError` at the same element, after the same stores. `n - 1 - i` (`mirror`), `at + w`,
`base + w` and `y * pitch + x * 4 + 3` are all covered; a bound that a region
variable changes (`range(i + 1, n)`) stays with Phase 3c.

**Soundness.** As Phase 3c: nothing in the region can change a sequence's storage or length (no method call on one,
no slice store, no user code but loop-safe calls), the hoisted values stay valid for the whole region, and no raw
pointer outlives the region's block. Array and byte storage is a `std::vector<uint8_t>`; a raw load or store is a
`memcpy` of the element's bytes, well defined whatever was stored there before. Generators are excluded, as in
Phase 3c. `NATPY_REFCOUNT_OPT_VER` is 7.

### Phase 3g — loop-safe calls

A region used to reject every user call: a callee could append to the list the region reads. A function is
**loop-safe** (`ResolvedFunction::loop_safe`, computed by `compute_loop_safe`) when its parameters and result are
inert or plain data values (its receiver aside), its defaults are constants, it is no generator, abstract slot or
`lru_cache`d function, and its body passes the strict region scan with no element store and no attribute store,
calling only loop-safe functions. Such a call changes no list, array or field, rebinds no module variable (a
`global` statement fails the scan) and releases nothing that runs user code; it may raise, which only leaves the
region. The fact is a greatest fixpoint over the build's functions (recursion keeps it) and imported functions keep
the one their interface carries: it crosses modules in `.ntpi` (format 35) and is folded into `FP_iface`. A region
accepts a call of an exactly resolved loop-safe function (`exact_callee`: a free function, a static method, a method
no override can replace) whose arguments are inert or plain data: `s += clamp01(lerp(self.items[i], 1.0, t))`
keeps the hoisted, guarded read.

This is stricter than an empty `StoreSummary` (store-effects.md): a function that stores no field may still append
to a module-level list, which would leave the region's hoisted storage dangling.

### Phase 3h — comprehensions and dict loops

The same scan (`LoopBodyScan`) judges two more loops:

- **A comprehension's clauses** (`freeze_comprehensions`, `TypedAnnotations::frozen_clauses`, one bit per `for`
  clause). Clause `i` is frozen when its conditions, the later clauses and the element cannot change any container. A
  nested comprehension over builtin containers, and `any`/`all`/`sum`/`min`/`max` over one of inert elements, are
  scanned too; a set's items (those of `set(g)` and `frozenset(g)` of a generator expression included) and a dict's keys
  must be inert, and a dict's values safe to release. A frozen clause reads
  its items in place (`for (const Ref<Box>& b : *__list_src)`), a `dict` or its `keys()`/`values()`/`items()` straight
  from the entries, and a local or a chain of its plain fields without a pin (`unpinned_clauses`; a property may
return a temporary, which the loop owns). Any other clause over a list reads it live, by index, as a
  `for` statement does. A fused consumer (control-flow.md §4a) whose test or comparison may run user code reads every
  clause live.
- **A `for` over a `dict`** or one of those views (`freeze_dict_loops`, `TypedAnnotations::dict_loop_frozen`): with a
  body that can change no container but another one, it iterates the entries themselves, with no iterator object and no
  `tuple` per item. A target bound nowhere else is a reference to the key or the value.

### Phase 3i — field cursors

`body = self.body` paid a retain and a release for a local that only reads through the object. A local bound to a chain
of plain, non-nullable field reads (`c = a.b.f`; the last field may be `T | None`) holds the raw pointer instead,
`Body* body = this->body.get();`, when the field keeps the object for as long as the local reads it. Two passes decide:

- **S5.5** (`FieldCursors`) finds the candidates and sets `TypedAnnotations::field_cursor`: `c` is a local declared by
  that statement, every read of it is in a later statement of the same block, outside any closure, and is a `->`, an
  `is`, or an argument Phase 4 borrowed. The chain starts at `self`, a parameter or a reference local that those
  statements neither bind again nor move. When it starts at another cursor, the names that one was read through count too.
  The other bindings of `c`, if any, are chains from `c` itself or from the same start: `cur = self.head` ... `cur = cur.next`.
  A capture of a pattern (`case Bin(left=l)`) is such a local, read through the borrowed locals of Phase 3j.
- **S5.8** (`collect_field_cursors`) knows what code may store. The cursor becomes a `Storage::Borrow` when the
  statements from the binding to the last use, all together, store none of the chain's field names, run nothing it
  cannot name, and do not synchronize with another thread ([store-effects.md](store-effects.md) §2). Otherwise it stays
  owning.

**Soundness.** The root is held by the frame, or by the caller for the whole call; each field holds the next object, and
no statement of the region can store it, a `__del__` included, since a release that may run one is part of the effect. A
cursor itself releases nothing, so the module's candidates are all taken to borrow at first and those the effects refute are
taken away until none is: `left = e.left; return total(left)` borrows although `total` calls itself. A
store by another thread that is not ordered after the last use is a data race of the program, and so is one by a `__del__`
that the collector runs on its own ([dunder-methods.md §1](../03-semantics/dunder-methods.md)): ordering it takes a lock or
the like, which the region may not contain. `with self.lock: p = self.part` followed by a use of `p` thus owns `p`.
Generators are out.

### Phase 3j — what a pattern reads

The lowering of a `match` keeps what a pattern reads -- the subject at the class it tested, a field, an element, a dict's
value -- in a local of its own, read by the tests after it and by the captures its case starts with, and by nothing else
([pattern-matching.md §1](../03-semantics/pattern-matching.md)). `PatternBorrows` makes such a local a raw pointer
(`Storage::Borrow` for an object, `Storage::View` for a value where it lies) when what runs between its binding and its last
read is only plain reads, comparisons of builtin values, loop-safe calls and binding captures, none of which releases an
object whose `__del__` could. The owner it was read from must itself be held for that long: a parameter, a local that no
capture of the case rebinds, or another such borrow. A property, a user's `__eq__` or `__len__`, or an opaque call in a
guard keeps it owned. It runs before the CFG is built, so later phases see a local that owns nothing.

### Phase 4 — borrowed parameters

A parameter that is a reference to a class, with no default, is a raw `T*` (`ParamOwnership::Borrowed`) when the function
only dereferences it, compares it with `is` or passes it to a borrowed parameter: a greatest fixpoint over the build's
functions. Only a function whose every caller sees one signature qualifies: a free function, a static method, a method of
a `@final` class that overrides nothing, not one used as a value. The caller keeps the object alive for the call: its
local does, or S5.8 pins the field it was read from.

A `T | None` parameter qualifies as well: `x is None` is `x == nullptr`, and a narrowed read is the pointer itself; one
narrowed to a derived class (`isinstance`, a class pattern) is that pointer cast. A truth test keeps the parameter owning. `total(t: Tree | None)`
walks a tree without touching a count.

### Phase 5 — nullable dereferences

A frame-bound `NullableRef` local or parameter read through `->`, or lent to a borrowed parameter, is
`x.natpy_deref()->m()`: `unwrap()`'s check without its copy. The frame alone binds the name (no `global`, no walrus, no
generator), so nothing the expression runs can release it.

A narrowed **field**, `if self.left is not None: self.left.count()`, reads the same way when S5.8 finds that nothing the
expression runs while it holds the object may store the field ([store-effects.md](store-effects.md) §3); otherwise
`this->left.unwrap()` keeps its own reference.

### Allocations

Three shapes allocate a list only to consume it at once; S6b builds them without it:

- `array(tc, [a, b, c])` with a display of numbers: `array<T>::natpy_from_values(tc, {a, b, c})` appends the
  evaluated values one by one, exactly as `extend` does (an out-of-range value raises `OverflowError` after the
  earlier ones were appended, on an array no one holds yet).
- `xs.extend([a, b, c])` as a statement, on a `list` or an `array` of numbers: the receiver, then each element into
  a local, in order, then one `append` per element -- what `extend` does with the list. A failed `append` of an
  `array` leaves the earlier ones appended, as `array.extend` (and CPython's) does.
- `dst[a:b] = src[c:d]` between two lists of numbers or `@value_type`s, two arrays of one element type, or a
  bytearray and a byte sequence, every operand a read (no call): `natpy_copy_slice` moves the elements in place
  (`memmove`, through a temporary for a list of non-trivially copyable value types) when both slices are unstepped
  and of one length and, for arrays, of one typecode; otherwise the ordinary store runs. CPython copies the source
  slice first, which is what `memmove` does for overlapping ranges of one sequence.

What only the program can avoid: a list that escapes (stored, returned, passed to a call that is not one of the
above), a display of references, a list grown in a loop, a `list(...)` of a slice (`values = list(pose[a:b])`), and a
temporary array per row that a buffer kept between frames would replace.

## Testing

- `tests/cases/refcount_last_use.py` (Phases 2, 3b, 4): objects with a `__del__` given up as arguments, by a forwarding
  method, into displays, fields, generators, closures and threads, on exception edges, inside the loop that reads them,
  through nullable locals and parameters; each dies once and never before its last use.
- `tests/cases/refcount_field_cursors.py` (Phase 3i): the borrowed shapes, and every way the field may change instead: a
  store, an alias, a callee, a `__del__`, an override, a callback, the root bound again or given away, a writer behind a
  lock.
- `tests/cases/with_holds_its_manager.py`: a `with` whose body gives the name away, binds it again, returns, raises,
  breaks or is closed.
- `tests/cases/refcount_nullable_deref.py` (Phase 5): deferred loop targets, narrowed locals and parameters,
  nested calls on one local, a method that clears its owner's field while called through a local alias, a
  module global the callee rebinds, a walrus rebinding the receiver, loops that rebind the local, early
  return / exception while the local is borrowed, and how many times each `__del__` runs. `test_refcount_analysis_e2e.py`
  asserts `natpy_deref` in those shapes and its absence for fields, module variables, walrus-rebound locals,
  generators and `-fno-refcount-opt`; `runtime_tests.cpp` checks `natpy_deref()` returns the pointee and throws
  `unwrap()`'s exception. It also pins the text of an ordinary receiver call (`c->merge(b)`, no copy, no walrus
  helper) and of `c.merge(c := b)` (`natpy_walrus_rebind`); `tests/cases/walrus_receiver_lifetime.py` checks
  that no walrus shape uses a freed receiver, on both backends.
- `tests/cases/refcount_frozen_regions.py` (Phase 3c): n-body pair loops, `range(len(L))`, float lists, checked
  reads that raise CPython's `IndexError` (an unprovable bound, a negative or rebound index, a length read before
  a `pop`), and every negative shape (a method call, a subscript store, escapes, a rebound list, a read after the
  loop, a field whose old value may be a subclass with a `__del__`, a generator), and the Phase 3b strict rule: a
  `__del__` that empties the iterated list while a field store, or the loop's first rebinding of a target bound
  before it, drops its object (crashes under `--no-gc` without the rule; the GC finalizes later, so the fixture
  accepts both orders). `test_frozen_region_e2e.py` emits the same file and asserts each function's lowering in
  both directions, those two loops included.
- `tests/cases/refcount_frozen_plain_stores.py` (Phase 3c, element stores): an n-body step over a `@value_type`
  list, `float`/`int`/tuple lists, a value type nesting another, a copy taken before its slot is overwritten,
  checked stores (a negative index, one past the end raising CPython's `IndexError` after the earlier stores), the
  value evaluated before the index, an aliased list, and the negative shapes (a `str` field, a user `__init__`, a
  list of lists, a constructor taking a field default, a call that receives the list, an `append`, a rebound list).
  `tests/cases/refcount_frozen_updates.py`: every `op=`, swaps, the errors each half raises and what they leave stored,
  lists read by a `while` and by its test (an insertion sort, a sift down a heap, a merge, a binary search), and the
  shapes left alone (a list of `str`, a value type with its own `+`, an assignment with a star).
  `tests/cases/refcount_frozen_native.py` (native-only) runs the same lowerings with `from cython import double as
  float`. `test_frozen_plain_store_e2e.py` asserts the mutable hoist and the direct stores,
  `setitem` in every negative shape, and the native module's borrows, frozen loop, stores and IEEE `/`.
- `tests/cases/refcount_frozen_guarded.py` (Phase 3d): an n-body pair step over `range(N)` / `range(i + 1, N)`
  with `N: Final`, reads over a literal and a `Final` bound, stores over a literal bound, a list longer than the
  constant (the tail untouched), lists too short (CPython's `IndexError` at the same index, after the same
  stores), and the non-constants (a parameter named like the constant, a `Final` bool).
  `tests/cases/refcount_frozen_tuples.py`: a pair loop over a tuple of four bodies (`n = len(t)`), `range(len(t))`
  over ints, a heterogeneous tuple, one object held twice, a constant above the arity (CPython's `IndexError` after
  the same effects) and a tuple rebound inside the loop. `test_frozen_guarded_e2e.py` asserts the one guard per
  region, the unchecked and checked copies, which loops carry `NATPY_UNROLL_FULL`, the in-place, converted and
  checked tuple reads, which elements are borrowed, and nothing under `-fno-refcount-opt`.
- `tests/cases/refcount_frozen_sequences.py` (Phases 3e-3g): an array of every integer typecode read and written
  through a dispatched region, float arrays, affine guards in one and two variables (`at + w`, `y * pitch + x * 4`,
  `n - 1 - i`) that fail and raise CPython's `IndexError` / `OverflowError` / `ValueError` at the same element after
  the same stores, a field list in a `while` region, loop-safe calls, a stack list, `extend` of a display, `array(tc,
  [...])` and slice copies (equal, unequal and overlapping ranges, a typecode mismatch). `test_frozen_sequences_e2e.py`
  asserts each lowering in both directions.
- `tests/cases/analysis_cov_ownership.py` and `analysis_cov_ownership_native.py`: what stops each phase from holding on
  to a storage, a slot or an element, one function per rule.
- `tests/cases/refcount_function_frozen_lists.py` (Phase 3e): rotations over `[0] * n`, wrapped and raising
  indexes, an augmented store's key evaluated once, and every negative shape, including `[0] * r` whose
  `r.__rmul__` returns a shared list that grows. `test_function_frozen_e2e.py` asserts the hoist.
  `tests/multi/builtin_names_imported_alias/` imports functions as `len`, `range` and `list` and
  `tests/cases/builtin_names_rebound.py` defines its own `len`: the loops and lists they bound keep the checked
  lowering. `tests/multi/project_math_shadows_stdlib/` is a loop over a project `math.sqrt` that grows the list.
- `tests/cases/comprehension_live_sources.py` and `tests/cases/loops_filling_containers.py` (Phases 3b and 3h):
  clauses and bodies that change what they iterate, through a field, an alias, a dunder or a walrus, next to the
  shapes read in place.
- Behavior fixtures (`tests/cases/`, dual-backend + CPython oracle): objects
  with a `__del__` moved and borrowed under `--no-gc`, where each one must run
  exactly once and never before the object's last use, are the primary
  soundness tripwire (a fixture must not assert *when* after that use it runs);
  plus aliasing, thread-escape, loops with `break`/`continue`,
  exceptions crossing a would-be move, generators, and
  `refcount_elision_closures.py` (a value captured into a
  `threading.Thread` target stays owning).
- Codegen-property scripts (`natpy -c` + regex the emitted `.cpp` in both
  directions), registered in `tests/harness/run_tests.py`.
  `test_refcount_analysis_e2e.py` also asserts the CFG shape and the
  synchronous-HOF carve-out (`sorted(key=lambda … bias.base)` → `Bias*
  bias`) — a codegen-only check, since `sorted(key=lambda)` hits a separate
  generic-inference gap at C++ compile time.
- Runtime unit tests (`runtime/tests/runtime_tests.cpp`) for the Phase 0
  primitives.
- A/B micro-benchmark under `-DNATPY_RT_REFCOUNT_STATS`, `-frefcount-opt` vs
  `-fno-refcount-opt`, both backends.

## Open design questions

- **Phase 4 for virtual / overridable instance methods** — only
  statically-dispatched methods of `@final` classes are eligible today. A
  method that is (or could be) overridden would need a `Borrowed` convention
  agreed across the whole open-world override set, and NatPy emits one C++
  signature per method — so an overridable method's parameters stay `Owned`.
- **Non-escaping closures beyond structural call-only / IIFE /
  synchronous-HOF detection.** The escape helper (above) now recognizes an
  immediately-invoked lambda, a local used only as a callee, and a
  synchronous `key=` argument. What is left: interprocedural
  closure flow (passed to another function that itself never retains it —
  today just an opaque callee, so it escapes); escape through a data
  structure the local, per-function analysis can't see through (stored into
  a list/dict the frame discards before returning); and a nested `def`'s
  capture reads, still flat `Plain` rather than role-aware like a
  `Lambda`'s, so an otherwise non-escaping def-captured parameter does not
  yet earn Phase 4's borrowed `T*` (`test_refcount_analysis_e2e.py`'s
  `only_called_def`).
- **Elements outside frozen loops**: `x = xs[k]` in straight-line code owns `x`. Borrowing it takes a summary of which
  containers a call may change, which [store-effects.md](store-effects.md) does not have.
- **A name read twice by one statement** (`push(x.cost, x)`) is copied: moving it takes evaluating the other read first.
- Replacing the ad-hoc `auto&& __list_src` / str-literal-hoist
  temp-lifetime workarounds with an analysis-emitted lifetime annotation.
- **Pruned SSA** is built and used for liveness and escape; deeper uses
  (dead-store elimination, a `const T*` / immutability-aware borrowed form
  gated on method-const-ness tracking) are future work.

## See also

- [memory-model.md](../01-type-system/memory-model.md) — the `Ref<T>` /
  `NullableRef<T>` handles, the Phase 0 move-assignment operator and
  `natpy_borrow_to_owned` helpers.
- [pipeline.md](pipeline.md) — the stage sequence S5.5 slots into and the
  configuration-hash / fingerprint discipline.
- [concurrency.md](../03-semantics/concurrency.md) — why the atomic counter
  constrains what may be elided.
- [cli.md](cli.md) — the `-f[no-]refcount-opt` flag.
- [store-effects.md](store-effects.md) — the field and module-variable reads (borrowed arguments read out of a
  field included) that a store in the same expression could release, held through an owning copy.
