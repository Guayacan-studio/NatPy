#include "type_facts.h"

#include <set>
#include <string>

namespace natpy::analysis {

namespace {

using natpy::sema::ClassInterface;
using natpy::sema::ResolvedBase;
using natpy::sema::ResolvedField;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;
using natpy::sema::TypeCategory;
using natpy::sema::TypeId;

bool is_plain_builtin(const std::string& n) {
    return n == "str" || n == "bytes" || n == "bytearray" || n == "int" || n == "float" ||
           n == "bool" || n == "complex" || n == "None" || n == "range" || n == "slice";
}

bool is_builtin_container(const std::string& n) {
    return n == "list" || n == "set" || n == "frozenset" || n == "dict" || n == "tuple" ||
           n == "deque" || n == "OrderedDict" || n == "Counter" || n == "defaultdict";
}

// Deterministic-cleanup RT types: destroying them at a different point is
// observable regardless of any `__del__` (a lock unlocks, a file flushes).
bool is_deterministic_cleanup_type(const TypeId& id) {
    if (id.module == "threading") {
        return id.name == "Lock" || id.name == "RLock" || id.name == "Event" ||
               id.name == "Condition" || id.name == "Semaphore" || id.name == "BoundedSemaphore" ||
               id.name == "Barrier";
    }
    if (id.module == "io") {
        return true;  // every io.* object is file-like
    }
    return false;
}

bool observable_rec(const TypeId& id, const std::map<std::string, ResolvedInterface>& ifaces,
                    std::set<std::string>& seen) {
    if (id.is_type_param) {
        return true;  // opaque -- could be anything
    }
    std::string key = canonical_type_id(id);
    if (!seen.insert(key).second) {
        return false;  // already on this path -- contributes nothing new
    }
    if (is_deterministic_cleanup_type(id)) {
        return true;
    }

    if (id.module.empty() || (id.module == "builtins" && (is_plain_builtin(id.name) || is_builtin_container(id.name)))) {
        if (is_plain_builtin(id.name)) {
            return false;
        }
        if (is_builtin_container(id.name)) {
            for (const TypeId& a : id.args) {
                if (observable_rec(a, ifaces, seen)) {
                    return true;
                }
            }
            return false;
        }
        // `object`, `type`, `Callable`, or an unknown builtin: be conservative.
        return true;
    }

    auto mit = ifaces.find(id.module);
    if (mit == ifaces.end()) {
        return true;  // defining module not available here
    }
    auto cit = mit->second.classes.find(id.name);
    if (cit == mit->second.classes.end()) {
        return true;  // class not found
    }
    const ClassInterface& ci = cit->second;
    if (!ci.cpp_includes.empty() || !ci.emit_cpp.empty()) {
        return true;  // hand-written C++ destructor semantics
    }
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__del__") {
            return true;
        }
    }
    for (const ResolvedBase& b : ci.bases) {
        if (observable_rec(b.id, ifaces, seen)) {
            return true;
        }
    }
    for (const ResolvedField& f : ci.fields) {
        const TypeCategory cat = f.type.category;
        const bool ref_like = cat == TypeCategory::Reference || cat == TypeCategory::Interface;
        const bool nontrivial_value = cat == TypeCategory::Value && !f.type.is_native_cpp &&
                                      f.type.id.module.empty() == false;  // a @value_type dataclass
        if ((ref_like || nontrivial_value) && observable_rec(f.type.id, ifaces, seen)) {
            return true;
        }
    }
    return false;
}

}  // namespace

bool has_observable_dtor(const TypeId& id, const std::map<std::string, ResolvedInterface>& interfaces) {
    std::set<std::string> seen;
    return observable_rec(id, interfaces, seen);
}

}  // namespace natpy::analysis
