// Unit tests of natpy_rt/async.h: where a coroutine starts and suspends, what the driver resumes, who holds a receiver,
// what an exception does on the way, frames of every size and on other threads, and async generators. Built once per
// memory backend, with tests/unit/rt_state_tu.cpp as the state's owner.
#include <array>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include "natpy_rt/async.h"
#include "natpy_rt/natpy.h"
#include "test_check.h"

namespace async_test {

using namespace NatPy::rt;

struct Trail {
    std::vector<std::string> entries;
    void operator()(std::string s) { entries.push_back(std::move(s)); }
    std::string taken() {
        std::string out;
        for (const std::string& s : std::exchange(entries, {})) out += (out.empty() ? "" : " ") + s;
        return out;
    }
};
Trail trail;

// A task without the loop: `step()` is one of its turns.
template <typename C>
struct Runner {
    C coroutine;
    AsyncRun run{};
    void* waits_for = nullptr;
    explicit Runner(C c) : coroutine(std::move(c)) { run.at = &coroutine.promise(); }
    bool step(NullableRef<Exception> thrown = {}) {
        AsyncStep s;
        const bool finished = run.step(s, thrown ? &thrown : nullptr);
        waits_for = s.waits_for;
        return finished;
    }
    int turns() {
        int n = 1;
        while (!step()) ++n;
        return n;
    }
};

int dropped = 0;
struct Local {
    ~Local() { ++dropped; }
};

CoroutineImpl<int64_t> plain(CoroStart, int64_t n) { co_return n; }

CoroutineImpl<int64_t> waits(CoroStart, int64_t turns, void* what = nullptr) {
    const Local local;
    for (int64_t i = 0; i < turns; ++i) co_await AsyncWait{what};
    co_return turns;
}

CoroutineImpl<int64_t> nested(CoroStart, int64_t depth, int64_t turns) {
    const Local local;
    if (depth == 0) co_return co_await waits(CoroStart::Now, turns);
    co_return 1 + co_await nested(CoroStart::Now, depth - 1, turns);
}

CoroutineImpl<bool> traced(CoroStart) {
    trail("ran");
    co_return true;
}

void starts() {
    const CoroutineImpl<bool> empty;
    NATPY_CHECK(!empty);
    {
        const CoroutineImpl<bool> later = traced(CoroStart::Later);
        NATPY_CHECK_EQ(trail.taken(), "");  // dropped without running
    }
    Runner<CoroutineImpl<bool>> task(traced(CoroStart::Later));
    NATPY_CHECK(task.step() && trail.taken() == "ran");
    Runner<CoroutineImpl<int64_t>> at_once(nested(CoroStart::Later, 10, 0));
    NATPY_CHECK(at_once.step());
    NATPY_CHECK_EQ(at_once.coroutine.result(), 10);
    dropped = 0;
    Runner<CoroutineImpl<int64_t>> slow(nested(CoroStart::Later, 50, 3));
    NATPY_CHECK_EQ(slow.turns(), 4);
    NATPY_CHECK_EQ(slow.coroutine.result(), 53);
    NATPY_CHECK_EQ(dropped, 52);
    // Far deeper than a chain of calls could return through.
    Runner<CoroutineImpl<int64_t>> awaits_later([](CoroStart) -> CoroutineImpl<int64_t> {
        CoroutineImpl<int64_t> made = waits(CoroStart::Later, 1);
        CoroutineImpl<int64_t> moved;
        moved = std::move(made);
        co_return co_await moved + co_await plain(CoroStart::Now, 5);
    }(CoroStart::Later));
    NATPY_CHECK_EQ(awaits_later.turns(), 2);
    NATPY_CHECK_EQ(awaits_later.coroutine.result(), 6);
}

void waiting() {
    int future = 0;
    Runner<CoroutineImpl<int64_t>> task(waits(CoroStart::Later, 2, &future));
    NATPY_CHECK(!task.step() && task.waits_for == &future);
    NATPY_CHECK(natpy_async_step() == nullptr);
    dropped = 0;
    task.coroutine = CoroutineImpl<int64_t>();  // abandoned: its locals end
    NATPY_CHECK_EQ(dropped, 1);
}

CoroutineImpl<int64_t> catches(CoroStart, int64_t turns) {
    std::exception_ptr failed;
    NullableRef<Exception> caught;
    try {
        co_await waits(CoroStart::Now, turns);
        trail("end");
    } catch (const NatpyThrown& thrown) {
        caught = thrown.exc;
    }
    if (!caught) co_return 0;
    const AsyncHandlingScope handling(caught);
    trail("caught");
    co_await AsyncWait{};
    NATPY_CHECK(natpy_handling_top() != nullptr);
    co_return 1;
}

CoroutineImpl<int64_t> raises(CoroStart, int64_t turns) {
    co_await waits(CoroStart::Now, turns);
    natpy_raise(natpy_make_ref<Exception>("raised"));
    co_return 0;
}

CoroutineImpl<int64_t> forwards(CoroStart, int64_t turns) { co_return co_await raises(CoroStart::Now, turns); }

void exceptions() {
    for (const int64_t turns : {0, 2}) {
        Runner<CoroutineImpl<int64_t>> task(forwards(CoroStart::Later, turns));
        NATPY_CHECK_EQ(task.turns(), turns + 1);
        bool thrown = false;
        try {
            (void)task.coroutine.result();
        } catch (const NatpyThrown&) {
            thrown = true;
        }
        NATPY_CHECK(thrown);
    }
    // Two that handle an exception each, in turns: each finds its own on top.
    Runner<CoroutineImpl<int64_t>> a(catches(CoroStart::Later, 5));
    Runner<CoroutineImpl<int64_t>> b(catches(CoroStart::Later, 5));
    NATPY_CHECK(!a.step() && !b.step());
    NATPY_CHECK(!a.step(natpy_make_ref<Exception>("a")) && !b.step(natpy_make_ref<Exception>("b")));
    NATPY_CHECK(natpy_handling_top() == nullptr);
    NATPY_CHECK(a.step() && b.step());
    NATPY_CHECK_EQ(a.coroutine.result() + b.coroutine.result(), 2);
    NATPY_CHECK_EQ(trail.taken(), "caught caught");
    // One that is dropped while it handles one, on another thread.
    Runner<CoroutineImpl<int64_t>> c(catches(CoroStart::Later, 5));
    NATPY_CHECK(!c.step() && !c.step(natpy_make_ref<Exception>("c")));
    std::thread([&] { c.coroutine = CoroutineImpl<int64_t>(); }).join();
    NATPY_CHECK(natpy_handling_top() == nullptr);
    (void)trail.taken();
}

// Frames of every size class, larger than all of them, and more of one than a thread keeps.
template <size_t N>
CoroutineImpl<int64_t> holds(CoroStart, int64_t n) {
    std::array<int64_t, N> values{};
    for (size_t i = 0; i < N; ++i) values[i] = n + static_cast<int64_t>(i);
    co_await AsyncWait{};
    int64_t sum = 0;
    for (const int64_t v : values) sum += v;
    co_return sum;
}

template <size_t N>
void frame_of() {
    for (int again = 0; again < 2; ++again) {
        Runner<CoroutineImpl<int64_t>> task(holds<N>(CoroStart::Later, 1));
        NATPY_CHECK_EQ(task.turns(), 2);
        NATPY_CHECK_EQ(task.coroutine.result(), static_cast<int64_t>(N * (N + 1) / 2));
    }
}

void frames() {
    frame_of<1>();
    frame_of<30>();
    frame_of<100>();
    frame_of<400>();
    frame_of<1000>();
    frame_of<3000>();
    frame_of<8000>();
    std::vector<CoroutineImpl<int64_t>> many;
    for (int64_t i = 0; i < 3000; ++i) many.push_back(holds<100>(CoroStart::Later, i));
    std::thread([&] { many.resize(1500); }).join();  // freed on a thread that made none
    many.clear();
    std::thread([&] { frame_of<100>(); }).join();
    // Freed after its thread gave up the list of free ones, which the first frame it freed made.
    std::thread([] {
        static thread_local CoroutineImpl<int64_t> outlives;
        outlives = holds<400>(CoroStart::Later, 1);
        frame_of<400>();
    }).join();
}

class Owner : public virtual object {
public:
    NATPY_RT_TYPE_INFO(Owner)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("async_test.Owner");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "Owner";
    int64_t value = 7;
    CoroutineImpl<int64_t> get(CoroStart) {
        co_await AsyncWait{};
        co_return value;
    }
};

void receivers() {
    // Nobody but the coroutine holds the object.
    Runner<CoroutineImpl<int64_t>> task(natpy_make_ref<Owner>()->get(CoroStart::Later));
    NATPY_CHECK_EQ(task.turns(), 2);
    NATPY_CHECK_EQ(task.coroutine.result(), 7);
    const Ref<Owner> owner = natpy_make_ref<Owner>();
    Runner<CoroutineImpl<int64_t>> borrowed([](CoroStart, Ref<Owner> o) -> CoroutineImpl<int64_t> {
        co_return co_await o->get(CoroStart::NowBorrowed);
    }(CoroStart::Later, owner));
    NATPY_CHECK_EQ(borrowed.turns(), 2);
    NATPY_CHECK_EQ(borrowed.coroutine.result(), 7);
    const int64_t captured = 30;
    Runner<CoroutineImpl<int64_t>> closure(natpy_run_closure(
        CoroStart::Later,
        [captured](CoroStart, int64_t n) -> CoroutineImpl<int64_t> {
            co_await AsyncWait{};
            co_return captured + n;
        },
        int64_t{12}));
    NATPY_CHECK_EQ(closure.turns(), 2);
    NATPY_CHECK_EQ(closure.coroutine.result(), 42);
}

enum class Ends { Foreign, RaisesInFinally, StopsInFinally };
// It has a `finally`, and ends by an exception of its own.
AsyncGeneratorImpl<int64_t> ending(CoroStart, Ends how) {
    try {
        co_yield ProtectedYield<int64_t>{1};
    } catch (const GeneratorExitSignal&) {
        if (how == Ends::RaisesInFinally) natpy_raise(natpy_make_ref<Exception>("finally"));
        throw;
    }
    throw std::runtime_error("foreign");
}

CoroutineImpl<int64_t> stepped(CoroStart, AsyncGeneratorImpl<int64_t>& g, bool close) {
    const bool first = co_await g.next();
    NATPY_CHECK(first && g.close_needed());
    co_return (close ? co_await g.close() : co_await g.next()) ? 1 : 0;
}

void generators_that_fail() {
    for (const Ends how : {Ends::Foreign, Ends::RaisesInFinally, Ends::StopsInFinally}) {
        AsyncGeneratorImpl<int64_t> g = ending(CoroStart::Later, how);
        Runner<CoroutineImpl<int64_t>> task(stepped(CoroStart::Later, g, how != Ends::Foreign));
        NATPY_CHECK(task.step());
        std::string thrown;
        try {
            NATPY_CHECK_EQ(task.coroutine.result(), 0);
        } catch (const NatpyThrown&) {
            thrown = "raised";
        } catch (const std::runtime_error&) {
            thrown = "foreign";
        }
        NATPY_CHECK_EQ(thrown, how == Ends::Foreign ? "foreign" : how == Ends::RaisesInFinally ? "raised" : "");
    }
}

AsyncGeneratorImpl<int64_t> counted(CoroStart, int64_t n, bool raise) {
    const Local local;
    for (int64_t i = 0; i < n; ++i) {
        co_await AsyncWait{};
        co_yield i;
    }
    if (raise) natpy_raise(natpy_make_ref<Exception>("generator"));
}

CoroutineImpl<int64_t> summed(CoroStart, AsyncGeneratorImpl<int64_t>& g) {
    int64_t sum = 0;
    while (co_await g.next()) {
        NATPY_CHECK(!g.running());
        sum += g.current();
    }
    NATPY_CHECK(!co_await g.next());  // ended for good
    co_return sum;
}

void generators() {
    dropped = 0;
    {
        AsyncGeneratorImpl<int64_t> g = counted(CoroStart::Later, 4, false);
        Runner<CoroutineImpl<int64_t>> task(summed(CoroStart::Later, g));
        NATPY_CHECK_EQ(task.turns(), 5);
        NATPY_CHECK_EQ(task.coroutine.result(), 6);
        NATPY_CHECK(!g.close_needed());
    }
    AsyncGeneratorImpl<int64_t> failing = counted(CoroStart::Later, 0, true);
    Runner<CoroutineImpl<int64_t>> task(summed(CoroStart::Later, failing));
    NATPY_CHECK(task.step());
    bool thrown = false;
    try {
        (void)task.coroutine.result();
    } catch (const NatpyThrown&) {
        thrown = true;
    }
    NATPY_CHECK(thrown);
    AsyncGeneratorImpl<int64_t> closed = counted(CoroStart::Later, 3, false);
    Runner<CoroutineImpl<int64_t>> closes([](CoroStart, AsyncGeneratorImpl<int64_t>& g) -> CoroutineImpl<int64_t> {
        const bool first = co_await g.next();
        const bool yielded = co_await g.close();
        co_return (first ? 1 : 0) + (yielded ? 2 : 0) + (co_await g.next() ? 4 : 0);
    }(CoroStart::Later, closed));
    NATPY_CHECK_EQ(closes.turns(), 2);
    NATPY_CHECK_EQ(closes.coroutine.result(), 1);
    AsyncGeneratorImpl<int64_t> empty;
    empty = std::move(closed);
}

void page() {
    NATPY_CHECK(!kNatpyOnBrowserPage);
    natpy_call_on_page(0.0, []() { trail("never"); });
    NATPY_CHECK_EQ(trail.taken(), "");
}

}  // namespace async_test

int main() {
    async_test::starts();
    async_test::waiting();
    async_test::exceptions();
    async_test::frames();
    async_test::receivers();
    async_test::generators();
    async_test::generators_that_fail();
    async_test::page();
    return natpy::test::finish("async_test");
}
