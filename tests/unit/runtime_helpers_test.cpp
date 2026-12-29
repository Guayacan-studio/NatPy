// Unit tests of runtime helpers that generated code reaches only through a null handle or a shape few programs have,
// or that the compiler evaluates while it compiles: text, truth, order and equality of a None handle, casts and type
// tests of an `object`, native integers of every width, callables without an identity, and the NTI tables. Built once
// per memory backend, with tests/unit/rt_state_tu.cpp as the state's owner.
#include <array>
#include <cmath>
#include <cstdint>
#include <limits>
#include <optional>
#include <string>
#include <tuple>
#include <vector>

#include "natpy_rt/json_native.h"
#include "natpy_rt/natpy.h"
#include "test_check.h"

namespace runtime_helpers_test {

namespace rt = NatPy::rt;
using rt::Function;
using rt::natpy_box;
using rt::natpy_make_ref;
using rt::natpy_type_hash;
using rt::NullableRef;
using rt::object;
using rt::Ref;

#define RH_CLASS(Name)                                                                       \
    NATPY_RT_TYPE_INFO(Name)                                                                 \
    static constexpr uint64_t natpy_type_id = natpy_type_hash("runtime_helpers_test." #Name); \
    static constexpr bool natpy_primary = true;                                              \
    static constexpr const char* natpy_qualname = #Name;

class Node : public virtual object {
public:
    RH_CLASS(Node)
    explicit Node(int64_t v) : value(v) {}
    int64_t value;
    bool __bool__() { return value != 0; }
    Ref<Node> operator-() { return natpy_make_ref<Node>(-value); }
    Ref<Node> operator+() { return natpy_make_ref<Node>(value); }
    Ref<Node> operator~() { return natpy_make_ref<Node>(~value); }
};
class Other : public virtual object {
public:
    RH_CLASS(Other)
};

// Stands for `builtins::str`: made from a literal, with text of its own.
class Text : public virtual object {
public:
    RH_CLASS(Text)
    explicit Text(rt::StaticStr s) : storage(s) {}
    std::string_view bytes() const { return storage.bytes(); }
    rt::StringStorage storage;
};

template <typename E, typename F>
bool raises(F&& run) {
    try {
        run();
    } catch (rt::NatpyThrown& thrown) {
        return rt::natpy_isa<E>(thrown.exc.get());
    }
    return false;
}

// The null `Ref` a move leaves behind.
template <typename T>
Ref<T> moved_from(Ref<T> r) {
    Ref<T> taken(std::move(r));
    return r;
}

void test_text_of_none() {
    const Ref<Node> null = moved_from(natpy_make_ref<Node>(1));
    NATPY_CHECK(!null);
    NATPY_CHECK_EQ(rt::natpy_repr_utf8(null), std::string("None"));
    NATPY_CHECK_EQ(rt::natpy_str_utf8(null), std::string("None"));
    Node* const none = nullptr;
    NATPY_CHECK_EQ(rt::natpy_repr_utf8(none), std::string("None"));
    NATPY_CHECK_EQ(rt::natpy_str_utf8(none), std::string("None"));
    NATPY_CHECK_EQ(rt::natpy_format_utf8(none, ""), std::string("None"));
    NATPY_CHECK_EQ(rt::natpy_format_utf8(null, ""), std::string("None"));
    NATPY_CHECK_EQ(rt::natpy_format_utf8(nullptr, ""), std::string("None"));
    NATPY_CHECK(raises<rt::TypeError>([&] { rt::natpy_format_utf8(none, ">4"); }));
    NATPY_CHECK(raises<rt::TypeError>([&] { rt::natpy_format_utf8(nullptr, ">4"); }));

    const Ref<object> held = natpy_box(int64_t{4});
    NATPY_CHECK_EQ(rt::natpy_str_utf8(held.get()), std::string("4"));
    NATPY_CHECK_EQ(rt::natpy_str_utf8(*held), std::string("4"));
    NATPY_CHECK_EQ(rt::natpy_repr_utf8(*held), std::string("4"));
    NATPY_CHECK_EQ(rt::natpy_format_utf8(*held, ">3"), std::string("  4"));


    NATPY_CHECK_EQ(rt::natpy_repr_utf8(std::numeric_limits<float>::quiet_NaN()), std::string("nan"));
    NATPY_CHECK_EQ(rt::natpy_repr_utf8(-std::numeric_limits<float>::infinity()), std::string("-inf"));
    NATPY_CHECK_EQ(rt::natpy_repr_utf8(-0.1f), std::string("-0.1"));
}

void test_operators_on_none() {
    const Ref<Node> null = moved_from(natpy_make_ref<Node>(1));
    const Ref<Node> node = natpy_make_ref<Node>(5);
    NATPY_CHECK(raises<rt::NullPointerException>([&] { -null; }));
    NATPY_CHECK(raises<rt::NullPointerException>([&] { +null; }));
    NATPY_CHECK(raises<rt::NullPointerException>([&] { ~null; }));
    NATPY_CHECK_EQ((-node)->value, int64_t{-5});
    NATPY_CHECK_EQ((+node)->value, int64_t{5});
    NATPY_CHECK_EQ((~node)->value, int64_t{-6});
    NATPY_CHECK(!rt::natpy_truthy(null));
    NATPY_CHECK(rt::natpy_truthy(node));

    const rt::PythonEquator equal;
    const rt::PythonHasher hash;
    NATPY_CHECK(!equal(null, node));
    NATPY_CHECK(!equal(node, null));
    NATPY_CHECK(equal(null, null));
    NATPY_CHECK_EQ(hash(null), size_t{0});

    const NullableRef<Node> none;
    const NullableRef<Node> some(node);
    NATPY_CHECK(!(none == node));
    NATPY_CHECK(some == node);
    NATPY_CHECK(node == some);
    NATPY_CHECK(!(node == none));
    NATPY_CHECK(none != node);
    NATPY_CHECK(!(some != node));
    NATPY_CHECK(node != none);
    NATPY_CHECK(!(node != some));
}

void test_type_tests() {
    const Ref<object> node = natpy_make_ref<Node>(1);
    object* const none = nullptr;
    NATPY_CHECK(!rt::natpy_exact_is<Node>(none));
    NATPY_CHECK(rt::natpy_exact_is<Node>(node.get()));
    NATPY_CHECK(!rt::natpy_exact_is<Other>(node.get()));
    NATPY_CHECK(rt::natpy_exact_type_info(none) == nullptr);
    NATPY_CHECK(rt::natpy_try_cast_dynamic(none, rt::natpy_type_info<Node>()) == nullptr);
    NATPY_CHECK_EQ(rt::natpy_own_compare(none, node.get(), rt::NATPY_BELOW_LT), -1);
    NATPY_CHECK_EQ(rt::natpy_right_first_compare(none, node.get(), rt::NATPY_BELOW_LT), -1);
    NATPY_CHECK_EQ(rt::natpy_right_first_compare(node.get(), none, rt::NATPY_BELOW_LT), -1);

    const Ref<rt::type> of_int = rt::natpy_int_class();
    const Ref<rt::type> of_bool = rt::natpy_bool_class();
    const Ref<rt::type> undescribed = rt::natpy_none_class();
    const rt::type* const no_class = nullptr;
    NATPY_CHECK(!rt::natpy_isinstance_type(no_class, node.get()));
    NATPY_CHECK(!rt::natpy_isinstance_type(undescribed.get(), node.get()));
    NATPY_CHECK(!rt::natpy_isinstance_type(of_int.get(), none));
    NATPY_CHECK(!rt::natpy_isinstance_type(of_int.get(), node.get()));
    NATPY_CHECK(!rt::natpy_isinstance_type_value<int64_t>(no_class));
    NATPY_CHECK(!rt::natpy_isinstance_type_value<int64_t>(undescribed.get()));
    NATPY_CHECK(rt::natpy_isinstance_type_value<int64_t>(of_int.get()));
    NATPY_CHECK(rt::natpy_isinstance_type_value<int64_t>(object::s__class__().get()));
    NATPY_CHECK(rt::natpy_isinstance_type_value<bool>(of_int.get()));
    NATPY_CHECK(!rt::natpy_isinstance_type_value<int64_t>(of_bool.get()));
    NATPY_CHECK(!rt::natpy_issubclass(no_class, of_int.get()));
    NATPY_CHECK(!rt::natpy_issubclass(of_int.get(), no_class));
}

void test_casts_of_objects() {
    using Pair = std::tuple<int64_t, double>;
    const Ref<object> pair = natpy_box(Pair{1, 2.5});
    const Ref<object> one = natpy_box(int64_t{1});
    const Ref<object> truth = natpy_box(true);
    NATPY_CHECK(rt::natpy_cast_object<Pair>(pair) == Pair(1, 2.5));
    NATPY_CHECK((rt::natpy_cast_object<std::tuple<double, double>>(pair) == std::tuple<double, double>(1.0, 2.5)));
    NATPY_CHECK(raises<rt::ValueError>([&] { rt::natpy_cast_object<std::tuple<int64_t>>(pair); }));
    NATPY_CHECK(raises<rt::ValueError>([&] { rt::natpy_cast_object<Pair>(one); }));
    NATPY_CHECK(raises<rt::ValueError>([&] { rt::natpy_cast_object<Pair>(moved_from(natpy_box(Pair{1, 2.5}))); }));
    NATPY_CHECK_EQ(rt::natpy_cast_object<double>(truth), 1.0);
    NATPY_CHECK_EQ(rt::natpy_cast_object<double>(natpy_box(false)), 0.0);

    // From another static type.
    NATPY_CHECK(rt::natpy_cast_object<std::optional<int64_t>>(int64_t{3}) == std::optional<int64_t>(3));
    NATPY_CHECK_EQ(rt::natpy_cast_object<double>(std::optional<double>(1.5)), 1.5);
    NATPY_CHECK(raises<rt::NullPointerException>([] { rt::natpy_cast_object<double>(std::optional<double>()); }));
    const Ref<Node> node = natpy_make_ref<Node>(1);
    NATPY_CHECK(rt::natpy_cast_object<NullableRef<object>>(node).get() == static_cast<object*>(node.get()));

    using rt::natpy_object_holds;
    const NullableRef<object> none;
    const NullableRef<object> some(one);
    const NullableRef<object> tuple(pair);
    NATPY_CHECK(!natpy_object_holds<int64_t>(none));
    NATPY_CHECK(natpy_object_holds<int64_t>(some));
    NATPY_CHECK(natpy_object_holds<std::optional<int64_t>>(none));
    NATPY_CHECK(natpy_object_holds<std::optional<int64_t>>(some));
    NATPY_CHECK(!natpy_object_holds<std::optional<double>>(some));
    NATPY_CHECK(natpy_object_holds<NullableRef<Node>>(none));
    NATPY_CHECK(natpy_object_holds<NullableRef<Node>>(NullableRef<object>(Ref<object>(node))));
    NATPY_CHECK(!natpy_object_holds<NullableRef<Node>>(some));
    NATPY_CHECK(natpy_object_holds<Pair>(tuple));
    NATPY_CHECK((natpy_object_holds<std::tuple<std::optional<int64_t>, double>>(tuple)));
    NATPY_CHECK((!natpy_object_holds<std::tuple<double, double>>(tuple)));
    NATPY_CHECK((!natpy_object_holds<std::tuple<double, std::optional<double>>>(tuple)));
    NATPY_CHECK((!natpy_object_holds<std::tuple<int64_t>>(tuple)));
    NATPY_CHECK((!natpy_object_holds<std::tuple<int64_t, double, bool>>(tuple)));
    NATPY_CHECK(!natpy_object_holds<Pair>(some));

    // What an erased generic method returned, a tuple item by item.
    using Erased = std::tuple<Ref<object>, NullableRef<object>>;
    const auto back = rt::natpy_unerased<std::tuple<int64_t, std::optional<bool>>>(Erased{one, NullableRef<object>(truth)});
    NATPY_CHECK(back == std::make_tuple(int64_t{1}, std::optional<bool>(true)));
}

void test_dynamic_equality_and_order() {
    const Ref<object> one = natpy_box(int64_t{1});
    const Ref<object> pair = natpy_box(std::tuple<int64_t, bool>{1, true});
    object* const none = nullptr;
    NATPY_CHECK(!rt::natpy_tuple_objects_eq(none, pair.get()));
    NATPY_CHECK(!rt::natpy_tuple_objects_eq(pair.get(), none));
    NATPY_CHECK(!rt::natpy_tuple_objects_eq(one.get(), pair.get()));
    NATPY_CHECK(!rt::natpy_tuple_objects_eq(pair.get(), one.get()));
    NATPY_CHECK(!pair->natpy_dynamic_eq(none));
    NATPY_CHECK(!pair->natpy_dynamic_eq(one.get()));
    NATPY_CHECK(raises<rt::TypeError>([&] { rt::natpy_dynamic_order(none, one.get(), "<"); }));
    NATPY_CHECK(raises<rt::TypeError>([&] { rt::natpy_dynamic_order(one.get(), none, "<"); }));
    NATPY_CHECK(raises<rt::TypeError>([&] { rt::natpy_dynamic_order(none, none, ">="); }));
}

template <typename T>
void check_native_integer() {
    using Limits = std::numeric_limits<T>;
    const T max = Limits::max();
    const T min = Limits::min();
    NATPY_CHECK_EQ(rt::natpy_native_shl(T(1), 3), T(8));
    NATPY_CHECK_EQ(rt::natpy_native_shl(T(1), 64), T(0));
    NATPY_CHECK_EQ(rt::natpy_native_shr(max, 1), T(max / 2));
    NATPY_CHECK_EQ(rt::natpy_native_shr(max, uint64_t{64}), T(0));
    NATPY_CHECK_EQ(rt::natpy_native_shr(min, 64), Limits::is_signed ? T(-1) : T(0));
    NATPY_CHECK(raises<rt::ValueError>([] { rt::natpy_native_shl(T(1), -1); }));
    NATPY_CHECK(raises<rt::ValueError>([] { rt::natpy_native_shr(T(1), -1); }));
    NATPY_CHECK(rt::natpy_native_abs(T(5)) == 5);
    if constexpr (Limits::is_signed) NATPY_CHECK(rt::natpy_native_abs(T(-5)) == 5);
    NATPY_CHECK(rt::natpy_arith_add(T(2), T(3)) == 5);
    NATPY_CHECK(rt::natpy_arith_sub(T(3), T(2)) == 1);
    NATPY_CHECK(rt::natpy_arith_mul(T(3), T(2)) == 6);
    NATPY_CHECK(static_cast<T>(rt::natpy_arith_neg(T(1))) == static_cast<T>(-1));
    NATPY_CHECK_EQ(rt::natpy_native_ifloordiv(T(7), T(2)), T(3));
    NATPY_CHECK_EQ(rt::natpy_native_imod(T(7), T(2)), T(1));
    NATPY_CHECK_EQ(rt::natpy_native_imod(T(7), static_cast<T>(-1)), Limits::is_signed ? T(0) : T(7));
    // rt_state_tu.cpp's throwers raise the runtime's own ValueError.
    NATPY_CHECK(raises<rt::ValueError>([] { rt::natpy_native_ifloordiv(T(7), T(0)); }));
    NATPY_CHECK(raises<rt::ValueError>([] { rt::natpy_native_imod(T(7), T(0)); }));
    NATPY_CHECK_EQ(rt::natpy_native_ipow(T(3), 4), T(81));
    NATPY_CHECK_EQ(rt::natpy_native_ipow(T(1), -1), T(1));
    NATPY_CHECK_EQ(rt::natpy_native_ipow(T(3), -1), T(0));
}

void test_native_integers() {
    check_native_integer<int8_t>();
    check_native_integer<uint8_t>();
    check_native_integer<int16_t>();
    check_native_integer<uint16_t>();
    check_native_integer<int32_t>();
    check_native_integer<uint32_t>();
    check_native_integer<int64_t>();
    check_native_integer<uint64_t>();
    NATPY_CHECK_EQ(rt::natpy_native_index(uint64_t{7}), int64_t{7});
    NATPY_CHECK(raises<rt::IndexError>([] { rt::natpy_native_index(uint64_t{1} << 63); }));
    NATPY_CHECK_EQ(rt::natpy_native_index(int8_t{-7}), int64_t{-7});
    NATPY_CHECK_EQ(rt::natpy_native_fmod(6.0, 3.0), 0.0);
    NATPY_CHECK_EQ(rt::natpy_native_fmod(-7.0, 3.0), 2.0);
    NATPY_CHECK_EQ(rt::natpy_native_ffloordiv(-7.0, 2.0), -4.0);

    // An integer `**` whose exponent the checker could not see to be negative.
    NATPY_CHECK(raises<rt::ValueError>([] { rt::natpy_int_pow(0, -1); }));
    NATPY_CHECK(raises<rt::ValueError>([] { rt::natpy_int_pow(2, -1); }));
    int64_t out = 0;
    NATPY_CHECK(rt::natpy_mul_overflows(-1, INT64_MIN, &out));
    NATPY_CHECK(rt::natpy_mul_overflows(INT64_MIN, -1, &out));
    NATPY_CHECK(!rt::natpy_mul_overflows(-1, 5, &out) && out == -5);
}

int64_t twice(int64_t n) { return n * 2; }

void test_callables() {
    using Fn = Function<int64_t(int64_t)>;
    const Fn empty;
    const Fn named(twice);
    const Fn lambda([](int64_t n) { return n + 1; });
    int64_t (*const no_function)(int64_t) = nullptr;
    NATPY_CHECK(!empty);
    NATPY_CHECK(!Fn(nullptr));
    NATPY_CHECK(rt::natpy_function_identity(no_function).kind == rt::NatpyCallableIdentity::Kind::None);
    NATPY_CHECK(!Function<double(int64_t)>(empty));
    NATPY_CHECK_EQ(Function<double(int64_t)>(named)(2), 4.0);
    NATPY_CHECK(rt::natpy_truthy(named) && !rt::natpy_truthy(empty));

    const rt::PythonEquator equal;
    const rt::PythonHasher hash;
    NATPY_CHECK(equal(empty, empty));
    NATPY_CHECK(!equal(empty, named));
    NATPY_CHECK(!equal(named, empty));
    NATPY_CHECK(equal(named, twice));
    NATPY_CHECK(equal(twice, named));
    NATPY_CHECK(!equal(named, lambda));
    NATPY_CHECK(!equal(lambda, named));
    NATPY_CHECK(raises<rt::ValueError>([&] { equal(lambda, lambda); }));
    NATPY_CHECK_EQ(hash(empty), size_t{0});
    NATPY_CHECK_EQ(hash(named), hash(Fn(twice)));
    NATPY_CHECK(raises<rt::ValueError>([&] { hash(lambda); }));
}

void test_type_id_tables() {
    NATPY_CHECK(rt::natpy_type_nonzero(0) != 0);
    NATPY_CHECK_EQ(rt::natpy_type_nonzero(5), uint64_t{5});
    std::vector<std::string_view> names{
        rt::natpy_fundamental_type_name<int64_t>(),        rt::natpy_fundamental_type_name<double>(),
        rt::natpy_fundamental_type_name<bool>(),           rt::natpy_fundamental_type_name<void>(),
        rt::natpy_fundamental_type_name<char>(),           rt::natpy_fundamental_type_name<signed char>(),
        rt::natpy_fundamental_type_name<unsigned char>(),  rt::natpy_fundamental_type_name<short>(),
        rt::natpy_fundamental_type_name<unsigned short>(), rt::natpy_fundamental_type_name<int>(),
        rt::natpy_fundamental_type_name<unsigned>(),       rt::natpy_fundamental_type_name<unsigned long>(),
        rt::natpy_fundamental_type_name<unsigned long long>(), rt::natpy_fundamental_type_name<float>(),
        rt::natpy_fundamental_type_name<long double>(),    rt::natpy_fundamental_type_name<wchar_t>(),
        rt::natpy_fundamental_type_name<char8_t>(),        rt::natpy_fundamental_type_name<char16_t>(),
        rt::natpy_fundamental_type_name<char32_t>()};
    // Of `long` and `long long`, the one `int64_t` is not.
    using Wide = std::conditional_t<std::is_same_v<int64_t, long>, long long, long>;
    names.push_back(rt::natpy_fundamental_type_name<Wide>());
    for (size_t i = 0; i < names.size(); ++i) {
        NATPY_CHECK(!names[i].empty());
        for (size_t j = 0; j < i; ++j) NATPY_CHECK(names[i] != names[j]);
    }
    NATPY_CHECK(rt::natpy_fundamental_type_name<Node>().empty());
    NATPY_CHECK_EQ(std::string(rt::natpy_ti_name<Node>()), std::string("Node"));
    NATPY_CHECK_EQ(std::string(rt::natpy_ti_name<int64_t>()), std::string("<unnamed>"));
    NATPY_CHECK_EQ(rt::ti_detail::kind_flags_of<Node>(), uint32_t{0});
    NATPY_CHECK_EQ(rt::ti_detail::kind_flags_of<rt::Boxed<bool>>(), uint32_t{rt::NATPY_TI_BOX});
    NATPY_CHECK_EQ(rt::ti_detail::origin_of<Node>(), Node::natpy_type_id);

    // A duplicate id once, an occupied slot's first entry in the table, later ones after it.
    const auto plan = rt::ti_detail::plan_secondary(std::array<uint64_t, 5>{3, 64 + 3, 3, 1, 128 + 3});
    NATPY_CHECK_EQ(plan.n, size_t{4});
    NATPY_CHECK_EQ(plan.bitmap, uint64_t{(1u << 3) | (1u << 1)});
    NATPY_CHECK_EQ(plan.collision, uint64_t{1u << 3});
    NATPY_CHECK((plan.ids == std::array<uint64_t, 5>{1, 3, 64 + 3, 128 + 3, 0}));
    NATPY_CHECK((plan.source == std::array<size_t, 5>{3, 0, 1, 4, 0}));

    const rt::natpy_type_storage<Node> storage;
    NATPY_CHECK_EQ(storage.info.id, Node::natpy_type_id);
    NATPY_CHECK(storage.info.chain_ids == storage.chain);
    NATPY_CHECK_EQ(storage.chain[0], object::natpy_type_id);
}

template <typename F>
std::string raised_text(F&& run) {
    try {
        run();
    } catch (rt::NatpyThrown& thrown) {
        return rt::natpy_exception_str_utf8(thrown.exc.get()) + " " + rt::natpy_exception_repr_utf8(thrown.exc.get());
    }
    return "nothing raised";
}

// What glue code raises with a C++ string or a literal (exceptions.md).
void test_exceptions_of_glue() {
    const std::string text = "it's";
    NATPY_CHECK_EQ(raised_text([&] { rt::natpy_raise(natpy_make_ref<rt::KeyError>(text)); }),
                   std::string("\"it's\" KeyError(\"it's\")"));
    NATPY_CHECK_EQ(raised_text([&] { rt::natpy_raise(natpy_make_ref<rt::AssertionError>(text)); }),
                   std::string("it's AssertionError(\"it's\")"));
    NATPY_CHECK_EQ(raised_text([] { rt::natpy_raise_lit<rt::ValueError, Text>(rt::StaticStr{"m", 1, 1}); }),
                   std::string("m ValueError('m')"));
    const Ref<rt::Exception> e = natpy_make_ref<rt::Exception>(rt::natpy_exception_args(int64_t{1}, int64_t{2}));
    e->__init__(std::string("later"));
    NATPY_CHECK_EQ(e->message(), std::string("later"));
    NATPY_CHECK(!e->natpy_args().has_value());
}

void test_static_strings() {
    const rt::StaticStr ab{"ab", 2, 2};
    const rt::StaticStr abc{"abc", 3, 3};
    const rt::StringStorage stored(abc);
    NATPY_CHECK(ab == ab && !(ab == abc) && ab < abc);
    NATPY_CHECK(abc.contains(ab) && !ab.contains(abc));
    NATPY_CHECK(abc.equals(stored) && !ab.equals(stored) && stored.equals(abc));
    NATPY_CHECK(ab.compare(stored) < 0 && stored.compare(ab) > 0);
    NATPY_CHECK(abc.contains(stored) && !ab.contains(stored) && stored.contains(ab));
    NATPY_CHECK_EQ(stored.len(), size_t{3});
}

rt::GeneratorImpl<std::string> two_words() {
    co_yield "a";
    co_yield "bcd";
}

void test_generator_iterator() {
    auto words = two_words();
    auto it = words.begin();
    NATPY_CHECK_EQ(it->size(), size_t{1});
    it++;
    NATPY_CHECK_EQ(it->size(), size_t{3});
    ++it;
    NATPY_CHECK(it == words.end());
}

void test_json_plain_bytes() {
    const std::array<uint8_t, 256> table = rt::json_rt::plain_table();
    NATPY_CHECK(table == rt::json_rt::kPlain);
    NATPY_CHECK_EQ(int{table['a']}, 3);
    NATPY_CHECK_EQ(int{table['"']}, 0);
    NATPY_CHECK_EQ(int{table['\\']}, 0);
    NATPY_CHECK_EQ(int{table[0x1F]}, 0);
    NATPY_CHECK_EQ(int{table[0xC3]}, 1);
}

// `builtins._NoneType` as these helpers see it: None as a type argument's value.
struct NoneValue {
    using natpy_none_value = void;
};

void test_none_values() {
    NATPY_CHECK(rt::natpy_is_none(std::optional<NoneValue>(NoneValue{})));
    NATPY_CHECK(rt::natpy_is_none(std::optional<NoneValue>()));
    NATPY_CHECK(!rt::natpy_is_none(std::optional<int64_t>(3)));
    NATPY_CHECK(rt::natpy_to_nullable_object(NoneValue{}).is_none());
    NATPY_CHECK(rt::natpy_same_object(NoneValue{}, NoneValue{}));
    NATPY_CHECK(rt::PythonHasher{}(nullptr) == 0);
}

}  // namespace runtime_helpers_test

int main() {
    using namespace runtime_helpers_test;
    test_text_of_none();
    test_operators_on_none();
    test_type_tests();
    test_casts_of_objects();
    test_dynamic_equality_and_order();
    test_native_integers();
    test_callables();
    test_type_id_tables();
    test_exceptions_of_glue();
    test_static_strings();
    test_generator_iterator();
    test_json_plain_bytes();
    test_none_values();
    return natpy::test::finish("runtime_helpers_test");
}
