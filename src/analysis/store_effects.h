// store_effects.h -- S5.8: which fields and module variables a call may store, and the reads that must therefore hold
// their own reference (docs/04-compiler-internals/store-effects.md).
//
// A field read (`self.part`), a chain of them (`self.a.b`) or a module-variable read (`_g`) lowers to a raw C++
// lvalue: the receiver of `self.part.m(...)` is `this->part->m(...)`, a borrowed argument is
// `this->part.operator->()`, an operator operand binds `const Ref<T>&` to the field itself. When something the same
// expression evaluates afterwards -- another argument, an operand, or the call itself -- stores that field or rebinds
// that variable, the object it held can be released while the raw pointer is still in use: a use-after-free under
// --no-gc, a collected object under the GC. CPython's bound method and evaluation stack hold a reference instead.
//
// The pass computes, per function, a summary of the stores a call may make (ResolvedFunction::store_effects,
// serialized into the interface so a library consumer has it), and marks every such read whose later evaluation may
// store into its chain (TypedAnnotations::pin_read): S6 emits it as an owning prvalue, `NatPy::rt::natpy_copy(...)`.
// A read that nothing in its expression may store keeps its raw, retain-free form -- the common case, and the hot
// path of field-heavy code. Emitted `.h`/`.cpp` stay byte-identical across the memory-model backends.
#pragma once

#include <map>
#include <string>
#include <vector>

#include "../ir/typed_ir.h"
#include "../sema/interface.h"

namespace natpy::cli {
struct Config;
}

namespace natpy::analysis {

// `waves` is the import graph's topological order; every module a module of `typed_modules` imports is already
// final in `interfaces`.
void run_store_effects(std::map<std::string, ir::TypedModule>& typed_modules,
                       std::map<std::string, sema::ResolvedInterface>& interfaces,
                       const std::vector<std::vector<std::string>>& waves, const cli::Config& config);

}  // namespace natpy::analysis
