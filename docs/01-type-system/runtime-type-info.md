# Runtime type info (NTI)

Every runtime type question a NatPy program asks goes through NatPy Type Info (NTI), a per-class metadata table the
compiler and the runtime build themselves. The questions are `isinstance`, a narrowed read, `cast`, an unbox from
`object`, `type(x)`/`x.__class__`, a dataclass `__eq__` peer test and the identity of a generic class descriptor.
None of them uses C++ RTTI, meaning `dynamic_cast`, `typeid`, `std::type_info` or `std::type_index`, and the
emitted code, the runtime and the stdlib compile with RTTI off (§8). Exception dispatch (`except E:`) is NTI too: every
NatPy exception is thrown as one carrier type, caught by one native `catch`, and the handlers test the caught object
in source order ([exceptions.md §2](../02-runtime-library/exceptions.md)).

Every test is O(1) and compares against values that are compile-time immediates: a 64-bit id, a depth and a slot.
No test takes a lock, writes shared memory, compares a string or depends on a cache warming up.

Sources: `runtime/include/natpy_rt/type_id.h` (ids, the per-class vocabulary),
`runtime/include/natpy_rt/type_info.h` (TypeInfo, binding, lookups), `tests/unit/type_info_test.cpp`.

## 1. Hierarchy shape

NTI relies on the layout [classes-inheritance.md §1a](classes-inheritance.md) gives every class:

- A class takes its instance state from at most one base, its **primary base**, which it inherits non-virtually.
  A base is *stateful* when it or an ancestor declares an instance field or class-body `__emit_cpp__` storage
  (`list`'s vector, `Lock`'s mutex), or when an ancestor is a hand-written runtime class (`Exception`, ...). Two stateful bases are a resolve-stage diagnostic.
- Every other base is *stateless*: an interface, or a field-less class with concrete methods (a mixin, the
  collection ABCs). These are inherited `virtual`, so a diamond keeps one subobject.
- `object` is a virtual base of everything.

The stateful classes of a hierarchy form a single chain, the **primary chain**, that is rooted at `object`. NTI
indexes this chain by depth (`object` = 0). The stateless types sit in a per-class hashed set. A class's own C++
declarations call primary-chain membership `natpy_primary`. For a class, it is its statefulness.

A class descriptor (`C::type_npy7`) is on the primary chain exactly when `C` is. Its chain runs `object`, `type`,
and then the descriptors of `C`'s stateful ancestors. The shared descriptor of the erased generics and interfaces, `generic_type`
(classes-inheritance.md §7), is stateless, so it can be a base of any descriptor. A stateless type's chain is the longest of its bases' chains
(every one of them is a prefix of the chain of any class below it).

## 2. Type ids

A type's identity is a 64-bit id that is a compile-time constant:

| Type | Id |
|---|---|
| non-generic class `m.C` | `natpy_type_hash("m.C")`: FNV-1a over the dotted name, then murmur3's fmix64 so the low 6 bits are uniform |
| generic instantiation `m.Box[A, B]` | `natpy_type_mix(natpy_type_hash("m.Box"), id(A), id(B))` |
| `int` / `float` / `bool` | `natpy_type_hash("builtins.int")`, ... (the C++ `int64_t` / `double` / `bool`) |
| `C` as `Ref<C>` | `id(C)` |
| `T \| None` (`NullableRef<T>`, `std::optional<T>`) | `natpy_type_mix(natpy_type_hash("typing.Optional"), id(T))` |
| `tuple[A, B]` (`std::tuple<A, B>`) | `natpy_type_mix(natpy_type_hash("builtins.tuple"), id(A), id(B))` |
| a class descriptor `C::type_npy7` | `natpy_type_mix(natpy_type_hash("builtins.type"), id(C))` |
| `generic_type` (every erased class's class object) | `natpy_type_hash("builtins.generic_type")` |
| `Boxed<T>` | `id(T)`: a box answers as the Python type it holds |

Id 0 is reserved for an unbound display entry. `natpy_type_id_v<T>` is the id of any C++ type a NatPy type argument
maps to. A type that has no id is a `static_assert`. The class form reads `T::natpy_type_id` only when the class
also declares `natpy_type_self = T`, because static members are inherited and a class without its own identity would
otherwise silently answer as its base. A generic class declares a dependent id as a function,
`static constexpr uint64_t natpy_type_id() noexcept`, which the trait calls. MSVC evaluates a class template's
`static constexpr` data member initializers when it instantiates the class. A generic base's argument may be the
derived class itself, still incomplete at that point (`class str(_Sequence[str])`), so a data member there would
read an id that does not exist yet. A function body is evaluated only when the id is read.

Identity is the id, never an address. A generic instantiation's TypeInfo is a weak, per-image copy, and the copies
agree because they hold the same values (§9).

**Collisions.** The first bind of each type in each image registers `(id → origin, argument ids, name)` with the
owner (`natpy_rt_register_type`, `detail/state_impl.h`). It aborts the process (`natpy: fatal: type id collision`)
when two structurally different types share an id. At 10⁵ types the probability is about 3·10⁻¹⁰.

## 3. TypeInfo and the class vocabulary

Every class declares its identity in its body:

```cpp
NATPY_RT_TYPE_INFO(C)                       // natpy_type_self + the __natpy_ti__ override (a non-generic
                                            // class with a module .cpp: NATPY_RT_TYPE_INFO_OWNED(C), the
                                            // override declared here and defined in the .cpp, §3)
                                            // (NATPY_RT_TYPE_SELF(C) alone for a Protocol or an abstract
                                            // class, never an object's most-derived class)
static constexpr uint64_t natpy_type_id = ...;
static constexpr bool natpy_primary = ...;  // §1
using natpy_bases = NatPy::rt::natpy_type_list<B, I1, I2>;   // the direct bases, in base-clause order
static constexpr const char* natpy_qualname = "C";
// generic only, for the collision check: natpy_type_origin, natpy_type_args
// optional: natpy_type_flags (NATPY_TI_VIEW, ...)
```

The compiler emits these members for every reference class, interface, descriptor and variance view
(`emit_header.cpp`, `nti_members`). A value type and an enum declare only `natpy_type_self` and `natpy_type_id`,
because they are type arguments and box contents, never objects. The runtime's own classes use the same macros:
`object`, `type`, the enum markers, the runtime exceptions and their descriptors, `StringStorage` and `Boxed<T>`.

`object` declares `virtual const TypeInfo* __natpy_ti__(unsigned op = NATPY_TI_OP_NONE, NatpyDynTarget* dyn = nullptr)
const noexcept`, the accessor every test starts from (`type_id.h`). Besides returning the class's TypeInfo it serves
three cold requests from the complete object:

- `op & NATPY_TI_OP_BIND` first binds the class's deltas (§4);
- `op & NATPY_TI_OP_DESTROY` (`--no-gc` only) destroys the object as its complete class through
  `natpy_rt_destroy<D>` -- a `delete` of the `D*` -- and returns null; `release()` sends it at refcount zero, which
  is why `object`'s destructor is not virtual ([memory-model.md §1](memory-model.md));
- a non-null `dyn` receives `{complete object, D's NatpyDynOps}`, the table `object::__class__()` and the
  `natpy_dynamic_repr_utf8`/`str_utf8`/`format_utf8`/`eq`/`hash` dispatchers call through (§3a).

It is one virtual rather than an accessor, a binder, a destructor and six dynamic hooks because `object` is a virtual
base: every override of one of its virtuals costs a virtual thunk in every class. Every class that can be an object's
most-derived class overrides it -- an interface-shaped class can still be instantiated, since "interface" is a shape,
not "abstract" -- so the final overrider is always the most-derived class's. A Protocol, and a class that is abstract
in C++ (an abstract method of it or an ancestor with no implementation), do not declare it unless two of their bases
each provide it (C++ then needs one final overrider here): for a generic one the override would otherwise be
instantiated, with the class's dynamic table, in every translation unit using it. `natpy_make_ref<T>` refuses (`static_assert` on `T::natpy_ti_owner`,
which only `NATPY_RT_TYPE_INFO(T)` declares) a class that would answer, and bind deltas, as a base. The object
carries no per-object field.

`TypeInfo` (one `alignas(64)` record per concrete class, a `constinit` function-local static of
`natpy_type_storage_of<D>()`):

```
line 0: id | flags | n_display | n_secondary | secondary_bitmap | collision_bitmap | secondary* | deep* | qualname | cls
line 1-2: display[8] = { id (atomic, 0 until bound), delta }
cold: origin, args, n_args, chain_ids, secondary_slots
secondary[]: { id, delta } -- one per occupied slot (by slot), then the overflow; the ids are constant
```

A **delta** is the offset from the object's `object` subobject to the target subobject within the concrete class.
Every pointer adjustment is therefore one add from the `object*` the test starts with. Primary-chain entries deeper
than 8 live in `deep[]`. `cls` caches an erased class's class object (`natpy_generic_class_of`, §7), null until
first asked; nothing else is reached from a TypeInfo, so a TypeInfo instantiates no descriptor. `chain_ids` (the display ids,
root first, stored in `natpy_type_storage<D>::chain`) and `secondary_slots` (the secondary bitmap) are constant
copies of what binding publishes, readable before any instance exists (§5a).

The storage is a function-local static, not a variable template, and the binder computes its deltas in its own
body rather than through a static table of `&delta_of<D, B>` pointers. MSVC emits an instantiated variable (a
variable template, a class template's static member) in every translation unit that names it, even when the naming
code is an inline function it never emits; `__natpy_ti__` sits in every class body, so either form
made each translation unit emit, for every class it could see, the TypeInfo and everything its initializer reaches --
the descriptor factory, the descriptor's own vtable and SGCL allocator, the binder (a header-only bootstrap TU of the
`cases_aggregate` fixture was 138 MB instead of 28 KB). A static inside an inline function is emitted only with that
function.

**Where the accessor is defined.** A compiler front end instantiates every template an inline function body names, whether
or not the function is ever emitted: with `__natpy_ti__` inline in each class body, a translation unit that merely
includes a header paid, for every class the header declares, `layout<D>`, `natpy_type_storage<D>`, `natpy_bind_type<D>`
and `dyn_entries<D>` (and, through the dynamic table, the class's repr/eq/hash helpers). On a 360 KB generated
translation unit (about 1,300 TypeInfos visible) those templates were roughly a third of the front end's time under
clang's `-ftime-trace` (13 s of 40 s); with the definition moved out, about 900 of those instantiations disappear and
the front end shrinks by about a quarter. So a *non-generic* class declared by a module that has a `.cpp` declares the accessor
(`NATPY_RT_TYPE_INFO_OWNED(C)` plus the `override` declaration, carrying the library's export attribute) and the
module's `.cpp` defines it (`NATPY_RT_TYPE_INFO_DEFINE(C)`), next to the key function. The same goes for the class's
descriptor (`C::type_npy7`). Only the owner then instantiates the class's TypeInfo templates; every other translation
unit sees a plain declaration. A generic class (instantiated where it is used) and a header-only emission (no `.cpp`)
keep the inline `NATPY_RT_TYPE_INFO(C)`. The vtable slot, the table's contents and the lookups are unchanged, so no
bundle ABI epoch bump is involved.

The tables are computed by `consteval`-style templates from `natpy_bases` (`ti_detail::layout<D>`):

- the display is the base chain followed by the class itself;
- the secondary set is the deduplicated union of every base's set, plus the class itself when it is stateless;
- the secondary placement, done by `plan_secondary`, puts the first entry of each occupied slot `id & 63` in slot
  order, then every further entry of a colliding slot in the overflow.

### 3a. The dynamic table (`NatpyDynOps`)

`object::__class__()` and `object`'s `natpy_dynamic_repr_utf8`/`natpy_dynamic_str_utf8`/`natpy_dynamic_format_utf8`/
`natpy_dynamic_eq`/`natpy_dynamic_hash`/`natpy_dynamic_truthy`/`natpy_dynamic_items` -- what `type(x)`, `repr`/`str`/`print`, `format`, `==`/`hash()` and a truth test use when the
operand's static type is `object` or an ancestor declaring no such dunder -- are ordinary non-virtual members, and no
class overrides them. Each asks `__natpy_ti__(NATPY_TI_OP_NONE, &t)` for the complete object and its class's
`NatpyDynOps` (`type_info.h`), then calls the entry:

```cpp
struct NatpyDynOps {
    type* (*cls)(void* self);  // a process-lifetime class object
    std::string (*repr)(void* self);
    std::string (*str)(void* self);
    std::string (*format)(void* self, std::string_view spec);
    int (*eq)(void* self, object* other);  // 0 or 1, -1 when its `==` takes no such operand
    size_t (*hash)(void* self);
    bool (*truthy)(void* self);  // null: every instance is true
    NatpyItems (*items)(void* self, NatpyItemSink& sink);  // null: no builtin container
    int (*compare)(void* self, object* other, unsigned op);  // null: outside the hierarchies that dispatch comparisons
    bool eq_is_identity;  // `==` is `object`'s own
    bool eq_takes_none;  // `==` may answer for None
    bool eq_is_builtin;  // `==` of a number or a str
};
```

There is one table per most-derived class `D`, a function-local static handed out by `ti_detail::dyn_ops_of<D>()`,
which only `D`'s `__natpy_ti__` names, so its entries are compiled where `D`'s vtable is. Its entries
(`ti_detail::dyn_entries<D>`) are:

- **the class's own hooks** when `D` itself declares `using natpy_own_dyn = D;` -- `natpy_own_class`,
  `natpy_own_repr_utf8`, `natpy_own_str_utf8`, `natpy_own_format_utf8`, `natpy_own_eq`, `natpy_own_hash`,
  `natpy_own_truthy`, `natpy_own_items`. `Boxed<T>`
  does, to answer as the boxed value ([memory-model.md §5](memory-model.md)), and so does every synthesized variance
  view, to answer as its target ([generic-variance.md §6](../03-semantics/generic-variance.md));
- **otherwise** `D::s__class__()` and the `natpy_dynamic_*_of(D*)` helpers (`repr.h`, `format_spec.h`,
  `collections.h`): the class's own dunder when it declares one, an exception's repr/str for an `Exception` subclass,
  else `object`'s defaults, `natpy_default_repr_utf8`/`str_utf8`/`format_utf8`/`eq`/`hash` (CPython's `object`
  behavior, called statically).
- **`compare`** calls the class's own comparison dunder for a `NATPY_BELOW_*` bit, and answers -1 without one that takes
  `other`. Only a class declaring `__ne__`, a class that is not generic and has an ordering dunder (`natpy_orders`), or one
  of a hierarchy in which a subclass redefines a comparison, has it
  ([classes-inheritance.md §5e](classes-inheritance.md)).
- **`truthy` and `items` are null for most classes**: a class with neither `__bool__` nor `__len__` is always true, and
  only `list`, `tuple[T, ...]`, `dict` and `OrderedDict` hand out their items, whatever their element types, numbers
  unboxed so that no element type gets a box of its own (`natpy_put_items`, `NatpyItemSink`; `json.dumps` reads every container but its own `object | None` ones through it).

Every class object (a `type` subclass such as `C::type_npy7`) shares `type`'s table. `object`'s and `type`'s tables are
explicit specializations defined once by the `builtins` owner (`detail/state_impl.h`).

## 4. Binding

A delta through a virtual base has no portable compile-time value, so it is recorded from a real complete object.
That happens the first time any lookup meets an object of the class:

- Until then, the matchable data reads as zero: the display ids and the secondary bitmap. Every lookup misses.
- On a miss the slow path (`retry_target`) sees `NATPY_TI_UNBOUND` and calls `o->__natpy_ti__(NATPY_TI_OP_BIND)`. That reaches
  `natpy_bind_type<D>(this)` with `this` the complete `D*`, which computes each delta with an ordinary `static_cast`.
- `natpy_bind_type<D>` computes the deltas (one function per class) and hands them, with `D`'s constant layout, to
  `natpy_rt_bind_type`, defined once by the runtime owner (`detail/state_impl.h`). It claims the record with a CAS on
  `flags`, writes the deltas, release-stores the ids and the bitmap, registers the id (§2) and clears `UNBOUND`. A
  concurrent binder waits.
- Every value written is the same in every image, on every run.

A hit never reads `flags`. The matched id word is an acquire load (a plain load on x86-64, `LDAR`/`LDAPR` on arm64),
so the delta written before it is visible. A miss is **settled** when it read published data -- a non-zero display
id, a non-zero bitmap (each written once, never changed) -- or the target lies beyond the class's own chain;
otherwise the class may have been bound by another thread after this thread's loads, so the slow path re-reads
`flags` with acquire and looks again (binding first if still unbound). A miss is final only once settled, so two
threads meeting a new class at once never see a false negative.

A **variance view** (`G__variance_view`, [generic-variance.md §6](../03-semantics/generic-variance.md)) binds
nothing matchable: every lookup on it misses, and the slow path retries on `__natpy_view_target__()`. A view
therefore answers every test as the object it shows and never as its own class, which is the transparency rule.

## 5. Lookups and their cost

Target facts are template constants. `o` is the operand's `object*`, which an implicit upcast produces.

| Test | Hot path | Cost |
|---|---|---|
| primary class `C` (depth < 8) | `e = ti->display[C::depth]; e.id == C::id` → `o + e.delta` | 1 virtual call, 1 load, 1 compare |
| primary class, depth ≥ 8 | `depth < n_display && deep[depth-8].id == id` | + 1 load |
| stateless `I` (interface, mixin) | `bm = ti->secondary_bitmap`; bit `slot` clear → miss; `e = secondary + popcount(bm & (bit-1))`; `e->id == I::id` → `o + e->delta`; else scan the overflow only if the slot's collision bit is set | 1 virtual call, 2 loads, a popcount, 1 compare. A negative is usually just the bit test. |
| exact class (`natpy_exact_is`): a final class, a box, `type(a) is C` | `ti->id == C::id` | 1 virtual call, 1 load |
| run-time target (`isinstance(x, t)`, `t: type`) | the same two forms, with the depth, kind and id read from `t->natpy_described` | the same |
| run-time `issubclass(a, b)` | `chain_ids[depth] == id`, or the secondary probe over `secondary_slots` (§5a) | 2 loads, 1 compare |
| folded (`object`, a statically licensed target) | `static_isinstance_outcome` | 0 |

The primitives (`type_info.h`):

- `natpy_try_cast<T>(p)`: the `T` subobject or null, null-safe.
- `natpy_isa<T>(p)`.
- `natpy_unchecked_cast<T>(p)`: a narrowed read whose test was already proved.
- `natpy_exact_is<T>(p)` and `natpy_exact_type_info(o)`.
- `natpy_try_cast_dynamic(o, ti)`.

`natpy_downcast_ref` / `natpy_downcast_nullable_ref` (memory-model.md §2) are built on `natpy_try_cast`. A mismatch
raises `ValueError("Invalid cast from <class> to <target>")` with Python names.

### 5a. `issubclass` on run-time classes

`issubclass(a, b)` with `a`, `b` class values (`type`, `type[C]`) asks whether the class `a` describes has `b`'s among
its ancestors. Two bare class names fold at compile time; anything else lowers to `natpy_issubclass(a, b)`
(`object.h`), which compares the two descriptors' `natpy_described` TypeInfos by id only:

- `b` primary: `a.chain_ids[b.depth] == b.id` (with `b.depth < a.n_display`).
- `b` stateless: `b.id` in `a`'s secondary table, found through the constant `secondary_slots` bitmap (the entries'
  ids are constant; only their deltas wait for binding).
- `a == b` by id, and `b` is `object`: true.

No delta is needed and nothing is bound: there is no object to bind from, and the lazily published display ids and
bitmap (§4) would read as zero for a class with no instance yet. That is why the constant copies exist
(`natpy_type_derives`, `type_info.h`).

Special cases:

- **Value types.** A value type's descriptor describes its box (`Boxed<V>`, flagged `NATPY_TI_BOX`), whose chain is
  only `object`, `Boxed<V>`. When both sides are boxes, the test moves to the descriptors themselves, which chain as
  the value types do (`V::type_npy7` derives `B::type_npy7`), the same way `natpy_isinstance_type_value` does.
- **`bool` is a subclass of `int`**, as in CPython, for `issubclass` and `isinstance` alike. An `int` holds no trace of
  the `bool` it came from, so an `object` narrowed to `int` reads a boxed `True` as `1`, which prints as `1`. `int`, `float` and `bool` relate to nothing else but `object`.
- **`NoneType`** (`type(None)`) describes nothing: it is a subclass of itself and of `object` only.
- **Generics** compare exact instantiations, as every NTI test does: `type(Box[int]())` is not a subclass of
  `type(Box[str]())`, where CPython (one class `Box`) answers true.
- **Interfaces.** Every class has a descriptor, an interface (any class with an abstract method) included, and a
  descriptor derives (virtually) from the descriptors of all its compiled bases, interfaces too. So `t = Iface`,
  `issubclass(C, t)`, `isinstance(x, t)` and a `type[Iface]` slot holding `type[C]` all work (an interface without
  properties shares `generic_type` as its descriptor, classes-inheritance.md §7); a field-less
  interface's TypeInfo is a stateless target, found through the secondary table, and an abstract class with fields is
  on the primary chain like any stateful class. `type(x)`/`x.__class__` of a value whose static type is
  an interface is the flat `type` of the object's own class (`natpy_dynamic_class`), never a `type[Iface]`: the
  object may be a hand-written runtime class or a variance view, whose descriptor does not derive from the
  interface's.
- **Nullable values.** `type(x)` of a `T | None` is the flat `type`: `NoneType` while `x` holds None, the present
  value's class otherwise.
- **`type[C]` of a builtin** (`type[int]`, `type[bool]`, `type[object]`, `type[KeyError]`, ...) is the flat `type`:
  those classes are runtime singletons with no per-class descriptor chain for the parameter to name. A user class
  still converts into such a slot (`t: type[ValueError] = MyError`).
- **A classmethod's `cls`** names its class statically (a classmethod is a static C++ function), so it is no
  run-time class value: `issubclass(cls, X)` is a check error. **`BaseException`** is only an `except` target
  ([exceptions.md](../02-runtime-library/exceptions.md)), so it is rejected as an `issubclass` argument too.

The builtin classes with no compiled descriptor lower to the runtime's singletons when named as values: `int`,
`float`, `bool` (`natpy_int_class()`, ...), `object` (`object::s__class__()`) and the runtime exceptions
(`ValueError::s__class__()`).

### 5b. `isinstance` against a Protocol

CPython's `isinstance(x, P)` of a `@runtime_checkable` Protocol asks whether `x` has the members of `P`, whatever its
class derives from. NTI asks what the class derives from, so S4 gives `P` as a base to every class that has its members
(`derive_from_runtime_checkable_protocols`, interface.cpp), when

- `P` has no type parameters and no base of its own, and declares only methods, without defaults or keyword-only
  parameters;
- the class is of the same module as `P`, or of one that imports that module;
- each method, its own or inherited, has exactly the signature `P` declares.

Such a class is a `P` wherever one is expected, too. A Protocol that is not `@runtime_checkable` changes no class and is
no `isinstance` target, as in CPython.

For any other class that has the members, by name as CPython looks for them, the test would answer `False` where CPython
answers `True`. Once every module is checked, `check_protocol_tests` rejects a test that such a class of the program can
reach, a public class of `builtins` included (``isinstance() against 'Drawable' would be False for 'Boat', which has its
members but does not derive from it``): derive the class from the protocol, or test for the class itself. The classes of the other
stdlib modules and `int`, `float` and `bool` are not looked at: only a class that derives from `P` passes the test.

## 6. Lowering

S5 records the classes a test names (`TypedAnnotations::isinstance_targets`), so `mod.C` is `mod`'s class whatever `C` is
in this module, and holds each to having a runtime type: a bare generic class and an `IntEnum`/`StrEnum` have none.

| Python | C++ |
|---|---|
| `isinstance(x, C)`, `isinstance(x, Iterable[int])` | `NatPy::rt::natpy_isa<C>(x.get())` (`this` / `&(e)` for a receiver / caught name) |
| `isinstance(o, float)` (and `bool`, a `@value_type`) | `natpy_isa<NatPy::rt::Boxed<double>>(...)` |
| `isinstance(o, int)` | `natpy_is_int(...)`: a boxed `int` or `bool`, either of which then narrows to its `int64_t` |
| `isinstance(o, (A, B))` | `(natpy_isa<A>(p) \|\| natpy_isa<B>(p))` |
| `isinstance(o, tuple)` of an `object` or an abstract type (`Sequence[int]`) | `(p != nullptr && p->natpy_is_tuple())` |
| `isinstance(v, C)` of a fixed tuple or a `range` | `true`/`false`, behind the operand's effects: neither has a class with a TypeInfo, so its static type decides (`sequence_value_is`, `src/sema/variance.h`) |
| `isinstance(x, t)` with `t: type[T]` | `NatPy::rt::natpy_isinstance_type(t.get(), p)`; for a value operand, `natpy_isinstance_type_value<V>(t.get())` |
| `issubclass(a, b)` with `a`, `b` class values | `NatPy::rt::natpy_issubclass(a.get(), b.get())` (§5a); two bare class names fold to `true`/`false` |
| a narrowed read of a handle | `natpy_downcast_ref<D>(x)` / `natpy_downcast_nullable_ref<D>(x)` |
| a narrowed `self` / caught `e` | `natpy_unchecked_cast<D>(this)` / `(*natpy_unchecked_cast<D>(&(e)))` |
| `cast(int, o)`, an unbox | `natpy_unbox<int64_t>(o)`: `natpy_try_cast<Boxed<int64_t>>` |
| `type(x)`, `x.__class__` | `natpy_cast_object<Ref<C::type_npy7>>(natpy_dynamic_class(x))`: a primary-chain lookup on the descriptor (a secondary one for an erased class's `generic_type`) |
| a `@dataclass`'s `other.__class__ is self.__class__` | `natpy_dataclass_peer`: `other->__natpy_ti__()->id == self->__natpy_ti__()->id` |

Every descriptor's constructor records the class it describes (`rt::type::natpy_described`). For a value type that
is the box `Boxed<V>`. It is the TypeInfo a run-time `isinstance(x, t)` tests against.

## 7. Process registry keys

`natpy_process_static<Tag, T>` (`process.h`, shared-libraries.md I2) keys the owner's registry by a uint64, not a
mangled type name. The key is the tag's own static `natpy_registry_key()` when it has one (a function: a tag local to a function cannot have a static data member), else the tag's NTI id.
Here is what each tag uses:

- **A generic class descriptor** uses its `natpy_type_id`. An erased class's `generic_type` (classes-inheritance.md
  §7) is registered under the same key, `natpy_type_mix(natpy_type_hash("builtins.type"), id(C))`, by
  `natpy_generic_class_of` in the owner, which each image then caches in its copy of `C`'s TypeInfo (`cls`).
- **A header-defined default cell** (functions-and-calls.md §6) uses
  `natpy_type_mix(natpy_type_hash("<module>:<qualified name>#cell<N>"), id(T)...)`: the generic definition it sits
  in (`Box.add`, with an overload body's `#<index>`), the cell's index `N` within that definition -- both the same
  in every image that compiles the header -- and the ids of the type parameters in scope.
- **A generic dataclass's default getter** uses `natpy_type_mix(natpy_type_hash("<module>.<Class>:<getter>"),
  id(T)...)`.

## 8. RTTI off

NatPy never uses C++ RTTI, so every NatPy translation unit -- the emitted modules, the PCH, the bootstrap, a library's
entry TU, and so the runtime's and the stdlib's -- compiles without it (`-fno-rtti`, `/GR-`) on every C++ runtime
(`compile_rtti`, `cxx_invoke.cpp`). Exceptions need none: `raise` throws only the `NatpyThrown` carrier, a plain struct
with no vtable and so no key function, whose weak typeinfo every TU emits alike, with or without RTTI, and handlers are
NTI tests after a `catch (NatpyThrown&)` ([exceptions.md §2](../02-runtime-library/exceptions.md)). A C++ library
exception is classified by the `builtins` owner, which on libc++ reads its typeinfo through the C++ ABI
(`__cxa_current_exception_type`, the typeinfo kinds' vtables) and compares mangled names -- no RTTI either
([exceptions.md §7](../02-runtime-library/exceptions.md)). The cross-image probe (shared-libraries.md §2) checks the
carrier and every class of the classifier's table across TUs and images in every mix of images with and without RTTI,
on macOS arm64 and x86_64, Windows and Linux.

Why the classifier cannot `catch` C++ library classes where libc++ compares exception typeinfo **by address** (Apple,
Android, any `-stdlib=libc++` build), measured on macOS arm64 (x86_64 matches either way) -- in a TU without RTTI:

- a `catch` of a C++ library class matches no exception the C++ library throws from its own shared library;
- every inline library throw it instantiates (vector growth, `optional::value`, `string::at`) leaves a hidden copy of
  that class's typeinfo -- and of its bases' -- that the linker binds the whole image's references to, so a typed
  `catch` of those classes anywhere in the image, RTTI TUs included, misses what the C++ library throws itself:
  `bytes(2**62)`'s `std::bad_alloc` from `operator new` would report an unknown C++ exception instead of `MemoryError`;
- one that throws a class derived from a C++ library exception does the same for that class's bases.

Every NatPy TU instantiates such throws, so by-name classification is what keeps foreign exceptions correct without
RTTI anywhere. `-frtti` / `-fno-rtti` (cli.md) and the `rtti` project key (project-config.md) decide only the extra
native sources, which have no RTTI unless `-frtti` asks for it. Native code that catches C++ library exceptions by
class where typeinfo compares by address wants `-frtti` for the reasons above; and a source with RTTI cannot
instantiate a polymorphic NatPy class template (`list[T]`, a boxed value), whose bases have no typeinfo: the link
fails on an undefined `typeinfo for ...`. RTTI is not part of a flavor id.

Two guards keep it so: a `dynamic_cast` or `typeid` that reaches the runtime, the stdlib or any fixture's emitted code
is a compile error in the no-RTTI MSVC and LLVM-mingw CI legs, and `tests/harness/test_no_rtti_lint_e2e.py` rejects
one -- and a typed `catch` of anything but the carrier -- in the runtime headers, the stdlib source and the code
generator's emitted text on every host, the classifier's `foreign_impl.h` excepted (testing.md). The setting joins the
incremental build's config key.

**Callable identity.** `Callable[[A...], R]` lowers to `NatPy::rt::Function<R(A...)>` (`natpy_rt/function.h`), not
a bare `std::function`, because recovering what a `std::function` wraps (`target<T>()`) is C++ RTTI. `Function`
wraps a `std::function` and records the value's `NatpyCallableIdentity` when it is made:

- *Plain*: the function pointer, `noexcept` or not.
- *Bound*: the (receiver, method) pair that `natpy_make_bound_method` records for `c.method`.
- *None*: a lambda or closure, or a bound method of a `@value_type`.

`PythonEquator` and `PythonHasher` compare and hash that identity (operators-dunders.md §9), and
`atexit.unregister` removes by it. A variance conversion between two `Function`s keeps it. A runtime API that still
takes a `std::function` (threading, `PythonLessWithKey`) accepts a `Function` through `std::function`'s converting
constructor, which drops the identity it does not need.

## 9. Across images

- A TypeInfo is identity-free: each image may hold its own copy (a generic, a header-only runtime class), and the
  copies bind to the same values, so a test in one image of an object made in another is correct. This is the one
  deliberate per-image state of the runtime headers (shared-libraries.md I1).
- The type-id collision table and the registry are owned by `builtins`, like every process-wide service.
- An exception crosses images as the `NatpyThrown` carrier, the one type the C++ ABI matches there, and its class is an
  NTI test like any other (shared-libraries.md I3).
