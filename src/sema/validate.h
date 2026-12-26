// validate.h -- S4's structural (declaration-level) validation rules, from
// modules.md §5 and functions-and-calls.md §1-2. Body-level checks (call
// binding, operator resolution, ...) belong to S5 and are out of scope here
// (pipeline.md "S4 -- Interface resolution" / "Work -- validation").
#pragma once

#include <map>
#include <string>

#include "../diagnostics/diagnostic.h"
#include "../frontend/outline.h"
#include "interface.h"
#include "types.h"

namespace natpy::sema {

// Runs the structural rules that need no resolved class over `outline`'s declarations, appending a Stage::Resolve
// diagnostic for each violation: enum declarations and `Enum` parameters, value-type properties and constructors, `Final`
// fields, parameter annotations and `None` defaults (functions-and-calls.md §1-2), names C++ reserves. `resolver` is the one
// interface.cpp's resolve_interface() built over `outline`.
void validate_module(const natpy::frontend::ModuleOutline& outline, TypeResolver& resolver,
                     natpy::diagnostics::DiagnosticSink& diagnostics);

// `@dataclass` declaration rules that CPython enforces when the class is created
// (classes-inheritance.md §5a, dataclasses.md §6), checked over `own` -- this module's fully
// resolved interface -- once validate_module has run:
//   - `unsafe_hash=True` with an own `__hash__`, and `order=True` with an own
//     `__lt__`/`__le__`/`__gt__`/`__ge__` (TypeError: cannot overwrite the synthesized one);
//   - `order=True` with `eq=False` (ValueError);
//   - `field(...)`: keyword arguments only, only default/default_factory/compare/hash/repr,
//     not both default and default_factory, a class/function/lambda factory, and only on a
//     `@dataclass` field;
//   - a mutable default (a list/dict/set, or an instance of an unhashable dataclass) --
//     ValueError, `default_factory` is the way to spell a fresh one per instance;
//   - a field without a default after one with a default, inherited fields included
//     (TypeError: non-default argument follows default argument);
//   - a call inside any default value (a parameter's or a field's) whose arguments cannot be
//     bound to the callee's parameters there (functions-and-calls.md §2).
void validate_dataclasses(const natpy::frontend::ModuleOutline& outline, const ResolvedInterface& own,
                          const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                          natpy::diagnostics::DiagnosticSink& diagnostics);

// Whether `super().__init__(...)` in a method of `ci` runs `object.__init__`, which does nothing. A base `lookup` does not
// know is an exception class of the runtime, which has a constructor.
bool super_init_is_object_init(const ClassInterface& ci, const ClassLookup& lookup);

// The rules on a class and its bases (modules.md §5, classes-inheritance.md), checked on the resolved bases of `own`'s
// classes (any base spelling, implicit builtins and --lib bundles included): a base is a class and not @final, no override
// of a @final method, value types inherit from value types only and override nothing, `noexcept` slots, static against
// instance methods, `object.__init__`'s arguments, the iterator protocol.
void check_final_inheritance(const natpy::frontend::ModuleOutline& outline, const ResolvedInterface& own,
                             const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                             natpy::diagnostics::DiagnosticSink& diagnostics);

// One message for each generic class `id` names without its type arguments: C++ has no type for a bare `list`.
std::vector<std::string> missing_type_arguments(const TypeId& id, const ClassLookup& lookup);

// A generic class named without its type arguments in a signature, a field, a base or a type parameter's default.
void check_type_arguments(const ResolvedInterface& own, const std::map<std::string, ResolvedInterface>& imports,
                          natpy::diagnostics::DiagnosticSink& diagnostics);

// `@__inline__` (cpp-glue.md): the function or method is defined in the module's header, so it must be a plain
// non-generic function with a body the header can spell. Rejected: a decorated, memoized (`lru_cache`), generator,
// overloaded, abstract or enum-member definition, a value type's constructor and destructor.
void check_inline_members(const natpy::frontend::ModuleOutline& outline, const ResolvedInterface& own,
                          natpy::diagnostics::DiagnosticSink& diagnostics);

}  // namespace natpy::sema
