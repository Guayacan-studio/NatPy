// shape_verify.h -- checks that each node of the typed IR has the children its kind promises (typed_ir.h,
// TypedNodeKind), so the passes and codegen that follow read them by position.
#pragma once

#include "../ir/typed_ir.h"

namespace natpy::analysis {

// Throws std::logic_error at the first node of `module` without its syntax or with a number of children that its kind
// never has: a bug of the checker. Before every other pass over the typed IR, on every run.
void verify_shape(const natpy::ir::TypedModule& module);

}  // namespace natpy::analysis
