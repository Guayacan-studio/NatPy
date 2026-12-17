// header_deps.h -- which imported modules a generated header must `#include` completely and which it can merely
// forward-declare (docs/04-compiler-internals/modules.md §1, pipeline.md §7), and which headers a generated `.cpp`
// needs on top of its own.
//
// Without this every generated `<module>.h` included the COMPLETE header of every module it imports, so a private
// field edit in one module recompiled every transitive includer. A `Ref<T>` copy or destructor calls through `T`'s
// virtual `object` base, so `T` has to be complete wherever one is instantiated; a forward declaration is therefore
// only valid when nothing in the header instantiates a `Ref<T>` of the imported class, which is a property of the
// header's shape, not of the class:
//
//   * a class whose field is `Ref<T>`/`NullableRef<T>` of a forward-declared `T` gets its trivial constructor and its
//     destructor out of line (declared in the header, defined in the module's `.cpp`, where `T` is complete);
//   * every other mention of `T` in the header is a function/method declaration or a module-variable `extern`,
//     which declare a `Ref<T>` without instantiating one;
//   * anything else -- a base class, a generic argument, a default argument, a generic or `@__inline__` body, a value
//     type, enum or dataclass member -- keeps the whole header included, exactly as before.
//
// The decision is made twice. `plan_header_deps` decides structurally, from the module's interface, before any text
// is emitted (it also names the classes that need the out-of-line constructor). `finalize_header_includes` then
// audits the emitted header text and demotes any module with a mention it cannot prove declaration-only, so a
// structural blind spot costs an include, never a compile error.
#pragma once

#include <map>
#include <set>
#include <string>
#include <vector>

#include "../frontend/outline.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"

namespace natpy::codegen {

struct HeaderDepsPlan {
    // False under `-fno-forward-decl-imports`: every direct import is included, nothing is forward-declared and no
    // class gets an out-of-line constructor, byte-identical to the compiler before this feature.
    bool enabled = false;
    // Declaring module -> classes of it the header may forward-declare. A module absent here (or in `forced_full`)
    // is included completely if the header mentions it at all.
    std::map<std::string, std::set<std::string>> candidates;
    // Modules the header needs complete: a mention the structural walk cannot prove declaration-only, plus the type
    // closure of every body the header itself emits.
    std::set<std::string> forced_full;
    // Own classes whose constructor and destructor are declared in the header and defined in the `.cpp`: those with
    // a field of a candidate class.
    std::set<std::string> out_of_line;
    // Filled in by the emitter: the classes it really gave the out-of-line pair. A forward declaration is only sound
    // if it covers every class of `out_of_line`.
    std::set<std::string> out_of_line_emitted;
};

HeaderDepsPlan plan_header_deps(const natpy::sema::ResolvedInterface& iface, const natpy::frontend::ModuleOutline& outline,
                                 const natpy::ir::TypedModule& typed,
                                 const std::map<std::string, natpy::sema::ResolvedInterface>& all_interfaces,
                                 bool enabled);

struct HeaderIncludes {
    std::vector<std::string> full_modules;                          // `#include`d, in emission order
    std::map<std::string, std::set<std::string>> forward_declared;  // declaring module -> classes
};

// Audits `header_body` (the emitted text, includes not yet written) against `plan`.
HeaderIncludes finalize_header_includes(const HeaderDepsPlan& plan, const std::string& header_body,
                                         const natpy::sema::ResolvedInterface& iface,
                                         const natpy::frontend::ModuleOutline& outline,
                                         const std::map<std::string, natpy::sema::ResolvedInterface>& all_interfaces);

// The `#include` lines and forward declarations the header opens with.
std::string render_header_includes(const HeaderIncludes& includes);

// The modules a module's `.cpp` includes after its own header: every direct import (their `__natpy_init_module__`
// calls), the type closure of its typed IR and of its own classes' and functions' signatures, and every module whose
// namespace the emitted `source_body` spells. Sorted.
std::vector<std::string> plan_source_includes(const natpy::ir::TypedModule& typed,
                                               const natpy::sema::ResolvedInterface& iface,
                                               const natpy::frontend::ModuleOutline& outline,
                                               const std::map<std::string, natpy::sema::ResolvedInterface>& all_interfaces,
                                               const std::string& source_body, bool enabled);

std::string render_source_includes(const std::vector<std::string>& modules);

}  // namespace natpy::codegen
