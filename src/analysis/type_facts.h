// type_facts.h -- type-level predicates the refcount-elision transforms
// consult (docs/04-compiler-internals/refcount-elision.md). Shared by Phase
// 2 (the move `__del__`-ordering gate) and Phase 4 (borrowed-parameter
// eligibility).
#pragma once

#include <map>
#include <string>

#include "../sema/interface.h"
#include "../sema/types.h"

namespace natpy::analysis {

// True when destroying a value of type `id` -- or of any base, or of any
// transitively reference-reachable field -- has an *observable* effect under
// the `--no-gc` backend: it declares `__del__`, is a lock / file / other
// deterministic-cleanup type, or is backed by a hand-written C++ body. An
// unresolved or opaque type is conservatively observable. Pure memory
// reclamation (`str`, ordinary dataclasses, containers of plain values) is
// not.
//
// Phase 2 may move a value with an observable destructor only where the move
// cannot change *when* the destructor runs (a same-frame handle rename, or a
// `return` that hands ownership to the caller); everywhere else an
// observable destructor forces the copy to stay.
bool has_observable_dtor(const natpy::sema::TypeId& id,
                         const std::map<std::string, natpy::sema::ResolvedInterface>& interfaces);

}  // namespace natpy::analysis
