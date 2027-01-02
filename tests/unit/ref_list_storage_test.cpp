// Unit tests of RefListStorage (runtime/include/natpy_rt/detail/ref_list_storage.h), the no-GC backend's storage of a
// list of handles: every vector operation the stdlib uses keeps the elements in order and each object's reference count
// balanced, including inserting a list's own range into itself. Built once per memory backend, with
// tests/unit/rt_state_tu.cpp as the state's owner; the GC backend stores lists in sgcl::vector and checks nothing here.
#include <algorithm>
#include <iterator>
#include <sstream>
#include <utility>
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
    ~Item() {
        --live;
        if (seen_by_dying != nullptr) seen_sizes.push_back(seen_by_dying->size());
        if (auto* const storage = std::exchange(refilled, nullptr)) {
            storage->push_back(NatPy::rt::natpy_make_ref<Item>(99));
        }
    }
    int value;
    static inline RefListStorage<Ref<Item>>* seen_by_dying = nullptr;
    static inline std::vector<size_t> seen_sizes;
    static inline RefListStorage<Ref<Item>>* refilled = nullptr;
};

using Storage = RefListStorage<Ref<Item>>;

Ref<Item> item(int v) { return NatPy::rt::natpy_make_ref<Item>(v); }

// Reads items from text, as an input iterator.
class Reader {
public:
    using iterator_category = std::input_iterator_tag;
    using value_type = Ref<Item>;
    using difference_type = std::ptrdiff_t;
    using pointer = const Ref<Item>*;
    using reference = Ref<Item>;
    Reader() = default;
    explicit Reader(std::istream& in) : at_(in) {}
    Ref<Item> operator*() const { return item(*at_); }
    Reader& operator++() {
        ++at_;
        return *this;
    }
    bool operator==(const Reader& other) const { return at_ == other.at_; }

private:
    std::istream_iterator<int> at_;
};

std::vector<int> values(const Storage& s) {
    std::vector<int> out;
    for (const Ref<Item>& r : s) out.push_back(r->value);
    return out;
}

void test_vector_interface() {
    {
        const Ref<Item> one = item(1);
        Storage s(2, one);
        NATPY_CHECK(values(s) == (std::vector<int>{1, 1}));
        s = {item(2), item(3)};
        NATPY_CHECK(values(s) == (std::vector<int>{2, 3}));
        s.insert(s.begin() + 1, {item(4), item(5)});
        const Storage& read = s;
        NATPY_CHECK(values(s) == (std::vector<int>{2, 4, 5, 3}));
        NATPY_CHECK(read.data() == read.begin() && read.cbegin() + 4 == read.cend());
        NATPY_CHECK_EQ(read.front()->value, 2);
        NATPY_CHECK_EQ(read.back()->value, 3);
        NATPY_CHECK_EQ((*read.rbegin())->value, 3);
        NATPY_CHECK_EQ((*(read.rend() - 1))->value, 2);
        s.assign(3, one);
        s.resize(1, one);
        s.resize(2, item(6));
        NATPY_CHECK(values(s) == (std::vector<int>{1, 6}));
    }
    NATPY_CHECK_EQ(live, 0);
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
        s.erase(s.begin() + 3, s.end());
        NATPY_CHECK_EQ(live, 3);
        s.resize(5, item(42));
        NATPY_CHECK(values(s) == (std::vector<int>{9, 8, 7, 42, 42}));
        s.shrink_to_fit();
        NATPY_CHECK_EQ(s.capacity(), size_t{5});
        s.shrink_to_fit();  // nothing to give back
        NATPY_CHECK_EQ(s.capacity(), size_t{5});
        std::vector<int> backwards;
        for (auto it = s.rbegin(); it != s.rend(); ++it) backwards.push_back((*it)->value);
        NATPY_CHECK(backwards == (std::vector<int>{42, 42, 7, 8, 9}));
        Storage& same = s;
        s = same;
        s = std::move(same);
        NATPY_CHECK(values(s) == (std::vector<int>{9, 8, 7, 42, 42}));
        s.clear();
        NATPY_CHECK(s.empty());
        NATPY_CHECK_EQ(live, 0);
        s.shrink_to_fit();
        NATPY_CHECK_EQ(s.capacity(), size_t{0});
    }
    {
        // A range that can be read only once.
        std::istringstream numbers("4 5 6");
        Storage s;
        s.push_back(item(1));
        s.push_back(item(2));
        s.insert(s.begin() + 1, Reader(numbers), Reader());
        NATPY_CHECK(values(s) == (std::vector<int>{1, 4, 5, 6, 2}));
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
        Storage pair;
        pair.push_back(item(1));
        pair.push_back(item(2));
        Storage one;
        one.push_back(item(3));
        for (Storage* source : {&pair, &one}) {
            const size_t too_many = PTRDIFF_MAX / sizeof(void*) / source->size() - 2;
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

// A release leaves nothing for later, however much only it kept alive.
void test_nothing_is_freed_later() {
    Storage s;
    for (int i = 0; i < 100000; ++i) s.push_back(item(i));
    Storage shared;
    shared.push_back(s[7]);
    s = Storage();
    NATPY_CHECK_EQ(live, 1);
    shared.pop_back();
    NATPY_CHECK_EQ(live, 0);
}

// An item leaves the list before it is released: what runs then sees the list without it.
void test_items_leave_before_they_die() {
    Storage s;
    for (int i = 0; i < 40; ++i) s.push_back(item(i));
    Item::seen_by_dying = &s;
    s.erase(s.begin() + 1);
    s.erase(s.begin(), s.begin() + 20);
    s[0] = item(7);
    s.clear();
    Item::seen_by_dying = nullptr;
    std::vector<size_t> expected{39};
    expected.insert(expected.end(), 20, size_t{19});
    expected.push_back(19);
    expected.insert(expected.end(), 19, size_t{0});
    NATPY_CHECK(Item::seen_sizes == expected);
    NATPY_CHECK_EQ(live, 0);

    // One that a dying item refills keeps what it was given.
    s.push_back(item(1));
    Item::refilled = &s;
    s.clear();
    NATPY_CHECK(values(s) == (std::vector<int>{99}));
    s.clear();
    NATPY_CHECK_EQ(live, 0);
}

class Link : public virtual object {
public:
    NATPY_RT_TYPE_INFO(Link)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("ref_list_storage_test.Link");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Link";

    explicit Link(NullableRef<Link> n) : next(std::move(n)) { ++live; }
    ~Link() { --live; }
    NullableRef<Link> next;
};

// A handle assigned from inside the object it owned, and a chain longer than the stack is deep.
void test_chains_of_owners() {
    NullableRef<Link> head = nullptr;
    for (int i = 0; i < 300000; ++i) head = NatPy::rt::natpy_make_ref<Link>(std::move(head));
    for (int i = 0; i < 100; ++i) head = head.operator->()->next;
    NATPY_CHECK_EQ(live, 299900);
    head = nullptr;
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
    ref_list_storage_test::test_vector_interface();
    ref_list_storage_test::test_nothing_is_freed_later();
    ref_list_storage_test::test_push_insert_erase();
    ref_list_storage_test::test_self_range_insert_and_copies();
    ref_list_storage_test::test_resize_reserve_and_algorithms();
    ref_list_storage_test::test_refused_repetition();
    ref_list_storage_test::test_items_leave_before_they_die();
    ref_list_storage_test::test_chains_of_owners();
    ref_list_storage_test::test_buffer_address();
    return natpy::test::finish("ref_list_storage_test");
}

#else

int main() { return natpy::test::finish("ref_list_storage_test"); }

#endif
