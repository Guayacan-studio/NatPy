#include "operator_rules.h"

#include <algorithm>
#include <set>

#include "../analysis/queries.h"

namespace natpy::sema {
namespace {

using natpy::analysis::is_builtin;
using natpy::analysis::is_core_type;
using natpy::analysis::is_none;
using natpy::analysis::is_nullable;
using natpy::analysis::is_type_param;
using natpy::frontend::is_none_literal;
using natpy::analysis::is_value;
using natpy::ir::Arithmetic;
using natpy::ir::Membership;
using natpy::ir::TypedAnnotations;
using natpy::ir::TypedNode;
using ComparePair = TypedAnnotations::ComparePair;
using Type = std::optional<ResolvedType>;

bool one_of(const std::string& op, std::initializer_list<const char*> ops) {
    return std::any_of(ops.begin(), ops.end(), [&](const char* o) { return op == o; });
}

std::string native_cpp(const Type& t) {
    const NativeTypeInfo* native = t.has_value() ? find_native_scalar(t->id) : nullptr;
    return native != nullptr ? native->cpp_type : "";
}

// A Python number, never None, of one of the types `names`.
bool is_python_number(const Type& t, std::initializer_list<std::string_view> names) {
    return is_value(t) && !t->nullable && !t->is_native_cpp && is_builtin(t, names);
}

// The enum the values of `t` are members of.
EnumKind enum_kind(const Type& t, const OperatorScope& scope) {
    if (!t.has_value()) return EnumKind::None;
    if (t->is_type_param) {
        const ResolvedTypeParam* param = scope.find_type_param(t->id.name);
        return param != nullptr ? enum_bound_of(*param).value_or(EnumKind::None) : EnumKind::None;
    }
    if (is_core_type(t->id, "IntEnum")) return EnumKind::IntEnum;
    if (is_core_type(t->id, "StrEnum")) return EnumKind::StrEnum;
    const ClassInterface* ci = t->is_generator ? nullptr : scope.find_class(t->id);
    return ci != nullptr ? ci->enum_kind : EnumKind::None;
}

// An `int64_t` that arithmetic reads as a Python `int`: an IntEnum's member is one too.
bool computes_as_int(const Type& t, const OperatorScope& scope) {
    if (is_python_number(t, {"int", "bool"})) return true;
    return t.has_value() && !t->is_type_param && !is_core_type(t->id, "IntEnum") && enum_kind(t, scope) == EnumKind::IntEnum;
}

bool declares(const ClassInterface& ci, const std::string& name, const ClassLookup& find_class) {
    if (std::any_of(ci.methods.begin(), ci.methods.end(), [&](const ResolvedFunction& m) { return m.name == name; })) return true;
    return std::any_of(ci.bases.begin(), ci.bases.end(), [&](const ResolvedBase& b) {
        const ClassInterface* base = find_class(b.id);
        return base != nullptr && declares(*base, name, find_class);
    });
}

const ClassInterface* bound_class(const Type& t, const OperatorScope& scope) {
    const ResolvedTypeParam* param = is_type_param(t) ? scope.find_type_param(t->id.name) : nullptr;
    return param != nullptr && param->bound.has_value() && !enum_bound_of(*param).has_value()
               ? scope.find_class(param->bound->id)
               : nullptr;
}

bool is_equality(const std::string& op) { return op == "Eq" || op == "NotEq"; }

// A comparison of two fixed tuples of one type is std::tuple's own where no slot can tell an item from an equal one.
bool slots_tell(const TypeId& tuple) {
    return std::any_of(tuple.args.begin(), tuple.args.end(), [](const TypeId& slot) {
        // A None's slot is an `object | None` in C++.
        const bool plain = slot.module.empty() && slot.args.empty() && slot.name != "object" && slot.name != "None";
        const bool text = slot.module == "builtins" && slot.name == "str";
        return slot.is_type_param || (!plain && !text);
    });
}

// What `x is None` answers for the operand `n`, as its storage holds it: narrowing does not hide a None from the test.
void settle_none_test(ComparePair& pair, const TypedNode& n) {
    using NoneAnswer = ComparePair::NoneAnswer;
    pair.rule = ComparePair::Rule::NoneTest;
    const Type& t = n.annotations.narrowed_from.has_value() ? n.annotations.narrowed_from : n.type;
    const bool open = !t.has_value() || t->is_type_param;  // a lambda's `auto` parameter, too
    const bool none = is_none(t) || natpy::analysis::is_class(t, "builtins", "_NoneType");
    pair.none = open ? NoneAnswer::Instantiation : none ? NoneAnswer::Always : t->nullable ? NoneAnswer::Asks : NoneAnswer::Never;
}

void settle_identity(ComparePair& pair, const TypedNode& l, const TypedNode& r, const OperatorScope& scope) {
    using Rule = ComparePair::Rule;
    if (is_type_param(l.type) && is_type_param(r.type)) {
        pair.rule = Rule::SameValue;
        return;
    }
    // `True` and an enum's members are one object each, so `is` is their `==`. A nullable enum is a `std::optional`, whose
    // `==` answers for None too.
    const auto is_bool = [](const Type& t) { return is_value(t) && !t->nullable && is_core_type(t->id, "bool"); };
    const auto is_singleton = [&](const Type& t) { return is_bool(t) || enum_kind(t, scope) != EnumKind::None; };
    if (is_singleton(l.type) || is_singleton(r.type)) {
        // A parameter typed as a bare `Enum` may hold a member of any.
        const bool right = is_singleton(r.type) && !(is_type_param(r.type) && is_singleton(l.type));
        const Type& other = right ? l.type : r.type;
        const bool handle = other.has_value() && other->category == TypeCategory::Reference && !is_builtin(other, {"str"});
        if (!is_type_param(other) && (is_singleton(other) || !handle)) {
            pair.rule = Rule::Operands;
            return;
        }
        pair.rule = is_bool(right ? r.type : l.type) ? Rule::HeldBool : Rule::HeldMember;
        pair.reflected = !right;
        return;
    }
    const auto is_callable = [](const Type& t) { return is_core_type(t, "Callable"); };
    const bool functions = (!l.type.has_value() && !r.type.has_value()) || (is_callable(l.type) && is_callable(r.type));
    pair.rule = functions ? Rule::Function : Rule::Identity;
}

}  // namespace

std::pair<std::string, std::string> dunder_names_for_binop(const std::string& op) {
    static const std::map<std::string, std::string> kNames = {
        {"Add", "add"},      {"Sub", "sub"},       {"Mult", "mul"},     {"Div", "truediv"}, {"FloorDiv", "floordiv"},
        {"Mod", "mod"},      {"Pow", "pow"},       {"MatMult", "matmul"}, {"BitAnd", "and"},  {"BitOr", "or"},
        {"BitXor", "xor"},   {"LShift", "lshift"}, {"RShift", "rshift"}, {"DivMod", "divmod"}};
    const std::string& name = kNames.at(op);
    return {"__" + name + "__", "__r" + name + "__"};
}

std::optional<bool> integer_signedness(const std::optional<ResolvedType>& type) {
    if (!type.has_value() || type->nullable) return std::nullopt;
    if (is_core_type(type->id, "int")) return true;
    static const std::set<std::string> kSigned = {"char", "short", "int", "long", "long long", "int8_t",
                                                  "int16_t", "int32_t", "int64_t"};
    static const std::set<std::string> kUnsigned = {"unsigned long", "unsigned long long", "size_t", "uint8_t",
                                                    "uint16_t", "uint32_t", "uint64_t"};
    const std::string cpp = native_cpp(type);
    if (kSigned.count(cpp) != 0) return true;
    if (kUnsigned.count(cpp) != 0) return false;
    return std::nullopt;
}

Arithmetic binary_arithmetic(const std::string& op, const Type& l, const Type& r, const Type& result,
                             const TypedAnnotations& a, const OperatorScope& scope) {
    if (is_core_type(result, "tuple") && op != "DivMod" && !a.resolved_dunder.has_value()) return Arithmetic::FixedTuple;
    if (a.resolved_dunder.has_value()) return Arithmetic::Dunder;

    const bool generic = is_type_param(l) || is_type_param(r);
    const bool wraps = one_of(op, {"Add", "Sub", "Mult"});
    const bool shifts = one_of(op, {"LShift", "RShift"});
    if (one_of(op, {"BitAnd", "BitOr", "BitXor"})) {
        // C++ computes `&`, `|` and `^` of two bools as an int.
        return is_core_type(result, "bool") ? Arithmetic::Bool : Arithmetic::Cpp;
    }
    // Both halves of a `divmod` are of one type.
    const Type computed = op == "DivMod" && result.has_value()
                              ? Type(ResolvedType{result->id.args.at(0), TypeCategory::Value})
                              : result;
    const std::string native = native_cpp(computed);
    const bool native_float = native == "float" || native == "double";
    if (wraps || shifts) {
        if (!native.empty() && integer_signedness(computed).has_value()) return Arithmetic::NativeInt;
        if (native.empty() && computes_as_int(l, scope) && computes_as_int(r, scope)) return Arithmetic::Int;
        return wraps && generic ? Arithmetic::Generic : Arithmetic::Cpp;
    }
    if (!native.empty()) return native_float ? Arithmetic::NativeFloat : Arithmetic::NativeInt;
    for (const bool reflected : {false, true}) {
        const ClassInterface* bound = op == "DivMod" ? nullptr : bound_class(reflected ? r : l, scope);
        const auto [forward_name, reflected_name] = dunder_names_for_binop(op);
        const std::string& dunder = reflected ? reflected_name : forward_name;
        if (bound == nullptr || !declares(*bound, dunder, scope.find_class)) continue;
        // A Protocol's parameter may be a number, which has no member to call: its instantiation tells.
        if (bound->is_protocol && !reflected && op != "MatMult") return Arithmetic::BoundOperator;
        return reflected ? Arithmetic::BoundReflected : Arithmetic::BoundDunder;
    }
    if (op == "MatMult") return Arithmetic::BoundDunder;  // the class of an untyped operand is C++'s to find
    // Which of `int` and `float` a type parameter is, its instantiation tells. `pow(x, 2)` is a float whatever `x` is.
    if (generic && op != "Div" && !is_core_type(computed, "float")) return Arithmetic::Generic;
    if (op == "Div") {
        return is_core_type(l, "int") && is_core_type(r, "int") ? Arithmetic::IntQuotient : Arithmetic::Float;
    }
    if (op == "Pow") return is_core_type(computed, "int") ? Arithmetic::Int : Arithmetic::Float;
    return is_value(computed) && is_core_type(computed->id, "float") ? Arithmetic::Float : Arithmetic::Int;
}

Arithmetic unary_arithmetic(const std::string& op, const Type& operand, const Type& result, const TypedAnnotations& a) {
    if (a.resolved_dunder.has_value()) return Arithmetic::Dunder;
    if (op != "USub") return Arithmetic::Cpp;
    if (is_type_param(operand)) return Arithmetic::Generic;
    if (!native_cpp(result).empty() && integer_signedness(result) == std::optional<bool>(true)) return Arithmetic::NativeInt;
    return is_python_number(operand, {"int"}) ? Arithmetic::Int : Arithmetic::Cpp;
}

Membership membership_in(const Type& needle, const Type& container, const OperatorScope& scope) {
    if (!container.has_value() || container->is_generator) return Membership::Dunder;
    if (container->is_type_param) {
        const ResolvedTypeParam* param = scope.find_type_param(container->id.name);
        return param != nullptr && param->bound.has_value() ? membership_in(needle, param->bound, scope) : Membership::Dunder;
    }
    const TypeId& id = container->id;
    if (is_builtin(container, {"type"})) {  // `kind in Kind`: a member always is
        const bool own = needle.has_value() && !needle->nullable && id.args.size() == 1 && id.args[0] == needle->id;
        return own && enum_kind(needle, scope) != EnumKind::None ? Membership::Always : Membership::Dunder;
    }
    if (is_core_type(id, "tuple")) return Membership::Slots;
    if (is_builtin(container, {"range"})) return Membership::Range;
    if (is_builtin(container, {"list", "_VarTuple"})) return Membership::Items;
    if (is_builtin(container, {"dict", "_OrderedDict", "set", "frozenset", "_BaseSet", "str"})) return Membership::Lookup;
    return Membership::Dunder;
}

void settle_compare_pair(ComparePair& pair, const std::string& op, const TypedNode& l, const TypedNode& r,
                         const OperatorScope& scope) {
    using Rule = ComparePair::Rule;
    const bool identity = op == "Is" || op == "IsNot";
    const bool against_none = is_none_literal(*l.ast) || is_none_literal(*r.ast);
    if (pair.rule == Rule::NoneTest || (identity && against_none)) {
        settle_none_test(pair, is_none_literal(*l.ast) ? r : l);
        return;
    }
    if (pair.rule != Rule::Operands) return;
    if (identity) {
        settle_identity(pair, l, r, scope);
        return;
    }
    if (op == "In" || op == "NotIn") {
        pair.rule = Rule::Contains;
        pair.membership = membership_in(l.type, r.type, scope);
        return;
    }
    const Type& lt = l.type;
    const Type& rt = r.type;
    if (is_core_type(lt, "tuple") && is_core_type(rt, "tuple") && lt->id == rt->id && !lt->nullable && slots_tell(lt->id)) {
        // An ordering looks for the first unequal pair with `==`, where std::tuple's asks `<` both ways.
        pair.rule = is_equality(op) ? Rule::Equator : Rule::ByValue;
        pair.container = ComparePair::Container::Tuple;
        return;
    }
    if (is_equality(op)) {
        // The None a call returns, an `object | None` in C++, next to a value of any other type.
        if (is_none(lt) || is_none(rt)) {
            pair.rule = Rule::DynamicEq;
            return;
        }
    }
    // C++'s usual conversions would compare `-1 < 1u` as two unsigned values (primitives.md §2.6).
    const std::optional<bool> ls = integer_signedness(lt);
    const std::optional<bool> rs = integer_signedness(rt);
    if (ls.has_value() && rs.has_value() && *ls != *rs) {
        pair.rule = Rule::MixedSigns;
        return;
    }
    if (is_equality(op)) {
        const auto is_callable = [](const Type& t) { return is_core_type(t, "Callable"); };
        if ((!lt.has_value() && !rt.has_value()) || (is_callable(lt) && is_callable(rt))) {
            pair.rule = Rule::Function;
        } else if (is_type_param(lt) || is_type_param(rt)) {
            // An instantiation says what C++'s `==` of a parameter would mean. `T | None` next to `T` are two C++ types.
            const bool one_type = lt.has_value() && rt.has_value() && lt->id == rt->id;
            pair.rule = one_type ? Rule::Equator : Rule::DynamicEq;
        }
        if (pair.rule != Rule::Operands) return;
    }
    // An ordering a bound declares against another type.
    if ((bound_class(lt, scope) != nullptr || bound_class(rt, scope) != nullptr) &&
        !(lt.has_value() && rt.has_value() && lt->id == rt->id)) {
        pair.rule = Rule::BoundOrder;
        return;
    }
    const bool li = is_python_number(lt, {"int", "bool"});
    const bool ri = is_python_number(rt, {"int", "bool"});
    if ((li && is_python_number(rt, {"float"})) || (ri && is_python_number(lt, {"float"}))) pair.rule = Rule::IntFloat;
}

}  // namespace natpy::sema
