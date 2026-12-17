#include "ssa.h"

#include <algorithm>
#include <unordered_set>
#include <vector>

#include "cfg.h"

namespace natpy::analysis {

namespace {

using natpy::frontend::AstNode;

class SsaBuilder {
public:
    explicit SsaBuilder(const FunctionCfg& cfg) : cfg_(cfg) {}

    SsaResult build() {
        const size_t n = cfg_.blocks.size();
        sealed_.assign(n, false);
        undef_ = new_value(SsaValue::Kind::Undef, "", 0);
        // Parameter values are created lazily from their entry Def events
        // (Event with a null `site`) in process_block -- no pre-loop, so a
        // param name has exactly one definition.

        std::vector<uint32_t> rpo = reverse_postorder();
        std::unordered_set<uint32_t> in_rpo(rpo.begin(), rpo.end());
        std::vector<bool> processed(n, false);

        for (uint32_t b : rpo) {
            bool all_preds_done = true;
            for (uint32_t p : cfg_.blocks[b].pred) {
                if (!processed[p]) {
                    all_preds_done = false;
                    break;
                }
            }
            if (all_preds_done) {
                seal_block(b);
            }
            process_block(b);
            processed[b] = true;
        }
        // Loop headers left unsealed above (an unprocessed back-edge pred):
        // by now every block's currentDef is populated, so their incomplete
        // phis can be completed.
        for (uint32_t b : rpo) {
            if (!sealed_[b]) {
                seal_block(b);
            }
        }
        (void)in_rpo;

        finalize_aliases();
        return std::move(result_);
    }

private:
    const FunctionCfg& cfg_;
    SsaResult result_;
    std::vector<bool> sealed_;
    SsaValueId undef_ = kNoValue;

    // var -> (block -> value)
    std::unordered_map<std::string, std::unordered_map<uint32_t, SsaValueId>> current_def_;
    // block -> (var -> incomplete phi value)
    std::unordered_map<uint32_t, std::unordered_map<std::string, SsaValueId>> incomplete_phis_;
    // value -> phi values that reference it as an operand
    std::unordered_map<SsaValueId, std::vector<SsaValueId>> users_;
    // collapsed trivial phi -> the value it became
    std::unordered_map<SsaValueId, SsaValueId> alias_;

    std::vector<SsaValue>& values() { return result_.values; }

    SsaValueId new_value(SsaValue::Kind k, const std::string& var, uint32_t block) {
        SsaValue v;
        v.kind = k;
        v.var = var;
        v.block = block;
        result_.values.push_back(std::move(v));
        return static_cast<SsaValueId>(result_.values.size() - 1);
    }

    void write_var(const std::string& var, uint32_t block, SsaValueId val) {
        current_def_[var][block] = val;
    }

    SsaValueId read_var(const std::string& var, uint32_t block) {
        auto vit = current_def_.find(var);
        if (vit != current_def_.end()) {
            auto bit = vit->second.find(block);
            if (bit != vit->second.end()) {
                return bit->second;
            }
        }
        return read_var_recursive(var, block);
    }

    SsaValueId read_var_recursive(const std::string& var, uint32_t block) {
        SsaValueId val;
        if (!sealed_[block]) {
            val = new_value(SsaValue::Kind::Phi, var, block);
            incomplete_phis_[block][var] = val;
        } else if (cfg_.blocks[block].pred.size() == 1) {
            val = read_var(var, cfg_.blocks[block].pred[0]);
        } else if (cfg_.blocks[block].pred.empty()) {
            val = undef_;
        } else {
            val = new_value(SsaValue::Kind::Phi, var, block);
            write_var(var, block, val);  // break cycles
            val = add_phi_operands(var, val);
        }
        write_var(var, block, val);
        return val;
    }

    SsaValueId add_phi_operands(const std::string& var, SsaValueId phi) {
        const uint32_t phi_block = values()[phi].block;
        for (uint32_t pred : cfg_.blocks[phi_block].pred) {
            SsaValueId op = read_var(var, pred);
            values()[phi].phi_operands.push_back(op);
            users_[op].push_back(phi);
        }
        return try_remove_trivial_phi(phi);
    }

    SsaValueId try_remove_trivial_phi(SsaValueId phi) {
        SsaValueId same = kNoValue;
        for (SsaValueId op : values()[phi].phi_operands) {
            if (op == same || op == phi) {
                continue;  // duplicate operand or self-reference
            }
            if (same != kNoValue) {
                return phi;  // at least two distinct operands -- not trivial
            }
            same = op;
        }
        if (same == kNoValue) {
            same = undef_;
        }
        alias_[phi] = same;

        std::vector<SsaValueId> phi_users = users_[phi];
        for (SsaValueId u : phi_users) {
            if (u == phi) {
                continue;
            }
            for (SsaValueId& op : values()[u].phi_operands) {
                if (op == phi) {
                    op = same;
                }
            }
            users_[same].push_back(u);
        }
        for (SsaValueId u : phi_users) {
            if (u != phi && values()[u].kind == SsaValue::Kind::Phi && alias_.find(u) == alias_.end()) {
                try_remove_trivial_phi(u);
            }
        }
        return same;
    }

    void seal_block(uint32_t block) {
        if (sealed_[block]) {
            return;
        }
        auto it = incomplete_phis_.find(block);
        if (it != incomplete_phis_.end()) {
            // Copy: add_phi_operands can recurse and mutate the map.
            std::vector<std::pair<std::string, SsaValueId>> pending(it->second.begin(), it->second.end());
            for (const auto& [var, phi] : pending) {
                add_phi_operands(var, phi);
            }
            incomplete_phis_.erase(block);
        }
        sealed_[block] = true;
    }

    void process_block(uint32_t b) {
        for (const Event& e : cfg_.blocks[b].events) {
            if (e.kind == Event::Kind::Read) {
                SsaValueId id = read_var(e.var, b);
                result_.read_value[&e] = id;
            } else {
                const bool is_param_entry_def = e.site == nullptr && b == cfg_.entry;
                SsaValueId id = new_value(is_param_entry_def ? SsaValue::Kind::Param : SsaValue::Kind::Def,
                                          e.var, b);
                values()[id].def_site = e.site;
                values()[id].def_value = e.def_value;
                write_var(e.var, b, id);
                result_.def_value_id[&e] = id;
                if (is_param_entry_def) {
                    result_.param_value[e.var] = id;
                }
            }
        }
    }

    SsaValueId resolve(SsaValueId id) const {
        while (true) {
            auto it = alias_.find(id);
            if (it == alias_.end()) {
                return id;
            }
            id = it->second;
        }
    }

    void finalize_aliases() {
        // A collapsed trivial phi is now equivalent to another value;
        // neutralize it so consumers (and the dump) skip it.
        for (const auto& [phi, target] : alias_) {
            (void)target;
            result_.values[phi].kind = SsaValue::Kind::Undef;
            result_.values[phi].phi_operands.clear();
        }
        for (auto& [ev, id] : result_.read_value) {
            id = resolve(id);
        }
        for (auto& [ev, id] : result_.def_value_id) {
            id = resolve(id);
        }
        for (auto& [name, id] : result_.param_value) {
            id = resolve(id);
        }
        for (SsaValue& v : result_.values) {
            for (SsaValueId& op : v.phi_operands) {
                op = resolve(op);
            }
        }
        // Rebuild use lists on the resolved values.
        for (SsaValue& v : result_.values) {
            v.uses.clear();
        }
        for (const auto& [ev, id] : result_.read_value) {
            if (id < result_.values.size()) {
                result_.values[id].uses.push_back(ev);
            }
        }
    }

    std::vector<uint32_t> reverse_postorder() const {
        std::vector<uint32_t> post;
        std::vector<bool> visited(cfg_.blocks.size(), false);
        std::vector<std::pair<uint32_t, size_t>> stack;
        stack.push_back({cfg_.entry, 0});
        visited[cfg_.entry] = true;
        while (!stack.empty()) {
            auto& [b, i] = stack.back();
            if (i < cfg_.blocks[b].succ.size()) {
                uint32_t s = cfg_.blocks[b].succ[i];
                ++i;
                if (!visited[s]) {
                    visited[s] = true;
                    stack.push_back({s, 0});
                }
            } else {
                post.push_back(b);
                stack.pop_back();
            }
        }
        std::reverse(post.begin(), post.end());
        return post;
    }
};

}  // namespace

SsaResult build_ssa(const FunctionCfg& cfg) {
    return SsaBuilder(cfg).build();
}

}  // namespace natpy::analysis
