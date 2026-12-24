// generic_dispatch.h -- a method with type parameters of its own that subclasses override (`def accept[R](self, v:
// Visitor[R]) -> R` on an abstract `Shape`). C++ has no virtual member templates, so the class that declares it first
// gives it one virtual slot, in which every type parameter is erased to what any type argument converts to
// (docs/01-type-system/generics.md §4a).
#pragma once

#include "../diagnostics/diagnostic.h"
#include "interface.h"
#include "variance.h"

namespace natpy::sema {

// Sets ResolvedFunction::dispatches on the root of every such method of this module: an abstract one, and a concrete one a
// class of the module overrides. Reports a signature the slot cannot carry, an override with another signature,
// and an override of a concrete method of another module, which has no slot.
void resolve_generic_dispatch(const std::string& module, std::map<std::string, ClassInterface>& classes,
                              const ClassLookup& lookup, natpy::diagnostics::DiagnosticSink& diagnostics);

// Whether `m`, declared by `ci`, is the root of a dispatched generic method or an override of one.
bool is_dispatched_generic(const ClassInterface& ci, const ResolvedFunction& m, const ClassLookup& lookup);

// The class declaring the root of `ci`'s dispatched generic method `name`: `ci` itself or a base.
const ClassInterface* dispatch_root_class(const ClassInterface& ci, const std::string& name, const ClassLookup& lookup);

// The classes of the root's own module, `classes`, whose bodies of `name` the root calls directly at the caller's type
// arguments, in a fixed order: those that are no templates, under a root that is none. Only the others go through the
// erased slot, which costs a converted visitor and a boxed result.
std::vector<const ClassInterface*> direct_dispatch_classes(const ClassInterface& root, const std::string& name,
                                                           const std::map<std::string, ClassInterface>& classes,
                                                           const ClassLookup& lookup);

// What the slot holds for a type argument of `tp`: `object | None`, or the class bounding it.
TypeId erased_type_argument(const ResolvedTypeParam& tp);

// `m` as the slot sees it: each of its own type parameters replaced by its erased_type_argument.
ResolvedFunction erased_signature(const ResolvedFunction& m);

}  // namespace natpy::sema
