// pattern_locals.h -- the locals that the lowering of a `match` reads its patterns through (sema/match_lowering.h).
#pragma once

#include <optional>
#include <string>

#include "../ir/typed_ir.h"
#include "../sema/match_lowering.h"
#include "queries.h"

namespace natpy::analysis {

struct PatternLocal {
    std::string name;
    const ir::TypedNode* value = nullptr;
    bool owns = true;  // false: a pointer to where the value lies (refcount-elision.md Phase 3j)
};

// The one that `n` binds, if any.
inline std::optional<PatternLocal> pattern_local(const ir::TypedNode& n) {
    const auto owns = [](const ir::TypedNode& target) { return target.annotations.storage == ir::TypedAnnotations::Storage::Owned; };
    if (n.kind == ir::TypedNodeKind::NamedExpr && sema::match_role_of(*n.ast) == sema::match_role::kPlace) {
        return PatternLocal{name_read(&n.ast->node("target")), &n.children[0], owns(n)};
    }
    if (n.kind == ir::TypedNodeKind::Assign && sema::match_role_of(*n.ast) == sema::match_role::kSubject) {
        return PatternLocal{name_read(n.children[0].ast), &n.children[1], owns(n.children[0])};
    }
    return std::nullopt;
}

}  // namespace natpy::analysis
