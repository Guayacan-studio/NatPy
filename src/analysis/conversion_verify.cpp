#include "conversion_verify.h"

#include <optional>
#include <string>
#include <vector>

#include "../sema/settle_conversions.h"
#include "../sema/variance.h"
#include "queries.h"

namespace natpy::analysis {
namespace {

using natpy::ir::Conversion;
using natpy::ir::ConversionChain;
using natpy::ir::ConversionKind;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;
using natpy::sema::ClassInterface;
using natpy::sema::EnumKind;
using natpy::sema::mentions_type_param;
using natpy::sema::ResolvedType;
using natpy::sema::TypeId;

bool same_type(const TypeId& a, const TypeId& b) {
    if (a.module != b.module || a.name != b.name || a.args.size() != b.args.size()) return false;
    for (size_t i = 0; i < a.args.size(); ++i) {
        if (a.args[i].nullable != b.args[i].nullable || !same_type(a.args[i], b.args[i])) return false;
    }
    return true;
}

bool is_bare(const TypeId& id, const char* name) { return id.module.empty() && id.name == name; }
bool is_number(const TypeId& id) { return is_bare(id, "int") || is_bare(id, "float") || is_bare(id, "bool"); }
bool is_builtin(const TypeId& id, const char* name) {
    return (id.module.empty() || id.module == "builtins") && id.name == name;
}

class Verifier {
public:
    Verifier(const std::map<std::string, natpy::sema::ResolvedInterface>& interfaces,
             natpy::diagnostics::DiagnosticSink& sink)
        : interfaces_(interfaces), sink_(sink) {}

    // `generic`: inside a lambda whose C++ type is each call's to say.
    void visit(const TypedNode& n, bool generic = false) {
        if (n.ast == nullptr && n.kind != TypedNodeKind::Block && n.kind != TypedNodeKind::Unpack) {
            sink_.emplace_back(natpy::diagnostics::Severity::Error, natpy::diagnostics::Stage::Check,
                               "internal error: a node of kind " + std::to_string(static_cast<int>(n.kind)) +
                                   " has no syntax; please report it to the NatPy project",
                               n.span);
            ok_ = false;
        }
        if (!generic && n.type.has_value() && has_missing_items(n.type->id)) {
            sink_.emplace_back(natpy::diagnostics::Severity::Error, natpy::diagnostics::Stage::Check,
                               "internal error: the type '" + natpy::sema::type_id_display(n.type->id, true) +
                                   "' does not say what it holds; please report it to the NatPy project",
                               n.span);
            ok_ = false;
        }
        if (n.annotations.slot.has_value() && n.type.has_value()) {
            check(n, *n.type, n.annotations.conversions, *n.annotations.slot);
        }
        const natpy::ir::TypedAnnotations& a = n.annotations;
        if (a.narrowed_from.has_value()) check(n, *a.narrowed_from, a.narrowing, n.type.value());
        if (a.unpacked_from.has_value()) check(n, *a.unpacked_from, a.conversions, n.type.value());
        for (size_t i = 0; i < n.children.size(); ++i) check_join(n, i);
        for (size_t i = 0; i < n.annotations.compare_pairs.size(); ++i) {
            check_operand(n.children[i], n.annotations.compare_pairs[i].left);
            check_operand(n.children[i + 1], n.annotations.compare_pairs[i].right);
        }
        generic = generic || (n.kind == TypedNodeKind::Lambda && !n.type.has_value());
        for (const TypedNode& c : n.children) visit(c, generic);
    }
    bool ok() const { return ok_; }

private:
    // `id`, or a type argument of it, is a builtin container without type arguments: what no slot types holds objects.
    bool has_missing_items(const TypeId& id) const {
        static constexpr const char* kContainers[] = {"list", "set", "frozenset", "dict", "_OrderedDict", "_VarTuple"};
        if (id.args.empty()) {
            const bool container = std::any_of(std::begin(kContainers), std::end(kContainers),
                                               [&](const char* name) { return is_builtin(id, name); });
            return container && find_class(id) != nullptr;  // `--no-stdlib` has none
        }
        return std::any_of(id.args.begin(), id.args.end(), [&](const TypeId& a) { return has_missing_items(a); });
    }

    const ClassInterface* find_class(const TypeId& id) const {
        auto m = interfaces_.find(id.module);
        if (m == interfaces_.end()) return nullptr;
        auto c = m->second.classes.find(id.name);
        return c != m->second.classes.end() ? &c->second : nullptr;
    }

    // Whether the emitted C++ holds a `from` value in a `to` slot with no conversion step: the same type, a number
    // to a wider one, a class to a base it derives from at that instantiation, each of them into the slot's
    // nullable form, and a tuple slot by slot. A type the module leaves to an instantiation or to C++ is not judged.
    bool holds(const TypeId& from, const TypeId& to) const {
        if (from.nullable && !to.nullable) return false;
        if (same_type(from, to)) return true;
        if (is_bare(to, "object") || is_bare(from, "object")) return false;
        if (is_bare(from, "tuple") && is_bare(to, "tuple")) {
            if (from.args.size() != to.args.size()) return false;
            for (size_t i = 0; i < from.args.size(); ++i) {
                // std::tuple's own conversion upcasts a handle, into `object` too.
                const ClassInterface* held = find_class(from.args[i]);
                const bool handle = held != nullptr && !held->is_value_type && held->enum_kind == EnumKind::None;
                if (handle && !from.args[i].nullable && is_bare(to.args[i], "object")) continue;
                if (!holds(from.args[i], to.args[i])) return false;
            }
            return true;
        }
        const ClassInterface* fc = find_class(from);
        if (is_number(to)) {
            if (is_number(from)) return is_bare(to, "float") || (is_bare(to, "int") && is_bare(from, "bool"));
            return fc == nullptr || fc->enum_kind == EnumKind::IntEnum;
        }
        if (is_number(from)) return false;
        if (fc != nullptr && fc->enum_kind == EnumKind::StrEnum) return holds(TypeId{"builtins", "str", {}}, to);
        if (is_builtin(from, "type") && is_builtin(to, "type")) return true;
        const ClassInterface* tc = find_class(to);
        if (fc == nullptr || tc == nullptr) return true;
        natpy::sema::ClassLookup lookup = [this](const TypeId& id) { return find_class(id); };
        // The slot an empty display stated before anything gave it item types.
        if (to.args.empty() && from.module == to.module && from.name == to.name) return true;
        std::optional<TypeId> base = natpy::sema::find_base_instantiation(lookup, from, to.module, to.name);
        if (!base.has_value()) return false;
        // `Iterable[Level]` is `Iterable[int]`'s C++ class.
        for (size_t i = 0; i < base->args.size() && i < to.args.size(); ++i) {
            const std::optional<TypeId> value = natpy::sema::erased_enum_value(lookup, base->args[i]);
            if (value.has_value() && same_type(*value, to.args[i])) base->args[i] = *value;
        }
        return same_type(*base, to) || mentions_type_param(*base);
    }

    static bool unjudged(const ResolvedType& t) {
        return t.is_native_cpp || t.is_generator || mentions_type_param(t.id);
    }

    // An operand of a comparison, converted for one pair.
    void check_operand(const TypedNode& n, const natpy::ir::Flow& flow) {
        if (flow.slot.has_value()) check(n, n.type.value(), flow.conversions, *flow.slot);
    }

    // Child `i` of a conditional value, brought to the type of the whole. An `or` yields an operand before its last
    // only when it tested true, so never its None: no other branch may be unwrapped.
    void check_join(const TypedNode& whole, size_t i) {
        const TypedNode& branch = whole.children[i];
        if (!branch.annotations.join.has_value()) return;
        const natpy::ir::Flow& join = *branch.annotations.join;
        const ResolvedType have = natpy::sema::type_after(branch.annotations.conversions, branch.type.value());
        const natpy::frontend::AstNode* op =
            whole.kind == TypedNodeKind::BoolOp ? whole.ast->child("op") : nullptr;
        const bool chosen_by_truth = is_kind(op, "Or") && i + 1 < whole.children.size();
        if (join.conversions.has(ConversionKind::Unwrap) && !chosen_by_truth) {
            report(branch, have, join.conversions, *join.slot);
            return;
        }
        check(branch, have, join.conversions, *join.slot);
    }

    // `n`, a value of type `have`, through `chain` into `slot`.
    void check(const TypedNode& n, ResolvedType have, const ConversionChain& chain, const ResolvedType& slot) {
        // A None names the None of its slot, a type parameter's too: no C++ spelling fits every storage.
        if (have.is_none_marker && !slot.is_none_marker && slot.nullable && chain.empty()) {
            report(n, have, chain, slot);
            return;
        }
        if (unjudged(slot)) return;
        for (const Conversion& step : chain.steps()) {
            switch (step.kind) {
                case ConversionKind::Unbox:
                case ConversionKind::NoneToSlot:
                    return;
                case ConversionKind::Box: {
                    const bool nullable = have.nullable || have.is_none_marker;
                    have = ResolvedType{};
                    have.id = TypeId{"", "object", {}};
                    have.set_nullable(nullable);
                    break;
                }
                case ConversionKind::Variance:
                    if (step.from.has_value() && !unjudged(have) && !unjudged(*step.from) &&
                        !holds(nullable_as(have, *step.from), step.from->id)) {
                        report(n, have, chain, slot);
                        return;
                    }
                    have = *step.to;
                    break;
                case ConversionKind::NoneResult:
                    have.id.args.back() = step.to->id;
                    break;
                case ConversionKind::Upcast:
                    if (!unjudged(have) && !unjudged(*step.to) && !holds(have.id, step.to->id)) {
                        report(n, have, chain, slot);
                        return;
                    }
                    have = *step.to;
                    break;
                default:  // any other step says where it ends
                    have = *step.to;
                    break;
            }
        }
        if (have.is_generator && !slot.is_generator) {  // only its iterator goes into a slot
            report(n, have, chain, slot);
            return;
        }
        if (unjudged(have) || have.is_none_marker || slot.is_none_marker) return;
        // C++ chains no conversion to a base with the one to a nullable handle.
        const ClassInterface* held = find_class(have.id);
        const ClassInterface* wanted = find_class(slot.id);
        if (slot.nullable && !have.nullable && held != nullptr && wanted != nullptr && held->enum_kind == EnumKind::None &&
            !held->is_value_type && held != wanted) {
            report(n, have, chain, slot);
            return;
        }
        TypeId from = have.id;
        from.nullable = have.nullable;
        TypeId to = slot.id;
        to.nullable = slot.nullable;
        if (holds(from, to)) return;
        report(n, have, chain, slot);
    }

    static TypeId nullable_as(const ResolvedType& have, const ResolvedType& like) {
        TypeId id = have.id;
        id.nullable = like.id.nullable && have.nullable;
        return id;
    }

    void report(const TypedNode& n, const ResolvedType& have, const ConversionChain& chain, const ResolvedType& slot) {
        ok_ = false;
        std::string steps;
        for (const Conversion& c : chain.steps()) {
            steps += std::string(steps.empty() ? "" : ", ") + natpy::ir::conversion_name(c.kind);
        }
        auto shown = [](const ResolvedType& t) {
            TypeId id = t.id;
            id.nullable = t.nullable;
            return natpy::sema::type_id_display(id, true);
        };
        sink_.emplace_back(natpy::diagnostics::Severity::Error, natpy::diagnostics::Stage::Check,
                           "internal error: a value of type '" + shown(*n.type) + "' reaches a '" + shown(slot) +
                               "' slot as '" + shown(have) + "' (conversions: " + (steps.empty() ? "none" : steps) +
                               "); please report it to the NatPy project",
                           n.span);
    }

    const std::map<std::string, natpy::sema::ResolvedInterface>& interfaces_;
    natpy::diagnostics::DiagnosticSink& sink_;
    bool ok_ = true;
};

}  // namespace

bool verify_conversions(const natpy::ir::TypedModule& module,
                        const std::map<std::string, natpy::sema::ResolvedInterface>& interfaces,
                        natpy::diagnostics::DiagnosticSink& sink) {
    Verifier v(interfaces, sink);
    for (const auto& [name, fn] : module.functions) v.visit(fn.body);
    for (const auto& [name, def] : module.default_values) v.visit(def.value);
    v.visit(module.top_level);
    return v.ok();
}

}  // namespace natpy::analysis
