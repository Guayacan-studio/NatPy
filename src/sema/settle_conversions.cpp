#include "settle_conversions.h"

#include "variance.h"

namespace natpy::sema {
namespace {

using natpy::ir::Conversion;
using natpy::ir::ConversionChain;
using natpy::ir::ConversionKind;
using natpy::ir::Flow;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;

bool is_bare(const TypeId& id, const char* name) { return id.module.empty() && id.name == name; }
bool is_object(const TypeId& id) { return is_bare(id, "object"); }
bool same_class(const TypeId& a, const TypeId& b) {
    return a.module == b.module && a.name == b.name && a.args == b.args;
}

bool is_python_number(const ResolvedType& t) {
    return t.category == TypeCategory::Value && (is_bare(t.id, "int") || is_bare(t.id, "float") || is_bare(t.id, "bool"));
}
bool is_native_number(const ResolvedType& t) {
    const NativeTypeInfo* info = t.id.args.empty() ? find_native_type(t.id.module, t.id.name) : nullptr;
    return info != nullptr && !info->is_pointer && !info->is_libcpp_container && !info->is_libcpp_iterator &&
           !info->is_function && info->cpp_type != "void";
}
bool is_handle(const ResolvedType& t) {
    return !t.is_generator && !t.is_native_cpp && !t.is_type_param &&
           (t.category == TypeCategory::Reference || t.category == TypeCategory::Interface);
}
bool is_fixed_tuple(const ResolvedType& t) { return !t.is_generator && is_bare(t.id, "tuple"); }

ResolvedType non_null(ResolvedType t) {
    t.set_nullable(false);
    return t;
}

using TypeOf = std::function<std::optional<ResolvedType>(const TypeId&)>;

void settle_element(TypedNode& element, const TypeId& slot, const TypeOf& type_of) {
    if (element.kind == TypedNodeKind::Unpack) return;  // yields its elements, each converted as it is added
    element.annotations.slot = type_of(slot);
    if (!element.annotations.slot.has_value() || !element.type.has_value()) return;
    const ResolvedType& have = *element.type;
    const ResolvedType& want = *element.annotations.slot;
    if (is_object(slot)) {
        if (!is_object(have.id) && !have.is_none_marker) {
            element.annotations.conversions.set(ConversionKind::Box);
        }
        return;
    }
    if (have.nullable || want.nullable || !element.annotations.conversions.empty()) return;
    // A braced initializer list takes no narrowing conversion: a number is cast to a `float` slot and to or from a
    // native one. A literal is written in its slot's type already.
    const bool number = (have.category == TypeCategory::Value && !is_fixed_tuple(have)) || is_native_number(have);
    const std::optional<ResolvedType>& literal = element.annotations.literal_native_type;
    const bool casts = is_native_number(want) || (is_python_number(want) && (is_native_number(have) || is_bare(want.id, "float")));
    if (number && casts && !same_class(have.id, want.id) && !(literal.has_value() && same_class(literal->id, want.id))) {
        element.annotations.conversions.set(ConversionKind::Number, want);
    }
}

// The way of a branch to `whole`, the type of the conditional it belongs to.
void settle_branch(TypedNode& branch, const ResolvedType& whole) {
    if (!branch.type.has_value()) return;
    Flow flow;
    flow.slot = whole;
    flow.conversions = conversion_steps(type_after(branch.annotations.conversions, *branch.type), whole);
    branch.annotations.join = std::move(flow);
}

// `a, b` on the left of an assignment: its elements receive values, each converted from `unpacked_from`.
bool is_store_target(const TypedNode& node) {
    const natpy::frontend::AstNode* ctx = node.ast != nullptr ? node.ast->child("ctx") : nullptr;
    return ctx != nullptr && ctx->kind() == "Store";
}

void settle(TypedNode& node, const TypeOf& type_of) {
    for (TypedNode& c : node.children) settle(c, type_of);
    if (!node.type.has_value() && !node.annotations.tuple_display_target.has_value()) return;
    static const std::vector<TypeId> kNone;
    const std::vector<TypeId>& args = node.type.has_value() ? node.type->id.args : kNone;
    if (node.kind == TypedNodeKind::DictExpr && args.size() == 2) {
        const size_t keys = node.children.size() / 2;  // all the keys, then all the values
        for (size_t i = 0; i < node.children.size(); ++i) settle_element(node.children[i], args[i < keys ? 0 : 1], type_of);
    } else if ((node.kind == TypedNodeKind::ListExpr || node.kind == TypedNodeKind::SetExpr) && args.size() == 1) {
        for (TypedNode& c : node.children) settle_element(c, args[0], type_of);
    } else if (node.kind == TypedNodeKind::TupleExpr && !is_store_target(node)) {
        // An element is converted where the display is placed (Checker::place_tuple_display); a display with a `None`
        // element names its slots there only.
        const std::optional<ResolvedType>& placed = node.annotations.tuple_display_target;
        const std::vector<TypeId>& slots = placed.has_value() ? placed->id.args : args;
        if (slots.size() != node.children.size()) return;
        for (size_t i = 0; i < slots.size(); ++i) {
            // An element assigned to a target of its own (`a, b = x, y`) has that target as its slot.
            std::optional<ResolvedType>& slot = node.children[i].annotations.slot;
            if (!slot.has_value()) slot = type_of(slots[i]);
        }
    } else if (node.kind == TypedNodeKind::IfExp && node.children.size() == 3) {
        if (is_bare(node.type->id, "Callable")) return;  // each branch builds the whole's function type
        for (size_t i = 1; i < 3; ++i) settle_branch(node.children[i], *node.type);
    } else if (node.kind == TypedNodeKind::BoolOp && !(is_bare(node.type->id, "bool") && !node.type->nullable)) {
        for (TypedNode& c : node.children) settle_branch(c, *node.type);
    }
}

}  // namespace

ConversionChain conversion_steps(const ResolvedType& from, const ResolvedType& to) {
    ConversionChain chain;
    if (from.is_none_marker || to.is_none_marker) return chain;
    ResolvedType have = from;
    if (have.nullable && !to.nullable) {
        have = non_null(have);
        chain.set(ConversionKind::Unwrap, have);
    }
    const bool same = same_class(have.id, to.id) && !have.is_generator;
    if (is_object(to.id)) {
        if (!same || from.is_type_param) chain.set(ConversionKind::Box);
        return chain;
    }
    if (from.is_type_param || to.is_type_param) return chain;
    if (same) {
        // nothing: the value, or its nullable form
    } else if (is_fixed_tuple(have)) {
        if (is_fixed_tuple(to)) {
            chain.set(ConversionKind::Tuple, to);
        } else if (to.id.args.size() == 1) {
            ResolvedType sequence = to;
            sequence.id = TypeId{"builtins", "_VarTuple", {to.id.args[0]}};
            sequence.category = TypeCategory::Reference;
            sequence.set_nullable(to.nullable && have.nullable);
            const bool upcasts = !sequence.nullable && !same_class(sequence.id, to.id);
            chain.set(ConversionKind::Tuple, upcasts || !have.nullable ? sequence : to);
            if (upcasts) chain.set(ConversionKind::Upcast, non_null(to));
        }
    } else if (is_python_number(to) || is_native_number(to)) {
        if (!to.nullable) chain.set(ConversionKind::Number, to);
    } else if (is_handle(have) && is_handle(to) && !have.nullable && !is_bare(to.id, "Callable")) {
        chain.set(ConversionKind::Upcast, non_null(to));
    }
    return chain;
}

ConversionChain narrowing_steps(const ResolvedType& from, const ResolvedType& to, const ClassLookup& lookup) {
    ConversionChain chain;
    const ResolvedType held = non_null(from);
    auto unwrap = [&] {
        if (from.nullable) chain.set(ConversionKind::Unwrap, held);
    };
    if (same_class(from.id, to.id)) {
        if (!to.nullable) unwrap();
        return chain;
    }
    // Two instantiations of one generic class: no C++ class derives from the other, and the checker licensed the
    // test by variance (generic-variance.md §10.3).
    if (from.id.module == to.id.module && from.id.name == to.id.name && from.category != TypeCategory::Value) {
        if (std::optional<ConversionPlan> plan = plan_conversion(from.id, to.id, lookup)) {
            unwrap();
            if (plan->needs_runtime_work) chain.set(ConversionKind::Variance, to, held);
            return chain;
        }
    }
    const ClassInterface* target = lookup(to.id);
    const bool value = is_python_number(to) || is_fixed_tuple(to) ||
                       (target != nullptr && (target->is_value_type || target->category == TypeCategory::Value));
    if (to.is_type_param) {
        chain.set(ConversionKind::FromObject, to);  // unwraps what it is given
    } else if (value) {
        unwrap();
        chain.set(ConversionKind::FromObject, to);
    } else {
        chain.set(ConversionKind::Downcast, to);
    }
    return chain;
}

ResolvedType type_after(const ConversionChain& chain, ResolvedType have) {
    for (const Conversion& step : chain.steps()) {
        if (step.kind == ConversionKind::Box) {
            const bool nullable = have.nullable || have.is_none_marker;
            have = ResolvedType{};
            have.id = TypeId{"", "object", {}};
            have.set_nullable(nullable);
        } else if (step.kind == ConversionKind::NoneToSlot) {
            have = ResolvedType{};
            have.is_none_marker = true;
        } else if (step.kind != ConversionKind::NoneResult && step.to.has_value()) {
            have = *step.to;
        }
    }
    return have;
}

void settle_conversions(natpy::ir::TypedModule& module, const TypeOf& type_of) {
    settle(module.top_level, type_of);
    for (auto& [name, fn] : module.functions) settle(fn.body, type_of);
    for (auto& [name, def] : module.default_values) settle(def.value, type_of);
}

}  // namespace natpy::sema
