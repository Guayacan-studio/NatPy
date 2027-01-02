// Unit tests of the no-GC backend's bounded release (runtime/include/natpy_rt/detail/release.h, memory-model.md §4b):
// a release destroys a bounded part of a large structure, later allocations, releases and waits destroy the rest, the
// amount waiting stays bounded, and Python code runs once, and never among what an earlier release left. Built once
// per memory backend, with tests/unit/rt_state_tu.cpp as the state's owner; the GC backend checks nothing here.
#include <atomic>
#include <cstdint>
#include <functional>
#include <string>
#include <thread>
#include <tuple>
#include <utility>
#include <vector>

#include "natpy_rt/natpy.h"
#include "natpy_rt/threading.h"
#include "test_check.h"

#if defined(NATPY_RT_NO_GC)

namespace release_test {

using namespace NatPy::rt;

std::atomic<int64_t> live{0};
std::atomic<int64_t> finalized{0};

class Node : public virtual object {
public:
    NATPY_RT_TYPE_INFO(Node)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("release_test.Node");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Node";

    Node() { ++live; }
    ~Node() { --live; }
    NullableRef<object> left;
    NullableRef<object> right;
};

// What a class with a `__del__` compiles to.
class Closing : public Node {
public:
    NATPY_RT_TYPE_INFO(Closing)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("release_test.Closing");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Closing";

    bool natpy_del_done_ = this->natpy_arm_finalizer();
    bool armed_again_ = this->natpy_arm_finalizer();
    void natpy_finalize() noexcept override {
        if (natpy_del_done_) return;
        natpy_del_done_ = true;
        ++finalized;
        if (on_del) on_del(this);
    }
    std::function<void(Closing*)> on_del;
};

// An object the system's allocator serves.
class Wide : public Node {
public:
    NATPY_RT_TYPE_INFO(Wide)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("release_test.Wide");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Wide";
    char bytes[400];
};

Ref<Node> node() { return natpy_make_ref<Node>(); }

Ref<Node> tree(int depth) {
    Ref<Node> n = node();
    if (depth > 0) {
        n->left = NullableRef<object>(Ref<object>(tree(depth - 1)));
        n->right = NullableRef<object>(Ref<object>(tree(depth - 1)));
    }
    return n;
}
constexpr int64_t kTree = (1 << 15) - 1;

// `n` objects, each owned by the one before.
template <typename T = Node>
Ref<object> chain(int n, Ref<object> first = natpy_make_ref<T>()) {
    for (int i = 1; i < n; ++i) {
        Ref<T> next = natpy_make_ref<T>();
        next->left = NullableRef<object>(std::move(first));
        first = std::move(next);
    }
    return first;
}

// Runs `release`, which drops `n` objects: some are destroyed in it, the rest by the steps after it.
void drops_in_parts(int64_t n, const std::function<void()>& release) {
    const int64_t before = live;
    release();
    NATPY_CHECK(live < before);
    NATPY_CHECK(before - live <= 2 * release::kAtOnce);
    int steps = 0;
    while (natpy_rt_release_some()) ++steps;
    NATPY_CHECK_EQ(live, before - n);
    NATPY_CHECK(steps >= n / (2 * static_cast<int64_t>(release::kAtOnce)));
}

void test_structures() {
    {
        Ref<Node> t = tree(14);
        drops_in_parts(kTree, [&] { Ref<Node> gone = std::move(t); });
    }
    {
        Ref<object> c = chain(300000);  // far deeper than a stack of destructors
        drops_in_parts(300000, [&] { Ref<object> gone = std::move(c); });
    }
    {
        ListStorage<Ref<Node>> list;
        for (int i = 0; i < 20000; ++i) list.push_back(node());
        drops_in_parts(20000, [&] { list.clear(); });
        NATPY_CHECK(list.empty());
        for (int i = 0; i < 20000; ++i) list.push_back(node());
        drops_in_parts(19990, [&] { list.erase(list.begin() + 5, list.end() - 5); });
        drops_in_parts(10, [&] { list.erase(list.begin(), list.end()); });
        for (int i = 0; i < 20000; ++i) list.push_back(node());
        drops_in_parts(20000, [&] { ListStorage<Ref<Node>> gone = std::move(list); });
    }
    {
        ListStorage<std::tuple<int64_t, Ref<Node>>> pairs;
        for (int i = 0; i < 20000; ++i) pairs.emplace_back(i, node());
        drops_in_parts(20000, [&] { natpy_clear(pairs); });
        for (int i = 0; i < 20000; ++i) pairs.emplace_back(i, node());
        drops_in_parts(1, [&] { pairs.erase(pairs.begin()); });
        drops_in_parts(19999, [&] { pairs.erase(pairs.begin(), pairs.end()); });
        pairs.emplace_back(0, node());
        drops_in_parts(1, [&] { pairs = {}; });
        for (int i = 0; i < 20000; ++i) pairs.emplace_back(i, node());
        drops_in_parts(20000, [&] { pairs = ListStorage<std::tuple<int64_t, Ref<Node>>>(); });
    }
    {
        MapStorage<int64_t, Ref<Node>> map;
        for (int i = 0; i < 20000; ++i) map.emplace(i, node());
        MapStorage<int64_t, Ref<Node>> copy;
        copy = map;
        NATPY_CHECK_EQ(copy.size(), map.size());
        map.clear();
        natpy_rt_release_rest();
        NATPY_CHECK_EQ(live, 20000);
        drops_in_parts(20000, [&] { MapStorage<int64_t, Ref<Node>> gone = std::move(copy); });
    }
    NATPY_CHECK_EQ(live, 0);
}

// Keys whose hash a standard library other than libc++ may compute again to take them out are released at once.
void test_hashed_by_object() {
    SetStorage<Ref<Node>> set;
    for (int i = 0; i < 20000; ++i) set.insert(node());
    set.clear();
    natpy_rt_release_rest();
    NATPY_CHECK_EQ(live, 0);
}

// Handles that are not the last ones cost little each, but count.
void test_shared_items() {
    Ref<Node> one = node();
    ListStorage<Ref<Node>> same(200000, one);
    same.clear();
    natpy_rt_release_rest();
    NATPY_CHECK(one->natpy_unshared());
    std::vector<Ref<Node>> nodes;
    for (int i = 0; i < 300000; ++i) nodes.push_back(node());
    ListStorage<Ref<Node>> shared(nodes.begin(), nodes.end());
    shared.clear();
    NATPY_CHECK(!nodes.front()->natpy_unshared());
    natpy_rt_release_rest();
    NATPY_CHECK(nodes.front()->natpy_unshared());
}

// A release, an allocation of a small block and one of a large block each destroy some of the rest.
void test_later_work() {
    for (const std::function<void()>& work : std::vector<std::function<void()>>{
             [] { Ref<Node> gone = node(); },
             [] { small_alloc::deallocate(small_alloc::allocate(5000), 5000); },
         }) {
        { Ref<Node> gone = tree(14); }
        int64_t left = live;
        NATPY_CHECK(left > 0);
        int times = 0;
        for (; live > 0; ++times) work();
        NATPY_CHECK(times <= left);
    }
    { Ref<Node> gone = tree(14); }
    std::vector<void*> blocks;
    for (; live > 0;) blocks.push_back(small_alloc::allocate(48));
    NATPY_CHECK(blocks.size() < static_cast<size_t>(2 * kTree));
    for (void* b : blocks) small_alloc::deallocate(b, 48);
}

// Whatever a program goes on building and dropping, what waits stays below what it once used.
void test_bounded_memory() {
    int64_t most = 0;
    for (int i = 0; i < 60; ++i) {
        Ref<Node> t = tree(14);
        most = std::max<int64_t>(most, live);
    }
    NATPY_CHECK(most <= 2 * kTree + 2 * release::kAtOnce);
    natpy_rt_release_rest();
    most = 0;
    for (int i = 0; i < 30; ++i) {
        Ref<object> c = chain<Wide>(10000);
        most = std::max<int64_t>(most, live);
    }
    NATPY_CHECK(most <= 2 * 10000 + 2 * release::kAtOnce);
    natpy_rt_release_rest();
    NATPY_CHECK_EQ(live, 0);
}

// One thread builds, the other only drops: it gives what it cannot destroy to the one that allocates.
void test_producer_and_consumer() {
    std::atomic<object*> slot{nullptr};
    std::atomic<bool> done{false};
    std::thread consumer([&] {
        for (;;) {
            const bool last = done;
            if (object* const o = slot.exchange(nullptr)) {
                Ref<object> gone(o);
            } else if (last) {
                return;
            }
        }
    });
    int64_t most = 0;
    for (int i = 0; i < 60; ++i) {
        Ref<object> t = tree(14);
        most = std::max<int64_t>(most, live);
        t->retain();
        object* expected = nullptr;
        while (!slot.compare_exchange_weak(expected, t.get())) expected = nullptr;
    }
    done = true;
    consumer.join();
    NATPY_CHECK(most <= 8 * kTree);
    release::everything();
    NATPY_CHECK_EQ(live, 0);
}

// A thread's end, the C++ one of a host's thread too, leaves nothing behind; neither does a wait.
void test_threads_and_waits() {
    std::thread([] { Ref<Node> gone = tree(14); }).join();
    NATPY_CHECK_EQ(live, 0);

    struct Late {  // destroyed after the thread's lists: what it drops cannot wait
        NullableRef<Node> held;
        ~Late() { held = nullptr; }
    };
    std::thread([] {
        thread_local Late late;
        late.held = NullableRef<Node>(tree(14));
    }).join();
    NATPY_CHECK_EQ(live, 0);

    { Ref<Node> gone = tree(14); }
    NatpyEvent event;
    NATPY_CHECK(!natpy_rt_event_wait(event, true, 0.0));
    NATPY_CHECK(live > 0);
    std::thread setter([&] {
        while (live > 0) std::this_thread::yield();
        natpy_rt_event_set(event);
    });
    NATPY_CHECK(natpy_rt_event_wait(event, false, 0.0));
    setter.join();
    NATPY_CHECK_EQ(live, 0);
}

// A structure holding an object with a `__del__` dies whole where it is dropped, its `__del__` once.
void test_finalizers() {
    finalized = 0;
    for (const bool first : {true, false}) {
        Ref<Node> t = tree(14);
        Ref<Closing> c = natpy_make_ref<Closing>();
        if (first) {
            c->left = NullableRef<object>(Ref<object>(std::move(t)));
            { Ref<Closing> gone = std::move(c); }
        } else {
            Ref<Node> root = node();
            root->left = NullableRef<object>(Ref<object>(std::move(t)));
            root->right = NullableRef<object>(Ref<object>(std::move(c)));
            { Ref<Node> gone = std::move(root); }
        }
        NATPY_CHECK_EQ(finalized, first ? 1 : 2);
        natpy_rt_release_rest();
        NATPY_CHECK_EQ(live, 0);
    }
    finalized = 0;
    { Ref<object> gone = chain<Closing>(50000); }
    NATPY_CHECK_EQ(finalized, 50000);
    NATPY_CHECK_EQ(live, 0);

    // A `__del__` that drops a structure of its own, others with one inside it, and itself kept alive once.
    finalized = 0;
    NullableRef<object> kept;
    std::function<Ref<object>(int)> nest = [&](int depth) -> Ref<object> {
        Ref<Closing> c = natpy_make_ref<Closing>();
        auto inner = std::make_shared<NullableRef<object>>(depth > 0 ? nest(depth - 1) : Ref<object>(tree(14)));
        c->on_del = [inner](Closing*) { *inner = nullptr; };
        return c;
    };
    { Ref<object> gone = nest(40); }
    NATPY_CHECK_EQ(finalized, 41);
    release::everything();
    NATPY_CHECK_EQ(live, 0);
    {
        Ref<Closing> c = natpy_make_ref<Closing>();
        c->on_del = [&](Closing* self) {
            kept = NullableRef<object>(Ref<object>(natpy_self_ref(self)));
            release::everything();
        };
    }
    NATPY_CHECK_EQ(live, 1);
    kept = nullptr;
    NATPY_CHECK_EQ(live, 0);
    NATPY_CHECK_EQ(finalized, 42);
}

GeneratorImpl<int64_t> guarded(Ref<Node> held, int* closed) {
    (void)held;
    bool interrupted = false;
    try {
        co_yield natpy_protected_yield(int64_t{1});
    } catch (const GeneratorExitSignal&) {
        interrupted = true;
    }
    if (interrupted) ++*closed;
}
class Running : public Node {
public:
    NATPY_RT_TYPE_INFO(Running)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("release_test.Running");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Running";
    explicit Running(int* closed) : body(guarded(node(), closed)), at(body.begin()) {}
    GeneratorImpl<int64_t> body;
    GeneratorImpl<int64_t>::Iterator at;
};

// What the program still held when the structure around it was dropped, and dropped later: the rest frees it, and its
// Python code waits for a collection.
void test_code_found_in_the_rest() {
    finalized = 0;
    int closed = 0;
    Ref<Node> shared = node();
    { Ref<object> gone = chain(5000, shared); }
    NATPY_CHECK(!shared->natpy_unshared());
    shared->left = NullableRef<object>(Ref<object>(natpy_make_ref<Closing>()));
    shared->right = NullableRef<object>(Ref<object>(natpy_make_ref<Running>(&closed)));
    { Ref<Node> gone = std::move(shared); }
    natpy_rt_release_rest();
    NATPY_CHECK_EQ(finalized, 0);
    NATPY_CHECK_EQ(closed, 0);
    release::everything();
    NATPY_CHECK_EQ(finalized, 1);
    NATPY_CHECK_EQ(closed, 1);
    NATPY_CHECK_EQ(live, 0);
}

class Threaded : public Node {
public:
    NATPY_RT_TYPE_INFO(Threaded)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("release_test.Threaded");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Threaded";
    NatpyThread handle;
};

// A thread's handle is waited for where the last reference goes, and not among a rest.
void test_thread_handles() {
    for (const int links : {10, 5000}) {
        std::atomic<bool> go{links == 10};
        std::atomic<bool> ended{false};
        {
            Ref<Threaded> last = natpy_make_ref<Threaded>();
            last->handle.th = std::thread([&go, &ended] {
                while (!go) std::this_thread::yield();
                ended = true;
            });
            Ref<object> gone = chain(links, last);
        }
        natpy_rt_release_rest();
        NATPY_CHECK_EQ(live, 0);
        NATPY_CHECK_EQ(ended.load(), links == 10);
        go = true;
        while (!ended) std::this_thread::yield();
    }
}

// A container used up by destructors nested as deep as they go waits for them to return.
class Full : public Node {
public:
    NATPY_RT_TYPE_INFO(Full)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("release_test.Full");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Full";
    ListStorage<Ref<Node>> items;
};
Ref<Full> full(int n) {
    Ref<Full> f = natpy_make_ref<Full>();
    for (int i = 0; i < n; ++i) f->items.push_back(node());
    return f;
}

void test_containers_deep_inside() {
    for (int above = 50; above < 80; ++above) {
        { Ref<object> gone = chain(above, full(5000)); }
        NATPY_CHECK(live > 0);
        natpy_rt_release_rest();
        NATPY_CHECK_EQ(live, 0);
    }
}

// While something owes Python code a release goes on to the end, wherever its budget runs out: also between two
// objects that waited for deep destructors to return.
void test_whole_while_code_is_owed() {
    Ref<Closing> alive = natpy_make_ref<Closing>();
    for (int beside = 0; beside < 600; ++beside) {
        {
            Ref<Node> root = node();
            root->left = NullableRef<object>(Ref<object>(full(beside)));
            root->right = NullableRef<object>(chain(200));
        }
        NATPY_CHECK_EQ(live, 1);
    }
    alive->natpy_del_done_ = true;
}

// A destructor may ask for the rest, as the end of a wait does: it is left to the release that runs the destructor.
class Asking : public Node {
public:
    NATPY_RT_TYPE_INFO(Asking)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("release_test.Asking");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Asking";
    ~Asking() {
        const int64_t before = live;
        natpy_rt_release_rest();
        NATPY_CHECK(!natpy_rt_release_some());
        release::everything();
        NATPY_CHECK_EQ(live, before);
    }
};

void test_asked_while_releasing() {
    { Ref<Node> gone = tree(14); }
    const int64_t waiting = live;
    NATPY_CHECK(waiting > 0);
    { Ref<Asking> gone = natpy_make_ref<Asking>(); }
    NATPY_CHECK(live < waiting);
    natpy_rt_release_rest();
    NATPY_CHECK_EQ(live, 0);
}

// What other threads gave up is not taken on by a thread past its end, which could not finish it later.
void test_left_over_at_a_threads_end() {
    struct Late {  // destroyed after the thread's lists
        bool used = false;
        ~Late() {
            if (!used) return;
            const int64_t before = live;
            NATPY_CHECK(before > 0);
            small_alloc::deallocate(small_alloc::allocate(5000), 5000);
#if defined(_MSC_VER) && !defined(_LIBCPP_VERSION)
            // Its thread-locals at namespace scope exist from the thread's start, so this one dies before the lists.
            NATPY_CHECK(live < before);
#else
            NATPY_CHECK_EQ(live, before);
#endif
        }
    };
    std::vector<Ref<Node>> trees;
    for (int i = 0; i < 4; ++i) trees.push_back(tree(14));
    // Each drop gives up what the one before it left.
    for (Ref<Node>& t : trees) { Ref<Node> gone = std::move(t); }
    std::thread([] {
        thread_local Late late;
        late.used = true;
        small_alloc::deallocate(small_alloc::allocate(48), 48);  // takes on one of them, and ends with it
    }).join();
    release::everything();
    NATPY_CHECK_EQ(live, 0);
}

// Four threads pass what they build to each other.
void test_stress() {
    constexpr int kThreads = 4;
    std::atomic<object*> slots[64]{};
    std::vector<std::thread> threads;
    for (int t = 0; t < kThreads; ++t) {
        threads.emplace_back([&slots, t] {
            uint32_t state = 17u * static_cast<uint32_t>(t + 1);
            for (int i = 0; i < 3000; ++i) {
                state = state * 1103515245u + 12345u;
                Ref<object> made = (state >> 20) % 16 == 0 ? Ref<object>(tree(12)) : Ref<object>(tree((state >> 16) % 4));
                made->retain();
                if (object* const old = slots[(state >> 8) % 64].exchange(made.get())) {
                    Ref<object> gone(old);
                }
            }
        });
    }
    for (std::thread& t : threads) t.join();
    for (std::atomic<object*>& slot : slots) {
        if (object* const o = slot.exchange(nullptr)) Ref<object> gone(o);
    }
    release::everything();
    NATPY_CHECK_EQ(live, 0);
}

// Much code found in one rest ends the putting off; so does a value type with a `__del__`. Last: nothing waits any more.
void test_no_later() {
    finalized = 0;
    {
        std::vector<Ref<Node>> shared;
        Ref<Full> holder = natpy_make_ref<Full>();
        for (int i = 0; i < 70; ++i) {
            shared.push_back(node());
            holder->items.push_back(shared.back());
        }
        { Ref<object> gone = chain(5000, std::move(holder)); }
        for (Ref<Node>& s : shared) s->left = NullableRef<object>(Ref<object>(natpy_make_ref<Closing>()));
    }
    natpy_rt_release_rest();
    NATPY_CHECK_EQ(finalized, 0);
    release::everything();
    NATPY_CHECK_EQ(finalized, 70);
    { Ref<Node> gone = tree(14); }
    NATPY_CHECK_EQ(live, 0);
    release::value_finalizers();
    { Ref<Node> gone = tree(14); }
    NATPY_CHECK_EQ(live, 0);
}

}  // namespace release_test

int main() {
    using namespace release_test;
    test_structures();
    test_hashed_by_object();
    test_shared_items();
    test_later_work();
    test_bounded_memory();
    test_producer_and_consumer();
    test_threads_and_waits();
    test_finalizers();
    test_code_found_in_the_rest();
    test_thread_handles();
    test_containers_deep_inside();
    test_whole_while_code_is_owed();
    test_asked_while_releasing();
    test_left_over_at_a_threads_end();
    test_stress();
    test_no_later();
    return natpy::test::finish("release_test");
}

#else

int main() { return natpy::test::finish("release_test"); }

#endif
