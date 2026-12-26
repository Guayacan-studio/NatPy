// thread_pool_impl.h -- template implementation for thread_pool.h's
// parallel_for. Split out so thread_pool.h reads as a clean declaration; not
// meant to be included directly.
#pragma once

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <exception>
#include <functional>
#include <vector>

#if defined(_WIN32)
// NOMINMAX: windows.h's own min/max macros would otherwise shadow every
// std::min/std::max call in this header (and, transitively, anything else
// that includes thread_pool.h after it) with a syntax error, not a silent
// misbehavior -- MSVC rejects `std::min(...)` outright once `min` is a
// macro. WIN32_LEAN_AND_MEAN keeps the rest of the windows.h surface this
// file doesn't need (GDI, shell, ...) out of the translation unit.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <process.h>
#include <windows.h>
#else
#include <pthread.h>
#endif

namespace natpy::driver {

namespace detail {

// A worker thread with an explicit 8 MiB stack, the main thread's. std::thread cannot ask for one, and the default is
// 512 KiB on macOS and the linker's 1 MiB on Windows: too little for the compiler's recursive AST, interface and
// codegen traversals on real input.
inline constexpr std::size_t kWorkerStackSize = 8 * 1024 * 1024;

#if defined(_WIN32)
using Worker = HANDLE;

inline unsigned __stdcall run_worker(void* body) {
    (*static_cast<const std::function<void()>*>(body))();
    return 0;
}

// False when the system refuses another thread. `body` must outlive the worker.
inline bool start_worker(Worker& worker, std::function<void()>& body) {
    // _beginthreadex, not CreateThread: the worker uses the C runtime.
    worker = reinterpret_cast<HANDLE>(
        _beginthreadex(nullptr, static_cast<unsigned>(kWorkerStackSize), &run_worker, &body, 0, nullptr));
    return worker != nullptr;
}

inline void join_worker(Worker worker) {
    WaitForSingleObject(worker, INFINITE);
    CloseHandle(worker);
}
#else
using Worker = pthread_t;

inline void* run_worker(void* body) {
    (*static_cast<const std::function<void()>*>(body))();
    return nullptr;
}

// False when the system refuses another thread. `body` must outlive the worker.
inline bool start_worker(Worker& worker, std::function<void()>& body) {
    pthread_attr_t attributes;
    pthread_attr_init(&attributes);
    pthread_attr_setstacksize(&attributes, kWorkerStackSize);
    const int refused = pthread_create(&worker, &attributes, &run_worker, &body);
    pthread_attr_destroy(&attributes);
    return refused == 0;
}

inline void join_worker(Worker worker) { pthread_join(worker, nullptr); }
#endif

// Runs `run(i)` for each i below `count` on up to `jobs` threads.
inline void run_items(std::size_t count, std::size_t jobs, const std::function<void(std::size_t)>& run) {
    // One slot per item, so that every item runs and the first error in item order is the one rethrown, whatever
    // `jobs` is: a `-j1` run and a `-j8` run of the same input observe the same outcome.
    std::vector<std::exception_ptr> errors(count);
    std::atomic<std::size_t> next_index{0};
    std::function<void()> work = [&]() {
        for (std::size_t i = next_index.fetch_add(1); i < count; i = next_index.fetch_add(1)) {
            try {
                run(i);
            } catch (...) {
                errors[i] = std::current_exception();
            }
        }
    };

    std::vector<Worker> workers;
    for (std::size_t wanted = std::min(jobs, count); wanted > 1 && workers.size() < wanted;) {
        Worker worker{};
        if (!start_worker(worker, work)) break;  // the ones already started do its share
        workers.push_back(worker);
    }
    // No worker -- one job, one item, or a system that refuses even the first thread: the calling thread does it all.
    if (workers.empty()) work();
    for (Worker worker : workers) join_worker(worker);

    for (const std::exception_ptr& error : errors) {
        if (error) std::rethrow_exception(error);
    }
}

}  // namespace detail

template <typename T, typename Fn>
void parallel_for(const std::vector<T>& items, std::size_t jobs, Fn&& fn) {
    detail::run_items(items.size(), jobs, [&](std::size_t i) { fn(items[i]); });
}

}  // namespace natpy::driver
