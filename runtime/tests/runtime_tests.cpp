// Hand-written, assert-based unit tests for the NatPy C++ runtime library
// (runtime/include/natpy_rt/*.h). Exercises every reference implementation
// against its docs/ contract before any compiler codegen targets it.
//
// Not a testing-framework suite (no gtest/catch2 dependency) -- a single
// self-checking main(), matching the project's "fixtures are self-checking"
// convention (see docs/04-compiler-internals/testing.md). Run directly or
// via `scons test_cpp`; a failed assert aborts with a nonzero exit code.

#include <iostream>
#include <optional>
#include <string>
#include <tuple>
#include <type_traits>

#include "natpy_rt/natpy.h"
#include "test_check.h"  // tests/unit, on the unit tests' include path

// This is a hand-written .cpp test file, not a header and not compiler-
// generated code, so a blanket `using namespace` here doesn't leak to any
// includer -- see AGENTS.md/cpp-glue.md's rule that only generated code (and
// headers) must always fully qualify NatPy::rt:: symbols.
using namespace NatPy::rt;

// What `fn` raises: the exception the NatpyThrown carrier holds (exceptions.md §2), or None.
template <class F>
NullableRef<Exception> natpy_test_raised(F&& fn) {
    try {
        fn();
    } catch (NatpyThrown& thrown) {
        return thrown.exc;
    }
    return None;
}

// Whether `fn` raises a `T`.
template <class T, class F>
bool natpy_test_raises(F&& fn) {
    return natpy_isa<T>(natpy_test_raised(std::forward<F>(fn)).operator->());
}

// The runtime forward-declares the compiled `str` (stdlib-compiled, absent from this binary); a minimal stand-in
// lets the percent engine's `str` probe instantiate for the object operands test_percent_format_bytes uses.
namespace NatPy::builtins {
class str : public NatPy::rt::object {
public:
    NATPY_RT_TYPE_INFO(str)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.str");
    static constexpr bool natpy_primary = true;
    std::string data;
    std::string_view bytes() const { return data; }
};
}  // namespace NatPy::builtins

namespace {

class Dog : public object {
public:
    NATPY_RT_TYPE_INFO(Dog)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.Dog");
    static constexpr bool natpy_primary = true;
    int64_t x;
    explicit Dog(int64_t v) : x(v) {}

    // Mirrors the codegen shape of a NatPy method whose body is `return
    // self` where the return type is a reference type -- exercises
    // natpy_self_ref (object.h) exactly the way generated C++ will.
    Ref<Dog> self_ref() { return natpy_self_ref(this); }
};

// Mirrors the codegen shape of a user class defining real `__hash__`/
// `__eq__` (mapping-tables.md: `__hash__` stays a literal method,
// `__eq__(self, other) -> bool` lowers to a member `operator==(Ref<T>
// other)`, see emit_header.cpp's `cpp_method_name`). Used below to prove
// PythonHasher/PythonEquator's generic `Ref<T>` dispatch (collections.h)
// picks these up instead of falling back to identity.
class PointWithEq : public object {
public:
    NATPY_RT_TYPE_INFO(PointWithEq)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.PointWithEq");
    static constexpr bool natpy_primary = true;
    int64_t x;
    int64_t y;
    PointWithEq(int64_t x_val, int64_t y_val) : x(x_val), y(y_val) {}

    int64_t __hash__() { return x * 1000003 + y; }
    bool operator==(const Ref<PointWithEq>& other) const {
        return other && x == other->x && y == other->y;
    }
};

// A small upcast-able reference-class pair, for variance.h's tests below
// (detail/variance.h -- generic-variance.md §6): a plain public-inheritance
// chain is the "reference upcast" shape `natpy_variance_convert` handles via
// `std::is_constructible_v`.
class Animal : public object {
public:
    NATPY_RT_TYPE_INFO(Animal)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.Animal");
    static constexpr bool natpy_primary = true;
    int64_t legs;
    explicit Animal(int64_t l = 4) : legs(l) {}
};
class Cat : public Animal {
public:
    NATPY_RT_TYPE_INFO(Cat)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.Cat");
    static constexpr bool natpy_primary = true;
    using natpy_bases = NatPy::rt::natpy_type_list<Animal>;
    Cat() : Animal(4) {}
};

// A fake variant generic class `G<T>`, hand-written to follow the exact
// shape `emit_header.cpp` will later synthesize for a real generic class
// (`G__variance_view`, generic-variance.md §6) -- this is the only way to
// exercise variance.h's `natpy_variance_traits` dispatch end-to-end before
// that codegen phase exists (see the Wave 1 Agent B brief).
template <typename T>
class FakeGeneric : public object {
public:
    NATPY_RT_TYPE_INFO(FakeGeneric)
    static constexpr uint64_t natpy_type_id =
        NatPy::rt::natpy_type_mix(NatPy::rt::natpy_type_hash("runtime_tests.FakeGeneric"), NatPy::rt::natpy_type_id_v<T>);
    static constexpr uint64_t natpy_type_origin = NatPy::rt::natpy_type_hash("runtime_tests.FakeGeneric");
    using natpy_type_args = NatPy::rt::natpy_type_list<T>;
    static constexpr bool natpy_primary = true;
    T val;
    explicit FakeGeneric(T v) : val(std::move(v)) {}
    virtual T get() { return val; }
};

template <typename TFrom, typename TTo>
class FakeGenericView final : public FakeGeneric<TTo> {
public:
    NATPY_RT_TYPE_INFO(FakeGenericView)
    static constexpr uint64_t natpy_type_id =
        NatPy::rt::natpy_type_mix(NatPy::rt::natpy_type_hash("runtime_tests.FakeGenericView"),
                                  NatPy::rt::natpy_type_id_v<TFrom>, NatPy::rt::natpy_type_id_v<TTo>);
    static constexpr bool natpy_primary = true;
    using natpy_bases = NatPy::rt::natpy_type_list<FakeGeneric<TTo>>;
    Ref<FakeGeneric<TFrom>> inner;
    explicit FakeGenericView(Ref<FakeGeneric<TFrom>> i)
        : FakeGeneric<TTo>(NatPy::rt::natpy_variance_convert<TTo>(i->get())), inner(std::move(i)) {}
    TTo get() override { return NatPy::rt::natpy_variance_convert<TTo>(inner->get()); }
};

// Soundness guard (#17, generic-variance.md §7): `variance_convertible<TTo,
// TFrom>` must accept exactly the direction `natpy_variance_convert` can realize
// -- a Cat -> Animal upcast is sound, the reverse is not, and neither
// static_assert below should ever need updating as new natpy_variance_convert
// cases are added, since both query the same shared predicate the
// dispatcher itself uses (variance.h's `has_conversion_case_v`).
static_assert(NatPy::rt::variance_convertible<Ref<Animal>, Ref<Cat>>,
              "Cat -> Animal must be a licensed upcast");
static_assert(!NatPy::rt::variance_convertible<Ref<Cat>, Ref<Animal>>,
              "Animal -> Cat must not be a licensed downcast");

// The same directionality through `slot_convertible_v` (variance.h's
// per-slot check, the one emit_header.cpp's generated `requires` clause
// instantiates once per type parameter): a Covariant slot wants
// `From -> To` directly; a Contravariant slot wants the reverse,
// `To -> From`. The same (From=Cat, To=Animal) pair is therefore licensed
// as Covariant and rejected as Contravariant, and the reverse pair
// (From=Animal, To=Cat) is licensed as Contravariant and rejected as
// Covariant -- proving a wrong-direction request for a contravariant slot
// is rejected, and the matching right-direction request is accepted.
static_assert(NatPy::rt::variance_detail::slot_convertible_v<NatPy::rt::VarianceKind::Covariant, Ref<Cat>, Ref<Animal>>,
              "Covariant Cat -> Animal must be licensed");
static_assert(!NatPy::rt::variance_detail::slot_convertible_v<NatPy::rt::VarianceKind::Contravariant, Ref<Cat>, Ref<Animal>>,
              "Contravariant Cat -> Animal must be rejected (wrong direction)");
static_assert(NatPy::rt::variance_detail::slot_convertible_v<NatPy::rt::VarianceKind::Contravariant, Ref<Animal>, Ref<Cat>>,
              "Contravariant Animal -> Cat must be licensed (reversed)");
static_assert(!NatPy::rt::variance_detail::slot_convertible_v<NatPy::rt::VarianceKind::Covariant, Ref<Animal>, Ref<Cat>>,
              "Covariant Animal -> Cat must be rejected (wrong direction)");
static_assert(NatPy::rt::variance_detail::slot_convertible_v<NatPy::rt::VarianceKind::Invariant, Ref<Cat>, Ref<Cat>>,
              "Invariant same-type slot must be licensed");
static_assert(!NatPy::rt::variance_detail::slot_convertible_v<NatPy::rt::VarianceKind::Invariant, Ref<Cat>, Ref<Animal>>,
              "Invariant slot must reject even a sound upcast");

} // namespace

// `natpy_variance_traits<FakeGeneric<T>>` must live directly in
// `NatPy::rt` (an ordinary full/partial specialization cannot be declared
// inside an unnamed namespace), following exactly the shape `emit_header.cpp`
// will later synthesize next to a real variant generic class: a `has_view`
// flag and a `wrap<To...>` static member constructing the per-instantiation
// view.
namespace NatPy {
namespace rt {
template <typename T>
struct natpy_variance_traits<FakeGeneric<T>> {
    static constexpr bool has_view = true;
    template <typename TTo>
    static Ref<FakeGeneric<TTo>> wrap(const Ref<FakeGeneric<T>>& v) {
        return natpy_make_ref<FakeGenericView<T, TTo>>(v);
    }
};
} // namespace rt
} // namespace NatPy

namespace {

// A plain reference-type class with neither `__hash__` nor `__eq__` --
// PythonHasher/PythonEquator must still fall back to identity for it
// (CPython's `object.__hash__`/`object.__eq__` default), proving the new
// concept-gated dispatch doesn't regress the no-override case.
class PlainRef : public object {
public:
    NATPY_RT_TYPE_INFO(PlainRef)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.PlainRef");
    static constexpr bool natpy_primary = true;
    int64_t tag;
    explicit PlainRef(int64_t t) : tag(t) {}
};

// A hierarchy whose `__eq__` is declared once, on the base, taking the base: the compiled shape of
// `Dog`/`Cat` under an `Animal` that defines `__eq__`. Each class's `object`-typed `==` goes through
// its NatpyDynOps entry (type_info.h), as every compiled reference class's does.
class EqAnimal : public object {
public:
    NATPY_RT_TYPE_INFO(EqAnimal)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.EqAnimal");
    static constexpr bool natpy_primary = true;
    int64_t legs;
    explicit EqAnimal(int64_t l) : legs(l) {}
    bool operator==(const Ref<EqAnimal>& other) const { return other && legs == other->legs; }
};
class EqDog : public EqAnimal {
public:
    NATPY_RT_TYPE_INFO(EqDog)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.EqDog");
    static constexpr bool natpy_primary = true;
    using natpy_bases = NatPy::rt::natpy_type_list<EqAnimal>;
    EqDog() : EqAnimal(4) {}
};
class EqCat : public EqAnimal {
public:
    NATPY_RT_TYPE_INFO(EqCat)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.EqCat");
    static constexpr bool natpy_primary = true;
    using natpy_bases = NatPy::rt::natpy_type_list<EqAnimal>;
    EqCat() : EqAnimal(4) {}
};
class EqBird : public EqAnimal {
public:
    NATPY_RT_TYPE_INFO(EqBird)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.EqBird");
    static constexpr bool natpy_primary = true;
    using natpy_bases = NatPy::rt::natpy_type_list<EqAnimal>;
    EqBird() : EqAnimal(2) {}
};

// A bytes-like object as `%b` sees one: `natpy_dynamic_bytes_payload` (overridden by compiled
// `bytes`/`bytearray`) hands over its payload.
class BytesStub : public object {
public:
    NATPY_RT_TYPE_INFO(BytesStub)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.BytesStub");
    static constexpr bool natpy_primary = true;
    std::string payload;
    explicit BytesStub(std::string p) : payload(std::move(p)) {}
    bool natpy_dynamic_bytes_payload(std::string& out) const override {
        out = payload;
        return true;
    }
};

// Live-instance counter, for the refcount-elision runtime primitives
// (Ref<T> move-assignment, natpy_borrow_to_owned/_nullable). Only the
// `--no-gc` backend destroys synchronously, so every `g_live` assertion
// below is guarded by `#if defined(NATPY_RT_NO_GC)`; under SGCL these
// objects simply outlive the test (collected later, off-thread).
class Counted : public object {
public:
    NATPY_RT_TYPE_INFO(Counted)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("runtime_tests.Counted");
    static constexpr bool natpy_primary = true;
    static int g_live;
    int64_t id;
    explicit Counted(int64_t i) : id(i) { ++g_live; }
    ~Counted() { --g_live; }
};
int Counted::g_live = 0;

void test_object_and_ref_lifecycle() {
    Ref<Dog> d = natpy_make_ref<Dog>(42);
    NATPY_CHECK(d->x == 42);

    // Copy bumps the refcount; both handles stay valid.
    Ref<Dog> d2 = d;
    NATPY_CHECK(d2->x == 42);
    NATPY_CHECK(d.operator->() == d2.operator->());

    // Move steals the pointer without touching the refcount.
    Ref<Dog> d3 = std::move(d2);
    NATPY_CHECK(d3->x == 42);

    // Move-assignment (Ref<T>::operator=(Ref&&), refcount-elision.md Phase 0):
    // transfers the pointee into an already-constructed handle.
    Ref<Dog> d4 = natpy_make_ref<Dog>(7);
    d4 = std::move(d3);
    NATPY_CHECK(d4->x == 42);
    NATPY_CHECK(d4.operator->() == d.operator->());

    std::cout << "test_object_and_ref_lifecycle: OK\n";
}

// Ref<T>::operator=(Ref&&): the --no-gc backend's hand-written
// move-assignment operator (the GC backend gets it from `= default` over
// tracked_ptr). Proves the pointee transfers, self-move is a no-op, and --
// under --no-gc, where destruction is synchronous -- the old pointee is
// released exactly once and the moved-from source's later dtor is inert.
void test_ref_move_assignment() {
    Ref<Dog> a = natpy_make_ref<Dog>(1);
    Ref<Dog> b = natpy_make_ref<Dog>(2);
    Dog* b_obj = b.operator->();
    a = std::move(b);
    NATPY_CHECK(a.operator->() == b_obj);
    NATPY_CHECK(a->x == 2);

    // Self-move-assignment: well-defined no-op via the `this != &other`
    // guard. Routed through a pointer so the compiler doesn't see (and warn
    // about) an obvious `c = std::move(c)`.
    Ref<Dog> c = natpy_make_ref<Dog>(3);
    Dog* c_obj = c.operator->();
    Ref<Dog>* pc = &c;
    *pc = std::move(*pc);
    NATPY_CHECK(c.operator->() == c_obj);
    NATPY_CHECK(c->x == 3);

#if defined(NATPY_RT_NO_GC)
    Counted::g_live = 0;
    {
        Ref<Counted> x = natpy_make_ref<Counted>(10);
        Ref<Counted> y = natpy_make_ref<Counted>(20);
        NATPY_CHECK(Counted::g_live == 2);
        x = std::move(y);              // releases the old x (id 10) now
        NATPY_CHECK(Counted::g_live == 1);
        NATPY_CHECK(x->id == 20);
    }                                 // moved-from y's dtor is a no-op
    NATPY_CHECK(Counted::g_live == 0);
#endif

    std::cout << "test_ref_move_assignment: OK\n";
}

// Every conversion of a handle given up takes its reference over and leaves it empty (refcount-elision.md Phase 2):
// upcasts, Ref into NullableRef, built or assigned, and unwrap().
void test_moved_handles_convert() {
    const auto empty = [](const auto& h) { return h.get() == nullptr; };
    Ref<Cat> cat = natpy_make_ref<Cat>();
    Cat* const obj = cat.get();
    Ref<Animal> animal = std::move(cat);
    NATPY_CHECK(animal.get() == obj && empty(cat));

    NullableRef<Cat> maybe_cat = natpy_make_ref<Cat>();
    Cat* const second = maybe_cat.get();
    NullableRef<Animal> maybe = std::move(maybe_cat);
    NATPY_CHECK(maybe.get() == second && maybe_cat.is_none());

    maybe = std::move(animal);
    NATPY_CHECK(maybe.get() == obj && empty(animal));
    Ref<Animal> out = std::move(maybe).unwrap();
    NATPY_CHECK(out.get() == obj && maybe.is_none());
    NATPY_CHECK(natpy_test_raises<NullPointerException>([&] { (void)std::move(maybe).unwrap(); }));

    // A copy still copies.
    NullableRef<Animal> kept = out;
    Ref<Animal> again = kept.unwrap();
    NATPY_CHECK(again.get() == obj && kept.get() == obj && out.get() == obj);

#if defined(NATPY_RT_NO_GC)
    Counted::g_live = 0;
    {
        NullableRef<Counted> slot = natpy_make_ref<Counted>(1);
        NATPY_CHECK(slot.get()->natpy_unshared());
        slot = natpy_make_ref<Counted>(2);  // releases the first one now
        NATPY_CHECK(Counted::g_live == 1 && slot.get()->id == 2 && slot.get()->natpy_unshared());
        Ref<Counted> taken = natpy_unwrap(std::move(slot));
        NATPY_CHECK(taken->natpy_unshared() && taken->id == 2);
    }
    NATPY_CHECK(Counted::g_live == 0);
#endif

    std::cout << "test_moved_handles_convert: OK\n";
}

// natpy_borrow_to_owned / natpy_borrow_to_nullable (refcount-elision.md
// Phases 3-4): reconstruct an owning handle from a borrowed raw `T*` at a
// boundary that needs ownership. Same "adopt an already-live pointer"
// contract as natpy_self_ref, under both backends.
void test_borrow_to_owned() {
    Ref<Dog> owner = natpy_make_ref<Dog>(55);
    Dog* borrowed = owner.operator->();

    Ref<Dog> reowned = natpy_borrow_to_owned(borrowed);
    NATPY_CHECK(reowned.operator->() == borrowed);
    NATPY_CHECK(reowned->x == 55);
    {
        Ref<Dog> temp = natpy_borrow_to_owned(borrowed);
        NATPY_CHECK(temp->x == 55);
    }
    NATPY_CHECK(owner->x == 55);   // temp's drop must not kill the shared object
    NATPY_CHECK(reowned->x == 55);

    NullableRef<Dog> maybe = natpy_borrow_to_nullable(borrowed);
    NATPY_CHECK(!maybe.is_none());
    NATPY_CHECK(maybe.unwrap()->x == 55);

    NullableRef<Dog> none = natpy_borrow_to_nullable<Dog>(nullptr);
    NATPY_CHECK(none.is_none());

#if defined(NATPY_RT_NO_GC)
    Counted::g_live = 0;
    {
        Ref<Counted> o = natpy_make_ref<Counted>(1);
        Counted* raw = o.operator->();
        {
            Ref<Counted> r = natpy_borrow_to_owned(raw);   // second independent owner
            NATPY_CHECK(Counted::g_live == 1);
            NATPY_CHECK(r->id == 1);
        }
        NATPY_CHECK(Counted::g_live == 1);                      // shared object still alive
    }
    NATPY_CHECK(Counted::g_live == 0);
#endif

    std::cout << "test_borrow_to_owned: OK\n";
}

// Proves natpy_self_ref(T*) (object.h -- the RT-level building block behind
// codegen's `self`-as-value lowering, e.g. `return self`) safely adopts an
// already-live, already-managed raw `T*` into a brand-new independent
// Ref<T> handle aliasing the same object, under BOTH memory-model backends:
//
// - Refcount backend (detail/object_refcount.h): must not double-free (each
//   natpy_self_ref call must retain() before adopting, or the object would
//   be destroyed while `d` still points at it) and must not leak (every
//   adopted Ref must release exactly once on destruction).
// - GC backend (detail/object_gc.h / SGCL): must not assert/crash
//   (tracked_ptr<T>'s raw-pointer constructor only accepts already-tracked
//   pointers, which `self` always is here) and the returned Ref<T> must
//   keep the object alive and be independently usable.
void test_self_ref_adoption() {
    Ref<Dog> d = natpy_make_ref<Dog>(99);

    // A second handle aliasing the exact same object, adopted from a raw
    // `this`-shaped pointer -- exactly what `return self` will compile to.
    Ref<Dog> alias = d->self_ref();
    NATPY_CHECK(alias->x == 99);
    NATPY_CHECK(alias.operator->() == d.operator->());

    // A short-lived third handle: its destruction must not affect `d` or
    // `alias` (refcount backend: must not drop the shared count to zero;
    // GC backend: must not untrack the object while other handles remain).
    {
        Ref<Dog> temp = d->self_ref();
        NATPY_CHECK(temp->x == 99);
        NATPY_CHECK(temp.operator->() == d.operator->());
    }
    NATPY_CHECK(d->x == 99);
    NATPY_CHECK(alias->x == 99);

    // Original handle `d` going out of scope first must not invalidate
    // `alias`, which independently keeps the object alive.
    Ref<Dog> alias2 = d->self_ref();
    { Ref<Dog> local = std::move(d); NATPY_CHECK(local->x == 99); }
    NATPY_CHECK(alias->x == 99);
    NATPY_CHECK(alias2->x == 99);

    std::cout << "test_self_ref_adoption: OK\n";
}

void test_nullable_ref_narrowing() {
    Ref<Dog> d = natpy_make_ref<Dog>(7);
    NullableRef<Dog> nd = d; // implicit Ref -> NullableRef
    NATPY_CHECK(!nd.is_none());
    NATPY_CHECK(static_cast<bool>(nd));

    Ref<Dog> narrowed = nd.unwrap();
    NATPY_CHECK(narrowed->x == 7);

    NullableRef<Dog> none;
    NATPY_CHECK(none.is_none());
    bool threw = natpy_test_raises<NullPointerException>([&] { none.unwrap(); });
    NATPY_CHECK(threw);

    // natpy_deref(): unwrap()'s checked, non-owning twin -- the same pointee and the same NullPointerException,
    // returned as a raw pointer.
    NATPY_CHECK(nd.natpy_deref() == d.operator->());
    NATPY_CHECK(nd.natpy_deref()->x == 7);
    NATPY_CHECK(nd.natpy_deref() == nd.unwrap().operator->());
    bool deref_threw = natpy_test_raises<NullPointerException>([&] { none.natpy_deref(); });
    NATPY_CHECK(deref_threw);
    // ... carrying unwrap()'s exact message.
    NullableRef<Exception> deref_exc = natpy_test_raised([&] { none.natpy_deref(); });
    NullableRef<Exception> unwrap_exc = natpy_test_raised([&] { none.unwrap(); });
    NATPY_CHECK(!deref_exc.is_none() && !unwrap_exc.is_none());
    NATPY_CHECK(deref_exc.unwrap()->message() == unwrap_exc.unwrap()->message());

    std::cout << "test_nullable_ref_narrowing: OK\n";
}

void test_boxing_and_unboxing() {
    Ref<object> boxed_int = natpy_box<int64_t>(7);
    NATPY_CHECK(natpy_unbox<int64_t>(boxed_int) == 7);

    bool threw = natpy_test_raises<ValueError>([&] { natpy_unbox<double>(boxed_int); });
    NATPY_CHECK(threw);

    std::cout << "test_boxing_and_unboxing: OK\n";
}

void test_string_content_equality() {
    Ref<StringStorage> s1 = natpy_make_ref<StringStorage>("hello");
    Ref<StringStorage> s2 = natpy_make_ref<StringStorage>("hello");
    Ref<StringStorage> s3 = natpy_make_ref<StringStorage>("world");

    // There is no `Ref<StringStorage> == Ref<StringStorage>` operator anymore
    // (real string equality lives in builtins::str's friend operator== /
    // PythonEquator's dunder dispatch, covered by the fixture battery) -- the
    // raw storage handle compares through its content accessors instead.
    NATPY_CHECK(s1->equals(*s2));        // content equal, different allocations
    NATPY_CHECK(s1->utf8() == s2->utf8());
    NATPY_CHECK(s1.operator->() != s2.operator->());
    NATPY_CHECK(!s1->equals(*s3));
    NATPY_CHECK(s1->equals(*s1));        // same object

    std::cout << "test_string_content_equality: OK\n";
}

// NullableRef<T> semantics on the raw StringStorage handle: None is tracked
// via is_none(); content is reached through .unwrap()->utf8() (the object.h
// mixed-nullability `==`/`!=` operators that `str | None` expressions need
// delegate to `Ref<T>`'s own operator==; the raw `Ref<StringStorage>` handle
// itself has none -- `str` is `Ref<builtins::str>`, whose friend operator==
// is exercised by the fixture battery).
void test_nullable_ref_mixed_equality() {
    Ref<StringStorage> hello = natpy_make_ref<StringStorage>("hello");
    NullableRef<StringStorage> maybe_hello = hello;                 // non-null
    NullableRef<StringStorage> none;                                 // null

    NATPY_CHECK(!maybe_hello.is_none());
    NATPY_CHECK(none.is_none());
    NATPY_CHECK(maybe_hello.unwrap()->utf8() == hello->utf8());
    NATPY_CHECK(hello->utf8() == maybe_hello.unwrap()->utf8());

    NullableRef<StringStorage> maybe_hello2 = natpy_make_ref<StringStorage>("hello");  // distinct allocation, same content
    NATPY_CHECK(maybe_hello2.unwrap()->utf8() == hello->utf8());

    Ref<StringStorage> world = natpy_make_ref<StringStorage>("world");
    NATPY_CHECK(maybe_hello.unwrap()->utf8() != world->utf8());
    NATPY_CHECK(world->utf8() != maybe_hello.unwrap()->utf8());

    std::cout << "test_nullable_ref_mixed_equality: OK\n";
}

// `list[T]`/`dict[K,V]`/`set[T]`/`frozenset[T]` are real, compiled-Python
// stdlib classes (natpy_stdlib/builtins.py), not hand-written RT C++ types,
// so this hand-written, RT-only unit-test binary (which compiles no Python
// source) cannot construct/exercise them directly -- their Python-visible
// behavior is covered by the compiled fixture battery instead (tests/cases/,
// via tests/harness/run_tests.py). What's left of the RT layer for
// lists/dicts/sets is the generic *storage* primitives
// (`NatPy::rt::ListStorage<T>`/`MapStorage<K,V>`/`SetStorage<T>`,
// collections.h) plus the shared index/slice helpers (slicing.h) -- these
// tests exercise those directly instead.
void test_list_storage_index_and_slicing() {
    ListStorage<int64_t> storage;
    storage.push_back(10);
    storage.push_back(20);
    storage.push_back(30);
    storage.push_back(40);
    storage.push_back(50);
    NATPY_CHECK(storage.size() == 5);

    NATPY_CHECK(natpy_normalize_and_check_index(0, storage.size()) == 0);
    NATPY_CHECK(natpy_normalize_and_check_index(-1, storage.size()) == 4);
    NATPY_CHECK(storage[natpy_normalize_and_check_index(-1, storage.size())] == 50);

    bool oob = natpy_test_raises<IndexError>([&] { natpy_normalize_and_check_index(99, storage.size()); });
    NATPY_CHECK(oob);

    // [1:3] -> [20, 30]
    NormalizedRange mid = natpy_normalize_slice(Slice(1, 3, std::nullopt), static_cast<int64_t>(storage.size()));
    NATPY_CHECK(mid.length == 2);
    NATPY_CHECK(storage[mid.start] == 20);

    // [::-1] -> [50, 40, 30, 20, 10] -- the case that exposed the
    // verbatim-doc natpy_normalize_slice bug (see slicing.h's DEVIATION note).
    NormalizedRange rev = natpy_normalize_slice(Slice(std::nullopt, std::nullopt, -1), static_cast<int64_t>(storage.size()));
    NATPY_CHECK(rev.length == 5);
    NATPY_CHECK(storage[rev.start] == 50);

    // slice step == 0 is a ValueError
    bool ve = natpy_test_raises<ValueError>(
        [&] { natpy_normalize_slice(Slice(std::nullopt, std::nullopt, 0), static_cast<int64_t>(storage.size())); });
    NATPY_CHECK(ve);

    int64_t sum = 0;
    for (int64_t v : storage) sum += v;
    NATPY_CHECK(sum == 150);

    std::cout << "test_list_storage_index_and_slicing: OK\n";
}

// `bytes % args` (strings.md §8): the shared percent engine in bytes mode -- numeric conversions, `%b`
// splicing a bytes-like operand, the bytes-specific rejections, and the str path left unchanged.
void test_percent_format_bytes() {
    auto type_error_text = [](auto&& fn) -> std::string {
        NullableRef<Exception> e = natpy_test_raised(fn);
        if (natpy_isa<TypeError>(e.operator->())) return e->message();
        if (natpy_isa<ValueError>(e.operator->())) return "ValueError: " + e->message();
        return "no error";
    };

    NATPY_CHECK(natpy_percent_format_bytes_tuple("%d-%d", int64_t{1}, int64_t{2}) == "1-2");
    NATPY_CHECK(natpy_percent_format_bytes_tuple("%5d|%-5d|%05d", int64_t{7}, int64_t{8}, int64_t{9}) ==
           "    7|8    |00009");
    NATPY_CHECK(natpy_percent_format_bytes_tuple("%c%c", int64_t{65}, int64_t{255}) == std::string("A\xff"));
    NATPY_CHECK(natpy_percent_format_bytes_tuple("100%%") == "100%");

    Ref<BytesStub> hello = natpy_make_ref<BytesStub>("hello");
    Ref<BytesStub> xy = natpy_make_ref<BytesStub>("xy");
    NATPY_CHECK(natpy_percent_format_bytes_tuple("[%b]", hello) == "[hello]");
    NATPY_CHECK(natpy_percent_format_bytes_tuple("%s/%b", hello, xy) == "hello/xy");
    NATPY_CHECK(natpy_percent_format_bytes_tuple("%8b|%-8b|%.2b", xy, xy, hello) == "      xy|xy      |he");
    NATPY_CHECK(natpy_percent_format_bytes_tuple("%c", natpy_make_ref<BytesStub>("z")) == "z");
    NATPY_CHECK(natpy_percent_format_bytes(std::string_view("[%b]"), std::make_tuple(hello)) == "[hello]");
    NATPY_CHECK(natpy_percent_format_bytes(std::string_view("[%b]"), hello) == "[hello]");

    // A non-bytes operand is named in the `%b` TypeError; `%c` names the length of a wrong-sized bytes.
    NATPY_CHECK(type_error_text([&] { natpy_percent_format_bytes_tuple("%b", int64_t{5}); }) ==
           "%b requires a bytes-like object, or an object that implements __bytes__, not 'int'");
    NATPY_CHECK(type_error_text([&] { natpy_percent_format_bytes_tuple("%b", nullptr); }) ==
           "%b requires a bytes-like object, or an object that implements __bytes__, not 'NoneType'");
    std::string c_error = type_error_text([&] { natpy_percent_format_bytes_tuple("%c", hello); });
    NATPY_CHECK(c_error.rfind("%c requires an integer in range(256) or a single byte, not a ", 0) == 0);
    NATPY_CHECK(c_error.find(" object of length 5") != std::string::npos);
    NATPY_CHECK(type_error_text([&] { natpy_percent_format_bytes_tuple("%d", int64_t{1}, int64_t{2}); }) ==
           "not all arguments converted during bytes formatting");
    NATPY_CHECK(type_error_text([&] { natpy_percent_format_bytes_tuple("%d %d", int64_t{1}); }) ==
           "not enough arguments for format string");
    NATPY_CHECK(type_error_text([&] { natpy_percent_format_bytes_tuple("%y", int64_t{1}); }) ==
           "ValueError: unsupported format character 'y' (0x79) at index 1");
    NATPY_CHECK(type_error_text([&] { natpy_percent_format_bytes_tuple("%"); }).find("incomplete format") !=
           std::string::npos);

    // `%(key)b` needs a mapping and bytes formatting provides none.
    NATPY_CHECK(type_error_text([&] { natpy_percent_format_bytes(std::string_view("%(k)b"), hello); }) ==
           "format requires a mapping");

    // The str engine is unchanged: `%b` is not a str conversion, and the usual ones still format.
    NATPY_CHECK(natpy_percent_format_tuple("%d|%x|%5.1f", int64_t{10}, int64_t{255}, 2.25) == "10|ff|  2.2");
    NATPY_CHECK(type_error_text([&] { natpy_percent_format_tuple("%b", hello); }) ==
           "ValueError: unsupported format character 'b' (0x62) at index 1");

    std::cout << "test_percent_format_bytes: OK\n";
}

void test_map_storage_get_set_content_hash() {
    MapStorage<int64_t, Ref<StringStorage>> d;
    Ref<StringStorage> v1 = natpy_make_ref<StringStorage>("one");
    d.insert_or_assign(1, v1);
    NATPY_CHECK(d.find(1)->second->utf8() == "one");
    NATPY_CHECK(d.size() == 1);
    NATPY_CHECK(d.find(999) == d.end());

    // String keys: `dict[str, V]`/`set[str]` keys are `Ref<builtins::str>`,
    // which hash/compare by content through PythonHasher/PythonEquator's
    // generic `Ref<T>` dunder dispatch (builtins::str has a real `__hash__`/
    // `__eq__`) -- covered by the fixture battery, e.g. fixtures using
    // `dict[str, ...]`/`set[str]` keys. The raw `Ref<StringStorage>` handle
    // now hashes by identity (generic `Ref<T>` fallback -- the former
    // string-content overload for it is gone), so this storage-level test
    // exercises the std::string-keyed shape (Overload D, the **kwargs form)
    // instead.
    MapStorage<std::string, int64_t> d2;
    d2.insert_or_assign("alpha", 5);
    NATPY_CHECK(d2.find("alpha")->second == 5);
    NATPY_CHECK(d2.find("beta") == d2.end());

    std::cout << "test_map_storage_get_set_content_hash: OK\n";
}

// Proves PythonHasher/PythonEquator's generic Ref<T> dispatch (collections.h)
// correctly prefers a compiled `__hash__`/`__eq__` when present (content
// semantics) and falls back to identity when absent -- the RT-level
// counterpart to the compiled fixture tests/cases/custom_hash_eq_dict_set.py.
void test_python_hasher_equator_dunder_dispatch() {
    PythonHasher hasher;
    PythonEquator equator;

    // Two distinct allocations with equal (x, y) must hash/compare equal --
    // content semantics via the compiled __hash__/__eq__, not identity.
    Ref<PointWithEq> p1 = natpy_make_ref<PointWithEq>(3, 4);
    Ref<PointWithEq> p2 = natpy_make_ref<PointWithEq>(3, 4);
    NATPY_CHECK(p1.operator->() != p2.operator->());
    NATPY_CHECK(hasher(p1) == hasher(p2));
    NATPY_CHECK(equator(p1, p2));

    Ref<PointWithEq> p3 = natpy_make_ref<PointWithEq>(5, 6);
    NATPY_CHECK(!equator(p1, p3));

    // MapStorage<Ref<PointWithEq>, int64_t> end-to-end: a lookup with a
    // fresh, distinct-identity, equal-content key must still find the entry.
    MapStorage<Ref<PointWithEq>, int64_t> pd;
    pd.insert_or_assign(p1, 42);
    NATPY_CHECK(pd.find(p2)->second == 42);
    NATPY_CHECK(pd.find(p3) == pd.end());

    // A class with no __hash__/__eq__ override still hashes/compares by
    // identity (no regression for the default case).
    Ref<PlainRef> a1 = natpy_make_ref<PlainRef>(7);
    Ref<PlainRef> a2 = natpy_make_ref<PlainRef>(7);
    NATPY_CHECK(!equator(a1, a2));           // distinct identity, same content -- not equal
    NATPY_CHECK(equator(a1, a1));            // same identity -- equal
    NATPY_CHECK(hasher(a1) == hasher(a1));   // hash is at least stable/repeatable per-identity

    // PythonEquator's tuple overload (e.g. `dict[K, V].items() -> list[
    // tuple[K, V]]`) must dispatch each element back through PythonEquator
    // itself, not rely on std::tuple's own built-in operator== -- a plain
    // Ref<T> (PlainRef here, no __eq__ override) has no operator== of its
    // own at all, so std::tuple<Ref<PlainRef>, int64_t>'s generated
    // operator== would fail to even compile (this can surface via
    // dict[SomeClass, V]'s items() forcing list<tuple<K, V>> to fully
    // instantiate, since dict<K, V> is polymorphic).
    std::tuple<Ref<PlainRef>, int64_t> t1{a1, 7};
    std::tuple<Ref<PlainRef>, int64_t> t2{a1, 7};   // same identity + same value -- equal
    std::tuple<Ref<PlainRef>, int64_t> t3{a2, 7};   // different identity -- not equal
    NATPY_CHECK(equator(t1, t2));
    NATPY_CHECK(!equator(t1, t3));

    std::tuple<Ref<PointWithEq>, int64_t> u1{p1, 1};
    std::tuple<Ref<PointWithEq>, int64_t> u2{p2, 1};  // distinct identity, content-equal Point -- equal
    std::tuple<Ref<PointWithEq>, int64_t> u3{p1, 2};  // same Point, different int -- not equal
    NATPY_CHECK(equator(u1, u2));
    NATPY_CHECK(!equator(u1, u3));

    // A base-declared `__eq__` compares siblings through the base: Dog(4 legs) == Cat(4 legs) when both
    // reach it as `object`, and differs from a sibling whose state differs or from an unrelated class.
    Ref<EqDog> dog = natpy_make_ref<EqDog>();
    Ref<EqCat> cat = natpy_make_ref<EqCat>();
    Ref<EqBird> bird = natpy_make_ref<EqBird>();
    Ref<object> dog_obj = Ref<object>(dog);
    Ref<object> cat_obj = Ref<object>(cat);
    Ref<object> bird_obj = Ref<object>(bird);
    NATPY_CHECK(natpy_dynamic_eq_of(dog.operator->(), cat_obj.operator->()));
    NATPY_CHECK(natpy_dynamic_eq_of(cat.operator->(), dog_obj.operator->()));
    NATPY_CHECK(!natpy_dynamic_eq_of(dog.operator->(), bird_obj.operator->()));
    NATPY_CHECK(!natpy_dynamic_eq_of(dog.operator->(), a1.operator->()));
    NATPY_CHECK(!natpy_dynamic_eq_of(dog.operator->(), nullptr));
    NATPY_CHECK(equator(dog_obj, cat_obj));
    NATPY_CHECK(!equator(dog_obj, bird_obj));

    std::cout << "test_python_hasher_equator_dunder_dispatch: OK\n";
}

void test_set_storage_add_remove_iterate() {
    SetStorage<int64_t> s;
#if defined(NATPY_RT_NO_GC)
    s.insert(1);
    s.insert(2);
    s.insert(2); // duplicate insert is a no-op
#else
    s.insert_or_assign(1, natpy_rt_detail::GcSetMarker{});
    s.insert_or_assign(2, natpy_rt_detail::GcSetMarker{});
    s.insert_or_assign(2, natpy_rt_detail::GcSetMarker{});
#endif
    NATPY_CHECK(s.size() == 2);
    NATPY_CHECK(s.find(1) != s.end());
    NATPY_CHECK(s.find(2) != s.end());
    NATPY_CHECK(s.find(3) == s.end());

    s.erase(1);
    NATPY_CHECK(s.find(1) == s.end());
    NATPY_CHECK(s.size() == 1);

    int64_t sum = 0;
    for (auto it = natpy_set_storage_begin(s); it != natpy_set_storage_end(s); ++it) sum += *it;
    NATPY_CHECK(sum == 2);

    std::cout << "test_set_storage_add_remove_iterate: OK\n";
}

void test_byte_storage_index_and_iterate() {
    // bytes/bytearray (docs/02-runtime-library/collections.md §8) are real
    // stdlib classes (natpy_stdlib/builtins.py's `bytearray`/`bytes`,
    // bridging via the class-body `__emit_cpp__` mechanism, cpp-glue.md).
    // What's testable at this raw RT level is the generic storage primitive
    // they're built on, `ListStorage<uint8_t>` (this header's own generic
    // alias, instantiated at `uint8_t`) -- mirrors
    // `test_list_storage_index_and_slicing`'s "test the primitive, not the
    // stdlib class" approach.
    ListStorage<uint8_t> storage;
    storage.push_back(0x01);
    storage.push_back(0x02);
    storage.push_back(0x03);
    NATPY_CHECK(storage.size() == 3);

    NATPY_CHECK(natpy_normalize_and_check_index(0, storage.size()) == 0);
    NATPY_CHECK(natpy_normalize_and_check_index(-1, storage.size()) == 2);
    NATPY_CHECK(storage[natpy_normalize_and_check_index(-1, storage.size())] == 0x03);

    storage[natpy_normalize_and_check_index(1, storage.size())] = 0xFF;
    NATPY_CHECK(storage[1] == 0xFF);

    bool oob_get = natpy_test_raises<IndexError>([&] { natpy_normalize_and_check_index(99, storage.size()); });
    NATPY_CHECK(oob_get);

    unsigned sum = 0;
    for (uint8_t byte : storage) sum += byte;
    NATPY_CHECK(sum == (0x01 + 0xFF + 0x03));

    std::cout << "test_byte_storage_index_and_iterate: OK\n";
}

void test_utf8_codepoint_helpers() {
    // "café" = c(1) a(1) f(1) é(2 bytes, U+00E9 = 0xC3 0xA9) -- 4 codepoints,
    // 5 bytes. This is exactly the case that exposed the byte-vs-codepoint
    // gap: a byte-oriented length() would report 5, not CPython's 4.
    std::string cafe = "caf\xC3\xA9"; // "café" UTF-8
    NATPY_CHECK(utf8_codepoint_count(cafe) == 4);
    NATPY_CHECK(cafe.size() == 5);

    // Byte offsets of each codepoint start: c=0, a=1, f=2, é=3 (2 bytes), and
    // n==count (one past the last codepoint) returns size() (end sentinel).
    NATPY_CHECK(utf8_codepoint_byte_offset(cafe, 0) == 0);
    NATPY_CHECK(utf8_codepoint_byte_offset(cafe, 1) == 1);
    NATPY_CHECK(utf8_codepoint_byte_offset(cafe, 2) == 2);
    NATPY_CHECK(utf8_codepoint_byte_offset(cafe, 3) == 3);
    NATPY_CHECK(utf8_codepoint_byte_offset(cafe, 4) == cafe.size());

    // Pure ASCII degenerates to byte-per-char: codepoint count == byte count,
    // and offset(n) == n for every n.
    std::string ascii = "hello";
    NATPY_CHECK(utf8_codepoint_count(ascii) == ascii.size());
    for (size_t i = 0; i <= ascii.size(); ++i) {
        NATPY_CHECK(utf8_codepoint_byte_offset(ascii, i) == i);
    }

    // StringStorage::length()/getitem_storage() route through the same helpers.
    Ref<StringStorage> cafe_str = natpy_make_ref<StringStorage>(cafe);
    NATPY_CHECK(cafe_str->length() == 4);
    NATPY_CHECK(cafe_str->getitem_storage(int64_t{3}).view() == "\xC3\xA9"); // "é"
    NATPY_CHECK(cafe_str->getitem_storage(int64_t{-1}).view() == "\xC3\xA9"); // negative index

    // getitem_storage(slice): [1:] -> "afé" (3 codepoints, 4 bytes)
    StringStorage tail = cafe_str->getitem_storage(Slice(1, std::nullopt, std::nullopt));
    NATPY_CHECK(tail.length() == 3);
    NATPY_CHECK(tail.view() == "af\xC3\xA9");

    std::cout << "test_utf8_codepoint_helpers: OK\n";
}

// Gap-fill for test_utf8_codepoint_helpers above: that test only exercises an
// open-ended [1:] slice. Round this out with an explicit stop, a step, and a
// negative-step (reverse) slice, all over the same multi-byte "café" string,
// confirming codepoint-aware (not byte-aware) slicing throughout. The raw
// StringStorage primitive carries no iterator of its own -- per-codepoint
// iteration is builtins::str's CharIterator, covered by
// tests/cases/strings_unicode.py.
void test_string_slicing_with_step_and_bounds() {
    std::string cafe = "caf\xC3\xA9"; // "café", 4 codepoints, 5 bytes
    Ref<StringStorage> cafe_str = natpy_make_ref<StringStorage>(cafe);

    // [1:3] -> "af" (2 codepoints, explicit start+stop, no step)
    StringStorage mid = cafe_str->getitem_storage(Slice(1, 3, std::nullopt));
    NATPY_CHECK(mid.length() == 2);
    NATPY_CHECK(mid.view() == "af");

    // [::2] -> "cf" (every other codepoint: c, f -- skips a, é)
    StringStorage stepped = cafe_str->getitem_storage(Slice(std::nullopt, std::nullopt, 2));
    NATPY_CHECK(stepped.length() == 2);
    NATPY_CHECK(stepped.view() == "cf");

    // [::-1] -> "éfac" reversed codepoint-wise, not byte-reversed (a
    // byte-reversal would corrupt "é"'s 2-byte encoding).
    StringStorage reversed = cafe_str->getitem_storage(Slice(std::nullopt, std::nullopt, -1));
    NATPY_CHECK(reversed.length() == 4);
    NATPY_CHECK(reversed.view() == "\xC3\xA9""fac"); // "éfac"

    std::cout << "test_string_slicing_with_step_and_bounds: OK\n";
}

// Exercises the ASCII fast path added to getitem_storage (both the int64_t
// index overload and the Slice overload) alongside the general non-ASCII
// path, to pin down the is_ascii() == (ncodepoints_ == nbytes()) boundary:
// a pure-ASCII string takes the fast path, and a string that is ASCII
// except for exactly one multi-byte codepoint must still take the general
// (decode-walk) path and produce the same result as before this
// optimization existed.
void test_string_getitem_ascii_fast_path() {
    std::string ascii = "hello world";
    Ref<StringStorage> ascii_str = natpy_make_ref<StringStorage>(ascii);
    NATPY_CHECK(ascii_str->is_ascii());
    NATPY_CHECK(ascii_str->length() == ascii.size());

    // Positive and negative index, ASCII fast path.
    NATPY_CHECK(ascii_str->getitem_storage(int64_t{0}).view() == "h");
    NATPY_CHECK(ascii_str->getitem_storage(int64_t{6}).view() == "w");
    NATPY_CHECK(ascii_str->getitem_storage(int64_t{-1}).view() == "d");

    // Slice: forward, stepped, and negative-step (reverse), ASCII fast path.
    StringStorage fwd = ascii_str->getitem_storage(Slice(0, 5, std::nullopt));
    NATPY_CHECK(fwd.view() == "hello");

    StringStorage stepped = ascii_str->getitem_storage(Slice(std::nullopt, std::nullopt, 2));
    NATPY_CHECK(stepped.view() == "hlowrd");

    StringStorage reversed = ascii_str->getitem_storage(Slice(std::nullopt, std::nullopt, -1));
    NATPY_CHECK(reversed.view() == "dlrow olleh");

    // Out-of-range index still raises, same as the general path.
    bool threw = false;
    try {
        ascii_str->getitem_storage(int64_t{100});
    } catch (...) {
        threw = true;
    }
    NATPY_CHECK(threw);

    // A string that is ASCII except for one trailing multi-byte codepoint
    // must NOT take the fast path: ncodepoints_ (6) != nbytes() (7) since
    // "e"+combining-free "é" (0xC3 0xA9) is 2 bytes for 1 codepoint.
    std::string mixed = "hello\xC3\xA9"; // "helloé", 6 codepoints, 7 bytes
    Ref<StringStorage> mixed_str = natpy_make_ref<StringStorage>(mixed);
    NATPY_CHECK(!mixed_str->is_ascii());
    NATPY_CHECK(mixed_str->length() == 6);
    NATPY_CHECK(mixed_str->getitem_storage(int64_t{5}).view() == "\xC3\xA9"); // "é"
    NATPY_CHECK(mixed_str->getitem_storage(int64_t{-1}).view() == "\xC3\xA9");

    StringStorage mixed_slice = mixed_str->getitem_storage(Slice(3, std::nullopt, std::nullopt));
    NATPY_CHECK(mixed_slice.length() == 3);
    NATPY_CHECK(mixed_slice.view() == "lo\xC3\xA9"); // "loé"

    StringStorage mixed_reversed =
        mixed_str->getitem_storage(Slice(std::nullopt, std::nullopt, -1));
    NATPY_CHECK(mixed_reversed.length() == 6);
    NATPY_CHECK(mixed_reversed.view() == "\xC3\xA9""olleh"); // "éolleh"

    std::cout << "test_string_getitem_ascii_fast_path: OK\n";
}

// Everything below exercises detail/variance.h's `NatPy::rt::natpy_variance_convert`
// (generic-variance.md §6) directly -- the recursive dispatcher is a pure
// compile-time-selected function template with no compiler/codegen
// dependency, so it is fully testable here ahead of the checker/codegen
// phases that drive it from generated C++.

// Identity: TTo == TFrom is a plain pass-through, no new object.
void test_variance_convert_identity() {
    Ref<Animal> a = natpy_make_ref<Animal>();
    Ref<Animal> a2 = natpy_variance_convert<Ref<Animal>>(a);
    NATPY_CHECK(a2.operator->() == a.operator->());

    NullableRef<Animal> na = a;
    NullableRef<Animal> na2 = natpy_variance_convert<NullableRef<Animal>>(na);
    NATPY_CHECK(na2.operator->() == a.operator->());

    std::cout << "test_variance_convert_identity: OK\n";
}

// Reference upcast: Ref<Derived> -> Ref<Base> via std::is_constructible_v,
// the same shape a covariant slot's element conversion realizes.
void test_variance_convert_upcast() {
    Ref<Cat> c = natpy_make_ref<Cat>();
    Ref<Animal> a = natpy_variance_convert<Ref<Animal>>(c);
    NATPY_CHECK(a.operator->() == c.operator->());
    NATPY_CHECK(a->legs == 4);

    std::cout << "test_variance_convert_upcast: OK\n";
}

// Nullable lift: Ref<T> -> NullableRef<T>, and combined with an upcast,
// Ref<Derived> -> NullableRef<Base>. The reverse (NullableRef<T> -> Ref<T>,
// an unsound narrowing) has no branch anywhere in variance.h and so simply
// does not compile -- not exercised here since it must be a compile error,
// not a runtime assertion.
void test_variance_convert_nullable_lift() {
    Ref<Animal> a = natpy_make_ref<Animal>();
    NullableRef<Animal> na = natpy_variance_convert<NullableRef<Animal>>(a);
    NATPY_CHECK(!na.is_none());
    NATPY_CHECK(na.operator->() == a.operator->());

    Ref<Cat> c = natpy_make_ref<Cat>();
    NullableRef<Animal> nc = natpy_variance_convert<NullableRef<Animal>>(c);
    NATPY_CHECK(!nc.is_none());
    NATPY_CHECK(nc.operator->() == c.operator->());

    std::cout << "test_variance_convert_nullable_lift: OK\n";
}

// std::optional<V> -> NullableRef<object>: nullopt maps to None, a present
// value is boxed on demand (never eagerly).
void test_variance_convert_optional_to_nullable_object() {
    std::optional<int64_t> empty;
    NullableRef<object> none_obj = natpy_variance_convert<NullableRef<object>>(empty);
    NATPY_CHECK(none_obj.is_none());

    std::optional<int64_t> present = 42;
    NullableRef<object> some_obj = natpy_variance_convert<NullableRef<object>>(present);
    NATPY_CHECK(!some_obj.is_none());
    NATPY_CHECK(natpy_unbox<int64_t>(some_obj.unwrap()) == 42);

    std::cout << "test_variance_convert_optional_to_nullable_object: OK\n";
}

// A plain value (a primitive here) erased into an `object`-typed slot:
// boxed on demand via `natpy_box<T>`, recoverable with `natpy_unbox<T>`.
void test_variance_convert_box_to_object() {
    int64_t v = 7;
    Ref<object> boxed = natpy_variance_convert<Ref<object>>(v);
    NATPY_CHECK(natpy_unbox<int64_t>(boxed) == 7);

    double d = 3.5;
    NullableRef<object> boxed_nullable = natpy_variance_convert<NullableRef<object>>(d);
    NATPY_CHECK(!boxed_nullable.is_none());
    NATPY_CHECK(natpy_unbox<double>(boxed_nullable.unwrap()) == 3.5);

    std::cout << "test_variance_convert_box_to_object: OK\n";
}

// std::tuple: element-by-element recursive conversion, including a nested
// tuple element and a boxed element alongside an upcast element in the same
// tuple.
void test_variance_convert_tuple_elementwise() {
    Ref<Cat> c = natpy_make_ref<Cat>();
    std::tuple<Ref<Cat>, int64_t> src(c, int64_t{9});
    std::tuple<Ref<Animal>, Ref<object>> dst =
        natpy_variance_convert<std::tuple<Ref<Animal>, Ref<object>>>(src);
    NATPY_CHECK(std::get<0>(dst).operator->() == c.operator->());
    NATPY_CHECK(natpy_unbox<int64_t>(std::get<1>(dst)) == 9);

    // Nested tuple element.
    std::tuple<std::tuple<Ref<Cat>>> nested_src{std::tuple<Ref<Cat>>(c)};
    std::tuple<std::tuple<Ref<Animal>>> nested_dst =
        natpy_variance_convert<std::tuple<std::tuple<Ref<Animal>>>>(nested_src);
    NATPY_CHECK(std::get<0>(std::get<0>(nested_dst)).operator->() == c.operator->());

    std::cout << "test_variance_convert_tuple_elementwise: OK\n";
}

// The generic "view" dispatch hook: a fake variant generic `FakeGeneric<T>`
// specializes `natpy_variance_traits` (below) the way a real synthesized
// `G__variance_view` will (generic-variance.md §6, emit_header.cpp, a later
// phase) -- proves `natpy_variance_convert` detects the specialization and routes
// through it instead of falling through to `static_assert`, and that the
// resulting view's own forwarding method (itself calling back into
// `natpy_variance_convert`) produces the converted element.
void test_variance_convert_view_dispatch() {
    Ref<Cat> c = natpy_make_ref<Cat>();
    Ref<FakeGeneric<Ref<Cat>>> fg = natpy_make_ref<FakeGeneric<Ref<Cat>>>(c);

    Ref<FakeGeneric<Ref<Animal>>> view = natpy_variance_convert<Ref<FakeGeneric<Ref<Animal>>>>(fg);
    Ref<Animal> got = view->get();
    NATPY_CHECK(got.operator->() == c.operator->());

    std::cout << "test_variance_convert_view_dispatch: OK\n";
}

// NullableRef<G<From>> -> NullableRef<G<To>> (#13): both the null and
// non-null branches of the new nullable-to-nullable case, routed through
// the same FakeGeneric view dispatch as test_variance_convert_view_dispatch
// above -- proving a nullable-to-nullable *view* conversion (not just a
// plain nullable upcast) is realized, which is exactly the shape a checker-
// licensed `Producer[Cat] | None -> Producer[Animal] | None` coercion needs.
void test_variance_convert_nullable_view_dispatch() {
    Ref<Cat> c = natpy_make_ref<Cat>();
    NullableRef<FakeGeneric<Ref<Cat>>> present = natpy_make_ref<FakeGeneric<Ref<Cat>>>(c);

    NullableRef<FakeGeneric<Ref<Animal>>> view =
        natpy_variance_convert<NullableRef<FakeGeneric<Ref<Animal>>>>(present);
    NATPY_CHECK(!view.is_none());
    Ref<Animal> got = view.unwrap()->get();
    NATPY_CHECK(got.operator->() == c.operator->());

    NullableRef<FakeGeneric<Ref<Cat>>> absent;
    NullableRef<FakeGeneric<Ref<Animal>>> none_view =
        natpy_variance_convert<NullableRef<FakeGeneric<Ref<Animal>>>>(absent);
    NATPY_CHECK(none_view.is_none());

    std::cout << "test_variance_convert_nullable_view_dispatch: OK\n";
}

// std::function conversion cases (#12), dispatched before natpy_variance_convert's
// generic std::is_constructible_v branch (variance.h's function-case
// comment explains why that ordering matters).

void test_variance_convert_function_identity() {
    std::function<int64_t(int64_t)> fn = [](int64_t x) { return x + 1; };
    std::function<int64_t(int64_t)> fn2 = natpy_variance_convert<std::function<int64_t(int64_t)>>(fn);
    NATPY_CHECK(fn2(41) == 42);
    std::cout << "test_variance_convert_function_identity: OK\n";
}

// A parameter is a contravariant position: a function that accepts the
// wider Ref<Animal> is a sound stand-in for one declared to accept the
// narrower Ref<Cat>, since every caller of the converted function only ever
// hands it a Cat, which upcasts cleanly into what the real callable expects.
void test_variance_convert_function_arg_upcast() {
    int64_t seen_legs = 0;
    std::function<void(Ref<Animal>)> accepts_animal = [&](Ref<Animal> a) { seen_legs = a->legs; };
    std::function<void(Ref<Cat>)> accepts_cat = natpy_variance_convert<std::function<void(Ref<Cat>)>>(accepts_animal);
    accepts_cat(natpy_make_ref<Cat>());
    NATPY_CHECK(seen_legs == 4);
    std::cout << "test_variance_convert_function_arg_upcast: OK\n";
}

// A parameter that needs boxing on the way down to the real callable --
// the `each(f: Callable[[T], None])` shape from a `Producer[object] ->
// Producer[int]` coercion (generic-variance.md §6).
void test_variance_convert_function_arg_boxing() {
    int64_t seen = 0;
    std::function<void(Ref<object>)> accepts_object = [&](Ref<object> o) { seen = natpy_unbox<int64_t>(o); };
    std::function<void(int64_t)> accepts_int = natpy_variance_convert<std::function<void(int64_t)>>(accepts_object);
    accepts_int(99);
    NATPY_CHECK(seen == 99);
    std::cout << "test_variance_convert_function_arg_boxing: OK\n";
}

// A return value is a covariant position: a function returning the
// narrower Ref<Cat> is a sound stand-in for one declared to return the
// wider Ref<Animal>.
void test_variance_convert_function_return_upcast() {
    std::function<Ref<Cat>()> returns_cat = [] { return natpy_make_ref<Cat>(); };
    std::function<Ref<Animal>()> returns_animal = natpy_variance_convert<std::function<Ref<Animal>()>>(returns_cat);
    NATPY_CHECK(returns_animal()->legs == 4);
    std::cout << "test_variance_convert_function_return_upcast: OK\n";
}

// A return-of-nullable: the converted function's return type lifts the real
// callable's non-null result into NullableRef.
void test_variance_convert_function_return_nullable() {
    std::function<Ref<Animal>()> returns_animal = [] { return natpy_make_ref<Animal>(2); };
    std::function<NullableRef<Animal>()> returns_nullable =
        natpy_variance_convert<std::function<NullableRef<Animal>()>>(returns_animal);
    NullableRef<Animal> got = returns_nullable();
    NATPY_CHECK(!got.is_none());
    NATPY_CHECK(got.unwrap()->legs == 2);
    std::cout << "test_variance_convert_function_return_nullable: OK\n";
}

// A nested function: the outer conversion recurses into natpy_variance_convert
// for the whole inner std::function value (itself a covariant return
// position), which dispatches back into the function case a second time
// for the inner signature.
void test_variance_convert_function_nested() {
    std::function<std::function<Ref<Cat>()>()> outer = [] {
        return std::function<Ref<Cat>()>([] { return natpy_make_ref<Cat>(); });
    };
    std::function<std::function<Ref<Animal>()>()> converted =
        natpy_variance_convert<std::function<std::function<Ref<Animal>()>()>>(outer);
    std::function<Ref<Animal>()> inner = converted();
    NATPY_CHECK(inner()->legs == 4);
    std::cout << "test_variance_convert_function_nested: OK\n";
}

// Generator close protocol (generator.h): a generator suspended in a protected yield is resumed with
// GeneratorExitSignal on destruction; unprotected, never-started and finished ones are not resumed.
int g_close_log = 0;

GeneratorImpl<int> closable_gen(bool protect) {
    struct Guard {
        ~Guard() { g_close_log += 1; }
    } guard;
    try {
        if (protect) {
            co_yield natpy_protected_yield(1);
        } else {
            co_yield 1;
        }
        co_yield 2;
    } catch (...) {
        g_close_log += 10;
        throw;
    }
}

GeneratorImpl<int> ignoring_gen() {
    bool caught = false;
    try {
        co_yield natpy_protected_yield(1);
    } catch (...) {
        caught = true;
    }
    if (caught) co_yield 2;
}

void test_generator_close_protocol() {
    g_close_log = 0;
    {
        GeneratorImpl<int> g = closable_gen(true);
        auto it = g.begin();
        NATPY_CHECK(*it == 1);
    }
    NATPY_CHECK(g_close_log == 11);

    g_close_log = 0;
    {
        GeneratorImpl<int> g = closable_gen(false);
        auto it = g.begin();
        NATPY_CHECK(*it == 1);
    }
    NATPY_CHECK(g_close_log == 1);

    g_close_log = 0;
    { GeneratorImpl<int> g = closable_gen(true); }
    NATPY_CHECK(g_close_log == 0);

    g_close_log = 0;
    {
        GeneratorImpl<int> g = closable_gen(true);
        for (int v : g) {
            (void)v;
        }
    }
    NATPY_CHECK(g_close_log == 1);

    g_close_log = 0;
    {
        GeneratorImpl<int> g = closable_gen(true);
        auto it = g.begin();
        GeneratorImpl<int> h = closable_gen(true);
        auto it2 = h.begin();
        g = std::move(h);
    }
    NATPY_CHECK(g_close_log == 22);

    { GeneratorImpl<int> g = ignoring_gen(); auto it = g.begin(); }
    std::cout << "test_generator_close_protocol: OK\n";
}

} // namespace

int main() {
    // One process lifecycle, as a generated main() runs it: shutdown stops the collector before exit.
    NatPy::rt::natpy_rt_process_init(0, nullptr);
    test_object_and_ref_lifecycle();
    test_ref_move_assignment();
    test_moved_handles_convert();
    test_borrow_to_owned();
    test_self_ref_adoption();
    test_nullable_ref_narrowing();
    test_boxing_and_unboxing();
    test_string_content_equality();
    test_nullable_ref_mixed_equality();
    test_list_storage_index_and_slicing();
    test_map_storage_get_set_content_hash();
    test_python_hasher_equator_dunder_dispatch();
    test_percent_format_bytes();
    test_set_storage_add_remove_iterate();
    test_byte_storage_index_and_iterate();
    test_utf8_codepoint_helpers();
    test_string_slicing_with_step_and_bounds();
    test_string_getitem_ascii_fast_path();
    test_variance_convert_identity();
    test_variance_convert_upcast();
    test_variance_convert_nullable_lift();
    test_variance_convert_optional_to_nullable_object();
    test_variance_convert_box_to_object();
    test_variance_convert_tuple_elementwise();
    test_variance_convert_view_dispatch();
    test_variance_convert_nullable_view_dispatch();
    test_variance_convert_function_identity();
    test_variance_convert_function_arg_upcast();
    test_variance_convert_function_arg_boxing();
    test_variance_convert_function_return_upcast();
    test_variance_convert_function_return_nullable();
    test_variance_convert_function_nested();
    test_generator_close_protocol();

    NatPy::rt::natpy_rt_process_shutdown();
    return natpy::test::finish("runtime_tests");
}
