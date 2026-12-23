#include "redefinitions.h"

#include "validate.h"

namespace natpy::sema {

namespace {
bool is_tracked_dunder(const std::string& name) {
    static const std::set<std::string> names = {
        "__bool__",      "__len__",      "__ne__",       "__eq__",      "__lt__",      "__le__",       "__gt__",
        "__ge__",        "__radd__",     "__rsub__",     "__rmul__",    "__rtruediv__", "__rfloordiv__", "__rmod__",
        "__rpow__",      "__rmatmul__",  "__rand__",     "__ror__",     "__rxor__",    "__rlshift__",  "__rrshift__",
        "__rdivmod__",   "__iadd__",     "__isub__",     "__imul__",    "__itruediv__", "__ifloordiv__", "__imod__",
        "__ipow__",      "__imatmul__",  "__iand__",     "__ior__",     "__ixor__",    "__ilshift__",  "__irshift__",
    };
    return names.count(name) != 0;
}

bool is_static_like(const ResolvedFunction& m) { return m.is_static || m.is_classmethod; }

bool is_tracked(const ResolvedFunction& m) {
    if (is_private_method(m)) return false;
    if (is_static_like(m)) return m.name != "__new__" && m.name != "__init_subclass__" && m.name != "__class_getitem__";
    return is_tracked_dunder(m.name);
}

std::string key(const TypeId& id, const std::string& name) { return id.module + "::" + id.name + "." + name; }

bool may_be_subclassed(const ClassInterface& ci) {
    return !ci.is_final && !ci.is_value_type && ci.enum_kind == EnumKind::None;
}
}  // namespace

std::set<std::string> redefined_methods(const std::map<std::string, ResolvedInterface>& modules) {
    const ClassLookup lookup = [&](const TypeId& id) -> const ClassInterface* {
        auto mod = modules.find(id.module.empty() ? "builtins" : id.module);
        if (mod == modules.end()) return nullptr;
        auto cls = mod->second.classes.find(id.name);
        return cls != mod->second.classes.end() ? &cls->second : nullptr;
    };
    std::set<std::string> out;
    for (const auto& [module, iface] : modules) {
        for (const auto& [name, ci] : iface.classes) {
            if (ci.is_value_type || ci.enum_kind != EnumKind::None || ci.bases.empty()) continue;
            std::set<std::string> own;
            for (const ResolvedFunction& m : ci.methods) {
                if (is_tracked(m)) own.insert(m.name);
            }
            const std::vector<TypeId> mro = class_mro(ci.id, lookup);
            // Of two bases that have a static or class method, the class takes the first one's.
            std::set<std::string> taken;
            if (ci.bases.size() > 1) {
                for (size_t i = 1; i < mro.size(); ++i) {
                    const ClassInterface* c = lookup(mro[i]);
                    if (c == nullptr) continue;
                    for (const ResolvedFunction& m : c->methods) {
                        if (is_static_like(m) && is_tracked(m) && !taken.insert(m.name).second) own.insert(m.name);
                    }
                }
            }
            for (size_t i = 1; i < mro.size(); ++i) {
                const ClassInterface* c = lookup(mro[i]);
                if (c == nullptr) continue;
                for (const std::string& m : own) out.insert(key(c->id, m));
            }
        }
    }
    return out;
}

void record_redefinitions(ResolvedInterface& iface, const std::set<std::string>& redefined, bool own, bool open) {
    for (auto& [name, ci] : iface.classes) {
        ci.redefined_below.clear();
        ci.open_below = open && may_be_subclassed(ci);
        const std::string prefix = key(ci.id, "");
        for (auto it = redefined.lower_bound(prefix); it != redefined.end() && it->rfind(prefix, 0) == 0; ++it) {
            ci.redefined_below.insert(it->substr(prefix.size()));
        }
        if (!own) continue;
        for (ResolvedFunction& m : ci.methods) {
            m.has_static_slot = is_static_like(m) && is_tracked(m) && m.type_params.empty() && m.overloads.empty() &&
                                may_be_redefined_below(ci, m.name);
            // Only for a subclass this program has: every `+` of the class would pay for it.
            m.has_reflected_slot = m.params.size() == 1 && m.type_params.empty() && m.overloads.empty() &&
                                   !ci.is_value_type && ci.redefined_below.count(reflected_dunder(m.name)) != 0;
        }
    }
}

bool truth_is_dynamic(const ClassInterface& ci, const ClassLookup& lookup) {
    const bool below_bool = may_be_redefined_below(ci, "__bool__");
    if (!below_bool && !may_be_redefined_below(ci, "__len__")) return false;
    bool has_len = false;
    for (const TypeId& id : class_mro(ci.id, lookup)) {
        const ClassInterface* c = lookup(id);
        if (c == nullptr) continue;
        for (const ResolvedFunction& m : c->methods) {
            if (m.name == "__bool__") return false;
            has_len = has_len || m.name == "__len__";
        }
    }
    return below_bool || !has_len;
}

std::string reflected_dunder(const std::string& name) {
    static const std::set<std::string> arithmetic = {
        "__add__", "__sub__", "__mul__", "__truediv__", "__floordiv__", "__mod__", "__pow__",
        "__matmul__", "__and__", "__or__", "__xor__", "__lshift__", "__rshift__", "__divmod__"};
    return arithmetic.count(name) != 0 ? "__r" + name.substr(2) : std::string();
}

bool may_be_redefined_below(const ClassInterface& ci, const std::string& name) {
    return ci.open_below || ci.redefined_below.count(name) != 0;
}

}  // namespace natpy::sema
