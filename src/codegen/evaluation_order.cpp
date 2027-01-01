#include "evaluation_order.h"

#include "../analysis/operand_use.h"
#include "type_mapping.h"

#include <algorithm>

namespace natpy::codegen {

using namespace natpy::analysis;
using namespace natpy::frontend;
using namespace natpy::ir;
using namespace natpy::sema;

namespace {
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
        const std::string& op = n.ast->node("op").kind();
        return n.children[0].kind == TypedNodeKind::Constant && (op == "USub" || op == "UAdd") &&
               !n.children[0].ast->get("value")->is_bool();
    }
    // A nested display (an `Unpack` element is not a leaf, so it fails the walk).
    return n.kind == TypedNodeKind::TupleExpr &&
           std::all_of(n.children.begin(), n.children.end(), is_side_effect_free_leaf);
}

bool is_super_zero_arg_call_ast(const AstNode* expr) {
    if (!is_kind(expr, "Call")) return false;
    const AstNode* f = expr->child("func");
    return is_name(f, "super");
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
    return n.kind == TypedNodeKind::BinOp && n.ast->node("op").kind() == "Add" && !n.annotations.resolved_dunder.has_value() &&
           n.annotations.conversions.empty() &&
           std::all_of(n.children.begin(), n.children.end(),
                       [](const TypedNode& c) { return is_builtin_value(c.type, {"str"}); });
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

bool contains_await(const TypedNode& n) {
    return n.kind == TypedNodeKind::Await ||
           (n.kind != TypedNodeKind::Lambda && std::any_of(n.children.begin(), n.children.end(), contains_await));
}

// The function `node` calls, as CalleeRef::key names it; "" when the checker recorded none.
static std::string callee_key(const TypedNode& node) {
    return node.annotations.callee.has_value() ? node.annotations.callee->key : "";
}

bool repeats_list_literal(const TypedNode& node) {
    if (node.kind != TypedNodeKind::BinOp) return false;
    const TypedNode& list = node.children[0];
    return list.kind == TypedNodeKind::ListExpr && !list.children.empty() && !display_has_unpack(list) &&
           !node.annotations.dunder_reflected && callee_key(node) == "builtins::list.__mul__" &&
           is_core_type(node.children[1].type, "int");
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
        out.insert(name_read(&w->ast->node("target")));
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
    if (!is_builtins_module(id.module)) return true;
    return std::any_of(id.args.begin(), id.args.end(), compares_with_user_code);
}

namespace {

bool type_is_user_class(const ResolvedType& t) { return !t.is_generator && !is_builtins_module(t.id.module); }

bool positive_literal(const TypedNode& n) {
    const AstValue* v = n.kind == TypedNodeKind::Constant ? n.ast->get("value") : nullptr;
    return v != nullptr &&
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
    if (kFolds.count(callee_key(call)) == 0 || call.children[0].kind != TypedNodeKind::ListComp) return false;
    const std::optional<ResolvedType>& item = call.children[0].children.back().type;
    return !is_generator(item) && (is_python_float_or_int(item) || is_builtin_value(item, {"str"})) &&
           std::all_of(call.children.begin() + 1, call.children.end(),
                                [](const TypedNode& c) { return c.kind == TypedNodeKind::Constant; });
}

}  // namespace

// Whether a value of type `t` holds what its owner may change: any reference but an immutable builtin, a tuple of one.
static bool looks_inside(const ResolvedType& t) {
    static const std::set<std::string> kFixed = {"str", "bytes", "range"};
    const std::function<bool(const TypeId&)> inside = [&](const TypeId& id) {
        const bool builtin = is_builtins_module(id.module);
        if (builtin && (id.name == "int" || id.name == "float" || id.name == "bool" || kFixed.count(id.name) != 0)) return false;
        if (is_core_type(id, "tuple")) return std::any_of(id.args.begin(), id.args.end(), inside);
        return true;
    };
    return !t.is_none_marker && inside(t.id);
}

bool reads_length(const TypedNode& call) {
    return is_name(&call.ast->node("func"), "len") && !call.annotations.callee_name_rebound &&
           is_builtin_value(call.children[0].type,
                            {"list", "dict", "set", "frozenset", "str", "bytes", "bytearray", "_VarTuple"});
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
            const bool object = is_core_type(c.type->id, "object");  // of whatever class
            if (object || c.type->is_type_param || type_is_user_class(*c.type)) return true;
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
    // A type parameter's value may be a None no `object` slot takes.
    if (n.annotations.conversions.has(ConversionKind::Box) && is_type_param(n.type)) {
        return kEffectful;
    }
    switch (n.kind) {
        case TypedNodeKind::Constant:
        case TypedNodeKind::Lambda:
            return kInert;
        case TypedNodeKind::Name: {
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
            const std::string& opk = n.ast->node("op").kind();
            // Division and modulo raise on zero, a shift on a negative count, a power on 0 ** -1.
            if (opk == "Div" || opk == "FloorDiv" || opk == "Mod" || opk == "LShift" || opk == "RShift") {
                if (n.annotations.percent_format) return kEffectful;
                if (positive_literal(n.children[1])) return children();
                return children({EvalEffect::Inert, opk});
            }
            if (opk == "Pow" && positive_literal(n.children[1]) && n.children[1].ast->get("value")->is_int()) {
                // Only its overflow raises, with one message per result type.
                return children({EvalEffect::Inert, is_python_int_operand(n.children[0].type) ? "int **" : "float **"});
            }
            if (opk == "Pow") return kEffectful;
            return contents();
        }
        case TypedNodeKind::UnaryOp:
            if (n.annotations.resolved_dunder.has_value() || any_user_operand()) return kEffectful;
            return contents();
        case TypedNodeKind::Compare: {
            const auto any_op = [&](const auto& test) {
                const natpy::frontend::NodeRange ops = n.ast->nodes("ops");
                return std::any_of(ops.begin(), ops.end(), [&](const AstNode& op) { return test(op.kind()); });
            };
            if (!any_op([](const std::string& op) { return op != "Is" && op != "IsNot"; })) return children();
            for (const TypedNode& c : n.children) {
                if (c.type.has_value() && (type_is_user_class(*c.type) || compares_with_user_code(c.type->id))) {
                    return kEffectful;
                }
            }
            // A container's `__contains__`, and its elements' `__eq__`.
            if (any_op([](const std::string& op) { return op == "In" || op == "NotIn"; })) return kEffectful;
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
            const bool load = n.ast->node("ctx").kind() == "Load";
            if (load && is_builtin_list_type(n.children[0].type) && is_python_int_operand(n.children[1].type)) {
                return children({EvalEffect::Observing, "list index"});
            }
            // `kv[0]`: a member of a fixed tuple, picked at compile time.
            if (load && is_core_type(n.children[0].type, "tuple") && is_side_effect_free_leaf(n.children[1]) &&
                n.children[1].kind != TypedNodeKind::Name) {
                return children();
            }
            return kEffectful;
        }
        case TypedNodeKind::ListComp:
        case TypedNodeKind::SetComp:
        case TypedNodeKind::DictComp: {
            // One whose every clause S5.5 froze changes no container; what is left is what its parts do.
            const size_t clauses = n.ast->list("generators").size();
            if (clauses > 31 || n.annotations.frozen_clauses != (uint32_t{1} << clauses) - 1) {
                return kEffectful;
            }
            EvalFacts own = kObserving;
            for (const TypedNode& c : n.children) {
                const AstNode* func = c.kind == TypedNodeKind::Call ? c.ast->child("func") : nullptr;
                const std::string view = func != nullptr ? func->string_field("attr").value_or("") : "";
                const bool dict_view = (view == "items" || view == "keys" || view == "values") && !c.children.empty() &&
                                       is_builtin(c.children[0].type, {"dict"});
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
                const std::string key = callee_key(n);
                return children({EvalEffect::Observing, key == "builtins::min" || key == "builtins::max" ? key : ""});
            }
            return computes_numbers(n) ? children({EvalEffect::Inert, "*"}) : kEffectful;
        default:
            return kEffectful;
    }
}

// `math.f(x, ...)` of the stdlib's `math` on plain numbers: a value or an exception, nothing else.
bool EvaluationOrder::computes_numbers(const TypedNode& call) const {
    return callee_key(call).starts_with("math::") && is_python_float_or_int(call.type) &&
           std::all_of(call.children.begin(), call.children.end(),
                       [](const TypedNode& c) { return is_python_float_or_int(c.type); }) &&
           ctx_.all_interfaces.at("math").from_stdlib;
}

// A method's receiver that is a new handle, called on a class of the program: C++ evaluates `recv` before the
// arguments of `recv->m(...)`, and the handle lives to the end of the call. `call` has an operand.
bool EvaluationOrder::receiver_is_sequenced(const TypedNode& call) const {
    const AstNode* func = call.ast->child("func");
    if (!is_kind(func, "Attribute") || !call.annotations.callee.has_value()) return false;
    const TypedNode& recv = call.children[0];
    const bool fresh = recv.kind == TypedNodeKind::BinOp ||
                       (recv.kind == TypedNodeKind::Call && recv.annotations.callee.has_value());
    return fresh && recv.ast == func->child("value") && !recv.type->is_type_param &&
           recv.type->category == TypeCategory::Reference && !is_builtins_module(recv.type->id.module);
}

// The operands of `node` that C++ may evaluate in another order than Python, in Python's order; empty when
// the lowering already sequences them (a braced display, `&&`/`||`, a ternary) or the shape is not one this
// knows.
std::vector<const TypedNode*> EvaluationOrder::slots(const TypedNode& node) const {
    std::vector<const TypedNode*> slots;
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
            if (display_has_unpack(node)) return slots;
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
        case TypedNodeKind::Await:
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
    const AstNode* func = &node.ast->node("func");
    const bool named = func->kind() == "Name" || func->kind() == "Attribute";
    // `(lambda p: ...)(x)`, `f(1)(2)`: the callee is the first operand.
    const bool computed = !named && !node.children.empty() && node.children[0].ast == func;
    const bool value_callee = node.annotations.calls_value || computed;
    if (!named && !value_callee) return {};
    std::map<const AstNode*, const TypedNode*> by_ast;
    for (const TypedNode& c : node.children) by_ast.emplace(c.ast, &c);
    std::set<const TypedNode*> placed;
    auto place = [&](const AstNode* a) {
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
        const AstNode* recv = &func->node("value");
        if (is_super_zero_arg_call_ast(recv)) {
            // `super().m(...)` has no receiver value. A walrus among its arguments is evaluated ahead of the
            // call by that lowering itself (walrus_prebound_names_), which this must not reorder.
            for (const TypedNode& c : node.children) {
                std::vector<const TypedNode*> walruses;
                collect_embedded_named_exprs(c, walruses);
                if (!walruses.empty()) return {};
            }
        } else {
            place(recv);  // `module.f(...)` / `Class.f(...)` has no receiver child at all
        }
    }
    std::vector<const AstNode*> arguments = positional_args(node);
    for (const AstNode& kv : node.ast->nodes("keywords")) arguments.push_back(&kv.node("value"));
    if (!std::all_of(arguments.begin(), arguments.end(), place)) return {};
    // A child of unknown position (an already-typed callee, a synthesized operand) must not be reordered
    // against the others.
    for (const TypedNode& c : node.children) {
        // Beside a lambda called where it stands: the literal default of a parameter left out.
        if (placed.count(&c) == 0 && !is_super_zero_arg_call_ast(c.ast) && !computed) {
            std::set<std::string> none;
            if (effect(c, none) != EvalEffect::Inert) return {};
        }
    }
    return slots;
}

// `n` reads a handle out of a field (through a chain of fields rooted at a name) or a module variable, and the
// store-effects analysis did not pin it (`pin_read` is also unset under -fno-store-effect-pins): nothing the
// rest of the expression runs releases it, so the evaluation-order local may borrow its pointee. A read through
// a temporary (`f().field`), a narrowed or nullable one are kept as owning. S5.9 asks for the object
// (Use::Object) of a class handle alone, a receiver or an argument whose parameter borrows it: neither is a view.
bool EvaluationOrder::unpinned_handle_read(const TypedNode& n) const {
    const TypedAnnotations& a = n.annotations;
    if (a.pin_read || a.narrowed_from.has_value() || n.type->nullable) return false;
    // A class, or one of the builtin containers that is a `Ref<...Collection>` handle: not a string or any other builtin
    // whose storage is not a pointer-like handle.
    if (is_builtins_module(n.type->id.module) && !is_builtin_named(n.type->id, {"list", "dict", "set"})) return false;
    const TypedNode* cur = &n;
    bool field = false;
    while (cur->kind == TypedNodeKind::Attribute && cur->annotations.field_access && !cur->annotations.narrowed_from.has_value() && !cur->annotations.pin_read) {
        field = true;
        cur = &cur->children[0];
    }
    if (cur->kind != TypedNodeKind::Name || names_class_(*cur)) return false;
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
    if (node.kind == TypedNodeKind::Call) {
        const AstNode* func = node.ast->child("func");
        const TypedNode* recv = in_order.front();
        const ClassInterface* recv_ci = find_class_interface(recv->type, ctx_);
        if (is_kind(func, "Attribute") && recv->ast == func->child("value") && is_value(recv->type) &&
            !is_value_class(recv_ci)) {
            if (each.front().effect == EvalEffect::Effectful || !each.front().raises.empty()) return {};
            each.front() = EvalFacts{};
        }
    }

    // An operand that awaits goes ahead of the expression, whose C++ need then not be a part of the coroutine.
    std::vector<bool> awaits;
    for (const TypedNode* s : in_order) awaits.push_back(contains_await(*s));
    const bool any_await = node.kind != TypedNodeKind::Await && std::find(awaits.begin(), awaits.end(), true) != awaits.end();
    bool hoists = any_await || (!cpp_sequences(node) && order_shows(each));
    if (hoists && !any_await && receiver_is_sequenced(node)) {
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
        if (hoists && !each[i].inert() && (i != last || (any_await && awaits[i]))) o.temporary = temporary(*o.node, !rebound.empty());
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
