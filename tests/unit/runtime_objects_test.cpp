// Unit tests of what the runtime does with objects whatever their class: text, `format` and `%` of operands generated
// code seldom has, exceptions and their reports, the class-wide entries of a type's table, fixed tuples, generators,
// thread and future state, and the overflow-checked index arithmetic of loops. Built once per memory backend, with
// tests/unit/rt_state_tu.cpp as the state's owner.
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <limits>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <thread>
#include <tuple>
#include <utility>
#include <vector>

#include "natpy_rt/copy.h"
#include "natpy_rt/generator.h"
#include "natpy_rt/loops.h"
#include "natpy_rt/math_native.h"
#include "natpy_rt/natpy.h"
#include "natpy_rt/pin.h"
#include "natpy_rt/return_slot.h"
#include "natpy_rt/sys_native.h"
#include "natpy_rt/threading.h"
#include "natpy_rt/traceback_native.h"
#include "test_check.h"

// Stands for the stdlib's `str`, which the runtime names and no `builtins` defines here.
class NatPy::builtins::str : public virtual NatPy::rt::object {
public:
    NATPY_RT_TYPE_INFO(str)
    static constexpr uint64_t natpy_type_id = NatPy::rt::natpy_type_hash("builtins.str");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "str";
    explicit str(const std::string& s) : text(s) {}
    std::string_view bytes() const { return text; }
    std::string text;
};

namespace runtime_objects_test {

namespace rt = NatPy::rt;
using rt::Exception;
using rt::natpy_box;
using rt::natpy_format_utf8;
using rt::natpy_make_ref;
using rt::natpy_repr_utf8;
using rt::natpy_str_utf8;
using rt::NullableRef;
using rt::object;
using rt::Ref;
using Text = NatPy::builtins::str;

#define RO_CLASS(Name)                                                                        \
    NATPY_RT_TYPE_INFO(Name)                                                                  \
    static constexpr uint64_t natpy_type_id = rt::natpy_type_hash("runtime_objects_test." #Name); \
    static constexpr bool natpy_primary = true;                                               \
    static constexpr const char* natpy_qualname = #Name;

class Node : public virtual object {
public:
    RO_CLASS(Node)
    explicit Node(int64_t v) : value(v) {}
    int64_t value;
    int64_t __getitem__(int64_t i) { return value + i; }
    Ref<Text> __str__() { return natpy_make_ref<Text>("node"); }
};
class Truth : public virtual object {
public:
    RO_CLASS(Truth)
    explicit Truth(bool v) : value(v) {}
    bool __bool__() { return value; }
    bool value;
};
class SubNode : public Node {
public:
    RO_CLASS(SubNode)
    using natpy_bases = rt::natpy_type_list<Node>;
    explicit SubNode(int64_t v) : Node(v) {}
};
// Declares `!=`, so that its table answers a comparison.
class Differs : public virtual object {
public:
    RO_CLASS(Differs)
    bool operator!=(const Ref<Differs>&) { return true; }
};
// A class below it declares `__eq__` and `__gt__`: a comparison of two of them asks the operands' own classes.
class Base : public virtual object {
public:
    RO_CLASS(Base)
    static constexpr unsigned natpy_redefined_below = rt::NATPY_BELOW_EQ | rt::NATPY_BELOW_GT | rt::NATPY_BELOW_LE;
};
class Below : public Base {
public:
    RO_CLASS(Below)
    using natpy_bases = rt::natpy_type_list<Base>;
    static constexpr unsigned natpy_redefined_below = 0;
    bool operator==(const Ref<Base>&) { return true; }
    bool operator>(const Ref<Base>&) { return true; }
    bool operator<=(const Ref<Base>&) { return true; }
};
class Sibling : public Base {
public:
    RO_CLASS(Sibling)
    using natpy_bases = rt::natpy_type_list<Base>;
    static constexpr unsigned natpy_redefined_below = 0;
};
class Interface : public virtual object {
public:
    NATPY_RT_TYPE_SELF(Interface)
    static constexpr uint64_t natpy_type_id = rt::natpy_type_hash("runtime_objects_test.Interface");
    static constexpr bool natpy_primary = false;
};
template <typename T>
class Holder : public virtual object, public virtual Interface {
public:
    NATPY_RT_TYPE_INFO(Holder)
    static constexpr uint64_t natpy_type_origin = rt::natpy_type_hash("runtime_objects_test.Holder");
    static constexpr uint64_t natpy_type_id = rt::natpy_type_mix(natpy_type_origin, rt::natpy_type_id_v<T>);
    static constexpr bool natpy_primary = true;
    using natpy_type_args = rt::natpy_type_list<T>;
    using natpy_bases = rt::natpy_type_list<Interface>;
};

// A value boxed as a view of it, as `range` is.
struct Span {
    using natpy_type_self = Span;
    static constexpr uint64_t natpy_type_id = rt::natpy_type_hash("runtime_objects_test.Span");
    int64_t n = 0;
    bool operator==(const Span&) const = default;
};
class SpanView : public virtual object {
public:
    RO_CLASS(SpanView)
    Span natpy_view_value() const { return {5}; }
};
// An exception class of a module.
template <int M>
class From : public Exception {
public:
    RO_CLASS(From)
    using natpy_bases = rt::natpy_type_list<Exception>;
    static Ref<rt::type> s__class__() {
        static constexpr const char* modules[] = {"", "__main__", "pkg.mod"};
        static const auto* const cls = new Ref<rt::type>(natpy_make_ref<rt::type>("From", modules[M]));
        return *cls;
    }
};

struct Plain {
    using natpy_type_self = Plain;
    static constexpr uint64_t natpy_type_id = rt::natpy_type_hash("runtime_objects_test.Plain");
    int64_t n = 0;
    bool operator==(const Plain&) const = default;
};
struct Classed {
    using natpy_type_self = Classed;
    using type_npy7 = rt::type;
    static constexpr uint64_t natpy_type_id = rt::natpy_type_hash("runtime_objects_test.Classed");
    static Ref<rt::type> s__class__() { return rt::natpy_none_class(); }
};
// Names the items it is given.
struct Items : rt::NatpyItemSink {
    std::string seen;
    void natpy_put(int64_t) override { seen += "int "; }
    void natpy_put(double) override { seen += "float "; }
    void natpy_put(bool) override { seen += "bool "; }
    void natpy_put(const NullableRef<object>&) override { seen += "object "; }
    void natpy_put_tuple(void (*feed)(rt::NatpyItemSink&, const void*), const void* tuple) override { feed(*this, tuple); }
};
struct Shown {
    int64_t n = 0;
    Ref<Text> __repr__() { return natpy_make_ref<Text>("shown " + std::to_string(n)); }
};

// An `__init__` that gives itself a message keeps it over the constructor's arguments.
class Worded : public Exception {
public:
    NATPY_RT_TYPE_INFO(Worded)
    static constexpr uint64_t natpy_type_id = rt::natpy_type_hash("runtime_objects_test.Worded");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Worded";
    using natpy_bases = rt::natpy_type_list<Exception>;
    void __init__(int64_t n) { Exception::__init__(std::string(static_cast<size_t>(n), 'w')); }
};
class Out : public virtual object {
public:
    RO_CLASS(Out)
    void append(int64_t v) { sum = sum * 100 + v; }
    int64_t sum = 0;
};

template <typename E, typename F>
std::string raised(F&& run) {
    try {
        run();
    } catch (rt::NatpyThrown& thrown) {
        if (rt::natpy_isa<E>(thrown.exc.get())) return rt::natpy_exception_str_utf8(thrown.exc.get());
        return "another exception";
    }
    return "nothing raised";
}

// The null `Ref` a move leaves behind.
template <typename T>
Ref<T> moved_from(Ref<T> r) {
    Ref<T> taken(std::move(r));
    return r;
}

// Calls `f` when the program runs, where the compiler would evaluate a call it can see through.
template <typename F, typename... A>
auto run(F f, A... args) {
    return f(args...);
}

int64_t seven() { return 7; }
int64_t eight() noexcept { return 8; }

void test_text() {
    const Ref<Text> no_text = moved_from(natpy_make_ref<Text>("x"));
    NATPY_CHECK_EQ(natpy_repr_utf8(no_text), std::string("None"));
    NATPY_CHECK_EQ(natpy_str_utf8(no_text), std::string("None"));
    NATPY_CHECK_EQ(natpy_format_utf8(no_text, ""), std::string("None"));
    NATPY_CHECK(raised<rt::TypeError>([&] { natpy_format_utf8(no_text, ">4"); }).find("NoneType") != std::string::npos);
    const Ref<Node> node = natpy_make_ref<Node>(1);
    NATPY_CHECK_EQ(natpy_str_utf8(node.get()), std::string("node"));

    const Ref<rt::type> cls = rt::natpy_int_class();
    rt::type* const no_class = nullptr;
    NATPY_CHECK_EQ(natpy_repr_utf8(moved_from(rt::natpy_int_class())), std::string("None"));
    NATPY_CHECK_EQ(natpy_repr_utf8(no_class), std::string("None"));
    NATPY_CHECK_EQ(natpy_str_utf8(cls.get()), std::string("<class 'int'>"));
    NATPY_CHECK_EQ(natpy_format_utf8(cls.get(), ""), std::string("<class 'int'>"));
    NATPY_CHECK(raised<rt::TypeError>([&] { natpy_format_utf8(cls.get(), "x"); }).find("type") != std::string::npos);
    const Ref<object> held = cls;
    NATPY_CHECK_EQ(held->natpy_dynamic_format_utf8(""), std::string("<class 'int'>"));
    NATPY_CHECK_EQ(held->natpy_dynamic_str_utf8(), std::string("<class 'int'>"));
    NATPY_CHECK_EQ(held->natpy_dynamic_repr_utf8(), std::string("<class 'int'>"));
    NATPY_CHECK(raised<rt::TypeError>([&] { held->natpy_dynamic_format_utf8("x"); }).find("type") != std::string::npos);

    using Fn = rt::Function<int64_t()>;
    NATPY_CHECK_EQ(natpy_repr_utf8(Fn()), std::string("None"));
    NATPY_CHECK_EQ(natpy_repr_utf8(Fn([] { return int64_t{1}; })), std::string("<function <lambda>>"));
    NATPY_CHECK(natpy_repr_utf8(&seven).starts_with("<function at 0x"));
    NATPY_CHECK(natpy_repr_utf8(&eight).starts_with("<function at 0x"));
    NATPY_CHECK_EQ(natpy_repr_utf8(Plain{1}), std::string("<object>"));
    NATPY_CHECK_EQ(natpy_repr_utf8(Shown{2}), std::string("shown 2"));

    const auto level = [](int64_t n) { return natpy_make_ref<Text>("<Level: " + std::to_string(n) + ">"); };
    const rt::NatpyEnumMember member(std::optional<int64_t>(3), level);
    const rt::NatpyEnumMember none(std::optional<int64_t>(), level);
    NATPY_CHECK_EQ(natpy_repr_utf8(member), std::string("<Level: 3>"));
    NATPY_CHECK_EQ(natpy_repr_utf8(none), std::string("None"));

    NATPY_CHECK_EQ(rt::natpy_print_text(NullableRef<Text>(), "\n"), std::string("\n"));
    NATPY_CHECK_EQ(rt::natpy_print_text(NullableRef<Text>(natpy_make_ref<Text>("end")), "\n"), std::string("end"));

    // One container inside another inside the first.
    int outer = 0, inner = 0;
    const rt::NatpyReprGuard first(&outer);
    const rt::NatpyReprGuard second(&inner);
    const rt::NatpyReprGuard again(&outer);
    const rt::NatpyReprGuard twice(&inner);
    NATPY_CHECK(!first.inside_itself() && !second.inside_itself() && again.inside_itself() && twice.inside_itself());

    NATPY_CHECK_EQ(run(&rt::utf8_decode_codepoint, std::string_view()), uint32_t{0});
    NATPY_CHECK_EQ(run(&rt::utf8_decode_codepoint, std::string_view("\xE2\x82\xAC")), uint32_t{0x20AC});
    NATPY_CHECK_EQ(run(&rt::utf8_decode_codepoint, std::string_view("\xE2\x82")), uint32_t{0x82});  // cut short
}

void test_literals() {
    const rt::StaticStr ab{"ab", 2, 2}, abc{"abc", 3, 3};
    const auto equal = [](rt::StaticStr a, rt::StaticStr b) { return a == b; };
    const auto less = [](rt::StaticStr a, rt::StaticStr b) { return a < b; };
    NATPY_CHECK(run(equal, ab, ab) && !run(equal, ab, abc) && run(less, ab, abc) && !run(less, abc, ab));
}

void test_format_and_percent() {
    NATPY_CHECK_EQ(natpy_format_utf8(uint32_t{4000000000u}, ","), std::string("4,000,000,000"));
    NATPY_CHECK_EQ(natpy_format_utf8(uint8_t{7}, "03"), std::string("007"));
    NATPY_CHECK_EQ(natpy_format_utf8(&seven, "").find("<function"), size_t{0});
    NATPY_CHECK(raised<rt::TypeError>([] { natpy_format_utf8(Plain{1}, "x"); }).find("object") != std::string::npos);
    NATPY_CHECK(raised<rt::TypeError>([] { natpy_format_utf8(Classed{}, "x"); }).find("NoneType") != std::string::npos);
    NATPY_CHECK_EQ(rt::natpy_format_code_text('d'), std::string("d"));
    NATPY_CHECK_EQ(rt::natpy_format_code_text('\x7f'), std::string("\\x7f"));

    using rt::natpy_percent_arg;
    const Ref<Node> node = natpy_make_ref<Node>(1);
    NATPY_CHECK_EQ(natpy_percent_arg(node.get()).to_str(), std::string("node"));
    NATPY_CHECK_EQ(natpy_percent_arg(static_cast<Node*>(nullptr)).to_str(), std::string("None"));
    NATPY_CHECK_EQ(natpy_percent_arg(*node).to_str(), std::string("node"));
    NATPY_CHECK_EQ(natpy_percent_arg(moved_from(node)).to_str(), std::string("None"));
    NATPY_CHECK_EQ(rt::NatpyPercentArg().to_repr(), std::string("<object object>"));

    // A tuple held as an object is the arguments of the format; a `Ref` left null is None.
    const Ref<object> pair = natpy_box(std::tuple<int64_t, double>{1, 2.5});
    NATPY_CHECK_EQ(rt::natpy_percent_format("%d-%s", pair), std::string("1-2.5"));
    NATPY_CHECK_EQ(rt::natpy_percent_format("%s", moved_from(pair)), std::string("None"));
    NATPY_CHECK_EQ(rt::natpy_percent_format_bytes("%d-%a", pair), std::string("1-2.5"));
    NATPY_CHECK_EQ(rt::natpy_percent_format_bytes("%r", moved_from(pair)), std::string("None"));
    NATPY_CHECK_EQ(rt::natpy_percent_format("%Ld", int64_t{3}), std::string("3"));
    NATPY_CHECK(raised<rt::ValueError>([] { rt::natpy_percent_format("%d", -1e30); }).find("too large") != std::string::npos);
    NATPY_CHECK(raised<rt::ValueError>([] { rt::natpy_percent_format("%d", 1e30); }).find("too large") != std::string::npos);
}

Ref<Exception> error(const char* text) { return natpy_make_ref<Exception>(std::string(text)); }

void test_exceptions() {
    NATPY_CHECK_EQ(std::string(rt::NullPointerException::s__class__()->__name__), std::string("NullPointerException"));
    NATPY_CHECK_EQ(raised<rt::NullPointerException>([] { rt::natpy_raise_none_as_object(); }),
                   std::string("None where a non-nullable 'object' is expected"));
    NATPY_CHECK_EQ(raised<rt::IndexError>([] { rt::natpy_throw_index_error(std::string("out")); }), std::string("out"));
    NATPY_CHECK_EQ(raised<rt::NullPointerException>([] { rt::natpy_throw_null_pointer_exception(std::string("null")); }),
                   std::string("null"));
    const NullableRef<Exception> handled(error("handled"));
    NATPY_CHECK_EQ(raised<Exception>([&] { rt::natpy_reraise(handled, std::exception_ptr()); }), std::string("handled"));

    // A context chain that already holds a cycle: a -> b -> c -> b.
    const Ref<Exception> a = error("a"), b = error("b"), c = error("c"), next = error("next");
    a->context = b;
    b->context = c;
    c->context = b;
    rt::natpy_chain_context(next.get(), a.get());
    NATPY_CHECK(next->context.get() == a.get() && c->context.get() == b.get());

    // Reports show each exception of a chain once.
    NATPY_CHECK_EQ(rt::natpy_rt_format_exception(*a, true),
                   std::string("Exception: c\n\nDuring handling of the above exception, another exception occurred:\n\n"
                               "Exception: b\n\nDuring handling of the above exception, another exception occurred:\n\n"
                               "Exception: a\n"));
    const Ref<Exception> cause = error("cause"), effect = error("");
    effect->cause = cause;
    cause->cause = effect;
    NATPY_CHECK_EQ(rt::natpy_rt_format_exception(*effect, true),
                   std::string("Exception: cause\n\nThe above exception was the direct cause of the following exception:\n\n"
                               "Exception\n"));
    NATPY_CHECK_EQ(rt::natpy_rt_format_exception(*natpy_make_ref<From<0>>(), true), std::string("From\n"));
    NATPY_CHECK_EQ(rt::natpy_rt_format_exception(*natpy_make_ref<From<1>>(), true), std::string("From\n"));
    NATPY_CHECK_EQ(rt::natpy_rt_format_exception(*natpy_make_ref<From<2>>(), true), std::string("pkg.mod.From\n"));
    b->context = nullptr;  // leaves nothing that --no-gc could not release
    c->context = nullptr;
    cause->cause = nullptr;

    NATPY_CHECK_EQ((rt::natpy_make_exception<Worded, 1>(int64_t{3})->message()), std::string("www"));

    const Ref<Exception> plain = error("one");
    const auto values = rt::natpy_exception_arg_values<Text>(plain.get());
    NATPY_REQUIRE(values.size() == 1);
    const Text* const only = rt::natpy_try_cast<Text>(values[0].get());
    NATPY_CHECK(only != nullptr && only->text == "one");
    const auto numbers = rt::natpy_exception_arg_values<Text>(natpy_make_ref<Exception>(rt::natpy_exception_args(int64_t{5})).get());
    NATPY_REQUIRE(numbers.size() == 1);
    NATPY_CHECK_EQ(numbers[0]->natpy_dynamic_str_utf8(), std::string("5"));

    const Ref<Node> sub = natpy_make_ref<SubNode>(1);
    rt::natpy_require_exact<Node>(natpy_make_ref<Node>(1), "deepcopy");
    NATPY_CHECK_EQ(raised<rt::TypeError>([&] { rt::natpy_require_exact<Node>(sub, "deepcopy"); }),
                   std::string("deepcopy() of a 'object' seen as a 'Node': narrow it first (isinstance)"));
    NATPY_CHECK_EQ(raised<rt::ValueError>([&] { rt::natpy_downcast_ref<SubNode>(natpy_make_ref<Node>(1)); }),
                   std::string("Invalid cast from Node to SubNode"));
    NATPY_CHECK_EQ(raised<rt::ValueError>([&] { rt::natpy_downcast_nullable_ref<SubNode>(NullableRef<Node>()); }),
                   std::string("Invalid cast from None to SubNode"));
    NATPY_CHECK(rt::natpy_downcast_nullable_ref<SubNode>(NullableRef<Node>(sub)).get() == sub.get());
    NATPY_CHECK_EQ(raised<rt::ValueError>([] { rt::natpy_throw_invalid_cast(nullptr, "Node"); }),
                   std::string("Invalid cast from None to Node"));
    NATPY_CHECK_EQ(natpy_make_ref<Node>(1)[2], int64_t{3});
    NATPY_CHECK_EQ(raised<rt::NullPointerException>([] { moved_from(natpy_make_ref<Node>(1))[2]; }),
                   std::string("subscript on None"));
}

// What a class whose text cannot be made leaves of a report.
class Unprintable : public Exception {
public:
    RO_CLASS(Unprintable)
    using natpy_bases = rt::natpy_type_list<Exception>;
    Ref<Text> __str__() { rt::natpy_throw_value_error("no text"); }
};
template <typename Report>
void with_handled(const Ref<Exception>& e, Report&& report) {
    try {
        rt::natpy_raise(e);
    } catch (...) {
        report();
    }
}
void test_reports_never_raise() {
    const Ref<Exception> plain = error("reported");
    const Ref<Exception> unprintable = natpy_make_ref<Unprintable>();
    const Ref<Node> node = natpy_make_ref<Node>(1);
    for (const Ref<Exception>& e : {plain, unprintable}) {
        with_handled(e, [] { rt::natpy_rt_report_uncaught("prefix: "); });
        with_handled(e, [&] { rt::natpy_report_unraisable(node.get()); });
        with_handled(e, [] { rt::natpy_report_generator_unraisable(); });
    }
    NATPY_CHECK_EQ(raised<rt::ValueError>([&] { unprintable->natpy_dynamic_str_utf8(); }), std::string("no text"));
}

#if defined(NATPY_RT_NO_GC)
// What a release runs: a chain of finalizers deeper than they may nest, one that only `object` has, and an object whose
// alignment the small blocks do not give.
class Finalized : public virtual object {
public:
    RO_CLASS(Finalized)
    explicit Finalized(NullableRef<Finalized> n) : next(std::move(n)) {}
    bool natpy_del_done_ = this->natpy_arm_finalizer();
    void natpy_finalize() noexcept override {
        if (std::exchange(natpy_del_done_, true)) return;
        ++finalized;
        next = nullptr;
    }
    NullableRef<Finalized> next;
    static inline int finalized = 0;
};
class Unfinalized : public virtual object {
public:
    RO_CLASS(Unfinalized)
    Unfinalized() { this->natpy_arm_finalizer(); }
};
struct alignas(64) Lane {
    double v[8] = {};
};
class Refusing : public virtual object {
public:
    RO_CLASS(Refusing)
    Refusing() { throw 1; }
};
class Aligned : public virtual object {
public:
    RO_CLASS(Aligned)
    Lane lane;
};
void test_object_lifetimes() {
    NullableRef<Finalized> chain;
    for (int i = 0; i < 40; ++i) chain = natpy_make_ref<Finalized>(std::move(chain));
    chain = nullptr;
    { const Ref<Unfinalized> armed = natpy_make_ref<Unfinalized>(); }
    NATPY_CHECK_EQ(Finalized::finalized, 40);
    const Ref<Aligned> aligned = natpy_make_ref<Aligned>();
    NATPY_CHECK(reinterpret_cast<uintptr_t>(&aligned->lane) % 64 == 0);
    alignas(Node) unsigned char room[sizeof(Node)];
    Node* const placed = new (room) Node(4);
    NATPY_CHECK(static_cast<void*>(placed) == room && placed->value == 4);
    placed->Node::~Node();
    bool thrown = false;
    try {
        new (room) Refusing();
    } catch (int) {
        thrown = true;
    }
    NATPY_CHECK(thrown);
}
#endif

void test_tuples() {
    using Pair = std::tuple<int64_t, int64_t>;
    using rt::natpy_tuple_index;
    using rt::natpy_tuple_slot_equals;
    NATPY_CHECK((run(&rt::natpy_tuple_as_array<int64_t, int64_t, int64_t>, Pair{3, 4}) == std::array<int64_t, 2>{3, 4}));
    const std::string out_of_range = "tuple index out of range";
    NATPY_CHECK_EQ(raised<rt::IndexError>([] { rt::natpy_tuple_getitem<int64_t>(std::tuple<>(), 0); }), out_of_range);
    NATPY_CHECK_EQ(raised<rt::IndexError>([] { rt::natpy_tuple_getitem_unchecked<int64_t>(std::tuple<>(), 0); }), out_of_range);
    NATPY_CHECK_EQ(raised<rt::IndexError>([] { rt::natpy_tuple_slot<int64_t>(std::tuple<>(), 0); }), out_of_range);

    const std::optional<int64_t> none, one(1);
    NATPY_CHECK(natpy_tuple_slot_equals(none, nullptr) && !natpy_tuple_slot_equals(one, nullptr));
    NATPY_CHECK(natpy_tuple_slot_equals(nullptr, none) && !natpy_tuple_slot_equals(nullptr, one));
    NATPY_CHECK(!natpy_tuple_slot_equals(none, int64_t{1}) && !natpy_tuple_slot_equals(int64_t{1}, none));
    NATPY_CHECK(natpy_tuple_slot_equals(none, std::optional<double>()) && natpy_tuple_slot_equals(one, int64_t{1}));
    const std::tuple<int64_t, int64_t, int64_t> three{1, 2, 1};
    NATPY_CHECK_EQ(natpy_tuple_index(three, int64_t{1}, 1), int64_t{2});
    NATPY_CHECK_EQ(natpy_tuple_index(three, int64_t{1}, -9), int64_t{0});
    NATPY_CHECK_EQ(raised<rt::ValueError>([&] { natpy_tuple_index(three, int64_t{1}, 1, 2); }),
                   std::string("tuple.index(x): x not in tuple"));

    // Held as an object: item by item, and only by a tuple of as many.
    const NullableRef<object> pair(natpy_box(Pair{1, 2}));
    NATPY_CHECK((rt::natpy_object_holds<std::tuple<int64_t, std::optional<int64_t>>>(pair)));
    NATPY_CHECK((!rt::natpy_object_holds<std::tuple<int64_t, std::optional<int64_t>, int64_t>>(pair)));
    NATPY_CHECK((!rt::natpy_object_holds<std::tuple<std::optional<double>, std::optional<int64_t>>>(pair)));
    const auto truthy = [](const auto* v) { return rt::natpy_truthy(*v); };
    const std::optional<std::tuple<>> empty(std::in_place);
    const std::optional<Pair> no_pair, some_pair(Pair{0, 0});
    NATPY_CHECK(!run(truthy, &empty) && !run(truthy, &no_pair) && run(truthy, &some_pair));
}

rt::GeneratorImpl<int64_t> count(int64_t n) {
    for (int64_t i = 0; i < n; ++i) co_yield i;
}
rt::GeneratorImpl<int64_t> foreign_failure() {
    co_yield 1;
    throw 5;
}

void test_generators() {
    rt::GeneratorImpl<int64_t> taken = count(2);
    rt::GeneratorImpl<int64_t> moved = std::move(taken);
    NATPY_CHECK(taken.begin() == taken.end());  // nothing left to run
    rt::GeneratorImpl<int64_t>& same = moved;
    moved = std::move(same);
    int64_t sum = 0;
    for (int64_t i : moved) sum += i;
    NATPY_CHECK_EQ(sum, int64_t{1});
    NATPY_CHECK(moved.begin() == moved.end());

    rt::GeneratorImpl<int64_t> failing = foreign_failure();
    auto it = failing.begin();
    int caught = 0;
    try {
        ++it;
    } catch (int value) {
        caught = value;
    }
    NATPY_CHECK_EQ(caught, 5);
}

void test_objects_and_handles() {
    // `object` itself and boxes of every kind report the class they stand for.
    const Ref<object> bare = natpy_make_ref<object>();
    NATPY_CHECK(bare->__class__().get() == object::s__class__().get());
    NATPY_CHECK(bare->natpy_dynamic_eq(bare.get()) && !bare->natpy_dynamic_eq(natpy_box(int64_t{1}).get()));
    const Ref<object> pair = natpy_box(std::tuple<int64_t, bool>{1, true});
    NATPY_CHECK(pair->__class__().get() == rt::natpy_tuple_class().get());
    NATPY_CHECK(natpy_box(Plain{1})->__class__().get() == object::s__class__().get());
    NATPY_CHECK(natpy_box(Classed{})->__class__().get() == rt::natpy_none_class().get());
    Items items;
    NATPY_CHECK(pair->natpy_dynamic_items(items) == rt::NatpyItems::Sequence);
    NATPY_CHECK_EQ(items.seen, std::string("int bool "));

    NATPY_CHECK(natpy_box(true)->natpy_dynamic_truthy() && !natpy_box(int64_t{0})->natpy_dynamic_truthy());
    NATPY_CHECK(natpy_make_ref<Truth>(true)->natpy_dynamic_truthy() && !natpy_make_ref<Truth>(false)->natpy_dynamic_truthy());

    // Handles that may be None.
    const Ref<Node> node = natpy_make_ref<Node>(1);
    const Ref<Node> other = natpy_make_ref<Node>(1);
    NATPY_CHECK(node == NullableRef<Node>(node) && !(other == NullableRef<Node>(node)));
    NATPY_CHECK(other != NullableRef<Node>(node) && !(node != NullableRef<Node>(node)));
    const Ref<Node> null = moved_from(node);
    NATPY_CHECK(!(node == null) && !(null == node));
    Ref<Node> assigned = node;
    assigned = null;
    NullableRef<Node> held = node;
    held = null;
    NATPY_CHECK(!assigned && !held && NullableRef<Node>(null).is_none());
#if defined(NATPY_RT_NO_GC)
    NATPY_CHECK(raised<rt::ValueError>([] { Ref<Node>(static_cast<Node*>(nullptr)); }).ends_with("Assigned Null to Ref."));
#else
    NATPY_CHECK(raised<rt::ValueError>([] { rt::natpy_self_ref(static_cast<Node*>(nullptr)); }).ends_with("Assigned Null to Ref."));
    NATPY_CHECK(node->__natpy_ti__(rt::NATPY_TI_OP_DESTROY) == nullptr);  // the collector's to destroy
#endif
    NATPY_CHECK(rt::natpy_to_object(std::optional<int64_t>()).is_none());
    NATPY_CHECK_EQ(rt::natpy_to_object(std::optional<int64_t>(4))->natpy_dynamic_str_utf8(), std::string("4"));
    const auto as_object = [](const auto& v) { return Ref<object>(rt::natpy_param_to_object(v)); };
    NATPY_CHECK_EQ(as_object(std::optional<int64_t>(4))->natpy_dynamic_str_utf8(), std::string("4"));
    NATPY_CHECK_EQ(raised<rt::NullPointerException>([&] { as_object(std::optional<int64_t>()); }),
                   std::string("None where a non-nullable 'object' is expected"));
    NATPY_CHECK(rt::natpy_convert_elem<NullableRef<Node>>(nullptr).is_none());
    int64_t number = 5;
    NATPY_CHECK(run([](const int64_t* p) { return &rt::natpy_unwrap(*p); }, &number) == &number);
    NATPY_CHECK(rt::natpy_member_access(node).operator->() == node.get());
    NATPY_CHECK(rt::natpy_member_access(number)->__mod__(int64_t{2}) == number % 2);
    const std::tuple<int64_t> value{number};
    NATPY_CHECK(rt::natpy_member_access(value) == &value);

    // cast() to a value that may be boxed as a view of it.
    const auto span = [](const auto& v) { return rt::natpy_cast_object_or_view<Span, SpanView>(v); };
    const Ref<object> view = natpy_make_ref<SpanView>();
    NATPY_CHECK(span(view) == Span{5} && span(NullableRef<object>(view)) == Span{5} && span(natpy_box(Span{6})) == Span{6});
    NATPY_CHECK_EQ(raised<rt::ValueError>([&] { span(NullableRef<object>()); }), std::string("Attempted to unwrap None."));
    NATPY_CHECK(rt::natpy_cast_object<Ref<object>>(node).get() == static_cast<object*>(node.get()));

    NullableRef<Node> name(node);
    NATPY_CHECK(&rt::natpy_walrus_rebind(name, name) == &name && name.get() == node.get());
    NATPY_CHECK(rt::natpy_walrus_rebind(name, NullableRef<Node>(other)).get() == other.get());

    struct Three {
        int64_t __len__() const { return 3; }
        int64_t operator[](int64_t i) const { return i * 10; }
    };
    NATPY_CHECK_EQ((rt::natpy_reversed_fallback<Out, true>(Three())->sum), int64_t{201000});

    // A callable adapted to another type is still the function it runs.
    const auto returning = rt::natpy_returning<int64_t>(&seven);
    NATPY_CHECK(returning() == 0 && returning.natpy_identity() == rt::natpy_function_identity(&seven));
    const rt::Function<int64_t()> stored(returning);
    NATPY_CHECK(stored.natpy_identity() == rt::natpy_function_identity(&seven));
    NATPY_CHECK(rt::natpy_returning<int64_t>([] {}).natpy_identity().kind == rt::NatpyCallableIdentity::Kind::None);
    using Fn = rt::Function<int64_t()>;
    using Float = rt::Function<double()>;
    NATPY_CHECK_EQ(rt::natpy_variance_convert<Fn>(Fn(&seven))(), int64_t{7});
    NATPY_CHECK_EQ(rt::natpy_convert_elem<Float>(Fn(&seven))(), 7.0);
    NATPY_CHECK(!rt::natpy_convert_elem<Float>(Fn()));

    rt::ReturnSlot<void> nothing;
    nothing.emplace();
    nothing.take();
    rt::ReturnSlot<int64_t> slot;
    slot.emplace(3);
    NATPY_CHECK_EQ(slot.take(), int64_t{3});
}

void test_type_tables() {
    using rt::natpy_own_compare;
    const Ref<Node> node = natpy_make_ref<Node>(1);
    const Ref<Differs> differs = natpy_make_ref<Differs>();
    NATPY_CHECK_EQ(natpy_own_compare(differs.get(), differs.get(), rt::NATPY_BELOW_NE), 1);
    NATPY_CHECK_EQ(natpy_own_compare(differs.get(), node.get(), rt::NATPY_BELOW_NE), -1);
    NATPY_CHECK_EQ(natpy_own_compare(differs.get(), differs.get(), rt::NATPY_BELOW_LT), -1);
    NATPY_CHECK_EQ(natpy_own_compare(differs.get(), differs.get(), rt::NATPY_BELOW_TRUTH), -1);

    // Two of a class whose subclasses declare the dunders: the subclass's answers, wherever it stands.
    const Ref<Base> base = natpy_make_ref<Base>();
    const Ref<Base> below = natpy_make_ref<Below>();
    const Ref<Base> twin = natpy_make_ref<Base>();
    NATPY_CHECK(base == below && below == base && !(base == twin));
    NATPY_CHECK(base < below && below > base && base >= below && below <= base);
    const Ref<Base> sibling = natpy_make_ref<Sibling>();  // the right one's class derives from no class of the left's
    NATPY_CHECK(sibling == below && sibling < below && sibling >= below);
    NATPY_CHECK_EQ(raised<rt::TypeError>([&] { (void)(base < twin); }),
                   std::string("'<' not supported between instances of 'object' and 'object'"));
    NATPY_CHECK_EQ(raised<rt::TypeError>([&] { (void)(base <= twin); }),
                   std::string("'<=' not supported between instances of 'object' and 'object'"));
    NATPY_CHECK_EQ(raised<rt::TypeError>([&] { (void)(base >= twin); }),
                   std::string("'>=' not supported between instances of 'object' and 'object'"));

    // Each class of the runtime answers for itself and for its bases.
    const Ref<Exception> errors[] = {natpy_make_ref<Exception>(),      natpy_make_ref<rt::LookupError>(),
                                     natpy_make_ref<rt::KeyError>(),   natpy_make_ref<rt::IndexError>(),
                                     natpy_make_ref<rt::TypeError>(),  natpy_make_ref<rt::ValueError>(),
                                     natpy_make_ref<rt::AssertionError>(), natpy_make_ref<rt::NullPointerException>()};
    int lookups = 0, values = 0;
    for (const Ref<Exception>& e : errors) {
        NATPY_CHECK(rt::natpy_isa<Exception>(e.get()) && !rt::natpy_isa<Node>(e.get()));
        lookups += rt::natpy_isa<rt::LookupError>(e.get());
        values += rt::natpy_isa<rt::ValueError>(e.get());
    }
    NATPY_CHECK(lookups == 3 && values == 2);
    const Ref<object> generic = natpy_make_ref<rt::generic_type>("G", "m", rt::natpy_type_info<Node>());
    const Ref<object> kind = natpy_make_ref<rt::EnumType>();
    const Ref<object> text = natpy_make_ref<rt::StringStorage>(std::string("s"));
    NATPY_CHECK(rt::natpy_isa<rt::type>(generic.get()) && rt::natpy_isa<rt::generic_type>(generic.get()));
    NATPY_CHECK(rt::natpy_isa<rt::type>(kind.get()) && !rt::natpy_isa<rt::generic_type>(kind.get()));
    NATPY_CHECK(rt::natpy_isa<rt::StringStorage>(text.get()) && !rt::natpy_isa<rt::type>(text.get()));

    // The tables as the compiler lays them out.
    using Held = Holder<int64_t>;
    auto* const storage = new rt::natpy_type_storage<Held>();
    NATPY_CHECK_EQ(storage->secondary[0].id, Interface::natpy_type_id);
    NATPY_CHECK(storage->info.n_args == 1 && storage->args[0] == rt::natpy_type_id_v<int64_t>);
    delete storage;
    NATPY_CHECK_EQ(run(&rt::ti_detail::origin_of<Held>), Held::natpy_type_origin);
    NATPY_CHECK_EQ(run(&rt::ti_detail::origin_of<Node>), Node::natpy_type_id);
    NATPY_CHECK_EQ(run(&rt::ti_detail::kind_flags_of<Interface>), uint32_t{rt::NATPY_TI_STATELESS});
    NATPY_CHECK_EQ(run(&rt::ti_detail::kind_flags_of<rt::Boxed<bool>>), uint32_t{rt::NATPY_TI_BOX});
    NATPY_CHECK_EQ(run(&rt::natpy_type_nonzero, uint64_t{0}), uint64_t{0x9e3779b97f4a7c15ULL});
    NATPY_CHECK_EQ(run(&rt::natpy_type_nonzero, uint64_t{5}), uint64_t{5});
    using Family = rt::NatpyExceptionFamily<7>;
    NATPY_CHECK_EQ(run(&Family::natpy_type_id), rt::natpy_type_id_v<Family>);

    std::string_view (*const names[])() noexcept = {
        &rt::natpy_fundamental_type_name<int64_t>,        &rt::natpy_fundamental_type_name<double>,
        &rt::natpy_fundamental_type_name<bool>,           &rt::natpy_fundamental_type_name<void>,
        &rt::natpy_fundamental_type_name<char>,           &rt::natpy_fundamental_type_name<signed char>,
        &rt::natpy_fundamental_type_name<unsigned char>,  &rt::natpy_fundamental_type_name<short>,
        &rt::natpy_fundamental_type_name<unsigned short>, &rt::natpy_fundamental_type_name<int>,
        &rt::natpy_fundamental_type_name<unsigned>,       &rt::natpy_fundamental_type_name<unsigned long>,
        &rt::natpy_fundamental_type_name<unsigned long long>, &rt::natpy_fundamental_type_name<float>,
        &rt::natpy_fundamental_type_name<long double>,    &rt::natpy_fundamental_type_name<wchar_t>,
        &rt::natpy_fundamental_type_name<char8_t>,        &rt::natpy_fundamental_type_name<char16_t>,
        &rt::natpy_fundamental_type_name<char32_t>,
        // Of `long` and `long long`, the one `int64_t` is not.
        &rt::natpy_fundamental_type_name<std::conditional_t<std::is_same_v<int64_t, long>, long long, long>>};
    std::set<std::string_view> distinct;
    for (auto* name : names) distinct.insert(name());
    NATPY_CHECK(distinct.size() == std::size(names) && !distinct.contains(""));
}

void test_numbers() {
    using rt::natpy_ck;
    const int64_t max = std::numeric_limits<int64_t>::max();
    const int64_t min = std::numeric_limits<int64_t>::min();
    const auto add = [](natpy_ck a, natpy_ck b) { return run([](natpy_ck x, natpy_ck y) { return x + y; }, a, b); };
    const auto sub = [](natpy_ck a, natpy_ck b) { return run([](natpy_ck x, natpy_ck y) { return x - y; }, a, b); };
    const auto mul = [](natpy_ck a, natpy_ck b) { return run([](natpy_ck x, natpy_ck y) { return x * y; }, a, b); };
    const auto is = [](natpy_ck r, int64_t v) { return !r.bad && r.v == v; };
    const natpy_ck bad(0, true);
    NATPY_CHECK(is(add(2, -3), -1) && add(max, 1).bad && add(min, -1).bad && add(bad, 1).bad && add(1, bad).bad);
    NATPY_CHECK(is(sub(2, 3), -1) && is(sub(2, -3), 5) && sub(max, -1).bad && sub(min, 1).bad && sub(bad, 1).bad &&
                sub(1, bad).bad);
    NATPY_CHECK(is(mul(-2, 3), -6) && is(mul(-2, -3), 6) && is(mul(-2, 0), 0) && is(mul(0, 5), 0) && is(mul(4, -5), -20));
    NATPY_CHECK(mul(min, 2).bad && mul(min, -1).bad && mul(max, 2).bad && mul(max, -2).bad && mul(bad, 1).bad &&
                mul(1, bad).bad);

    NATPY_CHECK_EQ(rt::natpy_native_shr(int32_t{-16}, 2), int32_t{-4});
    NATPY_CHECK_EQ(rt::natpy_native_shr(int32_t{-16}, 40), int32_t{-1});
    int32_t two = 2, three = 3;
    double half = 0.5;
    NATPY_CHECK(rt::natpy_arith_add(two, three) == 5 && rt::natpy_arith_add(two, half) == 2.5);
    NATPY_CHECK(rt::natpy_arith_sub(two, three) == -1 && rt::natpy_arith_sub(two, half) == 1.5);
    NATPY_CHECK(rt::natpy_arith_mul(two, three) == 6 && rt::natpy_arith_mul(two, half) == 1.0);
    NATPY_CHECK(rt::natpy_arith_neg(two) == -2 && rt::natpy_arith_neg(half) == -0.5);
    uint32_t wide = 7;
    NATPY_CHECK(rt::natpy_native_abs(wide) == 7u);

    NATPY_CHECK(raised<rt::ValueError>([] { rt::natpy_float_to_int(1e19); }).find("too large") != std::string::npos);
    NATPY_CHECK(raised<rt::ValueError>([] { rt::natpy_float_to_int(-1e19); }).find("too large") != std::string::npos);
    NATPY_CHECK(raised<rt::ValueError>([] { rt::natpy_round_half_even(1e19); }).find("too large") != std::string::npos);
    NATPY_CHECK(raised<rt::ValueError>([] { rt::natpy_round_half_even(-1e19); }).find("too large") != std::string::npos);
    NATPY_CHECK_EQ(rt::natpy_parse_int(natpy_box(true)), int64_t{1});
    NATPY_CHECK_EQ(rt::natpy_parse_float(natpy_box(true)), 1.0);

    std::vector<double> none, one{3.0}, zeros{0.0, 0.0}, legs{3.0, 4.0};
    NATPY_CHECK_EQ(rt::natpy_rt_vector_norm(none, 0.0), 0.0);
    NATPY_CHECK_EQ(rt::natpy_rt_vector_norm(one, 3.0), 3.0);
    NATPY_CHECK_EQ(rt::natpy_rt_vector_norm(zeros, 0.0), 0.0);
    NATPY_CHECK_EQ(rt::natpy_rt_vector_norm(legs, 4.0), 5.0);
}

void test_threads_and_futures() {
    rt::NatpyRLock lock;
    NATPY_CHECK_EQ(rt::natpy_rt_rlock_release_all(lock), int64_t{0});  // not the caller's

    rt::NatpyBarrier barrier;
    barrier.state = 2;  // running its action
    barrier.count = 2;
    rt::natpy_rt_barrier_reset(barrier);
    NATPY_CHECK_EQ(int(barrier.state), -1);
    rt::natpy_rt_barrier_reset(barrier);  // already broken: its waiters are leaving
    NATPY_CHECK_EQ(int(barrier.state), -1);
    rt::natpy_rt_barrier_finish(barrier, true);  // the reset had decided it
    NATPY_CHECK_EQ(int(barrier.state), -1);
    barrier.state = -2;
    barrier.count = 1;
    rt::natpy_rt_barrier_reset(barrier);
    NATPY_CHECK_EQ(int(barrier.state), -1);
    barrier.state = 0;
    rt::natpy_rt_barrier_reset(barrier);
    NATPY_CHECK_EQ(int(barrier.state), -1);
    barrier.count = 0;
    rt::natpy_rt_barrier_reset(barrier);
    NATPY_CHECK_EQ(int(barrier.state), 0);

    // An arrival during the action waits for the next generation. Nothing shows from outside that it waits already, so
    // it is given some time, more than once.
    for (int round = 0; round < 5; ++round) {
        rt::NatpyBarrier acting;
        acting.state = 2;
        acting.count = 1;
        std::atomic<bool> arriving{false};
        std::thread action([&] {
            while (!arriving) std::this_thread::yield();
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
            rt::natpy_rt_barrier_finish(acting, true);
        });
        arriving = true;
        NATPY_CHECK_EQ(rt::natpy_rt_barrier_arrive(acting, false, 0.0), int64_t{0});
        action.join();
        rt::natpy_rt_barrier_finish(acting, true);
        NATPY_CHECK(acting.state == 0 && acting.count == 0);
    }

    rt::NatpyFutureState pending;
    NATPY_CHECK(!rt::natpy_rt_future_failed(pending));
    rt::NatpyFutureWaiter waiter;
    NATPY_CHECK_EQ(rt::natpy_rt_waiter_wait(waiter, 0, true, rt::natpy_rt_monotonic() - 1), int64_t{0});
    NATPY_CHECK_EQ(rt::natpy_rt_waiter_wait(waiter, 0, true, rt::natpy_rt_monotonic() + 0.01), int64_t{0});

    // A task that shuts its own pool down waits for every worker but the one it runs on.
    rt::NatpyWorkPool pool;
    std::atomic<bool> stopped{false};
    NATPY_CHECK(pool.submit([&] {
        pool.shutdown(true);
        stopped = true;
    }));
    pool.shutdown(true);
    NATPY_CHECK(stopped && !pool.submit([] {}));

    // A daemon's handle goes before it ends.
    std::atomic<bool> let_go{false}, ended{false};
    {
        rt::NatpyThread daemon;
        daemon.daemon = true;
        daemon.th = std::thread([&] {
            while (!let_go) std::this_thread::yield();
            ended = true;
        });
    }
    NATPY_CHECK(!ended);
    let_go = true;
    while (!ended) std::this_thread::yield();

    rt::NatpyThread self;
    self.ident = rt::natpy_rt_thread_ident();
    NATPY_CHECK(rt::natpy_rt_thread_is_current(self));
    rt::natpy_rt_thread_finish(self.exit);
    NATPY_CHECK(!rt::natpy_rt_thread_is_current(self));  // its id is another thread's by now
}

void test_images_and_arguments() {
    // A shared library's address: glibc does not find the program itself by its name.
    NATPY_CHECK(rt::natpy_rt_pin_image(reinterpret_cast<const void*>(&std::free)));
    NATPY_CHECK(!rt::natpy_rt_pin_image(nullptr));
    // Nobody recorded the arguments: the platform's own.
    NATPY_CHECK(rt::natpy_rt_argv_count() >= 1);
    NATPY_CHECK(std::string(rt::natpy_rt_argv_at(0)).find("runtime_objects_test") != std::string::npos);
    NATPY_CHECK_EQ(std::string(rt::natpy_rt_argv_at(-1)), std::string());
    NATPY_CHECK_EQ(std::string(rt::natpy_rt_argv_at(rt::natpy_rt_argv_count())), std::string());
    char word[] = "word";
    char* args[] = {word, nullptr};
    rt::natpy_rt_set_argv(2, args);
    NATPY_CHECK(rt::natpy_rt_argv_count() == 2 && std::string(rt::natpy_rt_argv_at(0)) == "word" &&
                std::string(rt::natpy_rt_argv_at(1)).empty());
    rt::natpy_rt_set_argv(1, nullptr);
    NATPY_CHECK(rt::natpy_rt_argv_count() == 1 && std::string(rt::natpy_rt_argv_at(0)).empty());
}

}  // namespace runtime_objects_test

int main() {
    using namespace runtime_objects_test;
    test_text();
    test_literals();
    test_format_and_percent();
    test_exceptions();
    test_reports_never_raise();
#if defined(NATPY_RT_NO_GC)
    test_object_lifetimes();
#endif
    test_tuples();
    test_generators();
    test_objects_and_handles();
    test_type_tables();
    test_numbers();
    test_threads_and_futures();
    test_images_and_arguments();
    return natpy::test::finish("runtime_objects_test");
}
