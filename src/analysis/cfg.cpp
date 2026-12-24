#include "cfg.h"

#include <cctype>
#include <algorithm>
#include <cstdint>
#include <functional>
#include <optional>
#include <sstream>
#include <set>
#include <string>
#include <unordered_set>
#include <vector>

#include "../frontend/ast.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"
#include "../sema/types.h"
#include "liveness.h"

namespace natpy::analysis {

namespace {

using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::ir::TypedFunctionBody;
using natpy::ir::TypedNode;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedType;
using natpy::sema::TypeCategory;

constexpr uint32_t kNoBlock = UINT32_MAX;

std::optional<std::string> name_id(const AstNode& n) {
    if (n.kind() != "Name") {
        return std::nullopt;
    }
    return n.string_field("id");
}

// A reference-typed value is a non-`Value` category type that is neither a
// bare type parameter nor a native C++ type -- exactly what codegen renders
// as Ref<T>/NullableRef<T>.
bool is_ref_type(const ResolvedType& t) {
    if (t.is_type_param || t.is_native_cpp || t.is_none_marker || t.is_generator) {
        return false;
    }
    return t.category == TypeCategory::Reference || t.category == TypeCategory::Interface;
}

// A node kind whose evaluation can raise (conservative -- see
// refcount-elision.md). Over-inclusion only costs missed optimizations.
bool kind_may_throw(const std::string& k) {
    return k == "Call" || k == "Subscript" || k == "Attribute" || k == "BinOp" || k == "Compare" ||
           k == "Await" || k == "ListComp" || k == "SetComp" || k == "DictComp" || k == "GeneratorExp" ||
           k == "FormattedValue" || k == "JoinedStr" || k == "Yield" || k == "YieldFrom";
}

// Does this subtree open its own scope we must not descend into for the
// enclosing function's control flow (a nested def / lambda body)? Their
// captures matter to escape analysis, handled separately.
bool opens_nested_scope(const std::string& k) {
    return k == "Lambda" || k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef";
}

bool is_closure_literal_kind(const std::string& k) {
    return k == "Lambda" || k == "FunctionDef" || k == "AsyncFunctionDef";
}

// `len(x)`, unshadowed and with exactly one positional argument: codegen
// lowers it to `x->len()` (emit_source.cpp's kBuiltinClassRawLenNames path),
// so its argument sits in a deref-only position.
bool is_deref_only_builtin_call(const AstNode* func, const AstNode* call) {
    if (func == nullptr || call == nullptr || func->kind() != "Name") {
        return false;
    }
    if (func->string_field("id").value_or("") != "len") {
        return false;
    }
    return call->list("args").size() == 1 && call->list("keywords").empty();
}

// The builtins that call their `key=` argument before they return and never retain it. `map` and `filter` are
// not among them: they are lazy, and the iterator they return keeps the callable.
bool takes_synchronous_key(const std::string& builtin) {
    return builtin == "sorted" || builtin == "min" || builtin == "max";
}

// Decides, structurally, which nested Lambda/FunctionDef literals in a
// function body do NOT outlive the frame (refcount-elision.md "Escape
// helper"). Captures by value (control-flow.md §2), so the only question is
// the closure value's own lifetime: it stays inside the frame when it is
// (1) immediately invoked, (2) bound to a local that is only ever called, or
// (3) the `key=` argument of `sorted`/`min`/`max` or of `list.sort`. Everything
// else -- returned, stored, passed as any other call argument, captured by
// another closure -- is assumed to outlive the frame.
class ClosureEscapeScan {
public:
    ClosureEscapeScan(const ResolvedFunction* rf, const std::string& receiver) {
        if (!receiver.empty()) {
            unsafe_.insert(receiver);
        }
        if (rf != nullptr) {
            for (const auto& p : rf->params) {
                unsafe_.insert(p.name);
            }
        }
    }

    std::unordered_set<const AstNode*> run(const std::vector<natpy::ir::TypedNode>& stmts) {
        for (const natpy::ir::TypedNode& s : stmts) {
            collect_key_calls(s);
            if (s.ast != nullptr) {
                collect(*s.ast);
            }
        }
        for (const natpy::ir::TypedNode& s : stmts) {
            if (s.ast != nullptr) {
                uses(*s.ast, 0, false);
            }
        }
        for (const natpy::ir::TypedNode& s : stmts) {
            if (s.ast != nullptr) {
                classify(*s.ast, 0);
            }
        }
        return std::move(non_escaping_);
    }

    // After run(): non_escaping_ plus the closures and bound methods inside a nested closure that die within that
    // closure's own call, and so within the frame `self` belongs to.
    std::unordered_set<const AstNode*> take_within_frame() { return std::move(within_frame_); }

private:
    std::unordered_map<std::string, std::vector<const AstNode*>> bound_;  // name -> closure literals
    std::unordered_set<std::string> unsafe_;    // name also holds a non-closure / is another target
    std::unordered_set<std::string> escaping_;  // name has a load use that is not a Call callee
    std::unordered_set<const AstNode*> non_escaping_;
    std::unordered_set<const AstNode*> within_frame_;
    // The calls that use their `key=` argument synchronously: one of the builtins, its name not rebound
    // (TypedAnnotations::callee_name_rebound), or `.sort` of a `list`. A user function or method of either name
    // may keep the closure it is handed.
    std::unordered_set<const AstNode*> key_calls_;

    void collect_key_calls(const natpy::ir::TypedNode& n) {
        const AstNode* f = n.ast != nullptr && n.ast->kind() == "Call" ? n.ast->child("func") : nullptr;
        if (f != nullptr && f->kind() == "Name") {
            if (!n.annotations.callee_name_rebound && takes_synchronous_key(f->string_field("id").value_or(""))) {
                key_calls_.insert(n.ast);
            }
        } else if (f != nullptr && f->kind() == "Attribute" && f->string_field("attr").value_or("") == "sort" &&
                   !n.children.empty() && n.children[0].ast == f->child("value") && n.children[0].type.has_value()) {
            const natpy::sema::TypeId& recv = n.children[0].type->id;
            if (recv.name == "list" && (recv.module.empty() || recv.module == "builtins")) key_calls_.insert(n.ast);
        }
        for (const natpy::ir::TypedNode& c : n.children) collect_key_calls(c);
    }

    static const AstNode* lambda_value(const AstNode& n) {
        const AstNode* v = n.child("value");
        return v != nullptr && v->kind() == "Lambda" ? v : nullptr;
    }
    static std::string sole_name_target(const AstNode& assign) {
        const std::vector<AstValue>& tg = assign.list("targets");
        if (tg.size() == 1 && tg[0].is_node() && tg[0].as_node().kind() == "Name") {
            return tg[0].as_node().string_field("id").value_or("");
        }
        return "";
    }
    void mark_unsafe(const AstNode& target) {
        if (target.kind() == "Name") {
            if (std::optional<std::string> id = target.string_field("id")) {
                unsafe_.insert(*id);
            }
            return;
        }
        for (const auto& [f, v] : target.fields()) {
            (void)f;
            mark_unsafe_value(v);
        }
    }
    void mark_unsafe_value(const AstValue& v) {
        if (v.is_node()) {
            mark_unsafe(v.as_node());
        } else if (v.is_list()) {
            for (const AstValue& e : v.as_list()) {
                mark_unsafe_value(e);
            }
        }
    }
    bool call_only(const std::string& name) const {
        return bound_.count(name) != 0 && unsafe_.count(name) == 0 && escaping_.count(name) == 0;
    }

    // Pass 1: closure bindings, and every name that can also hold a
    // non-closure (never a "call-only local closure").
    void collect(const AstNode& n) {
        const std::string& k = n.kind();
        if (k == "Lambda" || k == "ClassDef") {
            return;  // a nested scope -- its inner bindings are not ours
        }
        if (k == "FunctionDef" || k == "AsyncFunctionDef") {
            if (std::optional<std::string> nm = n.string_field("name"); nm && !nm->empty()) {
                bound_[*nm].push_back(&n);
            }
            return;
        }
        if (k == "Assign") {
            const std::string tgt = sole_name_target(n);
            if (!tgt.empty() && lambda_value(n) != nullptr) {
                bound_[tgt].push_back(lambda_value(n));
            } else {
                for (const AstValue& tv : n.list("targets")) {
                    if (tv.is_node()) {
                        mark_unsafe(tv.as_node());
                    }
                }
            }
        } else if (k == "AnnAssign") {
            const AstNode* t = n.child("target");
            if (t != nullptr && t->kind() == "Name") {
                const std::string id = t->string_field("id").value_or("");
                if (lambda_value(n) != nullptr) {
                    bound_[id].push_back(lambda_value(n));
                } else if (n.child("value") != nullptr) {
                    unsafe_.insert(id);
                }
            } else if (t != nullptr) {
                mark_unsafe(*t);
            }
        } else if (k == "AugAssign" || k == "NamedExpr") {
            if (const AstNode* t = n.child("target")) {
                mark_unsafe(*t);
            }
        } else if (k == "For" || k == "AsyncFor") {
            if (const AstNode* t = n.child("target")) {
                mark_unsafe(*t);
            }
        } else if (k == "With" || k == "AsyncWith") {
            for (const AstValue& iv : n.list("items")) {
                if (iv.is_node()) {
                    if (const AstNode* ov = iv.as_node().child("optional_vars")) {
                        mark_unsafe(*ov);
                    }
                }
            }
        } else if (k == "Global" || k == "Nonlocal") {
            for (const AstValue& nv : n.list("names")) {
                if (nv.is_string()) {
                    unsafe_.insert(nv.as_string());
                }
            }
        } else if (k == "Delete") {
            for (const AstValue& tv : n.list("targets")) {
                if (tv.is_node()) {
                    mark_unsafe(tv.as_node());
                }
            }
        } else if (k == "ExceptHandler") {
            if (std::optional<std::string> nm = n.string_field("name"); nm && !nm->empty()) {
                unsafe_.insert(*nm);
            }
        }
        for (const auto& [f, v] : n.fields()) {
            (void)f;
            collect_value(v);
        }
    }
    void collect_value(const AstValue& v) {
        if (v.is_node()) {
            collect(v.as_node());
        } else if (v.is_list()) {
            for (const AstValue& e : v.as_list()) {
                collect_value(e);
            }
        }
    }

    // Pass 2: a load of a closure-bound name that is not the callee of a
    // Call at frame depth means the closure value leaks (returned, passed,
    // stored, or captured by another closure).
    void uses(const AstNode& n, int depth, bool callee_pos) {
        const std::string& k = n.kind();
        if (k == "Name") {
            if (std::optional<std::string> id = n.string_field("id"); id && bound_.count(*id) != 0) {
                if (depth != 0 || !callee_pos) {
                    escaping_.insert(*id);
                }
            }
            return;
        }
        if (k == "Call") {
            if (const AstNode* f = n.child("func")) {
                uses(*f, depth, true);
            }
            for (const AstValue& av : n.list("args")) {
                if (av.is_node()) {
                    uses(av.as_node(), depth, false);
                }
            }
            for (const AstValue& kv : n.list("keywords")) {
                if (kv.is_node()) {
                    if (const AstNode* v = kv.as_node().child("value")) {
                        uses(*v, depth, false);
                    }
                }
            }
            return;
        }
        if (k == "Lambda") {
            if (const AstNode* b = n.child("body")) {
                uses(*b, depth + 1, false);
            }
            if (const AstNode* a = n.child("args")) {
                uses(*a, depth, false);  // default values evaluate in this scope
            }
            return;
        }
        if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef") {
            for (const AstValue& sv : n.list("body")) {
                if (sv.is_node()) {
                    uses(sv.as_node(), depth + 1, false);
                }
            }
            if (const AstNode* a = n.child("args")) {
                uses(*a, depth, false);
            }
            for (const char* fld : {"decorator_list", "bases", "keywords"}) {
                for (const AstValue& dv : n.list(fld)) {
                    if (dv.is_node()) {
                        uses(dv.as_node(), depth, false);
                    }
                }
            }
            return;
        }
        if (k == "Assign" || k == "AnnAssign" || k == "AugAssign") {
            if (const AstNode* v = n.child("value")) {
                uses(*v, depth, false);
            }
            return;
        }
        if (k == "For" || k == "AsyncFor") {
            if (const AstNode* it = n.child("iter")) {
                uses(*it, depth, false);
            }
            for (const char* fld : {"body", "orelse"}) {
                for (const AstValue& sv : n.list(fld)) {
                    if (sv.is_node()) {
                        uses(sv.as_node(), depth, false);
                    }
                }
            }
            return;
        }
        for (const auto& [f, v] : n.fields()) {
            (void)f;
            uses_value(v, depth);
        }
    }
    void uses_value(const AstValue& v, int depth) {
        if (v.is_node()) {
            uses(v.as_node(), depth, false);
        } else if (v.is_list()) {
            for (const AstValue& e : v.as_list()) {
                uses_value(e, depth);
            }
        }
    }

    // Pass 3: record the closure literals that do NOT outlive the frame.
    void classify(const AstNode& n, int depth) {
        const std::string& k = n.kind();
        auto found = [&](const AstNode* closure) {
            within_frame_.insert(closure);
            if (depth == 0) non_escaping_.insert(closure);
        };
        if (k == "Call") {
            const AstNode* f = n.child("func");
            if (f != nullptr && f->kind() == "Lambda") {
                found(f);  // (1) immediately invoked
            }
            if (key_calls_.count(&n) != 0) {  // (3) a synchronous `key=`
                for (const AstValue& kv : n.list("keywords")) {
                    if (!kv.is_node() || kv.as_node().string_field("arg").value_or("") != "key") continue;
                    const AstNode* v = kv.as_node().child("value");
                    if (v != nullptr && v->kind() == "Lambda") found(v);
                    if (v != nullptr && v->kind() == "Attribute") within_frame_.insert(v);  // a bound method
                }
            }
        }
        if (depth == 0) {
            if ((k == "Assign" || k == "AnnAssign") && lambda_value(n) != nullptr) {
                std::string id;
                if (k == "Assign") {
                    id = sole_name_target(n);
                } else if (const AstNode* t = n.child("target"); t != nullptr && t->kind() == "Name") {
                    id = t->string_field("id").value_or("");
                }
                if (!id.empty() && call_only(id)) {
                    found(lambda_value(n));  // (2) bound to a call-only local
                }
            } else if (k == "FunctionDef" || k == "AsyncFunctionDef") {
                if (std::optional<std::string> nm = n.string_field("name");
                    nm && !nm->empty() && call_only(*nm) && n.list("decorator_list").empty()) {
                    found(&n);  // (2) bound to a call-only local
                }
            }
        }
        const int d = (is_closure_literal_kind(k) || k == "ClassDef") ? depth + 1 : depth;
        for (const auto& [f, v] : n.fields()) {
            (void)f;
            classify_value(v, d);
        }
    }
    void classify_value(const AstValue& v, int depth) {
        if (v.is_node()) {
            classify(v.as_node(), depth);
        } else if (v.is_list()) {
            for (const AstValue& e : v.as_list()) {
                classify_value(e, depth);
            }
        }
    }
};

std::unordered_set<const AstNode*> compute_non_escaping_closures(const natpy::ir::TypedFunctionBody& body,
                                                                const ResolvedFunction* rf,
                                                                const std::string& receiver) {
    return ClosureEscapeScan(rf, receiver).run(body.body.children);
}

struct LoopCtx {
    uint32_t continue_target;
    uint32_t break_target;
    size_t finally_depth;  // finallys_ size when the loop was entered
};

// A `finally` that a jump out of its protected region must run before it
// continues; `resumes` are where the finally goes next for those jumps.
struct FinallyRec {
    uint32_t entry = kNoBlock;
    bool fallthrough_entered = false;
    std::vector<uint32_t> resumes;
};

struct TryCtx {
    std::vector<uint32_t> handler_entries;
    uint32_t finally_entry = kNoBlock;
};

class Builder {
public:
    Builder(const TypedFunctionBody& body, const ResolvedFunction* rf, std::string receiver_name,
            const std::unordered_map<const AstNode*, TypedNode*>& types, const CfgOptions& options)
        : body_(body), rf_(rf), receiver_name_(std::move(receiver_name)), types_(types), options_(options) {}

    FunctionCfg build() {
        cfg_.qualified_name = body_.qualified_name;
        collect_ref_names();
        non_escaping_closures_ = compute_non_escaping_closures(body_, rf_, receiver_name_);

        entry_ = new_block("entry");
        cfg_.entry = entry_;
        normal_exit_ = new_block("exit");
        cfg_.blocks[normal_exit_].is_exit_normal = true;
        abnormal_exit_ = new_block("exit.abnormal");
        cfg_.blocks[abnormal_exit_].is_exit_abnormal = true;

        // Parameter + receiver definitions, implicit at function entry.
        for (const std::string& p : cfg_.ref_param_names) {
            cfg_.blocks[entry_].events.push_back({Event::Kind::Def, nullptr, p, nullptr});
        }

        uint32_t tail = build_stmt_list(entry_, body_.body.children);
        if (tail != kNoBlock) {
            add_edge(tail, normal_exit_);
        }
        return std::move(cfg_);
    }

private:
    const TypedFunctionBody& body_;
    const ResolvedFunction* rf_;
    std::string receiver_name_;
    CfgOptions options_;
    const std::unordered_map<const AstNode*, TypedNode*>& types_;

    FunctionCfg cfg_;
    // The `<receiver>.<attr>` nodes being stored to by the current statement (track_receiver_field_reads).
    std::set<const AstNode*> store_targets_;
    uint32_t entry_ = 0;
    uint32_t normal_exit_ = 0;
    uint32_t abnormal_exit_ = 0;
    std::vector<LoopCtx> loops_;
    std::vector<TryCtx> tries_;
    // `finally` blocks that a `return`/`raise` in the current region must run
    // on its way out (innermost last). Kept pushed while building the try
    // body, its handlers, and its else -- all of which run `finally` on exit.
    std::vector<FinallyRec*> finallys_;
    // Blocks with a wired exception edge; inside a try, a Def after one
    // starts a new block so the throw edge does not see the binding.
    std::unordered_set<uint32_t> exc_wired_;
    // Nested closure literals that provably do not outlive this frame; their
    // captures are walked in place rather than emitted as ClosureCapture.
    std::unordered_set<const AstNode*> non_escaping_closures_;

    // A return/break/continue from `cur`: runs every pending finally above
    // `depth` innermost-first, then reaches `target`.
    void route_jump(uint32_t cur, uint32_t target, size_t depth) {
        if (finallys_.size() <= depth) {
            add_edge(cur, target);
            return;
        }
        add_edge(cur, finallys_.back()->entry);
        for (size_t i = finallys_.size() - 1; i > depth; --i) {
            finallys_[i]->resumes.push_back(finallys_[i - 1]->entry);
        }
        finallys_[depth]->resumes.push_back(target);
    }

    // The default: a closure capture is a frame escape unless the structural
    // classifier proved this literal does not outlive the frame.
    bool closure_escapes(const AstNode& fn) const {
        return non_escaping_closures_.find(&fn) == non_escaping_closures_.end();
    }

    uint32_t new_block(std::string label) {
        cfg_.blocks.push_back(BasicBlock{});
        cfg_.blocks.back().label = std::move(label);
        return static_cast<uint32_t>(cfg_.blocks.size() - 1);
    }

    void add_edge(uint32_t from, uint32_t to) {
        if (from == kNoBlock || to == kNoBlock) {
            return;
        }
        auto& s = cfg_.blocks[from].succ;
        if (std::find(s.begin(), s.end(), to) == s.end()) {
            s.push_back(to);
        }
        auto& p = cfg_.blocks[to].pred;
        if (std::find(p.begin(), p.end(), from) == p.end()) {
            p.push_back(from);
        }
    }

    bool is_ref_name(const std::string& n) const {
        return std::find(cfg_.ref_names.begin(), cfg_.ref_names.end(), n) != cfg_.ref_names.end();
    }

    bool is_erased_enum_identity_read(const AstNode* n) const {
        auto it = types_.find(n);
        return it != types_.end() && it->second != nullptr &&
               it->second->annotations.erased_enum_identity_read;
    }

    const ResolvedType* typed_type_of(const AstNode* n) const {
        auto it = types_.find(n);
        if (it == types_.end() || it->second == nullptr || !it->second->type.has_value()) {
            return nullptr;
        }
        return &*it->second->type;
    }

    void collect_ref_names() {
        std::vector<std::string>& names = cfg_.ref_names;
        std::vector<std::string>& params = cfg_.ref_param_names;
        auto add = [&](const std::string& n, bool is_param) {
            if (n.empty()) {
                return;
            }
            if (std::find(names.begin(), names.end(), n) == names.end()) {
                names.push_back(n);
            }
            if (is_param && std::find(params.begin(), params.end(), n) == params.end()) {
                params.push_back(n);
            }
        };
        if (!receiver_name_.empty()) {
            add(receiver_name_, true);
        }
        if (rf_ != nullptr) {
            for (const auto& p : rf_->params) {
                natpy::sema::ParamPassing pass = p.type.passing();
                if (pass == natpy::sema::ParamPassing::Ref || pass == natpy::sema::ParamPassing::NullableRef) {
                    add(p.name, true);
                }
            }
        }
        // Locals: any Name assignment target bound from a reference-typed value.
        walk_typed_for_ref_locals(body_.body, add);
        // A name declared `global` or `nonlocal` anywhere in the function (a nested def included) is a module
        // variable or a captured cell, not a function-scoped local: it outlives this frame, so a last use here
        // is not the end of its life and it must never be moved from or borrowed. It leaves the tracked
        // universe but stays in shared_names: a parameter of that spelling is still captured by the nested
        // closure (which this walk no longer sees as a ClosureCapture read), so it must not become a borrowed
        // `T*` that the returned closure would outlive.
        // The scan walks the source AST, not the typed tree: a nested def's body is only reachable from there.
        std::unordered_set<std::string> shared;
        for (const TypedNode& stmt : body_.body.children) {
            if (stmt.ast != nullptr) collect_global_nonlocal_names(*stmt.ast, shared);
        }
        if (!shared.empty()) {
            auto is_shared = [&](const std::string& n) { return shared.count(n) != 0; };
            names.erase(std::remove_if(names.begin(), names.end(), is_shared), names.end());
            params.erase(std::remove_if(params.begin(), params.end(), is_shared), params.end());
            cfg_.shared_names.assign(shared.begin(), shared.end());
            std::sort(cfg_.shared_names.begin(), cfg_.shared_names.end());
        }
    }

    static void collect_global_nonlocal_names(const AstNode& n, std::unordered_set<std::string>& out) {
        if (n.kind() == "Global" || n.kind() == "Nonlocal") {
            for (const AstValue& nv : n.list("names")) {
                if (nv.is_string()) out.insert(nv.as_string());
            }
            return;
        }
        for (const auto& [f, v] : n.fields()) {
            (void)f;
            collect_global_nonlocal_names_value(v, out);
        }
    }
    static void collect_global_nonlocal_names_value(const AstValue& v, std::unordered_set<std::string>& out) {
        if (v.is_node()) {
            collect_global_nonlocal_names(v.as_node(), out);
        } else if (v.is_list()) {
            for (const AstValue& e : v.as_list()) collect_global_nonlocal_names_value(e, out);
        }
    }

    void walk_typed_for_ref_locals(const TypedNode& tn, const std::function<void(const std::string&, bool)>& add) {
        const AstNode* a = tn.ast;
        if (a != nullptr) {
            const std::string& k = a->kind();
            if (k == "Assign") {
                for (const AstValue& tv : a->list("targets")) {
                    if (!tv.is_node()) {
                        continue;
                    }
                    if (std::optional<std::string> id = name_id(tv.as_node())) {
                        const ResolvedType* vt = typed_type_of(a->child("value"));
                        if (vt != nullptr && is_ref_type(*vt)) {
                            add(*id, false);
                        }
                    }
                }
            } else if (k == "AnnAssign") {
                if (const AstNode* tgt = a->child("target")) {
                    if (std::optional<std::string> id = name_id(*tgt)) {
                        const ResolvedType* vt = typed_type_of(a->child("value"));
                        const ResolvedType* at = typed_type_of(a->child("annotation"));
                        if ((vt != nullptr && is_ref_type(*vt)) || (at != nullptr && is_ref_type(*at))) {
                            add(*id, false);
                        }
                    }
                }
            } else if (k == "For") {
                if (const AstNode* tgt = a->child("target")) {
                    if (std::optional<std::string> id = name_id(*tgt)) {
                        if (const ResolvedType* et = typed_type_of(tgt); et != nullptr && is_ref_type(*et)) {
                            add(*id, false);
                        }
                    }
                }
            }
        }
        for (const TypedNode& c : tn.children) {
            walk_typed_for_ref_locals(c, add);
        }
    }

    static bool is_container_insert_attr(const std::string& attr) {
        return attr == "append" || attr == "add" || attr == "insert" || attr == "extend" ||
               attr == "update" || attr == "appendleft" || attr == "push" || attr == "put" ||
               attr == "setdefault" || attr == "__setitem__" || attr == "add_done_callback";
    }

    void emit_read(uint32_t b, const AstNode* name, const std::string& id, ReadRole role) {
        Event e;
        e.kind = Event::Kind::Read;
        e.site = name;
        e.var = id;
        e.role = role;
        e.statement = statement_;
        e.repeated = per_item_;
        cfg_.blocks[b].events.push_back(std::move(e));
    }
    const AstNode* statement_ = nullptr;
    bool per_item_ = false;  // inside what a comprehension evaluates for each item

    // S5.7's verdict on this node's own operation (noexcept-inference.md §6) when it classified it, the
    // coarse kind rule otherwise.
    bool node_may_throw(const AstNode& expr) const { return node_may_throw_or(expr, kind_may_throw(expr.kind())); }
    bool node_may_throw_or(const AstNode& node, bool fallback) const {
        auto it = types_.find(&node);
        if (it != types_.end() && it->second != nullptr && it->second->annotations.may_throw.has_value()) {
            return *it->second->annotations.may_throw;
        }
        return fallback;
    }

    // `__emit_cpp__("...")`: its C++ reads the names it mentions, after anything written above it. False for another call.
    bool reads_in_glue(uint32_t b, const AstNode& call) {
        const AstNode* func = call.child("func");
        if (func != nullptr && func->kind() == "Subscript") func = func->child("value");
        if (func == nullptr || name_id(*func) != "__emit_cpp__") return false;
        if (node_may_throw(call)) wire_exception_edges(b);
        for (const AstValue& a : call.list("args")) {
            const AstValue* text = a.is_node() ? a.as_node().get("value") : nullptr;
            if (text == nullptr || !text->is_string()) continue;
            const std::string& code = text->as_string();
            auto is_name_char = [](char c) { return std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '_'; };
            for (size_t i = 0; i < code.size();) {
                size_t end = i;
                while (end < code.size() && is_name_char(code[end])) ++end;
                const std::string name = code.substr(i, end - i);
                if (!name.empty() && is_ref_name(name)) emit_read(b, &call, name, ReadRole::Plain);
                i = std::max(end, i + 1);
            }
        }
        return true;
    }

    // Emit Read events for every reference-typed Name in `expr` (evaluation
    // order, left to right), tagging each with the syntactic role of the
    // position it flows into (`role` is the role of `expr` itself). Wires
    // exception edges for every potentially-throwing sub-expression. Does not
    // descend into nested def/lambda bodies (those are ClosureCapture reads).
    void emit_reads(uint32_t b, const AstNode* expr, ReadRole role) {
        if (expr == nullptr || b == kNoBlock) {
            return;
        }
        const std::string& k = expr->kind();
        if (opens_nested_scope(k)) {
            emit_closure_capture_reads(b, *expr, closure_escapes(*expr));
            return;
        }
        if (k == "Name") {
            if (std::optional<std::string> id = name_id(*expr); id && is_ref_name(*id)) {
                emit_read(b, expr, *id, role);
            }
            return;
        }
        if (node_may_throw(*expr)) {
            wire_exception_edges(b);
        }

        // A display's `*src`/`**src` unpacking entry only iterates `src`
        // (collections.md §10) -- it is not itself stored, so it is a Plain
        // read like a `for` loop's iterable, not a ContainerElement. Dict
        // entries are read key then value, in CPython's evaluation order.
        if (k == "List" || k == "Set" || k == "Tuple") {
            for (const AstValue& ev : expr->list("elts")) {
                if (!ev.is_node()) {
                    continue;
                }
                const AstNode& elt = ev.as_node();
                if (elt.kind() == "Starred") {
                    emit_reads(b, elt.child("value"), ReadRole::Plain);
                } else {
                    emit_reads(b, &elt, ReadRole::ContainerElement);
                }
            }
            return;
        }
        if (k == "Dict") {
            const std::vector<AstValue>& keys = expr->list("keys");
            const std::vector<AstValue>& values = expr->list("values");
            for (size_t i = 0; i < values.size(); ++i) {
                bool unpack = i >= keys.size() || !keys[i].is_node();
                if (!unpack) {
                    emit_reads(b, &keys[i].as_node(), ReadRole::ContainerElement);
                }
                if (values[i].is_node()) {
                    emit_reads(b, &values[i].as_node(), unpack ? ReadRole::Plain : ReadRole::ContainerElement);
                }
            }
            return;
        }
        if (k == "Call" && reads_in_glue(b, *expr)) return;
        if (k == "Call") {
            // `functools.partial(...)` lowered to a closure: the target's receiver and the bound values are
            // captured by value and the closure outlives this expression, so they escape like any capture.
            if (auto it = types_.find(expr);
                it != types_.end() && it->second != nullptr && it->second->kind == natpy::ir::TypedNodeKind::Lambda) {
                emit_closure_capture_reads(b, *expr, true);
                return;
            }
            const AstNode* func = expr->child("func");
            ReadRole arg_role = ReadRole::CallArg;
            if (func != nullptr) {
                if (func->kind() == "Attribute") {
                    emit_reads(b, func->child("value"), ReadRole::MethodReceiver);
                    if (is_container_insert_attr(func->string_field("attr").value_or(""))) {
                        arg_role = ReadRole::ContainerElement;
                    }
                } else {
                    emit_reads(b, func, ReadRole::Plain);
                    // `len(x)` is not a call at all once lowered: it becomes
                    // `x->len()`, i.e. the argument is a method RECEIVER, not
                    // an argument handed to an opaque callee. Modelling it as
                    // `CallArg` disqualified the argument from borrowing --
                    // the flow has no resolved callee to follow -- even though
                    // the emitted C++ is byte-identical to the `x.len()`
                    // spelling, which does borrow. Deliberately only `len`:
                    // the other compiler-lowered builtins pass the handle to
                    // an RT helper taking a `Ref<T>`, where a `T*` is not a
                    // drop-in.
                    auto call_it = types_.find(expr);
                    bool rebound = call_it != types_.end() && call_it->second != nullptr &&
                                   call_it->second->annotations.callee_name_rebound;
                    if (!rebound && is_deref_only_builtin_call(func, expr)) {
                        arg_role = ReadRole::MethodReceiver;
                    }
                }
            }
            // A closure argument's captures escape unless the structural
            // classifier proved the closure does not outlive this frame
            // (immediately-invoked, call-only local, or synchronous-HOF arg).
            auto emit_call_arg = [&](const AstNode& a, ReadRole r) {
                if (opens_nested_scope(a.kind())) {
                    emit_closure_capture_reads(b, a, closure_escapes(a));
                } else {
                    emit_reads(b, &a, r);
                }
            };
            for (const AstValue& av : expr->list("args")) {
                if (!av.is_node()) {
                    continue;
                }
                const AstNode& a = av.as_node();
                emit_call_arg(a, a.kind() == "Starred" ? ReadRole::ContainerElement : arg_role);
            }
            for (const AstValue& kv : expr->list("keywords")) {
                if (kv.is_node() && kv.as_node().child("value") != nullptr) {
                    emit_call_arg(*kv.as_node().child("value"), arg_role);
                }
            }
            if (func != nullptr && func->kind() == "Attribute") {
                emit_receiver_member_read(b, *func, ReadRole::MethodReceiver);
            }
            return;
        }
        if (k == "IfExp") {
            emit_reads(b, expr->child("test"), ReadRole::Plain);
            emit_reads(b, expr->child("body"), role);  // both arms inherit the outer role
            emit_reads(b, expr->child("orelse"), role);
            return;
        }
        if (k == "Starred" || k == "Await") {
            emit_reads(b, expr->child("value"), role);
            return;
        }
        if (k == "NamedExpr") {
            // The value is stored into the target, whatever the walrus result is then used for: `(h := p).x` must not
            // let `p` borrow as a `T*` the `Ref` target could not be assigned from.
            emit_reads(b, expr->child("value"), ReadRole::Plain);
            return;
        }
        if (k == "Attribute") {
            // `.value` on an erased IntEnum/StrEnum lowers to the receiver
            // itself (value-vs-reference.md §7), so it is an identity, not a
            // dereference: the receiver inherits this expression's own role.
            // A `return v.value` is therefore seen as returning `v`, which is
            // exactly the escape an `AttrBase` read would have hidden.
            if (is_erased_enum_identity_read(expr)) {
                emit_reads(b, expr->child("value"), role);
                return;
            }
            emit_reads(b, expr->child("value"), ReadRole::AttrBase);
            if (store_targets_.count(expr) == 0) {
                emit_receiver_member_read(b, *expr, ReadRole::AttrBase);
            }
            return;
        }
        if (k == "Subscript") {
            emit_reads(b, expr->child("value"), ReadRole::SubscriptBase);
            emit_reads(b, expr->child("slice"), ReadRole::Plain);
            return;
        }
        if (k == "Yield") {
            // The consumer gets the value: a last use gives it up, and it leaves the frame.
            emit_reads(b, expr->child("value"), ReadRole::StoreRHS);
            return;
        }
        if (k == "Compare" && identity_test(*expr)) {
            auto operand = [&](const AstNode* o) {
                const bool name = o != nullptr && o->kind() == "Name";
                emit_reads(b, o, name ? ReadRole::Identity : ReadRole::Plain);
            };
            operand(expr->child("left"));
            for (const AstValue& o : expr->list("comparators")) operand(o.is_node() ? &o.as_node() : nullptr);
            return;
        }
        if (k == "ListComp" || k == "SetComp" || k == "DictComp" || k == "GeneratorExp") {
            const bool outer = per_item_;
            const std::vector<AstValue>& clauses = expr->list("generators");
            for (size_t i = 0; i < clauses.size(); ++i) {
                if (!clauses[i].is_node()) continue;
                // Only the first clause's source is evaluated once.
                emit_reads(b, clauses[i].as_node().child("iter"), ReadRole::IterSource);
                per_item_ = true;
                emit_reads_value(b, *clauses[i].as_node().get("ifs"), ReadRole::Plain);
            }
            for (const char* part : {"key", "value", "elt"}) emit_reads(b, expr->child(part), ReadRole::Plain);
            per_item_ = outer;
            return;
        }
        if (k == "comprehension") {  // a clause: its source is iterated where it is, as a `for` statement's
            emit_reads(b, expr->child("iter"), ReadRole::IterSource);
            emit_reads_value(b, *expr->get("ifs"), ReadRole::Plain);
            return;
        }
        // BinOp / BoolOp / UnaryOp / Compare / JoinedStr / FormattedValue /
        // everything else: sub-expressions are plain reads.
        for (const auto& [fname, val] : expr->fields()) {
            (void)fname;
            emit_reads_value(b, val, ReadRole::Plain);
        }
    }

    // Every operator is `is` or `is not`.
    static bool identity_test(const AstNode& compare) {
        const std::vector<AstValue>& ops = compare.list("ops");
        return !ops.empty() && std::all_of(ops.begin(), ops.end(), [](const AstValue& op) {
            return op.is_node() && (op.as_node().kind() == "Is" || op.as_node().kind() == "IsNot");
        });
    }

    void emit_reads_value(uint32_t b, const AstValue& v, ReadRole role) {
        if (v.is_node()) {
            emit_reads(b, &v.as_node(), role);
        } else if (v.is_list()) {
            for (const AstValue& e : v.as_list()) {
                emit_reads_value(b, e, role);
            }
        }
    }

    // Every enclosing-scope reference name textually referenced in a nested
    // def/lambda is a by-value capture at creation (control-flow.md §2).
    // When the structural classifier proved the closure does not outlive the
    // frame (`escapes == false`) its captures are not escapes: a lambda body
    // is walked role-aware (so `p->x` inside it still reads as a deref,
    // keeping `p` borrow-eligible); a nested def falls back to flat Plain
    // reads.
    void emit_closure_capture_reads(uint32_t b, const AstNode& fn, bool escapes = true) {
        if (!escapes && fn.kind() == "Lambda") {
            emit_reads(b, fn.child("body"), ReadRole::Plain);
            return;
        }
        const ReadRole role = escapes ? ReadRole::ClosureCapture : ReadRole::Plain;
        for (const auto& [fname, val] : fn.fields()) {
            (void)fname;
            collect_names_in_value(b, val, role);
        }
    }
    void collect_names_in_value(uint32_t b, const AstValue& v, ReadRole role) {
        if (v.is_node()) {
            const AstNode& n = v.as_node();
            if (std::optional<std::string> id = name_id(n); id && is_ref_name(*id)) {
                emit_read(b, &n, *id, role);
                return;
            }
            for (const auto& [fname, sub] : n.fields()) {
                (void)fname;
                collect_names_in_value(b, sub, role);
            }
        } else if (v.is_list()) {
            for (const AstValue& e : v.as_list()) {
                collect_names_in_value(b, e, role);
            }
        }
    }

    void wire_exception_edges(uint32_t b) {
        if (!tries_.empty()) {
            exc_wired_.insert(b);
        }
        // A throw is caught by the innermost matching handler, but the
        // matching one is not statically known (handler types are not
        // resolved here), and an inner handler that does not match lets the
        // exception propagate outward -- so edge to every enclosing try's
        // handlers and finally. Over-approximating successors only makes
        // liveness more conservative, never unsound.
        for (auto it = tries_.rbegin(); it != tries_.rend(); ++it) {
            for (uint32_t h : it->handler_entries) {
                add_edge(b, h);
            }
            if (it->finally_entry != kNoBlock) {
                add_edge(b, it->finally_entry);
            }
        }
        add_edge(b, abnormal_exit_);
    }

    // Returns the block later events belong to: a fresh `.cont` block when a
    // throw edge was already wired from `b` inside a try.
    uint32_t emit_def(uint32_t b, const std::string& var, const AstNode* value, const AstNode* site) {
        if (b == kNoBlock || !is_ref_name(var)) {
            return b;
        }
        if (!tries_.empty() && exc_wired_.count(b) != 0) {
            uint32_t next = new_block(cfg_.blocks[b].label + ".cont");
            add_edge(b, next);
            b = next;
        }
        cfg_.blocks[b].events.push_back({Event::Kind::Def, site, var, value});
        return b;
    }

    // `<receiver>.<attr> = ...`: a Def of the field, under CfgOptions::
    // track_receiver_field_defs. Named "<receiver>.<attr>" and recorded in
    // field_def_names rather than ref_names, so nothing that versions
    // ref_names sees a new variable. Emitted *after* the store's own reads,
    // so the field is defined at the point the store completes.
    // `<receiver>.<attr>` loaded, under CfgOptions::track_receiver_field_reads.
    void emit_receiver_member_read(uint32_t b, const AstNode& attribute, ReadRole role) {
        if (!options_.track_receiver_field_reads || b == kNoBlock || receiver_name_.empty()) {
            return;
        }
        const AstNode* base = attribute.child("value");
        if (base == nullptr || !name_id(*base) || *name_id(*base) != receiver_name_) {
            return;
        }
        std::string attr = attribute.string_field("attr").value_or("");
        if (!attr.empty()) {
            cfg_.blocks[b].events.push_back({Event::Kind::Read, &attribute, receiver_name_ + "." + attr, nullptr, role});
        }
    }

    // Marks `target` (and a tuple/list target's elements) as stored to, so its own `<receiver>.<attr>` is not
    // read; returns the marks to drop once the statement's reads are emitted.
    std::vector<const AstNode*> mark_store_targets(const AstNode& target) {
        std::vector<const AstNode*> marked;
        std::vector<const AstNode*> work{&target};
        while (!work.empty()) {
            const AstNode* t = work.back();
            work.pop_back();
            if (t->kind() == "Tuple" || t->kind() == "List") {
                for (const AstValue& ev : t->list("elts")) {
                    if (ev.is_node()) work.push_back(&ev.as_node());
                }
            } else if (t->kind() == "Starred" && t->child("value") != nullptr) {
                work.push_back(t->child("value"));
            } else if (t->kind() == "Attribute" && store_targets_.insert(t).second) {
                marked.push_back(t);
            }
        }
        return marked;
    }

    void unmark_store_targets(const std::vector<const AstNode*>& marked) {
        for (const AstNode* t : marked) store_targets_.erase(t);
    }

    inline static const std::vector<AstValue> kNoElements;

    void emit_receiver_field_def(uint32_t b, const AstNode& target, const AstNode* value) {
        if (!options_.track_receiver_field_defs || b == kNoBlock || receiver_name_.empty()) {
            return;
        }
        // `self.a, (self.b, *self.c) = ...` defines each.
        for (const AstValue& e : target.kind() == "Tuple" || target.kind() == "List" ? target.list("elts") : kNoElements) {
            if (e.is_node()) {
                emit_receiver_field_def(b, e.as_node(), nullptr);
            }
        }
        if (target.kind() == "Starred" && target.child("value") != nullptr) {
            emit_receiver_field_def(b, *target.child("value"), nullptr);
        }
        if (target.kind() != "Attribute") {
            return;
        }
        const AstNode* base = target.child("value");
        if (base == nullptr || !name_id(*base) || *name_id(*base) != receiver_name_) {
            return;
        }
        std::string attr = target.string_field("attr").value_or("");
        if (attr.empty()) {
            return;
        }
        std::string var = receiver_name_ + "." + attr;
        if (std::find(cfg_.field_def_names.begin(), cfg_.field_def_names.end(), var) ==
            cfg_.field_def_names.end()) {
            cfg_.field_def_names.push_back(var);
        }
        cfg_.blocks[b].events.push_back({Event::Kind::Def, &target, var, value});
    }

    uint32_t build_stmt_list(uint32_t cur, const std::vector<TypedNode>& stmts) {
        uint32_t b = cur;
        for (const TypedNode& s : stmts) {
            if (b == kNoBlock) {
                break;  // unreachable code
            }
            b = build_stmt(b, s);
        }
        return b;
    }

    uint32_t build_raw_stmt_list(uint32_t cur, const std::vector<AstValue>& stmts) {
        uint32_t b = cur;
        for (const AstValue& sv : stmts) {
            if (b == kNoBlock) {
                break;
            }
            if (!sv.is_node()) {
                continue;
            }
            b = build_raw_stmt(b, sv.as_node());
        }
        return b;
    }

    uint32_t build_stmt(uint32_t cur, const TypedNode& s) {
        if (s.ast == nullptr) {
            return cur;
        }
        return build_raw_stmt(cur, *s.ast);
    }

    uint32_t build_raw_stmt(uint32_t cur, const AstNode& s) {
        statement_ = &s;
        const std::string& k = s.kind();

        if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef") {
            emit_closure_capture_reads(cur, s, closure_escapes(s));
            return cur;
        }
        if (k == "Import" || k == "ImportFrom" || k == "Pass" || k == "Global" || k == "Nonlocal") {
            return cur;
        }
        if (k == "Expr") {
            emit_reads(cur, s.child("value"), ReadRole::Plain);
            return cur;
        }
        if (k == "Assign") {
            // The value's role: AssignRHS when every target is a plain local
            // Name (a pure handle-rename -- a move sink, not an escape),
            // StoreRHS when any target stores through a base (obj.f = / a[i] =
            // -- the value escapes into the store).
            bool any_store_target = false;
            for (const AstValue& tv : s.list("targets")) {
                if (tv.is_node() && !name_id(tv.as_node())) {
                    any_store_target = true;
                }
            }
            emit_reads(cur, s.child("value"), any_store_target ? ReadRole::StoreRHS : ReadRole::AssignRHS);
            for (const AstValue& tv : s.list("targets")) {
                if (!tv.is_node()) {
                    continue;
                }
                const AstNode& tgt = tv.as_node();
                if (std::optional<std::string> id = name_id(tgt)) {
                    cur = emit_def(cur, *id, s.child("value"), &tgt);
                } else {
                    std::vector<const AstNode*> marked = mark_store_targets(tgt);
                    emit_reads(cur, &tgt, ReadRole::Plain);  // store through a base: the base is read
                    unmark_store_targets(marked);
                    emit_receiver_field_def(cur, tgt, s.child("value"));
                }
            }
            return cur;
        }
        if (k == "AnnAssign") {
            const AstNode* value = s.child("value");
            const AstNode* tgt = s.child("target");
            const bool name_target = tgt != nullptr && name_id(*tgt).has_value();
            emit_reads(cur, value, name_target ? ReadRole::AssignRHS : ReadRole::StoreRHS);
            if (tgt != nullptr) {
                if (std::optional<std::string> id = name_id(*tgt); id && value != nullptr) {
                    cur = emit_def(cur, *id, value, tgt);
                } else if (!name_target) {
                    std::vector<const AstNode*> marked = mark_store_targets(*tgt);
                    emit_reads(cur, tgt, ReadRole::Plain);
                    unmark_store_targets(marked);
                    if (value != nullptr) {
                        emit_receiver_field_def(cur, *tgt, value);
                    }
                }
            }
            return cur;
        }
        if (k == "AugAssign") {
            const AstNode* tgt = s.child("target");
            emit_reads(cur, tgt, ReadRole::Plain);
            emit_reads(cur, s.child("value"), ReadRole::Plain);
            if (tgt != nullptr) {
                if (std::optional<std::string> id = name_id(*tgt)) {
                    cur = emit_def(cur, *id, nullptr, tgt);
                } else {
                    emit_receiver_field_def(cur, *tgt, nullptr);
                }
            }
            return cur;
        }
        if (k == "Return") {
            emit_reads(cur, s.child("value"), ReadRole::ReturnValue);
            // A `return` inside a try/except runs every enclosing `finally`
            // before it actually leaves the function.
            route_jump(cur, normal_exit_, 0);
            return kNoBlock;
        }
        if (k == "Raise") {
            emit_reads(cur, s.child("exc"), ReadRole::Plain);
            emit_reads(cur, s.child("cause"), ReadRole::Plain);
            wire_exception_edges(cur);  // -> enclosing handlers + finally + abnormal exit
            return kNoBlock;
        }
        if (k == "Delete") {
            for (const AstValue& tv : s.list("targets")) {
                if (!tv.is_node()) {
                    continue;
                }
                const AstNode& tgt = tv.as_node();
                if (std::optional<std::string> id = name_id(tgt)) {
                    cur = emit_def(cur, *id, nullptr, &tgt);  // kill
                } else {
                    emit_reads(cur, &tgt, ReadRole::Plain);
                }
            }
            return cur;
        }
        if (k == "Break") {
            if (!loops_.empty()) {
                route_jump(cur, loops_.back().break_target, loops_.back().finally_depth);
            }
            return kNoBlock;
        }
        if (k == "Continue") {
            if (!loops_.empty()) {
                route_jump(cur, loops_.back().continue_target, loops_.back().finally_depth);
            }
            return kNoBlock;
        }
        if (k == "Assert") {
            emit_reads(cur, s.child("test"), ReadRole::Plain);
            emit_reads(cur, s.child("msg"), ReadRole::Plain);
            wire_exception_edges(cur);
            return cur;
        }
        if (k == "If") {
            return build_if(cur, s);
        }
        if (k == "While") {
            return build_while(cur, s);
        }
        if (k == "For" || k == "AsyncFor") {
            return build_for(cur, s);
        }
        if (k == "Try" || k == "TryStar") {
            return build_try(cur, s);
        }
        if (k == "With" || k == "AsyncWith") {
            // desugar_with rewrites With -> Try before S5; a raw With here
            // would be unexpected, but handle it defensively as straight-line.
            emit_reads(cur, s.child("items"), ReadRole::Plain);
            return build_raw_stmt_list(cur, s.list("body"));
        }
        return cur;
    }

    uint32_t build_if(uint32_t cur, const AstNode& s) {
        emit_reads(cur, s.child("test"), ReadRole::Plain);
        const std::vector<AstValue>& body = s.list("body");
        const std::vector<AstValue>& orelse = s.list("orelse");

        uint32_t then_entry = new_block("if.then");
        add_edge(cur, then_entry);
        uint32_t then_exit = build_raw_stmt_list(then_entry, body);

        uint32_t join = new_block("if.join");
        if (then_exit != kNoBlock) {
            add_edge(then_exit, join);
        }
        if (!orelse.empty()) {
            uint32_t else_entry = new_block("if.else");
            add_edge(cur, else_entry);
            uint32_t else_exit = build_raw_stmt_list(else_entry, orelse);
            if (else_exit != kNoBlock) {
                add_edge(else_exit, join);
            }
        } else {
            add_edge(cur, join);
        }
        return cfg_.blocks[join].pred.empty() ? kNoBlock : join;
    }

    uint32_t build_while(uint32_t cur, const AstNode& s) {
        uint32_t header = new_block("while.header");
        add_edge(cur, header);
        emit_reads(header, s.child("test"), ReadRole::Plain);

        const std::vector<AstValue>& orelse = s.list("orelse");
        uint32_t after = new_block("while.after");
        uint32_t post = orelse.empty() ? after : new_block("while.post");
        add_edge(header, after);

        uint32_t body_entry = new_block("while.body");
        add_edge(header, body_entry);
        loops_.push_back({header, post, finallys_.size()});
        uint32_t body_exit = build_raw_stmt_list(body_entry, s.list("body"));
        if (body_exit != kNoBlock) {
            add_edge(body_exit, header);  // back edge
        }
        loops_.pop_back();

        if (!orelse.empty()) {
            uint32_t ae = build_raw_stmt_list(after, orelse);
            if (ae != kNoBlock) {
                add_edge(ae, post);
            }
        }
        return post;
    }

    uint32_t build_for(uint32_t cur, const AstNode& s) {
        uint32_t header = new_block("for.header");  // "is there a next item?"
        add_edge(cur, header);
        // The iterable value is fetched from every iteration (and the
        // exhaustion check), so it must stay live across the whole loop --
        // modelling its reads in the (repeating) header, not `cur`, is what
        // keeps liveness from moving it away before the loop runs (the
        // hazard the `auto&& __list_src` bind in emit_source.cpp works
        // around by hand under --no-gc).
        emit_reads(header, s.child("iter"), ReadRole::IterSource);
        // Advancing the iterator can raise (a generator's body, a user `__next__`): S5.7's verdict on the
        // whole loop when it classified it, which covers its iteration; otherwise assume it can.
        if (node_may_throw_or(s, true)) wire_exception_edges(header);

        const std::vector<AstValue>& orelse = s.list("orelse");
        uint32_t after = new_block("for.after");
        uint32_t post = orelse.empty() ? after : new_block("for.post");
        add_edge(header, after);

        uint32_t body_entry = new_block("for.body");
        add_edge(header, body_entry);
        // The loop target is (re)bound each iteration, at the top of the body.
        if (const AstNode* tgt = s.child("target")) {
            if (std::optional<std::string> id = name_id(*tgt)) {
                body_entry = emit_def(body_entry, *id, nullptr, tgt);
            } else {
                // tuple/list unpack target: each element name is a def
                body_entry = emit_unpack_defs(body_entry, *tgt);
            }
        }
        loops_.push_back({header, post, finallys_.size()});
        uint32_t body_exit = build_raw_stmt_list(body_entry, s.list("body"));
        if (body_exit != kNoBlock) {
            add_edge(body_exit, header);
        }
        loops_.pop_back();

        if (!orelse.empty()) {
            uint32_t ae = build_raw_stmt_list(after, orelse);
            if (ae != kNoBlock) {
                add_edge(ae, post);
            }
        }
        return post;
    }

    uint32_t emit_unpack_defs(uint32_t b, const AstNode& target) {
        const std::string& k = target.kind();
        if (k == "Name") {
            if (std::optional<std::string> id = name_id(target)) {
                b = emit_def(b, *id, nullptr, &target);
            }
            return b;
        }
        if (k == "Tuple" || k == "List") {
            for (const AstValue& ev : target.list("elts")) {
                if (ev.is_node()) {
                    b = emit_unpack_defs(b, ev.as_node());
                }
            }
        } else if (k == "Starred") {
            if (const AstNode* v = target.child("value")) {
                b = emit_unpack_defs(b, *v);
            }
        }
        return b;
    }

    uint32_t build_try(uint32_t cur, const AstNode& s) {
        const std::vector<AstValue>& handlers = s.list("handlers");
        const std::vector<AstValue>& orelse = s.list("orelse");
        const std::vector<AstValue>& finalbody = s.list("finalbody");

        std::vector<uint32_t> handler_entries;
        handler_entries.reserve(handlers.size());
        for (size_t i = 0; i < handlers.size(); ++i) {
            handler_entries.push_back(new_block("try.handler" + std::to_string(i)));
        }
        uint32_t finally_entry = finalbody.empty() ? kNoBlock : new_block("try.finally");
        uint32_t else_entry = orelse.empty() ? kNoBlock : new_block("try.else");
        uint32_t join = new_block("try.join");

        // The body, every handler, and the else all run `finally` on the way
        // out -- via normal completion, a jump, or an in-flight exception.
        FinallyRec fin;
        fin.entry = finally_entry;
        if (finally_entry != kNoBlock) {
            finallys_.push_back(&fin);
        }

        uint32_t body_entry = new_block("try.body");
        add_edge(cur, body_entry);
        tries_.push_back({handler_entries, finally_entry});
        uint32_t body_exit = build_raw_stmt_list(body_entry, s.list("body"));
        tries_.pop_back();

        // Handlers and else are no longer covered by this try's handlers,
        // but an exception in them still runs its finally.
        if (finally_entry != kNoBlock) {
            tries_.push_back({{}, finally_entry});
        }

        uint32_t after_body = else_entry != kNoBlock ? else_entry
                              : (finally_entry != kNoBlock ? finally_entry : join);
        if (body_exit != kNoBlock) {
            add_edge(body_exit, after_body);
            if (after_body == finally_entry) {
                fin.fallthrough_entered = true;
            }
        }

        uint32_t handler_next = finally_entry != kNoBlock ? finally_entry : join;
        for (size_t i = 0; i < handlers.size(); ++i) {
            const AstNode& h = handlers[i].as_node();
            uint32_t he = handler_entries[i];
            if (std::optional<std::string> bound = h.string_field("name"); bound && !bound->empty()) {
                he = emit_def(he, *bound, nullptr, &h);
            }
            uint32_t h_exit = build_raw_stmt_list(he, h.list("body"));
            if (h_exit != kNoBlock) {
                add_edge(h_exit, handler_next);
                if (handler_next == finally_entry) {
                    fin.fallthrough_entered = true;
                }
            }
        }

        if (else_entry != kNoBlock) {
            uint32_t e_next = finally_entry != kNoBlock ? finally_entry : join;
            uint32_t e_exit = build_raw_stmt_list(else_entry, orelse);
            if (e_exit != kNoBlock) {
                add_edge(e_exit, e_next);
                if (e_next == finally_entry) {
                    fin.fallthrough_entered = true;
                }
            }
        }

        if (finally_entry != kNoBlock) {
            tries_.pop_back();
            finallys_.pop_back();
            uint32_t f_exit = build_raw_stmt_list(finally_entry, finalbody);
            // A finally resumes whatever entered it: fall-through continues to
            // `join`, a routed jump continues to its recorded target, and an
            // in-flight exception propagates to the outer handlers/finallys.
            if (f_exit != kNoBlock) {
                if (fin.fallthrough_entered) {
                    add_edge(f_exit, join);
                }
                for (uint32_t r : fin.resumes) {
                    add_edge(f_exit, r);
                }
                wire_exception_edges(f_exit);
            }
        }
        return cfg_.blocks[join].pred.empty() ? kNoBlock : join;
    }
};

}  // namespace

std::string FunctionCfg::dump(const LivenessResult* live) const {
    std::ostringstream os;
    os << "cfg " << qualified_name << "  entry=B" << entry << "\n";
    os << "  ref_names:";
    for (const std::string& n : ref_names) {
        os << ' ' << n;
    }
    os << "\n  ref_params:";
    for (const std::string& n : ref_param_names) {
        os << ' ' << n;
    }
    os << "\n  shared_names:";
    for (const std::string& n : shared_names) {
        os << ' ' << n;
    }
    os << "\n";
    for (size_t i = 0; i < blocks.size(); ++i) {
        const BasicBlock& b = blocks[i];
        os << "  B" << i << " [" << b.label << "]";
        if (b.is_exit_normal) {
            os << " EXIT";
        }
        if (b.is_exit_abnormal) {
            os << " EXIT-ABNORMAL";
        }
        os << " ->";
        for (uint32_t s : b.succ) {
            os << " B" << s;
        }
        os << "\n";
        for (const Event& e : b.events) {
            os << "      " << (e.kind == Event::Kind::Read ? "read " : "def  ") << e.var;
            if (live != nullptr && e.kind == Event::Kind::Read && live->is_true_last_use(&e)) {
                os << " LAST";
            }
            os << "\n";
        }
    }
    return os.str();
}

std::unordered_set<const AstNode*> closures_within_frame(const TypedFunctionBody& body, const ResolvedFunction* rf,
                                                         const std::string& receiver_name) {
    ClosureEscapeScan scan(rf, receiver_name);
    scan.run(body.body.children);
    return scan.take_within_frame();
}

FunctionCfg build_function_cfg(const TypedFunctionBody& body, const ResolvedFunction* rf,
                               const std::string& receiver_name,
                               const std::unordered_map<const AstNode*, TypedNode*>& types,
                               const CfgOptions& options) {
    Builder builder(body, rf, receiver_name, types, options);
    return builder.build();
}

}  // namespace natpy::analysis
