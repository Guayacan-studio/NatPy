// redefinitions.h -- what the subclasses of a class redefine, over the whole program. A static or class method, a truth
// value, `!=` and an operand's reflected or in-place operator are dispatched on the dynamic class only where some class of
// the program needs it (docs/01-type-system/classes-inheritance.md §5e), so a hierarchy that never does pays nothing.
#pragma once

#include <map>
#include <set>
#include <string>

#include "interface.h"

namespace natpy::sema {

// "<module>::<class>.<method>" for each class and tracked method that a proper subclass declares.
std::set<std::string> redefined_methods(const std::map<std::string, ResolvedInterface>& modules);

// Records `redefined` on the classes of `iface` (ClassInterface::redefined_below), and which static and class methods get
// a virtual slot (ResolvedFunction::has_static_slot, has_reflected_slot) when `own`: another library's classes keep the
// slots they were compiled with. In a library (`open`) any class that may be subclassed counts as redefined below: its consumers may.
void record_redefinitions(ResolvedInterface& iface, const std::set<std::string>& redefined, bool own, bool open);

// The reflected form of an arithmetic dunder (`__radd__` of `__add__`), or "" for any other name.
std::string reflected_dunder(const std::string& name);

// Whether a proper subclass of `ci` may declare `name`.
bool may_be_redefined_below(const ClassInterface& ci, const std::string& name);

// Whether only the dynamic class of a `ci` knows its truth value: neither `ci` nor a base declares `__bool__`, and a
// subclass may declare it, or `__len__` where they have none.
bool truth_is_dynamic(const ClassInterface& ci, const ClassLookup& lookup);

}  // namespace natpy::sema
