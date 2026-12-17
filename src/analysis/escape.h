// escape.h -- intraprocedural escape analysis over the pruned SSA
// (refcount-elision.md, "Escape helper"). Shared by Phase 2 (the move
// escape guard), Phase 3 (cursor eligibility) and Phase 4 (borrowed
// parameters).
//
// An SSA value *escapes* when it -- or a value it flows into by renaming
// (`w = v`), upcast, or a phi merge -- reaches a position that keeps the
// pointee alive past this stack frame: a store through `obj.f =` / `a[i] =`,
// a container-literal element or `append`/`add`/... argument, a `return`, or
// a by-value closure capture. A plain call argument is NOT an escape here;
// Phase 4 decides that per callee.
#pragma once

#include <unordered_set>

#include "ssa.h"

namespace natpy::analysis {

struct FunctionCfg;

struct EscapeResult {
    std::unordered_set<SsaValueId> escaping;

    bool escapes(SsaValueId v) const { return escaping.count(v) != 0; }
};

EscapeResult compute_escape(const FunctionCfg& cfg, const SsaResult& ssa);

}  // namespace natpy::analysis
