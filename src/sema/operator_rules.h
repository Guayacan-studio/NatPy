// operator_rules.h -- how an operator computes, decided once from its operands' types: the checker records it, the
// analyses judge it and S6 spells it (docs/04-compiler-internals/operator-ir.md).
#pragma once

#include <functional>
#include <optional>
#include <string>
#include <utility>

#include "../ir/typed_ir.h"
#include "interface.h"

namespace natpy::sema {

// What the types of an operator's operands are asked: their classes, and the declaration of a type parameter in scope.
struct OperatorScope {
    ClassLookup find_class;
    std::function<const ResolvedTypeParam*(const std::string&)> find_type_param;
};

// The dunder of the binary operator `op`, or of `DivMod`, and its reflected one.
std::pair<std::string, std::string> dunder_names_for_binop(const std::string& op);

// Whether the non-nullable integer `type`, a Python `int` or a native one but never a `bool`, is signed; nullopt for any
// other type.
std::optional<bool> integer_signedness(const std::optional<ResolvedType>& type);

// How `l <op> r` computes, `op` a BinOp's kind or `DivMod`, and `result` its type. `a` says what the checker resolved: a
// format, or the dunder of a class.
natpy::ir::Arithmetic binary_arithmetic(const std::string& op, const std::optional<ResolvedType>& l,
                                        const std::optional<ResolvedType>& r, const std::optional<ResolvedType>& result,
                                        const natpy::ir::TypedAnnotations& a, const OperatorScope& scope);

// How `-x`, `+x` or `~x` computes.
natpy::ir::Arithmetic unary_arithmetic(const std::string& op, const std::optional<ResolvedType>& operand,
                                       const std::optional<ResolvedType>& result, const natpy::ir::TypedAnnotations& a);

// How `needle in container` looks for it.
natpy::ir::Membership membership_in(const std::optional<ResolvedType>& needle, const std::optional<ResolvedType>& container,
                                    const OperatorScope& scope);

// Gives `pair`, the comparison `l <op> r` no class, container or common class decided, the rule of its operands' types.
void settle_compare_pair(natpy::ir::TypedAnnotations::ComparePair& pair, const std::string& op,
                         const natpy::ir::TypedNode& l, const natpy::ir::TypedNode& r, const OperatorScope& scope);

}  // namespace natpy::sema
