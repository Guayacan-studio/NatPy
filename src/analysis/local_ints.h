// local_ints.h -- S5.10: what the `int` locals of a function can hold at each read (docs/04-compiler-internals/
// operator-ir.md §4), so that S6b writes `a + b` for a sum that provably fits in 64 bits (codegen/int_range.h).
//
// A forward interval analysis over the structured AST of each body, as definite_assign.h is: a loop's body is walked
// until what it starts from no longer grows, a bound that keeps moving is given up and looked for once more in what the
// body makes of that, and a comparison narrows its operands on each of its outcomes. Code whose moment is not known -- a closure, a generator expression -- sees every
// value a captured local ever gets. A name that anything else may store (glue, its address, a walrus in a
// comprehension) is left alone, and so holds any value.
#pragma once

#include <map>
#include <string>

#include "../frontend/outline.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"

namespace natpy::analysis {

// Sets TypedAnnotations::int_values throughout `module`. Every module it imports has its `final_ints`, and so has it.
void run_local_ints(ir::TypedModule& module, const frontend::ModuleOutline& outline,
                    const std::map<std::string, sema::ResolvedInterface>& interfaces);

}  // namespace natpy::analysis
