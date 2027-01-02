#pragma once

// C++ glue backing `natpy_stdlib/threading.py`.
//
// NatPy's threading model is **native OS threads** -- see
// docs/03-semantics/concurrency.md for the full design record (why native
// std::thread rather than a green-thread/coroutine model, the GC/refcount
// safety argument, the no-GIL deviation from CPython, daemon-thread exit
// semantics, and what is intentionally excluded).
//
//   threading.Thread  -> std::thread
//   threading.Lock    -> std::timed_mutex        + a held flag
//   threading.RLock   -> std::recursive_timed_mutex + owner/depth bookkeeping
//   threading.Event   -> std::mutex + std::condition_variable + bool
//   threading.Condition / Semaphore / Barrier -> std::mutex + std::condition_variable state
//   concurrent.futures.ThreadPoolExecutor     -> NatpyWorkPool (a std::thread pool + task deque)
//   concurrent.futures.Future                 -> NatpyFutureState (done flag + exception_ptr)
//
// Both memory backends are already engineered for concurrent access (the
// SGCL collector runs on its own background thread and auto-registers every
// thread that touches it via a `thread_local`; the --no-gc backend's
// refcount is `std::atomic<uint32_t>` with acq/rel ordering, explicitly for
// "thread visibility across hardware cores"), so a spawned std::thread that
// allocates and mutates NatPy objects is sound on both.

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <deque>
#include <exception>
#include <functional>
#include <memory>
#include <mutex>
#include <thread>
#include <unordered_set>
#include <vector>

#include "export.h"
#include "process.h"

namespace NatPy {
namespace rt {

// --- thread identity ---------------------------------------------------

// A stable, non-zero-ish integer id for the calling OS thread. CPython's
// `threading.get_ident()` is likewise an opaque, reusable-after-exit
// integer with no portable meaning beyond "distinct while both threads are
// alive".
inline uint64_t natpy_rt_thread_ident() noexcept {
    return static_cast<uint64_t>(std::hash<std::thread::id>{}(std::this_thread::get_id()));
}

// The process-wide threading state below is defined by the `builtins` owner (detail/state_impl.h), so threads and
// executors started from any image are counted, joined and drained together (shared-libraries.md I1).

// Monotonic counter for synthesizing default `Thread` names ("Thread-1",
// "Thread-2", ...). Not CPython's exact numbering (which also counts
// through a lock), but the same shape.
NATPY_RT_API int64_t natpy_rt_thread_next_counter() noexcept;

// Count of NatPy `Thread`s that have been started and whose `run()` has not
// yet returned. `threading.active_count()` adds 1 for the main thread.
NATPY_RT_API std::atomic<int64_t>& natpy_rt_thread_active_counter() noexcept;

inline std::chrono::steady_clock::duration natpy_rt_seconds(double s) noexcept {
    return std::chrono::duration_cast<std::chrono::steady_clock::duration>(
        std::chrono::duration<double>(s));
}

// --- Lock: non-recursive, NOT owner-checked (matches CPython) ----------

struct NatpyLock {
    std::timed_mutex m;
    std::atomic<bool> held{false};
};

// `blocking=false` -> one non-blocking try. `timeout < 0` -> block forever.
// `timeout >= 0` -> timed wait. Returns whether the lock was acquired.
inline bool natpy_rt_lock_acquire(NatpyLock& L, bool blocking, double timeout) {
    if (!blocking) {
        if (L.m.try_lock()) { L.held.store(true, std::memory_order_release); return true; }
        return false;
    }
    if (timeout < 0.0) {
        L.m.lock();
        L.held.store(true, std::memory_order_release);
        return true;
    }
    if (L.m.try_lock_for(natpy_rt_seconds(timeout))) {
        L.held.store(true, std::memory_order_release);
        return true;
    }
    return false;
}

// Returns false if the lock was not held (caller raises RuntimeError,
// matching CPython's "release unlocked lock").
inline bool natpy_rt_lock_release(NatpyLock& L) {
    if (!L.held.exchange(false, std::memory_order_acq_rel)) return false;
    L.m.unlock();
    return true;
}

inline bool natpy_rt_lock_locked(NatpyLock& L) {
    return L.held.load(std::memory_order_acquire);
}

// --- RLock: recursive, owner-checked on release ------------------------

struct NatpyRLock {
    std::recursive_timed_mutex m;
    std::atomic<uint64_t> owner{0};  // thread ident of current owner, 0 = free
    int64_t depth{0};                // guarded by `m` (only the owner touches it)
};

inline bool natpy_rt_rlock_acquire(NatpyRLock& L, bool blocking, double timeout) {
    bool got;
    if (!blocking) {
        got = L.m.try_lock();
    } else if (timeout < 0.0) {
        L.m.lock();
        got = true;
    } else {
        got = L.m.try_lock_for(natpy_rt_seconds(timeout));
    }
    if (got) {
        L.owner.store(natpy_rt_thread_ident(), std::memory_order_release);
        L.depth += 1;
    }
    return got;
}

// Returns false if the calling thread does not own the lock (caller raises
// RuntimeError, matching CPython's "cannot release un-acquired lock").
inline bool natpy_rt_rlock_release(NatpyRLock& L) {
    if (L.owner.load(std::memory_order_acquire) != natpy_rt_thread_ident()) return false;
    L.depth -= 1;
    if (L.depth == 0) L.owner.store(0, std::memory_order_release);
    L.m.unlock();
    return true;
}

inline bool natpy_rt_rlock_locked(NatpyRLock& L) {
    return L.owner.load(std::memory_order_acquire) != 0;
}

// Spends a wait on what the thread's releases left over, until `ready()`: an idle thread holds no memory that nothing
// uses. `timeout`, if any, loses the time this takes.
template <typename Ready>
void natpy_rt_release_while_waiting(std::unique_lock<std::mutex>& g, Ready ready, double* timeout = nullptr) {
    const auto start = std::chrono::steady_clock::now();
    const auto spent = [&] { return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count(); };
    for (bool more = true; more && !ready() && (timeout == nullptr || spent() < *timeout);) {
        g.unlock();
        more = natpy_rt_release_some();
        g.lock();
    }
    if (timeout != nullptr) *timeout -= spent();
}

// --- Event -----------------------------------------------------------

struct NatpyEvent {
    std::mutex m;
    std::condition_variable cv;
    bool flag{false};
};

inline void natpy_rt_event_set(NatpyEvent& E) {
    { std::lock_guard<std::mutex> g(E.m); E.flag = true; }
    E.cv.notify_all();
}

inline void natpy_rt_event_clear(NatpyEvent& E) {
    std::lock_guard<std::mutex> g(E.m);
    E.flag = false;
}

inline bool natpy_rt_event_is_set(NatpyEvent& E) {
    std::lock_guard<std::mutex> g(E.m);
    return E.flag;
}

// Returns the flag value once done waiting (true unless a finite timeout
// elapsed first), matching CPython's `Event.wait`.
inline bool natpy_rt_event_wait(NatpyEvent& E, bool has_timeout, double timeout) {
    std::unique_lock<std::mutex> g(E.m);
    const auto ready = [&] { return E.flag; };
    natpy_rt_release_while_waiting(g, ready, has_timeout ? &timeout : nullptr);
    if (!has_timeout) {
        E.cv.wait(g, ready);
        return true;
    }
    return E.cv.wait_for(g, natpy_rt_seconds(timeout), ready);
}

// Seconds on the monotonic clock, for deadlines computed in Python (`Condition.wait_for`).
inline double natpy_rt_monotonic() noexcept {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

// --- RLock full release, for Condition.wait ----------------------------

// Releases every level the calling thread holds; returns that depth, or 0 if it is not the owner.
inline int64_t natpy_rt_rlock_release_all(NatpyRLock& L) {
    if (L.owner.load(std::memory_order_acquire) != natpy_rt_thread_ident()) return 0;
    int64_t depth = L.depth;
    L.depth = 0;
    L.owner.store(0, std::memory_order_release);
    for (int64_t i = 0; i < depth; ++i) L.m.unlock();
    return depth;
}

inline void natpy_rt_rlock_reacquire(NatpyRLock& L, int64_t depth) {
    for (int64_t i = 0; i < depth; ++i) L.m.lock();
    L.owner.store(natpy_rt_thread_ident(), std::memory_order_release);
    L.depth = depth;
}

inline bool natpy_rt_rlock_is_owned(NatpyRLock& L) {
    return L.owner.load(std::memory_order_acquire) == natpy_rt_thread_ident();
}

// --- Condition -------------------------------------------------------
//
// Waiters queue FIFO with a ticket taken *before* the user lock is released, so a notify issued
// between that release and the wait is never lost; notify(n) wakes the n oldest waiters, and a
// waiter that times out leaves the queue so it never absorbs a later notify.

struct NatpyCondition {
    std::mutex m;
    std::condition_variable cv;
    uint64_t next_ticket{0};
    std::deque<uint64_t> waiting;
    std::unordered_set<uint64_t> woken;
};

inline uint64_t natpy_rt_cond_enqueue(NatpyCondition& C) {
    std::lock_guard<std::mutex> g(C.m);
    uint64_t t = ++C.next_ticket;
    C.waiting.push_back(t);
    return t;
}

// Returns whether the waiter was notified (false: the timeout elapsed first).
inline bool natpy_rt_cond_wait(NatpyCondition& C, uint64_t ticket, bool has_timeout, double timeout) {
    std::unique_lock<std::mutex> g(C.m);
    auto notified = [&] { return C.woken.count(ticket) != 0; };
    natpy_rt_release_while_waiting(g, notified, has_timeout ? &timeout : nullptr);
    if (!has_timeout) {
        C.cv.wait(g, notified);
    } else {
        C.cv.wait_for(g, natpy_rt_seconds(timeout), notified);
    }
    if (C.woken.erase(ticket) != 0) return true;
    C.waiting.erase(std::remove(C.waiting.begin(), C.waiting.end(), ticket), C.waiting.end());
    return false;
}

inline void natpy_rt_cond_notify(NatpyCondition& C, int64_t n) {
    {
        std::lock_guard<std::mutex> g(C.m);
        for (; n > 0 && !C.waiting.empty(); --n) {
            C.woken.insert(C.waiting.front());
            C.waiting.pop_front();
        }
    }
    C.cv.notify_all();
}

inline void natpy_rt_cond_notify_all(NatpyCondition& C) {
    natpy_rt_cond_notify(C, INT64_MAX);
}

// --- Semaphore / BoundedSemaphore ------------------------------------

struct NatpySemaphore {
    std::mutex m;
    std::condition_variable cv;
    int64_t value{1};
    int64_t bound{-1};  // the initial value for a BoundedSemaphore, -1 for an unbounded one
};

inline bool natpy_rt_sem_acquire(NatpySemaphore& S, bool blocking, bool has_timeout, double timeout) {
    std::unique_lock<std::mutex> g(S.m);
    auto available = [&] { return S.value > 0; };
    if (!blocking) {
        if (!available()) return false;
    } else if (!has_timeout) {
        natpy_rt_release_while_waiting(g, available);
        S.cv.wait(g, available);
    } else if (!S.cv.wait_for(g, natpy_rt_seconds(timeout), available)) {
        return false;
    }
    --S.value;
    return true;
}

// Returns false (nothing released) when a bounded semaphore would exceed its initial value.
inline bool natpy_rt_sem_release(NatpySemaphore& S, int64_t n) {
    {
        std::lock_guard<std::mutex> g(S.m);
        if (S.bound >= 0 && S.value + n > S.bound) return false;
        S.value += n;
    }
    if (n == 1) S.cv.notify_one();
    else S.cv.notify_all();
    return true;
}

// --- Barrier ---------------------------------------------------------
//
// CPython's state machine: 0 filling, 1 draining (the last arrival released this generation and
// its waiters are leaving), -1 resetting, -2 broken -- plus 2 while the last arrival runs the
// action, which CPython does under the barrier's lock. An arrival while acting, draining or
// resetting waits for the barrier to empty, so it always joins the next generation.

struct NatpyBarrier {
    std::mutex m;
    std::condition_variable cv;
    int64_t parties{1};
    int64_t count{0};
    int state{0};
};

namespace detail_threading {
inline void barrier_leave_locked(NatpyBarrier& B) {
    --B.count;
    if (B.count == 0 && (B.state == -1 || B.state == 1)) {
        B.state = 0;
        B.cv.notify_all();
    }
}
}  // namespace detail_threading

// The caller's arrival index, `parties - 1` for the last arrival (which must then call
// natpy_rt_barrier_finish), or -1 when the barrier is or becomes broken.
inline int64_t natpy_rt_barrier_arrive(NatpyBarrier& B, bool has_timeout, double timeout) {
    auto deadline = std::chrono::steady_clock::now() + natpy_rt_seconds(has_timeout ? timeout : 0.0);
    std::unique_lock<std::mutex> g(B.m);
    B.cv.wait(g, [&] { return B.state == 0 || B.state == -2; });
    if (B.state < 0) return -1;
    int64_t index = B.count++;
    if (index + 1 == B.parties) {
        B.state = 2;
        return index;
    }
    auto released = [&] { return B.state == 1 || B.state < 0; };
    bool in_time = true;
    if (!has_timeout) {
        B.cv.wait(g, released);
    } else {
        in_time = B.cv.wait_until(g, deadline, released);
    }
    if (!in_time) {
        B.state = -2;
        B.cv.notify_all();
    }
    const bool broken = B.state < 0;
    detail_threading::barrier_leave_locked(B);
    return broken ? -1 : index;
}

// The last arrival's release (`ok`) or break (its action raised); an abort() or reset() during
// the action already decided the generation's outcome.
inline void natpy_rt_barrier_finish(NatpyBarrier& B, bool ok) {
    std::lock_guard<std::mutex> g(B.m);
    if (B.state == 2) B.state = ok ? 1 : -2;
    B.cv.notify_all();
    detail_threading::barrier_leave_locked(B);
}

inline void natpy_rt_barrier_abort(NatpyBarrier& B) {
    std::lock_guard<std::mutex> g(B.m);
    B.state = -2;
    B.cv.notify_all();
}

inline void natpy_rt_barrier_reset(NatpyBarrier& B) {
    std::lock_guard<std::mutex> g(B.m);
    if (B.count > 0) {
        if (B.state == 0 || B.state == 2 || B.state == -2) B.state = -1;
    } else {
        B.state = 0;
    }
    B.cv.notify_all();
}

inline int64_t natpy_rt_barrier_waiting(NatpyBarrier& B) {
    std::lock_guard<std::mutex> g(B.m);
    return B.state == 0 ? B.count : 0;
}

inline bool natpy_rt_barrier_broken(NatpyBarrier& B) {
    std::lock_guard<std::mutex> g(B.m);
    return B.state == -2;
}

// --- Future state ----------------------------------------------------
//
// The result itself lives in the Python-side `Future[R]`; this holds completion and the raised
// exception, kept as an `exception_ptr` so `result()` rethrows its dynamic type. `wait` and
// `as_completed` register a shared NatpyFutureWaiter, a counter every completion bumps.

struct NatpyFutureWaiter {
    std::mutex m;
    std::condition_variable cv;
    int64_t completions{0};
};

struct NatpyFutureState {
    std::mutex m;
    std::condition_variable cv;
    bool running{false};
    bool done{false};
    std::exception_ptr error;
    std::vector<std::shared_ptr<NatpyFutureWaiter>> waiters;
};

inline void natpy_rt_future_set_running(NatpyFutureState& F) {
    std::lock_guard<std::mutex> g(F.m);
    F.running = true;
}

inline void natpy_rt_future_finish(NatpyFutureState& F, std::exception_ptr error) {
    std::vector<std::shared_ptr<NatpyFutureWaiter>> waiters;
    {
        std::lock_guard<std::mutex> g(F.m);
        F.error = std::move(error);
        F.done = true;
        F.running = false;
        waiters.swap(F.waiters);
    }
    F.cv.notify_all();
    for (const auto& w : waiters) {
        { std::lock_guard<std::mutex> g(w->m); ++w->completions; }
        w->cv.notify_all();
    }
}

// Runs `body` (which stores the result), recording a raised exception instead of propagating it.
template <typename Body>
void natpy_rt_future_run(NatpyFutureState& F, Body&& body) {
    natpy_rt_future_set_running(F);
    std::exception_ptr error;
    try {
        body();
    } catch (...) {
        error = std::current_exception();
    }
    natpy_rt_future_finish(F, std::move(error));
}

// Returns whether the future finished before the timeout.
inline bool natpy_rt_future_wait(NatpyFutureState& F, bool has_timeout, double timeout) {
    std::unique_lock<std::mutex> g(F.m);
    if (!has_timeout) {
        natpy_rt_release_while_waiting(g, [&] { return F.done; });
        F.cv.wait(g, [&] { return F.done; });
        return true;
    }
    return F.cv.wait_for(g, natpy_rt_seconds(timeout), [&] { return F.done; });
}

inline bool natpy_rt_future_done(NatpyFutureState& F) {
    std::lock_guard<std::mutex> g(F.m);
    return F.done;
}

inline bool natpy_rt_future_running(NatpyFutureState& F) {
    std::lock_guard<std::mutex> g(F.m);
    return F.running;
}

inline bool natpy_rt_future_failed(NatpyFutureState& F) {
    std::lock_guard<std::mutex> g(F.m);
    return F.done && F.error != nullptr;
}

inline void natpy_rt_future_rethrow(NatpyFutureState& F) {
    std::exception_ptr error;
    {
        std::lock_guard<std::mutex> g(F.m);
        error = F.error;
    }
    if (error != nullptr) std::rethrow_exception(error);
}

// Registers `w` to be bumped when `F` completes; returns false (nothing registered) if it already has.
inline bool natpy_rt_future_add_waiter(NatpyFutureState& F, const std::shared_ptr<NatpyFutureWaiter>& w) {
    std::lock_guard<std::mutex> g(F.m);
    if (F.done) return false;
    F.waiters.push_back(w);
    return true;
}

inline void natpy_rt_future_remove_waiter(NatpyFutureState& F, const std::shared_ptr<NatpyFutureWaiter>& w) {
    std::lock_guard<std::mutex> g(F.m);
    F.waiters.erase(std::remove(F.waiters.begin(), F.waiters.end(), w), F.waiters.end());
}

// Blocks until the waiter's completion count exceeds `seen` or the deadline passes; returns the count.
inline int64_t natpy_rt_waiter_wait(NatpyFutureWaiter& W, int64_t seen, bool has_deadline, double deadline) {
    std::unique_lock<std::mutex> g(W.m);
    auto more = [&] { return W.completions > seen; };
    if (!has_deadline) {
        W.cv.wait(g, more);
    } else {
        double remaining = deadline - natpy_rt_monotonic();
        if (remaining > 0) W.cv.wait_for(g, natpy_rt_seconds(remaining), more);
    }
    return W.completions;
}

// --- Worker pool -----------------------------------------------------
//
// The queue lives in a NatpyWorkPoolCore that every (detached) worker shares, so it outlives
// whichever of the executor and its workers goes last -- the executor may be dropped by one of its
// own tasks. Workers start one per submission while none is idle, up to `max_workers`, and exit once
// the pool is stopped and the queue is empty. Dropping the executor only stops it (CPython's
// executor does not join on collection either); shutdown(wait=True) and the last
// natpy_rt_process_shutdown wait for the workers to drain the queue.

struct NatpyWorkPoolCore {
    std::mutex m;
    std::condition_variable cv;
    std::condition_variable drained;
    std::deque<std::function<void()>> tasks;
    int64_t max_workers{1};
    int64_t workers{0};
    int64_t idle{0};
    bool stopping{false};
};

namespace detail_threading {
// The pool whose worker the calling thread is, if any.
NATPY_RT_API const NatpyWorkPoolCore*& current_pool() noexcept;

NATPY_RT_API std::mutex& pool_registry_mutex() noexcept;
NATPY_RT_API std::vector<std::weak_ptr<NatpyWorkPoolCore>>& pool_registry() noexcept;

// Stops `core` and waits until its workers (but the calling one, if it is one) have exited.
inline void pool_stop(NatpyWorkPoolCore& core, bool wait) {
    std::unique_lock<std::mutex> g(core.m);
    core.stopping = true;
    core.cv.notify_all();
    if (!wait) return;
    const int64_t self = current_pool() == &core ? 1 : 0;
    core.drained.wait(g, [&] { return core.workers <= self; });
}

// Stops every live pool and waits for its workers; the last natpy_rt_process_shutdown calls it.
inline void pool_drain_all() noexcept {
    std::vector<std::shared_ptr<NatpyWorkPoolCore>> live;
    {
        std::lock_guard<std::mutex> g(pool_registry_mutex());
        for (const auto& w : pool_registry()) {
            if (auto core = w.lock()) live.push_back(std::move(core));
        }
    }
    for (const auto& core : live) pool_stop(*core, true);
}

inline void pool_register(const std::shared_ptr<NatpyWorkPoolCore>& core) {
    std::lock_guard<std::mutex> g(pool_registry_mutex());
    auto& v = pool_registry();
    v.erase(std::remove_if(v.begin(), v.end(), [](const auto& w) { return w.expired(); }), v.end());
    v.push_back(core);
}

inline void pool_worker(std::shared_ptr<NatpyWorkPoolCore> core) {
    current_pool() = core.get();
    for (;;) {
        std::function<void()> task;
        {
            std::unique_lock<std::mutex> g(core->m);
            ++core->idle;
            const auto wanted = [&] { return core->stopping || !core->tasks.empty(); };
            natpy_rt_release_while_waiting(g, wanted);
            core->cv.wait(g, wanted);
            --core->idle;
            if (core->tasks.empty()) {
                g.unlock();
                natpy_rt_release_rest();
                g.lock();
                --core->workers;
                core->drained.notify_all();
                return;
            }
            task = std::move(core->tasks.front());
            core->tasks.pop_front();
        }
        task();
    }
}
}  // namespace detail_threading

struct NatpyWorkPool {
    std::shared_ptr<NatpyWorkPoolCore> core = std::make_shared<NatpyWorkPoolCore>();

    NatpyWorkPool() { detail_threading::pool_register(core); }
    NatpyWorkPool(const NatpyWorkPool&) = delete;
    NatpyWorkPool& operator=(const NatpyWorkPool&) = delete;
    ~NatpyWorkPool() { detail_threading::pool_stop(*core, false); }

    void set_max_workers(int64_t n) {
        std::lock_guard<std::mutex> g(core->m);
        core->max_workers = n;
    }

    // Returns false (the task is dropped) once the pool is stopped, or once the process stopped waiting for workers.
    bool submit(std::function<void()> task) {
        {
            std::lock_guard<std::mutex> g(core->m);
            if (core->stopping || natpy_rt_process_executors_closed()) return false;
            core->tasks.push_back(std::move(task));
            if (core->idle < static_cast<int64_t>(core->tasks.size()) && core->workers < core->max_workers) {
                ++core->workers;
                std::thread(detail_threading::pool_worker, core).detach();
            }
        }
        core->cv.notify_one();
        return true;
    }

    void shutdown(bool wait) { detail_threading::pool_stop(*core, wait); }
};

// --- Thread handle ---------------------------------------------------

// Whether a started thread has finished: set by the thread itself once `run()` returned and it released every
// reference it held, so it never touches a NatPy object again. Shared by the thread, its handle and the registry of
// non-daemon threads, so process shutdown can wait for a thread whose handle is already gone.
struct NatpyThreadExit {
    std::mutex m;
    std::condition_variable cv;
    bool finished{false};

    void finish() {
        {
            std::lock_guard<std::mutex> g(m);
            finished = true;
        }
        cv.notify_all();
    }

    void wait() {
        std::unique_lock<std::mutex> g(m);
        natpy_rt_release_while_waiting(g, [&] { return finished; });
        cv.wait(g, [&] { return finished; });
    }

    bool is_finished() {
        std::lock_guard<std::mutex> g(m);
        return finished;
    }
};

namespace detail_threading {
// The started non-daemon threads not yet joined. Immortal, so a handle can always lock and update them, even
// during static destruction.
NATPY_RT_API std::mutex& registry_mutex() noexcept;
NATPY_RT_API std::vector<std::shared_ptr<NatpyThreadExit>>& registry() noexcept;
}  // namespace detail_threading

// One of these is a raw class-body field of the NatPy `Thread` class
// (declared from threading.py via `__emit_cpp__`). It is non-copyable /
// non-movable (owns a std::thread and atomics) -- fine, because NatPy
// reference classes are heap-allocated through `natpy_make_ref` and never copied.
struct NatpyThread {
    std::thread th;
    std::shared_ptr<NatpyThreadExit> exit = std::make_shared<NatpyThreadExit>();
    std::atomic<bool> started{false};
    std::atomic<bool> done{false};
    std::atomic<bool> daemon{false};
    std::atomic<uint64_t> ident{0};
    std::atomic<int64_t> native{0};
    // `done_cv` is signalled once `run()` returns, for a timed join. `done_m` also guards `th`, which `start()` sets
    // and any number of joiners may reap.
    std::mutex done_m;
    std::condition_variable done_cv;

    NatpyThread() = default;
    NatpyThread(const NatpyThread&) = delete;
    NatpyThread& operator=(const NatpyThread&) = delete;

    ~NatpyThread() {
#if defined(NATPY_RT_NO_GC)
        // Among what an earlier release left, maybe inside an allocation: no place to wait in.
        const bool may_wait = !release::of_earlier();
#else
        constexpr bool may_wait = true;
#endif
        // Never let std::thread's destructor std::terminate on a still-joinable handle: a non-daemon thread is
        // waited for, a daemon one is cut loose. A thread that released the last reference to its own `Thread`
        // runs this destructor itself and cannot join itself; it detaches, and shutdown still waits for it
        // through `exit` until natpy_rt_thread_finish.
        if (th.joinable()) {
            if (!may_wait || daemon.load(std::memory_order_acquire) || th.get_id() == std::this_thread::get_id()) {
                th.detach();
            } else {
                th.join();
            }
        }
    }
};

inline void natpy_rt_thread_mark_done(NatpyThread& t) {
    {
        std::lock_guard<std::mutex> g(t.done_m);
        t.done.store(true, std::memory_order_release);
    }
    t.done_cv.notify_all();
}

// Waits at most `timeout` seconds for `run()` to return; returns whether it did.
inline bool natpy_rt_thread_wait_done(NatpyThread& t, double timeout) {
    std::unique_lock<std::mutex> g(t.done_m);
    return t.done_cv.wait_for(g, natpy_rt_seconds(timeout), [&] { return t.done.load(std::memory_order_acquire); });
}

// Register a started non-daemon thread so process exit waits for it
// (CPython semantics: the interpreter joins every non-daemon thread before
// exiting).
inline void natpy_rt_thread_register_nondaemon(NatpyThread* t) noexcept {
    std::lock_guard<std::mutex> g(detail_threading::registry_mutex());
    detail_threading::registry().push_back(t->exit);
}

// Called by a thread as the last thing it does with NatPy: it never touches a NatPy object again, so nothing
// needs to wait for it any more.
inline void natpy_rt_thread_finish(const std::shared_ptr<NatpyThreadExit>& exit) {
    natpy_rt_release_rest();
    exit->finish();
    std::lock_guard<std::mutex> g(detail_threading::registry_mutex());
    auto& v = detail_threading::registry();
    v.erase(std::remove(v.begin(), v.end(), exit), v.end());
}

// Whether the calling thread is the one `t` runs. An OS thread id is reused once its thread is gone, hence `exit`;
// `done` is too early: the thread may still release the last reference to its `Thread`, whose `__del__` may join.
inline bool natpy_rt_thread_is_current(const NatpyThread& t) {
    return t.ident.load() == natpy_rt_thread_ident() && !t.exit->is_finished();
}

// Forgets a joined thread.
inline void natpy_rt_thread_unregister(NatpyThread* t) noexcept {
    std::lock_guard<std::mutex> g(detail_threading::registry_mutex());
    auto& v = detail_threading::registry();
    v.erase(std::remove(v.begin(), v.end(), t->exit), v.end());
}

// Waits for a started thread, daemon or not, and forgets it. `exit` is what a daemon thread, detached by `start()`,
// can still be waited through.
inline void natpy_rt_thread_join(NatpyThread& t) {
    t.exit->wait();
    {
        std::lock_guard<std::mutex> g(t.done_m);
        if (t.th.joinable()) t.th.join();
    }
    natpy_rt_thread_unregister(&t);
}

namespace detail_threading {
// Waits for every registered non-daemon thread to finish, including ones started while it waits; the last
// natpy_rt_process_shutdown calls it.
inline void natpy_rt_thread_join_all_nondaemon() noexcept {
    for (;;) {
        std::shared_ptr<NatpyThreadExit> exit;
        {
            std::lock_guard<std::mutex> g(registry_mutex());
            auto& v = registry();
            if (v.empty()) return;
            exit = v.back();
        }
        exit->wait();
        {
            std::lock_guard<std::mutex> g(registry_mutex());
            auto& v = registry();
            v.erase(std::remove(v.begin(), v.end(), exit), v.end());
        }
    }
}
}  // namespace detail_threading

}  // namespace rt
}  // namespace NatPy
