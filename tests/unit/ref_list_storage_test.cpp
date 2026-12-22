// Unit tests of RefListStorage (runtime/include/natpy_rt/detail/ref_list_storage.h), the no-GC backend's storage of a
// list of handles: every vector operation the stdlib uses keeps the elements in order and each object's reference count
// balanced, including inserting a list's own range into itself. Built once per memory backend, with
// tests/unit/rt_state_tu.cpp as the state's owner; the GC backend stores lists in sgcl::vector and checks nothing here.
#include <algorithm>
#include <vector>

#include "natpy_rt/natpy.h"
#include "test_check.h"

#if defined(NATPY_RT_NO_GC)

namespace ref_list_storage_test {

using NatPy::rt::natpy_type_hash;
using NatPy::rt::NullableRef;
using NatPy::rt::object;
using NatPy::rt::Ref;
using NatPy::rt::RefListStorage;

int live = 0;

class Item : public virtual object {
public:
    NATPY_RT_TYPE_INFO(Item)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("ref_list_storage_test.Item");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Item";

    explicit Item(int v) : value(v) { ++live; }
    ~Item() { --live; }
    int value;
};

using Storage = RefListStorage<Ref<Item>>;

Ref<Item> item(int v) { return NatPy::rt::natpy_make_ref<Item>(v); }

std::vector<int> values(const Storage& s) {
    std::vector<int> out;
    for (const Ref<Item>& r : s) out.push_back(r->value);
    return out;
}

void test_push_insert_erase() {
    {
        Storage s;
        for (int i = 0; i < 5; ++i) s.push_back(item(i));
        NATPY_CHECK(values(s) == (std::vector<int>{0, 1, 2, 3, 4}));
        s.insert(s.begin(), item(10));
        s.insert(s.begin() + 3, item(11));
        s.insert(s.end(), item(12));
        NATPY_CHECK(values(s) == (std::vector<int>{10, 0, 1, 11, 2, 3, 4, 12}));
        s.erase(s.begin());
        s.erase(s.begin() + 2, s.begin() + 4);
        NATPY_CHECK(values(s) == (std::vector<int>{0, 1, 3, 4, 12}));
        s.pop_back();
        NATPY_CHECK_EQ(s.size(), size_t{4});
        NATPY_CHECK_EQ(live, 4);
        s[1] = item(20);
        NATPY_CHECK(values(s) == (std::vector<int>{0, 20, 3, 4}));
        NATPY_CHECK_EQ(live, 4);
    }
    NATPY_CHECK_EQ(live, 0);
}

void test_self_range_insert_and_copies() {
    {
        Storage s{item(1), item(2), item(3)};
        s.insert(s.begin() + 1, s.begin(), s.end());
        NATPY_CHECK(values(s) == (std::vector<int>{1, 1, 2, 3, 2, 3}));
        NATPY_CHECK_EQ(live, 3);
        Storage copy(s);
        NATPY_CHECK(copy == s);
        Storage moved(std::move(copy));
        NATPY_CHECK(copy.empty());
        NATPY_CHECK_EQ(moved.size(), size_t{6});
        moved.assign(s.begin() + 2, s.begin() + 4);
        NATPY_CHECK(values(moved) == (std::vector<int>{2, 3}));
        s = moved;
        NATPY_CHECK(values(s) == (std::vector<int>{2, 3}));
        s.emplace_back(s[0]);  // an element of the storage itself, which the growth may relocate
        NATPY_CHECK(values(s) == (std::vector<int>{2, 3, 2}));
        NATPY_CHECK_EQ(live, 2);
    }
    NATPY_CHECK_EQ(live, 0);
}

void test_resize_reserve_and_algorithms() {
    {
        Storage s;
        s.reserve(64);
        NATPY_CHECK(s.capacity() >= size_t{64});
        for (int i = 9; i >= 0; --i) s.push_back(item(i));
        std::sort(s.begin(), s.end(), [](const Ref<Item>& a, const Ref<Item>& b) { return a->value < b->value; });
        NATPY_CHECK(values(s) == (std::vector<int>{0, 1, 2, 3, 4, 5, 6, 7, 8, 9}));
        std::reverse(s.begin(), s.end());
        NATPY_CHECK_EQ(s.front()->value, 9);
        NATPY_CHECK_EQ(s.back()->value, 0);
        s.resize(3);
        NATPY_CHECK_EQ(live, 3);
        s.resize(5, item(42));
        NATPY_CHECK(values(s) == (std::vector<int>{9, 8, 7, 42, 42}));
        s.shrink_to_fit();
        NATPY_CHECK_EQ(s.capacity(), size_t{5});
        s.clear();
        NATPY_CHECK(s.empty());
        NATPY_CHECK_EQ(live, 0);
    }
    {
        RefListStorage<NullableRef<Item>> n;
        n.resize(2);
        n.push_back(item(7));
        NATPY_CHECK(!n[0] && !n[1] && n[2]);
        NATPY_CHECK_EQ(live, 1);
    }
    NATPY_CHECK_EQ(live, 0);
}

// A repetition the system refuses counts no reference: the list and its objects are as before.
void test_refused_repetition() {
    {
        const size_t too_many = (size_t{1} << 45) - 1;
        Storage pair;
        pair.push_back(item(1));
        pair.push_back(item(2));
        Storage one;
        one.push_back(item(3));
        for (Storage* source : {&pair, &one}) {
            bool refused = false;
            try {
                NatPy::rt::natpy_append_repeated(*source, *source, too_many);
            } catch (...) {
                refused = true;
            }
            NATPY_CHECK(refused);
        }
        NATPY_CHECK_EQ(live, 3);
        NATPY_CHECK(values(pair) == (std::vector<int>{1, 2}) && values(one) == (std::vector<int>{3}));
        NatPy::rt::natpy_append_repeated(pair, pair, 2);
        NATPY_CHECK(values(pair) == (std::vector<int>{1, 2, 1, 2, 1, 2}));
    }
    NATPY_CHECK_EQ(live, 0);
}

// `list.buffer_info()`'s address deduces from either storage shape (collections.h).
void test_buffer_address() {
    {
        NatPy::rt::ListStorage<Ref<Item>> refs;
        refs.push_back(item(1));
        NATPY_CHECK_EQ(NatPy::rt::natpy_list_buffer_address(refs),
                       static_cast<int64_t>(reinterpret_cast<intptr_t>(refs.data())));
        NatPy::rt::ListStorage<int64_t> ints{1, 2};
        NATPY_CHECK_EQ(NatPy::rt::natpy_list_buffer_address(ints),
                       static_cast<int64_t>(reinterpret_cast<intptr_t>(ints.data())));
    }
    NATPY_CHECK_EQ(live, 0);
}

}  // namespace ref_list_storage_test

int main() {
    ref_list_storage_test::test_push_insert_erase();
    ref_list_storage_test::test_self_range_insert_and_copies();
    ref_list_storage_test::test_resize_reserve_and_algorithms();
    ref_list_storage_test::test_refused_repetition();
    ref_list_storage_test::test_buffer_address();
    return natpy::test::finish("ref_list_storage_test");
}

#else

int main() { return natpy::test::finish("ref_list_storage_test"); }

#endif
