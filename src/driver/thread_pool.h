// thread_pool.h -- minimal worker pool driving the coarse, stage-batched
// parallelism described in docs/04-compiler-internals/pipeline.md's
// parallelism plan: each pipeline stage fans its independent per-module (or
// per-translation-unit) work out across this pool, joins, then the driver
// moves on to the next stage/wave. Not the fine-grained, cache-probing
// per-task scheduler pipeline.md §6 describes long-term -- see driver.h.
#pragma once

#include <cstddef>
#include <vector>

namespace natpy::driver {

// Runs `fn(item)` for every element of `items`, using up to `jobs` worker
// threads, and blocks until every call has completed.
//
// `jobs <= 1` runs every call inline, sequentially, on the calling thread --
// no threads are spawned at all. This is what `-j1` selects (cli.md: "forces
// serial execution"), and it is also what keeps a single-module build from
// paying any thread-pool overhead.
//
// If one or more calls throw, every call still runs to completion (a
// failing module does not abandon in-flight work on other threads/items);
// the first exception (by `items` order, not completion order) is then
// rethrown to the caller.
template <typename T, typename Fn>
void parallel_for(const std::vector<T>& items, std::size_t jobs, Fn&& fn);

}  // namespace natpy::driver

#include "thread_pool_impl.h"
