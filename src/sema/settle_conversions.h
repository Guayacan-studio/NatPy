// settle_conversions.h -- the conversions decided once the type of a whole expression is final: a display's elements
// and the branches of a conditional value (docs/04-compiler-internals/conversion-ir.md §3).
#pragma once

#include <functional>
#include <optional>

#include "../ir/typed_ir.h"
#include "interface.h"

namespace natpy::sema {

// The steps that take a value of type `from` to exactly `to`, one a join, a tuple slot or a display slot holds it as.
// Empty when it is of that type already, when C++ gets there by the implicit conversion the slot allows (a value into
// its nullable form), and for a type parameter, which only an instantiation judges. With `lookup`, a class seen as another
// instantiation of a generic base is viewed (generic-variance.md §6) rather than upcast.
natpy::ir::ConversionChain conversion_steps(const ResolvedType& from, const ResolvedType& to, const ClassLookup& lookup = nullptr);

// The steps that take a value read from a key declared `from` to `to`, the type control flow proved for it
// (nullability.md §4).
natpy::ir::ConversionChain narrowing_steps(const ResolvedType& from, const ResolvedType& to, const ClassLookup& lookup);

// The type a value of type `have` is of after `chain`.
ResolvedType type_after(const natpy::ir::ConversionChain& chain, ResolvedType have);

// Ends `chain`, the steps of a value of type `have`, with the upcast to the class of `slot` where the value is still a
// non-null handle to a class derived from it.
void add_upcast(natpy::ir::ConversionChain& chain, const ResolvedType& have, const ResolvedType& slot, const ClassLookup& lookup);

// The slot type `value` was viewed at where it is built, by its own variance step or by those of a conditional value's
// branches, which are viewed one by one; else null.
const ResolvedType* viewed_as(const natpy::ir::TypedNode& value);

// Gives each element of every list, set and dict display in `module` its slot -- the display's own element, key or
// value type -- with the `Box` or `Number` step it needs, and each branch of every conditional expression and
// value-preserving `and`/`or` its `join`. Runs after the bodies are checked: until then a display or a conditional may
// still be retargeted to the slot it flows into. `type_of` resolves a type argument.
void settle_conversions(natpy::ir::TypedModule& module,
                        const std::function<ResolvedType(const TypeId&)>& type_of, const ClassLookup& lookup);

}  // namespace natpy::sema
