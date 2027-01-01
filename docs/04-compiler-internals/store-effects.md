# Store Effects (S5.8)

> Which fields and module variables a call may store, and the reads that must
> therefore hold a reference of their own. A field read lowers to a raw C++
> lvalue -- `self.part.m(...)` is `this->part->m(...)` -- and that is only
> sound while nothing the same expression evaluates afterwards replaces the
> field. This pass finds the expressions where something may, and only those
> read through an owning copy. The emitted `.h`/`.cpp` stay byte-identical
> across the memory-model backends ([memory-model.md](../01-type-system/memory-model.md)).

Always on: it is a correctness pass, not an optimization, so it has no flag.

## 1. The hazard

CPython evaluates a call's callee first -- for a method, the bound method,
which holds the receiver -- then the arguments, then runs the body, and every
value it evaluated stays referenced from its evaluation stack until used. In
NatPy:

| Source | C++ | What holds the object |
|---|---|---|
| `self.part.merge(self.take(b))` | `this->part->merge(this->take(b))` | the raw `this` read out of the field |
| `self.part.detach()` (the body replaces `owner.part`) | `this->part->detach()` | the same raw `this` |
| `_g.m(rebind())`, or `m` rebinds `_g` | `_g->m(...)` | the module variable itself |
| `helper(self.part, self.take(b))`, `helper` borrowed (refcount-elision.md Phase 4) | `helper(this->part.get(), ...)` | a raw `Part*` |
| `self.part + h` (`__add__` replaces `h.part`) | `operator+(this->part, h)` | a `const Ref<Part>&` bound to the field |
| `self.items[0] = self.reset()` | `this->items->setitem(0, this->reset())` | the raw receiver, evaluated first |
| `self.on_done()` (the callback replaces `self.on_done`) | `this->on_done()` | the `std::function` in the field, and the closure it holds |

When the later evaluation stores the field (or rebinds the variable) and that
handle was the last one, the object is released while the raw pointer is still
in use: a use-after-free under `--no-gc`, and under the GC an object no root
holds any more. A local or a parameter is never at risk: closures capture by
value, so only the frame can rebind its own names, and the walrus shapes of the
same hazard are handled where the walrus is lowered ([control-flow.md
§5](../03-semantics/control-flow.md), "Walrus and evaluation order").

A pinned read is `NatPy::rt::natpy_copy(<read>)` (`natpy_rt/object.h`): an
owning prvalue that lives until the full-expression ends -- one retain and one
release, a stack-root registration under the GC. Retaining every field
receiver would put that on the hot path of field-heavy code (`self.items.append(x)`,
`self.sprite.draw(batch)`); the analysis below retains only where a store can
happen.

## 2. Summaries

Every function gets a `StoreSummary` (`ResolvedFunction::store_effects`,
`sema/interface.h`): what a call of exactly that implementation may store,
its callees' stores included.

| Field | Meaning |
|---|---|
| `fields` | Field names it may assign on some object. Names, not (class, name) pairs: aliasing makes the class a weak filter, and a name is what a chain read compares against. |
| `self_fields` | Field names it assigns through its own receiver. A caller sees them as `fields`, except through its own `self` (`self.m()`, `super().m()`: they stay its `self_fields`) and through a constructor (they initialize the fresh object, which nothing else holds). |
| `globals` | Module variables it may rebind, `"<module>::<name>"` (a `global` declaration in it, or in a nested def it calls). |
| `top` | It may run code the analysis cannot see, so it may store anything. |
| `type_callbacks` | It runs the dunders and finalizers of whatever types its call site binds: a generic body's operations on `T`, the stdlib's own `__emit_cpp__` glue. The caller resolves it against its concrete types. |
| `synchronizes` | It may take or release a lock, or otherwise order this thread with another (glue of a stdlib module outside `orders_no_thread`'s list). Only a field cursor asks: a pin guards one expression, a cursor several statements. |
| `receiver_callbacks` | It reaches its own receiver's methods virtually (a base-class method calling `self.m()`, `key in self`); the caller resolves it against the receiver's static class. |

The summaries live on the interface, cross module boundaries in `.ntpi`
(format 31, `synchronizes` 41) and are folded into `FP_iface`, so an edit that changes what a
function may store rebuilds its importers (pipeline.md §7). A function the
pass never saw (no body) keeps the default, `top`.

### What a body may store

The pass walks each body once (`src/analysis/store_effects.cpp`) and solves the
module's call graph as a least fixpoint over the summaries; imported functions
are read from their (final) interfaces. A local that borrows releases nothing, so what a body releases depends on which
locals borrow, and the reverse: every candidate of S5.5's Phase 3i is taken to borrow, the summaries are solved, those the
summaries refute own from then on, and it is solved again until none is refuted ([refcount-elision.md](refcount-elision.md),
Phase 3i).

- **`await`.** Other tasks run meanwhile, so it may store anything ([async.md §15](../03-semantics/async.md)).
- **Stores.** `x.f = v`, `x.f op= v`, `del x.f`: `f` (a `self_field` through the
  receiver). `name = v` / a walrus on a `global` name: that module variable. A
  property setter, `__setitem__`, an in-place dunder: their callee.
- **Calls** with a callee the checker recorded exactly (noexcept-inference.md
  §5) add its summary through the mode above. A virtual call (the receiver's
  class may be subclassed and the method overridden, in any importing module) is
  `top` -- unless its receiver is the method's own `self` (`receiver_callbacks`).
  A `Callable` value, `__call__` through a value, anything unresolved: `top`. A
  local def or lambda bound once and called by name runs its body. Parameter
  defaults evaluated at the call site, and a dataclass constructor's
  `default_factory` / compound defaults and `__post_init__`, are part of the call.
- **Operators, subscripts, truth tests, iteration, formatting, `in`, hashing**
  run a dunder: the recorded callee when there is one, else the callbacks of the
  operand types (below). `is` compares pointers and runs nothing. A builtin container's or string's own operations run
  nothing; `len`, `isinstance`, `range` and the numeric builtins run nothing on
  builtin operands.
- **Reads of builtin sequences.** `x[k]` of a `list`, `tuple`, `str`, `bytes`, `bytearray` or the stdlib's `array`
  at an `int` index (or a slice), and `m[k]` of a `dict` / `OrderedDict`, run nothing but the key's `__hash__` /
  `__eq__` (a mapping) -- and their result is a copy of a value the container still holds. Releasing that copy
  frees nothing by itself: it can drop the last reference only after something removed the element from the
  container or released the container, and that removal (a store, a `pop`, `clear`, a rebinding) carries the
  release effect of the element type itself. So the read contributes no release, and a field the read goes through
  is not pinned for it (`self.roots[i]`, `records.entities[row]`). A `defaultdict` read may call its factory and keeps
  its type's callbacks. A number stored into a `bytearray` or an `array` at an `int` index replaces a number: no
  callee summary.
- **Releases.** A value released inside the call can run a `__del__`, which may
  store anything: every store target, call result, temporary display, loop or
  comprehension target, caught exception, closure capture, boxed value and owning
  parameter contributes what releasing its type may run. An argument lent to a borrowed parameter
  ([refcount-elision.md](refcount-elision.md) Phase 4) is not the callee's to release.
- **`__emit_cpp__`** declared `stores=False` ([cpp-glue.md](cpp-glue.md)) stores nothing and does not synchronize. Its
  arguments count like a call's, and are pinned like a call's by glue that may store. Any other is `top`, except in the stdlib's own build
  (`--no-stdlib --lib-name natpy_stdlib`), whose glue is trusted to store only its
  own class's fields and to run user code only through the types it is
  instantiated with (`type_callbacks`). Its classes carry
  `ClassInterface::trusted_glue`. Any other class's own `__emit_cpp__` block is
  inert only when every declaration in it is a data member of a native scalar
  or a raw pointer (`MIX_Mixer* _mixer = nullptr;`); anything else -- a
  container or template (`std::vector<Box>` may hold a value type with a handle
  inside), an alias, a method body, a destructor -- releases anything. It is a
  whitelist on purpose: a member can hold a reference under any spelling.

### What a type may run

`callbacks(T)` (dunders, which include its release) and `release(T)`:

- `int`/`float`/`bool`/`str`/`bytes`/`None`/`range`/`slice`, enums: nothing.
- builtin containers and tuples: their element types.
- a type parameter: `type_callbacks` in a generic body (the call site knows
  the type), `top` anywhere else.
- `object`, `Callable` (a closure releases what it captured), an interface, a
  Protocol, and **any class that may be subclassed**: `top`. A subclass in
  another module may add an override or a `__del__` no compilation of this
  module can see. This is what makes the analysis sound without a whole-program
  view, and why it is precise exactly where game code wants it: `@final`
  classes and `@value_type`s.
- a `@final` class or a `@value_type`: the summaries of its (and its bases')
  `__del__` -- and, for `callbacks`, its dunders -- plus what its fields' types
  may run.

## 3. Pin decisions

A read is a candidate when it evaluates to storage the frame does not own:

- a plain field read (`x.f`, not a property), and the chain below it
  (`self.a.b`: fields `a`, `b`). A field narrowed from `T | None` is an owning `unwrap()` unless no hold on it can be
  hit: then it is read through the pointer (`TypedAnnotations::deref_borrow_read`, `this->left.natpy_deref()->count()`),
  and its name counts in the chains read through it;
- a module-variable read (`_g`, `from m import g`), not a frame local;
- a class variable or class-body value read (`C.items`, `self.items` for a `ClassVar`, classes-inheritance.md
  §4c): its cell is process-wide storage keyed like a module variable, which `C.items = v` rebinds;
- a `@value_type` field (`self.a.pos`, passed by `const&`) stands for the
  handle-typed read below it (`self.a`): that object owns its storage.

The candidate is **held** when it is an operand of one operation -- a call's
receiver or argument, an operator's operand, a subscript's base, a property's
receiver -- while the other operands and the operation itself run. It is pinned
(`TypedAnnotations::pin_read`) when that combined effect is `top`, runs code this frame cannot name -- a virtual
call through its own open `self` (`receiver_callbacks`: an override in a subclass may store anything) or a generic
body's operation on its type parameters (`type_callbacks`) --, stores one of
its chain's field names (as `fields` or `self_fields`), or rebinds its root
module variable. Codegen wraps exactly those reads, wherever they are emitted (a
receiver, a borrowed `T*` argument, a `const&` operand).

Two statement shapes order their evaluation differently from C++ and are
fixed in place instead of pinned:

- **`x[k] = v` / a property `x.p = v`** lower to a call on `x`, which C++
  evaluates before `v`; Python evaluates `v` first. When `v` may store into `x`'s
  chain, the value goes into a local first (`TypedAnnotations::assign_value_first`,
  the chained-assignment local of control-flow.md §5), so the store lands on the
  object `x` names after `v` ran, as in CPython.
- **`x.f op= v` / `x[k] op= v`** evaluates any non-name receiver into a local first. The receiver is held from
  before `v` runs until the store, so it is a candidate like any other: pinned (an owning copy) when the statement
  -- `v`, the read, an in-place dunder or a property setter, the store -- may store one of its chain's fields, else
  a raw pointer into the field (`auto* __aug_part0 = this->ui.get();` for `self.ui.revision += 1`). A
  module variable whose statement may rebind it is copied first too.

A call of a `Callable` held in a field or a module variable that may replace
it (`self.on_done()`, `_handler()`) copies the callee
(`TypedAnnotations::pin_callee`): the closure is destroyed with its
`std::function`, captures included. Calling a `Callable` is `top`, so every such
call is copied: a `std::function` copy, which copies the closure's captures
(retains, and an allocation beyond the small-buffer size).

### The `-fno-store-effect-pins` flag (unsafe)

`-fno-store-effect-pins` (project key `store-effect-pins = false`; on by default) keeps the analysis and drops
its output: no `natpy_copy` is emitted for a read, a receiver, a borrowed argument or a callee (`pin_read`,
`pin_callee` stay unset), and an evaluation-order hoist of a handle read borrows instead of copying, so the C++
is what the compiler emitted before this pass for those reads. It exists for
code whose hot paths cannot afford the copies (measured 1-2% of an object-heavy frame loop) and that is known not to
hit the hazard.

**It is unsafe by definition.** A program that depends on a pin gets the use-after-free of
§1 back: a field or module variable replaced during the expression that is still
using the old value (`self.hero.advance(self.swap())`, a `__del__` that rebinds the receiver) dereferences a
destroyed object, under `--no-gc` immediately and under the GC when nothing else keeps it alive. Use it only
when you have checked (or tested, with the flag off) that no expression of the program stores into what it is
reading.

The receiver of an augmented field store (`self.ui.revision += v`, §3) is one of those reads: with the flag it is
always the field's raw pointer.

A subscript store or `del` reads its container before its key: `ITEMS[reload()] = v` holds the list in an owning copy when
`reload` may replace `ITEMS`.

What stays on, because it is evaluation order and not a retention: `assign_value_first` (the `x[k] = v` /
`x.p = v` value-first local), which emits no `natpy_copy`. What goes away with the flag besides the copies:
the `x.f op= v` module-variable copy (`emit_aug_assign`), which is the same pin on the aug-assign receiver.
Walrus-target hoists (control-flow.md §5) are not this pass's and stay.

The evaluation-order hoists of control-flow.md §5 follow the same decision. A call whose receiver is a field
or module-variable read and whose other arguments have effects is emitted through locals evaluated left to right,
and a handle read among them is held as the analysis says: pinned, the local owns one copy
(`auto __v0 = NatPy::rt::natpy_copy(this->hero);`, a single retain); not pinned, or with the flag, it
borrows the pointer the inline form passes around (`auto __v0 = this->hero.get();`, no retain)
and the lowering's `__v0->advance(...)` dereferences it. The pointer is taken when the operand is
evaluated, so the evaluation order is the same, and the object it names is kept alive by the field exactly as
long as the inline form relies on. The borrow applies to a `Ref<T>` / interface read out of a field chain rooted at
a name, or out of a module variable. These stay owning copies, as before: a handle read through a temporary
(`f().field`), a nullable or narrowed one, a `@value_type` or `const&` operand, an operand used as a handle value
rather than dereferenced, and every operand of a group that contains a walrus (the rebound local's old value
lives only to the end of its own declaration). So with the flag a hoisted handle read retains nothing in the
common case, and the flag is as unsafe there as it is inline.

The flag changes emitted `.cpp`, so it is part of the build-options key of the incremental build (a change
rebuilds everything). It changes no `.ntpi`: the summaries are still computed and
published, so a module built with the flag and one built without it interoperate, and a prebuilt library or
stdlib wheel keeps the pins it was built with (the flag affects only the modules this build emits). The
bundle manifest's `traits` do not record it.

## 4. Soundness and limits

- **Field names, not objects.** A store to `other.part` pins `self.part`'s
  read. Over-approximation only.
- **Only operands of one operation are held.** A raw read consumed by its
  parent operation before a sibling of an enclosing expression runs is not at
  risk: function calls do not interleave, and every compiler evaluates a postfix
  chain (`this->a->getitem(0)`) contiguously.
- **Evaluation order is not this pass's business.** `f(self.part, self.take(b))`
  into an owning parameter is memory-safe either way, but MSVC evaluates
  arguments right to left, so `f` may receive the new part. That is the general
  argument-order deviation of control-flow.md §5.
- **Type-based precision.** A function that may release a value of a non-final
  class is `top`: its callers pin their field receivers. `@final` classes and
  value types are what keeps a call's summary small.

## 5. Cost

`bench/store_effects_ab.py` (`bench/run_store_effects_ab.sh`) runs a
field-heavy loop over `@final` classes -- receivers, appends, value-type
fields, dict lookups -- built with the analysis and with nothing pinned
(`-fno-store-effect-pins`). The analysis leaves that loop without a single
`natpy_copy`: the two TUs are byte-identical. Pinning all 13 candidate reads
instead, measured while the pass was written, costs, best of 5 interleaved runs
(llvm-mingw, -O2, Windows 11 dev box):

| Backend | analysis | all pinned | none |
|---|---|---|---|
| `--no-gc` | 0.205 s | 0.255 s (+25%) | 0.198 s |
| GC | 0.404 s | 0.489 s (+21%) | 0.379 s |

(analysis vs none is the same code: the difference is run-to-run noise.) That
+21-25% is what retaining every field receiver would have cost this loop.

## Testing

- `tests/cases/field_receiver_lifetime.py`: every shape of §1 against CPython on
  both backends, `__del__` order included, plus the shapes that were already safe
  (a subscript receiver, `for` over a field, `with` on a field).
- `tests/cases/store_effects_releases.py`: the releases a call accounts for -- an
  argument the callee drops by rebinding its parameter, an `object` parameter
  released at return, an exception caught inside the call, one raised out of it
  -- each with a `__del__` that replaces the receiver's field.
- `tests/cases/store_effects_class_glue_native.py` (native-only): a class glue
  member that holds a handle without spelling one (`std::vector<Box>`).
- `tests/cases/store_effects_receivers.py`: a virtual `self.take()` that replaces `self.part` while
  `self.part.merge(...)` holds it, and `self.ui.revision += self.swap()` against `self.ui.revision += 1`.
- `tests/harness/test_store_effects_e2e.py`: the emitted text of the hot shapes
  (raw) and of each pinned shape, and the summaries, across two modules; and
  the same project with `-fno-store-effect-pins` (no `natpy_copy`, the value-first
  hoist kept, the same summaries, the program still built and run), the flag's
  build-key effect, the project key and the diagnostics.

## Open design questions

- **Sharing a closure between `Function` copies.** A `Callable` field call is
  always copied (§3); a `Function` holding its closure behind a reference count
  would make that copy one retain.
- **Per-class field identity.** Keying stores by (class, name) would separate
  `Sprite.pos` from `Camera.pos`, at the cost of reasoning about aliasing through
  interfaces.

## See also

- [refcount-elision.md](refcount-elision.md) — the borrowed parameters and
  dereferences whose soundness this pass completes for fields and globals.
- [noexcept-inference.md](noexcept-inference.md) — the callee identity both
  passes read, and the same import-wave, per-module-fixpoint shape.
- [control-flow.md §5](../03-semantics/control-flow.md) — the walrus shapes
  of the same hazard, and argument evaluation order.
