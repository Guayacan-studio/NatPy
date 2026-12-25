// noexcept_inference.h -- S5.7: which functions cannot exit through an exception
// (docs/04-compiler-internals/noexcept-inference.md). Runs in the driver after S5.4b, over every module's Typed
// IR plus the whole build's ResolvedInterfaces, in import-wave order.
//
// It records per-function facts on the interfaces (ResolvedFunction::nothrow, gen_body_nothrow,
// defaults_nothrow, noexcept_inferred; ClassInterface::field_defaults_nothrow), stamps
// TypedAnnotations::may_throw on each classified node for S5.5's exception edges, and enforces the
// noexcept-by-default getter contract (classes-inheritance.md §7), whose violations are its only diagnostics.
// Emitted `.h`/`.cpp` stay byte-identical across the memory-model backends: allocation failure is fatal
// everywhere, so it is never a throw source.
#pragma once

#include <algorithm>
#include <map>
#include <string>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"

namespace natpy::cli {
struct Config;
}

namespace natpy::analysis {

// A body of nothing but `...`, `pass` and constants such as a docstring: a protocol's or an abstract method's.
inline bool is_stub_body(const ir::TypedNode& block) {
    return std::all_of(block.children.begin(), block.children.end(), [](const ir::TypedNode& stmt) {
        return stmt.kind == ir::TypedNodeKind::Pass ||
               (stmt.kind == ir::TypedNodeKind::ExprStmt && stmt.children[0].kind == ir::TypedNodeKind::Constant);
    });
}
// Whether that body raises NotImplementedError: a function that returns a value has none to return at its end.
inline bool stub_body_raises(const sema::ResolvedFunction& rf, const ir::TypedNode& block) {
    return !rf.returns_none && !rf.is_generator && is_stub_body(block);
}

// `waves` is the import graph's topological order; a module of `typed_modules` reads every module it imports
// from `interfaces`, already final. Returns false when it reported an error.
bool run_noexcept_inference(std::map<std::string, ir::TypedModule>& typed_modules,
                            std::map<std::string, sema::ResolvedInterface>& interfaces,
                            const std::vector<std::vector<std::string>>& waves, const cli::Config& config,
                            diagnostics::DiagnosticSink& diagnostics);

}  // namespace natpy::analysis
