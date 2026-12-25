#pragma once

#include <type_traits>

#include <cstdio>
#include <exception>
#include <optional>
#include <string>
#include <utility>
#include <vector>

// Pulled in here (rather than the other way around) so that `object`'s complete class definition is visible to the
// classes below, which inherit it virtually (docs/02-runtime-library/exceptions.md §1). object.h deliberately does not
// include this header back; see the note at its top.
#include "object.h"
#include "detail/exception_fwd.h"

namespace NatPy {
namespace rt {

class Exception;

// A Python-level exception constructor call's arguments, pre-rendered the way
// CPython's BaseException.__str__/__repr__ show them (built by repr.h's natpy_exception_args).
struct NatpyExceptionArgs {
    size_t count = 0;
    std::string str_text;   // str(e): "", str(arg), or the args tuple's repr
    std::string repr_args;  // the text inside repr(e)'s parentheses
    std::vector<NullableRef<object>> values;  // `e.args`, each argument boxed
};

// Defined in repr.h (needs repr's string escaping); a template so only the TU's end needs it.
template <typename E>
std::string natpy_exception_repr_utf8(E* e);
template <typename E>
std::string natpy_exception_str_utf8(E* e);

// NTI identity of a runtime exception class and of its descriptor (type_info.h). The runtime's exceptions are
// classes of module `builtins`, like the stdlib-compiled ones that derive from them.
#define NATPY_RT_EXCEPTION_TYPE_INFO(Name, ...)                                           \
    NATPY_RT_TYPE_INFO(Name)                                                              \
    static constexpr uint64_t natpy_type_id = ::NatPy::rt::natpy_type_hash("builtins." #Name); \
    static constexpr bool natpy_primary = true;                                           \
    static constexpr const char* natpy_qualname = #Name;                                  \
    using natpy_bases = ::NatPy::rt::natpy_type_list<__VA_ARGS__>;
#define NATPY_RT_DESCRIPTOR_TYPE_INFO(Self, Name)                                         \
    NATPY_RT_TYPE_INFO(Self)                                                              \
    static constexpr uint64_t natpy_type_id = ::NatPy::rt::natpy_type_mix(                \
        ::NatPy::rt::natpy_type_hash("builtins.type"), ::NatPy::rt::natpy_type_hash("builtins." #Name)); \
    static constexpr bool natpy_primary = true;                                           \
    static constexpr const char* natpy_qualname = "type";                                 \
    using natpy_instance = ::NatPy::rt::Ref<Name>;                                        \
    using natpy_bases = ::NatPy::rt::natpy_type_list<::NatPy::rt::type>;

// Root class for all language-level exceptions: an ordinary `Ref<T>`-managed reference class (it inherits `object`
// virtually, docs/02-runtime-library/exceptions.md §1). It is never thrown itself -- a `raise` throws the
// NatpyThrown carrier below -- so it needs no copy constructor and no `std::exception` base.
// What every instantiation of one generic exception class derives from: `except CycleError` names the class without its
// type arguments, so it tests for this. `Origin` hashes the generic class's qualified name.
template <uint64_t Origin>
class NatpyExceptionFamily : virtual public object {
public:
    NATPY_RT_TYPE_SELF(NatpyExceptionFamily)
    static constexpr uint64_t natpy_type_id() noexcept { return natpy_type_mix(natpy_type_hash("natpy.exception_family"), Origin); }
    static constexpr bool natpy_primary = false;
    static constexpr const char* natpy_qualname = "NatpyExceptionFamily";
};

class Exception : virtual public object {
public:
    NATPY_RT_EXCEPTION_TYPE_INFO(Exception)
protected:
    std::string message_;
    // Set when constructed from Python-level arguments; unset = one str argument `message_`.
    std::optional<NatpyExceptionArgs> args_;
public:
    // Exception chaining (exceptions.md §6): `raise X from Y` sets `cause` and `suppress_context`; a `raise` inside a
    // handler sets `context` to the handled exception (natpy_raise). A printed chain shows `context` only when
    // `cause` is None and `suppress_context` is unset, CPython's `__suppress_context__`.
    NullableRef<Exception> cause;
    NullableRef<Exception> context;
    bool suppress_context = false;

    explicit Exception(std::string msg) : message_(std::move(msg)) {}
    explicit Exception(NatpyExceptionArgs args) : message_(args.str_text), args_(std::move(args)) {}

    // Empty state for the two-phase construction every compiled reference
    // class uses (classes-inheritance.md §4a): the trivial constructor leaves
    // an exception message-less, and the `__init__` overloads below -- reached
    // from a compiled subclass's own `__init__` as `Exception::__init__(...)`,
    // exactly where Python wrote `super().__init__(...)` -- fill it in. The
    // `explicit X(std::string)` / `explicit X(NatpyExceptionArgs)` forms stay:
    // every runtime-internal raise site constructs in one step.
    Exception() = default;
    void __init__(NatpyExceptionArgs args) {
        message_ = args.str_text;
        args_ = std::move(args);
    }
    void __init__(std::string msg) {
        message_ = std::move(msg);
        args_.reset();
    }

    const std::string& message() const noexcept { return message_; }
    const std::optional<NatpyExceptionArgs>& natpy_args() const noexcept { return args_; }
    // True when message_ is already str(e)'s text rather than its single argument.
    virtual bool natpy_message_is_str() const { return true; }

    class type_npy7 : virtual public NatPy::rt::type {
    public:
        NATPY_RT_DESCRIPTOR_TYPE_INFO(type_npy7, Exception)
        type_npy7() : NatPy::rt::type("Exception", "builtins", NatPy::rt::natpy_type_info<Exception>()) {}
    };
    NATPY_RT_API static NatPy::rt::Ref<type_npy7> s__class__();  // defined by the `builtins` owner
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};

// Pythonic specific exceptions.
// The base of KeyError and IndexError, as in CPython, so `except LookupError` catches what the runtime raises.
class LookupError : public Exception {
public:
    NATPY_RT_EXCEPTION_TYPE_INFO(LookupError, Exception)
    LookupError() = default;
    explicit LookupError(const std::string& msg) : Exception(msg) {}
    explicit LookupError(NatpyExceptionArgs args) : Exception(std::move(args)) {}
    class type_npy7 : virtual public NatPy::rt::type {
    public:
        NATPY_RT_DESCRIPTOR_TYPE_INFO(type_npy7, LookupError)
        type_npy7() : NatPy::rt::type("LookupError", "builtins", NatPy::rt::natpy_type_info<LookupError>()) {}
    };
    NATPY_RT_API static NatPy::rt::Ref<type_npy7> s__class__();  // defined by the `builtins` owner
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};

// str(KeyError(k)) is repr(k) for a single argument.
class KeyError : public LookupError {
public:
    NATPY_RT_EXCEPTION_TYPE_INFO(KeyError, LookupError)
    KeyError() = default;
    explicit KeyError(const std::string& key) : LookupError(key) {}
    explicit KeyError(NatpyExceptionArgs args) : LookupError(std::move(args)) {}
    bool natpy_message_is_str() const override { return false; }
    class type_npy7 : virtual public NatPy::rt::type {
    public:
        NATPY_RT_DESCRIPTOR_TYPE_INFO(type_npy7, KeyError)
        type_npy7() : NatPy::rt::type("KeyError", "builtins", NatPy::rt::natpy_type_info<KeyError>()) {}
    };
    NATPY_RT_API static NatPy::rt::Ref<type_npy7> s__class__();  // defined by the `builtins` owner
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};

// Raised by natpy_unbox<T> when a Ref<object>'s runtime type tag does not match T.
class TypeError : public Exception {
public:
    NATPY_RT_EXCEPTION_TYPE_INFO(TypeError, Exception)
    TypeError() = default;
    explicit TypeError(const std::string& msg) : Exception(msg) {}
    explicit TypeError(NatpyExceptionArgs args) : Exception(std::move(args)) {}
    class type_npy7 : virtual public NatPy::rt::type {
    public:
        NATPY_RT_DESCRIPTOR_TYPE_INFO(type_npy7, TypeError)
        type_npy7() : NatPy::rt::type("TypeError", "builtins", NatPy::rt::natpy_type_info<TypeError>()) {}
    };
    NATPY_RT_API static NatPy::rt::Ref<type_npy7> s__class__();  // defined by the `builtins` owner
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};

// IndexError, ValueError, AssertionError, and NullPointerException are
// ordinary Exception subclasses too, on the same footing as KeyError/
// TypeError above -- no bare std:: exception type stands in for any of
// them, so `except IndexError:` etc. catch a real, precise NatPy type the
// same way `except KeyError:` always has.
class IndexError : public LookupError {
public:
    NATPY_RT_EXCEPTION_TYPE_INFO(IndexError, LookupError)
    IndexError() = default;
    explicit IndexError(const std::string& msg) : LookupError(msg) {}
    explicit IndexError(NatpyExceptionArgs args) : LookupError(std::move(args)) {}
    class type_npy7 : virtual public NatPy::rt::type {
    public:
        NATPY_RT_DESCRIPTOR_TYPE_INFO(type_npy7, IndexError)
        type_npy7() : NatPy::rt::type("IndexError", "builtins", NatPy::rt::natpy_type_info<IndexError>()) {}
    };
    NATPY_RT_API static NatPy::rt::Ref<type_npy7> s__class__();  // defined by the `builtins` owner
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};

class ValueError : public Exception {
public:
    NATPY_RT_EXCEPTION_TYPE_INFO(ValueError, Exception)
    ValueError() = default;
    explicit ValueError(const std::string& msg) : Exception(msg) {}
    explicit ValueError(NatpyExceptionArgs args) : Exception(std::move(args)) {}
    class type_npy7 : virtual public NatPy::rt::type {
    public:
        NATPY_RT_DESCRIPTOR_TYPE_INFO(type_npy7, ValueError)
        type_npy7() : NatPy::rt::type("ValueError", "builtins", NatPy::rt::natpy_type_info<ValueError>()) {}
    };
    NATPY_RT_API static NatPy::rt::Ref<type_npy7> s__class__();  // defined by the `builtins` owner
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};

class AssertionError : public Exception {
public:
    NATPY_RT_EXCEPTION_TYPE_INFO(AssertionError, Exception)
    AssertionError() = default;
    explicit AssertionError(const std::string& msg) : Exception(msg) {}
    explicit AssertionError(NatpyExceptionArgs args) : Exception(std::move(args)) {}
    class type_npy7 : virtual public NatPy::rt::type {
    public:
        NATPY_RT_DESCRIPTOR_TYPE_INFO(type_npy7, AssertionError)
        type_npy7() : NatPy::rt::type("AssertionError", "builtins", NatPy::rt::natpy_type_info<AssertionError>()) {}
    };
    NATPY_RT_API static NatPy::rt::Ref<type_npy7> s__class__();  // defined by the `builtins` owner
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};

class NullPointerException : public ValueError {
public:
    NATPY_RT_EXCEPTION_TYPE_INFO(NullPointerException, ValueError)
    NullPointerException() = default;
    explicit NullPointerException(const std::string& msg) : ValueError(msg) {}
    explicit NullPointerException(NatpyExceptionArgs args) : ValueError(std::move(args)) {}
    class type_npy7 : virtual public NatPy::rt::type {
    public:
        NATPY_RT_DESCRIPTOR_TYPE_INFO(type_npy7, NullPointerException)
        type_npy7() : NatPy::rt::type("NullPointerException", "builtins", NatPy::rt::natpy_type_info<NullPointerException>()) {}
    };
    NATPY_RT_API static NatPy::rt::Ref<type_npy7> s__class__();  // defined by the `builtins` owner
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
};

// The one C++ type a NatPy exception is thrown as (exceptions.md §2): a carrier of the managed exception, so a
// handler binds the raised object itself. It has no vtable and so no key function: every TU, with or without RTTI,
// emits the same weak typeinfo for it, and `catch (NatpyThrown&)` matches across TUs and images on every C++ runtime
// (runtime-type-info.md §8, shared-libraries.md I3). Exception storage is not managed memory, so `exc` is an SGCL
// external root while the carrier is in flight.
struct NatpyThrown {
    Ref<Exception> exc;
};

// Throws the carrier of `exc`: the one place a NatpyThrown is thrown, defined by the `builtins` owner outside every
// precompiled header. On the MSVC ABI the CRT copies a thrown object (into a `std::exception_ptr`, the `finally`
// lowering) through the copy constructor its throw site records, and Clang drops that record from a throw it reads
// from a PCH, which would copy the carrier bitwise (exceptions.md §2).
[[noreturn]] NATPY_RT_API void natpy_throw_carrier(Ref<Exception> exc);

// Thrown at the suspended `yield` of a generator being destroyed, so `finally` blocks and bare `except:` handlers run
// (control-flow.md §3a). Deliberately not a NatPy exception: `except Exception` must not see it.
struct GeneratorExitSignal {};

// One `except` dispatch of the thread: the exception its handlers are handling, innermost first. A handler body and
// every function it calls see it as the handled exception (`traceback.format_exc()`, exceptions.md §2).
struct NatpyHandling {
    Exception* exc;
    NatpyHandling* outer;
};
// The calling thread's innermost NatpyHandling, or null. Defined by the `builtins` owner (one per process).
NATPY_RT_API NatpyHandling*& natpy_handling_top() noexcept;

// Makes `exc` the handled exception for its scope: an `except` dispatch (exceptions.md §2).
class NatpyHandlingScope {
public:
    explicit NatpyHandlingScope(const NullableRef<Exception>& exc) noexcept
        : top_(natpy_handling_top()), node_{exc.operator->(), top_} {
        top_ = &node_;
    }
    ~NatpyHandlingScope() { top_ = node_.outer; }
    NatpyHandlingScope(const NatpyHandlingScope&) = delete;
    NatpyHandlingScope& operator=(const NatpyHandlingScope&) = delete;

private:
    NatpyHandling*& top_;
    NatpyHandling node_;
};

// The exception the calling thread is handling, or null outside every handler.
inline Exception* natpy_handled_exception() noexcept {
    NatpyHandling* top = natpy_handling_top();
    return top != nullptr ? top->exc : nullptr;
}

// CPython's implicit chaining (exceptions.md §6): an exception raised while `handled` is being handled gets it as its
// `__context__`, after the link of `handled`'s own context chain that would close a cycle through `raised` is cut.
// Raising the handled exception itself changes nothing.
inline void natpy_chain_context(Exception* raised, Exception* handled) {
    if (handled == raised) return;
    // A tortoise at half the pace stops the walk at a cycle the chain already holds.
    Exception* slow = handled;
    bool advance_slow = false;
    for (Exception* link = handled;;) {
        Exception* next = link->context.operator->();
        if (next == nullptr) break;
        if (next == raised) {
            link->context = nullptr;
            break;
        }
        link = next;
        if (link == slow) break;
        if (advance_slow) slow = slow->context.operator->();
        advance_slow = !advance_slow;
    }
    raised->context = natpy_self_ref(handled);
}

// `raise exc`: the carrier, with the handled exception, if any, chained as `exc.__context__`.
[[noreturn]] inline void natpy_raise(Ref<Exception> exc) {
    if (Exception* handled = natpy_handled_exception()) natpy_chain_context(exc.operator->(), handled);
    natpy_throw_carrier(std::move(exc));
}

inline void natpy_raise_none_as_object() {
    natpy_raise(natpy_make_ref<NullPointerException>("None where a non-nullable 'object' is expected"));
}

// A bare `raise` in a handler, and a `try` none of whose handlers matches: the handled exception again, the same
// object, its context untouched (exceptions.md §5). `exc` is never None here.
[[noreturn]] inline void natpy_reraise(const NullableRef<Exception>& exc) { natpy_throw_carrier(exc.unwrap_unchecked()); }
// The same in a bare `except:` of a generator, which also catches the close signal.
[[noreturn]] inline void natpy_reraise(const NullableRef<Exception>& exc, const std::exception_ptr& signal) {
    if (signal) std::rethrow_exception(signal);
    natpy_reraise(exc);
}

// Inside a `catch (...)`: the in-flight exception as a NatPy one -- a carrier's exception, or the one CPython raises
// for the same failure when it is a C++ library exception (exceptions.md §7). Rethrows the generator close signal.
// Defined by the `builtins` owner; its C++ library half (natpy_classify_foreign) is the only code that catches a C++
// library exception by type, in a TU of its own that keeps RTTI where typeinfo compares by address.
NATPY_RT_API Ref<Exception> natpy_translate_foreign();

// Definitions for detail/exception_fwd.h's forward-declared raise helpers
// (needed by slicing.h/object_gc.h/object_refcount.h, which can't include
// this header directly -- see that header's comment for why).
inline void natpy_throw_index_error(const std::string& msg) { natpy_raise(natpy_make_ref<IndexError>(msg)); }
inline void natpy_throw_value_error(const std::string& msg) { natpy_raise(natpy_make_ref<ValueError>(msg)); }
inline void natpy_throw_type_error(const std::string& msg) { natpy_raise(natpy_make_ref<TypeError>(msg)); }
inline void natpy_throw_null_pointer_exception(const std::string& msg) {
    natpy_raise(natpy_make_ref<NullPointerException>(msg));
}

[[noreturn]] NATPY_RT_COLD_NOINLINE inline void natpy_throw_index_error(const char* msg) {
    natpy_raise(natpy_make_ref<IndexError>(std::string(msg)));
}
[[noreturn]] NATPY_RT_COLD_NOINLINE inline void natpy_throw_value_error(const char* msg) {
    natpy_raise(natpy_make_ref<ValueError>(std::string(msg)));
}
[[noreturn]] NATPY_RT_COLD_NOINLINE inline void natpy_throw_type_error(const char* msg) {
    natpy_raise(natpy_make_ref<TypeError>(std::string(msg)));
}
[[noreturn]] NATPY_RT_COLD_NOINLINE inline void natpy_throw_null_pointer_exception(const char* msg) {
    natpy_raise(natpy_make_ref<NullPointerException>(std::string(msg)));
}

// `type(x)` of a reference value, dynamically.
template <typename V>
Ref<type> natpy_dynamic_class(V&& v) {
    return v->__class__();
}

// `a, b = seq` against a runtime-sized sequence: CPython's unpack-count ValueError.
inline void natpy_check_unpack_count(size_t have, size_t expected) {
    if (have == expected) return;
    natpy_throw_value_error(std::string(have < expected ? "not enough" : "too many") + " values to unpack (expected " +
                            std::to_string(expected) + ", got " + std::to_string(have) + ")");
}

// `a, *rest, b = seq`: at least `required` values, CPython's ValueError otherwise.
inline void natpy_check_unpack_min_count(size_t have, size_t required) {
    if (have >= required) return;
    natpy_throw_value_error("not enough values to unpack (expected at least " + std::to_string(required) + ", got " +
                            std::to_string(have) + ")");
}

// The Python name of a boxed value type, for messages.
template <typename T>
constexpr const char* natpy_value_type_name() noexcept {
    if constexpr (std::is_same_v<T, int64_t>) {
        return "int";
    } else if constexpr (std::is_same_v<T, double>) {
        return "float";
    } else if constexpr (std::is_same_v<T, bool>) {
        return "bool";
    } else if constexpr (natpy_is_std_tuple_v<T>) {
        return "tuple";
    } else {
        return natpy_ti_name<T>();
    }
}

// `isinstance(o, int)`: a `bool` is an `int` (runtime-type-info.md §6).
template <typename U>
inline bool natpy_is_int(U* p) noexcept {
    return natpy_isa<Boxed<int64_t>>(p) || natpy_isa<Boxed<bool>>(p);
}

// Unbox: unwraps a Ref<object> back to T -- an exact NTI test of the box's class, which is the boxed value's
// Python type (runtime-type-info.md §5), with a boxed `bool` read as the `int` it is; throws ValueError on a
// mismatch. Defined here (not in object.h) because it needs ValueError.
template <typename T>
T natpy_unbox(const Ref<object>& o) {
    auto* boxed = natpy_try_cast<Boxed<T>>(o.operator->());
    if constexpr (std::is_same_v<T, int64_t>) {
        if (boxed == nullptr) {
            if (auto* truth = natpy_try_cast<Boxed<bool>>(o.operator->())) return truth->value ? 1 : 0;
        }
    }
    if (boxed == nullptr) natpy_throw_value_error(std::string("cast: object is not a ") + natpy_value_type_name<T>());
    return boxed->value;
}

template <typename N>
struct nullable_ref_pointee;
template <typename U>
struct nullable_ref_pointee<NullableRef<U>> {
    using type = U;
};

template <typename T>
T natpy_cast_object(const NullableRef<object>& src);

namespace detail {
// A tuple's items, as `object | None` (NatpyTupleVisitor).
struct NatpyTupleCollect : NatpyTupleVisitor {
    std::vector<NullableRef<object>> items;
    void natpy_tuple_size(size_t n) override { items.reserve(n); }
    void natpy_tuple_item(const NullableRef<object>& item) override { items.push_back(item); }
};

template <typename Tup, size_t... I>
Tup natpy_tuple_from_items(const std::vector<NullableRef<object>>& items, std::index_sequence<I...>) {
    return Tup{natpy_cast_object<std::tuple_element_t<I, Tup>>(items[I])...};
}
}  // namespace detail

// Generic "cast" runtime helper: `Ref<object> -> T`. For a reference target
// T = Ref<U> this routes through natpy_downcast_ref, and for a value target through
// unbox; both throw ValueError on a type mismatch. A fixed-tuple target also
// accepts the `tuple[T, ...]` a fixed tuple is boxed as, item by item.
template <typename T>
T natpy_cast_object(const Ref<object>& src) {
    if constexpr (is_ref<T>::value) {
        return natpy_downcast_ref<typename T::element_type>(src);
    } else if constexpr (is_nullable_ref<T>::value) {
        return T(natpy_downcast_ref<typename nullable_ref_pointee<T>::type>(src));
    } else if constexpr (is_std_optional<T>::value) {
        return T(natpy_cast_object<typename T::value_type>(src));
    } else if constexpr (natpy_is_std_tuple_v<T>) {
        object* p = natpy_view_target_or_null(src.operator->());
        if (natpy_isa<Boxed<T>>(p)) return natpy_unbox<T>(src);
        detail::NatpyTupleCollect items;
        if (p == nullptr || !p->natpy_tuple_visit(items) || items.items.size() != std::tuple_size_v<T>) {
            natpy_throw_value_error("cast: object is not a tuple of " + std::to_string(std::tuple_size_v<T>) +
                                    " items");
        }
        return detail::natpy_tuple_from_items<T>(items.items, std::make_index_sequence<std::tuple_size_v<T>>{});
    } else {
        if constexpr (std::is_same_v<T, double>) {
            // An `int` goes wherever a `float` does: `isinstance(x, (int, float))` narrows to `float`.
            object* const p = natpy_view_target_or_null(src.get());
            if (auto* i = natpy_try_cast<Boxed<int64_t>>(p)) return static_cast<double>(i->value);
            if (auto* b = natpy_try_cast<Boxed<bool>>(p)) return b->value ? 1.0 : 0.0;
        }
        return natpy_unbox<T>(src);
    }
}

// NullableRef overload: property `__get__` returns `object | None`, i.e.
// NullableRef<object>. Unwrap (throwing NullPointerException on None, matching
// every other non-null conversion in the codebase) and delegate to the Ref
// overload, so a `cast(x, T)` on a possibly-None property result is
// expressible and differential-testable.
template <typename T>
T natpy_cast_object(const NullableRef<object>& src) {
    if constexpr (is_nullable_ref<T>::value || is_std_optional<T>::value) {
        if (src.is_none()) return natpy_none;
    }
    return natpy_cast_object<T>(Ref<object>(src.unwrap()));
}

// Which body of a dispatched generic method an object has: the `which`-th of those its root class calls directly, on
// `self` as that class; 0 for one it reaches through the erased slot (generics.md §4a).
struct NatpyMethodBody {
    void* self = nullptr;
    int which = 0;
};

// What the virtual slot of a generic method returned, as the caller's instantiation of its result (generics.md §4a).
template <typename T, typename From>
T natpy_unerased(const From& value) {
    if constexpr (std::is_same_v<T, From>) {
        return value;
    } else if constexpr (natpy_is_std_tuple_v<T> && natpy_is_std_tuple_v<From>) {
        return [&]<size_t... I>(std::index_sequence<I...>) {
            return T{natpy_unerased<std::tuple_element_t<I, T>>(std::get<I>(value))...};
        }(std::make_index_sequence<std::tuple_size_v<T>>{});
    } else if constexpr (is_nullable_ref<From>::value) {
        return natpy_cast_object<T>(NullableRef<object>(value));
    } else {
        return natpy_cast_object<T>(Ref<object>(value));
    }
}

// `cast(T, value)` from any other static type: a value already of type `T` (or of the `T` a
// `T | None` target wraps) passes through, a reference upcasts or downcasts through `object`, and
// any other flat value is boxed first -- so a cast to a different value type raises exactly like
// the checked `object` -> `T` direction.
template <typename T, typename S> struct is_optional_of : std::false_type {};
template <typename S> struct is_optional_of<std::optional<S>, S> : std::true_type {};

template <typename T, typename S>
T natpy_cast_object(const S& src) {
    if constexpr (std::is_same_v<S, T>) {
        return src;
    } else if constexpr (is_optional_of<T, S>::value) {
        return T(src);
    } else if constexpr (natpy_is_none_value_v<S>) {
        return T(natpy_none);  // the checker accepts a None source for a `T | None` target only
    } else if constexpr (is_std_optional<S>::value) {
        if (src.has_value()) return natpy_cast_object<T>(*src);
        return natpy_cast_object<T>(NullableRef<object>());
    } else if constexpr (is_ref<S>::value || is_nullable_ref<S>::value) {
        if constexpr (std::is_convertible_v<const S&, T>) {
            return T(src);
        } else if constexpr (is_ref<S>::value) {
            return natpy_cast_object<T>(Ref<object>(src));
        } else {
            return natpy_cast_object<T>(NullableRef<object>(src));
        }
    } else {
        return natpy_cast_object<T>(natpy_box(src));
    }
}

// Called from a `catch (...)` around an automatic `__del__` (dunder-methods.md §1): CPython never propagates an
// exception out of a finalizer, it prints "Exception ignored" to stderr and carries on. noexcept: it runs inside the
// collector's/refcount's finalize hook, where nothing may unwind. `self` names the dynamic class in the report.
inline void natpy_report_unraisable(object* self) noexcept {
    try {
        std::string owner(self->__class__()->__name__);
        Ref<Exception> e = natpy_translate_foreign();
        std::string type_name(e->__class__()->__name__);
        std::string text = e->natpy_dynamic_str_utf8();
        std::fprintf(stderr, "Exception ignored while calling deallocator <function %s.__del__>:\n%s: %s\n",
                     owner.c_str(), type_name.c_str(), text.c_str());
    } catch (...) {
    }
}

// isinstance(x, T) for an `object`-typed `x` and a target spelled as its storage type `T`: a
// reference class by downcast, a value by its box, a nullable target also by None, and a fixed
// tuple item by item -- whether boxed as itself or as the `tuple[T, ...]` it converts to.
template <typename T>
bool natpy_object_holds(const NullableRef<object>& v);

namespace detail {
template <typename Tup>
struct NatpyTupleHolds;
template <typename... Ts>
struct NatpyTupleHolds<std::tuple<Ts...>> : NatpyTupleVisitor {
    size_t size = 0;
    size_t index = 0;
    bool ok = true;
    void natpy_tuple_size(size_t n) override {
        size = n;
        ok = ok && n == sizeof...(Ts);
    }
    void natpy_tuple_item(const NullableRef<object>& item) override {
        static constexpr bool (*kChecks[])(const NullableRef<object>&) = {&natpy_object_holds<Ts>...};
        if (ok && index < sizeof...(Ts)) ok = kChecks[index](item);
        ++index;
    }
};
}  // namespace detail

template <typename T>
bool natpy_object_holds(const NullableRef<object>& v) {
    if constexpr (is_nullable_ref<T>::value) {
        return v.is_none() || natpy_object_holds<Ref<typename nullable_ref_pointee<T>::type>>(v);
    } else if constexpr (is_std_optional<T>::value) {
        return v.is_none() || natpy_object_holds<typename T::value_type>(v);
    } else {
        if (v.is_none()) return false;
        Ref<object> handle(v.unwrap());
        object* p = natpy_view_target_or_null(handle.operator->());
        if constexpr (is_ref<T>::value) {
            return natpy_isa<typename T::element_type>(p);
        } else if constexpr (natpy_is_std_tuple_v<T>) {
            if (natpy_isa<Boxed<T>>(p)) return true;
            detail::NatpyTupleHolds<T> holds;
            return p != nullptr && p->natpy_tuple_visit(holds) && holds.ok && holds.size == std::tuple_size_v<T>;
        } else if constexpr (std::is_same_v<T, int64_t>) {
            return natpy_is_int(p);
        } else {
            return natpy_isa<Boxed<T>>(p);
        }
    }
}

// cast()/narrowing of an `object` to a value type `T` that is also boxed as a sequence view
// (`range` as `_RangeSequence`, builtins.md §3a): the view's own value, else the ordinary unbox.
template <typename T, typename View, typename S>
T natpy_cast_object_or_view(const S& src) {
    if constexpr (is_ref<S>::value || is_nullable_ref<S>::value) {
        if (src) {
            Ref<object> handle = [&] {
                if constexpr (is_nullable_ref<S>::value) {
                    return Ref<object>(src.unwrap());
                } else {
                    return Ref<object>(src);
                }
            }();
            if (auto* view = natpy_try_cast<View>(handle.operator->())) {
                return view->natpy_view_value();
            }
        }
    }
    return natpy_cast_object<T>(src);
}

} // namespace rt
} // namespace NatPy

