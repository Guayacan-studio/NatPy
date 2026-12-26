#include "liveness.h"

#include <cstdint>
#include <unordered_map>
#include <vector>

#include "cfg.h"
#include "ssa.h"

namespace natpy::analysis {

namespace {

constexpr uint32_t kNoBlock = UINT32_MAX;

// The blocks reachable from `from` along >= 1 edge (so `from` itself iff it lies on a cycle), without ever entering
// `avoid`.
std::vector<char> reachable(const FunctionCfg& cfg, uint32_t from, uint32_t avoid = kNoBlock) {
    std::vector<char> seen(cfg.blocks.size(), 0);
    std::vector<uint32_t> stack{from};
    while (!stack.empty()) {
        const uint32_t b = stack.back();
        stack.pop_back();
        for (uint32_t s : cfg.blocks[b].succ) {
            if (s != avoid && !seen[s]) {
                seen[s] = 1;
                stack.push_back(s);
            }
        }
    }
    return seen;
}

}  // namespace

LivenessResult compute_liveness(const FunctionCfg& cfg, const SsaResult& ssa) {
    LivenessResult result;
    const uint32_t n = static_cast<uint32_t>(cfg.blocks.size());
    // n is small (function-local), so a search per block is fine.
    std::vector<std::vector<char>> reach;
    for (uint32_t b = 0; b < n; ++b) reach.push_back(reachable(cfg, b));

    // Per value: which blocks contain a real (non-phi) read of it, and which
    // (pred -> phi-block) edges carry it into a phi.
    std::unordered_map<SsaValueId, std::vector<char>> use_in_block;
    std::unordered_map<SsaValueId, std::vector<std::pair<uint32_t, uint32_t>>> phi_edges;  // (pred, phiBlock)

    for (uint32_t b = 0; b < n; ++b) {
        for (const Event& e : cfg.blocks[b].events) {
            if (e.kind != Event::Kind::Read) {
                continue;
            }
            auto it = ssa.read_value.find(&e);
            if (it == ssa.read_value.end()) {
                continue;  // a read in a block that nothing reaches
            }
            auto& v = use_in_block[it->second];
            if (v.empty()) {
                v.assign(n, 0);
            }
            v[b] = 1;
        }
    }
    for (SsaValueId i = 0; i < ssa.values.size(); ++i) {
        const SsaValue& val = ssa.values[i];
        if (val.kind != SsaValue::Kind::Phi) {
            continue;
        }
        const std::vector<uint32_t>& preds = cfg.blocks[val.block].pred;
        for (size_t k = 0; k < val.phi_operands.size(); ++k) {
            phi_edges[val.phi_operands[k]].push_back({preds[k], val.block});
        }
    }

    for (uint32_t b = 0; b < n; ++b) {
        const std::vector<Event>& events = cfg.blocks[b].events;
        for (size_t i = 0; i < events.size(); ++i) {
            const Event& e = events[i];
            if (e.kind != Event::Kind::Read) {
                continue;
            }
            auto rit = ssa.read_value.find(&e);
            if (rit == ssa.read_value.end()) {
                continue;
            }
            const SsaValueId v = rit->second;

            // Re-entering the value's own defining block starts a new dynamic
            // instance of it (a loop body redefines its locals before reading
            // them again), so only blocks reachable without passing back through
            // that block can still read *this* instance. A value defined in a
            // block that lies on no cycle keeps the plain reachability.
            const uint32_t def_block = ssa.values.at(v).block;
            const bool def_on_cycle = reach[def_block][def_block];
            std::vector<char> avoiding;
            if (def_on_cycle) avoiding = reachable(cfg, b, def_block);
            auto reaches = [&](uint32_t to) -> bool { return def_on_cycle ? avoiding[to] != 0 : reach[b][to] != 0; };

            bool last = true;

            // (1) a later read of v in this same block.
            for (size_t j = i + 1; last && j < events.size(); ++j) {
                if (events[j].kind == Event::Kind::Read && ssa.read_value.at(&events[j]) == v) last = false;
            }

            // (2) a reachable block that reads v (a self-reachable current
            // block counts -- a loop re-executes an earlier read).
            const std::vector<char>& uses = use_in_block.at(v);
            for (uint32_t b2 = 0; b2 < n && last; ++b2) {
                if (uses[b2] && reaches(b2)) last = false;
            }

            // (3) a phi downstream (or on a back edge) that consumes v: the
            // operand use happens on the edge pred -> phiBlock, so it is
            // "after" this read when pred == b or pred is reachable from b.
            if (last) {
                auto pit = phi_edges.find(v);
                if (pit != phi_edges.end()) {
                    for (const auto& [pred, phi_block] : pit->second) {
                        (void)phi_block;
                        if (pred == b || reaches(pred)) {
                            last = false;
                            break;
                        }
                    }
                }
            }

            if (last) {
                result.true_last_use.insert(&e);
            }
        }
    }

    return result;
}

}  // namespace natpy::analysis
