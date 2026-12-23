// protocol_tests.cpp -- the `isinstance(x, P)` tests of a `@runtime_checkable` Protocol whose answer would differ from
// CPython's (docs/01-type-system/runtime-type-info.md §5b).
#include <algorithm>
#include <set>

#include "interface.h"

namespace natpy::sema {

namespace {

const std::string kGetter = "__natpy_get_";
const std::string kSetter = "__natpy_set_";
const std::string kDeleter = "__natpy_del_";

// The attribute a method is the accessor of, or its own name.
std::string attribute_of(const std::string& method) {
    for (const std::string& prefix : {kGetter, kSetter, kDeleter}) {
        if (method.rfind(prefix, 0) == 0) return method.substr(prefix.size());
    }
    return method;
}

void collect_members(const ClassInterface& ci, std::set<std::string>& out) {
    for (const ResolvedFunction& m : ci.methods) out.insert(attribute_of(m.name));
    for (const std::vector<ResolvedField>* fields : {&ci.fields, &ci.class_constants, &ci.class_vars}) {
        for (const ResolvedField& f : *fields) out.insert(f.name);
    }
}

}  // namespace

bool check_protocol_tests(const std::map<std::string, ResolvedInterface>& modules,
                          natpy::diagnostics::DiagnosticSink& diagnostics) {
    const ClassLookup lookup = [&](const TypeId& id) -> const ClassInterface* {
        const auto module = modules.find(id.module);
        if (module == modules.end()) return nullptr;
        const auto cls = module->second.classes.find(id.name);
        return cls != module->second.classes.end() ? &cls->second : nullptr;
    };
    const auto lineage = [&](const TypeId& id) {
        std::vector<const ClassInterface*> out;
        for (const TypeId& c : class_mro(id, lookup)) {
            if (const ClassInterface* ci = lookup(c)) out.push_back(ci);
        }
        return out;
    };
    static const std::set<std::string> kObjectMembers = {"__init__", "__eq__",  "__ne__",   "__hash__",
                                                         "__str__",  "__repr__", "__format__", "__class__"};
    bool ok = true;
    std::set<std::string> reported;
    for (const auto& [module_name, tests] : modules) {
        (void)module_name;
        for (const ProtocolTest& test : tests.protocol_tests) {
            const ClassInterface* proto = lookup(test.protocol);
            if (proto == nullptr) continue;
            std::set<std::string> wanted;
            for (const ClassInterface* p : lineage(test.protocol)) {
                if (p->is_protocol) collect_members(*p, wanted);
            }
            const bool any_value = test.operand.module.empty() && test.operand.name == "object";
            std::vector<std::string> missed;
            std::string derivable;  // the first of them the program itself declares
            for (const auto& [name, iface] : modules) {
                // Of the stdlib, what a program most often holds as `object`.
                if (iface.from_stdlib && name != "builtins") continue;
                for (const auto& [cls_name, ci] : iface.classes) {
                    if (ci.is_protocol || (iface.from_stdlib && cls_name[0] == '_')) continue;
                    const std::vector<const ClassInterface*> bases = lineage(ci.id);
                    const auto derives_from = [&](const TypeId& id) {
                        return std::any_of(bases.begin(), bases.end(), [&](const ClassInterface* b) {
                            return b->id.module == id.module && b->id.name == id.name;
                        });
                    };
                    if (derives_from(test.protocol) || (!any_value && !derives_from(test.operand))) continue;
                    std::set<std::string> has = kObjectMembers;
                    for (const ClassInterface* b : bases) collect_members(*b, has);
                    if (std::includes(has.begin(), has.end(), wanted.begin(), wanted.end())) {
                        missed.push_back(cls_name);
                        if (derivable.empty() && !iface.from_stdlib && !ci.is_value_type) derivable = cls_name;
                    }
                }
            }
            if (missed.empty()) continue;
            std::string names;
            for (const std::string& name : missed) names += (names.empty() ? "'" : ", '") + name + "'";
            const std::string message =
                "isinstance() against '" + proto->name + "' would be False for " + names + ", which " +
                (missed.size() == 1 ? "has its members but does" : "have its members but do") + " not derive from it: " +
                (derivable.empty() ? "" : "write 'class " + derivable + "(" + proto->name + ")', or ") + "test for the class itself";
            const natpy::diagnostics::SourceSpan& at = test.span;
            if (!reported.insert(at.file + ":" + std::to_string(at.line.value_or(0)) + ":" +
                                 std::to_string(at.column.value_or(0))).second) {
                continue;
            }
            diagnostics.emplace_back(natpy::diagnostics::Severity::Error, natpy::diagnostics::Stage::Check, message, at);
            ok = false;
        }
    }
    return ok;
}

}  // namespace natpy::sema
