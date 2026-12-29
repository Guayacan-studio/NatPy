// interface_lookup.h -- how the interprocedural passes (S5.7, S5.8) find the class of a TypeId and the function of a
// CalleeRef.
#pragma once

#include <algorithm>
#include <iterator>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

#include "../sema/interface.h"
#include "queries.h"

namespace natpy::analysis {

using Interfaces = std::map<std::string, sema::ResolvedInterface>;

// `id` is the builtin type `name`, and no class or type parameter of the program that shares the name.
inline bool is_builtin_named(const sema::TypeId& id, const char* name) {
    return !id.is_type_param && id.name == name && (id.module == "builtins" || id.module.empty());
}

inline bool is_builtin_named(const sema::ResolvedType& t, const char* name) {
    return !t.is_type_param && is_builtin_named(t.id, name);
}

// The stdlib's own containers, final classes whose operations run user code only through their items' types.
inline bool is_builtin_container(const sema::TypeId& id) {
    static constexpr const char* kNames[] = {"list", "dict", "set", "frozenset", "tuple", "_VarTuple", "_OrderedDict"};
    return std::any_of(std::begin(kNames), std::end(kNames), [&](const char* n) { return is_builtin_named(id, n); });
}

// The class `id` names, or nullptr for a type that is no class of the program or its libraries (a native C++ type,
// `None`).
inline const sema::ClassInterface* find_class(const Interfaces& interfaces, const sema::TypeId& id) {
    const auto module = interfaces.find(id.module.empty() ? "builtins" : id.module);
    if (module == interfaces.end()) return nullptr;
    const auto found = module->second.classes.find(id.name);
    return found == module->second.classes.end() ? nullptr : &found->second;
}

// `ci` and every class it derives from, `ci` first, `object` left out; nullopt when one has no interface (the exceptions
// the runtime defines, an enum's base).
inline std::optional<std::vector<const sema::ClassInterface*>> class_chain(const Interfaces& interfaces,
                                                                           const sema::ClassInterface& ci) {
    std::vector<const sema::ClassInterface*> chain{&ci};
    for (size_t i = 0; i < chain.size(); ++i) {
        for (const sema::ResolvedBase& b : chain[i]->bases) {
            if (is_core_type(b.id, "object")) continue;
            const sema::ClassInterface* base = find_class(interfaces, b.id);
            if (base == nullptr) return std::nullopt;
            if (std::find(chain.begin(), chain.end(), base) == chain.end()) chain.push_back(base);
        }
    }
    return chain;
}

// The function `key` names, "<module>::<qname>[#overload]" (CalleeRef::key, TypedModule::functions); a method's class goes
// to `owner`. Only existing functions are named: any other key throws.
inline sema::ResolvedFunction& function_of(Interfaces& interfaces, const std::string& key,
                                           sema::ClassInterface** owner = nullptr) {
    const std::string::size_type sep = key.find("::");
    sema::ResolvedInterface& module = interfaces.at(key.substr(0, sep));
    const auto [qname, overload] = sema::split_overload_body_key(key.substr(sep + 2));
    const std::string::size_type dot = qname.find('.');
    sema::ResolvedFunction* found = nullptr;
    if (dot == std::string::npos) {
        found = &module.functions.at(qname);
    } else {
        sema::ClassInterface& cls = module.classes.at(qname.substr(0, dot));
        const std::string method = qname.substr(dot + 1);
        const auto named = std::find_if(cls.methods.begin(), cls.methods.end(),
                                        [&](const sema::ResolvedFunction& m) { return m.name == method; });
        if (named == cls.methods.end()) throw std::out_of_range("no method " + key);
        found = &*named;
        if (owner != nullptr) *owner = &cls;
    }
    return overload.has_value() ? found->overloads.at(*overload) : *found;
}

inline const sema::ResolvedFunction& function_of(const Interfaces& interfaces, const std::string& key,
                                                 sema::ClassInterface** owner = nullptr) {
    return function_of(const_cast<Interfaces&>(interfaces), key, owner);
}

// The class of a synthesized dataclass constructor's key, "<module>::<class>".
inline const sema::ClassInterface& class_of(const Interfaces& interfaces, const std::string& key) {
    const std::string::size_type sep = key.find("::");
    return interfaces.at(key.substr(0, sep)).classes.at(key.substr(sep + 2));
}

// The setter beside the property getter `getter` names.
inline std::string setter_key(std::string getter) {
    static const std::string prefix = ".__natpy_get_";
    return getter.replace(getter.rfind(prefix), prefix.size(), ".__natpy_set_");
}

// Whether `ci` or a class it derives from declares a method named `name`; a base nothing is known of might.
inline bool chain_declares(const Interfaces& interfaces, const sema::ClassInterface& ci, const std::string& name) {
    const auto chain = class_chain(interfaces, ci);
    return !chain.has_value() || std::any_of(chain->begin(), chain->end(), [&](const sema::ClassInterface* c) {
        return std::any_of(c->methods.begin(), c->methods.end(),
                           [&](const sema::ResolvedFunction& m) { return m.name == name; });
    });
}

// The same, counting what a dataclass synthesizes.
inline bool chain_has_dunder(const Interfaces& interfaces, const sema::ClassInterface& ci, const std::string& name) {
    if (chain_declares(interfaces, ci, name)) return true;
    const auto chain = class_chain(interfaces, ci);  // known: chain_declares says true otherwise
    return std::any_of(chain->begin(), chain->end(),
                       [&](const sema::ClassInterface* c) { return sema::dataclass_synthesizes_dunder(*c, name); });
}

// Every field of the value type `ci`, its bases' included, satisfies `pred`; its bases are known.
template <typename Pred>
bool value_fields_all(const Interfaces& interfaces, const sema::ClassInterface& ci, Pred&& pred) {
    const auto chain = class_chain(interfaces, ci).value();
    return std::all_of(chain.begin(), chain.end(), [&](const sema::ClassInterface* c) {
               return std::all_of(c->fields.begin(), c->fields.end(), [&](const sema::ResolvedField& f) {
                   return !f.type.is_type_param && pred(f.type.id);
               });
           });
}

// Whether `==` of `ci`, which declares none, iterates it: a `Mapping` or `Set` of the user's own (collections.md §6).
inline bool compares_by_items(const Interfaces& interfaces, const sema::ClassInterface& ci) {
    const auto chain = class_chain(interfaces, ci).value();
    return std::any_of(chain.begin(), chain.end(), [](const sema::ClassInterface* c) {
        return c->id.module == "builtins" && (c->id.name == "_Mapping" || c->id.name == "_Set");
    });
}

// `==` on two values of type `id` cannot throw (noexcept-inference.md §6). A reference class's `==` dispatches
// dynamically to the receiver's own `__eq__` (natpy_dynamic_eq), so only a final class with none in reach qualifies.
inline bool eq_nothrow(const Interfaces& interfaces, const sema::TypeId& id) {
    if (id.is_type_param) return false;
    if (id.name == "None" || id.name == "_NoneType") return true;
    for (const char* n : {"int", "float", "bool", "str", "bytes"}) {
        if (is_builtin_named(id, n)) return true;
    }
    if (is_builtin_named(id, "tuple")) {
        return std::all_of(id.args.begin(), id.args.end(),
                           [&](const sema::TypeId& a) { return eq_nothrow(interfaces, a); });
    }
    if (sema::find_native_scalar(id) != nullptr) return true;
    const sema::ClassInterface* ci = find_class(interfaces, id);
    if (ci == nullptr || is_builtin_container(id) || is_builtin_named(id, "bytearray") || ci->is_interface)
        return false;
    if (ci->enum_kind != sema::EnumKind::None) return true;
    if (!ci->is_value_type) return ci->is_final && !chain_has_dunder(interfaces, *ci, "__eq__") && !compares_by_items(interfaces, *ci);
    return !chain_declares(interfaces, *ci, "__eq__") &&
           value_fields_all(interfaces, *ci, [&](const sema::TypeId& t) { return eq_nothrow(interfaces, t); });
}

}  // namespace natpy::analysis
