#include "operand_use.h"

#include <algorithm>
#include <optional>
#include <set>
#include <vector>

namespace natpy::analysis {
namespace {

using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::ir::CallBindingPlan;
using natpy::ir::TypedAnnotations;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;
using natpy::sema::ParamOwnership;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;
using Use = TypedAnnotations::Use;

bool is_name(const AstNode* n, const std::string& id) {
    return n != nullptr && n->kind() == "Name" && n->string_field("id").value_or("") == id;
}

bool is_super_call(const AstNode* n) {
    return n != nullptr && n->kind() == "Call" && is_name(n->child("func"), "super");
}

struct OperandUse {
    const std::map<std::string, ResolvedInterface>& interfaces;
    std::string receiver;  // of the method being walked; empty outside one

    // The signature `call` binds its arguments to, when the checker recorded it.
    const ResolvedFunction* callee(const TypedNode& call) const {
        const TypedAnnotations& a = call.annotations;
        const std::string key = a.callee_qualified_name.value_or(a.callee.has_value() ? a.callee->key : "");
        const size_t sep = key.find("::");
        if (sep == std::string::npos) return nullptr;
        auto [name, arm] = natpy::sema::split_overload_body_key(key.substr(sep + 2));
        auto module = interfaces.find(key.substr(0, sep));
        if (module == interfaces.end()) return nullptr;
        const ResolvedFunction* fn = nullptr;
        if (const size_t dot = name.find('.'); dot == std::string::npos) {
            auto it = module->second.functions.find(name);
            if (it != module->second.functions.end()) fn = &it->second;
        } else if (auto cls = module->second.classes.find(name.substr(0, dot)); cls != module->second.classes.end()) {
            for (const ResolvedFunction& m : cls->second.methods) {
                if (fn == nullptr && m.name == name.substr(dot + 1)) fn = &m;
            }
        }
        const std::optional<size_t> overload = arm.has_value() ? arm : a.selected_overload;
        if (fn == nullptr || !overload.has_value()) return fn;
        return *overload < fn->overloads.size() ? &fn->overloads[*overload] : nullptr;
    }

    static void set(TypedNode& operand, Use use) {
        if (use == Use::Object && !(operand.type.has_value() && is_handle_type(*operand.type))) return;
        operand.annotations.use = use;
    }

    static void each_whole(TypedNode& display) {
        // An unpacked source is read element by element.
        for (TypedNode& c : display.children) {
            if (c.kind != TypedNodeKind::Unpack) set(c, Use::Whole);
        }
    }

    void call_operands(TypedNode& call) const {
        if (call.ast == nullptr) return;
        const TypedAnnotations& a = call.annotations;
        // The pieces of a format read an argument as often as the template names it.
        if (a.str_format.has_value() || a.percent_format) return;
        const AstNode* func = call.ast->child("func");
        const AstNode* receiver_ast = func != nullptr && func->kind() == "Attribute" ? func->child("value") : nullptr;
        const bool binds = a.call_binding.has_value();
        const bool passes = (is_name(func, "print") || is_name(func, "next")) && !a.callee_name_rebound;
        const ResolvedFunction* fn = binds ? callee(call) : nullptr;
        for (TypedNode& c : call.children) {
            if (c.ast == nullptr || c.ast == func) continue;
            if (c.ast == receiver_ast) {
                if (!is_super_call(receiver_ast)) set(c, Use::Object);
                continue;
            }
            if (c.annotations.is_spread_arg) continue;  // read item by item
            if (!binds) {
                if (passes || a.calls_value || a.callee_name_rebound) set(c, Use::Whole);
                continue;
            }
            const CallBindingPlan& plan = *a.call_binding;
            const auto& slots = plan.args_in_param_order;
            const auto slot = std::find(slots.begin(), slots.end(), c.ast);
            if (slot != slots.end()) {
                const size_t i = static_cast<size_t>(slot - slots.begin());
                const bool lent = fn != nullptr && i < fn->params.size() && fn->params[i].ownership == ParamOwnership::Borrowed;
                set(c, lent ? Use::Object : Use::Whole);
                // A borrowed parameter takes nothing over, unless the argument is converted into a new object first.
                using natpy::ir::ConversionKind;
                const bool converted = c.annotations.conversions.has(ConversionKind::Tuple) ||
                                       c.annotations.conversions.has(ConversionKind::Variance);
                if (lent && !converted) c.annotations.consume = TypedAnnotations::Consume::Copy;
                continue;
            }
            const bool collected =
                std::find(plan.vararg_args.begin(), plan.vararg_args.end(), c.ast) != plan.vararg_args.end() ||
                std::any_of(plan.kwarg_args.begin(), plan.kwarg_args.end(), [&](const auto& kw) { return kw.second == c.ast; });
            if (collected) set(c, Use::Whole);
        }
    }

    void compare_operands(TypedNode& compare) const {
        if (compare.ast == nullptr || compare.children.size() != 2) return;
        const std::vector<AstValue>& ops = compare.ast->list("ops");
        if (ops.empty() || !ops[0].is_node()) return;
        const std::string& op = ops[0].as_node().kind();
        // `x in c` passes `x` to the container.
        // A comparison by value or by Python's `==` is a call too, and one at a common class converts its operand into a
        // handle of that class.
        using Rule = TypedAnnotations::ComparePair::Rule;
        const auto& pairs = compare.annotations.compare_pairs;
        const bool passes = !pairs.empty() && (pairs[0].rule == Rule::ByValue || pairs[0].rule == Rule::DynamicEq ||
                                               !pairs[0].left.conversions.empty());
        if (op == "In" || op == "NotIn" || passes) set(compare.children[0], Use::Whole);
    }

    // Whether the closure `n` reads the receiver of the method around it, itself or through a closure inside it.
    bool reads_self(const TypedNode& n) const {
        const AstNode* closure = n.annotations.intrinsic_adapter_ast != nullptr ? n.annotations.intrinsic_adapter_ast.get() : n.ast;
        return !receiver.empty() && closure != nullptr && mentions_receiver(*closure);
    }
    bool mentions_receiver(const AstNode& n) const {
        if (is_name(&n, receiver) || is_super_call(&n)) return true;
        if (n.kind() == "Lambda" || n.kind() == "FunctionDef") {
            // A parameter of that name hides it.
            const AstNode* args = n.child("args");
            for (const char* list : {"posonlyargs", "args", "kwonlyargs"}) {
                if (args == nullptr) break;
                for (const AstValue& a : args->list(list)) {
                    if (a.is_node() && a.as_node().string_field("arg").value_or("") == receiver) return false;
                }
            }
        }
        for (const auto& [name, value] : n.fields()) {
            if (value.is_node() && mentions_receiver(value.as_node())) return true;
            if (!value.is_list()) continue;
            for (const AstValue& item : value.as_list()) {
                if (item.is_node() && mentions_receiver(item.as_node())) return true;
            }
        }
        return false;
    }

    void visit(TypedNode& n) {
        for (TypedNode& c : n.children) visit(c);
        switch (n.kind) {
            case TypedNodeKind::Call:
                call_operands(n);
                break;
            case TypedNodeKind::ListExpr:
            case TypedNodeKind::SetExpr:
            case TypedNodeKind::TupleExpr:
            case TypedNodeKind::DictExpr:
                each_whole(n);
                break;
            case TypedNodeKind::Subscript:
                if (!n.children.empty()) set(n.children[0], Use::Object);
                break;
            case TypedNodeKind::Compare:
                compare_operands(n);
                break;
            case TypedNodeKind::Lambda:
            case TypedNodeKind::FunctionDef:
                n.annotations.closure_reads_self = reads_self(n);
                break;
            case TypedNodeKind::Return: {
                if (n.children.empty()) break;
                TypedNode* read = &n.children[0];
                // `.value` of an enum whose members are plain numbers or strings is the member itself.
                if (read->kind == TypedNodeKind::Attribute && read->annotations.conversions.empty() && !read->children.empty()) {
                    read = &read->children[0];
                }
                TypedNode& value = *read;
                TypedAnnotations& a = value.annotations;
                if (value.kind == TypedNodeKind::Name && a.consume == TypedAnnotations::Consume::Move && a.conversions.empty() &&
                    !a.narrowed_from.has_value()) {
                    a.consume = TypedAnnotations::Consume::Return;
                }
                break;
            }
            default:
                break;
        }
    }
};

}  // namespace

bool is_handle_type(const natpy::sema::ResolvedType& t) {
    return !t.is_native_cpp && !t.is_type_param && !t.is_none_marker && !t.is_generator &&
           t.category != natpy::sema::TypeCategory::Value;
}

void run_operand_use(natpy::ir::TypedModule& module, const std::map<std::string, ResolvedInterface>& interfaces) {
    OperandUse pass{interfaces, ""};
    pass.visit(module.top_level);
    for (auto& [name, body] : module.functions) {
        pass.receiver = body.receiver_name;
        pass.visit(body.body);
    }
    pass.receiver.clear();
    for (auto& [ast, value] : module.default_values) pass.visit(value.value);
}

}  // namespace natpy::analysis
