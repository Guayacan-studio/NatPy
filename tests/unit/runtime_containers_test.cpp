// Unit tests of the comparisons, searches and conversions behind the containers (natpy_rt/collections.h), over small
// containers of the shape the stdlib's have: the operands few programs combine (two element types, a None container, an
// order that decides nothing) and the helpers generated code calls with types of its own. Built once per memory
// backend, with tests/unit/rt_state_tu.cpp as the state's owner.
#include <cmath>
#include <cstdint>
#include <limits>
#include <optional>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "natpy_rt/natpy.h"
#include "test_check.h"

namespace runtime_containers_test {

namespace rt = NatPy::rt;
using rt::natpy_box;
using rt::natpy_make_ref;
using rt::NullableRef;
using rt::object;
using rt::Ref;

#define RC_CLASS(Name, Id)                                                   \
    NATPY_RT_TYPE_INFO(Name)                                                 \
    static constexpr uint64_t natpy_type_id = Id;                            \
    static constexpr bool natpy_primary = true;                              \
    static constexpr const char* natpy_qualname = #Name;
#define RC_PLAIN(Name) RC_CLASS(Name, rt::natpy_type_hash("runtime_containers_test." #Name))
#define RC_GENERIC(Name, ...)                                                                    \
    RC_CLASS(Name, rt::natpy_type_mix(rt::natpy_type_hash("runtime_containers_test." #Name), __VA_ARGS__))

class Node : public virtual object {
public:
    RC_PLAIN(Node)
    explicit Node(int64_t v) : value(v) {}
    int64_t value;
};
class SubNode : public Node {
public:
    NATPY_RT_TYPE_INFO(SubNode)
    static constexpr uint64_t natpy_type_id = rt::natpy_type_hash("runtime_containers_test.SubNode");
    static constexpr bool natpy_primary = true;
    using natpy_bases = rt::natpy_type_list<Node>;
    static constexpr const char* natpy_qualname = "SubNode";
    explicit SubNode(int64_t v) : Node(v) {}
};
// Equal to every object, which a class with the default `__eq__` leaves to it; one hash for all.
class Any : public virtual object {
public:
    RC_PLAIN(Any)
    bool operator==(const Ref<object>&) { return true; }
    int64_t __hash__() { return 7; }
};
// Equal to nothing, with the hash of the class above.
class Nothing : public virtual object {
public:
    RC_PLAIN(Nothing)
    bool operator==(const Ref<object>&) { return false; }
    int64_t __hash__() { return 7; }
};

template <typename T>
class List : public virtual object {
public:
    RC_GENERIC(List, rt::natpy_type_id_v<T>)
    template <typename... U>
    explicit List(U... items) { (natpy_append(T(items)), ...); }
    void natpy_append(T v) { _data.push_back(std::move(v)); }
    void append(const T& v) { natpy_append(v); }
    size_t len() const { return _data.size(); }
    auto begin() const { return _data.begin(); }
    auto end() const { return _data.end(); }
    T getitem(int64_t i) const { return *(_data.begin() + i); }
    rt::ListStorage<T> _data;
};
template <typename T, typename... U>
Ref<List<T>> list_of(U... items) { return natpy_make_ref<List<T>>(items...); }

template <typename K, typename V>
class Dict : public virtual object {
public:
    RC_GENERIC(Dict, rt::natpy_type_id_v<K>, rt::natpy_type_id_v<V>)
    Ref<Dict> with(K k, V v) {
        _items.insert_or_assign(std::move(k), std::move(v));
        return rt::natpy_self_ref<Dict>(this);
    }
    size_t len() const { return _items.size(); }
    auto begin() const { return _items.begin(); }
    auto end() const { return _items.end(); }
    bool contains_key(const K& k) const { return _items.find(k) != _items.end(); }
    V getitem(const K& k) const { return _items.find(k)->second; }
    rt::MapStorage<K, V> _items;
};
template <typename K, typename V>
class Ordered : public virtual object {
public:
    RC_GENERIC(Ordered, rt::natpy_type_id_v<K>, rt::natpy_type_id_v<V>)
    Ordered(Ref<List<K>> keys, Ref<Dict<K, V>> data) : _keys(std::move(keys)), _data(std::move(data)) {}
    Ref<List<K>> _keys;
    Ref<Dict<K, V>> _data;
};

// A `tuple[T, ...]`.
template <typename T>
class VarTuple : public virtual object {
public:
    RC_GENERIC(VarTuple, rt::natpy_type_id_v<T>)
    template <typename... U>
    static Ref<VarTuple> natpy_from_fixed(const std::tuple<U...>& t) {
        Ref<VarTuple> made = natpy_make_ref<VarTuple>();
        std::apply([&](const auto&... e) { (made->_data.push_back(T(e)), ...); }, t);
        return made;
    }
    template <typename... U>
    bool natpy_equals_fixed(const std::tuple<U...>& t) const {
        return rt::natpy_seq_equal(rt::natpy_self_ref<VarTuple>(const_cast<VarTuple*>(this)), natpy_from_fixed(t));
    }
    bool operator==(const Ref<VarTuple>& other) { return natpy_equals(*other); }
    bool natpy_equals(const VarTuple& other) const { return std::equal(begin(), end(), other.begin(), other.end()); }
    bool natpy_is_tuple() const override { return true; }
    bool natpy_tuple_visit(rt::NatpyTupleVisitor& v) override {
        v.natpy_tuple_size(len());
        for (const T& item : _data) v.natpy_tuple_item(rt::natpy_as_object(item));
        return true;
    }
    size_t len() const { return _data.size(); }
    auto begin() const { return _data.begin(); }
    auto end() const { return _data.end(); }
    rt::ListStorage<T> _data;
};

struct Money {
    using natpy_type_self = Money;
    static constexpr uint64_t natpy_type_id = rt::natpy_type_hash("runtime_containers_test.Money");
    int64_t cents = 0;
    bool operator==(const Money&) const = default;
};
struct Opaque {
    using natpy_type_self = Opaque;
    static constexpr uint64_t natpy_type_id = rt::natpy_type_hash("runtime_containers_test.Opaque");
    int64_t n = 0;
};
// Ordered by a `<` that never holds.
struct Unordered {
    using natpy_type_self = Unordered;
    static constexpr uint64_t natpy_type_id = rt::natpy_type_hash("runtime_containers_test.Unordered");
    int64_t n = 0;
    bool operator==(const Unordered& o) const { return n == o.n; }
    bool operator<(const Unordered&) const { return false; }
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

void test_hashes() {
    constexpr uint64_t mask = 2870177450012600261ULL ^ 3527539ULL;
    NATPY_CHECK_EQ(rt::PythonHasher::tuple_hash_finish(~uint64_t{0} - (2 ^ mask), 2), size_t{1546275796});
    const rt::PythonHasher hash;
    NATPY_CHECK_EQ(hash.hash_element(int32_t{5}), hash(int64_t{5}));
    NATPY_CHECK_EQ(rt::natpy_py_hash(moved_from(natpy_make_ref<Node>(1))), size_t{0});
    const Opaque opaque;
    NATPY_CHECK_EQ(rt::natpy_boxed_hash(opaque), std::hash<const void*>()(&opaque));
}

void test_numbers() {
    NATPY_CHECK(run(&rt::natpy_int_lt<bool, char>, false, 'a'));
    NATPY_CHECK(!run(&rt::natpy_int_lt<bool, int64_t>, true, int64_t{1}));
    NATPY_CHECK(run(&rt::natpy_int_le<int64_t, uint64_t>, int64_t{-1}, uint64_t{0}));
    NATPY_CHECK(!run(&rt::natpy_int_le<uint8_t, int64_t>, uint8_t{1}, int64_t{0}));
    NATPY_CHECK(run(&rt::natpy_int_float_order<uint64_t>, std::numeric_limits<uint64_t>::max(), 0x1p64) < 0);
    NATPY_CHECK(run(&rt::natpy_int_float_order<int64_t>, std::numeric_limits<int64_t>::max(), 0x1p63) < 0);
    NATPY_CHECK(!rt::natpy_numeric_key<int64_t>(-1e300).has_value());
    NATPY_CHECK(!rt::natpy_numeric_key<int64_t>(1e300).has_value());
}

void test_objects_of_values() {
    const Ref<object> one = natpy_box(int64_t{1});
    const Ref<object> pair = natpy_box(std::tuple<int64_t, int64_t>{1, 2});
    const Ref<object> single = natpy_box(std::tuple<int64_t>{1});
    NATPY_CHECK(!rt::natpy_tuple_objects_eq(pair.get(), single.get()));
    // 0 or 1, and -1 for an operand it has no answer for.
    NATPY_CHECK_EQ(rt::natpy_boxed_eq(Money{3}, natpy_box(Money{3}).get()), 1);
    NATPY_CHECK_EQ(rt::natpy_boxed_eq(Money{3}, natpy_box(Money{4}).get()), 0);
    NATPY_CHECK_EQ(rt::natpy_boxed_eq(Money{1}, one.get()), -1);
    NATPY_CHECK_EQ(rt::natpy_boxed_eq(Opaque{1}, one.get()), -1);
    NATPY_CHECK_EQ(rt::natpy_boxed_eq(int64_t{1}, natpy_box(1.5).get()), 0);
    NATPY_CHECK_EQ(rt::natpy_boxed_eq(int64_t{1}, natpy_box(Money{1}).get()), -1);
    NATPY_CHECK_EQ(rt::natpy_boxed_eq(std::tuple<int64_t, int64_t>{1, 2}, one.get()), -1);
    const Ref<Any> any = natpy_make_ref<Any>();
    NATPY_CHECK(!rt::natpy_dynamic_eq_of(any.get(), nullptr));
    NATPY_CHECK_EQ(rt::natpy_eq_answer_of(any.get(), nullptr), -1);
    const auto numbers = VarTuple<int64_t>::natpy_from_fixed(std::tuple<int, int>{1, 2});
    NATPY_CHECK(!rt::natpy_dynamic_eq_of(numbers.get(), nullptr));
    NATPY_CHECK(!rt::natpy_dynamic_eq_of(numbers.get(), one.get()));
    NATPY_CHECK(rt::natpy_dynamic_eq_of(numbers.get(), pair.get()));  // a tuple of another shape, item by item
    NATPY_CHECK(rt::natpy_dynamic_eq_of(any.get(), one.get()));

    const NullableRef<object> truth(natpy_box(true));
    NATPY_CHECK(rt::natpy_key_from_object<std::optional<int64_t>>(NullableRef<object>(one)) ==
                std::optional<std::optional<int64_t>>(std::optional<int64_t>(1)));
    NATPY_CHECK(!rt::natpy_key_from_object<std::optional<int64_t>>(NullableRef<object>(pair)).has_value());
    NATPY_CHECK(rt::natpy_key_from_object<std::optional<int64_t>>(NullableRef<object>()) ==
                std::optional<std::optional<int64_t>>(std::in_place, std::nullopt));
    NATPY_CHECK(rt::natpy_key_from_object<double>(truth) == std::optional<double>(1.0));
    NATPY_CHECK(rt::natpy_key_from_object<Money>(NullableRef<object>(natpy_box(Money{3}))) == std::optional<Money>(Money{3}));
    NATPY_CHECK(!rt::natpy_key_from_object<Money>(truth).has_value());
}

void test_values_as_objects() {
    const Ref<Node> node = natpy_make_ref<Node>(1);
    Node* const none = nullptr;
    NATPY_CHECK(rt::natpy_as_object(node.get()).get() == static_cast<object*>(node.get()));
    NATPY_CHECK(rt::natpy_as_object(none).is_none() && rt::natpy_as_object(nullptr).is_none());
    NATPY_CHECK(rt::natpy_as_object(std::optional<int64_t>()).is_none());
    NATPY_CHECK_EQ(rt::natpy_as_object(std::optional<int64_t>(4))->natpy_dynamic_str_utf8(), std::string("4"));

    // Which elements a search among Nones can find.
    const auto possible = []<typename X>(const X& x) {
        return rt::NatpyEqMatcher<std::nullptr_t, X>{x, std::nullopt}.possible();
    };
    NATPY_CHECK(possible(nullptr) && possible(std::optional<int64_t>()) && !possible(std::optional<int64_t>(1)));
}

void test_same_object() {
    int64_t here = 1, there = 1;
    int64_t* const at = &here;
    int64_t* const other = &there;
    NATPY_CHECK(rt::natpy_same_object(at, at));
    NATPY_CHECK(!rt::natpy_same_object(at, other));
    const Ref<Node> node = natpy_make_ref<Node>(1);
    NATPY_CHECK(rt::natpy_same_object(node.get(), node));
    NATPY_CHECK(!rt::natpy_same_object(node, natpy_make_ref<Node>(1).get()));
    NATPY_CHECK(!rt::natpy_same_object(std::tuple<int64_t>{1}, std::tuple<int64_t, int64_t>{1, 1}));
    NATPY_CHECK(rt::natpy_same_object(int64_t{1}, int32_t{1}));
    NATPY_CHECK(!rt::natpy_same_object(int64_t{1}, 1.0));
    NATPY_CHECK(!rt::natpy_same_object(true, int64_t{1}));
    NATPY_CHECK(!rt::natpy_same_object(Money{1}, int64_t{1}));
    NATPY_CHECK(!rt::natpy_same_object(0.0, -0.0));
    const double nan = std::nan("");
    NATPY_CHECK(rt::natpy_same_object(nan, nan));
    NATPY_CHECK(rt::natpy_same_object(std::string("ab"), std::string("ab")));
    NATPY_CHECK(!rt::natpy_same_object(std::string("ab"), std::string("ac")));
    const Opaque opaque{1};
    NATPY_CHECK(!rt::natpy_same_object(opaque, Opaque{2}));
}

int64_t seven() { return 7; }

void test_lookup_keys() {
    using MaybeFloat = std::optional<double>;
    NATPY_CHECK(rt::natpy_lookup_key<MaybeFloat>(std::optional<int64_t>()) == std::optional<MaybeFloat>(std::in_place));
    NATPY_CHECK(rt::natpy_lookup_key<MaybeFloat>(std::optional<int64_t>(3)) == std::optional<MaybeFloat>(3.0));

    using Ints = Ref<VarTuple<int64_t>>;
    const std::optional<Ints> found = rt::natpy_lookup_key<Ints>(std::tuple<double, bool>{2.0, true});
    NATPY_REQUIRE(found.has_value());
    NATPY_CHECK((*found)->len() == 2 && *(*found)->begin() == 2);
    NATPY_CHECK(!rt::natpy_lookup_key<Ints>(std::tuple<double, int64_t>{1.5, 1}).has_value());
    NATPY_CHECK(rt::natpy_lookup_key<Ints>(std::tuple<double>{2.0}).has_value());
    NATPY_CHECK(!rt::natpy_lookup_key<Ints>(std::tuple<double>{1.5}).has_value());
    using Bits = std::tuple<bool, bool>;
    NATPY_CHECK(rt::natpy_lookup_key<Bits>(VarTuple<int64_t>::natpy_from_fixed(std::tuple<int, int>{1, 0})) ==
                std::optional<Bits>(Bits{true, false}));
    NATPY_CHECK(!rt::natpy_lookup_key<Bits>(VarTuple<int64_t>::natpy_from_fixed(std::tuple<int, int>{1, 2})).has_value());

    using Fn = rt::Function<int64_t()>;
    const std::optional<Fn> fn = rt::natpy_lookup_key<Fn>(&seven);
    NATPY_REQUIRE(fn.has_value());
    NATPY_CHECK_EQ((*fn)(), int64_t{7});
    NATPY_CHECK(rt::natpy_py_eq(*fn, &seven));
    NATPY_CHECK(rt::natpy_py_eq(&seven, *fn));

    // The matcher of an element that no key of its type equals.
    const double half = 1.5;
    const rt::NatpyEqMatcher<int64_t, double> number = rt::natpy_eq_matcher<int64_t>(half);
    NATPY_CHECK(!number.possible() && !number(1));
    const Ref<Any> any = natpy_make_ref<Any>();
    const rt::NatpyEqMatcher<Ref<Node>, Ref<Any>> handle = rt::natpy_eq_matcher<Ref<Node>>(any);
    NATPY_CHECK(handle.possible() && handle(natpy_make_ref<Node>(1)));
}

void test_equality_across_types() {
    const Ref<Node> node = natpy_make_ref<Node>(1);
    const Ref<Any> any = natpy_make_ref<Any>();
    NATPY_CHECK(!rt::natpy_py_eq(moved_from(natpy_make_ref<Node>(3)), int64_t{3}));
    NATPY_CHECK(rt::natpy_py_eq(node, any));  // the right one's `__eq__`
    NATPY_CHECK(!rt::natpy_py_eq(node, natpy_make_ref<Nothing>()));

    NATPY_CHECK(!rt::natpy_value_equal(std::tuple<int64_t>{1}, std::tuple<int64_t, int64_t>{1, 1}));
    NATPY_CHECK(!rt::natpy_value_equal(std::optional<int64_t>(1), std::optional<double>()));
    NATPY_CHECK(!rt::natpy_value_equal(std::optional<int64_t>(), std::optional<double>(1.0)));
    NATPY_CHECK(rt::natpy_value_equal(std::optional<int64_t>(), std::optional<double>()));
    NATPY_CHECK(rt::natpy_value_equal(std::optional<int64_t>(1), 1.0));

    const NullableRef<List<int64_t>> no_ints;
    const NullableRef<List<uint8_t>> no_bytes;
    const NullableRef<List<int64_t>> ints(list_of<int64_t>(1, 2));
    const NullableRef<List<uint8_t>> bytes(list_of<uint8_t>(1, 2));
    NATPY_CHECK(rt::natpy_value_equal(no_ints, no_bytes));
    NATPY_CHECK(!rt::natpy_value_equal(ints, no_bytes));
    NATPY_CHECK(!rt::natpy_value_equal(no_ints, bytes));
    NATPY_CHECK(rt::natpy_value_equal(ints, bytes));
    NATPY_CHECK(rt::natpy_seq_equal(list_of<Money>(Money{1}, Money{2}), list_of<Money>(Money{1}, Money{2})));
    NATPY_CHECK(!rt::natpy_seq_equal(list_of<Money>(Money{1}, Money{2}), list_of<Money>(Money{1}, Money{3})));
    NATPY_CHECK(rt::natpy_seq_equal(list_of<bool>(true, false), list_of<int64_t>(1, 0)));
    NATPY_CHECK(!rt::natpy_seq_equal(list_of<Ref<Node>>(node), list_of<Ref<Nothing>>(natpy_make_ref<Nothing>())));

    const auto halves = natpy_make_ref<Dict<double, int64_t>>()->with(1.5, 1);
    const auto whole = natpy_make_ref<Dict<double, int64_t>>()->with(2.0, 1);
    const auto counts = natpy_make_ref<Dict<int64_t, int64_t>>()->with(2, 1);
    NATPY_CHECK(!rt::natpy_dict_equal(halves, counts));
    NATPY_CHECK(rt::natpy_dict_equal(whole, counts));
    const auto ordered = natpy_make_ref<Ordered<double, int64_t>>(list_of<double>(2.0), whole);
    const auto same = natpy_make_ref<Ordered<int64_t, int64_t>>(list_of<int64_t>(2), counts);
    const auto other =
        natpy_make_ref<Ordered<int64_t, int64_t>>(list_of<int64_t>(2), natpy_make_ref<Dict<int64_t, int64_t>>()->with(2, 9));
    NATPY_CHECK(rt::natpy_ordered_dict_equal(ordered, same));
    NATPY_CHECK(!rt::natpy_ordered_dict_equal(ordered, other));
}

void test_order_across_types() {
    using rt::natpy_value_compare;
    NATPY_CHECK_EQ(natpy_value_compare(std::tuple<int64_t, int64_t>{1, 2}, std::tuple<int64_t>{1}), 1);
    NATPY_CHECK_EQ(natpy_value_compare(std::tuple<int64_t>{1}, std::tuple<int64_t, int64_t>{1, 2}), -1);
    const NullableRef<List<int64_t>> no_ints;
    const NullableRef<List<uint8_t>> no_bytes;
    const NullableRef<List<int64_t>> ints(list_of<int64_t>(1, 2));
    const NullableRef<List<uint8_t>> bytes(list_of<uint8_t>(1, 3));
    NATPY_CHECK_EQ(natpy_value_compare(no_ints, no_bytes), 0);
    NATPY_CHECK_EQ(natpy_value_compare(ints, no_bytes), 2);
    NATPY_CHECK_EQ(natpy_value_compare(no_ints, bytes), 2);
    NATPY_CHECK_EQ(natpy_value_compare(ints, bytes), -1);
    NATPY_CHECK_EQ(natpy_value_compare(list_of<bool>(true), list_of<int64_t>(1, 0)), -1);
    NATPY_CHECK_EQ(natpy_value_compare(list_of<bool>(true), list_of<int64_t>(1)), 0);

    // An operand of a base class: the other one is seen as it.
    const Ref<SubNode> sub = natpy_make_ref<SubNode>(1);
    const Ref<Node> base = sub;
    NATPY_CHECK_EQ(natpy_value_compare(base, sub), 0);
    NATPY_CHECK_EQ(natpy_value_compare(sub, base), 0);

    using Maybe = std::optional<int64_t>;
    NATPY_CHECK_EQ(natpy_value_compare(Maybe(1), Maybe(2)), -1);
    NATPY_CHECK_EQ(raised<rt::TypeError>([] { natpy_value_compare(Maybe(), Maybe(2)); }),
                   std::string("'<' not supported between instances of 'NoneType' and 'int'"));
    NATPY_CHECK_EQ(raised<rt::TypeError>([] { natpy_value_compare(Maybe(2), Maybe()); }),
                   std::string("'<' not supported between instances of 'int' and 'NoneType'"));
    NATPY_CHECK_EQ(natpy_value_compare(Unordered{1}, Unordered{2}), 2);
}

void test_sort_order() {
    const rt::PythonLess less;
    NATPY_CHECK(less(std::string("a"), std::string("b")) && !less(std::string("b"), std::string("a")));
    using Maybe = std::optional<int64_t>;
    NATPY_CHECK(less(Maybe(1), Maybe(2)));
    NATPY_CHECK_EQ(raised<rt::TypeError>([&] { less(Maybe(1), Maybe()); }),
                   std::string("'<' not supported between instances of 'int' and 'NoneType'"));
    NATPY_CHECK(!less(std::tuple<int64_t, bool>{1, true}, std::tuple<int64_t, bool>{1, true}));
    NATPY_CHECK(less(std::tuple<int64_t, bool>{1, false}, std::tuple<int64_t, bool>{1, true}));
    NATPY_CHECK(rt::natpy_less(int64_t{1}, int64_t{2}) && !rt::natpy_less(int64_t{2}, int64_t{1}));

    const NullableRef<Node> none;
    const NullableRef<Node> node(natpy_make_ref<Node>(1));
    const NullableRef<object> small(natpy_box(int64_t{1}));
    NATPY_CHECK(less(small, NullableRef<object>(natpy_box(int64_t{2}))) && !less(small, small));
    NATPY_CHECK_EQ(raised<rt::TypeError>([&] { less(none, node); }),
                   std::string("'<' not supported between instances of 'NoneType' and 'object'"));
    NATPY_CHECK_EQ(raised<rt::TypeError>([&] { less(node, none); }),
                   std::string("'<' not supported between instances of 'object' and 'NoneType'"));
    const std::string message = raised<rt::TypeError>([] { rt::natpy_less(std::tuple<Opaque>{}, std::tuple<Opaque>{}); });
    NATPY_CHECK_EQ(message, std::string("'<' not supported between instances of 'tuple' and 'tuple'"));

    const NullableRef<object> number(natpy_box(int64_t{1}));
    const NullableRef<object> larger(natpy_box(int64_t{2}));
    NATPY_CHECK(rt::natpy_dataclass_field_order(rt::NatpyOrderOp::Lt, number, larger));
    NATPY_CHECK_EQ(raised<rt::TypeError>([&] {
                       rt::natpy_dataclass_field_order(rt::NatpyOrderOp::Ge, number, NullableRef<object>());
                   }),
                   std::string("'>=' not supported with None"));
    const Ref<Node> peer = natpy_make_ref<Node>(1);
    NATPY_CHECK(rt::natpy_dataclass_peer(peer.get(), nullptr) == nullptr);
    NATPY_CHECK(rt::natpy_dataclass_peer(peer.get(), natpy_make_ref<SubNode>(1).get()) == nullptr);
    NATPY_CHECK(rt::natpy_dataclass_peer(peer.get(), peer.get()) == peer.get());
}

void test_searches() {
    const Ref<Node> node = natpy_make_ref<Node>(1);
    const Ref<List<Ref<Node>>> nodes = list_of<Ref<Node>>(moved_from(node), node);
    NATPY_CHECK_EQ(rt::natpy_scan_index<Ref<Node>>(nodes, node), int64_t{1});

    // Among keys of another class: by hash, then by `==`.
    const std::vector<Ref<object>> keys{natpy_make_ref<Nothing>(), natpy_box(std::tuple<int64_t, int64_t>{1, 2})};
    const auto held = [&](const auto& x) {
        return rt::natpy_hashed_cross_contains<Ref<object>>(keys.begin(), keys.end(), x);
    };
    NATPY_CHECK(held(std::tuple<int64_t, bool>{2, true}) == false);
    NATPY_CHECK(held(std::tuple<int64_t, double>{1, 2.0}));
    NATPY_CHECK(!held(NullableRef<Node>()));
    NATPY_CHECK(!held(natpy_make_ref<Nothing>()));
    NATPY_CHECK(!held(natpy_make_ref<Any>()));  // the key is asked first, and says no
    NATPY_CHECK(!held(node));

    // The right operand is asked where the left one's class takes no such operand.
    const Ref<object> any = natpy_make_ref<Any>();
    const Ref<object> nothing = natpy_make_ref<Nothing>();
    const Ref<object> number = natpy_box(int64_t{1});
    NATPY_CHECK(rt::natpy_objects_eq(number.get(), any.get()) && rt::natpy_objects_eq(any.get(), nothing.get()));
    NATPY_CHECK(!rt::natpy_objects_eq(nothing.get(), any.get()) && !rt::natpy_objects_eq(number.get(), nullptr));
    NATPY_CHECK(rt::natpy_objects_eq(nothing.get(), nothing.get()) && !rt::natpy_objects_eq(nullptr, any.get()));
    NATPY_CHECK_EQ(rt::natpy_unheld_eq(any.get(), nullptr), 0);  // its `__eq__` takes no None
    NATPY_CHECK_EQ(rt::natpy_unheld_eq(nullptr, number.get()), 0);
    NATPY_CHECK_EQ(rt::natpy_unheld_eq(nullptr, nullptr), 1);
    NATPY_CHECK_EQ(rt::natpy_unheld_eq(number.get(), natpy_box(1.0).get()), 1);
    NATPY_CHECK_EQ(rt::natpy_unheld_eq(number.get(), natpy_box(int64_t{2}).get()), 0);
    NATPY_CHECK_EQ(rt::natpy_unheld_eq(number.get(), node.get()), 0);
    NATPY_CHECK_EQ(rt::natpy_unheld_eq(number.get(), any.get()), -1);
    NATPY_CHECK_EQ(rt::natpy_unheld_eq(node.get(), nullptr), 0);
    NATPY_CHECK_EQ(rt::natpy_unheld_eq(node.get(), any.get()), -1);
}

void test_update_pairs() {
    using Pairs = List<std::tuple<int64_t, int64_t>>;
    const Ref<Pairs> pairs = natpy_make_ref<Pairs>(std::tuple<int64_t, int64_t>{1, 2}, std::tuple<int64_t, int64_t>{3, 4});
    const auto total = [](const auto& other) {
        double sum = 0;
        rt::natpy_for_each_update_pair<double, double>(other, [&](double k, double v) { sum += k * v; });
        return sum;
    };
    NATPY_CHECK_EQ(total(pairs), 14.0);
    NATPY_CHECK_EQ(total(NullableRef<Pairs>(pairs)), 14.0);
    NATPY_CHECK_EQ(total(NullableRef<Pairs>()), 0.0);
    NATPY_CHECK_EQ(total(std::optional<Ref<Pairs>>(pairs)), 14.0);
    NATPY_CHECK_EQ(total(std::optional<Ref<Pairs>>()), 0.0);
    NATPY_CHECK_EQ(total(nullptr), 0.0);
    NATPY_CHECK_EQ(raised<rt::TypeError>([&] { total(natpy_make_ref<Node>(1)); }),
                   std::string("'object' object is not iterable"));
}

void test_lru_cache() {
    rt::LruCacheHandle handle(2);
    rt::LruCache<int64_t, std::string> cache(handle);
    cache.put(1, "one");
    cache.put(2, "two");
    cache.put(1, "uno");  // another thread computed it as well: the most recent now
    cache.put(3, "three");
    NATPY_CHECK(cache.find(1) == std::optional<std::string>("uno"));
    NATPY_CHECK(!cache.find(2).has_value());
    NATPY_CHECK(cache.find(3) == std::optional<std::string>("three"));
    int64_t hits = 0, misses = 0, size = 0;
    handle.store.load()->counts(hits, misses, size);
    NATPY_CHECK(hits == 2 && misses == 1 && size == 2);
}

// Puts itself back into the storage it is removed from, once.
struct Returning {
    std::vector<Returning>* home = nullptr;
    explicit Returning(std::vector<Returning>* h) : home(h) {}
    Returning(Returning&& other) noexcept : home(std::exchange(other.home, nullptr)) {}
    Returning& operator=(Returning&& other) noexcept {
        std::swap(home, other.home);
        return *this;
    }
    ~Returning() {
        if (home != nullptr) home->emplace_back(nullptr);
    }
};

void test_storages() {
    rt::MapStorage<int64_t, int64_t> map;
    rt::natpy_hashed_reserve(map, 100);
    map.insert_or_assign(1, 2);
    NATPY_CHECK_EQ(map.size(), size_t{1});
    rt::ListStorage<int64_t> filled;
    rt::natpy_append_filled(filled, 5, 0);
    NATPY_CHECK(filled.empty());
    rt::natpy_append_filled(filled, 5, 3);
    NATPY_CHECK(filled.size() == 3 && filled.back() == 5);
    rt::natpy_clear(filled);
    NATPY_CHECK(filled.empty());
#if defined(NATPY_RT_NO_GC)
    std::vector<Returning> storage;
    storage.emplace_back(&storage);
    rt::natpy_clear(storage);
    NATPY_CHECK_EQ(storage.size(), size_t{1});  // what a `__del__` added while the items were released stays
#endif
}

}  // namespace runtime_containers_test

int main() {
    using namespace runtime_containers_test;
    test_hashes();
    test_numbers();
    test_objects_of_values();
    test_values_as_objects();
    test_same_object();
    test_lookup_keys();
    test_equality_across_types();
    test_order_across_types();
    test_sort_order();
    test_searches();
    test_update_pairs();
    test_lru_cache();
    test_storages();
    return natpy::test::finish("runtime_containers_test");
}
