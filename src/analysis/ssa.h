// ssa.h -- pruned SSA over a FunctionCfg, restricted to reference values
// (Ref<T>/NullableRef<T> locals + parameters). Braun et al., "Simple and
// Efficient SSA Construction" (CC 2013): no separate dominator pass -- φs
// are placed on demand while reading, and trivial ones removed as they
// form. Only the reference names the CFG already tracks are versioned, so φ
// count stays small (refcount-elision.md).
//
// The result is what liveness and the transforms consume: every reference
// *read* is resolved to a single SSA value, and every value carries its
// single definition and its full list of use sites.
#pragma once

#include <cstdint>
#include <string>
#include <unordered_map>
#include <vector>

namespace natpy::frontend {
class AstNode;
}

namespace natpy::analysis {

struct FunctionCfg;
struct Event;

using SsaValueId = uint32_t;
constexpr SsaValueId kNoValue = UINT32_MAX;

struct SsaValue {
    enum class Kind : uint8_t { Param, Def, Phi, Undef };
    Kind kind = Kind::Undef;
    std::string var;                       // source-level name
    uint32_t block = 0;                    // defining block (Phi: the block it sits in)
    const natpy::frontend::AstNode* def_site = nullptr;   // Def: the target Name/handler node
    const natpy::frontend::AstNode* def_value = nullptr;  // Def: the bound RHS expr (may be null)
    std::vector<SsaValueId> phi_operands;  // Phi: one entry per predecessor, in cfg pred order
    std::vector<const Event*> uses;        // read events that resolve to this value
};

struct SsaResult {
    std::vector<SsaValue> values;
    // Read event  -> the value it reads.
    std::unordered_map<const Event*, SsaValueId> read_value;
    // Def event   -> the value that def creates (param entry defs excluded --
    // those have a null Event and live in `param_value`).
    std::unordered_map<const Event*, SsaValueId> def_value_id;
    // Parameter / receiver name -> its entry SSA value.
    std::unordered_map<std::string, SsaValueId> param_value;

    const SsaValue& operator[](SsaValueId id) const { return values[id]; }
};

SsaResult build_ssa(const FunctionCfg& cfg);

}  // namespace natpy::analysis
