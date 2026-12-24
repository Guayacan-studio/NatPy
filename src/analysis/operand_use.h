// operand_use.h -- S5.9: what each expression does with the value of its operands, and which closures read their
// receiver (docs/04-compiler-internals/ownership-ir.md §3). S6 picks the form of a temporary from it, and spells the
// capture of a closure, before it writes the expression.
#pragma once

#include <map>
#include <string>

#include "../ir/typed_ir.h"
#include "../sema/interface.h"

namespace natpy::analysis {

// Sets TypedAnnotations::use, closure_reads_self and Consume::Return over `module`. After S5.5 and S5.8, whose
// ParamOwnership and moves it reads. Always on: the facts describe the lowering, not the program.
void run_operand_use(natpy::ir::TypedModule& module,
                     const std::map<std::string, natpy::sema::ResolvedInterface>& interfaces);

// Whether a value of type `t` is a handle to an object: what a pointer can stand for, and what a move empties.
bool is_handle_type(const natpy::sema::ResolvedType& t);

}  // namespace natpy::analysis
