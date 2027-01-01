#include "local_ints.h"

#include <algorithm>
#include <cctype>
#include <optional>
#include <set>
#include <tuple>
#include <unordered_map>
#include <utility>
#include <vector>

#include "../codegen/evaluation_order.h"
#include "../codegen/int_range.h"
#include "../frontend/glue_call.h"
#include "../sema/match_lowering.h"
#include "interface_lookup.h"

namespace natpy::analysis {

namespace {

using natpy::codegen::int_range;
using natpy::codegen::int_range_of;
using natpy::codegen::is_python_int_operand;
using natpy::codegen::kMaxLength;
using natpy::frontend::AstNode;
using natpy::ir::IntRange;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;

constexpr int64_t kMin = std::numeric_limits<int64_t>::min();
constexpr int64_t kMax = std::numeric_limits<int64_t>::max();

bool is_comprehension(const std::string& k) {
    return k == "ListComp" || k == "SetComp" || k == "DictComp" || k == "GeneratorExp";
}

// What a local holds: nothing before its first assignment, the identity of a join.
using Held = std::optional<IntRange>;

void join_into(Held& a, const Held& b) {
    if (!b.has_value()) return;
    a = a.has_value() ? IntRange{std::min(a->lo, b->lo), std::max(a->hi, b->hi)} : *b;
}

bool same(const Held& a, const Held& b) {
    return a.has_value() == b.has_value() && (!a.has_value() || (a->lo == b->lo && a->hi == b->hi));
}

// Which jumps leave a loop's body.
enum Jump : int { kNone = 0, kBreak = 1, kContinue = 2 };

// What each slot holds at one point, if the program gets there.
struct State {
    bool reach = true;
    std::vector<Held> slots;
};

void join_into(State& a, const State& b) {
    if (!b.reach) return;
    if (!a.reach) {
        a = b;
        return;
    }
    for (size_t i = 0; i < a.slots.size(); ++i) join_into(a.slots[i], b.slots[i]);
}

// What a module calls the constants it reads.
struct Constants {
    const Interfaces& interfaces;
    const natpy::sema::ResolvedInterface& own;
    std::map<std::string, std::string> modules;  // `import m as x`: x -> m

    // The value of `name` of module `module`, when it is a constant.
    IntRange of(const std::string& module, const std::string& name) const {
        const auto& constants = interfaces.at(module).final_ints;
        const auto value = constants.find(name);
        return value != constants.end() ? IntRange{value->second, value->second} : IntRange{};
    }
    // The same of what the module itself calls `name`.
    IntRange named(const std::string& name) const {
        const auto symbol = own.symbol_table.find(name);
        return symbol != own.symbol_table.end() ? of(symbol->second.module, symbol->second.name) : IntRange{};
    }
};

// The typed nodes of one body and what its reads see.
class Facts {
public:
    Facts(TypedNode& root, const Constants& constants) : constants(constants) { index(root); }
    ~Facts() {
        for (const auto& [ast, nodes] : nodes_) {
            const auto it = seen_.find(ast);
            set(ast, it != seen_.end() ? std::optional(it->second) : std::nullopt);
        }
    }

    // The node of `ast`; null for code the checker dropped.
    const TypedNode* typed(const AstNode& ast) const {
        const auto it = nodes_.find(&ast);
        return it == nodes_.end() ? nullptr : it->second.front();
    }
    // Whether some read of `name` is of an int.
    bool is_int_name(const std::string& name) const { return int_names_.count(name) != 0; }

    // `ast` reads `range` now. `lasting`: among the values it is left with, which cover every time it is read.
    void read(const AstNode& ast, const IntRange& range, bool lasting) {
        set(&ast, range);
        if (!lasting) return;
        const auto [it, first] = seen_.emplace(&ast, range);
        if (!first) {
            it->second = {std::min(it->second.lo, range.lo), std::max(it->second.hi, range.hi)};
        }
    }

    // The values of `e`, whose names have just been read.
    IntRange values(const AstNode& e) const {
        const TypedNode* n = typed(e);
        return n != nullptr ? int_range(*n) : IntRange{};
    }

    const Constants& constants;

private:
    std::unordered_map<const AstNode*, std::vector<TypedNode*>> nodes_;
    std::unordered_map<const AstNode*, IntRange> seen_;
    std::set<std::string> int_names_;

    void index(TypedNode& n) {
        if (n.ast != nullptr) nodes_[n.ast].push_back(&n);
        if (n.kind == TypedNodeKind::Name && is_python_int_operand(n.type)) int_names_.insert(name_read(n.ast));
        for (TypedNode& c : n.children) index(c);
    }

    void set(const AstNode* ast, const std::optional<IntRange>& range) {
        const auto it = nodes_.find(ast);
        if (it == nodes_.end()) return;
        for (TypedNode* n : it->second) n->annotations.int_values = range;
    }
};

// A function, a nested `def`, a lambda, a generator expression or the module's top level.
class Scope {
public:
    Scope(Facts& facts, const Scope* outer, std::map<std::string, IntRange> captured)
        : facts_(facts), outer_(outer), captured_(std::move(captured)) {}

    // `is_module`: the names the statements bind are the module's variables, which any function may assign.
    void run_statements(const std::vector<const AstNode*>& body, const std::vector<std::string>& params, bool is_module = false) {
        for (const AstNode* n : body) find_names(*n, /*in_comprehension=*/false);
        if (is_module) {
            own_.clear();
        } else {
            own_.insert(params.begin(), params.end());
        }
        for (const std::string& name : own_) {
            if (stored_elsewhere_.count(name) != 0 || !facts_.is_int_name(name)) continue;
            const size_t slot = slots_.size();
            slots_.emplace(name, slot);
        }
        // First what each loop starts from, then what that makes of every read.
        for (const bool settled : {false, true}) {
            settled_ = settled;
            State s;
            s.slots.resize(slots_.size());
            ever_.assign(slots_.size(), std::nullopt);
            for (const std::string& p : params) assign(p, IntRange{}, s);
            for (const AstNode* n : body) stmt(*n, s);
        }
        run_deferred();
    }

    // A lambda's body, or an expression that belongs to no function.
    void run_expression(const AstNode& e, const std::vector<std::string>& params) {
        find_names(e, /*in_comprehension=*/true);
        own_.insert(params.begin(), params.end());
        State s;
        expr(e, s);
        run_deferred();
    }

    // `first`: what the target of the first clause takes, whose source the enclosing scope evaluated.
    void run_generator(const AstNode& generator, const IntRange& first) {
        find_names(generator, /*in_comprehension=*/true);
        State s;
        clauses(generator, s, first);
        run_deferred();
    }

private:
    struct Loop {
        State broken;
        State continued;
        size_t finallys = 0;  // how many `finally` enclose it
    };
    struct Deferred {
        std::map<std::string, IntRange> captured;
        IntRange first;
    };

    Facts& facts_;
    const Scope* outer_;
    const std::map<std::string, IntRange> captured_;  // the targets of the comprehensions around this scope
    std::set<std::string> own_;
    std::set<std::string> stored_elsewhere_;
    std::map<std::string, size_t> slots_;
    std::vector<std::pair<std::string, size_t>> targets_;  // of the comprehensions being walked, innermost last
    std::vector<Held> ever_;                               // every value a slot ever holds
    std::vector<State*> handlers_;                         // what an exception leaves this point with, per handler around it
    std::vector<int> finallys_;                            // the jumps that leave each `finally` around this point
    std::vector<Loop*> loops_;
    bool settled_ = true;  // heads_ is known
    std::unordered_map<const AstNode*, State> heads_;  // what each loop starts an iteration from
    std::unordered_map<const AstNode*, State> grown_;  // the same before the second look at the bounds given up
    std::map<const AstNode*, Deferred> deferred_;
    size_t stores_ = 0;  // how many assignments the walk has passed

    static std::vector<std::string> params_of(const AstNode& function) {
        std::vector<std::string> out;
        for (const char* list : {"posonlyargs", "args", "kwonlyargs"}) {
            for (const AstNode& a : function.node("args").nodes(list)) out.push_back(a.string_field("arg").value_or(""));
        }
        return out;
    }

    // ---- names -------------------------------------------------------------

    // Collects the names `n` binds in this scope, and those something other than an assignment may store.
    void find_names(const AstNode& n, bool in_comprehension) {
        const std::string& k = n.kind();
        if (k == "FunctionDef" || k == "Lambda") {
            // Its body stores no local of this scope: the checker rejects what would (control-flow.md §2, §2a).
            if (k == "FunctionDef") stored_elsewhere_.insert(n.string_field("name").value_or(""));
            return;
        }
        if (k == "Global") {
            for (const auto& name : n.list("names")) stored_elsewhere_.insert(name.as_string());
            return;
        }
        if (k == "Name") {
            if (n.node("ctx").kind() == "Store" && !in_comprehension) own_.insert(name_read(&n));
            return;
        }
        if (k == "NamedExpr") {
            const std::string name = name_read(&n.node("target"));
            own_.insert(name);
            if (in_comprehension) stored_elsewhere_.insert(name);  // once per item, or never
        } else if (k == "Call") {
            stored_by_call(n);
        }
        const bool inside = in_comprehension || is_comprehension(k);
        for_each_child(n, [&](const AstNode& c) { find_names(c, inside); });
    }

    // Glue may store the locals it names, and whoever has the address of one that one.
    void stored_by_call(const AstNode& call) {
        if (const auto glue = natpy::frontend::glue_call(call)) {
            std::string word;
            for (const char c : glue->text + " ") {
                if (std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '_') {
                    word.push_back(c);
                } else {
                    stored_elsewhere_.insert(std::exchange(word, {}));
                }
            }
        }
        const TypedNode* typed = facts_.typed(call);
        if (typed == nullptr || typed->annotations.cython_native_call != "address") return;
        for (const AstNode& a : call.nodes("args")) stored_elsewhere_.insert(name_read(&a));
    }

    std::optional<size_t> slot_of(const std::string& name) const {
        for (size_t i = targets_.size(); i-- > 0;) {
            if (targets_[i].first == name) return targets_[i].second;
        }
        const auto it = slots_.find(name);
        return it != slots_.end() ? std::optional(it->second) : std::nullopt;
    }

    // What `name`, which is no slot, can hold whenever this scope runs.
    IntRange captured(const std::string& name) const {
        if (own_.count(name) != 0 || stored_elsewhere_.count(name) != 0) return {};
        if (const auto it = captured_.find(name); it != captured_.end()) return it->second;
        if (outer_ == nullptr) return facts_.constants.named(name);
        const auto it = outer_->slots_.find(name);
        return it != outer_->slots_.end() ? outer_->ever_[it->second].value_or(IntRange{}) : outer_->captured(name);
    }

    void read(const AstNode& name_node, const State& s) {
        const std::string name = name_read(&name_node);
        const std::optional<size_t> slot = slot_of(name);
        facts_.read(name_node, slot.has_value() ? s.slots[*slot].value_or(IntRange{}) : captured(name),
                    settled_);
    }

    void assign(const std::string& name, const IntRange& range, State& s) {
        ++stores_;
        const std::optional<size_t> slot = slot_of(name);
        if (!slot.has_value()) return;
        s.slots[*slot] = range;
        if (*slot >= slots_.size()) return;  // a comprehension's own target
        join_into(ever_[*slot], range);
        for (State* handler : handlers_) join_into(handler->slots[*slot], range);
    }

    // ---- expressions -------------------------------------------------------

    void exprs(const AstNode& n, const char* list, State& s) {
        for (const AstNode& e : n.nodes(list)) expr(e, s);
    }

    void expr(const AstNode& e, State& s) {
        if (!s.reach) return;
        const std::string& k = e.kind();
        if (k == "Name") {
            read(e, s);
        } else if (k == "NamedExpr") {
            expr(e.node("value"), s);
            assign(name_read(&e.node("target")), facts_.values(e.node("value")), s);
        } else if (k == "BoolOp" || k == "Compare" || (k == "UnaryOp" && e.node("op").kind() == "Not")) {
            auto [held, failed] = cond(e, s);
            s = std::move(held);
            join_into(s, failed);
        } else if (k == "IfExp") {
            auto [held, failed] = cond(e.node("test"), s);
            expr(e.node("body"), held);
            expr(e.node("orelse"), failed);
            s = std::move(held);
            join_into(s, failed);
        } else if (k == "Dict") {
            // A `**mapping` has no key.
            const auto& keys = e.list("keys");
            const auto& values = e.list("values");
            for (size_t i = 0; i < keys.size(); ++i) {
                if (keys[i].is_node()) expr(keys[i].as_node(), s);
                expr(values[i].as_node(), s);
            }
        } else if (k == "Lambda") {
            defer(e, s, {});
        } else if (is_comprehension(k)) {
            const AstNode& clause = *e.nodes("generators").begin();
            expr(clause.node("iter"), s);
            const IntRange first = item_values(clause.node("target"), clause.node("iter"));
            if (k == "GeneratorExp") {
                defer(e, s, first);
            } else {
                State inside = s;
                clauses(e, inside, first);
            }
        } else {
            for_each_child(e, [&](const AstNode& c) { expr(c, s); });
            if (k == "Attribute") module_constant(e);
        }
    }

    // `m.X` of a module, the one base without a type.
    void module_constant(const AstNode& e) {
        const AstNode& base = e.node("value");
        const TypedNode* typed = facts_.typed(base);
        if (typed == nullptr || typed->type.has_value()) return;
        const auto module = facts_.constants.modules.find(name_read(&base));
        if (module == facts_.constants.modules.end()) return;
        facts_.read(e, facts_.constants.of(module->second, e.string_field("attr").value_or("")), settled_);
    }

    void clauses(const AstNode& comprehension, State& s, const IntRange& first) {
        const size_t outer = targets_.size();
        bool leading = true;
        for (const AstNode& clause : comprehension.nodes("generators")) {
            const AstNode& target = clause.node("target");
            IntRange items = first;
            if (!leading) {
                expr(clause.node("iter"), s);
                items = item_values(target, clause.node("iter"));
            }
            leading = false;
            for_each_stored(target, [&](const AstNode& stored) {
                targets_.emplace_back(name_read(&stored), s.slots.size());
                s.slots.emplace_back();
            });
            bind_item(target, items, s);
            for (const AstNode& test : clause.nodes("ifs")) s = cond(test, std::move(s)).first;
            if (!s.reach) break;
        }
        for (const char* part : {"key", "value", "elt"}) {
            if (const AstNode* n = comprehension.child(part)) expr(*n, s);
        }
        targets_.resize(outer);
    }

    // What the iteration of `iter` gives `target`, or the first name of it that counts the items (`enumerate`).
    IntRange item_values(const AstNode& target, const AstNode& iter) const {
        const TypedNode* source = facts_.typed(iter);
        if (source == nullptr) return {};
        if (target.kind() == "Name") {
            if (source->annotations.is_range_ctor_call) return natpy::codegen::range_variable(*source);
            return is_builtin_value(source->type, {"bytes", "bytearray"}) ? IntRange{0, 255} : IntRange{};
        }
        const auto& callee = source->annotations.callee;
        if (!callee.has_value() || callee->key != "builtins::enumerate") return {};
        const TypedNode& items = source->children[0];
        if (!is_builtin_value(items.type, {"list", "dict", "set", "frozenset", "str", "bytes", "bytearray", "_VarTuple"})) return {};
        const IntRange start = source->children.size() > 1 ? int_range(source->children[1]) : IntRange{0, 0};
        return int_range_of("Add", start, {0, kMaxLength}).value_or(IntRange{});
    }

    void bind_item(const AstNode& target, const IntRange& items, State& s) {
        if (target.kind() == "Name") {
            assign(name_read(&target), items, s);
            return;
        }
        store(target, s);
        if (target.kind() != "Tuple" || target.list("elts").empty()) return;
        const AstNode& first = *target.nodes("elts").begin();
        if (first.kind() == "Name") assign(name_read(&first), items, s);
    }

    // Stores anything in `target`.
    void store(const AstNode& target, State& s) {
        for_each_stored(target, [&](const AstNode& stored) {
            if (stored.kind() == "Name") {
                assign(name_read(&stored), {}, s);
            } else {
                expr(stored, s);
            }
        });
    }

    static bool is_display(const AstNode& n) {
        const auto& kind = n.kind();
        if (kind != "Tuple" && kind != "List") return false;
        const auto items = n.nodes("elts");
        return std::none_of(items.begin(), items.end(), [](const AstNode& e) { return e.kind() == "Starred"; });
    }

    // Takes apart `target = value`, whose names have been read: what each Name of the target takes.
    void pair_up(const AstNode& target, const AstNode& value, std::vector<std::pair<const AstNode*, IntRange>>& out) const {
        if (!is_display(target) || !is_display(value) || target.list("elts").size() != value.list("elts").size()) {
            out.emplace_back(&target, facts_.values(value));
            return;
        }
        const auto& targets = target.list("elts");
        const auto& values = value.list("elts");
        for (size_t i = 0; i < targets.size(); ++i) pair_up(targets[i].as_node(), values[i].as_node(), out);
    }

    void store_value(const AstNode& target, const AstNode& value, State& s) {
        std::vector<std::pair<const AstNode*, IntRange>> parts;
        pair_up(target, value, parts);
        for (const auto& [part, range] : parts) {
            if (part->kind() == "Name") {
                assign(name_read(part), range, s);
            } else {
                store(*part, s);
            }
        }
    }

    // ---- conditions --------------------------------------------------------

    // What holds after `e` was true, and after it was false.
    std::pair<State, State> cond(const AstNode& e, State s) {
        const std::string& k = e.kind();
        State never;
        never.reach = false;
        if (k == "BoolOp") {
            const bool all = e.node("op").kind() == "And";
            State decided = never;
            for (const AstNode& v : e.nodes("values")) {
                auto [held, failed] = cond(v, std::move(s));
                join_into(decided, all ? failed : held);
                s = std::move(all ? held : failed);
            }
            return all ? std::pair{std::move(s), std::move(decided)} : std::pair{std::move(decided), std::move(s)};
        }
        if (k == "UnaryOp" && e.node("op").kind() == "Not") {
            auto [held, failed] = cond(e.node("operand"), std::move(s));
            return {std::move(failed), std::move(held)};
        }
        if (k == "Compare") return comparison(e, std::move(s));
        expr(e, s);
        if (natpy::sema::binds_in_pattern(e)) return {std::move(s), std::move(never)};
        const IntRange truth = facts_.values(e);
        State held = truth.lo == 0 && truth.hi == 0 ? never : s;
        State failed = truth.lo > 0 || truth.hi < 0 ? never : std::move(s);
        return {std::move(held), std::move(failed)};
    }

    std::pair<State, State> comparison(const AstNode& e, State s) {
        State failed;
        failed.reach = false;
        const size_t stores = stores_;
        const AstNode* left = &e.node("left");
        expr(*left, s);
        const auto& ops = e.list("ops");
        const auto& operands = e.list("comparators");
        for (size_t i = 0; i < ops.size(); ++i) {
            const AstNode& right = operands[i].as_node();
            expr(right, s);
            State no = s;
            if (stores == stores_ && is_int(*left) && is_int(right)) {  // both still are what was read
                const std::string& op = ops[i].as_node().kind();
                narrow(*left, op, right, s);
                narrow(*left, negated(op), right, no);
            }
            join_into(failed, no);
            left = &right;
        }
        return {std::move(s), std::move(failed)};
    }

    bool is_int(const AstNode& e) const {
        const TypedNode* n = facts_.typed(e);
        return n != nullptr && is_python_int_operand(n->type);
    }

    static std::string negated(const std::string& op) {
        static const std::map<std::string, std::string> kOpposite = {
            {"Lt", "GtE"}, {"GtE", "Lt"}, {"Gt", "LtE"}, {"LtE", "Gt"}, {"Eq", "NotEq"}, {"NotEq", "Eq"}};
        const auto it = kOpposite.find(op);
        return it != kOpposite.end() ? it->second : "";
    }

    void narrow(const AstNode& a, const std::string& op, const AstNode& b, State& s) const {
        if (op == "Lt") {
            at_most(a, b, 1, s);
        } else if (op == "LtE") {
            at_most(a, b, 0, s);
        } else if (op == "Gt") {
            at_most(b, a, 1, s);
        } else if (op == "GtE") {
            at_most(b, a, 0, s);
        } else if (op == "Eq") {
            meet(a, facts_.values(b), s);
            meet(b, facts_.values(a), s);
        }
    }

    // `a + gap <= b`, in exact arithmetic.
    void at_most(const AstNode& a, const AstNode& b, int64_t gap, State& s) const {
        const IntRange l = facts_.values(a);
        const IntRange r = facts_.values(b);
        if (r.hi < kMin + gap || l.lo > kMax - gap) {
            s.reach = false;
            return;
        }
        meet(a, {kMin, r.hi - gap}, s);
        meet(b, {l.lo + gap, kMax}, s);
    }

    void meet(const AstNode& e, const IntRange& range, State& s) const {
        if (!s.reach) return;
        const std::optional<size_t> slot = slot_of(name_read(&e));
        const IntRange known = slot.has_value() ? s.slots[*slot].value_or(IntRange{}) : facts_.values(e);
        const IntRange both{std::max(known.lo, range.lo), std::min(known.hi, range.hi)};
        s.reach = both.lo <= both.hi;
        if (slot.has_value()) s.slots[*slot] = both;
    }

    // ---- statements --------------------------------------------------------

    void stmts(const AstNode& n, const char* list, State& s) {
        for (const AstNode& c : n.nodes(list)) stmt(c, s);
    }

    void stmt(const AstNode& n, State& s) {
        if (!s.reach) return;
        const std::string& k = n.kind();
        if (k == "Assign") {
            const AstNode& value = n.node("value");
            expr(value, s);
            for (const AstNode& target : n.nodes("targets")) store_value(target, value, s);
        } else if (k == "AnnAssign") {
            const AstNode* value = n.child("value");
            if (value == nullptr) return;
            expr(*value, s);
            store_value(n.node("target"), *value, s);
        } else if (k == "AugAssign") {
            const AstNode& target = n.node("target");
            expr(target, s);
            expr(n.node("value"), s);
            if (target.kind() == "Name") assign(name_read(&target), augmented(n), s);
        } else if (k == "If") {
            auto [held, failed] = cond(n.node("test"), std::move(s));
            stmts(n, "body", held);
            stmts(n, "orelse", failed);
            s = std::move(held);
            join_into(s, failed);
        } else if (k == "While" || k == "For") {
            loop(n, s);
        } else if (k == "Try") {
            try_stmt(n, s);
        } else if (k == "Assert") {
            auto [held, failed] = cond(n.node("test"), std::move(s));
            if (const AstNode* message = n.child("msg")) expr(*message, failed);
            s = std::move(held);
        } else if (k == "Return" || k == "Raise") {
            for_each_child(n, [&](const AstNode& c) { expr(c, s); });
            s.reach = false;
        } else if (k == "Break" || k == "Continue") {
            jump(k == "Break" ? kBreak : kContinue, s);
            s.reach = false;
        } else if (k == "FunctionDef") {
            for (const char* defaults : {"defaults", "kw_defaults"}) exprs(n.node("args"), defaults, s);
            defer(n, s, {});
        } else if (k == "Delete" || k == "Expr") {
            for_each_child(n, [&](const AstNode& c) { expr(c, s); });
            // Glue may leave the loop around it.
            if (k == "Expr" && !loops_.empty() && natpy::frontend::glue_call(n.node("value")).has_value()) jump(kBreak | kContinue, s);
        }
    }

    IntRange augmented(const AstNode& n) const {
        const TypedNode* typed = facts_.typed(n);
        const bool ints = typed != nullptr && is_int(n.node("target")) && is_int(n.node("value"));
        return ints ? natpy::codegen::int_result(*typed) : IntRange{};
    }

    // Through the innermost `finally` inside the loop, if any.
    void jump(int jumps, const State& s) {
        Loop& loop = *loops_.back();
        if (finallys_.size() > loop.finallys) {
            finallys_.back() |= jumps;
            return;
        }
        if ((jumps & kBreak) != 0) join_into(loop.broken, s);
        if ((jumps & kContinue) != 0) join_into(loop.continued, s);
    }

    void loop(const AstNode& n, State& s) {
        const bool counts = n.kind() == "For";
        IntRange items;
        if (counts) {
            expr(n.node("iter"), s);
            items = item_values(n.node("target"), n.node("iter"));
        }
        State done;
        Loop here;
        here.finallys = finallys_.size();
        loops_.push_back(&here);
        // What an iteration that starts from `head` leaves.
        const auto iterate = [&](const State& head) {
            here.broken.reach = here.continued.reach = false;
            State body = head;
            if (counts) {
                done = head;
                bind_item(n.node("target"), items, body);
            } else {
                std::tie(body, done) = cond(n.node("test"), std::move(body));
            }
            stmts(n, "body", body);
            join_into(body, here.continued);
            return body;
        };
        // A loop inside another starts from what its earlier walks found, so that each bound is given up once.
        State head = s;
        auto& found = settled_ ? heads_ : grown_;
        if (const auto known = found.find(&n); known != found.end()) join_into(head, known->second);
        State end = iterate(head);
        for (int pass = 1; grow(head, end, /*give_up=*/pass > 2); ++pass) end = iterate(head);
        if (!settled_) {
            grown_[&n] = head;
            // Every iteration starts from what the loop does or what one that starts from `head` leaves.
            State closer = s;
            join_into(closer, end);
            if (State both = closer; grow(both, head, /*give_up=*/false)) {
                head = std::move(closer);
                iterate(head);
            }
            heads_[&n] = std::move(head);
        }
        loops_.pop_back();
        stmts(n, "orelse", done);
        join_into(done, here.broken);
        s = std::move(done);
    }

    // Adds `more` to `head`. `give_up`: a bound that moves goes to where an index or a count would stop, then to none.
    static bool grow(State& head, const State& more, bool give_up) {
        State next = head;
        join_into(next, more);
        bool grew = false;
        for (size_t i = 0; i < next.slots.size(); ++i) {
            Held& now = next.slots[i];
            const Held& was = head.slots[i];
            if (same(now, was)) continue;
            grew = true;
            if (!give_up || !was.has_value()) continue;
            if (now->lo < was->lo) now->lo = now->lo >= 0 ? 0 : kMin;
            if (now->hi > was->hi) now->hi = now->hi <= kMaxLength ? kMaxLength : kMax;
        }
        head = std::move(next);
        return grew;
    }

    void try_stmt(const AstNode& n, State& s) {
        const bool finally = !n.list("finalbody").empty();
        const TypedNode* typed = facts_.typed(n);
        const bool swallows = typed == nullptr || !typed->annotations.with_exit_returns_none;
        // An exception leaves with what was held at the start or anything assigned since.
        State raised = s;
        State leaving = s;
        if (finally) {
            handlers_.push_back(&leaving);
            finallys_.push_back(kNone);
        }
        handlers_.push_back(&raised);
        stmts(n, "body", s);
        handlers_.pop_back();
        stmts(n, "orelse", s);
        for (const AstNode& handler : n.nodes("handlers")) {
            State handled = raised;
            stmts(handler, "body", handled);
            if (swallows) join_into(s, handled);
        }
        if (!finally) return;
        const int jumps = finallys_.back();
        finallys_.pop_back();
        handlers_.pop_back();
        stmts(n, "finalbody", leaving);
        stmts(n, "finalbody", s);
        if (jumps != kNone) jump(jumps, leaving);
    }

    // ---- code that runs at another moment ------------------------------------

    void defer(const AstNode& n, const State& s, const IntRange& first) {
        if (!settled_) return;
        const auto [it, added] = deferred_.emplace(&n, Deferred{{}, first});
        Deferred& d = it->second;
        if (!added) d.first = {std::min(d.first.lo, first.lo), std::max(d.first.hi, first.hi)};
        std::map<std::string, IntRange> targets = captured_;
        for (const std::string& name : own_) targets.erase(name);
        for (const auto& [name, slot] : targets_) targets[name] = s.slots[slot].value_or(IntRange{});
        for (const auto& [name, range] : targets) {
            const auto [known, fresh] = d.captured.emplace(name, range);
            if (!fresh) {
                known->second = {std::min(known->second.lo, range.lo), std::max(known->second.hi, range.hi)};
            }
        }
    }

    void run_deferred() {
        for (const auto& [n, d] : deferred_) {
            Scope inner(facts_, this, d.captured);
            if (n->kind() == "Lambda") {
                inner.run_expression(n->node("body"), params_of(*n));
            } else if (n->kind() == "GeneratorExp") {
                inner.run_generator(*n, d.first);
            } else {
                std::vector<const AstNode*> body;
                for (const AstNode& c : n->nodes("body")) body.push_back(&c);
                inner.run_statements(body, params_of(*n));
            }
        }
    }
};

}  // namespace

void run_local_ints(ir::TypedModule& module, const frontend::ModuleOutline& outline, const Interfaces& interfaces) {
    Constants constants{interfaces, interfaces.at(module.dotted_name), {}};
    for (const frontend::ImportDecl& i : outline.imports) {
        if (i.kind == frontend::ImportKind::Import) constants.modules[i.module_alias.value_or(i.module)] = i.module;
    }
    const auto statements = [](const TypedNode& block) {
        std::vector<const AstNode*> out;
        for (const TypedNode& c : block.children) out.push_back(c.ast);
        return out;
    };
    {
        Facts facts(module.top_level, constants);
        Scope(facts, nullptr, {}).run_statements(statements(module.top_level), {}, /*is_module=*/true);
    }
    for (auto& [qname, body] : module.functions) {
        std::vector<std::string> params;
        for (const auto& p : function_of(interfaces, module.dotted_name + "::" + qname).params) params.push_back(p.name);
        Facts facts(body.body, constants);
        Scope(facts, nullptr, {}).run_statements(statements(body.body), params);
    }
    for (auto& [ast, value] : module.default_values) {
        Facts facts(value.value, constants);
        Scope(facts, nullptr, {}).run_expression(*value.value.ast, {});
    }
}

}  // namespace natpy::analysis
