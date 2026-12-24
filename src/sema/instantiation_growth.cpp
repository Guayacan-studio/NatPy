#include "instantiation_growth.h"

#include "generic_dispatch.h"

#include <algorithm>
#include <functional>
#include <set>

namespace natpy::sema {
namespace {

using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;

bool mentions_param(const TypeId& id) {
    return id.is_type_param || std::any_of(id.args.begin(), id.args.end(), mentions_param);
}

// Calls `visit` on every class instantiation in `id` that a value of that type instantiates; a `Callable` only names its
// parameter and result types.
void for_each_instantiation(const TypeId& id, const std::function<void(const TypeId&)>& visit) {
    if (id.module.empty() && id.name == "Callable") return;
    if (!id.args.empty() && !id.is_type_param) visit(id);
    for (const TypeId& a : id.args) for_each_instantiation(a, visit);
}

bool grows_class(const TypeId& id, const TypeId& cls) {
    bool grows = false;
    for_each_instantiation(id, [&](const TypeId& inst) {
        grows = grows || (inst.module == cls.module && inst.name == cls.name &&
                          std::any_of(inst.args.begin(), inst.args.end(),
                                      [](const TypeId& a) { return !a.is_type_param && mentions_param(a); }));
    });
    return grows;
}

bool base_declares(const ClassInterface& ci, const std::string& method, const ClassLookup& lookup) {
    return std::any_of(ci.bases.begin(), ci.bases.end(), [&](const ResolvedBase& b) {
        const ClassInterface* base = lookup(b.id);
        return base != nullptr && (std::any_of(base->methods.begin(), base->methods.end(),
                                               [&](const ResolvedFunction& m) { return m.name == method; }) ||
                                   base_declares(*base, method, lookup));
    });
}

// The template a method's body belongs to: its class's, instantiated as a whole, or one of its own, instantiated where the
// method is called.
bool instantiated_on_use(const ClassInterface& ci, const ResolvedFunction& m, const ClassLookup& lookup) {
    return m.is_static || m.is_classmethod || !m.type_params.empty() || m.name == "__init__" || ci.is_final ||
           ci.is_value_type || (m.is_final && !base_declares(ci, m.name, lookup));
}

bool calls_member(const TypedNode& node, const std::string& name) {
    const AstNode* func = node.kind == TypedNodeKind::Call && node.ast != nullptr ? node.ast->child("func") : nullptr;
    if (func != nullptr && func->kind() == "Attribute" && func->string_field("attr").value_or("") == name) return true;
    return std::any_of(node.children.begin(), node.children.end(), [&](const TypedNode& c) { return calls_member(c, name); });
}

// A type parameter of one template: the template's key and the parameter's name.
using Param = std::pair<std::string, std::string>;

struct Edge {
    Param to;
    bool grows = false;
    SourceSpan span;
    std::string what;           // the instantiation, as source spells it
    const ResolvedFunction* method = nullptr;  // the method making it, when virtual
};

struct Growth {
    const ResolvedInterface& own;
    const ClassLookup& lookup;
    std::map<Param, std::vector<Edge>> edges;

    void add(const std::string& from, const std::string& to, const std::vector<ResolvedTypeParam>& params,
             const std::vector<TypeId>& args, const std::string& what, const SourceSpan& span,
             const ResolvedFunction* method) {
        for (size_t i = 0; i < params.size() && i < args.size(); ++i) {
            const std::function<void(const TypeId&, bool)> walk = [&](const TypeId& id, bool nested) {
                if (id.is_type_param) edges[{from, id.name}].push_back({{to, params[i].name}, nested, span, what, method});
                for (const TypeId& a : id.args) walk(a, true);
            };
            walk(args[i], false);
        }
    }

    void add_type(const std::string& from, const TypeId& type, const SourceSpan& span, const ResolvedFunction* method) {
        for_each_instantiation(type, [&](const TypeId& inst) {
            const ClassInterface* ci = inst.module == own.dotted_name ? lookup(inst) : nullptr;
            if (ci != nullptr) add(from, ci->name, ci->type_params, inst.args, type_id_display(inst, false), span, method);
        });
    }

    // The template a call instantiates on its own, besides the class of its receiver or result.
    void add_call(const std::string& from, const TypedNode& call, const ResolvedFunction* method) {
        const AstNode* func = call.ast != nullptr ? call.ast->child("func") : nullptr;
        if (func != nullptr && func->kind() == "Subscript") func = func->child("value");
        if (func == nullptr) return;
        std::vector<TypeId> own_args;
        if (call.annotations.explicit_call_type_args.has_value()) {
            for (const ResolvedType& t : *call.annotations.explicit_call_type_args) own_args.push_back(t.id);
        }
        std::string name = func->string_field(func->kind() == "Name" ? "id" : "attr").value_or("");
        const TypeId* receiver = nullptr;
        if (call.annotations.constructs_class) {
            name = "__init__";
            if (call.type.has_value()) receiver = &call.type->id;
        } else if (call.annotations.static_call_class.has_value()) {
            receiver = &*call.annotations.static_call_class;
        } else if (func->kind() == "Attribute" && !call.children.empty() && call.children[0].type.has_value()) {
            receiver = &call.children[0].type->id;
        }
        if (receiver == nullptr) {
            auto fn = own.functions.find(name);
            if (fn != own.functions.end()) add(from, name, fn->second.type_params, own_args, name, call.span, method);
            return;
        }
        const ClassInterface* ci = receiver->module == own.dotted_name ? lookup(*receiver) : nullptr;
        if (ci == nullptr) return;
        for (const ResolvedFunction& m : ci->methods) {
            if (m.name != name || !instantiated_on_use(*ci, m, lookup)) continue;
            const std::string key = ci->name + "." + name;
            const std::string what = type_id_display(*receiver, false);
            add(from, key, ci->type_params, receiver->args, what, call.span, method);
            add(from, key, m.type_params, own_args, what + "." + name, call.span, method);
        }
    }

    void add_body(const std::string& from, const TypedNode& node, const ResolvedFunction* method) {
        if (node.type.has_value()) add_type(from, node.type->id, node.span, method);
        if (node.kind == TypedNodeKind::Call) add_call(from, node, method);
        for (const TypedNode& c : node.children) add_body(from, c, method);
    }

    bool reaches(const Param& from, const Param& to) const {
        std::set<Param> seen{from};
        std::vector<Param> pending{from};
        while (!pending.empty()) {
            const Param at = pending.back();
            pending.pop_back();
            if (at == to) return true;
            auto it = edges.find(at);
            if (it == edges.end()) continue;
            for (const Edge& e : it->second) {
                if (seen.insert(e.to).second) pending.push_back(e.to);
            }
        }
        return false;
    }
};

}  // namespace

void finalize_growing_methods(std::map<std::string, ClassInterface>& classes, const ClassLookup& lookup) {
    for (auto& [name, ci] : classes) {
        if (ci.type_params.empty() || ci.is_value_type || ci.is_protocol) continue;
        for (ResolvedFunction& m : ci.methods) {
            if (m.is_abstract || m.is_final || instantiated_on_use(ci, m, lookup)) continue;
            const bool grows = grows_class(m.return_type.id, ci.id) ||
                               std::any_of(m.params.begin(), m.params.end(),
                                           [&](const ResolvedParam& p) { return grows_class(p.type.id, ci.id); });
            if (grows && !base_declares(ci, m.name, lookup)) m.is_final = true;
        }
    }
}

void check_instantiation_growth(const natpy::ir::TypedModule& module, const ResolvedInterface& own,
                                const ClassLookup& lookup, natpy::diagnostics::DiagnosticSink& diagnostics) {
    Growth growth{own, lookup, {}};
    for (const auto& [name, ci] : own.classes) {
        if (ci.type_params.empty()) continue;
        for (const ResolvedField& f : ci.fields) growth.add_type(name, f.type.id, f.span, nullptr);
        for (const ResolvedBase& b : ci.bases) growth.add_type(name, b.id, ci.span, nullptr);
    }
    // The root of a dispatched generic method instantiates each body it calls directly at its own type arguments.
    for (const auto& [name, ci] : own.classes) {
        for (const ResolvedFunction& m : ci.methods) {
            if (!m.dispatches) continue;
            for (const ClassInterface* target : direct_dispatch_classes(ci, m.name, own.classes, lookup)) {
                if (target == &ci) continue;
                const auto body = std::find_if(target->methods.begin(), target->methods.end(),
                                               [&](const ResolvedFunction& o) { return o.name == m.name; });
                for (size_t i = 0; i < m.type_params.size() && i < body->type_params.size(); ++i) {
                    growth.edges[{name + "." + m.name, m.type_params[i].name}].push_back(
                        {{target->name + "." + m.name, body->type_params[i].name}, false, m.span, m.name, nullptr});
                }
            }
        }
    }
    for (const auto& [key, body] : module.functions) {
        const std::string qname = split_overload_body_key(key).first;
        const size_t dot = qname.find('.');
        auto cls = dot == std::string::npos ? own.classes.end() : own.classes.find(qname.substr(0, dot));
        if (cls == own.classes.end()) {
            growth.add_body(qname, body.body, nullptr);
            continue;
        }
        const ClassInterface& ci = cls->second;
        for (const ResolvedFunction& m : ci.methods) {
            if (m.name != qname.substr(dot + 1)) continue;
            const bool on_use = instantiated_on_use(ci, m, lookup);
            const bool can_be_final = !on_use && !base_declares(ci, m.name, lookup) && !calls_member(body.body, m.name);
            growth.add_body(on_use ? qname : ci.name, body.body, can_be_final ? &m : nullptr);
            break;
        }
    }
    std::set<std::string> reported;
    for (const auto& [from, out] : growth.edges) {
        for (const Edge& e : out) {
            if (!e.grows || !growth.reaches(e.to, from)) continue;
            // One report per template: every edge of a cycle is on it.
            if (!reported.insert(from.first).second) break;
            diagnostics.emplace_back(
                Severity::Error, Stage::Check,
                "'" + e.what + "' here is instantiated from '" + from.first + "' at an ever larger type argument for '" +
                    from.second + "', without end: every type NatPy compiles is known at compile time (generics.md §2a)" +
                    (e.method != nullptr
                         ? " -- '@final' on '" + e.method->name + "' compiles it only for the types it is called on"
                         : ""),
                e.span);
        }
    }
}

}  // namespace natpy::sema
