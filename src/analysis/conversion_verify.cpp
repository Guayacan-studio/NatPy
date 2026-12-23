#include "conversion_verify.h"

#include <optional>
#include <string>
#include <vector>

#include "../sema/variance.h"

namespace natpy::analysis {
namespace {

using natpy::ir::Conversion;
using natpy::ir::ConversionKind;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;
using natpy::sema::ClassInterface;
using natpy::sema::EnumKind;
using natpy::sema::ResolvedType;
using natpy::sema::TypeId;

bool same_type(const TypeId& a, const TypeId& b) {
    if (a.module != b.module || a.name != b.name || a.args.size() != b.args.size()) return false;
    for (size_t i = 0; i < a.args.size(); ++i) {
        if (a.args[i].nullable != b.args[i].nullable || !same_type(a.args[i], b.args[i])) return false;
    }
    return true;
}

bool names_type_param(const TypeId& id) {
    if (id.is_type_param) return true;
    for (const TypeId& a : id.args) {
        if (names_type_param(a)) return true;
    }
    return false;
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

    void visit(const TypedNode& n) {
        if (n.annotations.slot.has_value()) check(n, *n.annotations.slot);
        for (const TypedNode& c : n.children) visit(c);
    }
    bool ok() const { return ok_; }

private:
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
        if (is_builtin(to, "str") && fc != nullptr && fc->enum_kind == EnumKind::StrEnum) return true;
        if (is_builtin(from, "type") && is_builtin(to, "type")) return true;
        const ClassInterface* tc = find_class(to);
        if (fc == nullptr || tc == nullptr) return true;
        natpy::sema::ClassLookup lookup = [this](const TypeId& id) { return find_class(id); };
        std::optional<TypeId> base = natpy::sema::find_base_instantiation(lookup, from, to.module, to.name);
        return base.has_value() && (same_type(*base, to) || names_type_param(*base));
    }

    static bool unjudged(const ResolvedType& t) {
        return t.is_native_cpp || t.is_generator || names_type_param(t.id) || t.is_type_param;
    }

    void check(const TypedNode& n, const ResolvedType& slot) {
        if (!n.type.has_value() || unjudged(slot)) return;
        ResolvedType have = *n.type;
        for (const Conversion& step : n.annotations.conversions.steps()) {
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
                    if (!unjudged(have) && !unjudged(*step.from) && !holds(nullable_as(have, *step.from), step.from->id)) {
                        report(n, have, slot);
                        return;
                    }
                    have = *step.to;
                    break;
                case ConversionKind::NoneResult: {
                    if (have.id.args.empty()) return;
                    TypeId result = step.to->id;
                    if (step.to->is_none_marker) return;
                    have.id.args.back() = result;
                    break;
                }
                case ConversionKind::Tuple:
                case ConversionKind::NullableUpcast:
                case ConversionKind::ExactCast:
                    have = *step.to;
                    break;
            }
        }
        if (unjudged(have) || have.is_none_marker || slot.is_none_marker) return;
        TypeId from = have.id;
        from.nullable = have.nullable;
        TypeId to = slot.id;
        to.nullable = slot.nullable;
        if (holds(from, to)) return;
        // A conditional value is one of its branches, each converted on its own.
        if (n.annotations.conversions.empty() && check_branches(n, slot)) return;
        report(n, have, slot);
    }

    static TypeId nullable_as(const ResolvedType& have, const ResolvedType& like) {
        TypeId id = have.id;
        id.nullable = like.id.nullable && have.nullable;
        return id;
    }

    // Checks the branches of a conditional value in its place; false for any other value. An `or` yields an operand
    // before the last only when it tested true, so never its None.
    bool check_branches(const TypedNode& n, const ResolvedType& slot) {
        if (n.kind == TypedNodeKind::IfExp) {
            for (size_t i = 1; i < n.children.size(); ++i) check(n.children[i], slot);
            return true;
        }
        if (n.kind != TypedNodeKind::BoolOp) return false;
        const natpy::frontend::AstNode* op = n.ast != nullptr ? n.ast->child("op") : nullptr;
        const bool is_or = op != nullptr && op->kind() == "Or";
        ResolvedType truthy = slot;
        truthy.set_nullable(true);
        for (size_t i = 0; i < n.children.size(); ++i) {
            check(n.children[i], is_or && i + 1 < n.children.size() ? truthy : slot);
        }
        return true;
    }

    void report(const TypedNode& n, const ResolvedType& have, const ResolvedType& slot) {
        ok_ = false;
        std::string steps;
        for (const Conversion& c : n.annotations.conversions.steps()) {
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
