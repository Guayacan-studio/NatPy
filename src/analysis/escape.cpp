#include "escape.h"

#include <cstdint>
#include <unordered_map>
#include <vector>

#include "cfg.h"

namespace natpy::analysis {

EscapeResult compute_escape(const FunctionCfg& cfg, const SsaResult& ssa) {
    EscapeResult result;

    // sources_of[w] = values that flow *into* w (by renaming `w = v`, or as a
    // phi operand). BFS from the directly-escaping set over these reverse
    // edges gives the transitive escaping set.
    std::unordered_map<SsaValueId, std::vector<SsaValueId>> sources_of;
    std::vector<SsaValueId> worklist;

    auto mark = [&](SsaValueId v) {
        if (v != kNoValue && v < ssa.values.size() && result.escaping.insert(v).second) {
            worklist.push_back(v);
        }
    };

    // Phi operands: each operand flows into the phi.
    for (SsaValueId i = 0; i < ssa.values.size(); ++i) {
        const SsaValue& v = ssa.values[i];
        if (v.kind != SsaValue::Kind::Phi) {
            continue;
        }
        for (SsaValueId op : v.phi_operands) {
            sources_of[i].push_back(op);
        }
    }

    // Renaming edges + direct escapes, from the block event stream.
    for (const BasicBlock& b : cfg.blocks) {
        std::vector<SsaValueId> pending_rhs;  // AssignRHS reads awaiting their target Def
        bool saw_def = false;
        for (const Event& e : b.events) {
            if (e.kind == Event::Kind::Read) {
                auto rit = ssa.read_value.find(&e);
                const SsaValueId rv = rit == ssa.read_value.end() ? kNoValue : rit->second;
                switch (e.role) {
                    case ReadRole::AssignRHS:
                        if (saw_def) {
                            pending_rhs.clear();
                            saw_def = false;
                        }
                        pending_rhs.push_back(rv);
                        break;
                    case ReadRole::StoreRHS:
                    case ReadRole::ReturnValue:
                    case ReadRole::ContainerElement:
                    case ReadRole::ClosureCapture:
                        mark(rv);
                        pending_rhs.clear();
                        saw_def = false;
                        break;
                    case ReadRole::Plain:
                    case ReadRole::CallArg:
                    case ReadRole::MethodReceiver:
                    case ReadRole::AttrBase:
                    case ReadRole::SubscriptBase:
                    case ReadRole::IterSource:
                    case ReadRole::Identity:
                        pending_rhs.clear();
                        saw_def = false;
                        break;
                }
            } else {  // Def -- the target of the pending assignment(s)
                auto dit = ssa.def_value_id.find(&e);
                if (dit != ssa.def_value_id.end()) {
                    for (SsaValueId src : pending_rhs) {
                        if (src != kNoValue) {
                            sources_of[dit->second].push_back(src);
                        }
                    }
                }
                saw_def = true;
            }
        }
    }

    // `worklist` already holds every directly-escaping value (mark() seeded
    // it during the scan). Propagate backward over the reverse edges.
    while (!worklist.empty()) {
        SsaValueId w = worklist.back();
        worklist.pop_back();
        auto it = sources_of.find(w);
        if (it == sources_of.end()) {
            continue;
        }
        for (SsaValueId src : it->second) {
            mark(src);
        }
    }

    return result;
}

}  // namespace natpy::analysis
