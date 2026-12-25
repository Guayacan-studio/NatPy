#include "liveness.h"

#include <cstdint>
#include <unordered_map>
#include <vector>

#include "cfg.h"
#include "ssa.h"

namespace natpy::analysis {

namespace {

// reach[b] = the set of blocks reachable from b along >= 1 edge (so b is in
// its own set iff b lies on a cycle). n is small (function-local), so a
// per-block BFS is fine.
std::vector<std::vector<char>> block_reachability(const FunctionCfg& cfg) {
    const uint32_t n = static_cast<uint32_t>(cfg.blocks.size());
    std::vector<std::vector<char>> reach(n, std::vector<char>(n, 0));
    std::vector<uint32_t> stack;
    for (uint32_t start = 0; start < n; ++start) {
        stack.clear();
        for (uint32_t s : cfg.blocks[start].succ) {
            if (!reach[start][s]) {
                reach[start][s] = 1;
                stack.push_back(s);
            }
        }
        while (!stack.empty()) {
            uint32_t b = stack.back();
            stack.pop_back();
            for (uint32_t s : cfg.blocks[b].succ) {
                if (!reach[start][s]) {
                    reach[start][s] = 1;
                    stack.push_back(s);
                }
            }
        }
    }
    return reach;
}

// Blocks reachable from `from` along >= 1 edge without ever entering `avoid`.
std::vector<char> reachable_avoiding(const FunctionCfg& cfg, uint32_t from, uint32_t avoid) {
    const uint32_t n = static_cast<uint32_t>(cfg.blocks.size());
    std::vector<char> seen(n, 0);
    std::vector<uint32_t> stack;
    for (uint32_t s : cfg.blocks[from].succ) {
        if (s != avoid && !seen[s]) {
            seen[s] = 1;
            stack.push_back(s);
        }
    }
    while (!stack.empty()) {
        uint32_t b = stack.back();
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
    const std::vector<std::vector<char>> reach = block_reachability(cfg);

    // Per value: which blocks contain a real (non-phi) read of it, and which
    // (pred -> phi-block) edges carry it into a phi.
    std::unordered_map<SsaValueId, std::vector<char>> use_in_block;
    std::unordered_map<SsaValueId, std::vector<std::pair<uint32_t, uint32_t>>> phi_edges;  // (pred, phiBlock)
    const uint32_t n = static_cast<uint32_t>(cfg.blocks.size());

    for (const auto& [ev, id] : ssa.read_value) {
        (void)ev;
        auto& v = use_in_block[id];
        if (v.empty()) {
            v.assign(n, 0);
        }
    }
    // Fill use_in_block from the events themselves (event -> block).
    for (uint32_t b = 0; b < n; ++b) {
        for (const Event& e : cfg.blocks[b].events) {
            if (e.kind != Event::Kind::Read) {
                continue;
            }
            auto it = ssa.read_value.find(&e);
            if (it == ssa.read_value.end()) {
                continue;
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
        for (size_t k = 0; k < val.phi_operands.size() && k < preds.size(); ++k) {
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
            const uint32_t def_block = v < ssa.values.size() ? ssa.values[v].block : b;
            const bool def_on_cycle = def_block < n && reach[def_block][def_block];
            std::vector<char> avoiding;
            if (def_on_cycle) avoiding = reachable_avoiding(cfg, b, def_block);
            auto reaches = [&](uint32_t to) -> bool { return def_on_cycle ? avoiding[to] != 0 : reach[b][to] != 0; };

            bool last = true;

            // (1) a later read of v in this same block.
            for (size_t j = i + 1; last && j < events.size(); ++j) {
                if (events[j].kind == Event::Kind::Read) {
                    auto jt = ssa.read_value.find(&events[j]);
                    if (jt != ssa.read_value.end() && jt->second == v) {
                        last = false;
                    }
                }
            }

            // (2) a reachable block that reads v (a self-reachable current
            // block counts -- a loop re-executes an earlier read).
            if (last) {
                auto uit = use_in_block.find(v);
                if (uit != use_in_block.end()) {
                    for (uint32_t b2 = 0; b2 < n && last; ++b2) {
                        if (uit->second[b2] && reaches(b2)) {
                            last = false;
                        }
                    }
                }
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
