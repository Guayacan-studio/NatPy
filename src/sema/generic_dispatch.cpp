#include "generic_dispatch.h"

#include <algorithm>
#include <functional>
#include <set>

namespace natpy::sema {
namespace {

using natpy::diagnostics::Severity;
using natpy::diagnostics::Stage;
using natpy::frontend::ParamKind;

using Substitution = std::map<std::string, TypeId>;

TypeId substitute(const TypeId& id, const Substitution& subst) {
    if (id.is_type_param) {
        auto it = subst.find(id.name);
        return it != subst.end() ? bound_type_param(id, it->second) : id;
    }
    TypeId out = id;
    for (TypeId& a : out.args) a = substitute(a, subst);
    return out;
}

bool mentions(const TypeId& id, const std::string& param) {
    return (id.is_type_param && id.name == param) ||
           std::any_of(id.args.begin(), id.args.end(), [&](const TypeId& a) { return mentions(a, param); });
}

const ResolvedFunction* own_method(const ClassInterface& ci, const std::string& name) {
    auto it = std::find_if(ci.methods.begin(), ci.methods.end(), [&](const ResolvedFunction& m) { return m.name == name; });
    return it != ci.methods.end() ? &*it : nullptr;
}

// The first declaration of `name` above `ci`, with the type arguments `ci` gives that class.
struct Root {
    const ClassInterface* owner = nullptr;
    const ResolvedFunction* method = nullptr;
    Substitution subst;
};
Root root_above(const ClassInterface& ci, const std::string& name, const ClassLookup& lookup, const Substitution& subst = {}) {
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* base = lookup(b.id);
        if (base == nullptr) continue;
        Substitution through;
        for (size_t i = 0; i < base->type_params.size() && i < b.id.args.size(); ++i) {
            through[base->type_params[i].name] = substitute(b.id.args[i], subst);
        }
        Root above = root_above(*base, name, lookup, through);
        if (above.method != nullptr) return above;
        if (const ResolvedFunction* m = own_method(*base, name)) return {base, m, through};
    }
    return {};
}

bool is_instance_template(const ResolvedFunction& m) {
    return !m.type_params.empty() && !m.is_static && !m.is_classmethod && m.name != "__init__";
}

// Whether a value of type `t` converts to the one the slot takes, `param` replaced by what it is erased to.
bool converts_to_erased(const ResolvedType& t, const std::string& param, const ClassLookup& lookup) {
    if (t.is_type_param) return true;
    const std::function<bool(const TypeId&)> has_views = [&](const TypeId& id) {
        if (!mentions(id, param) || id.is_type_param) return true;
        const bool structural = id.module.empty() && (id.name == "Callable" || id.name == "tuple");
        const ClassInterface* ci = structural ? nullptr : lookup_class_or_builtin(lookup, id);
        if (!structural && (ci == nullptr || view_ineligibility_reason(*ci, lookup).has_value())) return false;
        return std::all_of(id.args.begin(), id.args.end(), has_views);
    };
    VarianceLattice use = VarianceLattice::Bivariant;
    walk_type(t, param, VariancePosition::Covariant, use, lookup);
    return (use == VarianceLattice::Bivariant || use == VarianceLattice::Covariant) && has_views(t.id);
}

// Whether the slot's result, holding what `param` is erased to, converts back.
bool converts_from_erased(const TypeId& id, const std::string& param) {
    if (id.is_type_param || !mentions(id, param)) return true;
    return id.module.empty() && id.name == "tuple" &&
           std::all_of(id.args.begin(), id.args.end(), [&](const TypeId& a) { return converts_from_erased(a, param); });
}

std::optional<std::string> undispatchable(const ResolvedFunction& m, const ClassLookup& lookup) {
    if (!m.overloads.empty()) return "it is declared with @overload or takes a union";
    if (m.is_generator) return "it is a generator";
    for (const ResolvedTypeParam& tp : m.type_params) {
        const ClassInterface* bound = tp.bound.has_value() && !enum_bound_of(tp).has_value() ? lookup(tp.bound->id) : nullptr;
        if (!tp.constraints.empty() || enum_bound_of(tp).has_value() ||
            (bound != nullptr && (bound->is_protocol || bound->is_value_type || !bound->type_params.empty()))) {
            return "its type parameter '" + tp.name + "' is neither unbounded nor bounded by a plain class";
        }
    }
    for (const ResolvedParam& p : m.params) {
        if (p.kind == ParamKind::KeywordOnly || p.kind == ParamKind::VarArg || p.kind == ParamKind::KwArg) return "parameter '" + p.name + "' is keyword-only, '*args' or '**kwargs'";
        for (const ResolvedTypeParam& tp : m.type_params) {
            if (!converts_to_erased(p.type, tp.name, lookup)) {
                return "parameter '" + p.name + "' is a '" + type_id_display(p.type.id, true) + "', which for one '" + tp.name +
                       "' does not convert to that for another (generic-variance.md)";
            }
        }
    }
    for (const ResolvedTypeParam& tp : m.type_params) {
        if (!m.returns_none && !converts_from_erased(m.return_type.id, tp.name)) {
            return "it returns a '" + type_id_display(m.return_type.id, true) + "', not '" + tp.name +
                   "' itself or a fixed tuple of it";
        }
    }
    return std::nullopt;
}

// Whether `m` has the signature of the root, up to the names of its type parameters.
bool same_signature(const ResolvedFunction& m, const Root& root) {
    const ResolvedFunction& base = *root.method;
    if (m.type_params.size() != base.type_params.size() || m.params.size() != base.params.size() ||
        m.returns_none != base.returns_none) {
        return false;
    }
    Substitution renamed;
    for (size_t i = 0; i < m.type_params.size(); ++i) {
        if (erased_type_argument(m.type_params[i]) != erased_type_argument(base.type_params[i])) return false;
        renamed[m.type_params[i].name] = TypeId{"", base.type_params[i].name, {}, /*is_type_param=*/true};
    }
    for (size_t i = 0; i < m.params.size(); ++i) {
        if (m.params[i].kind != base.params[i].kind ||
            substitute(m.params[i].type.id, renamed) != substitute(base.params[i].type.id, root.subst)) {
            return false;
        }
    }
    return m.returns_none || substitute(m.return_type.id, renamed) == substitute(base.return_type.id, root.subst);
}

}  // namespace

TypeId erased_type_argument(const ResolvedTypeParam& tp) {
    if (tp.bound.has_value()) return tp.bound->id;
    TypeId erased{"", "object", {}};
    erased.nullable = true;
    return erased;
}

ResolvedFunction erased_signature(const ResolvedFunction& m) {
    Substitution subst;
    for (const ResolvedTypeParam& tp : m.type_params) subst[tp.name] = erased_type_argument(tp);
    const auto erase = [&](ResolvedType& t) {
        t.id = substitute(t.id, subst);
        if (!t.is_type_param || t.id.is_type_param) return;
        t.is_type_param = false;
        t.category = TypeCategory::Reference;
        t.nullable = t.id.nullable;
    };
    ResolvedFunction out = m;
    out.type_params.clear();
    for (ResolvedParam& p : out.params) {
        erase(p.type);
        p.passing = p.type.passing();
        p.has_default = false;
    }
    erase(out.return_type);
    return out;
}

const ClassInterface* dispatch_root_class(const ClassInterface& ci, const std::string& name, const ClassLookup& lookup) {
    const Root root = root_above(ci, name, lookup);
    return root.owner != nullptr ? root.owner : &ci;
}

std::vector<const ClassInterface*> direct_dispatch_classes(const ClassInterface& root, const std::string& name,
                                                           const std::map<std::string, ClassInterface>& classes,
                                                           const ClassLookup& lookup) {
    std::vector<const ClassInterface*> out;
    if (!root.type_params.empty()) return out;
    for (const auto& [cls_name, ci] : classes) {
        const ResolvedFunction* m = ci.type_params.empty() ? own_method(ci, name) : nullptr;
        if (m != nullptr && !m->is_abstract && dispatch_root_class(ci, name, lookup)->id == root.id) out.push_back(&ci);
    }
    return out;
}

bool is_dispatched_generic(const ClassInterface& ci, const ResolvedFunction& m, const ClassLookup& lookup) {
    if (!is_instance_template(m) || ci.is_value_type) return false;
    if (m.dispatches) return true;
    const Root root = root_above(ci, m.name, lookup);
    return root.method != nullptr && root.method->dispatches;
}

void resolve_generic_dispatch(const std::string& module, std::map<std::string, ClassInterface>& classes,
                              const ClassLookup& lookup, natpy::diagnostics::DiagnosticSink& diagnostics) {
    // `Sequence.index`, `MutableMapping.update` and the like, generic only in how they accept an argument, have no slot: a
    // redeclaration, as the containers' own over their storage, is meant to do the same thing and runs where the class is known.
    const auto is_builtin = [](const Root& root) { return root.owner->id.module == "builtins"; };
    const auto report = [&](const ResolvedFunction& m, const std::string& message) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve, message + " (generics.md §4a)", m.span);
    };
    for (auto& [name, ci] : classes) {
        if (ci.is_value_type || ci.is_protocol) continue;
        for (ResolvedFunction& m : ci.methods) {
            if (!is_instance_template(m)) continue;
            const Root root = root_above(ci, m.name, lookup);
            if (root.method == nullptr) {
                m.dispatches = m.dispatches || m.is_abstract;
            } else if (root.owner->id.module == module && !is_builtin(root) && is_instance_template(*root.method)) {
                const_cast<ResolvedFunction*>(root.method)->dispatches = true;  // a method of `classes`
            }
        }
    }
    for (auto& [name, ci] : classes) {
        if (ci.is_value_type || ci.is_protocol) continue;
        for (const ResolvedFunction& m : ci.methods) {
            if (m.is_static || m.is_classmethod || m.name == "__init__") continue;
            if (m.type_params.empty()) {
                const Root above = root_above(ci, m.name, lookup);
                if (above.method == nullptr || !is_instance_template(*above.method) || is_builtin(above)) continue;
                report(m, "'" + ci.name + "." + m.name + "' cannot override generic method '" + above.owner->name + "." + m.name +
                              "' without its type parameters: a call through the base class would not reach it");
                continue;
            }
            const std::string shown = "'" + ci.name + "." + m.name + "'";
            if (m.dispatches) {
                if (std::optional<std::string> why = undispatchable(m, lookup)) {
                    report(m, "generic method " + shown + " cannot be " + (m.is_abstract ? "abstract" : "overridden") + ": " + *why);
                }
                continue;
            }
            const Root root = root_above(ci, m.name, lookup);
            if (root.method == nullptr || is_builtin(root)) continue;
            const std::string base = "'" + root.owner->name + "." + m.name + "'";
            if (!root.method->dispatches) {
                report(m, shown + " cannot override " + base + ": " +
                              (is_instance_template(*root.method)
                                   ? "a generic method another module declares is overridden only when it is abstract"
                                   : "that one has no type parameters of its own"));
            } else if (!undispatchable(*root.method, lookup).has_value() && !same_signature(m, root)) {
                report(m, shown + " overrides generic method " + base + " with another signature");
            }
        }
    }
}

}  // namespace natpy::sema
