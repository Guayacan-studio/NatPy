// The release of objects on the --no-gc backend (detail/release.h, docs/01-type-system/memory-model.md §4b). Included
// once, inside namespace NatPy::rt, by the `builtins` owner (state_impl.h).
#pragma once

namespace release {
namespace {
// How deep destructors nest before the objects they drop wait for them to return.
constexpr unsigned kDeepest = 64;
// How many `__del__` calls inside each other destroy at once what they drop.
constexpr unsigned kDeepestFinalizer = 16;
// What a release destroys of an earlier one's rest, besides its own.
constexpr unsigned kOfEarlier = 64;
// Code owed beyond this puts an end to putting off: a program must not pile it up.
constexpr unsigned kMostOwed = 64;

// An object with no owner left, or a Part, that waits.
struct Dead {
    static constexpr uintptr_t kPart = 1;
    uintptr_t what;
    Dead* next;
};

struct Thread {
    unsigned running;     // how many releases are running, each inside the one before
    unsigned budget;      // how much more the outermost one may destroy
    unsigned finalizing;  // how many `__del__` calls are running, each inside the one before
    bool of_earlier;      // what it is destroying was left by an earlier one
    bool counted;         // whether `counter` is set
    unsigned char counter;
    Dead* dead;  // waits for the outermost release to come back to it
    Dead* rest;  // waits for a later one
};
// natpy-state: included by the `builtins` owner alone.
constinit thread_local Thread thread{};

// The objects and generators that owe code, each half counted by whichever thread it happens on.
struct alignas(64) Count {
    std::atomic<size_t> owed{0};
    std::atomic<size_t> paid{0};
};
constinit Count counts[16];
constinit std::atomic<unsigned> threads_counted{0};
constinit std::atomic<bool> never_later{false};
// What one thread left and another is to destroy, and the code that `of_earlier` releases found.
constinit block_pool::Stacks::Head left_over{0};
constinit block_pool::Stacks::Head owed_code{0};
constinit std::atomic<unsigned> owed_codes{0};

Count& count() noexcept {
    Thread& t = thread;
    if (!t.counted) {
        t.counted = true;
        t.counter = static_cast<unsigned char>(threads_counted.fetch_add(1, std::memory_order_relaxed) % std::size(counts));
    }
    return counts[t.counter];
}

// Whether anything the caller can have just dropped may run Python code when it dies. `paid` is read first: whoever
// sees code paid also sees it owed, and what the caller dropped was owed before it could hold it, so the difference is
// never too small.
bool may_run_code() noexcept {
    if (never_later.load(std::memory_order_acquire)) return true;
    size_t paid = 0;
    for (const Count& c : counts) paid += c.paid.load(std::memory_order_acquire);
    size_t owed = 0;
    for (const Count& c : counts) owed += c.owed.load(std::memory_order_acquire);
    return owed != paid;
}

// The budget is used up: whether what is left waits for a later release. If not, this one goes on to the end.
bool spent(Thread& t) noexcept {
    if (t.of_earlier) return true;
    if (!small_alloc::ends_here() && !may_run_code()) return true;
    t.budget = ~0u;
    return false;
}

void defer(Thread& t, uintptr_t what) noexcept {
    t.dead = ::new (small_alloc::allocate(sizeof(Dead))) Dead{what, t.dead};
}

void destroy(Thread& t, uintptr_t what) noexcept {
    if ((what & Dead::kPart) == 0) {
        --t.budget;
        reinterpret_cast<const object*>(what)->natpy_die_now();
        return;
    }
    Part* const part = reinterpret_cast<Part*>(what - Dead::kPart);
    while (!part->some(part, t.budget)) {
        if (spent(t)) return defer(t, what);
    }
}

// Destroys what waits in `dead`, until the budget is used up.
void work(Thread& t) noexcept {
    while (t.dead != nullptr && (t.budget != 0 || !spent(t))) {
        Dead* const d = t.dead;
        t.dead = d->next;
        const uintptr_t what = d->what;
        small_alloc::deallocate(d, sizeof(Dead));
        destroy(t, what);
    }
}

void work_on_rest(Thread& t, unsigned budget) noexcept {
    t.dead = std::exchange(t.rest, nullptr);
    t.of_earlier = true;
    t.budget = budget;
    work(t);
    t.of_earlier = false;
    t.rest = std::exchange(t.dead, nullptr);
}

// The end of an outermost release. One that leaves something while the rest of an earlier one still waits gives that
// to the process: a thread that only drops what others build would otherwise never catch up.
void finish(Thread& t) noexcept {
    work(t);
    if (t.dead != nullptr) {
        if (t.rest != nullptr) small_alloc::stacks.push(left_over, t.rest);
        t.rest = std::exchange(t.dead, nullptr);
    } else if (t.rest != nullptr) {
        work_on_rest(t, kOfEarlier);
    }
}

// At an allocation: destroys up to `units` of what waits.
void help(size_t units) noexcept {
    Thread& t = thread;
    if (t.running != 0) return;
    if (t.rest == nullptr) {
        if (left_over.load(std::memory_order_relaxed) == 0 || small_alloc::ends_here()) return;
        t.rest = static_cast<Dead*>(small_alloc::stacks.pop(left_over));
    }
    t.running = 1;
    work_on_rest(t, static_cast<unsigned>(std::min<size_t>(units, ~0u)));
    t.running = 0;
}

// The release of something that is no object: the outermost one, unless another is running.
struct Scope {
    const bool outermost = thread.running == 0;
    Scope() noexcept {
        if (!outermost) return;
        thread.running = 1;
        thread.budget = kAtOnce;
    }
    Scope(const Scope&) = delete;
    Scope& operator=(const Scope&) = delete;
    ~Scope() {
        if (!outermost) return;
        finish(thread);
        thread.running = 0;
    }
};
}  // namespace

bool fits(size_t n, size_t units) noexcept {
    Thread& t = thread;
    const unsigned budget = t.running == 0 ? kAtOnce : t.budget;
    if (n > budget) return false;
    if (t.running != 0) t.budget = budget - static_cast<unsigned>(units);
    return true;
}

void release_here(void (*items)(void*) noexcept, void* what) noexcept {
    Scope scope;
    items(what);
}

void release_part(Part* part) noexcept {
    Scope scope;
    const uintptr_t what = reinterpret_cast<uintptr_t>(part) + Dead::kPart;
    if (thread.running >= kDeepest) return defer(thread, what);
    ++thread.running;
    destroy(thread, what);
    --thread.running;
}

void owes_code() noexcept { count().owed.fetch_add(1, std::memory_order_relaxed); }
void pays_code() noexcept { count().paid.fetch_add(1, std::memory_order_release); }
bool of_earlier() noexcept { return thread.of_earlier; }

void owe(Part* code) noexcept {
    if (owed_codes.fetch_add(1, std::memory_order_relaxed) >= kMostOwed) never_later.store(true, std::memory_order_release);
    small_alloc::stacks.push(owed_code, code);
}

void value_finalizers() noexcept {
    never_later.store(true, std::memory_order_release);
    everything();
}

bool some_of_rest() noexcept {
    Thread& t = thread;
    if (t.running != 0 || t.rest == nullptr) return false;
    help(kAtOnce);
    return t.rest != nullptr;
}

bool some() noexcept {
    if (thread.running != 0) return false;
    help(kAtOnce);
    return thread.rest != nullptr || left_over.load(std::memory_order_relaxed) != 0;
}

void everything() noexcept {
    if (thread.running != 0) return;
    for (;;) {
        while (some_of_rest()) {
        }
        if (void* const left = small_alloc::stacks.pop(left_over)) {
            thread.rest = static_cast<Dead*>(left);
        } else if (void* const code = small_alloc::stacks.pop(owed_code)) {
            owed_codes.fetch_sub(1, std::memory_order_relaxed);
            unsigned budget = kAtOnce;
            static_cast<Part*>(code)->some(static_cast<Part*>(code), budget);
        } else {
            return;
        }
    }
}
}  // namespace release

void object::natpy_die() const noexcept {
    release::Thread& t = release::thread;
    if (t.running == 0) {
        t.running = 1;
        t.budget = release::kAtOnce;
        natpy_die_now();
        if (t.dead != nullptr || t.rest != nullptr) release::finish(t);
        t.running = 0;
        return;
    }
    if (t.running >= release::kDeepest || (t.budget == 0 && release::spent(t))) {
        return release::defer(t, reinterpret_cast<uintptr_t>(this));
    }
    --t.budget;
    ++t.running;
    natpy_die_now();
    --t.running;
}

bool object::natpy_finalize_at_zero() const noexcept {
    release::Thread& t = release::thread;
    if (t.of_earlier) {
        // Something alive held it after the release that left this rest, and gave it up since.
        struct Finalize : release::Part {
            const object* self;
            static bool run(release::Part* part, unsigned&) noexcept {
                const object* const self = static_cast<Finalize*>(part)->self;
                release::free_part(static_cast<Finalize*>(part));
                self->natpy_die();
                return true;
            }
        };
        release::owe(release::make_part<Finalize>(release::Part{&Finalize::run}, this));
        return false;
    }
    ref_count_.store(1, std::memory_order_relaxed);
    natpy_finalizable_ = false;
    release::pays_code();
    // What `__del__` itself drops dies there, however deep in a chain its object is: a lock is released when its
    // holder's call ends.
    const bool apart = t.finalizing < release::kDeepestFinalizer;
    const release::Thread around = t;
    if (apart) {
        t.running = 0;
        t.dead = nullptr;
    }
    ++t.finalizing;
    const_cast<object*>(this)->natpy_finalize();
    --t.finalizing;
    if (apart) {
        t.running = around.running;
        t.budget = around.budget;
        t.dead = around.dead;
    }
    return ref_count_.fetch_sub(1, std::memory_order_acq_rel) == 1;
}
