#include "class_cycles.h"

#include <algorithm>
#include <deque>
#include <map>
#include <set>
#include <utility>

namespace natpy::analysis {

namespace {

using sema::ClassInterface;
using sema::ResolvedBase;
using sema::ResolvedField;
using sema::ResolvedTypeParam;
using sema::TypeId;

// What an object holds directly through one of its fields: an object of class `to`, or, without one, anything.
struct Edge {
    std::string label;
    std::optional<TypeId> to;
};

using Bindings = std::map<std::string, TypeId>;

class Graph {
public:
    Graph(const Interfaces& interfaces, World world) : interfaces_(interfaces), world_(world) {}

    CycleVerdict verdict(const TypeId& root) {
        const std::string root_key = key_of(root);
        bool by_arguments = false;
        // Breadth first, so that the reason given is a shortest one.
        std::map<std::string, std::string> path{{root_key, ""}};
        std::deque<TypeId> pending{root};
        while (!pending.empty()) {
            const TypeId id = pending.front();
            pending.pop_front();
            const std::string& so_far = path.at(key_of(id));
            const std::string prefix = so_far.empty() ? "" : so_far + " / ";
            for (const Edge& e : edges_of(id)) {
                if (e.to.has_value() && e.to->is_type_param) {
                    by_arguments = true;
                    continue;
                }
                const std::string key = e.to.has_value() ? key_of(*e.to) : "";
                if (!e.to.has_value() || key == root_key) return {CycleVerdict::Kind::Cyclic, prefix + e.label};
                // Asked about with its own parameter, a class that leads to itself at another type may be that type's.
                if (names_parameter(root) && e.to->name == root.name && e.to->module == root.module) by_arguments = true;
                if (path.emplace(key, prefix + e.label).second) pending.push_back(*e.to);
                // Subclasses of a generic class can need it at ever larger types.
                if (path.size() > kMostTypes) return {CycleVerdict::Kind::Cyclic, "too many types to follow"};
            }
        }
        return {by_arguments ? CycleVerdict::Kind::ByArguments : CycleVerdict::Kind::Acyclic, ""};
    }

private:
    static constexpr size_t kMostTypes = 512;

    // `builtins` is where the language's own types are declared, whether or not their spelling says so; `T | None`
    // holds what `T` does.
    static std::string key_of(TypeId id) {
        forget_spelling(id);
        return sema::canonical_type_id(id);
    }
    static void forget_spelling(TypeId& id) {
        if (id.module.empty() && !id.is_type_param) id.module = "builtins";
        id.nullable = false;
        for (TypeId& a : id.args) forget_spelling(a);
    }

    const std::vector<Edge>& edges_of(const TypeId& id) {
        const auto [found, added] = edges_.try_emplace(key_of(id));
        if (added) found->second = find_edges(id);
        return found->second;
    }

    std::vector<Edge> find_edges(const TypeId& id) const {
        std::vector<Edge> out;
        if (is_builtin_container(id)) {
            for (const TypeId& a : id.args) hold(a, "item", out);
            return out;
        }
        add_class_edges(id, out);
        return out;
    }

    // The fields of `id`, a class of the build, and of its bases.
    void add_class_edges(const TypeId& id, std::vector<Edge>& out) const {
        const ClassInterface& ci = *find_class(interfaces_, id);
        if (!inert_class_glue(ci)) out.push_back({"hand-written C++ of " + ci.name, std::nullopt});
        for (const ResolvedField& f : ci.fields) {
            if (f.type.is_generator) {
                out.push_back({f.name + ": a suspended generator", std::nullopt});
            } else {
                hold(sema::substitute_type_params(f.type.id, ci.type_params, id.args), f.name, out);
            }
        }
        for (const ResolvedBase& b : ci.bases) {
            if (is_builtin_named(b.id, "object")) continue;
            if (find_class(interfaces_, b.id) == nullptr) {
                out.push_back({"base " + b.id.name, std::nullopt});  // the runtime's own, an exception that holds others
            } else {
                add_class_edges(sema::substitute_type_params(b.id, ci.type_params, id.args), out);
            }
        }
    }

    // What a slot `name` of type `id` may hold.
    void hold(const TypeId& id, const std::string& name, std::vector<Edge>& out) const {
        const std::string label = name + ": " + id.name;
        if (id.is_type_param) {
            out.push_back({label, id});
            return;
        }
        if (is_inert_builtin(id)) return;
        if (id.module.rfind("cython", 0) == 0) {  // a scalar or a pointer, which owns nothing, or a C++ container
            for (const TypeId& a : id.args) hold(a, name, out);
            return;
        }
        if (is_builtin_container(id)) {
            out.push_back({label, id});
            return;
        }
        const ClassInterface* const ci = find_class(interfaces_, id);
        // `object` and `Callable[...]` have no interface either; the `Callable` of collections.abc does.
        if (ci == nullptr || id.name == "Callable") {
            out.push_back({label, std::nullopt});
            return;
        }
        if (ci->enum_kind != sema::EnumKind::None) return;
        if (!ci->is_interface) out.push_back({label, id});
        if (ci->is_final || ci->is_value_type) return;
        // A Protocol is implemented by classes that do not say so, and a generic interface by a view the compiler makes.
        const bool open = world_ == World::Library || ci->is_protocol || (ci->is_interface && !ci->type_params.empty());
        if (open) {
            out.push_back({label + ", open to subclasses", std::nullopt});
            return;
        }
        for (const auto& [module, iface] : interfaces_) {
            for (const auto& [class_name, sub] : iface.classes) hold_subclass(sub, id, label, out);
        }
    }

    // Adds `sub` as what a slot of type `base` may hold, if it derives from it.
    void hold_subclass(const ClassInterface& sub, const TypeId& base, const std::string& label,
                       std::vector<Edge>& out) const {
        TypeId self = sub.id;
        self.args.clear();
        for (const ResolvedTypeParam& p : sub.type_params) self.args.push_back(parameter(p));
        std::optional<Bindings> bound = bindings_as(self, base);
        if (!bound.has_value() || sub.is_interface) return;
        for (TypeId& a : self.args) {
            const auto b = bound->find(a.name);
            if (b == bound->end()) {  // what it holds for a parameter its base does not name, nobody knows here
                out.push_back({label + " (" + sub.name + " of any type)", std::nullopt});
                return;
            }
            a = b->second;
        }
        out.push_back({label + " (" + sub.name + ")", self});
    }

    static TypeId parameter(const ResolvedTypeParam& p) {
        TypeId id;
        id.name = p.name;
        id.is_type_param = true;
        return id;
    }

    // The type arguments that make a proper base of `self`, whose own are its parameters, the type `base`.
    std::optional<Bindings> bindings_as(const TypeId& self, const TypeId& base) const {
        const ClassInterface* const ci = find_class(interfaces_, self);
        if (ci == nullptr) return std::nullopt;
        for (const ResolvedBase& b : ci->bases) {
            const TypeId up = sema::substitute_type_params(b.id, ci->type_params, self.args);
            Bindings bound;
            if (matches(up, base, bound)) return bound;
            if (auto above = bindings_as(up, base)) return above;
        }
        return std::nullopt;
    }

    // Whether `id` can be an instance of `pattern`. The parameters of the class asked about, which `id` may name, stand
    // for any type.
    static bool matches(const TypeId& pattern, const TypeId& id, Bindings& bound) {
        if (pattern.is_type_param) {
            const auto [known, added] = bound.emplace(pattern.name, id);
            return added || names_parameter(known->second) || names_parameter(id) || key_of(known->second) == key_of(id);
        }
        if (id.is_type_param) return true;
        TypeId a = pattern, b = id;
        a.args.clear();
        b.args.clear();
        if (key_of(a) != key_of(b) || pattern.args.size() != id.args.size()) return false;
        for (size_t i = 0; i < id.args.size(); ++i) {
            if (!matches(pattern.args[i], id.args[i], bound)) return false;
        }
        return true;
    }

    static bool names_parameter(const TypeId& id) {
        return id.is_type_param || std::ranges::any_of(id.args, names_parameter);
    }

    const Interfaces& interfaces_;
    const World world_;
    std::map<std::string, std::vector<Edge>> edges_;
};

// The class as it is declared: a generic one of its own parameters.
TypeId declared(const ClassInterface& ci) {
    TypeId id = ci.id;
    id.args.clear();
    for (const ResolvedTypeParam& p : ci.type_params) {
        TypeId arg;
        arg.name = p.name;
        arg.is_type_param = true;
        id.args.push_back(arg);
    }
    return id;
}

}  // namespace

CycleVerdict cycle_verdict(const Interfaces& interfaces, const TypeId& id, World world) {
    return Graph(interfaces, world).verdict(id);
}

std::vector<std::string> report_class_cycles(const Interfaces& interfaces, const std::vector<std::string>& modules) {
    using Kind = CycleVerdict::Kind;
    Graph program(interfaces, World::Program), library(interfaces, World::Library);
    std::vector<std::string> lines;
    std::map<Kind, size_t> here, anywhere;
    size_t classes = 0;
    for (const std::string& module : modules) {
        for (const auto& [name, ci] : interfaces.at(module).classes) {
            if (ci.is_interface || ci.is_value_type) continue;
            const CycleVerdict p = program.verdict(declared(ci)), l = library.verdict(declared(ci));
            ++classes;
            ++here[p.kind];
            ++anywhere[l.kind];
            std::string line = module + "." + name + ": ";
            if (p.kind == Kind::Cyclic) {
                line += "cyclic (" + p.why + ")";
            } else {
                line += p.kind == Kind::Acyclic ? "acyclic" : "as its type arguments";
                if (l.kind == Kind::Cyclic) line += " in this program only (" + l.why + ")";
            }
            lines.push_back(line);
        }
    }
    const auto totals = [](std::map<Kind, size_t>& n) {
        return std::to_string(n[Kind::Acyclic]) + " acyclic, " + std::to_string(n[Kind::ByArguments]) +
               " as their type arguments, " + std::to_string(n[Kind::Cyclic]) + " cyclic";
    };
    lines.push_back(std::to_string(classes) + " class(es): " + totals(here) + "; in any program that uses them: " +
                    totals(anywhere));
    return lines;
}

}  // namespace natpy::analysis
