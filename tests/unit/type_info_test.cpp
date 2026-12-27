// Unit tests of NTI (runtime/include/natpy_rt/type_info.h, docs/01-type-system/runtime-type-info.md): primary-chain
// and secondary-table lookups give the exact subobject C++ would, through diamonds, deep chains, colliding slots,
// variance views and run-time targets, and a type binds once under concurrent first use. Built once per memory
// backend, with tests/unit/rt_state_tu.cpp as the state's owner.
#include <atomic>
#include <chrono>
#include <thread>
#include <tuple>
#include <vector>

#include "natpy_rt/natpy.h"
#include "test_check.h"

namespace type_info_test {

using NatPy::rt::natpy_type_hash;
using NatPy::rt::natpy_type_list;
using NatPy::rt::object;

#define TI_STATELESS(Name)                                                          \
    NATPY_RT_TYPE_SELF(Name)                                                        \
    static constexpr uint64_t natpy_type_id = natpy_type_hash("type_info_test." #Name); \
    static constexpr bool natpy_primary = false;
#define TI_PRIMARY(Name)                                                           \
    NATPY_RT_TYPE_INFO(Name)                                                        \
    static constexpr uint64_t natpy_type_id = natpy_type_hash("type_info_test." #Name); \
    static constexpr bool natpy_primary = true;

class I1 : public virtual object {
public:
    TI_STATELESS(I1)
    virtual int f1() = 0;
};
class I2 : public virtual object {
public:
    TI_STATELESS(I2)
    virtual int f2() = 0;
};
class I3 : public virtual I1 {
public:
    TI_STATELESS(I3)
    using natpy_bases = natpy_type_list<I1>;
    virtual int f3() = 0;
};
class Unrelated : public virtual object {
public:
    TI_STATELESS(Unrelated)
};

class A : public virtual object, public virtual I1 {
public:
    TI_PRIMARY(A)
    using natpy_bases = natpy_type_list<I1>;
    int a = 1;
    int f1() override { return 10 + a; }
};

class B : public A, public virtual I2, public virtual I3 {
public:
    TI_PRIMARY(B)
    using natpy_bases = natpy_type_list<A, I2, I3>;
    int b = 2;
    int f2() override { return 20 + b; }
    int f3() override { return 30; }
};

class Other : public virtual object {
public:
    TI_PRIMARY(Other)
    int o = 0;
};

// A field-less mixin with a concrete method: stateless, so it sits in the secondary table.
class Mixin : public virtual object {
public:
    NATPY_RT_TYPE_INFO(Mixin)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("type_info_test.Mixin");
    static constexpr bool natpy_primary = false;
    int hello() { return 7; }
};

class C : public virtual Mixin, public B {
public:
    TI_PRIMARY(C)
    using natpy_bases = natpy_type_list<Mixin, B>;
    double c = 3.0;
};

// Three interfaces sharing secondary slot 5.
#define TI_SLOT5(Name, k)                                         \
    class Name : public virtual object {                          \
    public:                                                       \
        NATPY_RT_TYPE_SELF(Name)                                  \
        static constexpr uint64_t natpy_type_id = (k << 8) | 5;   \
        static constexpr bool natpy_primary = false;             \
        int pad_##Name = 0;                                       \
    };
TI_SLOT5(S1, 1)
TI_SLOT5(S2, 2)
TI_SLOT5(S3, 3)
TI_SLOT5(S4, 4)

class Colliding : public virtual S1, public virtual S2, public virtual S3 {
public:
    TI_PRIMARY(Colliding)
    using natpy_bases = natpy_type_list<S1, S2, S3>;
    int x = 0;
};

// A primary chain deeper than the inline display.
#define TI_LEVEL(Name, Base)                      \
    class Name : public Base {                    \
    public:                                       \
        TI_PRIMARY(Name)                         \
        using natpy_bases = natpy_type_list<Base>; \
        int v_##Name = 0;                         \
    };
TI_LEVEL(L1, A)
TI_LEVEL(L2, L1)
TI_LEVEL(L3, L2)
TI_LEVEL(L4, L3)
TI_LEVEL(L5, L4)
TI_LEVEL(L6, L5)
TI_LEVEL(L7, L6)
TI_LEVEL(L8, L7)
TI_LEVEL(L9, L8)
TI_LEVEL(L10, L9)

// A variance view: every lookup on it answers for its target.
class View : public virtual object {
public:
    NATPY_RT_TYPE_INFO(View)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("type_info_test.View");
    static constexpr bool natpy_primary = true;
    static constexpr uint32_t natpy_type_flags = NatPy::rt::NATPY_TI_VIEW;
    object* target = nullptr;
    object* __natpy_view_target__() override { return target; }
};

// A stateless type over a primary base (a mixin's class descriptor over `type`): its chain is its base's.
class OverA : public virtual A {
public:
    TI_STATELESS(OverA)
    using natpy_bases = natpy_type_list<A>;
};
class BelowOverA : public virtual OverA {
public:
    TI_PRIMARY(BelowOverA)
    using natpy_bases = natpy_type_list<OverA>;
    int below = 0;
};

// Only ever bound by the concurrent test.
class Fresh : public virtual object, public virtual I2 {
public:
    TI_PRIMARY(Fresh)
    using natpy_bases = natpy_type_list<I2>;
    int f2() override { return 0; }
};

}  // namespace type_info_test

namespace {

using namespace type_info_test;
using NatPy::rt::natpy_exact_is;
using NatPy::rt::natpy_isa;
using NatPy::rt::natpy_try_cast;
using NatPy::rt::natpy_type_id_v;
using NatPy::rt::natpy_type_info;

template <class T>
object* as_object(T* p) {
    return static_cast<object*>(p);
}

void test_primary_and_secondary_lookups_match_cpp_casts() {
    B b;
    object* o = as_object(&b);
    NATPY_CHECK(natpy_try_cast<B>(o) == &b);
    NATPY_CHECK(natpy_try_cast<A>(o) == static_cast<A*>(&b));
    NATPY_CHECK(natpy_try_cast<object>(o) == o);
    NATPY_CHECK(natpy_try_cast<I1>(o) == static_cast<I1*>(&b));
    NATPY_CHECK(natpy_try_cast<I2>(o) == static_cast<I2*>(&b));
    NATPY_CHECK(natpy_try_cast<I3>(o) == static_cast<I3*>(&b));
    NATPY_CHECK_EQ(natpy_try_cast<I2>(o)->f2(), 22);
    NATPY_CHECK_EQ(natpy_try_cast<I1>(o)->f1(), 11);
    NATPY_CHECK(natpy_try_cast<Other>(o) == nullptr);
    NATPY_CHECK(natpy_try_cast<Unrelated>(o) == nullptr);
    NATPY_CHECK(natpy_try_cast<C>(o) == nullptr);
    // From a non-`object` static type, and a const one.
    I2* via_iface = &b;
    NATPY_CHECK(natpy_try_cast<B>(via_iface) == &b);
    const A* via_const = &b;
    NATPY_CHECK(natpy_try_cast<I3>(via_const) == static_cast<I3*>(&b));
    NATPY_CHECK(natpy_try_cast<A>(static_cast<object*>(nullptr)) == nullptr);

    A a;
    NATPY_CHECK(natpy_isa<A>(as_object(&a)));
    NATPY_CHECK(!natpy_isa<B>(as_object(&a)));
    NATPY_CHECK(!natpy_isa<I2>(as_object(&a)));
    NATPY_CHECK(natpy_isa<I1>(as_object(&a)));
}

void test_stateless_mixin_and_exact_type() {
    C c;
    object* o = as_object(&c);
    NATPY_CHECK(natpy_try_cast<Mixin>(o) == static_cast<Mixin*>(&c));
    NATPY_CHECK_EQ(natpy_try_cast<Mixin>(o)->hello(), 7);
    NATPY_CHECK(natpy_try_cast<B>(o) == static_cast<B*>(&c));
    NATPY_CHECK(natpy_try_cast<I3>(o) == static_cast<I3*>(&c));
    NATPY_CHECK(natpy_exact_is<C>(o));
    NATPY_CHECK(!natpy_exact_is<B>(o));
    Mixin m;
    NATPY_CHECK(natpy_try_cast<Mixin>(as_object(&m)) == &m);
    NATPY_CHECK(!natpy_isa<A>(as_object(&m)));
    NATPY_CHECK_EQ(int(natpy_type_info<C>()->depth()), 3);
}

void test_colliding_slots() {
    Colliding k;
    object* o = as_object(&k);
    NATPY_CHECK(natpy_try_cast<S1>(o) == static_cast<S1*>(&k));
    NATPY_CHECK(natpy_try_cast<S2>(o) == static_cast<S2*>(&k));
    NATPY_CHECK(natpy_try_cast<S3>(o) == static_cast<S3*>(&k));
    NATPY_CHECK(natpy_try_cast<S4>(o) == nullptr);
    NATPY_CHECK(natpy_type_info<Colliding>()->collision_bitmap == (uint64_t{1} << 5));
    NATPY_CHECK_EQ(int(natpy_type_info<Colliding>()->n_secondary), 3);
}

void test_deep_primary_chain() {
    L10 deep;
    object* o = as_object(&deep);
    NATPY_CHECK(natpy_try_cast<L10>(o) == &deep);
    NATPY_CHECK(natpy_try_cast<L9>(o) == static_cast<L9*>(&deep));
    NATPY_CHECK(natpy_try_cast<L7>(o) == static_cast<L7*>(&deep));
    NATPY_CHECK(natpy_try_cast<L3>(o) == static_cast<L3*>(&deep));
    NATPY_CHECK(natpy_try_cast<A>(o) == static_cast<A*>(&deep));
    NATPY_CHECK(natpy_try_cast<I1>(o) == static_cast<I1*>(&deep));
    L8 shallow;
    NATPY_CHECK(natpy_try_cast<L9>(as_object(&shallow)) == nullptr);
    NATPY_CHECK(natpy_try_cast<L10>(as_object(&shallow)) == nullptr);
    NATPY_CHECK(natpy_try_cast<L8>(as_object(&shallow)) == &shallow);
}

void test_views_and_dynamic_targets() {
    B target;
    View v;
    v.target = as_object(&target);
    object* o = as_object(&v);
    // A view answers only for the object it shows, never for its own class.
    NATPY_CHECK(natpy_try_cast<View>(o) == nullptr);
    NATPY_CHECK(natpy_try_cast<B>(o) == &target);
    NATPY_CHECK(natpy_try_cast<I2>(o) == static_cast<I2*>(&target));
    NATPY_CHECK(natpy_exact_is<B>(o));
    NATPY_CHECK(NatPy::rt::natpy_exact_type_info(o)->id == natpy_type_id_v<B>);

    NATPY_CHECK(NatPy::rt::natpy_try_cast_dynamic(as_object(&target), natpy_type_info<A>()) == static_cast<A*>(&target));
    NATPY_CHECK(NatPy::rt::natpy_try_cast_dynamic(as_object(&target), natpy_type_info<I3>()) ==
                static_cast<I3*>(&target));
    NATPY_CHECK(NatPy::rt::natpy_try_cast_dynamic(as_object(&target), natpy_type_info<C>()) == nullptr);
    L10 deep;
    NATPY_CHECK(NatPy::rt::natpy_try_cast_dynamic(as_object(&deep), natpy_type_info<L9>()) ==
                static_cast<L9*>(&deep));
    v.target = as_object(&deep);
    NATPY_CHECK(NatPy::rt::natpy_try_cast_dynamic(o, natpy_type_info<L9>()) == static_cast<L9*>(&deep));

    // Binding a view publishes nothing, so it still does not answer for its own class.
    NatPy::rt::natpy_bind_type(&v);
    NATPY_CHECK((natpy_type_info<View>()->flags.load() & NatPy::rt::NATPY_TI_UNBOUND) == 0);
    NATPY_CHECK(natpy_try_cast<View>(o) == nullptr);
    NatPy::rt::natpy_bind_type(&deep);  // bound already: nothing to do
    NATPY_CHECK(NatPy::rt::ti_detail::retry_target(as_object(&deep), natpy_type_info<L10>()) == as_object(&deep));

    // A view of nothing but itself is no other class's instance, and a chain of views is followed only so far.
    v.target = o;
    NATPY_CHECK(!natpy_isa<B>(o) && !natpy_exact_is<B>(o));
    NATPY_CHECK(NatPy::rt::natpy_try_cast_dynamic(o, natpy_type_info<B>()) == nullptr);
    NATPY_CHECK(NatPy::rt::natpy_exact_type_info(o) == natpy_type_info<View>());
    View chain[9];
    chain[0].target = as_object(&target);
    for (int i = 1; i < 9; ++i) chain[i].target = as_object(&chain[i - 1]);
    NATPY_CHECK(natpy_isa<B>(as_object(&chain[3])) && !natpy_isa<B>(as_object(&chain[8])));
    NATPY_CHECK(NatPy::rt::natpy_try_cast_dynamic(as_object(&chain[8]), natpy_type_info<B>()) == nullptr);
    NATPY_CHECK(natpy_exact_is<B>(as_object(&chain[8])));
}

// `object` itself: a class like any other for a lookup.
void test_plain_object() {
    object plain;
    NATPY_CHECK(natpy_try_cast<object>(&plain) == &plain);
    NATPY_CHECK(natpy_try_cast<A>(&plain) == nullptr);
    NATPY_CHECK(plain.__natpy_ti__(NatPy::rt::NATPY_TI_OP_BIND) == natpy_type_info<object>());
    NATPY_CHECK((natpy_type_info<object>()->flags.load() & NatPy::rt::NATPY_TI_UNBOUND) == 0);
}

// The same class as another image describes it: one id, a TypeInfo of its own.
class Imported : public A {
public:
    const NatPy::rt::TypeInfo* __natpy_ti__(unsigned, NatPy::rt::NatpyDynTarget*) const noexcept override {
        static constinit NatPy::rt::natpy_type_storage<A> copy{};
        return &copy.info;
    }
};
void test_class_of_another_image() {
    A here;
    Imported there;
    B derived;
    NATPY_CHECK(!NatPy::rt::natpy_right_class_derives(as_object(&here), as_object(&there)));
    NATPY_CHECK(NatPy::rt::natpy_right_class_derives(as_object(&there), as_object(&derived)));
}

void test_stateless_over_primary_base() {
    BelowOverA x;
    object* o = as_object(&x);
    NATPY_CHECK(natpy_try_cast<A>(o) == static_cast<A*>(&x));
    NATPY_CHECK(natpy_try_cast<OverA>(o) == static_cast<OverA*>(&x));
    NATPY_CHECK(natpy_try_cast<BelowOverA>(o) == &x);
    NATPY_CHECK(natpy_try_cast<I1>(o) == static_cast<I1*>(&x));
    NATPY_CHECK_EQ(int(natpy_type_info<BelowOverA>()->depth()), 2);
}

void test_concurrent_first_use_binds_once() {
    constexpr int kThreads = 8;
    std::atomic<int> go{0};
    std::atomic<int> ok{0};
    std::vector<std::thread> threads;
    for (int t = 0; t < kThreads; ++t) {
        threads.emplace_back([&] {
            Fresh f;
            go.fetch_add(1);
            while (go.load() < kThreads) std::this_thread::yield();
            bool good = natpy_try_cast<I2>(as_object(&f)) == static_cast<I2*>(&f) &&
                        natpy_try_cast<Fresh>(as_object(&f)) == &f && !natpy_isa<A>(as_object(&f));
            if (good) ok.fetch_add(1);
        });
    }
    for (std::thread& t : threads) t.join();
    NATPY_CHECK_EQ(ok.load(), kThreads);
    NATPY_CHECK((natpy_type_info<Fresh>()->flags.load() & NatPy::rt::NATPY_TI_UNBOUND) == 0);
}

// The threads above rarely meet inside the binding itself, so here one is left in the middle of it.
void test_a_binder_waits_for_the_thread_that_binds() {
    auto* ti = const_cast<NatPy::rt::TypeInfo*>(natpy_type_info<Fresh>());
    const uint32_t half_bound = NatPy::rt::NATPY_TI_UNBOUND | NatPy::rt::NATPY_TI_BINDING;
    ti->flags.fetch_or(half_bound);
    std::atomic<bool> started{false};
    std::atomic<bool> finished{false};
    std::thread waiter([&] {
        started = true;
        NatPy::rt::natpy_rt_bind_type(*ti, nullptr, nullptr, NatPy::rt::NatpyBindPlan{}, nullptr, nullptr);
        finished = true;
    });
    while (!started) std::this_thread::yield();
    std::this_thread::sleep_for(std::chrono::milliseconds(20));
    NATPY_CHECK(!finished);
    ti->flags.fetch_and(~half_bound);
    waiter.join();
    NATPY_CHECK(finished);
}

void test_type_argument_ids() {
    using NatPy::rt::NullableRef;
    using NatPy::rt::Ref;
    NATPY_CHECK(natpy_type_id_v<Ref<A>> == natpy_type_id_v<A>);
    NATPY_CHECK(natpy_type_id_v<NullableRef<A>> != natpy_type_id_v<A>);
    NATPY_CHECK(natpy_type_id_v<NullableRef<A>> == natpy_type_id_v<std::optional<Ref<A>>>);
    NATPY_CHECK(natpy_type_id_v<int64_t> != natpy_type_id_v<double>);
    NATPY_CHECK(natpy_type_id_v<int64_t> != natpy_type_id_v<bool>);
    NATPY_CHECK((natpy_type_id_v<std::tuple<int64_t, double>> != natpy_type_id_v<std::tuple<double, int64_t>>));
    NATPY_CHECK((natpy_type_id_v<std::tuple<int64_t>> != natpy_type_id_v<int64_t>));
    NATPY_CHECK(natpy_type_id_v<A> != 0 && natpy_type_id_v<B> != natpy_type_id_v<A>);
    static_assert(NatPy::rt::natpy_type_hash("x") == NatPy::rt::natpy_type_hash("x"));
}

}  // namespace

// `issubclass`'s id-only test, run before any instance exists: the constant ids answer without binding.
void test_id_only_ancestry_before_binding() {
    using NatPy::rt::TypeInfo;
    auto derives = [](const TypeInfo* sub, const TypeInfo* super) { return NatPy::rt::natpy_type_derives(sub, super); };
    NATPY_CHECK((natpy_type_info<C>()->flags.load() & NatPy::rt::NATPY_TI_UNBOUND) != 0);
    NATPY_CHECK(derives(natpy_type_info<C>(), natpy_type_info<B>()));
    NATPY_CHECK(derives(natpy_type_info<C>(), natpy_type_info<A>()));
    NATPY_CHECK(derives(natpy_type_info<C>(), natpy_type_info<object>()));
    NATPY_CHECK(derives(natpy_type_info<C>(), natpy_type_info<Mixin>()));
    NATPY_CHECK(derives(natpy_type_info<C>(), natpy_type_info<I1>()));
    NATPY_CHECK(derives(natpy_type_info<C>(), natpy_type_info<I3>()));
    NATPY_CHECK(derives(natpy_type_info<A>(), natpy_type_info<I1>()));
    NATPY_CHECK(!derives(natpy_type_info<A>(), natpy_type_info<I2>()));
    NATPY_CHECK(!derives(natpy_type_info<B>(), natpy_type_info<C>()));
    NATPY_CHECK(!derives(natpy_type_info<C>(), natpy_type_info<Other>()));
    NATPY_CHECK(!derives(natpy_type_info<I1>(), natpy_type_info<I3>()));
    NATPY_CHECK(derives(natpy_type_info<I3>(), natpy_type_info<I1>()));
    NATPY_CHECK(derives(natpy_type_info<Colliding>(), natpy_type_info<S3>()));
    NATPY_CHECK(!derives(natpy_type_info<Colliding>(), natpy_type_info<S4>()));
    NATPY_CHECK(derives(natpy_type_info<L10>(), natpy_type_info<L9>()));
    NATPY_CHECK(!derives(natpy_type_info<L9>(), natpy_type_info<L10>()));
    NATPY_CHECK((natpy_type_info<C>()->flags.load() & NatPy::rt::NATPY_TI_UNBOUND) != 0);
}

int main() {
    test_id_only_ancestry_before_binding();
    test_primary_and_secondary_lookups_match_cpp_casts();
    test_stateless_mixin_and_exact_type();
    test_colliding_slots();
    test_deep_primary_chain();
    test_views_and_dynamic_targets();
    test_plain_object();
    test_class_of_another_image();
    test_stateless_over_primary_base();
    test_concurrent_first_use_binds_once();
    test_a_binder_waits_for_the_thread_that_binds();
    test_type_argument_ids();
    return natpy::test::finish("type_info_test");
}
