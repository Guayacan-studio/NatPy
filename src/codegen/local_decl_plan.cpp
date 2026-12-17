#include "local_decl_plan.h"

#include <algorithm>
#include <bit>
#include <cstdint>
#include <functional>
#include <set>
#include <utility>

namespace natpy::codegen {

namespace {

using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;
using natpy::sema::ResolvedType;

// A statement position: `index` into `block`'s children, or -1 for a `for` loop's target binding, which S6b emits
// at the top of the loop body ahead of the body's own statements.
struct Pos {
    const TypedNode* block = nullptr;
    long index = 0;
    bool operator<(const Pos& o) const {
        if (block != o.block) return std::less<const TypedNode*>()(block, o.block);
        return index < o.index;
    }
};

enum class EventKind { Read, Def, MayDef, Kill };

// How a Def binds its name: as a statement's own assignment target or a for-loop target -- the two shapes S6b
// declares a fresh C++ local at when none is in scope -- or from inside an expression (a walrus, an augmented
// assignment), which never declares.
enum class DefForm { Statement, LoopTarget, Expression };

struct Event {
    EventKind kind = EventKind::Read;
    DefForm form = DefForm::Expression;
    std::string name;
    const AstNode* site = nullptr;  // the bound/read Name node, or the NamedExpr of a walrus
    std::vector<Pos> chain;         // enclosing statement positions, outermost (the body root) first
    size_t node = 0;
};

struct BlockInfo {
    const TypedNode* parent = nullptr;
    long parent_index = 0;
    bool is_loop_body = false;
};

class Bitset {
public:
    explicit Bitset(size_t n = 0) : words_((n + 63) / 64, 0) {}
    void set(size_t i) { words_[i / 64] |= uint64_t{1} << (i % 64); }
    bool test(size_t i) const { return (words_[i / 64] >> (i % 64)) & 1U; }
    bool merge(const Bitset& o) {
        bool changed = false;
        for (size_t w = 0; w < words_.size(); ++w) {
            uint64_t next = words_[w] | o.words_[w];
            changed = changed || next != words_[w];
            words_[w] = next;
        }
        return changed;
    }
    void subtract(const Bitset& o) {
        for (size_t w = 0; w < words_.size(); ++w) words_[w] &= ~o.words_[w];
    }
    bool intersects(const Bitset& o) const {
        for (size_t w = 0; w < words_.size(); ++w) {
            if ((words_[w] & o.words_[w]) != 0) return true;
        }
        return false;
    }
    bool operator!=(const Bitset& o) const { return words_ != o.words_; }
    template <typename F>
    void for_each(F&& f) const {
        for (size_t w = 0; w < words_.size(); ++w) {
            uint64_t bits = words_[w];
            while (bits != 0) {
                int b = std::countr_zero(bits);
                f(w * 64 + static_cast<size_t>(b));
                bits &= bits - 1;
            }
        }
    }

private:
    std::vector<uint64_t> words_;
};

std::string name_id(const AstNode& n) { return n.string_field("id").value_or(""); }

bool is_comprehension(const std::string& k) {
    return k == "ListComp" || k == "SetComp" || k == "DictComp" || k == "GeneratorExp";
}

// Every Name a target expression binds (`a`, `a, (b, *c)`, ...); attribute/subscript targets bind none.
void target_names(const AstNode* t, std::set<std::string>& out) {
    if (t == nullptr) return;
    const std::string& k = t->kind();
    if (k == "Name") {
        out.insert(name_id(*t));
    } else if (k == "Tuple" || k == "List") {
        for (const AstValue& e : t->list("elts")) {
            if (e.is_node()) target_names(&e.as_node(), out);
        }
    } else if (k == "Starred") {
        target_names(t->child("value"), out);
    }
}

void lambda_param_names(const AstNode* args, std::set<std::string>& out) {
    if (args == nullptr) return;
    for (const char* field : {"posonlyargs", "args", "kwonlyargs"}) {
        for (const AstValue& a : args->list(field)) {
            if (a.is_node()) out.insert(a.as_node().string_field("arg").value_or(""));
        }
    }
    for (const char* field : {"vararg", "kwarg"}) {
        if (const AstNode* a = args->child(field)) out.insert(a->string_field("arg").value_or(""));
    }
}

// Every name bound anywhere inside a nested scope's own subtree (assignment/loop/walrus/with/except targets,
// nested def/class names), which makes it local to that scope rather than a read of the enclosing one.
void stored_names_deep(const AstNode& n, std::set<std::string>& out) {
    const std::string& k = n.kind();
    if (k == "Name") {
        const AstNode* ctx = n.child("ctx");
        if (ctx != nullptr && ctx->kind() == "Store") out.insert(name_id(n));
        return;
    }
    if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef") {
        out.insert(n.string_field("name").value_or(""));
    } else if (k == "ExceptHandler") {
        if (std::optional<std::string> bound = n.string_field("name")) out.insert(*bound);
    } else if (k == "NamedExpr") {
        target_names(n.child("target"), out);
    }
    for (const auto& [field, value] : n.fields()) {
        if (value.is_node()) {
            stored_names_deep(value.as_node(), out);
        } else if (value.is_list()) {
            for (const AstValue& e : value.as_list()) {
                if (e.is_node()) stored_names_deep(e.as_node(), out);
            }
        }
    }
}

// Names read inside a nested scope's subtree that the nested scope doesn't bind itself -- captured from the
// enclosing function at the point the nested def/lambda is evaluated (by value, control-flow.md §2).
void free_loads(const AstNode& n, const std::set<std::string>& bound, std::set<std::string>& out) {
    const std::string& k = n.kind();
    if (k == "Name") {
        const AstNode* ctx = n.child("ctx");
        std::string id = name_id(n);
        if ((ctx == nullptr || ctx->kind() != "Store") && bound.count(id) == 0) out.insert(id);
        return;
    }
    if (k == "Lambda" || is_comprehension(k)) {
        std::set<std::string> inner = bound;
        if (k == "Lambda") {
            lambda_param_names(n.child("args"), inner);
        } else {
            for (const AstValue& g : n.list("generators")) {
                if (g.is_node()) target_names(g.as_node().child("target"), inner);
            }
        }
        for (const auto& [field, value] : n.fields()) {
            if (value.is_node()) {
                free_loads(value.as_node(), inner, out);
            } else if (value.is_list()) {
                for (const AstValue& e : value.as_list()) {
                    if (e.is_node()) free_loads(e.as_node(), inner, out);
                }
            }
        }
        return;
    }
    for (const auto& [field, value] : n.fields()) {
        if (value.is_node()) {
            free_loads(value.as_node(), bound, out);
        } else if (value.is_list()) {
            for (const AstValue& e : value.as_list()) {
                if (e.is_node()) free_loads(e.as_node(), bound, out);
            }
        }
    }
}

class Planner {
public:
    explicit Planner(const TypedNode& body) : body_(body) {}

    void run(LocalDeclPlan& plan) {
        index_typed(body_);
        collect_annotations(body_);
        for (const TypedNode& stmt : body_.children) collect_bindings(stmt);
        for (const std::string& n : bound_) {
            if (excluded_.count(n) == 0) tracked_.insert(n);
        }
        cur_ = new_node();
        walk_block(body_, BlockInfo{});
        solve();
        place(plan);
        for (const auto& [name, anns] : bare_annotations_) {
            if (tracked_.count(name) == 0) continue;
            for (const AstNode* a : anns) plan.subsumed_bare_annotations.insert(a);
        }
        for (const TypedNode* nested : nested_bodies_) plan_local_declarations(*nested, plan);
    }

private:
    struct Node {
        std::vector<size_t> succ;
        std::optional<size_t> event;
    };
    struct Loop {
        size_t header = 0;
        size_t exit = 0;
        size_t fin_depth = 0;  // fin_stack_ size when the loop was entered
    };
    // A `finally` a jump out of its protected region must run first; `resumes` are where it goes next.
    struct FinRec {
        size_t entry = 0;
        std::vector<size_t> resumes;
    };

    const TypedNode& body_;
    std::unordered_map<const AstNode*, const TypedNode*> typed_by_ast_;
    std::set<std::string> bound_;
    std::set<std::string> excluded_;
    std::set<std::string> tracked_;
    std::map<std::string, const TypedNode*> annotated_;  // name -> first AnnAssign statement annotating it
    std::map<std::string, std::vector<const AstNode*>> bare_annotations_;
    std::vector<const TypedNode*> nested_bodies_;

    std::vector<Node> nodes_;
    std::vector<Event> events_;
    size_t cur_ = 0;
    std::vector<Pos> chain_;
    std::vector<Loop> loops_;
    std::vector<FinRec*> fin_stack_;
    std::vector<std::vector<size_t>> exc_targets_;
    std::map<Pos, size_t> stmt_entry_;
    std::unordered_map<const TypedNode*, BlockInfo> blocks_;

    std::vector<Bitset> reach_in_;
    std::vector<Bitset> live_in_;
    std::vector<size_t> def_bit_;   // event -> def bit (Def/MayDef only)
    std::vector<size_t> read_bit_;  // event -> read bit (Read only)
    std::vector<size_t> def_events_;
    std::vector<size_t> read_events_;
    std::map<std::string, Bitset> defs_of_;
    std::map<std::string, Bitset> reads_of_;

    // ---- pre-pass ----------------------------------------------------------

    // Every TypedNode reachable from `n` without entering a nested def's body, keyed by its source AST node, so a
    // binding's static type can be read back off the AST site an event records.
    void index_typed(const TypedNode& n) {
        if (n.ast != nullptr) typed_by_ast_.emplace(n.ast, &n);
        if (n.kind == TypedNodeKind::FunctionDef && &n != &body_) return;
        for (const TypedNode& c : n.children) index_typed(c);
    }

    void collect_bindings(const TypedNode& stmt) {
        if (stmt.ast != nullptr) collect_stmt_bindings(*stmt.ast);
    }

    void collect_stmt_list(const std::vector<AstValue>& stmts) {
        for (const AstValue& s : stmts) {
            if (s.is_node()) collect_stmt_bindings(s.as_node());
        }
    }

    void collect_stmt_bindings(const AstNode& s) {
        const std::string& k = s.kind();
        if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef") {
            // An undecorated nested def binds its name to a std::function local like an assignment does (S6b's
            // emit_nested_functiondef); anything else is not a planned local.
            bool closure_local = k == "FunctionDef" && s.list("decorator_list").empty();
            (closure_local ? bound_ : excluded_).insert(s.string_field("name").value_or(""));
            for (const AstValue& d : s.list("decorator_list")) {
                if (d.is_node()) collect_expr_bindings(&d.as_node());
            }
            return;
        }
        if (k == "Global" || k == "Nonlocal") {
            for (const AstValue& n : s.list("names")) {
                if (n.is_string()) excluded_.insert(n.as_string());
            }
            return;
        }
        if (k == "Import" || k == "ImportFrom") {
            for (const AstValue& a : s.list("names")) {
                if (!a.is_node()) continue;
                const AstNode& alias = a.as_node();
                std::string bound = alias.string_field("asname").value_or(alias.string_field("name").value_or(""));
                excluded_.insert(bound.substr(0, bound.find('.')));
            }
            return;
        }
        if (k == "Assign") {
            for (const AstValue& t : s.list("targets")) {
                if (t.is_node()) target_names(&t.as_node(), bound_);
            }
        } else if (k == "AnnAssign" || k == "AugAssign") {
            const AstNode* t = s.child("target");
            if (k == "AugAssign" || s.child("value") != nullptr) target_names(t, bound_);
        } else if (k == "For" || k == "AsyncFor") {
            target_names(s.child("target"), bound_);
        } else if (k == "Try" || k == "TryStar") {
            for (const AstValue& h : s.list("handlers")) {
                if (!h.is_node()) continue;
                if (std::optional<std::string> n = h.as_node().string_field("name")) excluded_.insert(*n);
                collect_stmt_list(h.as_node().list("body"));
            }
        }
        for (const char* field : {"body", "orelse", "finalbody"}) collect_stmt_list(s.list(field));
        for (const auto& [field, value] : s.fields()) {
            if (field == "body" || field == "orelse" || field == "finalbody" || field == "handlers") continue;
            if (value.is_node()) {
                collect_expr_bindings(&value.as_node());
            } else if (value.is_list()) {
                for (const AstValue& e : value.as_list()) {
                    if (e.is_node()) collect_expr_bindings(&e.as_node());
                }
            }
        }
    }

    // A walrus binds in the enclosing function scope even from inside a comprehension (PEP 572); one inside a
    // lambda binds the lambda's own scope.
    void collect_expr_bindings(const AstNode* n) {
        if (n == nullptr || n->kind() == "Lambda") return;
        if (n->kind() == "NamedExpr") target_names(n->child("target"), bound_);
        for (const auto& [field, value] : n->fields()) {
            if (value.is_node()) {
                collect_expr_bindings(&value.as_node());
            } else if (value.is_list()) {
                for (const AstValue& e : value.as_list()) {
                    if (e.is_node()) collect_expr_bindings(&e.as_node());
                }
            }
        }
    }

    // ---- CFG construction ---------------------------------------------------

    size_t new_node() {
        size_t n = nodes_.size();
        nodes_.emplace_back();
        if (!exc_targets_.empty()) nodes_[n].succ = exc_targets_.back();
        return n;
    }
    void link(size_t from, size_t to) { nodes_[from].succ.push_back(to); }
    static constexpr size_t kFunctionExit = static_cast<size_t>(-1);
    // A return/break/continue: runs every pending `finally` above `depth` innermost-first, then reaches `target`.
    void jump(size_t target, size_t depth) {
        if (fin_stack_.size() <= depth) {
            if (target != kFunctionExit) link(cur_, target);
            return;
        }
        link(cur_, fin_stack_.back()->entry);
        for (size_t i = fin_stack_.size() - 1; i > depth; --i) {
            fin_stack_[i]->resumes.push_back(fin_stack_[i - 1]->entry);
        }
        if (target != kFunctionExit) fin_stack_[depth]->resumes.push_back(target);
    }
    size_t step() {
        size_t n = new_node();
        link(cur_, n);
        cur_ = n;
        return n;
    }

    void add_event(EventKind kind, DefForm form, const std::string& name, const AstNode* site) {
        size_t n = step();
        nodes_[n].event = events_.size();
        events_.push_back(Event{kind, form, name, site, chain_, n});
    }

    bool tracked(const std::string& name) const { return tracked_.count(name) != 0; }

    void walk_block(const TypedNode& block, BlockInfo info) {
        blocks_[&block] = info;
        for (size_t i = 0; i < block.children.size(); ++i) {
            Pos pos{&block, static_cast<long>(i)};
            chain_.push_back(pos);
            stmt_entry_[pos] = step();
            walk_stmt(block.children[i], pos);
            chain_.pop_back();
        }
    }

    void walk_nested_block(const TypedNode& block, Pos owner, bool is_loop_body) {
        step();
        walk_block(block, BlockInfo{owner.block, owner.index, is_loop_body});
    }

    void walk_stmt(const TypedNode& s, Pos pos) {
        const AstNode* a = s.ast;
        switch (s.kind) {
            case TypedNodeKind::If: {
                if (a != nullptr) expr(a->child("test"), false, nullptr);
                size_t test_end = cur_;
                std::vector<size_t> ends;
                if (s.children.size() > 1) walk_nested_block(s.children[1], pos, false);
                ends.push_back(cur_);
                cur_ = test_end;
                if (s.children.size() > 2) walk_nested_block(s.children[2], pos, false);
                ends.push_back(cur_);
                cur_ = new_node();
                for (size_t e : ends) link(e, cur_);
                return;
            }
            case TypedNodeKind::While: {
                size_t header = step();
                if (a != nullptr) expr(a->child("test"), false, nullptr);
                size_t test_end = cur_;
                size_t exit = new_node();
                loops_.push_back(Loop{header, exit, fin_stack_.size()});
                if (s.children.size() > 1) walk_nested_block(s.children[1], pos, true);
                link(cur_, header);
                loops_.pop_back();
                cur_ = test_end;
                if (s.children.size() > 2) walk_nested_block(s.children[2], pos, false);
                link(cur_, exit);
                cur_ = exit;
                return;
            }
            case TypedNodeKind::For:
                walk_for(s, pos);
                return;
            case TypedNodeKind::Try:
                walk_try(s, pos);
                return;
            case TypedNodeKind::FunctionDef: {
                if (a != nullptr) {
                    nested_scope_reads(*a);
                    std::string name = a->string_field("name").value_or("");
                    if (tracked(name)) add_event(EventKind::Def, DefForm::Statement, name, a);
                }
                if (!s.children.empty()) nested_bodies_.push_back(&s.children[0]);
                return;
            }
            case TypedNodeKind::Return:
                if (a != nullptr) expr(a->child("value"), false, nullptr);
                jump(kFunctionExit, 0);
                cur_ = new_node();
                return;
            case TypedNodeKind::Raise:
                if (a != nullptr) {
                    expr(a->child("exc"), false, nullptr);
                    expr(a->child("cause"), false, nullptr);
                }
                cur_ = new_node();
                return;
            case TypedNodeKind::Break:
                if (!loops_.empty()) jump(loops_.back().exit, loops_.back().fin_depth);
                cur_ = new_node();
                return;
            case TypedNodeKind::Continue:
                if (!loops_.empty()) jump(loops_.back().header, loops_.back().fin_depth);
                cur_ = new_node();
                return;
            default:
                if (a != nullptr) simple_stmt(*a);
                return;
        }
    }

    void walk_for(const TypedNode& s, Pos pos) {
        const AstNode* a = s.ast;
        if (a != nullptr) expr(a->child("iter"), false, nullptr);
        size_t header = step();
        size_t exit = new_node();
        if (s.children.size() > 2) {
            const TypedNode& body = s.children[2];
            cur_ = header;
            Pos target_pos{&body, -1};
            chain_.push_back(target_pos);
            stmt_entry_[target_pos] = step();
            if (a != nullptr) target(a->child("target"), DefForm::LoopTarget);
            chain_.pop_back();
            loops_.push_back(Loop{header, exit, fin_stack_.size()});
            walk_block(body, BlockInfo{pos.block, pos.index, true});
            link(cur_, header);
            loops_.pop_back();
        }
        cur_ = header;
        if (s.children.size() > 3) walk_nested_block(s.children[3], pos, false);
        link(cur_, exit);
        cur_ = exit;
    }

    void walk_try(const TypedNode& s, Pos pos) {
        const AstNode* a = s.ast;
        if (a == nullptr || s.children.empty()) return;
        size_t n_handlers = a->list("handlers").size();
        bool has_else = !a->list("orelse").empty();
        bool has_finally = !a->list("finalbody").empty();
        std::vector<size_t> outer = exc_targets_.empty() ? std::vector<size_t>{} : exc_targets_.back();
        std::vector<size_t> handler_entries;
        for (size_t h = 0; h < n_handlers; ++h) handler_entries.push_back(new_node());
        std::optional<size_t> finally_entry;
        if (has_finally) finally_entry = new_node();
        // Past the try body, an exception reaches only `finally`/the enclosing handlers -- not this try's own.
        std::vector<size_t> after_body = outer;
        if (finally_entry.has_value()) after_body.push_back(*finally_entry);
        std::vector<size_t> in_body = after_body;
        in_body.insert(in_body.end(), handler_entries.begin(), handler_entries.end());

        FinRec fin;
        if (finally_entry.has_value()) {
            fin.entry = *finally_entry;
            fin_stack_.push_back(&fin);
        }
        std::vector<size_t> ends;
        size_t idx = 0;
        exc_targets_.push_back(in_body);
        walk_nested_block(s.children[idx++], pos, false);
        exc_targets_.pop_back();
        exc_targets_.push_back(after_body);
        size_t else_idx = 1 + n_handlers;
        if (has_else && else_idx < s.children.size()) walk_nested_block(s.children[else_idx], pos, false);
        ends.push_back(cur_);
        for (size_t h = 0; h < n_handlers && idx < s.children.size(); ++h, ++idx) {
            cur_ = handler_entries[h];
            walk_nested_block(s.children[idx], pos, false);
            ends.push_back(cur_);
        }
        exc_targets_.pop_back();
        if (finally_entry.has_value()) fin_stack_.pop_back();
        size_t join = new_node();
        for (size_t e : ends) link(e, join);
        cur_ = join;
        size_t finally_idx = else_idx + (has_else ? 1 : 0);
        if (finally_entry.has_value() && finally_idx < s.children.size()) {
            link(join, *finally_entry);
            cur_ = *finally_entry;
            walk_nested_block(s.children[finally_idx], pos, false);
            for (size_t t : outer) link(cur_, t);
            for (size_t t : fin.resumes) link(cur_, t);
        }
    }

    // A nested def/lambda: its decorators and defaults evaluate here, and every enclosing-scope local its body
    // reads is captured (by value) at this point.
    void nested_scope_reads(const AstNode& def) {
        for (const AstValue& d : def.list("decorator_list")) {
            if (d.is_node()) expr(&d.as_node(), false, nullptr);
        }
        const AstNode* args = def.child("args");
        if (args != nullptr) {
            for (const char* field : {"defaults", "kw_defaults"}) {
                for (const AstValue& d : args->list(field)) {
                    if (d.is_node()) expr(&d.as_node(), false, nullptr);
                }
            }
        }
        std::set<std::string> bound;
        lambda_param_names(args, bound);
        const std::string& k = def.kind();
        std::set<std::string> loads;
        if (k == "Lambda") {
            if (const AstNode* b = def.child("body")) free_loads(*b, bound, loads);
        } else {
            for (const AstValue& st : def.list("body")) {
                if (st.is_node()) stored_names_deep(st.as_node(), bound);
            }
            for (const AstValue& st : def.list("body")) {
                if (st.is_node()) free_loads(st.as_node(), bound, loads);
            }
        }
        for (const std::string& n : loads) {
            if (tracked(n)) add_event(EventKind::Read, DefForm::Expression, n, nullptr);
        }
    }

    void simple_stmt(const AstNode& s) {
        const std::string& k = s.kind();
        if (k == "Assign") {
            expr(s.child("value"), false, nullptr);
            for (const AstValue& t : s.list("targets")) {
                if (t.is_node()) target(&t.as_node(), DefForm::Statement);
            }
        } else if (k == "AnnAssign") {
            if (s.child("value") == nullptr) return;
            expr(s.child("value"), false, nullptr);
            target(s.child("target"), DefForm::Statement);
        } else if (k == "AugAssign") {
            const AstNode* t = s.child("target");
            if (t != nullptr && t->kind() == "Name" && tracked(name_id(*t))) {
                add_event(EventKind::Read, DefForm::Expression, name_id(*t), t);
                expr(s.child("value"), false, nullptr);
                add_event(EventKind::Def, DefForm::Expression, name_id(*t), t);
                return;
            }
            target(t, DefForm::Expression);
            expr(s.child("value"), false, nullptr);
        } else if (k == "Assert") {
            expr(s.child("test"), false, nullptr);
            expr(s.child("msg"), true, nullptr);
        } else if (k == "Delete") {
            for (const AstValue& t : s.list("targets")) {
                if (!t.is_node()) continue;
                const AstNode& tn = t.as_node();
                if (tn.kind() == "Name") {
                    if (tracked(name_id(tn))) add_event(EventKind::Kill, DefForm::Expression, name_id(tn), &tn);
                } else {
                    expr(&tn, false, nullptr);
                }
            }
        } else if (k == "Expr" || k == "Return") {
            expr(s.child("value"), false, nullptr);
        }
    }

    // An assignment target: Names bind; an attribute/subscript target only reads its base/index.
    void target(const AstNode* t, DefForm form) {
        if (t == nullptr) return;
        const std::string& k = t->kind();
        if (k == "Name") {
            if (tracked(name_id(*t))) add_event(EventKind::Def, form, name_id(*t), t);
        } else if (k == "Tuple" || k == "List") {
            for (const AstValue& e : t->list("elts")) {
                if (e.is_node()) target(&e.as_node(), form);
            }
        } else if (k == "Starred") {
            target(t->child("value"), form);
        } else if (k == "Attribute") {
            expr(t->child("value"), false, nullptr);
        } else if (k == "Subscript") {
            expr(t->child("value"), false, nullptr);
            expr(t->child("slice"), false, nullptr);
        }
    }

    // Walks an expression in evaluation order. `conditional`: this subexpression may not run (a short-circuited
    // operand, a ternary arm, a comprehension body), so a walrus inside it may bind without killing the old value.
    // `shadow`: comprehension-local names hiding the enclosing function's locals of the same spelling.
    void expr(const AstNode* n, bool conditional, const std::set<std::string>* shadow) {
        if (n == nullptr) return;
        const std::string& k = n->kind();
        if (k == "Name") {
            std::string id = name_id(*n);
            if (tracked(id) && (shadow == nullptr || shadow->count(id) == 0)) {
                add_event(EventKind::Read, DefForm::Expression, id, n);
            }
            return;
        }
        if (k == "NamedExpr") {
            expr(n->child("value"), conditional, shadow);
            const AstNode* t = n->child("target");
            if (t != nullptr && tracked(name_id(*t))) {
                add_event(conditional ? EventKind::MayDef : EventKind::Def, DefForm::Expression, name_id(*t), n);
            }
            return;
        }
        if (k == "BoolOp") {
            bool first = true;
            for (const AstValue& v : n->list("values")) {
                if (v.is_node()) expr(&v.as_node(), conditional || !first, shadow);
                first = false;
            }
            return;
        }
        if (k == "IfExp") {
            expr(n->child("test"), conditional, shadow);
            expr(n->child("body"), true, shadow);
            expr(n->child("orelse"), true, shadow);
            return;
        }
        if (is_comprehension(k)) {
            std::set<std::string> inner = shadow != nullptr ? *shadow : std::set<std::string>{};
            const std::vector<AstValue>& gens = n->list("generators");
            for (size_t g = 0; g < gens.size(); ++g) {
                if (!gens[g].is_node()) continue;
                const AstNode& gen = gens[g].as_node();
                expr(gen.child("iter"), g == 0 ? conditional : true, g == 0 ? shadow : &inner);
                target_names(gen.child("target"), inner);
                for (const AstValue& cond : gen.list("ifs")) {
                    if (cond.is_node()) expr(&cond.as_node(), true, &inner);
                }
            }
            for (const char* field : {"elt", "key", "value"}) expr(n->child(field), true, &inner);
            return;
        }
        if (k == "Lambda") {
            nested_scope_reads(*n);
            return;
        }
        for (const auto& [field, value] : n->fields()) {
            if (value.is_node()) {
                expr(&value.as_node(), conditional, shadow);
            } else if (value.is_list()) {
                for (const AstValue& e : value.as_list()) {
                    if (e.is_node()) expr(&e.as_node(), conditional, shadow);
                }
            }
        }
    }

    // ---- dataflow -------------------------------------------------------------

    void solve() {
        def_bit_.assign(events_.size(), 0);
        read_bit_.assign(events_.size(), 0);
        for (size_t e = 0; e < events_.size(); ++e) {
            if (events_[e].kind == EventKind::Def || events_[e].kind == EventKind::MayDef) {
                def_bit_[e] = def_events_.size();
                def_events_.push_back(e);
            } else if (events_[e].kind == EventKind::Read) {
                read_bit_[e] = read_events_.size();
                read_events_.push_back(e);
            }
        }
        for (const std::string& n : tracked_) {
            defs_of_.emplace(n, Bitset(def_events_.size()));
            reads_of_.emplace(n, Bitset(read_events_.size()));
        }
        for (size_t d = 0; d < def_events_.size(); ++d) defs_of_.at(events_[def_events_[d]].name).set(d);
        for (size_t r = 0; r < read_events_.size(); ++r) reads_of_.at(events_[read_events_[r]].name).set(r);

        std::vector<std::vector<size_t>> preds(nodes_.size());
        for (size_t n = 0; n < nodes_.size(); ++n) {
            for (size_t s : nodes_[n].succ) preds[s].push_back(n);
        }

        // Reaching definitions (forward).
        reach_in_.assign(nodes_.size(), Bitset(def_events_.size()));
        std::vector<Bitset> reach_out(nodes_.size(), Bitset(def_events_.size()));
        for (bool changed = true; changed;) {
            changed = false;
            for (size_t n = 0; n < nodes_.size(); ++n) {
                Bitset in(def_events_.size());
                for (size_t p : preds[n]) in.merge(reach_out[p]);
                Bitset out = in;
                if (nodes_[n].event.has_value()) {
                    const Event& e = events_[*nodes_[n].event];
                    if (e.kind == EventKind::Def || e.kind == EventKind::Kill) out.subtract(defs_of_.at(e.name));
                    if (e.kind == EventKind::Def || e.kind == EventKind::MayDef) out.set(def_bit_[*nodes_[n].event]);
                }
                reach_in_[n] = std::move(in);
                if (out != reach_out[n]) {
                    reach_out[n] = std::move(out);
                    changed = true;
                }
            }
        }

        // Upward-exposed reads (backward liveness, per read).
        live_in_.assign(nodes_.size(), Bitset(read_events_.size()));
        for (bool changed = true; changed;) {
            changed = false;
            for (size_t i = nodes_.size(); i-- > 0;) {
                Bitset live(read_events_.size());
                for (size_t s : nodes_[i].succ) live.merge(live_in_[s]);
                if (nodes_[i].event.has_value()) {
                    const Event& e = events_[*nodes_[i].event];
                    if (e.kind == EventKind::Def || e.kind == EventKind::Kill) live.subtract(reads_of_.at(e.name));
                    if (e.kind == EventKind::Read) live.set(read_bit_[*nodes_[i].event]);
                }
                if (live != live_in_[i]) {
                    live_in_[i] = std::move(live);
                    changed = true;
                }
            }
        }
    }

    // ---- placement ------------------------------------------------------------

    size_t find(std::vector<size_t>& parent, size_t x) {
        while (parent[x] != x) {
            parent[x] = parent[parent[x]];
            x = parent[x];
        }
        return x;
    }

    bool live_at(const Bitset& web_reads, Pos pos) const {
        auto it = stmt_entry_.find(pos);
        return it != stmt_entry_.end() && live_in_[it->second].intersects(web_reads);
    }

    // The statement position of the innermost loop whose body (transitively) contains `block`, if any.
    std::optional<Pos> enclosing_loop(const TypedNode* block) const {
        for (const TypedNode* b = block; b != nullptr;) {
            auto it = blocks_.find(b);
            if (it == blocks_.end()) return std::nullopt;
            if (it->second.is_loop_body) return Pos{it->second.parent, it->second.parent_index};
            b = it->second.parent;
        }
        return std::nullopt;
    }

    std::optional<ResolvedType> binding_type(const std::string& name, const std::vector<size_t>& web) const {
        auto typed_at = [&](const Event& e) -> std::optional<ResolvedType> {
            if (e.site == nullptr) return std::nullopt;
            auto it = typed_by_ast_.find(e.site);
            if (it == typed_by_ast_.end()) return std::nullopt;
            return it->second->type;
        };
        for (size_t e : web) {
            if (events_[e].kind == EventKind::Read || events_[e].kind == EventKind::Kill) continue;
            if (std::optional<ResolvedType> t = typed_at(events_[e])) return t;
        }
        for (const Event& e : events_) {
            if (e.name != name || e.kind == EventKind::Kill) continue;
            if (std::optional<ResolvedType> t = typed_at(e)) return t;
        }
        return std::nullopt;
    }

    void place(LocalDeclPlan& plan) {
        std::vector<size_t> parent(events_.size());
        for (size_t e = 0; e < events_.size(); ++e) parent[e] = e;
        for (size_t r : read_events_) {
            const Event& read = events_[r];
            Bitset reaching = reach_in_[read.node];
            reaching.for_each([&](size_t d) {
                size_t def = def_events_[d];
                if (events_[def].name == read.name) parent[find(parent, def)] = find(parent, r);
            });
        }
        std::map<size_t, std::vector<size_t>> webs;
        for (size_t e = 0; e < events_.size(); ++e) {
            if (events_[e].kind != EventKind::Kill) webs[find(parent, e)].push_back(e);
        }
        for (const auto& [root, web] : webs) place_web(web, plan);
    }

    void place_web(const std::vector<size_t>& web, LocalDeclPlan& plan) {
        bool has_def = false;
        Bitset web_reads(read_events_.size());
        for (size_t e : web) {
            if (events_[e].kind == EventKind::Read) web_reads.set(read_bit_[e]);
            if (events_[e].kind == EventKind::Def || events_[e].kind == EventKind::MayDef) has_def = true;
        }
        if (!has_def) return;
        const std::string& name = events_[web.front()].name;

        // The innermost block enclosing every event, and the first statement of it any event sits in.
        size_t depth = events_[web.front()].chain.size();
        for (size_t e : web) {
            const std::vector<Pos>& c = events_[e].chain;
            const std::vector<Pos>& f = events_[web.front()].chain;
            size_t common = 0;
            while (common < depth && common < c.size() && c[common].block == f[common].block) ++common;
            depth = common;
        }
        if (depth == 0) return;
        const TypedNode* block = events_[web.front()].chain[depth - 1].block;
        long first_index = events_[web.front()].chain[depth - 1].index;
        for (size_t e : web) first_index = std::min(first_index, events_[e].chain[depth - 1].index);
        const Event* first = nullptr;
        for (size_t e : web) {
            if (events_[e].chain[depth - 1].index == first_index) {
                first = &events_[e];
                break;
            }
        }

        // S6b's own declaration at the first binding is already right when that binding sits directly in `block`
        // and no earlier value of the local is still live there (a loop-carried value would be reset each pass). A
        // loop target the function declares with a bare `x: T` keeps that declared type instead of the element's.
        bool bare_annotated = bare_annotations_.count(name) != 0;
        bool declares_itself =
            (first->kind == EventKind::Def && first->form == DefForm::Statement && first->chain.size() == depth) ||
            (first->kind == EventKind::Def && first->form == DefForm::LoopTarget && first_index == -1 &&
             !bare_annotated);
        Pos pos{block, first_index};
        if (declares_itself && !live_at(web_reads, pos)) return;

        if (pos.index == -1) {
            auto it = blocks_.find(block);
            if (it == blocks_.end()) return;
            pos = Pos{it->second.parent, it->second.parent_index};
        }
        while (live_at(web_reads, pos)) {
            std::optional<Pos> loop = enclosing_loop(pos.block);
            if (!loop.has_value()) break;
            pos = *loop;
        }

        std::vector<PlannedLocalDecl>& at = plan.before_stmt[pos.block][static_cast<size_t>(pos.index)];
        for (const PlannedLocalDecl& d : at) {
            if (d.name == name) return;
        }
        PlannedLocalDecl decl;
        decl.name = name;
        auto ann = annotated_.find(name);
        if (ann != annotated_.end()) {
            decl.annotation = ann->second->ast != nullptr ? ann->second->ast->child("annotation") : nullptr;
            // A bare `Final` names no type of its own; the checker's inferred one is the target's.
            if (natpy::frontend::final_annotation_kind(decl.annotation) == natpy::frontend::FinalAnnotation::Bare) {
                decl.annotation = nullptr;
            }
            if (!ann->second->children.empty()) decl.type = ann->second->children[0].type;
        }
        if (!decl.type.has_value()) decl.type = binding_type(name, web);
        at.push_back(std::move(decl));
    }

    // Records every `name: T` AnnAssign (with or without a value) directly in this function's own statements.
    void collect_annotations(const TypedNode& n) {
        if (n.kind == TypedNodeKind::FunctionDef && &n != &body_) return;
        if (n.kind == TypedNodeKind::AnnAssign && n.ast != nullptr) {
            const AstNode* t = n.ast->child("target");
            if (t != nullptr && t->kind() == "Name") {
                std::string id = name_id(*t);
                annotated_.emplace(id, &n);
                if (n.ast->child("value") == nullptr) bare_annotations_[id].push_back(n.ast);
            }
        }
        for (const TypedNode& c : n.children) collect_annotations(c);
    }
};

}  // namespace

void plan_local_declarations(const TypedNode& body, LocalDeclPlan& plan) {
    if (!plan.planned_bodies.insert(&body).second) return;
    Planner planner(body);
    planner.run(plan);
}

}  // namespace natpy::codegen
