// Unit tests of the no-GC backend's small-block allocator (runtime/include/natpy_rt/detail/small_alloc.h): blocks are
// aligned, distinct while alive and reused once freed, on the thread that allocated them, on another one and after a
// thread has ended. Built once per memory backend; the GC backend does not use it and checks nothing here.
#include <cstdint>
#include <cstring>
#include <set>
#include <thread>
#include <vector>

#include "natpy_rt/natpy.h"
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
        NATPY_CHECK(reinterpret_cast<uintptr_t>(h.p) % sa::kGranule == 0);
        NATPY_CHECK(intact(h));
        distinct.insert(h.p);
        sa::deallocate(h.p, h.n);
    }
    NATPY_CHECK_EQ(distinct.size(), held.size());
    // A size of 0 goes to the system, like any above the largest class.
    sa::deallocate(sa::allocate(0), 0);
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

}  // namespace small_alloc_test

int main() {
    small_alloc_test::test_sizes();
    small_alloc_test::test_cross_thread();
    small_alloc_test::test_concurrent();
    return natpy::test::finish("small_alloc_test");
}

#else

int main() { return natpy::test::finish("small_alloc_test"); }

#endif
