// conversion.h -- the conversions between a value's own type and the slot it flows into
// (docs/04-compiler-internals/conversion-ir.md).
#ifndef NATPY_IR_CONVERSION_H
#define NATPY_IR_CONVERSION_H

#include <algorithm>
#include <cstdint>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "../sema/types.h"

namespace natpy::ir {

// The steps a value may take, declared in the order they apply: a chain is always sorted by it.
enum class ConversionKind : uint8_t {
    // `object` to the target of a `cast`. The call that casts emits it; the analyses read it as a raising read.
    Unbox,
    // A nullable value where it cannot be None to what it holds: an `or` operand chosen because it tested true.
    Unwrap,
    // The coroutine handle a generator call gives to the object that iterates it, as a handle to `to`, `_Iterator` or
    // `_Iterable` (control-flow.md §3). A slot typed by nothing else keeps the coroutine; Box makes its own object.
    Iterator,
    // The two below read a key at the class or value an `isinstance` test proved, and check it again.
    // `object` to the value type, fixed tuple or type parameter it holds (value-vs-reference.md §6).
    FromObject,
    // A handle to a class that derives from its own.
    Downcast,
    // A fixed tuple to `tuple[T, ...]` or to a fixed tuple of other slots, a `range` to its sequence view (tuple.md §6).
    Tuple,
    // One instantiation of a generic class or Callable to another its variance licenses (generic-variance.md §6).
    // `from` is the instantiation of the target's class the value derives from, never the value's own class: the
    // runtime's natpy_variance_convert deduces its arguments from exactly that type. An operand of a comparison takes
    // the same step to the common class (operators-dunders.md §8), an upcast included; there `from` is its own type,
    // or unset when that names no type arguments yet.
    Variance,
    // A number to another numeric type. C++'s own conversions would decide by both branches of a `?:`, not by the
    // result (`int32_t` next to `uint32_t`).
    Number,
    // Any value to `object` (value-vs-reference.md §6).
    Box,
    // A non-null handle to a base class, where C++ does not get there by itself: into `Base | None`, as it chains no
    // Ref<Derived> -> Ref<Base> -> NullableRef<Base>; for a `?:` whose two branches must be one C++ type; for an argument
    // whose C++ type decides what is called (TypedAnnotations::slot_use).
    Upcast,
    // An argument to exactly the selected overload's parameter type, so that C++ picks that overload as well
    // (functions-and-calls.md §11).
    ExactCast,
    // A `-> None` callable to one that returns a value of type `to`: `_NoneType` or a nullable one
    // (generics.md §7a).
    NoneResult,
    // None, the literal or what any other None-typed value is once it ran, to the None of the slot `to`
    // (nullability.md §1).
    NoneToSlot,
};

const char* conversion_name(ConversionKind kind);

struct Conversion {
    ConversionKind kind;
    // The type the step yields. Unset for the steps whose kind says it all: Unbox and Box.
    std::optional<natpy::sema::ResolvedType> to;
    // Variance only.
    std::optional<natpy::sema::ResolvedType> from;
};

// The conversions of one value, at most one of each kind, in application order. Empty when the value's C++ type
// already is, or implicitly converts to, its slot's.
class ConversionChain {
public:
    const Conversion* find(ConversionKind kind) const {
        for (const Conversion& c : steps_) {
            if (c.kind == kind) return &c;
        }
        return nullptr;
    }
    bool has(ConversionKind kind) const { return find(kind) != nullptr; }
    bool boxes() const { return has(ConversionKind::Box) || has(ConversionKind::Unbox); }

    // The type a step of a kind that names one yields, or nullptr without that step.
    const natpy::sema::ResolvedType* target(ConversionKind kind) const {
        const Conversion* c = find(kind);
        return c != nullptr ? &c->to.value() : nullptr;
    }

    // Adds a step, or replaces the one of its kind.
    void set(ConversionKind kind, std::optional<natpy::sema::ResolvedType> to = std::nullopt,
             std::optional<natpy::sema::ResolvedType> from = std::nullopt) {
        erase(kind);
        auto at = std::find_if(steps_.begin(), steps_.end(), [&](const Conversion& c) { return c.kind > kind; });
        steps_.insert(at, Conversion{kind, std::move(to), std::move(from)});
    }
    void erase(ConversionKind kind) {
        steps_.erase(std::remove_if(steps_.begin(), steps_.end(), [&](const Conversion& c) { return c.kind == kind; }),
                     steps_.end());
    }

    bool empty() const { return steps_.empty(); }
    const std::vector<Conversion>& steps() const { return steps_; }

private:
    std::vector<Conversion> steps_;
};

// The way of a value into one slot, for a value that has several (the middle operand of `a < b < c`) or whose slot takes
// it only after reading it as it is (an `or` operand, tested first). Its consumer converts it.
struct Flow {
    ConversionChain conversions;
    std::optional<natpy::sema::ResolvedType> slot;
};

}  // namespace natpy::ir

#endif  // NATPY_IR_CONVERSION_H
