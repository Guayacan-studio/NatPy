// Unit tests of the no-GC backend's small-block allocator (runtime/include/natpy_rt/detail/small_alloc.h): blocks are
// aligned, distinct while alive and reused once freed, on the thread that allocated them, on another one and after a
// thread has ended. Built once per memory backend; the GC backend does not use it and checks nothing here.
#include <atomic>
#include <new>
#include <cstdint>
#include <cstring>
#include <set>
#include <thread>
#include <vector>

#include "natpy_rt/natpy.h"
#if defined(NATPY_RT_NO_GC)
#include "natpy_rt/detail/block_pool.h"
#endif
#include "test_check.h"

#if defined(NATPY_RT_NO_GC)

namespace small_alloc_test {

namespace sa = NatPy::rt::small_alloc;

struct Held {
    unsigned char* p;
    size_t n;
    unsigned char tag;
};

Held take(size_t n, unsigned char tag) {
    auto* p = static_cast<unsigned char*>(sa::allocate(n));
    std::memset(p, tag, n);
    return {p, n, tag};
}

bool intact(const Held& h) {
    for (size_t i = 0; i < h.n; ++i) {
        if (h.p[i] != h.tag) return false;
    }
    return true;
}

void test_sizes() {
    std::vector<Held> held;
    for (size_t n = 1; n <= 300; ++n) {
        for (int k = 0; k < 3; ++k) held.push_back(take(n, static_cast<unsigned char>(n * 3 + k)));
    }
    std::set<unsigned char*> distinct;
    for (const Held& h : held) {
        // Above the largest class the system aligns, to 8 bytes only on wasm.
        const size_t aligned = h.n <= sa::kLargest ? sa::kGranule : size_t{__STDCPP_DEFAULT_NEW_ALIGNMENT__};
        NATPY_CHECK(reinterpret_cast<uintptr_t>(h.p) % aligned == 0);
        NATPY_CHECK(intact(h));
        distinct.insert(h.p);
        sa::deallocate(h.p, h.n);
    }
    NATPY_CHECK_EQ(distinct.size(), held.size());
    // A size of 0 goes to the system, like any above the largest class.
    sa::deallocate(sa::allocate(0), 0);
}

// What a thread allocates and frees after its lists were given back goes through the pool.
struct Late {
    std::atomic<bool>* done;
    ~Late() {
        std::vector<Held> held;
        for (int i = 0; i < 3; ++i) held.push_back(take(48, static_cast<unsigned char>(i + 1)));
        const bool distinct = held[0].p != held[1].p && held[1].p != held[2].p && held[0].p != held[2].p;
        done->store(distinct && intact(held[0]) && intact(held[1]) && intact(held[2]));
        for (const Held& h : held) sa::deallocate(h.p, h.n);
    }
};
void test_after_thread_end() {
    std::atomic<bool> done{false};
    std::thread([&done] {
        thread_local Late late{&done};  // made before the thread's lists, so destroyed after them
        (void)late;
        sa::deallocate(sa::allocate(48), 48);
    }).join();
    NATPY_CHECK(done);
}

struct alignas(64) Wide {
    char bytes[64];
};
void test_allocator() {
    std::vector<Wide, sa::Allocator<Wide>> wide(3);
    NATPY_CHECK(reinterpret_cast<uintptr_t>(wide.data()) % 64 == 0);
    sa::Allocator<int64_t> numbers;
    bool refused = false;
    try {
        (void)numbers.allocate(~size_t{0} / 4);
    } catch (const std::bad_array_new_length&) {
        refused = true;
    }
    NATPY_CHECK(refused);
    const sa::Allocator<Wide> of_wide(numbers);  // any one frees what another gave
    NATPY_CHECK(of_wide == numbers);
}

// Many more blocks than a thread keeps, freed by another thread, over and over: memory comes back through the pool.
void test_cross_thread() {
    constexpr size_t kBlocks = sa::kMostCached * 5;
    std::set<void*> seen;
    for (int round = 0; round < 20; ++round) {
        std::vector<Held> held;
        std::thread producer([&] {
            for (size_t i = 0; i < kBlocks; ++i) held.push_back(take(48, static_cast<unsigned char>(i)));
        });
        producer.join();
        for (const Held& h : held) seen.insert(h.p);
        std::thread consumer([&] {
            bool ok = true;
            for (const Held& h : held) {
                ok = ok && intact(h);
                sa::deallocate(h.p, h.n);
            }
            NATPY_CHECK(ok);
        });
        consumer.join();
    }
#if !defined(NATPY_RT_SYSTEM_ALLOC)
    NATPY_CHECK(seen.size() < kBlocks * 4);
#endif
}

void test_concurrent() {
    std::vector<std::thread> threads;
    std::vector<int> bad(8, 0);
    for (int t = 0; t < 8; ++t) {
        threads.emplace_back([&bad, t] {
            std::vector<Held> held;
            uint32_t state = 7u + static_cast<uint32_t>(t);
            for (int i = 0; i < 60000; ++i) {
                state = state * 1103515245u + 12345u;
                if (held.size() < 900 && (state >> 16) % 5 < 3) {
                    held.push_back(take(1 + (state >> 8) % 256, static_cast<unsigned char>(state)));
                } else if (!held.empty()) {
                    const size_t at = (state >> 4) % held.size();
                    if (!intact(held[at])) ++bad[static_cast<size_t>(t)];
                    sa::deallocate(held[at].p, held[at].n);
                    held[at] = held.back();
                    held.pop_back();
                }
            }
            for (const Held& h : held) sa::deallocate(h.p, h.n);
        });
    }
    for (std::thread& t : threads) t.join();
    for (int b : bad) NATPY_CHECK_EQ(b, 0);
}

// The threads' shared stacks: each chain put in comes out once, whoever takes it, and the nodes are used again.
void test_stacks() {
    namespace pool = NatPy::rt::block_pool;
    constexpr size_t kChains = 5000;  // more than the first segment of nodes holds
    static constinit pool::Stacks stacks;
    static constinit pool::Stacks::Head heads[2]{};
    std::vector<std::atomic<int>> held(kChains);
    for (size_t i = 0; i < kChains; ++i) stacks.push(heads[i % 2], &held[i]);
    std::vector<std::thread> threads;
    std::atomic<int> wrong{0};
    for (int t = 0; t < 8; ++t) {
        threads.emplace_back([&, t] {
            for (int i = 0; i < 100000; ++i) {
                auto* const chain = static_cast<std::atomic<int>*>(stacks.pop(heads[(i + t) % 2]));
                if (chain == nullptr) continue;
                if (chain->fetch_add(1) != 0) ++wrong;
                chain->fetch_sub(1);
                stacks.push(heads[i % 2], chain);
            }
        });
    }
    for (std::thread& t : threads) t.join();
    NATPY_CHECK_EQ(wrong, 0);
    std::set<void*> left;
    for (pool::Stacks::Head& head : heads) {
        while (void* const chain = stacks.pop(head)) left.insert(chain);
        NATPY_CHECK(stacks.pop(head) == nullptr);
    }
    NATPY_CHECK_EQ(left.size(), kChains);
}

// Threads that carve from the same chunks get memory of their own, also where several make the next chunk at once.
void test_fresh() {
    namespace pool = NatPy::rt::block_pool;
    static constinit pool::Fresh fresh;
    std::vector<std::vector<char*>> got(8);
    std::vector<std::thread> threads;
    for (std::vector<char*>& mine : got) {
        threads.emplace_back([&mine] {
            for (int i = 0; i < 200; ++i) mine.push_back(fresh.take());
        });
    }
    for (std::thread& t : threads) t.join();
    std::set<char*> batches;
    for (const std::vector<char*>& mine : got) batches.insert(mine.begin(), mine.end());
    NATPY_CHECK_EQ(batches.size(), got.size() * 200);
    for (auto it = batches.begin(); std::next(it) != batches.end(); ++it) {
        NATPY_CHECK(*std::next(it) - *it >= static_cast<std::ptrdiff_t>(pool::Fresh::kBatch));
    }

    // The thread that comes second drops what it made.
    int first = 1, second = 2, dropped = 0;
    std::atomic<int*> at{&first};
    pool::Stacks::publish(at, &second, [&](int* mine) { dropped = *mine; });
    NATPY_CHECK(at == &first);
    NATPY_CHECK_EQ(dropped, 2);
}

}  // namespace small_alloc_test

int main() {
    small_alloc_test::test_stacks();
    small_alloc_test::test_fresh();
    small_alloc_test::test_sizes();
    small_alloc_test::test_after_thread_end();
    small_alloc_test::test_allocator();
    small_alloc_test::test_cross_thread();
    small_alloc_test::test_concurrent();
    return natpy::test::finish("small_alloc_test");
}

#else

int main() { return natpy::test::finish("small_alloc_test"); }

#endif
