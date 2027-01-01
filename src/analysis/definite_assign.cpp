#include "definite_assign.h"

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "../frontend/desugar_async.h"
#include "../frontend/ast.h"
#include "../frontend/glue_call.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"
#include "../sema/match_lowering.h"
#include "../sema/redefinitions.h"
#include "interface_lookup.h"
#include "noexcept_inference.h"
#include "queries.h"

namespace natpy::analysis {

namespace {

using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::frontend::NameBinding;
using natpy::ir::TypedFunctionBody;
using natpy::ir::TypedModule;
using natpy::ir::TypedNode;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;

using TypeMap = std::unordered_map<const AstNode*, const TypedNode*>;
using NodeList = std::vector<const AstNode*>;

void index_typed_nodes(const TypedNode& tn, TypeMap& out) {
    if (tn.ast != nullptr) {
        out.emplace(tn.ast, &tn);
    }
    for (const TypedNode& c : tn.children) {
        index_typed_nodes(c, out);
    }
}

NodeList node_list(const std::vector<AstValue>& list) {
    NodeList out;
    for (const AstValue& v : list) {
        out.push_back(&v.as_node());
    }
    return out;
}

bool is_comprehension_kind(const std::string& k) {
    return k == "ListComp" || k == "SetComp" || k == "DictComp" || k == "GeneratorExp";
}

bool is_load_name(const AstNode& n) {
    const AstNode& ctx = n.node("ctx");
    return ctx.kind() == "Load";
}

// The parameters of a nested `def` or a lambda, neither of which collects `*args` or `**kwargs`.
void collect_param_names(const AstNode& args, std::unordered_set<std::string>& out) {
    for (const char* f : {"posonlyargs", "args", "kwonlyargs"}) {
        for (const AstNode& v : args.nodes(f)) {
            out.insert(v.string_field("arg").value_or(""));
        }
    }
}

// The names a comprehension's own targets bind.
std::unordered_set<std::string> comprehension_names(const AstNode& comprehension) {
    std::unordered_set<std::string> out;
    for (const AstNode& clause : comprehension.nodes("generators")) {
        for_each_stored(clause.node("target"), [&](const AstNode& t) { out.insert(name_read(&t)); });
    }
    return out;
}

// The names a scope's own body binds, in first-bound order; those it declares `global` or `nonlocal` are not its own.
class Binder {
public:
    std::vector<std::string> names;

    void node(const AstNode& n) {
        natpy::frontend::visit_name_bindings(n, /*nested=*/false, [&](NameBinding kind, const std::string& name) {
            if (kind == NameBinding::Global || kind == NameBinding::Nonlocal) {
                declared_outer_.insert(name);
            } else if (kind != NameBinding::ComprehensionTarget && seen_.insert(name).second) {
                names.push_back(name);
            }
        });
    }

    std::vector<std::string> local_names() const {
        std::vector<std::string> out;
        for (const std::string& n : names) {
            if (declared_outer_.count(n) == 0) out.push_back(n);
        }
        return out;
    }

private:
    std::unordered_set<std::string> declared_outer_;
    std::unordered_set<std::string> seen_;
};

// The `Name` loads inside a nested scope that resolve to an enclosing
// scope's local. NatPy captures by value at creation, so each one is a read
// at the point the closure/class is created.
class FreeScan {
public:
    std::vector<const AstNode*> out;

    void walk(const AstNode& n) {
        const std::string& k = n.kind();
        if (k == "Name") {
            if (is_load_name(n) && !shadowed(n.string_field("id").value_or(""))) {
                out.push_back(&n);
            }
            return;
        }
        if (k == "FunctionDef" || k == "Lambda") {
            // Defaults evaluate in the enclosing scope.
            const AstNode& args = n.node("args");
            for (const char* f : {"defaults", "kw_defaults"}) {
                for (const AstNode& d : args.nodes(f)) walk(d);
            }
            std::unordered_set<std::string> locals;
            collect_param_names(args, locals);
            if (k == "Lambda") {
                shadows_.push_back(std::move(locals));
                const AstNode& b = n.node("body");
                walk(b);
            } else {
                push_body_scope(n, std::move(locals));
                for (const AstNode& sv : n.nodes("body")) walk(sv);
            }
            shadows_.pop_back();
            return;
        }
        if (is_comprehension_kind(k)) {
            shadows_.push_back(comprehension_names(n));
            for_each_child(n, [&](const AstNode& c) { walk(c); });
            shadows_.pop_back();
            return;
        }
        for_each_child(n, [&](const AstNode& c) { walk(c); });
    }

private:
    std::vector<std::unordered_set<std::string>> shadows_;

    bool shadowed(const std::string& n) const {
        for (const auto& s : shadows_) {
            if (s.count(n) != 0) {
                return true;
            }
        }
        return false;
    }

    void push_body_scope(const AstNode& def, std::unordered_set<std::string> locals) {
        Binder b;
        for (const AstNode& stmt : def.nodes("body")) b.node(stmt);
        for (const std::string& n : b.local_names()) {
            locals.insert(n);
        }
        shadows_.push_back(std::move(locals));
    }

};

struct Bits {
    std::vector<uint64_t> w;
    Bits() = default;
    explicit Bits(size_t n) : w((n + 63) / 64, 0) {}
    bool test(size_t i) const { return ((w[i >> 6] >> (i & 63)) & 1u) != 0; }
    void set(size_t i) { w[i >> 6] |= (uint64_t{1} << (i & 63)); }
    void reset(size_t i) { w[i >> 6] &= ~(uint64_t{1} << (i & 63)); }
    void and_with(const Bits& o) {
        for (size_t i = 0; i < w.size(); ++i) {
            w[i] &= o.w[i];
        }
    }
    void or_with(const Bits& o) {
        for (size_t i = 0; i < w.size(); ++i) {
            w[i] |= o.w[i];
        }
    }
    bool operator==(const Bits& o) const { return w == o.w; }
};

// `must`: assigned on every path reaching here. `may`: assigned on some path.
// An unreachable state is the join identity.
struct State {
    bool reach = false;
    Bits must;
    Bits may;
};

void join_into(State& a, const State& b) {
    if (!b.reach) {
        return;
    }
    if (!a.reach) {
        a = b;
        return;
    }
    a.must.and_with(b.must);
    a.may.or_with(b.may);
}

// Both are reachable.
bool same_state(const State& a, const State& b) { return a.must == b.must && a.may == b.may; }

// `may_any` accumulates over every visit of the site (each finally copy, each
// loop pass), flagged or not, so a name some path binds reads as "possibly
// unbound" rather than "never assigned".
struct Finding {
    std::string name;
    bool flagged = false;
    bool may_any = false;
};

struct Shared {
    std::map<const AstNode*, Finding> findings;
    std::unordered_set<const AstNode*> analyzed_defs;
    const TypeMap* types = nullptr;
    const std::map<std::string, ResolvedInterface>* interfaces = nullptr;
    // Nested defs annotated to return a value whose end is reachable.
    std::vector<const AstNode*> missing_returns;
};


// A routed jump is keyed by its kind plus, for break/continue, the index of
// the loop it targets.
constexpr int kKeyReturn = 0;
constexpr int kKeyBreak = 1000;
constexpr int kKeyContinue = 2000;

struct FinFrame {
    size_t loop_depth = 0;
    std::map<int, State> jumps;
};

struct LoopFrame {
    State brk;
    State cont;
};

std::optional<bool> static_truth(const AstNode& e) {
    if (e.kind() == "Constant") {
        const AstValue* v = e.get("value");
        if (v->is_null()) {
            return false;
        }
        if (v->is_bool()) {
            return v->as_bool();
        }
        if (v->is_int()) {
            return v->as_int() != 0;
        }
        return std::nullopt;
    }
    if (e.kind() == "UnaryOp") {
        const AstNode& op = e.node("op");
        const AstNode& operand = e.node("operand");
        if (op.kind() == "Not") {
            if (std::optional<bool> t = static_truth(operand)) {
                return !*t;
            }
        }
    }
    return std::nullopt;
}

// The members of the receiver that the walk of a constructor follows beside its locals (unassigned_fields).
struct ReceiverFields {
    const std::string& receiver;
    const std::map<std::string, std::string>& field_of;  // by the member a store names: a property's is its backing field
    const MemberReader& on_read;
};

class Analyzer {
public:
    Analyzer(Shared& shared, const std::vector<std::string>& params, NodeList body, const ReceiverFields* fields = nullptr)
        : shared_(shared), types_(*shared.types), body_(std::move(body)), params_(params), fields_(fields) {
        Binder b;
        for (const AstNode* n : body_) b.node(*n);
        for (const std::string& p : params_) {
            add_name(p);
        }
        for (const std::string& n : b.local_names()) {
            add_name(n);
        }
        if (fields_ == nullptr) return;
        for (const auto& [member, field] : fields_->field_of) add_name(field_name(field));
    }

    void run() {
        State s = fresh();
        exit_ = s;
        s.reach = true;
        for (const std::string& p : params_) {
            assign(p, s);
        }
        stmts(body_, s);
        end_reachable_ = s.reach;
        join_into(exit_, s);
    }

    // Whether every path that returns normally assigned the field.
    bool assigned_at_exit(const std::string& field) const {
        return !exit_.reach || exit_.must.test(names_.at(field_name(field)));
    }

    // Whether control can fall off the end of the body (an implicit `return None`). An `__emit_cpp__` block
    // that returns is opaque: its C++ is trusted to return on every path it does not fall through.
    bool end_reachable() const { return end_reachable_ && !opaque_return_; }
    // The `return` statements control can reach, in source order.
    const std::vector<const AstNode*>& reachable_returns() const { return reachable_returns_; }

private:
    Shared& shared_;
    const TypeMap& types_;
    NodeList body_;
    std::vector<std::string> params_;
    const ReceiverFields* fields_;
    State exit_;
    std::unordered_map<std::string, size_t> names_;
    std::vector<State*> sinks_;
    std::vector<FinFrame*> fins_;
    std::vector<LoopFrame*> loops_;
    std::vector<std::unordered_set<std::string>> shadow_;
    bool end_reachable_ = false;
    bool opaque_return_ = false;
    std::vector<const AstNode*> reachable_returns_;

    // A call of a function declared `-> NoReturn` (sema ResolvedFunction::is_noreturn), resolved through the
    // checker's record of the callee: it never completes normally.
    bool is_noreturn_call(const AstNode& call) const {
        if (call.kind() != "Call") {
            return false;
        }
        const std::optional<natpy::ir::CalleeRef>& callee = facts(call).callee;
        return callee.has_value() && callee->kind == natpy::ir::CalleeRef::Kind::Function &&
               function_of(*shared_.interfaces, callee->key).is_noreturn;
    }

    void add_name(const std::string& n) {
        if (names_.find(n) == names_.end()) {
            const size_t i = names_.size();
            names_.emplace(n, i);
        }
    }

    static std::string field_name(const std::string& field) { return "." + field; }  // no local is named so

    // The member that `n` names if it is `<receiver>.<member>` in the walk of a constructor.
    std::optional<std::string> receiver_member(const AstNode& n) const {
        if (fields_ == nullptr || n.kind() != "Attribute" || !is_name(&n.node("value"), fields_->receiver)) return std::nullopt;
        return n.string_field("attr");
    }
    void read_member(const AstNode& n, bool called, const State& s) {
        if (!receiver_member(n).has_value()) return;
        fields_->on_read(n, called, [&](const std::string& field) { return s.must.test(names_.at(field_name(field))); });
    }
    // Where a constructor's fields are concerned, a `try` that stores one before anything in it can raise has stored it for
    // its handlers: each expression that may raise is a throw point, and entering the `try` is none.
    void may_raise(const State& s) {
        if (fields_ != nullptr) throw_point(s);
    }
    // Whether `e` is a number, a string or None, whose operators run no code of the program.
    bool is_scalar(const AstNode& e) const {
        static const std::set<std::string> kScalars = {"int", "float", "bool", "str"};
        const auto it = types_.find(&e);
        if (it == types_.end() || !it->second->type.has_value()) return false;
        const natpy::sema::ResolvedType& t = *it->second->type;
        return t.is_none_marker || (!t.is_type_param && (t.id.module.empty() || t.id.module == "builtins") && kScalars.count(t.id.name) != 0);
    }
    // Whether the operator `e` cannot raise: an identity test, or a comparison, `+`, `-` or `*` of scalars.
    bool plain_operator(const AstNode& e) const {
        static const std::set<std::string> kPlain = {"Add", "Sub", "Mult"};
        if (e.kind() == "UnaryOp") return is_scalar(e.node("operand"));
        if (e.kind() == "BinOp") {
            return kPlain.count(e.node("op").kind()) != 0 && is_scalar(e.node("left")) && is_scalar(e.node("right"));
        }
        if (e.kind() != "Compare") return false;
        const NodeList ops = node_list(e.list("ops"));
        const NodeList rest = node_list(e.list("comparators"));
        const auto identity = [](const AstNode* op) { return op->kind() == "Is" || op->kind() == "IsNot"; };
        const auto scalar = [&](const AstNode* operand) { return is_scalar(*operand); };
        return std::all_of(ops.begin(), ops.end(), identity) ||
               (is_scalar(e.node("left")) && std::all_of(rest.begin(), rest.end(), scalar));
    }
    // Whether the truth of `e` runs no `__bool__` or `__len__` of the program.
    bool plain_truth(const AstNode& e) const {
        const auto it = types_.find(&e);
        if (it == types_.end() || !it->second->type.has_value()) return false;
        const natpy::sema::ResolvedType& t = *it->second->type;
        if (t.is_none_marker) return true;
        if (t.is_type_param || is_core_type(t.id, "object")) return false;
        const natpy::sema::ClassInterface* const ci = find_class(*shared_.interfaces, t.id);
        if (ci == nullptr || (t.id.module == "builtins" && (ci->is_final || ci->is_value_type))) return true;  // `list`, `range`
        return std::none_of(std::begin(kTruthDunders), std::end(kTruthDunders), [&](const char* dunder) {
                   return chain_declares(*shared_.interfaces, *ci, dunder) || natpy::sema::may_be_redefined_below(*ci, dunder);
               });
    }
    static constexpr const char* kTruthDunders[] = {"__bool__", "__len__"};

    // The type the checker gave `e`, or null.
    const natpy::sema::ResolvedType* type_of(const AstNode& e) const {
        const auto it = types_.find(&e);
        return it != types_.end() && it->second->type.has_value() ? &*it->second->type : nullptr;
    }
    // Whether iterating `e` runs no code of the program.
    bool plain_iteration(const AstNode& e) const {
        const natpy::sema::ResolvedType* const t = type_of(e);
        return t != nullptr && !t->nullable && !t->is_type_param && !t->is_generator && is_builtin_container(t->id);
    }
    // Whether the display or spread `e` cannot raise: a spread of a builtin container, a set or a dict whose keys are
    // scalars; what `**src` gives is hashed.
    bool plain_display(const AstNode& e) const {
        if (e.kind() == "Starred") return plain_iteration(e.node("value"));
        if (e.kind() != "Set" && e.kind() != "Dict") return false;
        const std::vector<AstValue>& keys = e.list(e.kind() == "Set" ? "elts" : "keys");
        return std::all_of(keys.begin(), keys.end(), [&](const AstValue& key) { return key.is_node() && is_scalar(key.as_node()); });
    }
    // Whether unpacking `value` into `target` cannot raise: a tuple of as many items, each stored whole.
    bool plain_unpacking(const AstNode& target, const AstNode* value) const {
        const natpy::sema::ResolvedType* const t = value != nullptr ? type_of(*value) : nullptr;
        if (t == nullptr || t->nullable || !is_builtin_named(t->id, "tuple")) return false;
        const NodeList parts = node_list(target.list("elts"));
        return parts.size() == t->id.args.size() && std::all_of(parts.begin(), parts.end(), [](const AstNode* part) {
                   return part->kind() == "Name" || part->kind() == "Attribute";
               });
    }

    State fresh() const {
        State s;
        s.must = Bits(names_.size());
        s.may = Bits(names_.size());
        return s;
    }

    // The checker's facts about `n`: none for code it dropped (an operand or an arm that is never evaluated).
    const natpy::ir::TypedAnnotations& facts(const AstNode& n) const {
        static const natpy::ir::TypedAnnotations none;
        auto it = types_.find(&n);
        return it == types_.end() ? none : it->second->annotations;
    }

    bool shadowed(const std::string& n) const {
        for (const auto& s : shadow_) {
            if (s.count(n) != 0) {
                return true;
            }
        }
        return false;
    }

    // `site` reads its name: a load, the target of an augmented assignment or of a `del`.
    void read(const AstNode& site, const State& s) {
        const std::string id = site.string_field("id").value_or("");
        if (shadowed(id)) {
            return;
        }
        auto it = names_.find(id);
        if (it == names_.end()) {
            return;
        }
        Finding& f = shared_.findings[&site];
        f.name = id;
        f.may_any = f.may_any || s.may.test(it->second);
        f.flagged = f.flagged || !s.must.test(it->second);
    }

    void assign(const std::string& name, State& s) {
        auto it = names_.find(name);
        if (it != names_.end()) {
            s.must.set(it->second);
            s.may.set(it->second);
        }
    }

    void kill(const std::string& name, State& s) {
        auto it = names_.find(name);
        if (it != names_.end()) {
            s.must.reset(it->second);
            s.may.reset(it->second);
        }
    }

    // An exception can leave this point: it reaches every active
    // handler/finally sink. The state at every call, `raise`, `assert`,
    // `yield` and `await` (and try entry) is what a handler may observe.
    void throw_point(const State& s) {
        if (!s.reach) {
            return;
        }
        for (State* sink : sinks_) {
            join_into(*sink, s);
        }
    }

    // return/break/continue: through the innermost `finally` it crosses, or
    // straight to its target when none does.
    void route_jump(int kind, const State& s) {
        const int loop_idx = static_cast<int>(loops_.size()) - 1;
        reroute(kind == kKeyReturn ? kKeyReturn : kind + std::max(loop_idx, 0), s);
    }

    void reroute(int key, const State& s) {
        if (!fins_.empty()) {
            FinFrame& f = *fins_.back();
            const bool crosses = key == kKeyReturn || f.loop_depth > static_cast<size_t>(loop_of(key));
            if (crosses) {
                auto [it, inserted] = f.jumps.emplace(key, s);
                if (!inserted) {
                    join_into(it->second, s);
                }
                return;
            }
        }
        if (key == kKeyReturn) {
            join_into(exit_, s);
            return;
        }
        const int idx = loop_of(key);
        join_into(key >= kKeyContinue ? loops_[idx]->cont : loops_[idx]->brk, s);
    }

    static int loop_of(int key) { return key >= kKeyContinue ? key - kKeyContinue : key - kKeyBreak; }

    // ---- expressions -------------------------------------------------------

    void assign_target(const AstNode& t, State& s, const AstNode* value = nullptr) {
        if ((t.kind() == "Tuple" || t.kind() == "List") && !plain_unpacking(t, value)) may_raise(s);  // of another length
        for_each_stored(t, [&](const AstNode& stored) {
            if (stored.kind() == "Name") {
                assign(name_read(&stored), s);
            } else {
                expr(stored, s);  // attribute/subscript store: the base is read
                if (!facts(stored).field_access) may_raise(s);
                const std::optional<std::string> member = receiver_member(stored);
                if (!member.has_value()) return;
                const auto field = fields_->field_of.find(*member);
                if (field != fields_->field_of.end()) assign(field_name(field->second), s);
            }
        });
    }

    void expr_child(const AstNode& n, const char* field, State& s) {
        if (const AstNode* c = n.child(field)) {
            expr(*c, s);
        }
    }

    // The true/false states of a condition, honoring short-circuiting and the
    // walrus assignments each outcome implies.
    std::pair<State, State> cond(const AstNode& e, State s) {
        const std::string& k = e.kind();
        if (k == "BoolOp") {
            const AstNode& op = e.node("op");
            const bool is_and = op.kind() == "And";
            State cur = std::move(s);
            State exit = fresh();
            for (const AstNode& v : e.nodes("values")) {
                auto [t, f] = cond(v, cur);
                if (is_and) {
                    join_into(exit, f);
                    cur = std::move(t);
                } else {
                    join_into(exit, t);
                    cur = std::move(f);
                }
            }
            if (is_and) {
                return {std::move(cur), std::move(exit)};
            }
            return {std::move(exit), std::move(cur)};
        }
        if (k == "UnaryOp") {
            const AstNode& op = e.node("op");
            const AstNode& operand = e.node("operand");
            if (op.kind() == "Not") {
                auto [t, f] = cond(operand, std::move(s));
                return {std::move(f), std::move(t)};
            }
        }
        expr(e, s);
        const bool binds = natpy::sema::binds_in_pattern(e);
        if (!binds && !plain_truth(e)) may_raise(s);
        State t = s;
        State f = s;
        if (std::optional<bool> st = binds ? std::optional(true) : static_truth(e)) {
            (*st ? f : t).reach = false;
        }
        return {std::move(t), std::move(f)};
    }

    void comprehension(const AstNode& n, State& s) {
        const std::vector<AstValue>& gens = n.list("generators");
        expr_child(gens[0].as_node(), "iter", s);
        throw_point(s);
        State body = s;
        shadow_.push_back(comprehension_names(n));
        for (size_t i = 0; i < gens.size(); ++i) {
            if (i > 0) {
                expr_child(gens[i].as_node(), "iter", body);
            }
            for (const AstNode& iv : gens[i].as_node().nodes("ifs")) {
                body = cond(iv, body).first;
            }
        }
        for (const char* f : {"elt", "key", "value"}) {
            expr_child(n, f, body);
        }
        shadow_.pop_back();
        // The body may run zero times: only the pre-body state is definite.
        // A walrus inside binds the enclosing scope, and stays a may-assign.
        s.may.or_with(body.may);
    }

    void closure_reads(const AstNode& scope, State& s) {
        FreeScan fs;
        fs.walk(scope);
        for (const AstNode* n : fs.out) {
            read(*n, s);
        }
    }

    void expr(const AstNode& e, State& s) {
        if (!s.reach) {
            return;
        }
        const std::string& k = e.kind();
        if (k == "Name") {
            read(e, s);
            return;
        }
        if (k == "Constant") {
            return;
        }
        if (k == "NamedExpr") {
            expr_child(e, "value", s);
            const AstNode& t = e.node("target");
            assign_target(t, s);
            return;
        }
        if (k == "BoolOp") {
            auto [t, f] = cond(e, s);
            s = std::move(t);
            join_into(s, f);
            return;
        }
        if (k == "IfExp") {
            const AstNode& test = e.node("test");
            auto [t, f] = cond(test, s);
            if (std::optional<bool> dead = facts(e).dead_branch) (*dead ? t : f).reach = false;
            expr_child(e, "body", t);
            expr_child(e, "orelse", f);
            s = std::move(t);
            join_into(s, f);
            return;
        }
        if (k == "Lambda") {
            closure_reads(e, s);  // its parameters have no default values
            return;
        }
        if (is_comprehension_kind(k)) {
            comprehension(e, s);
            return;
        }
        if (k == "Call") {
            const bool on_receiver = receiver_member(e.node("func")).has_value();
            if (!on_receiver) expr_child(e, "func", s);
            for (const AstNode& a : e.nodes("args")) expr(a, s);
            for (const AstNode& kv : e.nodes("keywords")) {
                expr_child(kv, "value", s);
            }
            if (on_receiver) read_member(e.node("func"), /*called=*/true, s);
            throw_point(s);
            return;
        }
        if (k == "Yield") {
            expr_child(e, "value", s);
            throw_point(s);
            return;
        }
        for_each_child(e, [&](const AstNode& c) { expr(c, s); });
        if (k == "Attribute") {
            if (e.node("ctx").kind() == "Load") read_member(e, /*called=*/false, s);
            if (!facts(e).field_access) may_raise(s);
        } else if (k == "Subscript" || k == "BinOp" || k == "UnaryOp" || k == "Compare" || k == "JoinedStr" || k == "Starred" ||
                   k == "Set" || k == "Dict") {  // the last two hash their keys
            if (!plain_operator(e) && !plain_display(e)) may_raise(s);
        }
    }

    // ---- statements --------------------------------------------------------

    void stmts(const NodeList& list, State& s) {
        for (const AstNode* n : list) {
            if (!s.reach) {
                return;
            }
            stmt(*n, s);
            if (facts(*n).static_tail_unreachable) s.reach = false;  // the checker drops the rest of the block
        }
    }
    void stmts(const std::vector<AstValue>& list, State& s) { stmts(node_list(list), s); }

    // `__emit_cpp__("...")`: the identifiers it names may be assigned, unless it is given arguments, which it only reads; a
    // leading return/break/continue/exit leaves the block.
    bool emit_cpp_stmt(const AstNode& call, State& s) {
        const AstNode& f = call.node("func");
        if (f.kind() != "Name" || f.string_field("id").value_or("") != "__emit_cpp__") {
            return false;
        }
        const natpy::frontend::GlueCall glue = natpy::frontend::glue_of(&call);
        for (const natpy::frontend::GlueCall::Argument& a : glue.args) {
            expr(*a.value, s);
        }
        std::string word;
        std::string first;
        auto flush = [&]() {
            if (word.empty()) {
                return;
            }
            if (first.empty()) {
                first = word;
            }
            if (word == "return") {
                opaque_return_ = true;  // the glue returns from the function itself (cpp-glue.md)
            }
            if (glue.args.empty()) {
                assign(word, s);
            }
            word.clear();
        };
        for (char c : glue.text) {
            if (std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '_') {
                word.push_back(c);
            } else {
                flush();
            }
        }
        flush();
        if (first == "return") {
            route_jump(kKeyReturn, s);
            s.reach = false;
        } else if (first == "break") {
            route_jump(kKeyBreak, s);
            s.reach = false;
        } else if (first == "continue") {
            route_jump(kKeyContinue, s);
            s.reach = false;
        } else if (first == "exit") {
            s.reach = false;
        }
        return true;
    }

    void stmt(const AstNode& n, State& s) {
        const std::string& k = n.kind();
        if (k == "Expr") {
            const AstNode& v = n.node("value");
            if (v.kind() == "Call" && emit_cpp_stmt(v, s)) {
                return;
            }
            expr(v, s);
            if (is_noreturn_call(v)) {
                throw_point(s);
                s.reach = false;
            }
        } else if (k == "Assign") {
            expr_child(n, "value", s);
            for (const AstNode& tv : n.nodes("targets")) {
                assign_target(tv, s, &n.node("value"));
            }
        } else if (k == "AugAssign") {
            const AstNode& t = n.node("target");
            expr(t, s);  // reads the target's current value
            read_member(t, /*called=*/false, s);
            expr_child(n, "value", s);
            may_raise(s);
            assign_target(t, s);
        } else if (k == "AnnAssign") {
            // A bare `x: T` binds nothing.
            if (const AstNode* v = n.child("value")) {
                expr(*v, s);
                const AstNode& t = n.node("target");
                assign_target(t, s);
            }
        } else if (k == "Delete") {
            for (const AstNode& t : n.nodes("targets")) {
                if (t.kind() == "Name") {
                    read(t, s);
                    kill(t.string_field("id").value_or(""), s);
                } else {
                    expr(t, s);
                }
            }
        } else if (k == "Return") {
            reachable_returns_.push_back(&n);
            expr_child(n, "value", s);
            route_jump(kKeyReturn, s);
            s.reach = false;
        } else if (k == "Raise") {
            expr_child(n, "exc", s);
            expr_child(n, "cause", s);
            throw_point(s);
            s.reach = false;
        } else if (k == "Assert") {
            const AstNode& test = n.node("test");
            auto [t, f] = cond(test, s);
            expr_child(n, "msg", f);
            throw_point(f);
            s = std::move(t);
        } else if (k == "Break") {
            route_jump(kKeyBreak, s);
            s.reach = false;
        } else if (k == "Continue") {
            route_jump(kKeyContinue, s);
            s.reach = false;
        } else if (k == "If") {
            if_stmt(n, s);
        } else if (k == "While") {
            while_stmt(n, s);
        } else if (k == "For") {
            for_stmt(n, s);
        } else if (k == "Try") {
            try_stmt(n, s);
        } else if (k == "FunctionDef") {
            def_stmt(n, s);
        }
        // Pass / Global / Nonlocal: no effect.
    }

    void def_stmt(const AstNode& n, State& s) {
        const AstNode& args = n.node("args");
        for (const char* f : {"defaults", "kw_defaults"}) {
            for (const AstNode& d : args.nodes(f)) expr(d, s);
        }
        closure_reads(n, s);
        assign(n.string_field("name").value_or(""), s);
        if (shared_.analyzed_defs.insert(&n).second) {
            std::unordered_set<std::string> ps;
            collect_param_names(args, ps);
            Analyzer nested(shared_, std::vector<std::string>(ps.begin(), ps.end()), node_list(n.list("body")));
            nested.run();
            // A nested def returning a value must not fall off its end either (check_definite_assignment).
            const AstNode* returns = n.child("returns");  // none: it returns nothing
            if (n.has(natpy::frontend::kIsAsyncField)) returns = &returns->node("slice");  // `_Coroutine[T]`
            if (nested.end_reachable() && returns != nullptr && !natpy::frontend::is_none_literal(*returns)) {
                shared_.missing_returns.push_back(&n);
            }
        }
    }

    void if_stmt(const AstNode& n, State& s) {
        const AstNode& test = n.node("test");
        auto [t, f] = cond(test, s);
        if (std::optional<bool> dead = facts(n).dead_branch) (*dead ? t : f).reach = false;
        stmts(n.list("body"), t);
        stmts(n.list("orelse"), f);
        s = std::move(t);
        join_into(s, f);
    }

    // The loop-header state only shrinks (must) / grows (may) across passes, so a loop's passes converge; findings from
    // earlier passes are a subset of the last pass's.
    void while_stmt(const AstNode& n, State& s) {
        const AstNode& test = n.node("test");
        const std::optional<bool> st = static_truth(test);
        LoopFrame lf;
        loops_.push_back(&lf);
        State h = s;
        State exit_false = fresh();
        for (;;) {
            lf.brk = fresh();
            lf.cont = fresh();
            auto [t, f] = cond(test, h);
            if (st.has_value()) {
                (*st ? f : t).reach = false;
            }
            stmts(n.list("body"), t);
            State hn = s;
            join_into(hn, t);
            join_into(hn, lf.cont);
            exit_false = std::move(f);
            if (same_state(hn, h)) {
                break;
            }
            h = std::move(hn);
        }
        loops_.pop_back();
        State after = std::move(exit_false);
        stmts(n.list("orelse"), after);
        join_into(after, lf.brk);
        s = std::move(after);
    }

    void for_stmt(const AstNode& n, State& s) {
        expr_child(n, "iter", s);
        LoopFrame lf;
        loops_.push_back(&lf);
        State h = s;
        for (;;) {
            lf.brk = fresh();
            lf.cont = fresh();
            throw_point(h);  // the iterator's next()
            State body = h;
            const AstNode& t = n.node("target");
            assign_target(t, body);
            stmts(n.list("body"), body);
            State hn = s;
            join_into(hn, body);
            join_into(hn, lf.cont);
            if (same_state(hn, h)) {
                break;
            }
            h = std::move(hn);
        }
        loops_.pop_back();
        State after = std::move(h);  // exhaustion leaves the target as it was
        stmts(n.list("orelse"), after);
        join_into(after, lf.brk);
        s = std::move(after);
    }

    void try_stmt(const AstNode& n, State& s) {
        const std::vector<AstValue>& handlers = n.list("handlers");
        const bool has_finally = !n.list("finalbody").empty();

        const bool with_cannot_swallow = facts(n).with_exit_returns_none;

        State handler_in = fresh();
        State fin_exc = fresh();
        FinFrame frame;
        frame.loop_depth = loops_.size();
        if (has_finally) {
            fins_.push_back(&frame);
        }
        const size_t sinks_mark = sinks_.size();

        // An exception may leave before the first call, so the try-entry
        // state reaches its handlers and its finally.
        if (!handlers.empty()) {
            if (fields_ == nullptr) join_into(handler_in, s);
            sinks_.push_back(&handler_in);
        }
        if (has_finally) {
            if (fields_ == nullptr) join_into(fin_exc, s);
            sinks_.push_back(&fin_exc);
        }

        State cur = s;
        stmts(n.list("body"), cur);

        // Handlers and else are no longer covered by the handlers, but an
        // exception in them still runs the finally.
        if (!handlers.empty()) {
            sinks_.erase(sinks_.begin() + static_cast<std::ptrdiff_t>(sinks_mark));
        }
        stmts(n.list("orelse"), cur);
        State normal = std::move(cur);

        for (const AstValue& hv : handlers) {
            const AstNode& h = hv.as_node();
            State hs = handler_in;
            if (const AstNode* ty = h.child("type")) {
                expr(*ty, hs);
            }
            const std::string bound = h.string_field("name").value_or("");
            if (!bound.empty()) {
                assign(bound, hs);
            }
            stmts(h.list("body"), hs);
            if (!bound.empty()) {
                kill(bound, hs);  // `e` is unbound again once its handler ends
            }
            if (with_cannot_swallow) {
                hs.reach = false;  // an `__exit__ -> None` can never swallow
            }
            join_into(normal, hs);
        }

        sinks_.resize(sinks_mark);
        if (has_finally) {
            fins_.pop_back();
            const std::vector<AstValue>& finalbody = n.list("finalbody");
            if (normal.reach) {
                stmts(finalbody, normal);
            }
            stmts(finalbody, fin_exc);
            throw_point(fin_exc);  // the in-flight exception resumes outward
            for (auto& [key, js] : frame.jumps) {
                State j = js;
                stmts(finalbody, j);
                reroute(key, j);
            }
        }
        s = std::move(normal);
    }
};

// What the cases of the `match` that ends `body` leave, for the message of a missing `return`; "" where they leave nothing.
std::string untaken_values(const TypedNode& body) {
    const TypedNode* last = &body;
    if (!body.children.empty()) last = &body.children.back();
    while (last->kind == natpy::ir::TypedNodeKind::If && last->ast->has(natpy::sema::kMatchCaseField)) {
        if (last->children.size() < 3) {
            return last->annotations.unmatched.empty() ? "" : "; its last 'match' has no case for " + last->annotations.unmatched;
        }
        last = &last->children[2].children.back();
    }
    return "";
}

}  // namespace

void collect_scope_bindings(const AstNode& stmt, std::unordered_set<std::string>& out) {
    Binder b;
    b.node(stmt);
    out.insert(b.names.begin(), b.names.end());
}

std::set<std::string> unassigned_fields(const TypedFunctionBody& body, const std::map<std::string, ResolvedInterface>& interfaces,
                                        const std::map<std::string, std::string>& field_of, const MemberReader& on_read) {
    TypeMap types;
    index_typed_nodes(body.body, types);
    Shared shared;
    shared.types = &types;
    shared.interfaces = &interfaces;
    NodeList statements;
    for (const TypedNode& c : body.body.children) statements.push_back(c.ast);
    const ReceiverFields fields{body.receiver_name, field_of, on_read};
    Analyzer analyzer(shared, {}, std::move(statements), &fields);
    analyzer.run();
    std::set<std::string> out;
    for (const auto& [member, field] : field_of) {
        if (!analyzer.assigned_at_exit(field)) out.insert(field);
    }
    return out;
}

bool check_definite_assignment(TypedModule& typed, const std::map<std::string, ResolvedInterface>& interfaces,
                               DiagnosticSink& diagnostics) {
    bool ok = true;
    for (const auto& [qname, tfb] : typed.functions) {
        natpy::sema::ClassInterface* owner = nullptr;
        const ResolvedFunction* rf = &function_of(interfaces, typed.dotted_name + "::" + qname, &owner);
        TypeMap types;
        index_typed_nodes(tfb.body, types);
        Shared shared;
        shared.types = &types;

        std::vector<std::string> params;
        if (!tfb.receiver_name.empty()) {
            params.push_back(tfb.receiver_name);
        }
        for (const auto& p : rf->params) {
            params.push_back(p.name);
        }
        NodeList body;
        for (const TypedNode& c : tfb.body.children) {
            body.push_back(c.ast);
        }
        shared.interfaces = &interfaces;
        Analyzer analyzer(shared, params, std::move(body));
        analyzer.run();

        // What may follow the body (control-flow.md §5): a `-> NoReturn` function never returns, and a function
        // returning a value never falls off its end (an implicit `return None`, which its C++ has no value for).
        // A generator's end is its StopIteration; the stub of an abstract or a protocol method raises there; an
        // `@overload` stub has no body of its own to check.
        if (rf->is_noreturn) {
            for (const AstNode* ret : analyzer.reachable_returns()) {
                diagnostics.emplace_back(Severity::Error, Stage::Check,
                                         "'" + rf->name + "' is declared NoReturn but returns", ret->span());
                ok = false;
            }
            if (analyzer.end_reachable()) {
                diagnostics.emplace_back(Severity::Error, Stage::Check,
                                         "'" + rf->name + "' is declared NoReturn but can reach the end of its body",
                                         rf->span);
                ok = false;
            }
        } else if (!rf->body_returns_none() && !rf->is_overload &&
                   !((rf->is_abstract || (owner != nullptr && owner->is_protocol)) && is_stub_body(tfb.body)) &&
                   analyzer.end_reachable()) {
            diagnostics.emplace_back(Severity::Error, Stage::Check,
                                     "missing return statement: '" + rf->name +
                                         "' can reach the end of its body without returning a value" + untaken_values(tfb.body),
                                     rf->span);
            ok = false;
        }
        for (const AstNode* def : shared.missing_returns) {
            diagnostics.emplace_back(Severity::Error, Stage::Check,
                                     "missing return statement: '" + def->string_field("name").value_or("") +
                                         "' can reach the end of its body without returning a value",
                                     def->span());
            ok = false;
        }

        std::vector<std::pair<const AstNode*, Finding>> found(shared.findings.begin(), shared.findings.end());
        std::sort(found.begin(), found.end(), [](const auto& a, const auto& b) {
            return std::make_pair(a.first->span().line.value_or(0), a.first->span().column.value_or(0)) <
                   std::make_pair(b.first->span().line.value_or(0), b.first->span().column.value_or(0));
        });
        for (const auto& [site, f] : found) {
            if (!f.flagged) {
                continue;
            }
            const std::string message = f.may_any
                                            ? "local variable '" + f.name + "' is possibly unbound"
                                            : "local variable '" + f.name + "' referenced before assignment";
            diagnostics.emplace_back(Severity::Error, Stage::Check, message, site->span());
            ok = false;
        }
    }
    return ok;
}

}  // namespace natpy::analysis
