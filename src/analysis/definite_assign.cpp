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
#include "../frontend/ast.h"
#include "../frontend/glue_call.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"

namespace natpy::analysis {

namespace {

using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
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
        if (v.is_node()) {
            out.push_back(&v.as_node());
        }
    }
    return out;
}

bool is_comprehension_kind(const std::string& k) {
    return k == "ListComp" || k == "SetComp" || k == "DictComp" || k == "GeneratorExp";
}

bool is_load_name(const AstNode& n) {
    const AstNode* ctx = n.child("ctx");
    return ctx == nullptr || ctx->kind() == "Load";
}

void collect_param_names(const AstNode* args, std::unordered_set<std::string>& out) {
    if (args == nullptr) {
        return;
    }
    for (const char* f : {"posonlyargs", "args", "kwonlyargs"}) {
        for (const AstValue& v : args->list(f)) {
            if (v.is_node()) {
                out.insert(v.as_node().string_field("arg").value_or(""));
            }
        }
    }
    for (const char* f : {"vararg", "kwarg"}) {
        if (const AstNode* a = args->child(f)) {
            out.insert(a->string_field("arg").value_or(""));
        }
    }
}

void collect_target_names(const AstNode& t, std::unordered_set<std::string>& out) {
    const std::string& k = t.kind();
    if (k == "Name") {
        out.insert(t.string_field("id").value_or(""));
    } else if (k == "Tuple" || k == "List") {
        for (const AstValue& e : t.list("elts")) {
            if (e.is_node()) {
                collect_target_names(e.as_node(), out);
            }
        }
    } else if (k == "Starred") {
        if (const AstNode* v = t.child("value")) {
            collect_target_names(*v, out);
        }
    }
}

// The name an import alias binds in its scope.
std::string import_bound_name(const AstNode& stmt, const AstNode& alias) {
    std::string nm = alias.string_field("asname").value_or("");
    if (nm.empty()) {
        nm = alias.string_field("name").value_or("");
        if (stmt.kind() == "Import") {
            nm = nm.substr(0, nm.find('.'));
        }
    }
    return nm;
}

// The names a scope's own body binds (assignment targets, loop targets,
// imports, handler names, walrus targets, nested def/class names, `del`
// targets), without descending into nested scopes. `global`/`nonlocal`
// declarations are collected separately: those names are not this scope's.
class Binder {
public:
    std::vector<std::string> names;  // first-bound order
    std::unordered_set<std::string> declared_outer;

    void stmts(const std::vector<AstValue>& list) {
        for (const AstValue& v : list) {
            value(v);
        }
    }
    void stmts(const NodeList& list) {
        for (const AstNode* n : list) {
            node(*n);
        }
    }

    std::vector<std::string> local_names() const {
        std::vector<std::string> out;
        for (const std::string& n : names) {
            if (declared_outer.count(n) == 0) {
                out.push_back(n);
            }
        }
        return out;
    }

private:
    std::unordered_set<std::string> seen_;

    void add(const std::string& n) {
        if (!n.empty() && seen_.insert(n).second) {
            names.push_back(n);
        }
    }

    void target(const AstNode& t) {
        const std::string& k = t.kind();
        if (k == "Name") {
            add(t.string_field("id").value_or(""));
        } else if (k == "Tuple" || k == "List") {
            for (const AstValue& e : t.list("elts")) {
                if (e.is_node()) {
                    target(e.as_node());
                }
            }
        } else if (k == "Starred") {
            if (const AstNode* v = t.child("value")) {
                target(*v);
            }
        } else {
            node(t);  // an attribute/subscript target can still hold a walrus
        }
    }

    void value(const AstValue& v) {
        if (v.is_node()) {
            node(v.as_node());
        } else if (v.is_list()) {
            for (const AstValue& e : v.as_list()) {
                value(e);
            }
        }
    }

    void value_of(const AstNode& n, const char* field) {
        if (const AstNode* c = n.child(field)) {
            node(*c);
        }
    }

    void node(const AstNode& n) {
        const std::string& k = n.kind();
        if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef") {
            add(n.string_field("name").value_or(""));
            return;
        }
        if (k == "Lambda") {
            return;
        }
        if (k == "Global" || k == "Nonlocal") {
            for (const AstValue& nv : n.list("names")) {
                if (nv.is_string()) {
                    declared_outer.insert(nv.as_string());
                }
            }
            return;
        }
        if (k == "Assign") {
            for (const AstValue& tv : n.list("targets")) {
                if (tv.is_node()) {
                    target(tv.as_node());
                }
            }
            value_of(n, "value");
            return;
        }
        if (k == "AnnAssign" || k == "AugAssign") {
            if (const AstNode* t = n.child("target")) {
                target(*t);
            }
            value_of(n, "value");
            return;
        }
        if (k == "For" || k == "AsyncFor") {
            if (const AstNode* t = n.child("target")) {
                target(*t);
            }
            value_of(n, "iter");
            stmts(n.list("body"));
            stmts(n.list("orelse"));
            return;
        }
        if (k == "Delete") {
            for (const AstValue& tv : n.list("targets")) {
                if (tv.is_node()) {
                    target(tv.as_node());
                }
            }
            return;
        }
        if (k == "Import" || k == "ImportFrom") {
            for (const AstValue& av : n.list("names")) {
                if (av.is_node()) {
                    const std::string nm = import_bound_name(n, av.as_node());
                    if (nm != "*") {
                        add(nm);
                    }
                }
            }
            return;
        }
        if (k == "ExceptHandler") {
            add(n.string_field("name").value_or(""));
            value_of(n, "type");
            stmts(n.list("body"));
            return;
        }
        if (k == "NamedExpr") {
            if (const AstNode* t = n.child("target")) {
                target(*t);
            }
            value_of(n, "value");
            return;
        }
        if (is_comprehension_kind(k)) {
            // Comprehension targets are the comprehension's own; a walrus in
            // it binds in the enclosing scope.
            for (const AstValue& gv : n.list("generators")) {
                if (gv.is_node()) {
                    value_of(gv.as_node(), "iter");
                    for (const AstValue& iv : gv.as_node().list("ifs")) {
                        value(iv);
                    }
                }
            }
            for (const char* f : {"elt", "key", "value"}) {
                value_of(n, f);
            }
            return;
        }
        for (const auto& [f, v] : n.fields()) {
            (void)f;
            value(v);
        }
    }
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
        if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda") {
            // Decorators and defaults evaluate in the enclosing scope.
            for (const AstValue& d : n.list("decorator_list")) {
                value(d);
            }
            if (const AstNode* args = n.child("args")) {
                for (const char* f : {"defaults", "kw_defaults"}) {
                    for (const AstValue& d : args->list(f)) {
                        value(d);
                    }
                }
            }
            std::unordered_set<std::string> locals;
            collect_param_names(n.child("args"), locals);
            if (k == "Lambda") {
                shadows_.push_back(std::move(locals));
                if (const AstNode* b = n.child("body")) {
                    walk(*b);
                }
            } else {
                push_body_scope(n.list("body"), std::move(locals));
                for (const AstValue& sv : n.list("body")) {
                    value(sv);
                }
            }
            shadows_.pop_back();
            return;
        }
        if (k == "ClassDef") {
            for (const char* f : {"decorator_list", "bases", "keywords"}) {
                for (const AstValue& d : n.list(f)) {
                    value(d);
                }
            }
            push_body_scope(n.list("body"), {});
            for (const AstValue& sv : n.list("body")) {
                value(sv);
            }
            shadows_.pop_back();
            return;
        }
        if (is_comprehension_kind(k)) {
            std::unordered_set<std::string> targets;
            for (const AstValue& gv : n.list("generators")) {
                if (gv.is_node()) {
                    if (const AstNode* t = gv.as_node().child("target")) {
                        collect_target_names(*t, targets);
                    }
                }
            }
            shadows_.push_back(std::move(targets));
            for (const auto& [f, v] : n.fields()) {
                (void)f;
                value(v);
            }
            shadows_.pop_back();
            return;
        }
        for (const auto& [f, v] : n.fields()) {
            (void)f;
            value(v);
        }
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

    void push_body_scope(const std::vector<AstValue>& body, std::unordered_set<std::string> locals) {
        Binder b;
        b.stmts(body);
        for (const std::string& n : b.local_names()) {
            locals.insert(n);
        }
        shadows_.push_back(std::move(locals));
    }

    void value(const AstValue& v) {
        if (v.is_node()) {
            walk(v.as_node());
        } else if (v.is_list()) {
            for (const AstValue& e : v.as_list()) {
                value(e);
            }
        }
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

bool same_state(const State& a, const State& b) {
    return a.reach == b.reach && (!a.reach || (a.must == b.must && a.may == b.may));
}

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

const ResolvedFunction* find_resolved_function(const ResolvedInterface& iface, const std::string& key);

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
        if (v == nullptr || v->is_null()) {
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
        const AstNode* op = e.child("op");
        const AstNode* operand = e.child("operand");
        if (op != nullptr && op->kind() == "Not" && operand != nullptr) {
            if (std::optional<bool> t = static_truth(*operand)) {
                return !*t;
            }
        }
    }
    return std::nullopt;
}

class Analyzer {
public:
    Analyzer(Shared& shared, const std::vector<std::string>& params, NodeList body)
        : shared_(shared), types_(*shared.types), body_(std::move(body)), params_(params) {
        Binder b;
        b.stmts(body_);
        for (const std::string& p : params_) {
            add_name(p);
        }
        for (const std::string& n : b.local_names()) {
            add_name(n);
        }
    }

    void run() {
        State s = fresh();
        s.reach = true;
        for (const std::string& p : params_) {
            assign(p, s);
        }
        stmts(body_, s);
        end_reachable_ = s.reach;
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
        if (call.kind() != "Call" || shared_.interfaces == nullptr) {
            return false;
        }
        const TypedNode* tn = typed(call);
        if (tn == nullptr || !tn->annotations.callee.has_value() ||
            tn->annotations.callee->kind != natpy::ir::CalleeRef::Kind::Function) {
            return false;
        }
        const std::string& key = tn->annotations.callee->key;
        const std::string::size_type sep = key.find("::");
        if (sep == std::string::npos) {
            return false;
        }
        auto it = shared_.interfaces->find(key.substr(0, sep));
        if (it == shared_.interfaces->end()) {
            return false;
        }
        const ResolvedFunction* rf = find_resolved_function(it->second, key.substr(sep + 2));
        return rf != nullptr && rf->is_noreturn;
    }

    void add_name(const std::string& n) {
        if (!n.empty() && names_.find(n) == names_.end()) {
            const size_t i = names_.size();
            names_.emplace(n, i);
        }
    }

    State fresh() const {
        State s;
        s.must = Bits(names_.size());
        s.may = Bits(names_.size());
        return s;
    }

    const TypedNode* typed(const AstNode& n) const {
        auto it = types_.find(&n);
        return it == types_.end() ? nullptr : it->second;
    }

    bool shadowed(const std::string& n) const {
        for (const auto& s : shadow_) {
            if (s.count(n) != 0) {
                return true;
            }
        }
        return false;
    }

    void read(const AstNode& site, const State& s) {
        if (!s.reach || !is_load_name(site)) {
            return;
        }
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
        if (!s.reach) {
            return;
        }
        auto it = names_.find(name);
        if (it != names_.end()) {
            s.must.set(it->second);
            s.may.set(it->second);
        }
    }

    void kill(const std::string& name, State& s) {
        auto it = names_.find(name);
        if (s.reach && it != names_.end()) {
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
        if (!s.reach) {
            return;
        }
        const int loop_idx = static_cast<int>(loops_.size()) - 1;
        reroute(kind == kKeyReturn ? kKeyReturn : kind + std::max(loop_idx, 0), s);
    }

    void reroute(int key, const State& s) {
        if (!s.reach) {
            return;
        }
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
            return;
        }
        const int idx = loop_of(key);
        if (idx < static_cast<int>(loops_.size())) {
            join_into(key >= kKeyContinue ? loops_[idx]->cont : loops_[idx]->brk, s);
        }
    }

    static int loop_of(int key) { return key >= kKeyContinue ? key - kKeyContinue : key - kKeyBreak; }

    // ---- expressions -------------------------------------------------------

    void assign_target(const AstNode& t, State& s) {
        const std::string& k = t.kind();
        if (k == "Name") {
            assign(t.string_field("id").value_or(""), s);
        } else if (k == "Tuple" || k == "List") {
            for (const AstValue& e : t.list("elts")) {
                if (e.is_node()) {
                    assign_target(e.as_node(), s);
                }
            }
        } else if (k == "Starred") {
            if (const AstNode* v = t.child("value")) {
                assign_target(*v, s);
            }
        } else {
            expr(t, s);  // attribute/subscript store: the base is read
        }
    }

    void expr_value(const AstValue& v, State& s) {
        if (v.is_node()) {
            expr(v.as_node(), s);
        } else if (v.is_list()) {
            for (const AstValue& e : v.as_list()) {
                expr_value(e, s);
            }
        }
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
            const AstNode* op = e.child("op");
            const bool is_and = op != nullptr && op->kind() == "And";
            State cur = std::move(s);
            State exit = fresh();
            for (const AstValue& v : e.list("values")) {
                if (!v.is_node()) {
                    continue;
                }
                auto [t, f] = cond(v.as_node(), cur);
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
            const AstNode* op = e.child("op");
            const AstNode* operand = e.child("operand");
            if (op != nullptr && op->kind() == "Not" && operand != nullptr) {
                auto [t, f] = cond(*operand, std::move(s));
                return {std::move(f), std::move(t)};
            }
        }
        expr(e, s);
        State t = s;
        State f = s;
        if (std::optional<bool> st = static_truth(e)) {
            (*st ? f : t).reach = false;
        }
        return {std::move(t), std::move(f)};
    }

    void comprehension(const AstNode& n, State& s) {
        const std::vector<AstValue>& gens = n.list("generators");
        if (!gens.empty() && gens[0].is_node()) {
            expr_child(gens[0].as_node(), "iter", s);
        }
        throw_point(s);
        State body = s;
        std::unordered_set<std::string> targets;
        for (const AstValue& gv : gens) {
            if (gv.is_node()) {
                if (const AstNode* t = gv.as_node().child("target")) {
                    collect_target_names(*t, targets);
                }
            }
        }
        shadow_.push_back(std::move(targets));
        for (size_t i = 0; i < gens.size(); ++i) {
            if (!gens[i].is_node()) {
                continue;
            }
            if (i > 0) {
                expr_child(gens[i].as_node(), "iter", body);
            }
            for (const AstValue& iv : gens[i].as_node().list("ifs")) {
                if (iv.is_node()) {
                    body = cond(iv.as_node(), body).first;
                }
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
            if (const AstNode* t = e.child("target")) {
                assign_target(*t, s);
            }
            return;
        }
        if (k == "BoolOp") {
            auto [t, f] = cond(e, s);
            s = std::move(t);
            join_into(s, f);
            return;
        }
        if (k == "IfExp") {
            const AstNode* test = e.child("test");
            if (test == nullptr) {
                return;
            }
            auto [t, f] = cond(*test, s);
            if (const TypedNode* tn = typed(e); tn != nullptr && tn->annotations.dead_branch.has_value()) {
                (*tn->annotations.dead_branch ? t : f).reach = false;
            }
            expr_child(e, "body", t);
            expr_child(e, "orelse", f);
            s = std::move(t);
            join_into(s, f);
            return;
        }
        if (k == "Lambda") {
            if (const AstNode* args = e.child("args")) {
                for (const char* f : {"defaults", "kw_defaults"}) {
                    for (const AstValue& d : args->list(f)) {
                        expr_value(d, s);
                    }
                }
            }
            closure_reads(e, s);
            return;
        }
        if (is_comprehension_kind(k)) {
            comprehension(e, s);
            return;
        }
        if (k == "Call") {
            expr_child(e, "func", s);
            for (const AstValue& av : e.list("args")) {
                expr_value(av, s);
            }
            for (const AstValue& kv : e.list("keywords")) {
                if (kv.is_node()) {
                    expr_child(kv.as_node(), "value", s);
                }
            }
            throw_point(s);
            return;
        }
        if (k == "Await" || k == "Yield" || k == "YieldFrom") {
            expr_child(e, "value", s);
            throw_point(s);
            return;
        }
        for (const auto& [f, v] : e.fields()) {
            (void)f;
            expr_value(v, s);
        }
    }

    // ---- statements --------------------------------------------------------

    void stmts(const NodeList& list, State& s) {
        for (const AstNode* n : list) {
            if (!s.reach) {
                return;
            }
            stmt(*n, s);
            if (const TypedNode* tn = typed(*n); tn != nullptr && tn->annotations.static_tail_unreachable) {
                s.reach = false;  // the checker drops the rest of the block
            }
        }
    }
    void stmts(const std::vector<AstValue>& list, State& s) { stmts(node_list(list), s); }

    // `__emit_cpp__("...")`: the identifiers it names may be assigned, unless it is given arguments, which it only reads; a
    // leading return/raise/break/continue leaves the block.
    bool emit_cpp_stmt(const AstNode& call, State& s) {
        const AstNode* f = call.child("func");
        if (f == nullptr || f->kind() != "Name" || f->string_field("id").value_or("") != "__emit_cpp__") {
            return false;
        }
        const natpy::frontend::GlueCall glue = natpy::frontend::glue_of(&call);
        for (const natpy::frontend::GlueCall::Argument& a : glue.args) {
            if (a.value != nullptr) expr(*a.value, s);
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
        } else if (first == "raise") {
            throw_point(s);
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
            const AstNode* v = n.child("value");
            if (v != nullptr) {
                if (v->kind() == "Call" && emit_cpp_stmt(*v, s)) {
                    return;
                }
                expr(*v, s);
                if (is_noreturn_call(*v)) {
                    throw_point(s);
                    s.reach = false;
                }
            }
        } else if (k == "Assign") {
            expr_child(n, "value", s);
            for (const AstValue& tv : n.list("targets")) {
                if (tv.is_node()) {
                    assign_target(tv.as_node(), s);
                }
            }
        } else if (k == "AugAssign") {
            const AstNode* t = n.child("target");
            if (t != nullptr) {
                expr(*t, s);  // reads the target's current value
            }
            expr_child(n, "value", s);
            if (t != nullptr) {
                assign_target(*t, s);
            }
        } else if (k == "AnnAssign") {
            // A bare `x: T` binds nothing.
            if (const AstNode* v = n.child("value")) {
                expr(*v, s);
                if (const AstNode* t = n.child("target")) {
                    assign_target(*t, s);
                }
            }
        } else if (k == "Delete") {
            for (const AstValue& tv : n.list("targets")) {
                if (!tv.is_node()) {
                    continue;
                }
                const AstNode& t = tv.as_node();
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
            if (const AstNode* test = n.child("test")) {
                auto [t, f] = cond(*test, s);
                expr_child(n, "msg", f);
                throw_point(f);
                s = std::move(t);
            }
        } else if (k == "Break") {
            route_jump(kKeyBreak, s);
            s.reach = false;
        } else if (k == "Continue") {
            route_jump(kKeyContinue, s);
            s.reach = false;
        } else if (k == "Import" || k == "ImportFrom") {
            for (const AstValue& av : n.list("names")) {
                if (av.is_node()) {
                    assign(import_bound_name(n, av.as_node()), s);
                }
            }
        } else if (k == "If") {
            if_stmt(n, s);
        } else if (k == "While") {
            while_stmt(n, s);
        } else if (k == "For" || k == "AsyncFor") {
            for_stmt(n, s);
        } else if (k == "Try" || k == "TryStar") {
            try_stmt(n, s);
        } else if (k == "FunctionDef" || k == "AsyncFunctionDef") {
            def_stmt(n, s);
        } else if (k == "ClassDef") {
            for (const char* f : {"decorator_list", "bases", "keywords"}) {
                for (const AstValue& d : n.list(f)) {
                    expr_value(d, s);
                }
            }
            closure_reads(n, s);
            assign(n.string_field("name").value_or(""), s);
        }
        // Pass / Global / Nonlocal: no effect.
    }

    void def_stmt(const AstNode& n, State& s) {
        for (const AstValue& d : n.list("decorator_list")) {
            expr_value(d, s);
        }
        if (const AstNode* args = n.child("args")) {
            for (const char* f : {"defaults", "kw_defaults"}) {
                for (const AstValue& d : args->list(f)) {
                    expr_value(d, s);
                }
            }
        }
        closure_reads(n, s);
        assign(n.string_field("name").value_or(""), s);
        if (shared_.analyzed_defs.insert(&n).second) {
            std::unordered_set<std::string> ps;
            collect_param_names(n.child("args"), ps);
            Analyzer nested(shared_, std::vector<std::string>(ps.begin(), ps.end()), node_list(n.list("body")));
            nested.run();
            // A nested def returning a value must not fall off its end either (check_definite_assignment).
            const AstNode* returns = n.child("returns");
            if (nested.end_reachable() && returns != nullptr && !is_none_annotation(*returns) &&
                !body_yields(n.list("body"))) {
                shared_.missing_returns.push_back(&n);
            }
        }
    }

    static bool is_none_annotation(const AstNode& a) {
        if (a.kind() == "Constant") {
            const AstValue* v = a.get("value");
            return v == nullptr || v->is_null() || (v->is_string() && v->as_string() == "None");
        }
        return a.kind() == "Name" && a.string_field("id").value_or("") == "None";
    }

    // A `yield` in a def's own body (not in a nested def/lambda/class): the def is a generator.
    static bool body_yields(const std::vector<AstValue>& list) {
        for (const AstValue& v : list) {
            if (v.is_node() && node_yields(v.as_node())) {
                return true;
            }
        }
        return false;
    }
    static bool node_yields(const AstNode& n) {
        const std::string& k = n.kind();
        if (k == "Yield" || k == "YieldFrom") {
            return true;
        }
        if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda" || k == "ClassDef") {
            return false;
        }
        for (const auto& [f, v] : n.fields()) {
            (void)f;
            if (v.is_node() && node_yields(v.as_node())) {
                return true;
            }
            if (v.is_list() && body_yields(v.as_list())) {
                return true;
            }
        }
        return false;
    }

    void if_stmt(const AstNode& n, State& s) {
        const AstNode* test = n.child("test");
        if (test == nullptr) {
            return;
        }
        auto [t, f] = cond(*test, s);
        if (const TypedNode* tn = typed(n); tn != nullptr && tn->annotations.dead_branch.has_value()) {
            (*tn->annotations.dead_branch ? t : f).reach = false;
        }
        stmts(n.list("body"), t);
        stmts(n.list("orelse"), f);
        s = std::move(t);
        join_into(s, f);
    }

    // The loop-header state only shrinks (must) / grows (may) across passes,
    // so this converges long before the cap; findings from earlier passes are
    // a subset of the last pass's.
    static constexpr int kMaxPasses = 64;

    void while_stmt(const AstNode& n, State& s) {
        const AstNode* test = n.child("test");
        if (test == nullptr) {
            return;
        }
        const std::optional<bool> st = static_truth(*test);
        LoopFrame lf;
        loops_.push_back(&lf);
        State h = s;
        State exit_false = fresh();
        for (int pass = 0; pass < kMaxPasses; ++pass) {
            lf.brk = fresh();
            lf.cont = fresh();
            auto [t, f] = cond(*test, h);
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
        if (!s.reach) {
            return;
        }
        LoopFrame lf;
        loops_.push_back(&lf);
        State h = s;
        for (int pass = 0; pass < kMaxPasses; ++pass) {
            lf.brk = fresh();
            lf.cont = fresh();
            throw_point(h);  // the iterator's next()
            State body = h;
            if (const AstNode* t = n.child("target")) {
                assign_target(*t, body);
            }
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

        bool with_cannot_swallow = false;
        if (n.bool_field("__natpy_with_marker").value_or(false)) {
            if (const TypedNode* tn = typed(n)) {
                with_cannot_swallow = tn->annotations.with_exit_returns_none;
            }
        }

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
            join_into(handler_in, s);
            sinks_.push_back(&handler_in);
        }
        if (has_finally) {
            join_into(fin_exc, s);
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
            if (!hv.is_node()) {
                continue;
            }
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
            if (fin_exc.reach) {
                State e = fin_exc;
                stmts(finalbody, e);
                throw_point(e);  // the in-flight exception resumes outward
            }
            for (auto& [key, js] : frame.jumps) {
                State j = js;
                stmts(finalbody, j);
                reroute(key, j);
            }
        }
        s = std::move(normal);
    }
};

// A method of a `Protocol` class: a contract whose members only state signatures (generics.md §3).
bool in_protocol_class(const ResolvedInterface& iface, const std::string& key) {
    const std::string qualified_name = natpy::sema::split_overload_body_key(key).first;
    const std::string::size_type dot = qualified_name.rfind('.');
    if (dot == std::string::npos) {
        return false;
    }
    auto cit = iface.classes.find(qualified_name.substr(0, dot));
    return cit != iface.classes.end() && cit->second.is_protocol;
}

const ResolvedFunction* find_resolved_function(const ResolvedInterface& iface, const std::string& key) {
    auto [qualified_name, overload_index] = natpy::sema::split_overload_body_key(key);
    const ResolvedFunction* rf = nullptr;
    const std::string::size_type dot = qualified_name.rfind('.');
    if (dot == std::string::npos) {
        auto it = iface.functions.find(qualified_name);
        if (it != iface.functions.end()) {
            rf = &it->second;
        }
    } else if (auto cit = iface.classes.find(qualified_name.substr(0, dot)); cit != iface.classes.end()) {
        const std::string method = qualified_name.substr(dot + 1);
        for (const ResolvedFunction& m : cit->second.methods) {
            if (m.name == method) {
                rf = &m;
                break;
            }
        }
    }
    if (rf == nullptr || !overload_index.has_value()) {
        return rf;
    }
    return *overload_index < rf->overloads.size() ? &rf->overloads[*overload_index] : nullptr;
}

}  // namespace

namespace {
// The binders Binder leaves to other passes: `with ... as` targets and `match` captures.
void collect_with_and_match_bindings(const AstValue& v, std::unordered_set<std::string>& out);
void collect_with_and_match_bindings(const AstNode& n, std::unordered_set<std::string>& out) {
    const std::string& k = n.kind();
    if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef" || k == "Lambda") return;
    if (k == "withitem") {
        if (const AstNode* t = n.child("optional_vars")) collect_target_names(*t, out);
    }
    if (k == "MatchAs" || k == "MatchStar") {
        std::string nm = n.string_field("name").value_or("");
        if (!nm.empty()) out.insert(nm);
    } else if (k == "MatchMapping") {
        std::string nm = n.string_field("rest").value_or("");
        if (!nm.empty()) out.insert(nm);
    }
    for (const auto& [f, v] : n.fields()) {
        (void)f;
        collect_with_and_match_bindings(v, out);
    }
}
void collect_with_and_match_bindings(const AstValue& v, std::unordered_set<std::string>& out) {
    if (v.is_node()) {
        collect_with_and_match_bindings(v.as_node(), out);
    } else if (v.is_list()) {
        for (const AstValue& e : v.as_list()) collect_with_and_match_bindings(e, out);
    }
}
}  // namespace

void collect_scope_bindings(const AstNode& stmt, std::unordered_set<std::string>& out) {
    Binder b;
    b.stmts(NodeList{&stmt});
    out.insert(b.names.begin(), b.names.end());
    collect_with_and_match_bindings(stmt, out);
}

bool check_definite_assignment(TypedModule& typed, const std::map<std::string, ResolvedInterface>& interfaces,
                               DiagnosticSink& diagnostics) {
    auto iface_it = interfaces.find(typed.dotted_name);
    if (iface_it == interfaces.end()) {
        return true;
    }
    bool ok = true;
    for (const auto& [qname, tfb] : typed.functions) {
        const ResolvedFunction* rf = find_resolved_function(iface_it->second, qname);
        if (rf == nullptr) {
            continue;
        }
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
            if (c.ast != nullptr) {
                body.push_back(c.ast);
            }
        }
        shared.interfaces = &interfaces;
        Analyzer analyzer(shared, params, std::move(body));
        analyzer.run();

        // What may follow the body (control-flow.md §5): a `-> NoReturn` function never returns, and a function
        // returning a value never falls off its end (an implicit `return None`, which its C++ has no value for).
        // A generator's end is its StopIteration; an abstract method, an `@overload` stub and a body the checker
        // left untyped (`@__opaque_body__`) have no body of their own to check.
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
        } else if (!rf->returns_none && !rf->is_generator && !rf->is_abstract && !rf->is_overload &&
                   !in_protocol_class(iface_it->second, qname) && !tfb.body.children.empty() &&
                   analyzer.end_reachable()) {
            diagnostics.emplace_back(Severity::Error, Stage::Check,
                                     "missing return statement: '" + rf->name +
                                         "' can reach the end of its body without returning a value",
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
