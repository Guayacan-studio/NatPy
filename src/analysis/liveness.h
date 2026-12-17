// liveness.h -- true-last-use identification over the pruned SSA
// (refcount-elision.md, "Liveness / last use").
//
// A read of a reference value is a *true last use* when that value is dead
// on every path leaving the read -- no later read in the same block, no
// reachable block that reads it, and no phi downstream (or on a back edge)
// that consumes it. With single-def SSA this is a direct reachability query;
// no iterative dataflow fixpoint is needed.
//
// Phase 2 attaches `std::move` exactly at these points; Phase 3/4 use the
// same "does this value's live range leave here" question for cursors and
// borrowed parameters.
#pragma once

#include <unordered_set>

namespace natpy::analysis {

struct FunctionCfg;
struct SsaResult;
struct Event;

struct LivenessResult {
    // Read events (Event*) that are a true last use of their SSA value.
    std::unordered_set<const Event*> true_last_use;

    bool is_true_last_use(const Event* read_event) const {
        return true_last_use.count(read_event) != 0;
    }
};

LivenessResult compute_liveness(const FunctionCfg& cfg, const SsaResult& ssa);

}  // namespace natpy::analysis
