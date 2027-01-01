#pragma once

// The coroutines behind `async def` (docs/03-semantics/async.md): what a body compiles to, what `await` does with it and
// the driver that runs a task's step. Only a module that uses async includes this header: it is not in natpy.h.
//
// - A coroutine called inside an `await` starts at once, on the stack of the one that awaits it: one that does not
//   suspend costs a call, and Clang places its frame inside the awaiting one's.
// - One that suspends leaves the innermost coroutine in the step (AsyncStep::leaf) and every resume() on the way
//   returns, so the step ends. The next one resumes that innermost coroutine and then, as each finishes, the one that
//   awaits it: a loop, never a chain of tail calls, which not every backend guarantees.

#include <algorithm>
#include <cmath>
#include <coroutine>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <memory>
#include <new>
#include <optional>
#include <type_traits>
#include <utility>

#include "exceptions.h"
#include "function.h"
#include "generator.h"
#include "object.h"
#if defined(NATPY_RT_NO_GC)
#include "detail/small_alloc.h"
#endif

#if defined(__has_cpp_attribute)
#if __has_cpp_attribute(clang::coro_await_elidable)
#define NATPY_RT_AWAIT_ELIDABLE [[clang::coro_await_elidable]]
#endif
#endif
#if !defined(NATPY_RT_AWAIT_ELIDABLE)
#define NATPY_RT_AWAIT_ELIDABLE
#endif

namespace NatPy {
namespace rt {

// ---- frames ----

// Memory for coroutine frames, recycled per thread. With the collector a frame is a managed object that its coroutine
// owns (a root): a handle in it is then a child the collector traces, not an external root with a cell of its own
// (third_party/sgcl/SPEC.md §4.3).
namespace async_frame {

inline constexpr size_t kSizes[] = {192, 256, 384, 512, 768, 1024, 1536, 2048, 3072, 4096, 8192, 16384, 32768};
inline constexpr size_t kClasses = sizeof(kSizes) / sizeof(kSizes[0]);
// A thread keeps at most this many free frames of a size: none under a sanitizer, which watches what is freed.
#if defined(NATPY_RT_SYSTEM_ALLOC)
inline constexpr unsigned kMostCached = 0;
#else
inline constexpr unsigned kMostCached = 1024;
#endif

#if defined(NATPY_RT_NO_GC)
struct Block {
    Block* next;
};
inline constexpr size_t kHeader = 0;
inline Block* make(size_t c) { return static_cast<Block*>(::operator new(kSizes[c])); }
inline void drop(Block* b) noexcept { ::operator delete(b); }
#else
// Its constructor makes the collector look for handles in it (SPEC.md §4.4).
struct alignas(16) Block {
    Block() noexcept {}
    sgcl::unique_ptr<Block> owner;
    Block* next = nullptr;
};
template <size_t N>
struct SizedBlock : Block {
    SizedBlock() noexcept {}
    alignas(16) unsigned char bytes[N - sizeof(Block)];
};
inline constexpr size_t kHeader = sizeof(Block);
template <size_t C>
Block* make_sized() {
    sgcl::unique_ptr<Block> owner = sgcl::make_tracked<SizedBlock<kSizes[C]>>();
    Block* const b = owner.get();
    b->owner = std::move(owner);
    return b;
}
template <size_t... C>
Block* make_class(size_t c, std::index_sequence<C...>) {
    Block* b = nullptr;
    (void)((c == C ? (b = make_sized<C>(), true) : false) || ...);
    return b;
}
inline Block* make(size_t c) { return make_class(c, std::make_index_sequence<kClasses>{}); }
inline void drop(Block* b) noexcept { sgcl::unique_ptr<Block> owner = std::move(b->owner); }
#endif

struct Lists {
    Block* first[kClasses];
    unsigned held[kClasses];
    bool registered;
    bool ended;
};
// Trivially constructed and destroyed: a frame may be freed at any point of a thread's life.
// natpy-state: a cache of free blocks; a copy per image is harmless
inline constinit thread_local Lists lists{};

struct ThreadEnd {
    Lists* const of = &lists;
    ~ThreadEnd() {
        of->ended = true;
        for (Block*& first : of->first) {
            while (first != nullptr) drop(std::exchange(first, first->next));
        }
    }
};

inline size_t class_of(size_t n) noexcept {
    size_t c = 0;
    while (c < kClasses && kSizes[c] < n) ++c;
    return c;
}

inline void* allocate(size_t n) {
#if defined(NATPY_RT_NO_GC)
    if (n <= small_alloc::kLargest) return small_alloc::allocate(n);
#endif
    const size_t c = class_of(n + kHeader);
    if (c == kClasses) return ::operator new(n);
    Lists& l = lists;
    Block* b = l.first[c];
    if (b != nullptr) {
        l.first[c] = b->next;
        --l.held[c];
    } else {
        b = make(c);
    }
    return reinterpret_cast<unsigned char*>(b) + kHeader;
}

inline void deallocate(void* p, size_t n) noexcept {
#if defined(NATPY_RT_NO_GC)
    if (n <= small_alloc::kLargest) return small_alloc::deallocate(p, n);
#endif
    const size_t c = class_of(n + kHeader);
    if (c == kClasses) return ::operator delete(p);
    Block* const b = reinterpret_cast<Block*>(static_cast<unsigned char*>(p) - kHeader);
    Lists& l = lists;
    if (l.ended || l.held[c] == kMostCached) return drop(b);
    if (!l.registered) {
        l.registered = true;
        static thread_local ThreadEnd end;  // natpy-state: frees this image's list, at the end of the thread
        (void)end;
    }
    b->next = l.first[c];
    l.first[c] = b;
    ++l.held[c];
}

}  // namespace async_frame

// ---- one step of a task ----

struct CoroPromise;

// What the thread is running, between a resume by the driver and the suspension that ends it.
struct AsyncStep {
    CoroPromise* leaf = nullptr;   // the coroutine that suspended
    void* waits_for = nullptr;     // the future it awaits; null for a bare yield
    NullableRef<Exception>* thrown = nullptr;  // raised where the leaf suspended, when the driver resumes it
    AsyncStep* outer = nullptr;
};
NATPY_RT_API AsyncStep*& natpy_async_step() noexcept;
// The event loop that runs on this thread, an asyncio.AbstractEventLoop, or null. Whoever runs it holds it.
NATPY_RT_API void*& natpy_async_loop() noexcept;

// How a compiled coroutine is called: its first parameter.
enum class CoroStart : unsigned char {
    Later,        // an object: the body runs when somebody awaits it
    Now,          // the operand of an `await`
    NowBorrowed,  // the same, and whoever awaits it holds the receiver
};

struct CoroPromise {
    std::coroutine_handle<> self;
    CoroPromise* parent = nullptr;  // the coroutine that awaits this one, once this one has suspended
    std::exception_ptr failure;
    bool settled = false;  // it gave control back to whoever awaits it
    bool later = false;
    bool keeps_receiver = false;
    // The receiver of a method, for as long as the body can run: whoever called it may drop it meanwhile. Only
    // constructed where it holds one, since a handle that the collector tracks costs something even when it is null.
    union {
        NullableRef<object> receiver;
    };

    // C++ passes the arguments of the coroutine: the receiver of a method first, then the CoroStart and the parameters. A
    // value type's method runs in a lambda over a copy of `self`, which comes after the lambda itself.
    template <typename First, typename... Args>
    explicit CoroPromise(First& first, Args&... args) {
        CoroStart start = CoroStart::Now;
        if constexpr (std::is_same_v<std::remove_cv_t<First>, CoroStart>) {
            start = first;
        } else {
            bool found = false;
            ((std::is_same_v<std::remove_cv_t<Args>, CoroStart> && !found ? (found = true, start = start_of(args)) : start), ...);
        }
        later = start == CoroStart::Later;
        if constexpr (std::is_base_of_v<object, std::remove_cv_t<First>>) {
            if (start == CoroStart::NowBorrowed) return;
            ::new (static_cast<void*>(&receiver))
                NullableRef<object>(natpy_self_ref(const_cast<std::remove_cv_t<First>*>(&first)));
            keeps_receiver = true;
        }
    }
    static CoroStart start_of(CoroStart s) noexcept { return s; }
    template <typename T>
    static CoroStart start_of(const T&) noexcept { return CoroStart::Now; }
    ~CoroPromise() {
        if (keeps_receiver) receiver.~NullableRef<object>();
    }
    CoroPromise(const CoroPromise&) = delete;
    CoroPromise& operator=(const CoroPromise&) = delete;

    static void* operator new(size_t n) { return async_frame::allocate(n); }
    static void operator delete(void* p, size_t n) noexcept { async_frame::deallocate(p, n); }

    struct Start {
        bool later;
        bool await_ready() const noexcept { return !later; }
        void await_suspend(std::coroutine_handle<>) const noexcept {}
        void await_resume() const noexcept {}
    };
    Start initial_suspend() const noexcept { return {later}; }
    struct Finish {
        bool await_ready() const noexcept { return false; }
        template <typename P>
        void await_suspend(std::coroutine_handle<P> h) const noexcept { h.promise().settled = true; }
        void await_resume() const noexcept {}
    };
    Finish final_suspend() const noexcept { return {}; }
    void unhandled_exception() noexcept { failure = std::current_exception(); }
};

template <typename T>
class CoroutineImpl;

template <typename T>
struct CoroResult : CoroPromise {
    using CoroPromise::CoroPromise;
    std::optional<T> value;
    template <typename U>
    void return_value(U&& v) { value.emplace(std::forward<U>(v)); }
    T take() { return *std::move(value); }
};
template <>
struct CoroResult<void> : CoroPromise {
    using CoroPromise::CoroPromise;
    void return_void() const noexcept {}
    void take() const noexcept {}
};

// What an `async def` whose result is a `T` compiles to: it owns the frame.
template <typename T>
class NATPY_RT_AWAIT_ELIDABLE CoroutineImpl {
public:
    using value_type = T;

    struct promise_type : CoroResult<T> {
        template <typename... Args>
        explicit promise_type(Args&... args) : CoroResult<T>(args...) {}

        CoroutineImpl get_return_object() noexcept {
            const auto h = std::coroutine_handle<promise_type>::from_promise(*this);
            this->self = h;
            return CoroutineImpl(h);
        }
    };
    using Handle = std::coroutine_handle<promise_type>;

    CoroutineImpl() noexcept = default;
    explicit CoroutineImpl(Handle h) noexcept : h_(h) {}
    CoroutineImpl(CoroutineImpl&& o) noexcept : h_(std::exchange(o.h_, Handle{})) {}
    CoroutineImpl& operator=(CoroutineImpl&& o) noexcept {
        if (this != &o) {
            if (h_) h_.destroy();
            h_ = std::exchange(o.h_, Handle{});
        }
        return *this;
    }
    ~CoroutineImpl() {
        if (h_) h_.destroy();
    }

    explicit operator bool() const noexcept { return static_cast<bool>(h_); }
    promise_type& promise() const noexcept { return h_.promise(); }

    // Started by the call already, except one that was made for later.
    struct Awaiter {
        Handle h;
        bool await_ready() const {
            promise_type& p = h.promise();
            if (p.later) {
                p.later = false;
                h.resume();
            }
            return p.settled;
        }
        template <typename P>
        void await_suspend(std::coroutine_handle<P> by) const noexcept { h.promise().parent = &by.promise(); }
        T await_resume() const {
            return result_of(h.promise());
        }
    };
    Awaiter operator co_await() const& noexcept { return {h_}; }
    // Of one that finished: what it returned, or the exception that ended it.
    T result() const { return result_of(h_.promise()); }

private:
    static T result_of(promise_type& p) {
        if (p.failure) std::rethrow_exception(std::move(p.failure));
        return p.take();
    }
    Handle h_;
};

// Runs `at` and, as each finishes, the coroutine that awaits it. True once the outermost one finished; otherwise `at`
// is the one to resume, and `step` says what it waits for.
inline bool natpy_async_drive(CoroPromise*& at, AsyncStep& step) {
    for (CoroPromise* p = at;;) {
        CoroPromise* const parent = p->parent;
        step.leaf = nullptr;
        p->self.resume();
        if (step.leaf != nullptr) {
            at = step.leaf;
            return false;
        }
        if (parent == nullptr) return true;
        p = parent;
    }
}

// The coroutine of a nested `async def`: it holds the closure, whose captures its body reads for as long as it runs.
template <typename F, typename... A>
auto natpy_run_closure(CoroStart, F body, A... args) -> decltype(body(CoroStart::Now, std::move(args)...)) {
    co_return co_await body(CoroStart::Now, std::move(args)...);
}

// Ends the step until `what`, a future, is done; null waits for one turn of the loop, as `await asyncio.sleep(0)` does.
struct AsyncWait {
    void* what = nullptr;
    bool await_ready() const noexcept { return false; }
    template <typename P>
    void await_suspend(std::coroutine_handle<P> h) const noexcept {
        AsyncStep* const step = natpy_async_step();
        step->leaf = &h.promise();
        step->waits_for = what;
    }
    void await_resume() const {
        AsyncStep* const step = natpy_async_step();
        if (step->thrown != nullptr) natpy_raise(std::move(*std::exchange(step->thrown, nullptr)).unwrap());
    }
};

// NatpyHandlingScope of a handler in a coroutine, which may end on another thread than it began on, when the coroutine is
// dropped while it waits: the top of the stack it began on is then another task's, or nobody's.
class AsyncHandlingScope {
public:
    explicit AsyncHandlingScope(const NullableRef<Exception>& exc) noexcept : node_{exc.operator->(), natpy_handling_top()} {
        natpy_handling_top() = &node_;
    }
    ~AsyncHandlingScope() {
        NatpyHandling*& top = natpy_handling_top();
        if (top == &node_) top = node_.outer;
    }
    AsyncHandlingScope(const AsyncHandlingScope&) = delete;
    AsyncHandlingScope& operator=(const AsyncHandlingScope&) = delete;

private:
    NatpyHandling node_;
};

// What a task runs: the coroutine to resume next, and the exceptions its suspended handlers are handling.
struct AsyncRun {
    CoroPromise* at = nullptr;
    NatpyHandling* handling = nullptr;

    // One step, raising what `thrown` holds, if given, where the coroutine waits. True once it finished.
    bool step(AsyncStep& s, NullableRef<Exception>* thrown) {
        s.thrown = thrown;
        AsyncStep*& current = natpy_async_step();
        s.outer = std::exchange(current, &s);
        NatpyHandling*& top = natpy_handling_top();
        NatpyHandling* const outer = std::exchange(top, handling);
        const bool finished = natpy_async_drive(at, s);
        handling = std::exchange(top, outer);
        current = s.outer;
        return finished;
    }
};

// ---- async generators ----

// What an `async def` that yields compiles to. Each `next()` runs it to its next `yield`; what it awaits on the way
// suspends whoever awaits `next()`.
template <typename T>
class AsyncGeneratorImpl {
public:
    using value_type = T;

    struct promise_type : CoroPromise {
        std::optional<T> current;
        bool running = false;
        bool finished = false;
        bool closing = false;
        // It waits at a `yield` whose `finally` has to run if nobody asks for more.
        bool close_needed = false;

        template <typename... Args>
        explicit promise_type(Args&... args) : CoroPromise(args...) {}

        AsyncGeneratorImpl get_return_object() noexcept {
            const auto h = std::coroutine_handle<promise_type>::from_promise(*this);
            self = h;
            return AsyncGeneratorImpl(h);
        }
        struct Yielded {
            promise_type* p;
            bool await_ready() const noexcept { return false; }
            void await_suspend(std::coroutine_handle<>) const noexcept { p->settled = true; }
            void await_resume() const {
                if (p->closing) throw GeneratorExitSignal{};
            }
        };
        Yielded yield_value(T value) {
            current.emplace(std::move(value));
            close_needed = false;
            return {this};
        }
        template <typename U>
        Yielded yield_value(ProtectedYield<U> value) {
            current.emplace(std::move(value.value));
            close_needed = true;
            return {this};
        }
        void return_void() noexcept { finished = true; }
        void unhandled_exception() noexcept {
            finished = true;
            try {
                throw;
            } catch (const GeneratorExitSignal&) {
            } catch (const NatpyThrown& thrown) {
                if (!closing || !natpy_is_generator_exit(thrown.exc.operator->())) failure = std::current_exception();
            } catch (...) {
                failure = std::current_exception();
            }
        }
    };
    using Handle = std::coroutine_handle<promise_type>;

    AsyncGeneratorImpl() noexcept = default;
    explicit AsyncGeneratorImpl(Handle h) noexcept : h_(h) {}
    AsyncGeneratorImpl(AsyncGeneratorImpl&& o) noexcept : h_(std::exchange(o.h_, Handle{})) {}
    AsyncGeneratorImpl& operator=(AsyncGeneratorImpl&& o) noexcept {
        std::swap(h_, o.h_);
        return *this;
    }
    ~AsyncGeneratorImpl() {
        if (h_) h_.destroy();
    }

    bool running() const noexcept { return h_.promise().running; }
    bool close_needed() const noexcept { return !h_.promise().finished && h_.promise().close_needed; }
    T& current() const noexcept { return *h_.promise().current; }

    struct Awaiter {
        Handle h;
        bool await_ready() const {
            promise_type& p = h.promise();
            if (p.finished) return true;
            p.settled = false;
            p.running = true;
            h.resume();
            return p.settled;
        }
        template <typename P>
        void await_suspend(std::coroutine_handle<P> by) const noexcept { h.promise().parent = &by.promise(); }
        // Whether it yielded.
        bool await_resume() const {
            promise_type& p = h.promise();
            p.running = false;
            if (p.failure) std::rethrow_exception(std::exchange(p.failure, nullptr));
            return !p.finished;
        }
    };
    Awaiter next() const noexcept { return {h_}; }
    // Its `finally` blocks run; true if it yields instead of ending.
    Awaiter close() const noexcept {
        promise_type& p = h_.promise();
        p.closing = true;
        if (!p.close_needed) p.finished = true;
        return {h_};
    }

private:
    Handle h_;
};

// ---- a browser page ----

#if defined(__EMSCRIPTEN__) && !defined(__EMSCRIPTEN_PTHREADS__)
inline constexpr bool kNatpyOnBrowserPage = true;
extern "C" void emscripten_async_call(void (*)(void*), void*, int);
// `call()` from the event loop of the page, in `delay` seconds.
inline void natpy_call_on_page(double delay, const Function<void()>& call) {
    emscripten_async_call(
        [](void* p) {
            const std::unique_ptr<Function<void()>> held(static_cast<Function<void()>*>(p));
            (*held)();
        },
        new Function<void()>(call), static_cast<int>(std::min(std::ceil(delay * 1000.0), 2147483647.0)));
}
#else
inline constexpr bool kNatpyOnBrowserPage = false;
inline void natpy_call_on_page(double, const Function<void()>&) {}
#endif

} // namespace rt
} // namespace NatPy
