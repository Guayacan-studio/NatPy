#include "settle_conversions.h"

namespace natpy::sema {
namespace {

using natpy::ir::ConversionKind;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;

bool is_object(const TypeId& id) { return id.module.empty() && id.name == "object"; }

using TypeOf = std::function<std::optional<ResolvedType>(const TypeId&)>;

void settle_element(TypedNode& element, const TypeId& slot, const TypeOf& type_of) {
    if (element.kind == TypedNodeKind::Unpack) return;  // yields its elements, each converted as it is added
    element.annotations.slot = type_of(slot);
    if (!is_object(slot) || !element.type.has_value() || is_object(element.type->id) || element.type->is_none_marker ||
        element.type->is_type_param) {
        return;
    }
    element.annotations.conversions.set(ConversionKind::Box);
}

void settle(TypedNode& node, const TypeOf& type_of) {
    for (TypedNode& c : node.children) settle(c, type_of);
    if (!node.type.has_value()) return;
    const std::vector<TypeId>& args = node.type->id.args;
    if (node.kind == TypedNodeKind::DictExpr && args.size() == 2) {
        const size_t keys = node.children.size() / 2;  // all the keys, then all the values
        for (size_t i = 0; i < node.children.size(); ++i) settle_element(node.children[i], args[i < keys ? 0 : 1], type_of);
    } else if ((node.kind == TypedNodeKind::ListExpr || node.kind == TypedNodeKind::SetExpr) && args.size() == 1) {
        for (TypedNode& c : node.children) settle_element(c, args[0], type_of);
    }
}

}  // namespace

void settle_display_elements(natpy::ir::TypedModule& module,
                             const std::function<std::optional<ResolvedType>(const TypeId&)>& type_of) {
    settle(module.top_level, type_of);
    for (auto& [name, fn] : module.functions) settle(fn.body, type_of);
    for (auto& [name, def] : module.default_values) settle(def.value, type_of);
}

}  // namespace natpy::sema
