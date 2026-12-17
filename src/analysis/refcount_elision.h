// refcount_elision.h -- S5.5: the ownership/borrow analysis + lowering pass
// (docs/04-compiler-internals/refcount-elision.md). Runs in the driver
// between S5 (body check + lowering) and S6 (emit), over every module's
// Typed IR plus the whole build's ResolvedInterfaces.
//
// What it does, across its phases:
//   - Phase 2: mark the true last use of an owned Ref/NullableRef value
//     feeding an ownership sink with TypedAnnotations::consume = Move, so
//     S6b emits `std::move(...)` instead of a copy.
//   - Phase 3: mark a local that only aliases a longer-lived value and
//     never escapes with TypedAnnotations::storage = Borrow, so S6b emits a
//     bare `T&`/`T*` alias (no handle, no retain, no release).
//   - Phase 4: set ParamOwnership::Borrowed on every reference parameter a
//     callee only reads, so its C++ signature becomes `T&`/`T*` and callers
//     stop copying into it.
//
// The emitted `.h`/`.cpp` stay byte-identical across the two memory-model
// backends; soundness is judged at the strict `--no-gc` bar. A no-op when
// `-fno-refcount-opt` is passed. Never throws -- any function it cannot
// analyze is left exactly as S5 produced it (the same "never crash" bar S5
// itself holds to).
#pragma once

#include <map>
#include <set>
#include <string>

#include "../ir/typed_ir.h"
#include "../sema/interface.h"

namespace natpy::cli {
struct Config;
}

namespace natpy::analysis {

// The functions whose address a module takes (a method as a bound-method value, `module::Cls.m`; a free function
// named without a call, by bare name): their reference parameters stay owning everywhere in the build, because the
// stored callable expects that signature.
struct AddressTaken {
    std::set<std::string> methods;
    std::set<std::string> free_functions;
    bool operator==(const AddressTaken&) const = default;
};
AddressTaken collect_address_taken(const natpy::ir::TypedModule& module);

// Analyzes `typed_modules`. `address_taken` is the whole build's (default: collected from `typed_modules`, which is
// then the whole build). A call into a module of `settled_modules` -- a module whose interface is final and not
// re-analyzed, an incremental build's reused one -- reads the callee's recorded ParamOwnership instead of treating it
// as opaque, which is what analyzing it together with the rest would have concluded.
void run_refcount_elision(std::map<std::string, natpy::ir::TypedModule>& typed_modules,
                          std::map<std::string, natpy::sema::ResolvedInterface>& interfaces,
                          const natpy::cli::Config& config, const AddressTaken* address_taken = nullptr,
                          const std::set<std::string>* settled_modules = nullptr);

}  // namespace natpy::analysis
