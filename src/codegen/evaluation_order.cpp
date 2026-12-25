#include "evaluation_order.h"

#include "../analysis/operand_use.h"

#include <algorithm>

namespace natpy::codegen {

using namespace natpy::frontend;
using namespace natpy::ir;
using namespace natpy::sema;

namespace {
bool is_builtins_module(const std::string& module) {
    return module.empty() || module == "builtins" || module == "natpy_stdlib.builtins";
}
}  // namespace

bool is_python_int_operand(const std::optional<ResolvedType>& t) {
    return t.has_value() && !t->nullable && !t->is_type_param && !t->is_native_cpp &&
           t->category == TypeCategory::Value && (t->id.module.empty() || t->id.module == "builtins") &&
           (t->id.name == "int" || t->id.name == "bool");
}

bool is_python_float_operand(const std::optional<ResolvedType>& t) {
    return t.has_value() && !t->nullable && !t->is_type_param && !t->is_native_cpp &&
           t->category == TypeCategory::Value && (t->id.module.empty() || t->id.module == "builtins") &&
           t->id.name == "float";
}

bool is_side_effect_free_leaf(const TypedNode& n) {
    if (n.kind == TypedNodeKind::Name || n.kind == TypedNodeKind::Constant) return true;
    if (n.kind == TypedNodeKind::UnaryOp) {
        // `-1.0` / `+3`: a sign over a numeric literal is a plain constant (never a user `__neg__`).
        if (n.ast == nullptr || n.children.size() != 1 || n.children[0].kind != TypedNodeKind::Constant) return false;
        const AstNode* op = n.ast->child("op");
        if (op == nullptr || (op->kind() != "USub" && op->kind() != "UAdd")) return false;
        const AstNode* operand = n.children[0].ast;
        const AstValue* v = operand != nullptr ? operand->get("value") : nullptr;
        return v != nullptr && !v->is_null() && !v->is_bool() && (v->is_int() || v->is_double());
    }
    if (n.kind == TypedNodeKind::TupleExpr && !n.children.empty()) {
        // A nested display (an `Unpack` element is not a leaf, so it fails the walk).
        for (const TypedNode& c : n.children) {
            if (!is_side_effect_free_leaf(c)) return false;
        }
        return true;
    }
    return false;
}

bool is_super_zero_arg_call_ast(const AstNode* expr) {
    if (expr == nullptr || expr->kind() != "Call") return false;
    const AstNode* f = expr->child("func");
    return f != nullptr && f->kind() == "Name" && f->string_field("id").value_or("") == "super";
}

bool display_has_unpack(const TypedNode& node) {
    for (const TypedNode& c : node.children) {
        if (c.kind == TypedNodeKind::Unpack) return true;
    }
    return false;
}

namespace {

// `a + b` of two plain, non-nullable `str`s.
bool is_str_sum(const TypedNode& n) {
    const AstNode* op = n.kind == TypedNodeKind::BinOp && n.ast != nullptr ? n.ast->child("op") : nullptr;
    return op != nullptr && op->kind() == "Add" && n.children.size() == 2 && !n.annotations.resolved_dunder.has_value() &&
           n.annotations.conversions.empty() &&
           std::all_of(n.children.begin(), n.children.end(), [](const TypedNode& c) {
               return c.type.has_value() && !c.type->nullable && !c.type->is_generator && !c.type->is_type_param &&
                      is_builtins_module(c.type->id.module) && c.type->id.name == "str";
           });
}

}  // namespace

std::vector<const TypedNode*> str_sum_leaves(const TypedNode& n) {
    if (!is_str_sum(n)) return {};
    std::vector<const TypedNode*> leaves{&n.children[1]};
    const TypedNode* left = &n.children[0];
    for (; is_str_sum(*left); left = &left->children[0]) leaves.push_back(&left->children[1]);
    leaves.push_back(left);
    std::reverse(leaves.begin(), leaves.end());
    return leaves;
}

bool repeats_list_literal(const TypedNode& node) {
    if (node.kind != TypedNodeKind::BinOp || node.children.size() != 2) return false;
    const TypedNode& list = node.children[0];
    const std::optional<ResolvedType>& count = node.children[1].type;
    const std::optional<natpy::ir::CalleeRef>& callee = node.annotations.callee;
    return list.kind == TypedNodeKind::ListExpr && !list.children.empty() && !display_has_unpack(list) &&
           !node.annotations.dunder_reflected && !node.children[1].annotations.conversions.has(ConversionKind::ExactCast) &&
           callee.has_value() && callee->kind == natpy::ir::CalleeRef::Kind::Function &&
           (callee->key == "builtins::list.__mul__" || callee->key == "natpy_stdlib.builtins::list.__mul__") &&
           count.has_value() && !count->nullable && count->id.module.empty() && count->id.name == "int";
}

void collect_embedded_named_exprs(const TypedNode& node, std::vector<const TypedNode*>& out) {
    if (node.kind == TypedNodeKind::Lambda) return;
    if (node.kind == TypedNodeKind::NamedExpr) {
        out.push_back(&node);
        return;
    }
    for (const TypedNode& c : node.children) collect_embedded_named_exprs(c, out);
}

void add_walrus_targets(const TypedNode& node, std::set<std::string>& out) {
    std::vector<const TypedNode*> walruses;
    collect_embedded_named_exprs(node, walruses);
    for (size_t i = 0; i < walruses.size(); ++i) {
        const TypedNode* w = walruses[i];
        if (w->ast != nullptr) {
            if (const AstNode* t = w->ast->child("target"); t != nullptr) {
                out.insert(t->string_field("id").value_or(""));
            }
        }
        for (const TypedNode& c : w->children) collect_embedded_named_exprs(c, walruses);
    }
}

void EvalFacts::merge(const EvalFacts& o) {
    if (static_cast<int>(o.effect) > static_cast<int>(effect)) effect = o.effect;
    if (!o.raises.empty()) raises = raises.empty() || raises == o.raises ? o.raises : "*";
}

bool order_shows(const std::vector<EvalFacts>& facts) {
    size_t effectful = 0;
    size_t reactive = 0;
    std::string raises;
    bool raises_differ = false;
    for (const EvalFacts& f : facts) {
        if (f.effect == EvalEffect::Effectful) ++effectful;
        if (!f.inert()) ++reactive;
        if (f.raises.empty()) continue;
        raises_differ = raises_differ || (!raises.empty() && (raises != f.raises || raises == "*"));
        raises = f.raises;
    }
    return (effectful > 0 && reactive > 1) || raises_differ;
}

// Whether comparing two values of type `id` may call a user's `__eq__`/`__lt__`, its own or an element's.
bool compares_with_user_code(const TypeId& id) {
    if (id.is_type_param || id.name == "object") return true;
    if (!id.module.empty() && !is_builtins_module(id.module)) return true;
    return std::any_of(id.args.begin(), id.args.end(), compares_with_user_code);
}

namespace {

bool type_is_user_class(const std::optional<ResolvedType>& t) {
    return t.has_value() && !t->is_generator && !t->id.name.empty() && !is_builtins_module(t->id.module) &&
           (t->category == TypeCategory::Reference || t->category == TypeCategory::Value ||
            t->category == TypeCategory::Interface);
}

bool positive_literal(const TypedNode& n) {
    const AstValue* v = n.kind == TypedNodeKind::Constant && n.ast != nullptr ? n.ast->get("value") : nullptr;
    return v != nullptr && !v->is_bool() &&
           ((v->is_int() && v->as_int() > 0) || (v->is_double() && v->as_double() > 0));
}

// Whether C++ evaluates the operands `slots` gives in their order by itself: an initializer list, or the aggregate a
// repeated list literal is. A `std::tuple`'s braces call a constructor, whose arguments MSVC evaluates right to left.
bool cpp_sequences(const TypedNode& n) {
    switch (n.kind) {
        case TypedNodeKind::ListExpr:
        case TypedNodeKind::SetExpr:
        case TypedNodeKind::JoinedStr:
            return true;
        case TypedNodeKind::BinOp:
            return repeats_list_literal(n);
        default:
            return false;
    }
}

bool is_comprehension(const TypedNode& n) {
    return n.kind == TypedNodeKind::ListComp || n.kind == TypedNodeKind::SetComp || n.kind == TypedNodeKind::DictComp;
}

// Whether `n` contains a loop: a comprehension, or a call that consumes one.
bool builds_in_statements(const TypedNode& n) {
    return n.kind != TypedNodeKind::Lambda &&
           (is_comprehension(n) || std::any_of(n.children.begin(), n.children.end(), builds_in_statements));
}

// `sum`/`any`/`all`/`min`/`max` of the builtins over a comprehension of numbers or strings, whose own work nobody sees.
bool folds_comprehension(const TypedNode& call) {
    static const std::set<std::string> kFolds = {"builtins::sum", "builtins::any", "builtins::all", "builtins::min",
                                                 "builtins::max"};
    if (!call.annotations.callee.has_value() || kFolds.count(call.annotations.callee->key) == 0 || call.children.empty() ||
        call.children[0].kind != TypedNodeKind::ListComp || call.children[0].children.empty()) {
        return false;
    }
    const std::optional<ResolvedType>& item = call.children[0].children.back().type;
    const bool plain = item.has_value() && !item->is_generator && !item->is_type_param && !type_is_user_class(item) &&
                       (is_python_float_or_int(item) || (!item->nullable && item->id.name == "str"));
    return plain && std::all_of(call.children.begin() + 1, call.children.end(),
                                [](const TypedNode& c) { return c.kind == TypedNodeKind::Constant; });
}

}  // namespace

// Whether a value of type `t` holds what its owner may change: any reference but an immutable builtin, a tuple of one.
static bool looks_inside(const ResolvedType& t) {
    static const std::set<std::string> kFixed = {"str", "bytes", "range"};
    const std::function<bool(const TypeId&)> inside = [&](const TypeId& id) {
        const bool builtin = id.module.empty() || is_builtins_module(id.module);
        if (builtin && (id.name == "int" || id.name == "float" || id.name == "bool" || kFixed.count(id.name) != 0)) return false;
        if (id.module.empty() && id.name == "tuple") return std::any_of(id.args.begin(), id.args.end(), inside);
        return true;
    };
    return !t.is_none_marker && !t.is_native_cpp && inside(t.id);
}

bool reads_length(const TypedNode& call) {
    const AstNode* func = call.ast != nullptr ? call.ast->child("func") : nullptr;
    if (func == nullptr || func->kind() != "Name" || func->string_field("id").value_or("") != "len" ||
        call.annotations.callee_name_rebound || call.children.size() != 1 || !call.children[0].type.has_value()) {
        return false;
    }
    const ResolvedType& t = *call.children[0].type;
    static const std::set<std::string> kSized = {"list", "dict", "set", "frozenset", "str", "bytes", "bytearray",
                                                 "_VarTuple"};
    return !t.nullable && !t.is_generator && is_builtins_module(t.id.module) && kSized.count(t.id.name) != 0;
}

EvalEffect EvaluationOrder::effect(const TypedNode& n, const std::set<std::string>& rebound) const {
    const EvalFacts f = facts(n, rebound);
    return f.raises.empty() ? f.effect : EvalEffect::Effectful;
}

EvalFacts EvaluationOrder::facts(const TypedNode& n, const std::set<std::string>& rebound) const {
    static const EvalFacts kInert;
    static const EvalFacts kObserving{EvalEffect::Observing, ""};
    static const EvalFacts kEffectful{EvalEffect::Effectful, ""};
    auto children = [&](EvalFacts own = {}) {
        for (const TypedNode& c : n.children) own.merge(facts(c, rebound));
        return own;
    };
    auto any_user_operand = [&]() {
        for (const TypedNode& c : n.children) {
            if (!c.type.has_value()) continue;
            const bool object = c.type->id.module.empty() && c.type->id.name == "object";  // of whatever class
            if (object || c.type->is_type_param || type_is_user_class(c.type)) return true;
        }
        return false;
    };
    // An operator that looks inside a list, a dict or a set sees what a later operand does to it.
    auto contents = [&]() {
        for (const TypedNode& c : n.children) {
            if (c.type.has_value() && looks_inside(*c.type)) return children(kObserving);
        }
        return children();
    };
    if (evaluated_(n)) return kInert;
    if (n.annotations.conversions.has(ConversionKind::Unbox)) return kEffectful;
    // A type parameter's value may be a None no `object` slot takes.
    if (n.annotations.conversions.has(ConversionKind::Box) && n.type.has_value() && n.type->is_type_param) {
        return kEffectful;
    }
    switch (n.kind) {
        case TypedNodeKind::Constant:
        case TypedNodeKind::Lambda:
            return kInert;
        case TypedNodeKind::Name: {
            if (n.ast == nullptr) return kObserving;
            std::string id = n.ast->string_field("id").value_or("");
            if (rebound.count(id) != 0) return kObserving;
            // A module variable (read directly, or through a `global` declaration) another function may rebind;
            // functions, classes and modules may not. A local that shares a module variable's name is only
            // treated alike, at the cost of a copy.
            if (own_.variables.count(id) != 0) return kObserving;
            return kInert;
        }
        case TypedNodeKind::Attribute:
            // A property runs its getter; a plain field (or a module/class attribute) is a read.
            if (n.annotations.callee.has_value()) return kEffectful;
            if (n.annotations.enum_member_access) return children();  // a constant
            return children(kObserving);
        case TypedNodeKind::BinOp: {
            if (n.annotations.resolved_dunder.has_value() || any_user_operand()) return kEffectful;
            const AstNode* op = n.ast != nullptr ? n.ast->child("op") : nullptr;
            const std::string opk = op != nullptr ? op->kind() : std::string();
            // Division and modulo raise on zero, a shift on a negative count, a power on 0 ** -1.
            if (opk == "Div" || opk == "FloorDiv" || opk == "Mod" || opk == "LShift" || opk == "RShift") {
                if (n.children.size() != 2 || n.annotations.percent_format) return kEffectful;
                if (positive_literal(n.children[1])) return children();
                return children({EvalEffect::Inert, opk});
            }
            if (opk == "Pow" && n.children.size() == 2 && positive_literal(n.children[1]) &&
                n.children[1].ast->get("value")->is_int() && is_python_float_or_int(n.children[0].type)) {
                // Only its overflow raises, with one message per result type.
                return children({EvalEffect::Inert, is_python_int_operand(n.children[0].type) ? "int **" : "float **"});
            }
            if (opk == "Pow" || opk == "MatMult") return kEffectful;
            return contents();
        }
        case TypedNodeKind::UnaryOp:
            if (n.annotations.resolved_dunder.has_value() || any_user_operand()) return kEffectful;
            return contents();
        case TypedNodeKind::Compare: {
            if (n.ast != nullptr) {
                const std::vector<AstValue>& ops = n.ast->list("ops");
                if (std::all_of(ops.begin(), ops.end(), [](const AstValue& op) {
                        return op.is_node() && (op.as_node().kind() == "Is" || op.as_node().kind() == "IsNot");
                    })) {
                    return children();
                }
            }
            if (n.annotations.resolved_dunder.has_value()) return kEffectful;
            for (const TypedNode& c : n.children) {
                if (c.type.has_value() && (type_is_user_class(c.type) || compares_with_user_code(c.type->id))) {
                    return kEffectful;
                }
            }
            if (n.ast != nullptr) {
                for (const AstValue& opv : n.ast->list("ops")) {
                    if (opv.is_node() && (opv.as_node().kind() == "In" || opv.as_node().kind() == "NotIn")) {
                        return kEffectful;  // a container's __contains__ / its elements' __eq__
                    }
                }
            }
            return contents();
        }
        case TypedNodeKind::BoolOp:
        case TypedNodeKind::IfExp:  // tests an operand's `__bool__`
            return any_user_operand() ? kEffectful : contents();
        case TypedNodeKind::TupleExpr:
        case TypedNodeKind::ListExpr:
        case TypedNodeKind::SliceExpr:
            return children();
        case TypedNodeKind::SetExpr:
        case TypedNodeKind::DictExpr:
        case TypedNodeKind::JoinedStr:
            // Hashing a key / formatting a value may run user code.
            return any_user_operand() ? kEffectful : contents();
        case TypedNodeKind::Subscript: {
            // An unchecked read of a region's hoisted storage cannot raise: it only reads memory.
            if (reads_hoisted_storage_(n)) return children(kObserving);
            const bool load = n.ast != nullptr && n.ast->child("ctx") != nullptr && n.ast->child("ctx")->kind() == "Load";
            if (load && n.children.size() == 2 && n.children[0].type.has_value() && !n.children[0].type->nullable &&
                is_builtin_list_type(n.children[0].type->id) && is_python_int_operand(n.children[1].type)) {
                return children({EvalEffect::Observing, "list index"});
            }
            // `kv[0]`: a member of a fixed tuple, picked at compile time.
            if (load && n.children.size() == 2 && n.children[0].type.has_value() && !n.children[0].type->nullable &&
                n.children[0].type->id.module.empty() && n.children[0].type->id.name == "tuple" &&
                is_side_effect_free_leaf(n.children[1]) && n.children[1].kind != TypedNodeKind::Name) {
                return children();
            }
            return kEffectful;
        }
        case TypedNodeKind::ListComp:
        case TypedNodeKind::SetComp:
        case TypedNodeKind::DictComp: {
            // One whose every clause S5.5 froze changes no container; what is left is what its parts do.
            const size_t clauses = n.ast != nullptr ? n.ast->list("generators").size() : 0;
            if (clauses == 0 || clauses > 31 || n.annotations.frozen_clauses != (uint32_t{1} << clauses) - 1) {
                return kEffectful;
            }
            EvalFacts own = kObserving;
            for (const TypedNode& c : n.children) {
                const AstNode* func = c.kind == TypedNodeKind::Call && c.ast != nullptr ? c.ast->child("func") : nullptr;
                const std::string view = func != nullptr ? func->string_field("attr").value_or("") : "";
                const bool dict_view = (view == "items" || view == "keys" || view == "values") && !c.children.empty() &&
                                       c.children[0].type.has_value() && c.children[0].type->id.name == "dict" &&
                                       is_builtins_module(c.children[0].type->id.module);
                if (dict_view || c.annotations.is_range_ctor_call) {
                    for (const TypedNode& part : c.children) own.merge(facts(part, rebound));
                } else {
                    own.merge(facts(c, rebound));
                }
            }
            return own;
        }
        case TypedNodeKind::Call:
            if (reads_length(n)) return children(kObserving);
            if (folds_comprehension(n)) {
                const std::string& key = n.annotations.callee->key;
                return children({EvalEffect::Observing, key == "builtins::min" || key == "builtins::max" ? key : ""});
            }
            return computes_numbers(n) ? children({EvalEffect::Inert, "*"}) : kEffectful;
        default:
            return kEffectful;
    }
}

// `math.f(x, ...)` of the stdlib's `math` on plain numbers: a value or an exception, nothing else.
bool EvaluationOrder::computes_numbers(const TypedNode& call) const {
    if (!call.annotations.callee.has_value() || !call.annotations.callee->key.starts_with("math::") ||
        !is_python_float_or_int(call.type) ||
        !std::all_of(call.children.begin(), call.children.end(),
                     [](const TypedNode& c) { return is_python_float_or_int(c.type); })) {
        return false;
    }
    auto math = ctx_.all_interfaces->find("math");
    return math != ctx_.all_interfaces->end() && math->second.from_stdlib;
}

// A method's receiver that is a new handle, called on a class of the program: C++ evaluates `recv` before the
// arguments of `recv->m(...)`, and the handle lives to the end of the call.
bool EvaluationOrder::receiver_is_sequenced(const TypedNode& call) const {
    const AstNode* func = call.ast != nullptr ? call.ast->child("func") : nullptr;
    if (func == nullptr || func->kind() != "Attribute" || call.children.empty() || !call.annotations.callee.has_value()) {
        return false;
    }
    const TypedNode& recv = call.children[0];
    const bool fresh = recv.kind == TypedNodeKind::BinOp ||
                       (recv.kind == TypedNodeKind::Call && recv.annotations.callee.has_value());
    return fresh && recv.ast == func->child("value") && recv.type.has_value() && !recv.type->nullable &&
           !recv.type->is_type_param && recv.type->category == TypeCategory::Reference &&
           !is_builtins_module(recv.type->id.module) && recv.annotations.conversions.empty() &&
           !recv.annotations.narrowed_from.has_value() && find_class_interface(recv.type->id, ctx_) != nullptr;
}

// The operands of `node` that C++ may evaluate in another order than Python, in Python's order; empty when
// the lowering already sequences them (a braced display, `&&`/`||`, a ternary) or the shape is not one this
// knows.
std::vector<const TypedNode*> EvaluationOrder::slots(const TypedNode& node) const {
    std::vector<const TypedNode*> slots;
    if (node.ast == nullptr) return slots;
    const AstNode* ctx = node.ast->child("ctx");
    if (ctx != nullptr && ctx->kind() != "Load") return slots;  // a store/del target is not a value
    switch (node.kind) {
        case TypedNodeKind::BinOp:
            slots = str_sum_leaves(node);
            if (slots.size() >= 3) return slots;
            slots.clear();
            [[fallthrough]];
        case TypedNodeKind::SliceExpr:
        case TypedNodeKind::Subscript:
            for (const TypedNode& c : node.children) slots.push_back(&c);
            return slots;
        case TypedNodeKind::DictExpr: {
            // `{k0: v0, k1: v1}`: children are every key, then every value; each entry is a `std::pair`
            // constructor, whose braced arguments MSVC evaluates right to left. A `**src` display is built
            // entry by entry already.
            if (display_has_unpack(node) || node.children.size() % 2 != 0) return slots;
            const size_t n = node.children.size() / 2;
            for (size_t i = 0; i < n; ++i) {
                slots.push_back(&node.children[i]);
                slots.push_back(&node.children[n + i]);
            }
            return slots;
        }
        case TypedNodeKind::Compare:
            for (const TypedNode& c : node.children) slots.push_back(&c);
            // A chain evaluates its later operands only while it holds.
            if (slots.size() > 2) slots.resize(2);
            return slots;
        case TypedNodeKind::ListExpr:
        case TypedNodeKind::TupleExpr:
        case TypedNodeKind::SetExpr:
            if (display_has_unpack(node)) return slots;
            for (const TypedNode& c : node.children) slots.push_back(&c);
            return slots;
        case TypedNodeKind::JoinedStr:
        case TypedNodeKind::EmitCppExpr:
            for (const TypedNode& c : node.children) slots.push_back(&c);
            return slots;
        case TypedNodeKind::Attribute:
        case TypedNodeKind::UnaryOp:
        case TypedNodeKind::NamedExpr:
        case TypedNodeKind::BoolOp:
        case TypedNodeKind::IfExp:
            // The operand every path evaluates, before anything else.
            if (!node.children.empty()) slots.push_back(&node.children[0]);
            return slots;
        case TypedNodeKind::Call:
            break;
        default:
            return slots;
    }
    const AstNode* func = node.ast->child("func");
    const bool value_callee = node.annotations.calls_value || (node.annotations.attr_dunder_call && func != nullptr &&
                                                               func->kind() != "Name" && func->kind() != "Attribute");
    if (func == nullptr || (func->kind() != "Name" && func->kind() != "Attribute" && !value_callee)) return {};
    std::map<const AstNode*, const TypedNode*> by_ast;
    for (const TypedNode& c : node.children) by_ast.emplace(c.ast, &c);
    std::set<const TypedNode*> placed;
    auto place = [&](const AstNode* a) {
        if (a == nullptr) return false;
        if (a->kind() == "Starred" && by_ast.count(a) == 0) a = a->child("value");
        auto it = by_ast.find(a);
        if (it == by_ast.end()) return false;
        slots.push_back(it->second);
        placed.insert(it->second);
        return true;
    };
    if (value_callee) {
        place(func);
    } else if (func->kind() == "Attribute") {
        const AstNode* recv = func->child("value");
        if (recv != nullptr && is_super_zero_arg_call_ast(recv)) {
            // `super().m(...)` has no receiver value. A walrus among its arguments is evaluated ahead of the
            // call by that lowering itself (walrus_prebound_names_), which this must not reorder.
            for (const TypedNode& c : node.children) {
                std::vector<const TypedNode*> walruses;
                collect_embedded_named_exprs(c, walruses);
                if (!walruses.empty()) return {};
            }
        } else if (recv != nullptr && by_ast.count(recv) != 0) {
            place(recv);  // `module.f(...)` / `Class.f(...)` has no receiver child at all
        }
    }
    for (const AstNode* a : positional_args(node)) {
        if (!place(a)) return {};
    }
    for (const AstValue& kv : node.ast->list("keywords")) {
        if (!kv.is_node() || !place(kv.as_node().child("value"))) return {};
    }
    // A child of unknown position (an already-typed callee, a synthesized operand) must not be reordered
    // against the others.
    for (const TypedNode& c : node.children) {
        if (placed.count(&c) == 0 && !(c.ast != nullptr && is_super_zero_arg_call_ast(c.ast))) {
            std::set<std::string> none;
            if (effect(c, none) != EvalEffect::Inert) return {};
        }
    }
    return slots;
}

// `n` reads a handle out of a field (through a chain of fields rooted at a name) or a module variable, and the
// store-effects analysis did not pin it (`pin_read` is also unset under -fno-store-effect-pins): nothing the
// rest of the expression runs releases it, so the evaluation-order local may borrow its pointee. A read through
// a temporary (`f().field`), a narrowed or nullable one, a converted one and a value type are kept as owning.
bool EvaluationOrder::unpinned_handle_read(const TypedNode& n) const {
    const TypedAnnotations& a = n.annotations;
    if (a.pin_read || a.narrowed_from.has_value() || a.conversions.has(ConversionKind::Variance) ||
        a.conversions.has(ConversionKind::Tuple) || a.conversions.boxes() || a.conversions.has(ConversionKind::ExactCast) ||
        a.conversions.has(ConversionKind::NoneResult) || a.gives_up()) {
        return false;
    }
    const std::optional<ResolvedType>& t = n.type;
    if (!t.has_value() || t->is_native_cpp || t->is_none_marker || t->is_type_param || t->is_generator ||
        t->nullable || (t->category != TypeCategory::Reference && t->category != TypeCategory::Interface)) {
        return false;
    }
    // A compiled class or interface, or one of the builtin containers that is a `Ref<...Collection>` handle:
    // not a tuple, a string, a callable or any other builtin whose storage is not a pointer-like handle.
    if (is_builtins_module(t->id.module)) {
        if (t->id.name != "list" && t->id.name != "dict" && t->id.name != "set") return false;
    } else if (find_class_interface(t->id, ctx_) == nullptr) {
        return false;
    }
    const TypedNode* cur = &n;
    bool field = false;
    while (cur->kind == TypedNodeKind::Attribute && cur->annotations.field_access && !cur->children.empty() &&
           !cur->annotations.narrowed_from.has_value() && cur->annotations.pin_read == false &&
           cur->ast != nullptr && cur->ast->child("ctx") != nullptr && cur->ast->child("ctx")->kind() == "Load") {
        field = true;
        cur = &cur->children[0];
    }
    if (cur->kind != TypedNodeKind::Name || cur->ast == nullptr || names_class_(*cur)) return false;
    if (cur->annotations.narrowed_from.has_value()) return false;
    if (field) return true;
    // A bare name: only a module variable (a local of the frame is its own owner and is not read this way).
    return own_.variables.count(cur->ast->string_field("id").value_or("")) != 0;
}

// `rebinds`: a walrus among the operands rebinds a local a read may go through, and the old value lives only to the end
// of the declaration that ran it, so no pointer to it is kept.
Operand::Temporary EvaluationOrder::temporary(const TypedNode& n, bool rebinds) const {
    using Use = TypedAnnotations::Use;
    if (!n.type.has_value()) return Operand::Temporary::Held;
    // A generator's handle only moves.
    if (n.type->is_generator) return Operand::Temporary::Given;
    if (n.annotations.use == Use::Object && !rebinds && unpinned_handle_read(n)) return Operand::Temporary::Borrowed;
    return n.annotations.use == Use::Whole && natpy::analysis::is_handle_type(*n.type) ? Operand::Temporary::Given
                                                                                       : Operand::Temporary::Held;
}

std::vector<Operand> EvaluationOrder::operands(const TypedNode& node) const {
    const std::vector<const TypedNode*> in_order = slots(node);
    if (in_order.empty()) return {};
    std::set<std::string> rebound;
    for (const TypedNode* s : in_order) add_walrus_targets(*s, rebound);
    std::vector<EvalFacts> each;
    for (const TypedNode* s : in_order) each.push_back(facts(*s, rebound));

    // A native value receiver (a `cython.libcpp` container, a primitive) is the object the method acts on: a copy
    // would receive a mutation meant for the original. A plain read of one stays in place; one computed by an
    // expression with effects leaves the call as it is. A `@value_type` instance is immutable, so a copy of it is
    // exactly what Python's bound method holds (`h.part.pos.m(h.replace())` runs on the old `pos`).
    if (node.kind == TypedNodeKind::Call && node.ast != nullptr) {
        const AstNode* func = node.ast->child("func");
        const TypedNode* recv = in_order.front();
        const ClassInterface* recv_ci = recv->type.has_value() ? find_class_interface(recv->type->id, ctx_) : nullptr;
        if (func != nullptr && func->kind() == "Attribute" && recv->ast == func->child("value") &&
            recv->type.has_value() && recv->type->category == TypeCategory::Value &&
            !(recv_ci != nullptr && recv_ci->is_value_type)) {
            if (each.front().effect == EvalEffect::Effectful || !each.front().raises.empty()) return {};
            each.front() = EvalFacts{};
        }
    }

    bool hoists = !cpp_sequences(node) && order_shows(each);
    if (hoists && receiver_is_sequenced(node) && in_order.front() == &node.children[0]) {
        hoists = order_shows({each.begin() + 1, each.end()}) ||
                 std::any_of(in_order.begin() + 1, in_order.end(), [](const TypedNode* s) { return builds_in_statements(*s); });
    }
    // The last operand that can tell runs after the others already, wherever it is written.
    size_t last = in_order.size();
    for (size_t i = 0; i < in_order.size(); ++i) {
        if (!each[i].inert()) last = i;
    }
    std::vector<Operand> out;
    for (size_t i = 0; i < in_order.size(); ++i) {
        Operand o;
        o.node = in_order[i];
        if (hoists && !each[i].inert() && i != last) o.temporary = temporary(*o.node, !rebound.empty());
        o.leads = true;
        for (size_t j = 0; j < i; ++j) {
            const bool both_read = each[i].effect != EvalEffect::Effectful && each[j].effect != EvalEffect::Effectful &&
                                   each[i].raises.empty() && each[j].raises.empty();
            o.leads = o.leads && (each[j].inert() || out[j].hoist() || both_read);
        }
        out.push_back(o);
    }
    return out;
}

}  // namespace natpy::codegen
