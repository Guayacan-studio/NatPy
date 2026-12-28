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
    return find_native_scalar(t.id) != nullptr;
}
bool is_handle(const ResolvedType& t) {
    return !t.is_generator && !t.is_native_cpp &&
           (t.category == TypeCategory::Reference || t.category == TypeCategory::Interface);
}
bool is_fixed_tuple(const ResolvedType& t) { return !t.is_generator && is_bare(t.id, "tuple"); }

ResolvedType non_null(ResolvedType t) {
    t.set_nullable(false);
    return t;
}

using TypeOf = std::function<ResolvedType(const TypeId&)>;

void settle_element(TypedNode& element, const TypeId& slot, const TypeOf& type_of) {
    if (element.kind == TypedNodeKind::Unpack) return;  // yields its elements, each converted as it is added
    element.annotations.slot = type_of(slot);
    if (!element.type.has_value()) return;
    const ResolvedType& have = *element.type;
    const ResolvedType& want = *element.annotations.slot;
    if (is_object(slot)) {
        // A generator is typed by its items: one of objects is none itself.
        if ((have.is_generator || !is_object(have.id)) && !have.is_none_marker) {
            element.annotations.conversions.set(ConversionKind::Box);
        }
        return;
    }
    if (have.nullable || want.nullable || !element.annotations.conversions.empty()) return;
    // A braced initializer list takes no narrowing conversion: a number is cast to a `float` slot and to or from a
    // native one. A literal is written in its slot's type already.
    const bool number = have.category == TypeCategory::Value;
    const bool casts = is_native_number(want) || (is_python_number(want) && (is_native_number(have) || is_bare(want.id, "float")));
    if (number && casts && !same_class(have.id, want.id) && !element.annotations.literal_native_type.has_value()) {
        element.annotations.conversions.set(ConversionKind::Number, want);
    }
}

// None into `slot`: the one decision every None takes, the literal's and any other None-typed value's. A slot that is None
// itself keeps the value, and `_NoneType` takes it by a C++ conversion. A receiver's bare `T` was judged at its call.
bool takes_none(const ResolvedType& have, const ResolvedType& slot) {
    return have.is_none_marker && !slot.is_none_marker && (slot.nullable || slot.is_type_param);
}
void settle_none(TypedNode& n) {
    ConversionChain& chain = n.annotations.conversions;
    if (n.annotations.join.has_value() || !n.type.has_value() || !n.annotations.slot.has_value()) return;
    // An overload's argument is written at the type of its parameter already.
    if (takes_none(*n.type, *n.annotations.slot) && !chain.has(ConversionKind::ExactCast)) {
        chain.set(ConversionKind::NoneToSlot, *n.annotations.slot);
    }
}

// A None assigned to one target takes that target's type, and to several (`a = b = None`) each one's.
void settle_assigned_none(TypedNode& assign) {
    TypedNode& value = assign.children.back();
    if (!value.type.has_value() || !value.type->is_none_marker) return;
    const size_t targets = assign.children.size() - 1;
    for (size_t i = 0; i < targets; ++i) {
        TypedNode& target = assign.children[i];
        if (!target.type.has_value() || !takes_none(*value.type, *target.type)) continue;
        if (targets > 1) target.annotations.chained.set(ConversionKind::NoneToSlot, *target.type);
        else value.annotations.slot = target.type;
    }
}

// The way of a branch to `whole`, the type of the conditional it belongs to.
void settle_branch(TypedNode& branch, const ResolvedType& whole, const ClassLookup& lookup) {
    if (!branch.type.has_value()) return;
    Flow flow;
    flow.slot = whole;
    flow.conversions = conversion_steps(type_after(branch.annotations.conversions, *branch.type), whole, lookup);
    branch.annotations.join = std::move(flow);
}

// `a, b` on the left of an assignment: its elements receive values, each converted from `unpacked_from`.
bool is_store_target(const TypedNode& node) {
    const natpy::frontend::AstNode& ctx = node.ast->node("ctx");
    return ctx.kind() == "Store";
}

void settle(TypedNode& node, const TypeOf& type_of, const ClassLookup& lookup) {
    for (TypedNode& c : node.children) settle(c, type_of, lookup);
    if (node.kind == TypedNodeKind::Assign) settle_assigned_none(node);
    if (!node.type.has_value()) return;
    const std::vector<TypeId>& args = node.type->id.args;
    if (node.kind == TypedNodeKind::DictExpr && args.size() == 2) {  // a display nothing gave types has none
        const size_t keys = node.children.size() / 2;  // all the keys, then all the values
        for (size_t i = 0; i < node.children.size(); ++i) settle_element(node.children[i], args[i < keys ? 0 : 1], type_of);
    } else if ((node.kind == TypedNodeKind::ListExpr || node.kind == TypedNodeKind::SetExpr) && args.size() == 1) {
        for (TypedNode& c : node.children) settle_element(c, args[0], type_of);
    } else if (node.kind == TypedNodeKind::TupleExpr && !is_store_target(node)) {
        // An element is converted where the display is placed (Checker::place_tuple_display); a display with a `None`
        // element names its slots there only.
        const std::optional<ResolvedType>& placed = node.annotations.tuple_display_target;
        const TypeId& built = placed.has_value() ? placed->id : node.type->id;
        const std::vector<TypeId>& slots = built.args;
        if (built.name == "_VarTuple" && slots.size() == 1) {  // `(None, *xs)`
            for (TypedNode& c : node.children) {
                if (c.type.has_value() && c.type->is_none_marker) c.annotations.slot = type_of(slots[0]);
            }
            return;
        }
        if (slots.size() != node.children.size()) return;
        for (size_t i = 0; i < slots.size(); ++i) {
            // An element assigned to a target of its own (`a, b = x, y`) has that target as its slot.
            std::optional<ResolvedType>& slot = node.children[i].annotations.slot;
            if (!slot.has_value()) slot = type_of(slots[i]);
        }
    } else if (node.kind == TypedNodeKind::IfExp && node.children.size() == 3) {
        for (size_t i = 1; i < 3; ++i) {
            TypedNode& branch = node.children[i];
            // Any branch but a None builds the whole's function type.
            const bool none = branch.type.has_value() && branch.type->is_none_marker;
            if (none || !is_bare(node.type->id, "Callable")) settle_branch(branch, *node.type, lookup);
        }
    } else if (node.kind == TypedNodeKind::BoolOp && !(is_bare(node.type->id, "bool") && !node.type->nullable)) {
        for (TypedNode& c : node.children) settle_branch(c, *node.type, lookup);
    }
}

// Once every slot is known, the parents' and the branches' included.
void settle_nones(TypedNode& node) {
    settle_none(node);
    for (TypedNode& c : node.children) settle_nones(c);
}

}  // namespace

ConversionChain conversion_steps(const ResolvedType& from, const ResolvedType& to, const ClassLookup& lookup) {
    ConversionChain chain;
    if (takes_none(from, to)) chain.set(ConversionKind::NoneToSlot, to);
    if (from.is_none_marker || to.is_none_marker) return chain;
    if (from.is_generator && to.is_generator) return chain;  // one raw handle or the other
    ResolvedType have = from;
    if (have.nullable && !to.nullable) {
        have = non_null(have);
        chain.set(ConversionKind::Unwrap, have);
    }
    const bool same = same_class(have.id, to.id) && !have.is_generator;
    if (is_object(to.id)) {
        if (!same) chain.set(ConversionKind::Box);
        return chain;
    }
    if (from.is_type_param || to.is_type_param) return chain;
    if (same) {
        // nothing: the value, or its nullable form
    } else if (is_fixed_tuple(have)) {
        if (is_fixed_tuple(to)) {
            chain.set(ConversionKind::Tuple, to);
        } else {  // `Sequence[T]` and the like: every class a `tuple[T, ...]` derives from has the one parameter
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
    } else if (is_handle(have) && is_handle(to) && !is_bare(to.id, "Callable")) {
        const std::optional<TypeId> base =
            lookup ? find_base_instantiation(lookup, have.id, to.id.module, to.id.name) : std::nullopt;
        const std::optional<ConversionPlan> plan =
            base.has_value() && base->args != to.id.args ? plan_conversion(*base, non_null(to).id, lookup) : std::nullopt;
        if (plan.has_value()) {
            ResolvedType held = to;
            held.id = *base;
            held.set_nullable(have.nullable);
            ResolvedType view = to;
            view.set_nullable(have.nullable);
            chain.set(ConversionKind::Variance, view, held);
        } else if (!have.nullable) {
            chain.set(ConversionKind::Upcast, non_null(to));
        }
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
        unwrap();
        return chain;
    }
    // Two instantiations of one generic class: no C++ class derives from the other, and the checker licensed the
    // test by variance (generic-variance.md §10.3).
    if (from.id.module == to.id.module && from.id.name == to.id.name) {
        if (std::optional<ConversionPlan> plan = plan_conversion(from.id, to.id, lookup)) {
            unwrap();
            if (plan->needs_runtime_work) chain.set(ConversionKind::Variance, to, held);
            return chain;
        }
    }
    const ClassInterface* target = lookup(to.id);
    const bool value = is_python_number(to) || is_fixed_tuple(to) ||
                       (target != nullptr && target->is_value_type);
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
            const bool nullable = have.nullable;
            have = ResolvedType{};
            have.id = TypeId{"", "object", {}};
            have.set_nullable(nullable);
        } else if (step.kind != ConversionKind::NoneResult && step.to.has_value()) {
            have = *step.to;
        }
    }
    return have;
}

void settle_conversions(natpy::ir::TypedModule& module, const TypeOf& type_of, const ClassLookup& lookup) {
    auto whole = [&](TypedNode& root) {
        settle(root, type_of, lookup);
        settle_nones(root);
    };
    whole(module.top_level);
    for (auto& [name, fn] : module.functions) whole(fn.body);
    for (auto& [name, def] : module.default_values) whole(def.value);
}

}  // namespace natpy::sema
