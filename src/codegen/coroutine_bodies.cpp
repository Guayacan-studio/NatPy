#include "coroutine_bodies.h"

#include <cstring>

#include "../frontend/desugar_async.h"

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

}  // namespace

bool any_async(const std::map<std::string, ResolvedInterface>& interfaces) {
    return interfaces.count(natpy::frontend::kAsyncModule) != 0;  // a module with an `async def` imports it
}

void add_coroutine_bodies(std::map<std::string, ResolvedInterface>& interfaces) {
    for (auto& [_, iface] : interfaces) {
        std::map<std::string, ResolvedFunction> bodies;
        for (const auto& [name, fn] : iface.functions) {
            if (fn.is_async) bodies.emplace(kCoroPrefix + name, body_of(fn));
        }
        iface.functions.merge(bodies);
        for (auto& [name, ci] : iface.classes) {
            // Appended, since properties name their accessors by index.
            const size_t declared = ci.methods.size();
            for (size_t i = 0; i < declared; ++i) {
                if (ci.methods[i].is_async) ci.methods.push_back(body_of(ci.methods[i]));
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
