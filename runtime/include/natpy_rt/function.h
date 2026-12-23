#pragma once

// `Callable[[A...], R]`: a `std::function` that also carries the identity Python compares and hashes callables by
// (collections.md §6, "Callable"): the plain function it wraps, or a bound method's receiver and compiled method;
// none for a lambda or closure. Carried explicitly because recovering it from a bare `std::function` needs C++ RTTI
// (`std::function::target`), which NatPy never uses (runtime-type-info.md §8).

#include <cstddef>
#include <cstdint>
#include <functional>
#include <type_traits>
#include <utility>

namespace NatPy {
namespace rt {

struct NatpyCallableIdentity {
    enum class Kind : uint8_t { None, Plain, Bound };
    Kind kind = Kind::None;
    uintptr_t a = 0;  // the function, or the bound method's receiver object
    uint64_t b = 0;   // the hash of the bound method's name (natpy_make_bound_method)

    bool operator==(const NatpyCallableIdentity&) const noexcept = default;
    size_t hash() const noexcept {
        size_t h = std::hash<uintptr_t>()(a);
        h ^= std::hash<uint64_t>()(b) + 0x9e3779b97f4a7c15ULL + (h << 6) + (h >> 2);
        return h;
    }
};

// A plain function's: its address.
template <class P>
NatpyCallableIdentity natpy_function_identity(P f) noexcept {
    if (f == nullptr) return {};
    return {NatpyCallableIdentity::Kind::Plain, reinterpret_cast<uintptr_t>(f), 0};
}

template <class Sig>
class Function;

template <class T>
inline constexpr bool natpy_is_function_v = false;
template <class Sig>
inline constexpr bool natpy_is_function_v<Function<Sig>> = true;

template <class R, class... A>
class Function<R(A...)> {
public:
    using result_type = R;

    Function() noexcept = default;
    Function(std::nullptr_t) noexcept {}

    // A plain function, `noexcept` or not (noexcept-inference.md): its address is its identity.
    template <class R2, class... A2>
        requires std::is_invocable_r_v<R, R2 (*)(A2...), A...>
    Function(R2 (*f)(A2...)) : fn_(f), id_(natpy_function_identity(f)) {}
    template <class R2, class... A2>
        requires std::is_invocable_r_v<R, R2 (*)(A2...) noexcept, A...>
    Function(R2 (*f)(A2...) noexcept) : fn_(f), id_(natpy_function_identity(f)) {}

    // Another signature (a variance conversion) keeps the identity of what it wraps.
    template <class R2, class... A2>
        requires(!std::is_same_v<Function<R2(A2...)>, Function>) && std::is_invocable_r_v<R, const Function<R2(A2...)>&, A...>
    Function(const Function<R2(A2...)>& other) : id_(other.natpy_identity()) {
        if (other) fn_ = other;
    }

    // Any other callable: the identity it says it has (NatpyReturning), or none (a lambda, a closure, a `std::function`).
    template <class F>
        requires(!std::is_same_v<std::decay_t<F>, Function> && !natpy_is_function_v<std::decay_t<F>> &&
                 !std::is_pointer_v<std::decay_t<F>> && !std::is_same_v<std::decay_t<F>, std::nullptr_t> &&
                 std::is_invocable_r_v<R, std::decay_t<F>&, A...>)
    Function(F&& f) {
        if constexpr (requires { f.natpy_identity(); }) id_ = f.natpy_identity();
        fn_ = std::forward<F>(f);
    }

    // A callable with an identity of its own (a bound method, natpy_make_bound_method).
    static Function natpy_with_identity(std::function<R(A...)> fn, NatpyCallableIdentity id) {
        Function out;
        out.fn_ = std::move(fn);
        out.id_ = id;
        return out;
    }

    R operator()(A... args) const { return fn_(std::forward<A>(args)...); }
    explicit operator bool() const noexcept { return static_cast<bool>(fn_); }

    const NatpyCallableIdentity& natpy_identity() const noexcept { return id_; }
    const std::function<R(A...)>& natpy_std() const noexcept { return fn_; }

    friend bool operator==(const Function& f, std::nullptr_t) noexcept { return !f; }

private:
    std::function<R(A...)> fn_;
    NatpyCallableIdentity id_;
};

}  // namespace rt
}  // namespace NatPy
