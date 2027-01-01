#include "coroutine_bodies.h"

#include <algorithm>
#include <cstring>

namespace natpy::codegen {

using natpy::sema::ClassInterface;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedParam;

namespace {

ResolvedFunction body_of(const ResolvedFunction& fn) {
    ResolvedFunction body = fn;
    body.name = kCoroPrefix + fn.name;
    body.is_coroutine_body = true;
    ResolvedParam start;
    start.name = kCoroStartParam;
    start.type.id = natpy::sema::TypeId{"", natpy::sema::kCoroStartType, {}};
    start.type.category = natpy::sema::TypeCategory::Value;
    body.params.insert(body.params.begin(), start);
    for (ResolvedFunction& overload : body.overloads) overload = body_of(overload);
    return body;
}

// No slot of a method with type parameters of its own calls a body: a call through one makes the object.
bool has_body(const ResolvedFunction& fn) { return fn.is_async && !(fn.is_abstract && !fn.type_params.empty()); }

}  // namespace

bool any_async(const std::map<std::string, ResolvedInterface>& interfaces) {
    const auto is_async = [](const ResolvedFunction& fn) { return fn.is_async; };
    return std::any_of(interfaces.begin(), interfaces.end(), [&](const auto& module) {
        const ResolvedInterface& iface = module.second;
        return std::any_of(iface.functions.begin(), iface.functions.end(), [&](const auto& f) { return is_async(f.second); }) ||
               std::any_of(iface.classes.begin(), iface.classes.end(), [&](const auto& c) {
                   return std::any_of(c.second.methods.begin(), c.second.methods.end(), is_async);
               });
    });
}

void add_coroutine_bodies(std::map<std::string, ResolvedInterface>& interfaces) {
    for (auto& [_, iface] : interfaces) {
        std::map<std::string, ResolvedFunction> bodies;
        for (const auto& [name, fn] : iface.functions) {
            if (has_body(fn)) bodies.emplace(kCoroPrefix + name, body_of(fn));
        }
        iface.functions.merge(bodies);
        for (auto& [name, ci] : iface.classes) {
            // Appended, since properties name their accessors by index.
            const size_t declared = ci.methods.size();
            for (size_t i = 0; i < declared; ++i) {
                if (has_body(ci.methods[i])) ci.methods.push_back(body_of(ci.methods[i]));
            }
        }
    }
}

bool is_coroutine_body_name(const std::string& name) { return name.starts_with(kCoroPrefix); }

std::string without_coro_prefix(std::string key) {
    const size_t at = key.find(kCoroPrefix);
    if (at != std::string::npos) key.erase(at, std::strlen(kCoroPrefix));
    return key;
}

std::string with_coro_prefix(std::string key) {
    const size_t dot = key.find('.');
    return key.insert(dot == std::string::npos ? 0 : dot + 1, kCoroPrefix);
}

}  // namespace natpy::codegen
