// What the threads of a --no-gc program share, without a lock (docs/01-type-system/memory-model.md §4a): stacks of
// chains, and the chunks new blocks are carved from. Included once, by the `builtins` owner (state_impl.h).
//
// A stack's head is an index into a table of nodes and a tag, both of 32 bits, in one 64-bit word. Each node holds one
// chain as an ordinary pointer, so nothing depends on how many bits an address has or on what its top byte carries
// (arm64's tagged pointers), and a thread that lost a race reads a node, never memory the program may be using.
//
// ABA: a pop may replace the head (i, t) only if node i is still first with the `next` it read. `next` changes only
// while i is off the stack, and putting i back adds one to the tag, which no pop changes. The pop would have to sleep
// through exactly a multiple of 2^32 pushes onto that one stack to be fooled. A push hands over a thread's surplus, some
// 256 blocks that were freed one by one, so that is over 10^12 frees: hours of one stack's whole traffic. (Only a thread
// past its end pushes single blocks.)
//
// Order: a push publishes the chain (release), and the load that finds it acquires. Every change of a head is a
// read-modify-write, so an acquiring load also sees what earlier pushes published, on any CPU.
#pragma once

#include <atomic>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <new>

namespace NatPy::rt::block_pool {

static_assert(std::atomic<uint64_t>::is_always_lock_free && std::atomic<void*>::is_always_lock_free);

class Stacks {
public:
    using Head = std::atomic<uint64_t>;  // (tag << 32) | index; index 0 is an empty stack

    void push(Head& head, void* chain) {
        const uint32_t i = new_node();
        node(i).chain = chain;
        link(head, i);
    }

    // One chain of the stack, or null.
    void* pop(Head& head) noexcept {
        const uint32_t i = unlink(head);
        if (i == 0) return nullptr;
        void* const chain = node(i).chain;
        link(free_, i);
        return chain;
    }

private:
    struct Node {
        void* chain = nullptr;
        std::atomic<uint32_t> next{0};
    };
    static constexpr uint32_t kFirst = 1024;  // nodes in segment 0; each later one doubles
    static constexpr unsigned kSegments = 22;

    void link(Head& head, uint32_t i) noexcept {
        Node& n = node(i);
        uint64_t h = head.load(std::memory_order_relaxed);
        do {
            n.next.store(static_cast<uint32_t>(h), std::memory_order_relaxed);
        } while (!head.compare_exchange_weak(h, (((h >> 32) + 1) << 32) | i, std::memory_order_release,
                                             std::memory_order_relaxed));
    }

    uint32_t unlink(Head& head) noexcept {
        uint64_t h = head.load(std::memory_order_acquire);
        while (const uint32_t i = static_cast<uint32_t>(h)) {
            const uint64_t rest = (h >> 32 << 32) | node(i).next.load(std::memory_order_relaxed);
            if (head.compare_exchange_weak(h, rest, std::memory_order_acquire, std::memory_order_acquire)) return i;
        }
        return 0;
    }

    static unsigned segment_of(uint32_t at) noexcept { return static_cast<unsigned>(std::bit_width(at / kFirst + 1)) - 1; }

    Node& node(uint32_t i) noexcept {
        const uint32_t at = i - 1;
        const unsigned s = segment_of(at);
        return segments_[s].load(std::memory_order_acquire)[at - kFirst * ((1u << s) - 1)];
    }

    // Nodes are reused and never freed, so there are never more than there were chains at once.
    uint32_t new_node() {
        if (const uint32_t i = unlink(free_)) return i;
        const uint32_t at = made_.fetch_add(1, std::memory_order_relaxed);
        const unsigned s = segment_of(at);
        if (segments_[s].load(std::memory_order_acquire) == nullptr) {
            publish(segments_[s], new Node[size_t{kFirst} << s], [](Node* mine) { delete[] mine; });
        }
        return at + 1;
    }

    Head free_{0};
    std::atomic<uint32_t> made_{0};
    std::atomic<Node*> segments_[kSegments]{};

public:
    // Makes `mine` what `at` holds if that is still `old`; else drops it, since another thread was first.
    template <typename T, typename Drop>
    static void publish(std::atomic<T*>& at, T* mine, Drop drop, T* old = nullptr) noexcept {
        if (!at.compare_exchange_strong(old, mine, std::memory_order_acq_rel)) drop(mine);
    }
};

// Memory nothing has used yet, in batches: one atomic addition each, out of chunks that are never returned.
class Fresh {
public:
    static constexpr size_t kBatch = 4096;

    char* take() {
        for (;;) {
            Chunk* const c = chunk_.load(std::memory_order_acquire);
            if (c != nullptr) {
                const uint32_t i = c->used.fetch_add(1, std::memory_order_relaxed);
                if (i < kBatches) return c->base + i * kBatch;
            }
            // A used-up chunk's descriptor stays: another thread may still be adding to it.
            auto* const made = new Chunk{static_cast<char*>(::operator new(kBatches * kBatch, std::align_val_t(16)))};
            Stacks::publish(chunk_, made, [](Chunk* mine) {
                ::operator delete(mine->base, std::align_val_t(16));
                delete mine;
            }, c);
        }
    }

private:
    static constexpr uint32_t kBatches = 64;
    struct Chunk {
        char* base;
        std::atomic<uint32_t> used{0};
    };
    std::atomic<Chunk*> chunk_{nullptr};
};

}  // namespace NatPy::rt::block_pool
