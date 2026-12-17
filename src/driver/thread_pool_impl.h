// thread_pool_impl.h -- template implementation for thread_pool.h's
// parallel_for. Split out so thread_pool.h reads as a clean declaration; not
// meant to be included directly.
#pragma once

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <exception>
#include <functional>
#include <thread>
#include <vector>

#if defined(__APPLE__) || defined(__linux__)
#define NATPY_PARALLEL_FOR_HAS_PTHREAD_STACKSIZE 1
#include <pthread.h>
#elif defined(_WIN32)
#define NATPY_PARALLEL_FOR_HAS_WIN32_STACKSIZE 1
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
#endif

namespace natpy::driver {

#if defined(NATPY_PARALLEL_FOR_HAS_PTHREAD_STACKSIZE) || defined(NATPY_PARALLEL_FOR_HAS_WIN32_STACKSIZE)
namespace detail {

// macOS gives secondary (non-main) threads a 512 KiB default pthread stack,
// and an MSVC/mingw std::thread defaults to the linker's 1 MiB /STACK
// reserve regardless of platform -- both far smaller than the main thread's
// 8 MiB. The compiler's own recursive AST/interface/codegen traversals
// (e.g. a real-world class hierarchy's cross-module base-chain walk) roughly
// need more than that, so a plain std::thread worker can stack-overflow
// (SIGBUS on POSIX, STATUS_STACK_BUFFER_OVERRUN/access violation on
// Windows) on real input even though the identical work on the main thread
// never would -- reproduced for real compiling the bundled stdlib on
// windows-msvc. Explicitly request an 8 MiB stack,
// matching the main thread, for every parallel_for worker on every
// platform.
inline constexpr std::size_t kWorkerStackSize = 8 * 1024 * 1024;

#endif

#ifdef NATPY_PARALLEL_FOR_HAS_PTHREAD_STACKSIZE

inline void* run_worker_thunk(void* arg) {
    auto* fn = static_cast<std::function<void()>*>(arg);
    (*fn)();
    delete fn;
    return nullptr;
}

// A joinable thread whose stack size is set explicitly via pthread
// attributes -- std::thread has no portable way to request a non-default
// stack size, so this is a minimal pthread-backed stand-in used only here.
class WorkerThread {
public:
    explicit WorkerThread(std::function<void()> body) {
        auto* heap_fn = new std::function<void()>(body);
        pthread_attr_t attr;
        pthread_attr_init(&attr);
        pthread_attr_setstacksize(&attr, kWorkerStackSize);
        int rc = pthread_create(&handle_, &attr, &run_worker_thunk, heap_fn);
        pthread_attr_destroy(&attr);
        joinable_ = (rc == 0);
        if (rc != 0) {
            // Thread creation itself failed (resource exhaustion) -- run
            // inline so parallel_for still completes correctly, just not
            // concurrently for this one worker slot.
            delete heap_fn;
            body();
        }
    }

    WorkerThread(const WorkerThread&) = delete;
    WorkerThread& operator=(const WorkerThread&) = delete;

    WorkerThread(WorkerThread&& other) noexcept
        : handle_(other.handle_), joinable_(other.joinable_) {
        other.joinable_ = false;
    }
    WorkerThread& operator=(WorkerThread&&) = delete;

    void join() {
        if (joinable_) {
            pthread_join(handle_, nullptr);
            joinable_ = false;
        }
    }

    ~WorkerThread() { join(); }

private:
    pthread_t handle_{};
    bool joinable_ = false;
};

}  // namespace detail
#elif defined(NATPY_PARALLEL_FOR_HAS_WIN32_STACKSIZE)

inline unsigned __stdcall run_worker_thunk(void* arg) {
    auto* fn = static_cast<std::function<void()>*>(arg);
    (*fn)();
    delete fn;
    return 0;
}

// Windows counterpart to the pthread WorkerThread above: std::thread has no
// portable way to request a non-default stack size, and on Windows a plain
// std::thread's worker inherits the executable's default /STACK reserve
// (typically 1 MiB) regardless of the main thread's own stack -- so this
// uses _beginthreadex directly (the CRT-safe equivalent of CreateThread)
// with an explicit stack size instead.
class WorkerThread {
public:
    explicit WorkerThread(std::function<void()> body) {
        auto* heap_fn = new std::function<void()>(body);
        handle_ = reinterpret_cast<HANDLE>(
            _beginthreadex(nullptr, static_cast<unsigned>(kWorkerStackSize), &run_worker_thunk, heap_fn, 0, nullptr));
        if (handle_ == nullptr) {
            // Thread creation itself failed (resource exhaustion) -- run
            // inline so parallel_for still completes correctly, just not
            // concurrently for this one worker slot.
            delete heap_fn;
            body();
        }
    }

    WorkerThread(const WorkerThread&) = delete;
    WorkerThread& operator=(const WorkerThread&) = delete;

    WorkerThread(WorkerThread&& other) noexcept : handle_(other.handle_) { other.handle_ = nullptr; }
    WorkerThread& operator=(WorkerThread&&) = delete;

    void join() {
        if (handle_ != nullptr) {
            WaitForSingleObject(handle_, INFINITE);
            CloseHandle(handle_);
            handle_ = nullptr;
        }
    }

    ~WorkerThread() { join(); }

private:
    HANDLE handle_ = nullptr;
};

}  // namespace detail
#endif

template <typename T, typename Fn>
void parallel_for(const std::vector<T>& items, std::size_t jobs, Fn&& fn) {
    if (items.empty()) {
        return;
    }

    // One slot per item regardless of serial/parallel execution, so both
    // paths have identical "run every item, then rethrow the first error in
    // item order" semantics -- a `-j1` run and a `-j8` run of the same input
    // observe the same outcome, just not the same wall-clock schedule.
    std::vector<std::exception_ptr> errors(items.size());

    if (jobs <= 1 || items.size() == 1) {
        for (std::size_t i = 0; i < items.size(); ++i) {
            try {
                fn(items[i]);
            } catch (...) {
                errors[i] = std::current_exception();
            }
        }
    } else {
        const std::size_t worker_count = std::min(jobs, items.size());
        std::atomic<std::size_t> next_index{0};
        auto worker_body = [&items, &next_index, &errors, &fn]() {
            for (;;) {
                std::size_t i = next_index.fetch_add(1, std::memory_order_relaxed);
                if (i >= items.size()) {
                    break;
                }
                try {
                    fn(items[i]);
                } catch (...) {
                    errors[i] = std::current_exception();
                }
            }
        };
#if defined(NATPY_PARALLEL_FOR_HAS_PTHREAD_STACKSIZE) || defined(NATPY_PARALLEL_FOR_HAS_WIN32_STACKSIZE)
        std::vector<detail::WorkerThread> workers;
#else
        std::vector<std::thread> workers;
#endif
        workers.reserve(worker_count);
        for (std::size_t w = 0; w < worker_count; ++w) {
            workers.emplace_back(worker_body);
        }
        for (auto& t : workers) {
            t.join();
        }
    }

    for (auto& e : errors) {
        if (e) {
            std::rethrow_exception(e);
        }
    }
}

}  // namespace natpy::driver
