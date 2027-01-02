#pragma once

#include <coroutine>
#include <exception>
#include <iterator>
#include <memory>
#include <optional>
#include <type_traits>
#include <utility>

#include <cstdio>

#include "exceptions.h"
#include "object.h"

namespace NatPy {
namespace builtins {
template <typename T>
class _Generator;
}
namespace rt {

// GeneratorImpl<T> -- the compiler-synthesized return type for the raw
// coroutine body of a Python generator function (any `def` containing
// `yield`, docs/03-semantics/control-flow.md §3). A generator function's
// *body* is emitted completely normally (ordinary locals, control flow, ...)
// -- only its return type and its `yield`/bare-`return` statements are
// special-cased by codegen (`co_yield <expr>;` / `co_return;`), which is
// enough to make the emitted function a real C++20 coroutine. This class is
// the promise-type machinery plus an input-iterator-shaped begin()/end()
// pair so `for x in some_generator_call():` drives the coroutine one
// `co_yield` at a time via the same range-based-for mechanism collections.h's
// `List<T>` uses (see that header's begin()/end() for the shape this
// matches, even though the mechanics -- a coroutine_handle instead of a
// std::vector iterator -- are completely different).
//
// Named "Impl" (not just "Generator") because it is a hand-written RT type,
// distinct from `natpy_stdlib/builtins.py`'s Python-visible `Generator[T]`
// class (`Iterator[T]`, so real polymorphic Iterable/Iterator dispatch
// works) that wraps one of these via the class-body `__emit_cpp__`
// mechanism (docs/04-compiler-internals/cpp-glue.md) -- see that class's
// own doc comment for why the split exists: a coroutine's C++ return type
// must itself carry the promise_type machinery below, so it can never
// directly be a `Ref<...>`-boxed, vtable-bearing interface type; ordinary
// generator functions/methods still return this raw type directly (zero
// heap allocation, the fast path control-flow.md §3's range-based `for`
// lowering uses), and only a generator-shaped method that overrides an
// `Iterable[T]`/`Iterator[T]`-shaped base method gets wrapped in
// `Generator[T]` (see emit_header.cpp's generator_hides_base_method).
//
// Scope (see this task's own "explicitly out of scope" list, mirrored in
// control-flow.md §3): only the "plain production" half of Python's
// generator protocol is implemented here -- `yield <expr>` and a bare
// `return` (ending iteration). NOT implemented: `.send()`/two-way
// communication (so `yield_value` never carries a value back in), `yield
// from` (delegation to a sub-generator), and `StopIteration(value)` payloads
// from a `return value` inside a generator (the checker drops any such
// value -- sema/checker.cpp's generator Return handling -- so this class
// only ever needs a value-less `co_return;`).

// `co_yield natpy_protected_yield(e)`: a yield inside a `try` whose `finally`/bare `except:` must run when the
// generator is closed, so destruction resumes it with GeneratorExitSignal.
template <typename U>
struct ProtectedYield {
    U value;
};
template <typename U>
ProtectedYield<std::decay_t<U>> natpy_protected_yield(U&& value) {
    return ProtectedYield<std::decay_t<U>>{std::forward<U>(value)};
}

// True for an instance of the stdlib's `builtins.GeneratorExit` (named by its NTI identity: the runtime cannot spell
// the compiled class).
inline bool natpy_is_generator_exit(Exception* e) noexcept {
    return e->__natpy_ti__()->id == natpy_type_hash("builtins.GeneratorExit");
}

// Generator-specific counterpart of natpy_report_unraisable (exceptions.h): a failure while closing has no
// caller to propagate to. Must be called from inside a catch handler.
inline void natpy_report_generator_unraisable() noexcept {
    try {
        Ref<Exception> e = natpy_translate_foreign();
        std::string type_name(e->__class__()->__name__);
        std::string text = e->natpy_dynamic_str_utf8();
        std::fprintf(stderr, "Exception ignored while closing generator:\n%s: %s\n", type_name.c_str(), text.c_str());
    } catch (...) {
    }
}

template <typename T>
class GeneratorImpl {
public:
    // Recovers T from a `GeneratorImpl<T>` value via `decltype` at a call
    // site where the concrete T isn't otherwise spellable in source text --
    // e.g. codegen wrapping a free generic function's generator-typed call
    // result (`list(enumerate(xs))`) in `Generator<T>`, where the checker
    // only ever resolved T's *declared*, unsubstituted form (no generic-
    // argument-deduction pass exists for free functions, generics.md's
    // "real C++ templates" design leaves that to the C++ compiler itself).
    using value_type = T;

    struct promise_type {
        // The most recently produced value. Stored by value (not as a
        // pointer to the co_yield'ed expression) because a temporary
        // argument to `co_yield expr` is only lifetime-extended for the
        // duration of the `co_await promise.yield_value(expr)` call itself
        // -- it is already destroyed by the time the coroutine actually
        // suspends, so a promise that only kept a pointer to it would be
        // left dangling across every suspension boundary. Wrapped in
        // std::optional<T> so that T need not be default-constructible
        // (Ref<T> has a deleted default constructor).
        std::optional<T> current_value;
        std::exception_ptr pending_exception;
        // `closing` is set while ~GeneratorImpl drives the coroutine to completion: every yield awaiter then
        // throws GeneratorExitSignal on resume. `close_needed` records that the current suspension point sits
        // in a protected region (ProtectedYield), so closing has observable effects worth resuming for.
        bool closing = false;
        bool close_needed = false;
#if defined(NATPY_RT_NO_GC)
        // Counted among what runs Python code when destroyed (detail/release.h), from its first protected `yield`.
        bool owes_code = false;
#endif
        // Owns the receiver of a generator *method* for the coroutine frame's whole life: the body
        // only dereferences `this` from its first resume, after the call's full-expression (and any
        // temporary receiver in it) is gone. Type-erased so the promise stays independent of the class.
        std::shared_ptr<void> receiver_keepalive;

        promise_type() = default;
#if defined(NATPY_RT_NO_GC)
        ~promise_type() {
            if (owes_code) release::pays_code();
        }
#endif
        // The coroutine machinery offers a member coroutine's `*this` (then its parameters) to the
        // promise constructor; only a reference-class receiver (an `object`) is kept alive.
        template <typename Self, typename... Args>
        explicit promise_type(Self& self, Args&...) {
            if constexpr (std::is_base_of_v<object, std::remove_cv_t<Self>>) {
                receiver_keepalive = std::shared_ptr<void>(
                    nullptr, [r = natpy_self_ref(const_cast<std::remove_cv_t<Self>*>(&self))](void*) {});
            }
        }

        GeneratorImpl get_return_object() {
            return GeneratorImpl{std::coroutine_handle<promise_type>::from_promise(*this)};
        }

        // Suspend before the body starts running, so simply *calling* a
        // generator function (constructing the GeneratorImpl<T>) does no
        // work at all -- required for an infinite generator (an
        // `itertools.count()`-shaped function, control-flow.md §3) to be
        // safely storable/passable before anything actually drives it.
        std::suspend_always initial_suspend() noexcept { return {}; }
        // Suspend at the end too, rather than self-destroying: the driving
        // Iterator below needs to observe "the coroutine has finished" via
        // `handle.done()` before the coroutine frame is torn down (which
        // only happens when the owning GeneratorImpl<T> is destroyed).
        std::suspend_always final_suspend() noexcept { return {}; }

        struct YieldAwaiter {
            promise_type* promise;
            bool await_ready() const noexcept { return false; }
            void await_suspend(std::coroutine_handle<>) const noexcept {}
            void await_resume() const {
                if (promise->closing) throw GeneratorExitSignal{};
            }
        };

        YieldAwaiter yield_value(T value) {
            current_value = std::move(value);
            close_needed = false;
            return {this};
        }
        template <typename U>
        YieldAwaiter yield_value(ProtectedYield<U> protected_value) {
            current_value = T(std::move(protected_value.value));
            close_needed = true;
#if defined(NATPY_RT_NO_GC)
            if (!owes_code) release::owes_code();
            owes_code = true;
#endif
            return {this};
        }
        void return_void() noexcept {}

        // CPython's real behavior: an uncaught exception raised inside a
        // generator body propagates out to whatever is driving the
        // generator (a `for` loop, a manual `next()`-shaped call, ...) at
        // the point of the next resume -- it is never silently swallowed
        // and never turned into a StopIteration. Captured here (the
        // coroutine machinery calls this in place of letting the exception
        // continue unwinding through the coroutine frame) and rethrown by
        // Iterator::operator++ / the first resume below.
        // The close signal escaping the body is the normal end of a close, never an error -- and so is the
        // `GeneratorExit` object an `except GeneratorExit as e:` / `except BaseException as e:` clause bound for it
        // (or any GeneratorExit) raised while closing, as CPython's close() ignores a GeneratorExit.
        void unhandled_exception() {
            try {
                throw;
            } catch (const GeneratorExitSignal&) {
            } catch (const NatpyThrown& thrown) {
                if (!closing || !natpy_is_generator_exit(thrown.exc.operator->())) {
                    pending_exception = std::current_exception();
                }
            } catch (...) {
                pending_exception = std::current_exception();
            }
        }
    };

    using handle_type = std::coroutine_handle<promise_type>;

    GeneratorImpl() noexcept = default;
    explicit GeneratorImpl(handle_type handle) noexcept : handle_(handle) {}

    GeneratorImpl(const GeneratorImpl&) = delete;
    GeneratorImpl& operator=(const GeneratorImpl&) = delete;

    GeneratorImpl(GeneratorImpl&& other) noexcept : handle_(std::exchange(other.handle_, handle_type{})) {}
    GeneratorImpl& operator=(GeneratorImpl&& other) noexcept {
        if (this != &other) {
            close_on_destroy();
            handle_ = std::exchange(other.handle_, handle_type{});
        }
        return *this;
    }

    ~GeneratorImpl() { close_on_destroy(); }

    // Minimal input iterator: only ever driven forwards, once, by a
    // range-based `for` (or an equivalent manual `++`/`*` loop) -- matches
    // real Python generator semantics (a generator is single-pass).
    class Iterator {
    public:
        using iterator_category = std::input_iterator_tag;
        using value_type = T;
        using difference_type = std::ptrdiff_t;
        using pointer = const T*;
        using reference = const T&;

        Iterator() noexcept = default;
        explicit Iterator(handle_type handle) : handle_(handle) { advance(); }

        const T& operator*() const { return *handle_.promise().current_value; }
        const T* operator->() const { return &*handle_.promise().current_value; }

        Iterator& operator++() {
            handle_.resume();
            rethrow_if_pending();
            return *this;
        }
        // Provided for a complete input-iterator shape; a range-based `for`
        // never actually calls this (pre-increment only).
        void operator++(int) { ++(*this); }

        bool operator==(const Iterator& other) const { return at_end() == other.at_end(); }
        bool operator!=(const Iterator& other) const { return !(*this == other); }

    private:
        handle_type handle_{};

        bool at_end() const { return !handle_ || handle_.done(); }

        void rethrow_if_pending() {
            if (handle_.done() && handle_.promise().pending_exception) {
                std::exception_ptr ex = std::exchange(handle_.promise().pending_exception, nullptr);
                std::rethrow_exception(ex);
            }
        }

        // The coroutine starts suspended at initial_suspend (above), so the
        // first value isn't actually produced until the first resume --
        // done here so a freshly constructed non-sentinel Iterator already
        // sits on the first `co_yield` (or is already indistinguishable
        // from the end sentinel, for a generator that yields nothing).
        // Resuming a handle already suspended at its *final* suspend point
        // (`handle_.done()`) is undefined behavior per the C++ standard, not
        // merely a logic error -- guarded here so that driving the same
        // `GeneratorImpl<T>` past exhaustion via more than one `begin()`
        // call (codegen's `next()` lowering can do this: each `next()` call
        // site on a bound generator local constructs its own fresh
        // `Iterator` over the same underlying handle, see emit_source.cpp's
        // matching comment) safely stays "still done" instead of resuming
        // an already-finished coroutine frame.
        void advance() {
            if (handle_.done()) return;
            handle_.resume();
            rethrow_if_pending();
        }
    };

    // Only meaningful to call once per GeneratorImpl<T> (matches real
    // Python: a generator object is its own iterator, consumed exactly
    // once) -- calling begin() a second time would resume the same
    // coroutine again from wherever the first traversal left it, not
    // restart it.
    Iterator begin() {
        if (!handle_) return Iterator{};
        return Iterator(handle_);
    }
    Iterator end() { return Iterator{}; }

private:
    // CPython's generator close: a coroutine suspended in a protected region is resumed with
    // GeneratorExitSignal so its `finally`/bare `except:` code runs; never-started and finished ones are not.
    void close_on_destroy() noexcept {
        if (!handle_) return;
        promise_type& promise = handle_.promise();
        if (!handle_.done() && promise.close_needed) {
#if defined(NATPY_RT_NO_GC)
            if (release::of_earlier()) {  // its `finally` blocks may not run here
                struct Close : release::Part {
                    GeneratorImpl generator;
                    static bool run(release::Part* part, unsigned&) noexcept {
                        release::free_part(static_cast<Close*>(part));
                        return true;
                    }
                };
                release::owe(release::make_part<Close>(release::Part{&Close::run}, std::move(*this)));
                return;
            }
#endif
            promise.closing = true;
            handle_.resume();
            if (promise.pending_exception) {
                try {
                    std::rethrow_exception(std::exchange(promise.pending_exception, nullptr));
                } catch (...) {
                    natpy_report_generator_unraisable();
                }
            }
        }
        handle_.destroy();
        handle_ = handle_type{};
    }

    handle_type handle_{};
};

// `gen` in the stdlib's `_Generator[T]` that owns it (`Owner`), as a handle to that class or one it derives from.
template <template <typename> class As, template <typename> class Owner, typename T>
Ref<As<T>> natpy_generator_as(GeneratorImpl<T> gen) {
    return natpy_make_ref<Owner<T>>(std::move(gen));
}

// What a method found by its Protocol bound gives, as the type the bound declares: a class may declare one that converts
// to it, or be a generator where the bound says `Iterator[T]`.
template <typename Declared>
struct natpy_generic_of {};
template <template <typename...> class G, typename... To>
struct natpy_generic_of<Ref<G<To...>>> {
    template <typename... From>
    static Ref<G<From...>> base(G<From...>* p) { return natpy_self_ref(p); }
};
template <typename Declared, typename T>
decltype(auto) natpy_declared(T&& v) {
    using From = std::remove_cvref_t<T>;
    if constexpr (std::is_same_v<Declared, From>) {
        return static_cast<T>(std::forward<T>(v));  // a field as the reference it is
    } else if constexpr (requires { typename From::promise_type; }) {
        return natpy_declared<Declared>(natpy_make_ref<NatPy::builtins::_Generator<typename From::value_type>>(std::move(v)));
    } else if constexpr (requires { natpy_generic_of<Declared>::base(v.operator->()); } && !std::is_convertible_v<From, Declared>) {
        return natpy_variance_convert<Declared>(natpy_generic_of<Declared>::base(v.operator->()));
    } else {
        return natpy_convert_elem<Declared>(std::forward<T>(v));
    }
}

// `next(source)`: the next item of an iterator, or of a generator's raw handle, as the `Item` it and the default
// join at, else what `otherwise` does.
template <typename Item, typename Source, typename Otherwise>
Item natpy_next_else(Source& source, Otherwise&& otherwise) {
    if constexpr (requires { source.begin(); }) {
        if (auto it = source.begin(); it != source.end()) return natpy_convert_elem<Item>(*it);
    } else {
        if (auto it = source->__iter__(); it->__next__()) return natpy_convert_elem<Item>(it->__value__());
    }
    return otherwise();
}
template <typename Item, typename StopIteration, typename Source>
Item natpy_next(Source&& source) {
    return natpy_next_else<Item>(source, []() -> Item { natpy_raise(natpy_make_ref<StopIteration>()); });
}
// The same of a search that has run: its first item, if it found one.
template <typename Item, typename StopIteration, typename T>
Item natpy_found(std::optional<T>&& found) {
    if (!found.has_value()) natpy_raise(natpy_make_ref<StopIteration>());
    return natpy_convert_elem<Item>(*std::move(found));
}
template <typename Item, typename T>
Item natpy_found_or(std::optional<T>&& found, std::type_identity_t<Item> otherwise) {
    return found.has_value() ? natpy_convert_elem<Item>(*std::move(found)) : std::move(otherwise);
}
template <typename Item, typename Source>
Item natpy_next_or(Source&& source, std::type_identity_t<Item> otherwise) {
    return natpy_next_else<Item>(source, [&]() -> Item { return std::move(otherwise); });
}

} // namespace rt
} // namespace NatPy

