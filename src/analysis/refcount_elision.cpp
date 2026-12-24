#include "refcount_elision.h"

#include <algorithm>
#include <cstdlib>
#include <functional>
#include <initializer_list>
#include <iostream>
#include <set>
#include <string>
#include <unordered_map>
#include <unordered_set>

#include "../cli/config.h"
#include "../codegen/local_decl_plan.h"
#include "../frontend/ast.h"
#include "../sema/types.h"
#include "cfg.h"
#include "definite_assign.h"
#include "escape.h"
#include "liveness.h"
#include "ssa.h"

namespace natpy::analysis {

namespace {

using natpy::frontend::AstNode;
using natpy::ir::TypedAnnotations;
using natpy::ir::TypedFunctionBody;
using natpy::ir::TypedModule;
using natpy::ir::TypedNode;
using natpy::sema::ClassInterface;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;

// Map every raw AST node reachable from `tn` to its (mutable) TypedNode, so
// the analysis can recover a name's ResolvedType from the raw tree it walks
// and, in Phase 2, write the move annotation back.
void index_typed_nodes(TypedNode& tn, std::unordered_map<const AstNode*, TypedNode*>& out) {
    if (tn.ast != nullptr) {
        out.emplace(tn.ast, &tn);
    }
    for (TypedNode& c : tn.children) {
        index_typed_nodes(c, out);
    }
}

// Locals with at least one narrowed read (nullability.md §4): each such read converts the local's
// storage where it is read, so the local is no cursor.
void collect_narrowed_names(const TypedNode& tn, std::unordered_set<std::string>& narrowed) {
    if (tn.kind == natpy::ir::TypedNodeKind::Name && tn.annotations.narrowed_from.has_value() && tn.ast != nullptr) {
        narrowed.insert(tn.ast->string_field("id").value_or(""));
    }
    for (const TypedNode& c : tn.children) {
        collect_narrowed_names(c, narrowed);
    }
}

// Locals with a narrowed read that is more than dropping the None: a downcast, a value out of an `object`.
void collect_converted_names(const TypedNode& tn, std::unordered_set<std::string>& converted) {
    if (tn.kind == natpy::ir::TypedNodeKind::Name && tn.annotations.narrowed_from.has_value() && tn.ast != nullptr) {
        const std::vector<natpy::ir::Conversion>& steps = tn.annotations.narrowing.steps();
        if (steps.size() != 1 || steps[0].kind != natpy::ir::ConversionKind::Unwrap) {
            converted.insert(tn.ast->string_field("id").value_or(""));
        }
    }
    for (const TypedNode& c : tn.children) collect_converted_names(c, converted);
}

// Every name bound by a walrus (`(x := ...)`) anywhere in the source subtree, nested defs and
// lambdas included (a comprehension's walrus binds the enclosing function's name).
void collect_walrus_value(const natpy::frontend::AstValue& v, std::unordered_set<std::string>& out);
void collect_walrus_targets(const AstNode& n, std::unordered_set<std::string>& out) {
    if (n.kind() == "NamedExpr") {
        if (const AstNode* t = n.child("target"); t != nullptr) {
            out.insert(t->string_field("id").value_or(""));
        }
    }
    for (const auto& [f, v] : n.fields()) {
        (void)f;
        collect_walrus_value(v, out);
    }
}
void collect_walrus_value(const natpy::frontend::AstValue& v, std::unordered_set<std::string>& out) {
    if (v.is_node()) {
        collect_walrus_targets(v.as_node(), out);
    } else if (v.is_list()) {
        for (const natpy::frontend::AstValue& e : v.as_list()) collect_walrus_value(e, out);
    }
}

// Phase 5 (nullable-local dereference): flag every `Name` read of a frame-bound reference name in
// `eligible` with `deref_borrow_read`. The soundness argument lives in refcount-elision.md; the
// per-name conditions it needs (function-scoped, not global/nonlocal, never walrus-rebound, not a
// generator frame) are already folded into `eligible` by the caller.
int mark_deref_borrow_reads(TypedNode& tn, const std::unordered_set<std::string>& eligible) {
    // A lambda / nested def is not descended into: a name it captures lives in the closure object, which is not
    // this frame's to keep alive (a callee could destroy the closure while its body still runs), so those reads
    // keep the retaining form. A closure's own parameters and locals are not flagged by this pass either.
    if (tn.kind == natpy::ir::TypedNodeKind::Lambda || tn.kind == natpy::ir::TypedNodeKind::FunctionDef) return 0;
    int marked = 0;
    if (tn.kind == natpy::ir::TypedNodeKind::Name && tn.ast != nullptr &&
        eligible.count(tn.ast->string_field("id").value_or("")) != 0) {
        tn.annotations.deref_borrow_read = true;
        ++marked;
    }
    for (TypedNode& c : tn.children) {
        marked += mark_deref_borrow_reads(c, eligible);
    }
    return marked;
}

// The function/method a TypedModule::functions key names -- the specific
// overload for an overload_body_key (functions-and-calls.md §11).
const ResolvedFunction* find_resolved_function(const ResolvedInterface& iface, const std::string& key) {
    auto [qualified_name, overload_index] = natpy::sema::split_overload_body_key(key);
    const ResolvedFunction* rf = nullptr;
    const std::string::size_type dot = qualified_name.rfind('.');
    if (dot == std::string::npos) {
        auto it = iface.functions.find(qualified_name);
        if (it != iface.functions.end()) rf = &it->second;
    } else if (auto cit = iface.classes.find(qualified_name.substr(0, dot)); cit != iface.classes.end()) {
        const std::string method = qualified_name.substr(dot + 1);
        for (const ResolvedFunction& m : cit->second.methods) {
            if (m.name == method) {
                rf = &m;
                break;
            }
        }
    }
    if (rf == nullptr || !overload_index.has_value()) return rf;
    return *overload_index < rf->overloads.size() ? &rf->overloads[*overload_index] : nullptr;
}

bool is_move_sink(ReadRole role) {
    return role == ReadRole::AssignRHS || role == ReadRole::ReturnValue || role == ReadRole::CallArg ||
           role == ReadRole::ContainerElement || role == ReadRole::StoreRHS;
}

// A reference type codegen can spell as a plain `T*` -- a concrete
// reference/interface class (user class, str/list/dict/set/bytes/object).
// Not Callable / tuple (no `T*` pointee spelling), a bare type parameter,
// a native C++ type, or a generator handle.
bool is_borrowable_ref_type(const natpy::sema::ResolvedType& t) {
    if (t.is_type_param || t.is_native_cpp || t.is_generator || t.is_none_marker) {
        return false;
    }
    // v1: concrete reference classes only. Interface types are skipped --
    // a generator call adapts to an `Iterable[T]`/`Iterator[T]` parameter
    // via a Ref<Generator<T>> wrapper that has no `T*` form.
    if (t.category != natpy::sema::TypeCategory::Reference) {
        return false;
    }
    // `object` is the boxing boundary -- an argument flowing into an
    // `object` slot may be a freshly-boxed value temp, not a handle; keep
    // those slots owning. `Callable`/`tuple` have no `T*` pointee spelling.
    if (t.id.module.empty() &&
        (t.id.name == "Callable" || t.id.name == "tuple" || t.id.name == "object")) {
        return false;
    }
    return true;
}

void count_name_bindings(const AstNode& n, std::unordered_map<std::string, int>& out);

template <typename Visit>
void for_each_child(const AstNode& n, Visit visit) {
    for (const auto& [field, v] : n.fields()) {
        (void)field;
        if (v.is_node()) {
            visit(v.as_node());
        } else if (v.is_list()) {
            for (const natpy::frontend::AstValue& e : v.as_list()) {
                if (e.is_node()) visit(e.as_node());
            }
        }
    }
}

// The reads no move may take: a name a loop reads through a raw pointer while it runs -- what it iterates, what it
// subscripts (`x = t[i]` may borrow the element) -- and which the loop does not bind itself. Such a read can only be a
// last use on a way out of the loop, where a cursor or a hoisted storage may still be read after it.
void collect_loop_held_reads(const AstNode& n, const std::unordered_set<std::string>& held,
                             std::unordered_set<const AstNode*>& out) {
    if (n.kind() == "Name") {
        if (held.count(n.string_field("id").value_or("")) != 0) out.insert(&n);
        return;
    }
    if (n.kind() != "For" && n.kind() != "While") {
        for_each_child(n, [&](const AstNode& c) { collect_loop_held_reads(c, held, out); });
        return;
    }
    std::unordered_set<std::string> inner = held;
    std::function<void(const AstNode&, bool)> names = [&](const AstNode& e, bool base) {
        if (e.kind() == "Name") {
            if (base) inner.insert(e.string_field("id").value_or(""));
            return;
        }
        const AstNode* sequence = e.kind() == "Subscript" ? e.child("value") : nullptr;
        for_each_child(e, [&](const AstNode& c) { names(c, base || &c == sequence); });
    };
    for_each_child(n, [&](const AstNode& c) { names(c, &c == n.child("iter")); });
    std::unordered_map<std::string, int> bound;
    count_name_bindings(n, bound);
    std::erase_if(inner, [&](const std::string& name) { return bound.count(name) != 0; });
    for_each_child(n, [&](const AstNode& c) { collect_loop_held_reads(c, inner, out); });
}

// A parameter's last use as a call argument: moved if Phase 4 leaves the parameter owning.
struct ParamMove {
    TypedNode* read;
    std::string module;
    std::string function;
    std::string param;
};

// Phase 2: mark the true-last-use reads that may be lowered to `std::move`.
// Records every var name that got a move (Phase 3 needs it) and returns the
// count marked (for the debug dump). `param_reads` gets the parameters' own last uses as call arguments.
int insert_moves(const FunctionCfg& cfg, const LivenessResult& live, const TypedFunctionBody& tfb,
                 const std::unordered_map<const AstNode*, TypedNode*>& types,
                 std::unordered_set<std::string>& moved_vars,
                 std::vector<std::pair<std::string, TypedNode*>>& param_reads) {
    int marked = 0;
    // C++ may still be reading what the statement read before by reference, or not have read it yet (`f(p.name, p)`,
    // `print(p, [p])`): only a statement's one read of a name may move it.
    std::map<std::pair<const AstNode*, std::string>, int> reads;
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.kind == Event::Kind::Read) ++reads[{e.statement, e.var}];
        }
    }
    std::unordered_set<const AstNode*> held;
    for (const TypedNode& stmt : tfb.body.children) {
        if (stmt.ast != nullptr) collect_loop_held_reads(*stmt.ast, {}, held);
    }
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.kind != Event::Kind::Read || !live.is_true_last_use(&e)) {
                continue;
            }
            if (!is_move_sink(e.role) || e.repeated || reads[{e.statement, e.var}] != 1 || held.count(e.site) != 0) {
                continue;
            }
            auto tit = types.find(e.site);
            if (tit == types.end() || tit->second == nullptr || !tit->second->type.has_value()) {
                continue;
            }
            // The checker may have made another expression of the name (`return self` as a `Callable`), and a value type's
            // variable holds no reference.
            const std::optional<natpy::sema::ResolvedType>& stored =
                tit->second->annotations.narrowed_from.has_value() ? tit->second->annotations.narrowed_from : tit->second->type;
            if (tit->second->kind != natpy::ir::TypedNodeKind::Name ||
                (stored->category == natpy::sema::TypeCategory::Value && !stored->is_generator)) {
                continue;
            }
            // A reference *parameter* passed as a call argument is left for
            // Phase 4 to borrow -- moving it here would preclude the (better)
            // `T*` borrowed-parameter lowering. A local in the same position
            // still moves.
            const bool is_param = std::find(cfg.ref_param_names.begin(), cfg.ref_param_names.end(), e.var) !=
                                  cfg.ref_param_names.end();
            if (e.role == ReadRole::CallArg && is_param) {
                if (e.var != tfb.receiver_name) param_reads.emplace_back(e.var, tit->second);
                continue;
            }
            tit->second->annotations.consume = TypedAnnotations::Consume::Move;
            moved_vars.insert(e.var);
            ++marked;
        }
    }
    return marked;
}

// Phase 3: mark a local that only borrows a parameter it never outlives and
// never lets escape as a cursor -- S6b emits a bare `T* c = p.operator->();`
// (no handle, no retain, no release). v1 restricts the source to a Ref
// parameter and every use of the cursor to a `->` dereference.
int insert_cursors(const FunctionCfg& cfg, const SsaResult& ssa, const EscapeResult& esc,
                   const std::unordered_map<const AstNode*, TypedNode*>& types,
                   const std::unordered_set<std::string>& narrowed,
                   const std::unordered_set<std::string>& moved_vars, bool is_generator,
                   std::unordered_set<std::string>& sources) {
    if (is_generator) {
        return 0;  // a borrow into the coroutine frame can dangle after suspension
    }
    // A parameter is a safe cursor source when it is never reassigned and
    // never moved-from anywhere in the body.
    std::unordered_set<std::string> param_defs_extra;  // params with a non-entry Def
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.kind == Event::Kind::Def && e.site != nullptr) {
                param_defs_extra.insert(e.var);  // any Def with a real site is a reassignment
            }
        }
    }
    std::unordered_set<std::string> safe_source(cfg.ref_param_names.begin(), cfg.ref_param_names.end());
    for (const std::string& n : param_defs_extra) {
        safe_source.erase(n);
    }
    for (const std::string& n : moved_vars) {
        safe_source.erase(n);
    }

    // Count Defs per local name (a cursor must be single-bound) and gather
    // every use event per name.
    std::unordered_map<std::string, int> def_count;
    std::unordered_map<std::string, std::vector<const Event*>> uses_of;
    const Event* cursor_def = nullptr;  // reused below
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.kind == Event::Kind::Def) {
                def_count[e.var]++;
            } else {
                uses_of[e.var].push_back(&e);
            }
        }
    }

    int marked = 0;
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.kind != Event::Kind::Def || e.site == nullptr || e.def_value == nullptr) {
                continue;
            }
            cursor_def = &e;
            const std::string& c = e.var;
            // RHS must be a bare Name that is a safe-source parameter.
            if (e.def_value->kind() != "Name") {
                continue;
            }
            std::optional<std::string> src = e.def_value->string_field("id");
            if (!src || safe_source.count(*src) == 0) {
                continue;
            }
            if (def_count[c] != 1 || narrowed.count(c) != 0) {
                continue;
            }
            auto dit = ssa.def_value_id.find(cursor_def);
            if (dit == ssa.def_value_id.end() || esc.escapes(dit->second)) {
                continue;
            }
            // Every use of the cursor must be a plain `->` dereference.
            bool ok = true;
            for (const Event* u : uses_of[c]) {
                if (!is_deref_only_role(u->role)) {
                    ok = false;
                    break;
                }
            }
            if (!ok) {
                continue;
            }
            // The RHS carries the reliable ResolvedType (a store-position
            // target Name is often left untyped by the checker).
            auto vit = types.find(e.def_value);
            if (vit == types.end() || vit->second == nullptr || !vit->second->type.has_value()) {
                continue;
            }
            auto tit = types.find(e.site);
            if (tit == types.end() || tit->second == nullptr) {
                continue;
            }
            tit->second->annotations.storage = TypedAnnotations::Storage::Borrow;
            sources.insert(*src);
            ++marked;
        }
    }
    return marked;
}

std::string dump_ssa(const SsaResult& ssa, const EscapeResult& esc) {
    std::string out = "  ssa (" + std::to_string(ssa.values.size()) + " values)\n";
    for (SsaValueId i = 0; i < ssa.values.size(); ++i) {
        const SsaValue& v = ssa.values[i];
        if (v.kind == SsaValue::Kind::Undef) {
            continue;
        }
        const char* kind = v.kind == SsaValue::Kind::Param  ? "param"
                           : v.kind == SsaValue::Kind::Phi   ? "phi  "
                                                             : "def  ";
        out += "    v" + std::to_string(i) + " " + kind + " " + v.var + " @B" + std::to_string(v.block);
        if (v.kind == SsaValue::Kind::Phi) {
            out += " [";
            for (SsaValueId op : v.phi_operands) {
                out += "v" + std::to_string(op) + " ";
            }
            out += "]";
        }
        out += "  uses=" + std::to_string(v.uses.size());
        if (esc.escapes(i)) {
            out += " ESCAPES";
        }
        out += "\n";
    }
    return out;
}

bool dump_enabled() {
    const char* v = std::getenv("NATPY_DUMP_REFCOUNT");
    return v != nullptr && v[0] != '\0' && v[0] != '0';
}

// ---- Phase 4: borrowed parameters -----------------------------------------

// Per eligible function, the facts the call-graph fixpoint needs about
// each of its Ref/NullableRef parameters.
struct FnBorrowFacts {
    std::string module;
    std::string name;
    std::vector<size_t> ref_param_idx;                                  // index into ResolvedFunction::params
    std::vector<bool> disqualified;                                     // parallel: hard-out (escapes locally, ...)
    std::vector<std::vector<std::pair<std::string, size_t>>> callarg_of;  // parallel: (callee "<mod>::<name>", slot)
};

std::string fn_key(const std::string& module, const std::string& name) { return module + "::" + name; }

const ClassInterface* find_class_iface_in(const std::map<std::string, ResolvedInterface>& interfaces,
                                          const natpy::sema::TypeId& id) {
    auto mit = interfaces.find(id.module);
    if (mit == interfaces.end()) {
        return nullptr;
    }
    auto cit = mit->second.classes.find(id.name);
    return cit == mit->second.classes.end() ? nullptr : &cit->second;
}

// True if any (transitive) base of `ci` declares a method named `name`, or a
// base cannot be resolved (conservative: an unknown base might declare it).
bool base_chain_declares(const std::map<std::string, ResolvedInterface>& interfaces, const ClassInterface& ci,
                         const std::string& name, std::vector<const ClassInterface*>& visited) {
    for (const ClassInterface* v : visited) {
        if (v == &ci) {
            return false;
        }
    }
    visited.push_back(&ci);
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == name) {
            return true;
        }
    }
    for (const natpy::sema::ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class_iface_in(interfaces, b.id);
        if (bci == nullptr || base_chain_declares(interfaces, *bci, name, visited)) {
            return true;
        }
    }
    return false;
}

// Every one of `rf`'s own type parameters is enum-kind-bounded -- i.e. the
// method is a member template only because of the implicit type parameter a
// bare `Enum`/`IntEnum`/`StrEnum` parameter annotation desugars to
// (value-vs-reference.md §7), not because the author wrote `def m[T](...)`.
// Such a parameter is a flat, by-value enum struct: it holds no handle, so it
// can neither alias nor retain any `Ref` the method's *other* parameters carry,
// and the borrow analysis for those is unaffected by which enum class each
// instantiation picks.
bool only_enum_kind_type_params(const ResolvedFunction& rf) {
    if (rf.type_params.empty()) {
        return false;
    }
    for (const natpy::sema::ResolvedTypeParam& tp : rf.type_params) {
        if (!natpy::sema::enum_bound_of(tp).has_value()) {
            return false;
        }
    }
    return true;
}

// A `@final` class's own, statically-dispatched instance method: no subclass
// can exist (C++ `final`) and no base declares it, so its one C++ signature
// is private and safe to give the borrowed `T*` convention. A member template
// is private in exactly the same sense -- every instantiation is reachable
// only through this one declaration -- so the enum-kind-only shape above stays
// eligible; any other type parameter keeps the whole method Owned, since an
// opaque `T` slot has no `T*` spelling for the analysis to reason about.
bool is_final_static_dispatch_method(const std::string& cls, const std::string& method, const ResolvedFunction& rf,
                                     const ResolvedInterface* iface,
                                     const std::map<std::string, ResolvedInterface>& interfaces) {
    if (rf.is_classmethod || rf.is_generator || rf.is_abstract ||
        (!rf.type_params.empty() && !only_enum_kind_type_params(rf))) {
        return false;
    }
    if (method.rfind("__", 0) == 0) {
        return false;  // dunders / synthesized accessors keep the standard convention
    }
    if (iface == nullptr) {
        return false;
    }
    auto cit = iface->classes.find(cls);
    if (cit == iface->classes.end()) {
        return false;
    }
    const ClassInterface& ci = cit->second;
    if (!ci.is_final || !ci.type_params.empty()) {
        return false;
    }
    bool declared_here = false;
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == method) {
            declared_here = true;
            break;
        }
    }
    if (!declared_here) {
        return false;  // inherited -- the declaring base owns the convention
    }
    for (const natpy::sema::ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class_iface_in(interfaces, b.id);
        std::vector<const ClassInterface*> visited;
        if (bci == nullptr || base_chain_declares(interfaces, *bci, method, visited)) {
            return false;
        }
    }
    return true;
}

// A free function (no '.' in the qualified name), a `@staticmethod` (a
// `Class.method` with no receiver), or a `@final` class's statically-
// dispatched instance method is a borrowed-parameter candidate. Overridable
// methods, classmethods and constructors carry an override set / receiver
// convention and stay Owned.
bool is_eligible_fn(const std::string& qualified_name, const ResolvedFunction& rf, const ResolvedInterface* iface,
                    const std::map<std::string, ResolvedInterface>& interfaces) {
    if (rf.is_lru_cached) return false;  // the cache key holds every argument
    const std::string::size_type dot = qualified_name.rfind('.');
    if (dot == std::string::npos || rf.is_static) {
        return true;
    }
    return is_final_static_dispatch_method(qualified_name.substr(0, dot), qualified_name.substr(dot + 1), rf, iface,
                                           interfaces);
}

// A mutable ResolvedFunction* for a "free_fn" / "Class.method" qualified name.
ResolvedFunction* find_resolved_function_mut(ResolvedInterface& iface, const std::string& qualified_name) {
    const std::string::size_type dot = qualified_name.rfind('.');
    if (dot == std::string::npos) {
        auto it = iface.functions.find(qualified_name);
        return it == iface.functions.end() ? nullptr : &it->second;
    }
    auto cit = iface.classes.find(qualified_name.substr(0, dot));
    if (cit == iface.classes.end()) {
        return nullptr;
    }
    const std::string method = qualified_name.substr(dot + 1);
    for (ResolvedFunction& m : cit->second.methods) {
        if (m.name == method) {
            return &m;
        }
    }
    return nullptr;
}

// Collect, per parameter name, the (callee key, slot) pairs a bare-Name
// argument of that name flows into -- from resolved free-function Call nodes.
void collect_callarg_flows(const TypedNode& tn,
                           const std::unordered_map<std::string, size_t>& param_slot,
                           std::unordered_map<std::string, std::vector<std::pair<std::string, size_t>>>& out) {
    // A closure body (a lambda, or a `functools.partial` lowered to one) runs in a frame of its own: its
    // calls are not flows of this frame's parameters, which the closure captures.
    if (tn.kind == natpy::ir::TypedNodeKind::Lambda) {
        return;
    }
    if (tn.ast != nullptr && tn.ast->kind() == "Call" && tn.annotations.callee_qualified_name.has_value() &&
        tn.annotations.call_binding.has_value()) {
        const std::string& callee = *tn.annotations.callee_qualified_name;
        const auto& in_order = tn.annotations.call_binding->args_in_param_order;
        for (size_t slot = 0; slot < in_order.size(); ++slot) {
            const AstNode* a = in_order[slot];
            if (a == nullptr || a->kind() != "Name") {
                continue;
            }
            std::optional<std::string> id = a->string_field("id");
            if (id && param_slot.count(*id) != 0) {
                out[*id].push_back({callee, slot});
            }
        }
    }
    for (const TypedNode& c : tn.children) {
        collect_callarg_flows(c, param_slot, out);
    }
}

// Collect every method taken as a bound-method *value* (`obj.method` not
// called) anywhere in the program, as `"<module>::<Class>.<method>"` -- the
// checker stamps `bound_method_qualified_name` on those Attribute nodes.
void collect_address_taken_methods(const TypedNode& tn, std::unordered_set<std::string>& out) {
    if (tn.annotations.bound_method_qualified_name.has_value()) {
        out.insert(*tn.annotations.bound_method_qualified_name);
    }
    for (const TypedNode& c : tn.children) {
        collect_address_taken_methods(c, out);
    }
}

// Every bare `Name` that is NOT a call's own callee -- a free function handed
// to `sorted(..., key=my_fn)` or stored in a variable takes the function's
// ADDRESS, and that address has one fixed C++ signature. Giving such a
// function a borrowed `T*` parameter makes it stop matching the
// `std::function<R(Ref<T>)>` slot it is passed into, so it must keep the
// standard convention. The methods counterpart above is annotation-driven;
// free functions have no such annotation, so the callee positions are
// subtracted structurally.
void collect_call_callee_nodes(const TypedNode& tn, std::unordered_set<const AstNode*>& out) {
    if (tn.ast != nullptr && tn.ast->kind() == "Call") {
        if (const AstNode* f = tn.ast->child("func")) {
            out.insert(f);
        }
    }
    for (const TypedNode& c : tn.children) {
        collect_call_callee_nodes(c, out);
    }
}

void collect_referenced_names(const TypedNode& tn, const std::unordered_set<const AstNode*>& callees,
                              std::unordered_set<std::string>& out) {
    // A typed Name is a variable (a local or module variable of the same spelling), not a function
    // reference: the checker leaves a function named as a value untyped, except an overload
    // captured into a Callable slot, which carries that slot's type.
    const AstNode* ctx = tn.ast != nullptr ? tn.ast->child("ctx") : nullptr;
    const bool is_load = ctx == nullptr || ctx->kind() == "Load";
    if (tn.ast != nullptr && tn.ast->kind() == "Name" && is_load && callees.count(tn.ast) == 0 &&
        (!tn.type.has_value() || tn.annotations.selected_overload_value.has_value())) {
        if (std::optional<std::string> id = tn.ast->string_field("id")) {
            out.insert(*id);
        }
    }
    for (const TypedNode& c : tn.children) {
        collect_referenced_names(c, callees, out);
    }
}

// ---- Phase 3b: loop cursors ------------------------------------------------

const natpy::sema::ResolvedType* typed_type(const AstNode* n,
                                            const std::unordered_map<const AstNode*, TypedNode*>& types) {
    if (n == nullptr) return nullptr;
    auto it = types.find(n);
    if (it == types.end() || it->second == nullptr || !it->second->type.has_value()) return nullptr;
    return &*it->second->type;
}

bool is_builtin_named(const natpy::sema::TypeId& id, std::initializer_list<const char*> names) {
    if (!(id.module.empty() || id.module == "builtins")) return false;
    for (const char* n : names) {
        if (id.name == n) return true;
    }
    return false;
}

// `call` is `name(...)` spelled as a bare name that the checker resolved to the builtin of that name: no local
// and no module-level function, variable, class or import rebinds it (TypedAnnotations::callee_name_rebound).
// Deciding by the spelling alone would take `from helpers import grow as len` for the builtin.
bool builtin_name_call(const AstNode* call, const char* name,
                       const std::unordered_map<const AstNode*, TypedNode*>& types) {
    if (call == nullptr || call->kind() != "Call") return false;
    const AstNode* f = call->child("func");
    if (f == nullptr || f->kind() != "Name" || f->string_field("id").value_or("") != name) return false;
    auto it = types.find(call);
    if (it == types.end() || it->second == nullptr) return false;
    // The arguments of a call with a `*spread` are not the ones its AST lists.
    const natpy::ir::TypedAnnotations& a = it->second->annotations;
    return !a.callee_name_rebound && a.expanded_args == nullptr;
}

// A value whose operators, comparisons, formatting, hashing and truth test never run user code.
// A `cython.*` numeric scalar (`cython.double`, `cython.int`, `cython.libc.stdint.uint32_t`, `cython.bint`, ...): a
// C++ arithmetic value with no handle, whose operators are the C++ builtin ones (primitives.md §1). Not a pointer,
// a libcpp container or iterator, a function or `void`.
bool is_native_numeric_id(const natpy::sema::TypeId& id) {
    if (!id.args.empty() || !natpy::sema::is_native_cpp_module(id.module)) return false;
    const natpy::sema::NativeTypeInfo* info = natpy::sema::find_native_type(id.module, id.name);
    return info != nullptr && !info->is_pointer && !info->is_libcpp_container && !info->is_libcpp_iterator &&
           !info->is_function && info->cpp_type != "void";
}

bool is_inert_value(const natpy::sema::ResolvedType& t) {
    if (t.is_none_marker) return true;
    if (t.is_type_param || t.is_generator) return false;
    // A native numeric scalar is as inert as a Python `float` -- `from cython import double as float` makes every
    // `float` of a module one.
    if (natpy::sema::is_native_cpp(t)) return !t.nullable && is_native_numeric_id(t.id);
    return is_builtin_named(t.id, {"int", "float", "bool", "str"});
}

// Set while the stdlib itself is being built (`--no-stdlib --lib-name natpy_stdlib`): its own modules are the stdlib's.
bool g_building_stdlib = false;

// The stdlib's own `array.array` (in the stdlib's build, the module being compiled).
bool is_stdlib_array_id(const natpy::sema::TypeId& id, const std::map<std::string, ResolvedInterface>& interfaces) {
    if (id.module != "array" || id.name != "array" || id.args.size() != 1) return false;
    auto mit = interfaces.find("array");
    return mit != interfaces.end() && (mit->second.from_stdlib || g_building_stdlib);
}

// The kind of a sequence a frozen region may hoist (Phase 3f): a builtin `list`, `bytes`, `bytearray`, or the
// stdlib's `array`; none for anything else (a nullable one included).
std::optional<natpy::ir::HoistKind> hoist_kind(const natpy::sema::ResolvedType* t,
                                               const std::map<std::string, ResolvedInterface>& interfaces) {
    if (t == nullptr || t->nullable || t->is_generator || t->is_type_param || t->is_native_cpp) return std::nullopt;
    if (is_builtin_named(t->id, {"list"})) return natpy::ir::HoistKind::List;
    if (is_builtin_named(t->id, {"bytes"})) return natpy::ir::HoistKind::Bytes;
    if (is_builtin_named(t->id, {"bytearray"})) return natpy::ir::HoistKind::ByteArray;
    if (is_stdlib_array_id(t->id, interfaces)) return natpy::ir::HoistKind::Array;
    return std::nullopt;
}

// Where `attr` of class `id` is declared: 1 a plain field, 2 a property (a getter call), 0 neither.
int member_kind(const std::map<std::string, ResolvedInterface>& interfaces, const natpy::sema::TypeId& id,
                const std::string& attr, int depth = 0) {
    if (depth > 16) return 0;
    const ClassInterface* ci = find_class_iface_in(interfaces, id);
    if (ci == nullptr) return 0;
    for (const natpy::sema::PropertyInfo& p : ci->properties) {
        if (p.name == attr) return 2;
    }
    for (const natpy::sema::ResolvedField& f : ci->fields) {
        if (f.name == attr) return 1;
    }
    for (const natpy::sema::ResolvedBase& b : ci->bases) {
        if (int k = member_kind(interfaces, b.id, attr, depth + 1)) return k;
    }
    return 0;
}

// The declared type of the plain field `attr` of class `id` (searching its bases); null for a property, a
// method or an unknown name.
const natpy::sema::ResolvedType* field_type(const std::map<std::string, ResolvedInterface>& interfaces,
                                            const natpy::sema::TypeId& id, const std::string& attr, int depth = 0) {
    if (depth > 16) return nullptr;
    const ClassInterface* ci = find_class_iface_in(interfaces, id);
    if (ci == nullptr) return nullptr;
    for (const natpy::sema::PropertyInfo& p : ci->properties) {
        if (p.name == attr) return nullptr;
    }
    for (const natpy::sema::ResolvedField& f : ci->fields) {
        if (f.name == attr) return &f.type;
    }
    for (const natpy::sema::ResolvedBase& b : ci->bases) {
        if (const natpy::sema::ResolvedType* t = field_type(interfaces, b.id, attr, depth + 1)) return t;
    }
    return nullptr;
}

// Releasing a value of this type can run no code a program could observe or that could touch a list: a
// builtin scalar, a builtin container of such values, or a class nothing can subclass (`@final`, a
// `@value_type`) with no `__del__`, no hand-written C++ and only such fields. Not judged by the class's own
// members alone: a subclass declared in a module that imports this one may add a `__del__` that no compilation of
// this module can see (store-effects.md §2).
bool release_safe(const natpy::sema::TypeId& id, const std::map<std::string, ResolvedInterface>& interfaces,
                  int depth = 0) {
    if (depth > 16 || id.is_type_param) return false;
    if (id.module.empty() || id.module == "builtins") {
        static const std::set<std::string> kPlain = {"int", "float", "bool", "str", "bytes", "None", "range", "slice"};
        static const std::set<std::string> kContainers = {"list", "dict", "set", "frozenset", "tuple", "_VarTuple"};
        if (kPlain.count(id.name) != 0) return true;
        if (kContainers.count(id.name) == 0) return false;
        for (const natpy::sema::TypeId& a : id.args) {
            if (!release_safe(a, interfaces, depth + 1)) return false;
        }
        return true;
    }
    const ClassInterface* ci = find_class_iface_in(interfaces, id);
    if (ci == nullptr || !(ci->is_final || ci->is_value_type) || !ci->type_params.empty() || !ci->emit_cpp.empty() ||
        !ci->cpp_includes.empty()) {
        return false;
    }
    for (const ResolvedFunction& m : ci->methods) {
        if (m.name == "__del__") return false;
    }
    for (const natpy::sema::ResolvedBase& b : ci->bases) {
        const ClassInterface* bci = find_class_iface_in(interfaces, b.id);
        if (bci == nullptr || !bci->emit_cpp.empty() || !bci->cpp_includes.empty()) return false;
        for (const ResolvedFunction& m : bci->methods) {
            if (m.name == "__del__") return false;
        }
        for (const natpy::sema::ResolvedField& f : bci->fields) {
            if (!f.type.is_native_cpp && !release_safe(f.type.id, interfaces, depth + 1)) return false;
        }
    }
    for (const natpy::sema::ResolvedField& f : ci->fields) {
        if (f.type.is_native_cpp) continue;  // a native scalar or pointer field holds no handle
        if (!release_safe(f.type.id, interfaces, depth + 1)) return false;
    }
    return true;
}

bool plain_data_id(const natpy::sema::TypeId& id, const std::map<std::string, ResolvedInterface>& interfaces,
                   int depth = 0);

// The class `ci` and its bases are plain data: a non-generic, non-enum `@value_type` with no hand-written C++, no
// user code in its construction or destruction (`__init__`, `__post_init__`, `__new__`, `__del__`) and only plain
// data fields.
bool plain_data_class(const ClassInterface& ci, const std::map<std::string, ResolvedInterface>& interfaces,
                      int depth) {
    if (depth > 16 || !ci.is_value_type || ci.enum_kind != natpy::sema::EnumKind::None || !ci.type_params.empty() ||
        !ci.emit_cpp.empty() || !ci.cpp_includes.empty() || ci.is_interface || ci.is_protocol) {
        return false;
    }
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__init__" || m.name == "__post_init__" || m.name == "__new__" || m.name == "__del__") {
            return false;
        }
    }
    for (const natpy::sema::ResolvedField& f : ci.fields) {
        if (f.type.is_generator || (f.type.is_native_cpp && !is_native_numeric_id(f.type.id)) ||
            !plain_data_id(f.type.id, interfaces, depth + 1)) {
            return false;
        }
    }
    for (const natpy::sema::ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class_iface_in(interfaces, b.id);
        if (bci == nullptr || !plain_data_class(*bci, interfaces, depth + 1)) return false;
    }
    return true;
}

// Plain data (refcount-elision.md Phase 3c, element stores): a value that holds no handle, nothing with a
// destructor and nothing a store could release -- `int`/`float`/`bool`, a fixed `tuple` of plain data, or a
// plain_data_class `@value_type`. A `| None` of one is a `std::optional` of it, plain data too. Overwriting a list
// slot of such a type copies bytes into the slot: it releases nothing and never reallocates the list's storage.
bool plain_data_id(const natpy::sema::TypeId& id, const std::map<std::string, ResolvedInterface>& interfaces,
                   int depth) {
    if (depth > 16 || id.is_type_param) return false;
    if (is_native_numeric_id(id)) return true;
    if (id.module.empty() || id.module == "builtins") {
        if (id.name == "int" || id.name == "float" || id.name == "bool") return true;
        if (id.name != "tuple" || id.args.empty()) return false;
        for (const natpy::sema::TypeId& a : id.args) {
            if (!plain_data_id(a, interfaces, depth + 1)) return false;
        }
        return true;
    }
    const ClassInterface* ci = find_class_iface_in(interfaces, id);
    return ci != nullptr && plain_data_class(*ci, interfaces, depth);
}

bool plain_data_type(const natpy::sema::ResolvedType* t, const std::map<std::string, ResolvedInterface>& interfaces) {
    return t != nullptr && !t->is_generator && (!t->is_native_cpp || is_native_numeric_id(t->id)) &&
           plain_data_id(t->id, interfaces);
}

// The number of dataclass fields a plain_data_class constructor takes, its bases' first (-1 when unknown).
int plain_data_field_count(const ClassInterface& ci, const std::map<std::string, ResolvedInterface>& interfaces,
                           int depth = 0) {
    if (depth > 16) return -1;
    int n = 0;
    for (const natpy::sema::ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class_iface_in(interfaces, b.id);
        if (bci == nullptr) return -1;
        int k = plain_data_field_count(*bci, interfaces, depth + 1);
        if (k < 0) return -1;
        n += k;
    }
    return n + static_cast<int>(ci.fields.size());
}

// Whether a loop body provably never removes an element from any list nor runs user code that
// could (a dunder, a property getter, an opaque call, a `__del__` triggered by dropping a handle)
// -- the condition for reading a list element through a bare `T*` for the whole iteration. A
// conservative allowlist: anything it does not recognise fails.
struct LoopBodyScan {
    const std::unordered_map<const AstNode*, TypedNode*>& types;
    const std::map<std::string, ResolvedInterface>& interfaces;
    std::string source;
    bool ok = true;
    // Every release is judged by release_safe: a store whose old value may be released must hold a type nothing can
    // subclass with a `__del__`, unless `fresh` says the store releases nothing inside the loop (a local declared
    // afresh there from an element its list keeps alive, a cursor copy into a deferred-ownership local).
    std::function<bool(const AstNode* target, const AstNode* value)> fresh;
    // Phase 3c regions only: an element store `L[k] = v` this accepts (a plain_data element, an int index) leaves
    // every list's storage and length as they were and releases nothing, and the region may keep it. Unset, any
    // subscript store fails the scan. With it set the scan also accepts plain_data_ctor calls.
    std::function<bool(const AstNode* subscript)> elem_store;
    // Phase 3g: a call of a user function proven loop-safe (ResolvedFunction::loop_safe) with inert or plain data
    // arguments changes no list, stores no field and releases nothing that could. Unset, any user call fails.
    std::function<bool(const AstNode* call)> safe_call;
    // Phase 3h: a nested comprehension over builtin containers is scanned too. Unset, any fails the scan: it lowers to
    // a closure, which no region may hold.
    bool comprehensions = false;
    // Phases 3b and 3h, whose scan answers for one container only, the one the loop reads: an `append` to a list, or a
    // store into a dict whose old value releases nothing observable, passes when this says that one is another.
    std::function<bool(const AstNode* container)> other;
    // The attribute names the scanned code stores (`x.f = v`, `x.f op= v`): a field chain the region hoists must
    // name none of them.
    std::set<std::string> stored_attrs;

    // `C(a, b, ...)`: the synthesized constructor of a plain_data class with every field passed positionally (so no
    // field default is evaluated): it builds a value out of its arguments and runs no user code.
    bool plain_data_ctor(const AstNode* call) {
        auto it = types.find(call);
        if (it == types.end() || it->second == nullptr || !it->second->type.has_value()) return false;
        const TypedAnnotations& a = it->second->annotations;
        if (!a.callee.has_value() || a.callee->kind != natpy::ir::CalleeRef::Kind::SynthesizedDataclassCtor) {
            return false;
        }
        const natpy::sema::ResolvedType& rt = *it->second->type;
        if (rt.nullable || !plain_data_type(&rt, interfaces)) return false;
        const ClassInterface* ci = find_class_iface_in(interfaces, rt.id);
        if (ci == nullptr) return false;
        for (const natpy::frontend::AstValue& v : call->list("args")) {
            if (!v.is_node() || v.as_node().kind() == "Starred") return false;
        }
        return plain_data_field_count(*ci, interfaces) == static_cast<int>(call->list("args").size());
    }

    // `cython.pointer[T]` to a native number or a plain data `@value_type` (refcount-elision.md Phase 3f).
    bool plain_pointer(const natpy::sema::ResolvedType* t) const {
        if (t == nullptr || t->nullable || t->id.module != "cython" || t->id.name != "pointer" || t->id.args.size() != 1) {
            return false;
        }
        return is_native_numeric_id(t->id.args[0]) || plain_data_id(t->id.args[0], interfaces);
    }
    bool inert(const AstNode* n) {
        const natpy::sema::ResolvedType* t = typed_type(n, types);
        return t != nullptr && is_inert_value(*t);
    }
    static bool is_inert_value_ptr(const natpy::sema::ResolvedType* t) { return t != nullptr && is_inert_value(*t); }
    // The call resolves to one of the stdlib `math` module's numeric functions.
    bool is_inert_math_call(const AstNode* call) {
        static const std::set<std::string> kMath = {
            "sqrt", "cbrt", "sin",  "cos",   "tan",   "asin",     "acos",     "atan",     "atan2", "sinh",
            "cosh", "tanh", "asinh", "acosh", "atanh", "exp",     "exp2",     "expm1",    "log",   "log2",
            "log10", "log1p", "fabs", "floor", "ceil", "trunc",   "copysign", "hypot",    "pow",   "fmod",
            "radians", "degrees", "isnan", "isinf", "isfinite", "erf", "erfc", "fma", "remainder", "ldexp"};
        auto it = types.find(call);
        if (it == types.end() || it->second == nullptr) return false;
        const TypedAnnotations& a = it->second->annotations;
        std::string key = a.callee.has_value() ? a.callee->key : a.callee_qualified_name.value_or("");
        if (key.rfind("math::", 0) != 0) return false;
        // The stdlib's `math`, by origin: a project's own `math.py` shadows it under the same name, and its `sqrt`
        // may do anything.
        auto mit = interfaces.find("math");
        if (mit == interfaces.end() || !mit->second.from_stdlib) return false;
        std::string name = natpy::sema::split_overload_body_key(key.substr(6)).first;
        return kMath.count(name) != 0;
    }
    // `x in c` / `x not in c` over a builtin container of inert items: it hashes and compares inert values.
    bool inert_membership(const AstNode* compare) {
        const std::vector<natpy::frontend::AstValue>& ops = compare->list("ops");
        const std::vector<natpy::frontend::AstValue>& rights = compare->list("comparators");
        if (ops.size() != 1 || rights.size() != 1 || !ops[0].is_node() || !rights[0].is_node()) return false;
        if (ops[0].as_node().kind() != "In" && ops[0].as_node().kind() != "NotIn") return false;
        const natpy::sema::ResolvedType* ct = typed_type(&rights[0].as_node(), types);
        return ct != nullptr && !ct->nullable && !ct->is_generator && !ct->id.args.empty() &&
               is_builtin_named(ct->id, {"list", "_VarTuple", "set", "frozenset", "dict"}) &&
               is_builtin_named(ct->id.args[0], {"int", "float", "bool", "str"}) && inert(compare->child("left"));
    }
    // `d.items()`, `d.keys()` or `d.values()` of a builtin `dict`.
    bool dict_view_call(const AstNode* call) {
        const AstNode* f = call == nullptr || call->kind() != "Call" ? nullptr : call->child("func");
        if (f == nullptr || f->kind() != "Attribute" || !call->list("args").empty() || !call->list("keywords").empty()) {
            return false;
        }
        const std::string attr = f->string_field("attr").value_or("");
        const natpy::sema::ResolvedType* rt = typed_type(f->child("value"), types);
        return (attr == "items" || attr == "keys" || attr == "values") && rt != nullptr && !rt->nullable &&
               is_builtin_named(rt->id, {"dict"});
    }
    // What a `for` clause iterates: reading it to the end runs no user code.
    void iterable(const AstNode* it) {
        if (it == nullptr) {
            ok = false;
            return;
        }
        if (dict_view_call(it)) return expr(it->child("func")->child("value"));
        const natpy::sema::ResolvedType* t = typed_type(it, types);
        const bool range = builtin_name_call(it, "range", types);
        if (!range && (t == nullptr || t->nullable || t->is_generator ||
                       !is_builtin_named(t->id, {"list", "_VarTuple", "tuple", "str", "set", "frozenset", "dict"}))) {
            ok = false;
        }
        expr(it);
    }
    // What clause `at` of a comprehension runs for each of its items: its conditions, the later clauses, the element.
    void comprehension_from(const AstNode* comp, size_t at) {
        const std::vector<natpy::frontend::AstValue>& gens = comp->list("generators");
        for (size_t i = at; i < gens.size() && ok; ++i) {
            if (!gens[i].is_node()) continue;
            const AstNode& g = gens[i].as_node();
            if (i > at) iterable(g.child("iter"));
            for (const natpy::frontend::AstValue& c : g.list("ifs")) {
                if (c.is_node() && !inert(&c.as_node())) ok = false;
            }
            exprs(g.list("ifs"));
        }
        // A set or a dict hashes its keys, and a dict drops the value an equal key had.
        if (comp->kind() == "DictComp") {
            if (!inert(comp->child("key")) || !strict_droppable(typed_type(comp->child("value"), types))) ok = false;
            expr(comp->child("key"));
            expr(comp->child("value"));
        } else {
            if (comp->kind() == "SetComp" && !inert(comp->child("elt"))) ok = false;
            expr(comp->child("elt"));
        }
    }
    // `any`, `all`, `sum`, `min` or `max` over one comprehension of inert elements.
    bool inert_fold(const AstNode* call, const std::string& name) {
        static const std::set<std::string> kFolds = {"any", "all", "sum", "min", "max"};
        const std::vector<natpy::frontend::AstValue>& args = call->list("args");
        if (!comprehensions || kFolds.count(name) == 0 || args.size() != 1 || !args[0].is_node()) return false;
        const std::string& k = args[0].as_node().kind();
        return (k == "GeneratorExp" || k == "ListComp") && inert(args[0].as_node().child("elt"));
    }
    void exprs(const std::vector<natpy::frontend::AstValue>& l) {
        for (const natpy::frontend::AstValue& v : l) {
            if (v.is_node()) expr(&v.as_node());
        }
    }

    void expr(const AstNode* e) {
        if (!ok || e == nullptr) return;
        const std::string& k = e->kind();
        if (k == "Constant" || k == "Name") return;
        if (k == "Attribute") {
            expr(e->child("value"));
            const natpy::sema::ResolvedType* bt = typed_type(e->child("value"), types);
            if (bt == nullptr || member_kind(interfaces, bt->id, e->string_field("attr").value_or("")) != 1) {
                ok = false;
            }
            return;
        }
        if (k == "BinOp") {
            if (!inert(e->child("left")) || !inert(e->child("right"))) ok = false;
            expr(e->child("left"));
            expr(e->child("right"));
            return;
        }
        if (k == "UnaryOp") {
            if (!inert(e->child("operand"))) ok = false;
            expr(e->child("operand"));
            return;
        }
        if (k == "BoolOp") {
            for (const natpy::frontend::AstValue& v : e->list("values")) {
                if (v.is_node() && !inert(&v.as_node())) ok = false;
            }
            exprs(e->list("values"));
            return;
        }
        if (k == "Compare") {
            bool identity_only = true;
            for (const natpy::frontend::AstValue& op : e->list("ops")) {
                if (op.is_node() && op.as_node().kind() != "Is" && op.as_node().kind() != "IsNot") identity_only = false;
            }
            if (!identity_only && !inert_membership(e)) {
                if (!inert(e->child("left"))) ok = false;
                for (const natpy::frontend::AstValue& v : e->list("comparators")) {
                    if (v.is_node() && !inert(&v.as_node())) ok = false;
                }
            }
            expr(e->child("left"));
            exprs(e->list("comparators"));
            return;
        }
        if (k == "IfExp") {
            if (!inert(e->child("test"))) ok = false;
            expr(e->child("test"));
            expr(e->child("body"));
            expr(e->child("orelse"));
            return;
        }
        if (k == "Subscript") {
            const natpy::sema::ResolvedType* bt = typed_type(e->child("value"), types);
            const AstNode* key = e->child("slice");
            bool sequence = bt != nullptr && (is_builtin_named(bt->id, {"list", "_VarTuple", "tuple", "str", "bytes",
                                                                         "bytearray"}) ||
                                              is_stdlib_array_id(bt->id, interfaces));
            bool dict_inert_key = bt != nullptr && is_builtin_named(bt->id, {"dict"}) && key != nullptr && inert(key);
            if (!sequence && !dict_inert_key && !plain_pointer(bt)) ok = false;
            expr(e->child("value"));
            expr(key);
            return;
        }
        if (k == "Slice") {
            expr(e->child("lower"));
            expr(e->child("upper"));
            expr(e->child("step"));
            return;
        }
        if (k == "Call") {
            if (!e->list("keywords").empty()) {
                ok = false;
                return;
            }
            const AstNode* f = e->child("func");
            const std::vector<natpy::frontend::AstValue>& args = e->list("args");
            auto call_it = types.find(e);
            const bool name_is_builtin =
                call_it != types.end() && call_it->second != nullptr && !call_it->second->annotations.callee_name_rebound;
            if (f != nullptr && f->kind() == "Name" && typed_type(f, types) == nullptr && name_is_builtin) {
                static const std::set<std::string> kInertBuiltins = {"abs", "min", "max", "int", "float",
                                                                     "bool", "str", "round", "range", "print"};
                const std::string name = f->string_field("id").value_or("");
                if (name == "len" && args.size() == 1 && args[0].is_node()) {
                    const natpy::sema::ResolvedType* at = typed_type(&args[0].as_node(), types);
                    if (at == nullptr || !(is_builtin_named(at->id, {"list", "_VarTuple", "tuple", "str", "dict", "set",
                                                                      "bytes", "bytearray"}) ||
                                           is_stdlib_array_id(at->id, interfaces))) {
                        ok = false;
                    }
                    exprs(args);
                    return;
                }
                if (name == "isinstance" && args.size() == 2 && args[0].is_node()) {
                    expr(&args[0].as_node());
                    return;
                }
                if (inert_fold(e, name)) {
                    exprs(args);
                    return;
                }
                if (kInertBuiltins.count(name) != 0) {
                    for (const natpy::frontend::AstValue& a : args) {
                        if (a.is_node() && !inert(&a.as_node())) ok = false;
                    }
                    exprs(args);
                    return;
                }
            }
            if (f != nullptr && f->kind() == "Attribute") {
                const natpy::sema::ResolvedType* rt = typed_type(f->child("value"), types);
                if (other && rt != nullptr && !rt->nullable && args.size() == 1 && args[0].is_node() &&
                    args[0].as_node().kind() != "Starred") {
                    const std::string attr = f->string_field("attr").value_or("");
                    if ((attr == "append" && is_builtin_named(rt->id, {"list"}) && other(f->child("value"))) ||
                        (attr == "add" && is_builtin_named(rt->id, {"set"}) && inert(&args[0].as_node()))) {
                        expr(f->child("value"));
                        exprs(args);
                        return;
                    }
                }
                const bool dict_get = rt != nullptr && !rt->nullable && is_builtin_named(rt->id, {"dict"}) &&
                                      f->string_field("attr").value_or("") == "get" && inert(e);
                if (dict_get || (rt != nullptr && is_builtin_named(rt->id, {"str"}))) {
                    for (const natpy::frontend::AstValue& a : args) {
                        if (a.is_node() && !inert(&a.as_node())) ok = false;
                    }
                    expr(f->child("value"));
                    exprs(args);
                    return;
                }
            }
            // A numeric function of the stdlib's `math` (`math.sqrt(d2)`, `from math import sqrt`) over
            // inert arguments: it reads its numbers and returns one, with no handle, field or list in reach.
            if (is_inert_math_call(e)) {
                for (const natpy::frontend::AstValue& a : args) {
                    if (a.is_node() && !inert(&a.as_node())) ok = false;
                }
                exprs(args);
                return;
            }
            // Inside a region that may store plain data elements: building one (`Body(x, y, vx)`) out of inert or
            // plain data values (a nested value, a tuple of numbers).
            if (elem_store && plain_data_ctor(e)) {
                for (const natpy::frontend::AstValue& a : args) {
                    if (a.is_node() && !inert(&a.as_node()) && !plain_data_type(typed_type(&a.as_node(), types), interfaces)) {
                        ok = false;
                    }
                }
                exprs(args);
                return;
            }
            // A loop-safe user function (Phase 3g) over inert or plain data arguments; a method's receiver is only
            // read.
            if (safe_call && safe_call(e)) {
                for (const natpy::frontend::AstValue& a : args) {
                    if (a.is_node() && (a.as_node().kind() == "Starred" ||
                                        (!inert(&a.as_node()) &&
                                         !plain_data_type(typed_type(&a.as_node(), types), interfaces)))) {
                        ok = false;
                    }
                }
                if (f != nullptr && f->kind() == "Attribute") expr(f->child("value"));
                exprs(args);
                return;
            }
            ok = false;
            return;
        }
        if (comprehensions && (k == "ListComp" || k == "SetComp" || k == "DictComp" || k == "GeneratorExp")) {
            const std::vector<natpy::frontend::AstValue>& gens = e->list("generators");
            if (!gens.empty() && gens[0].is_node()) iterable(gens[0].as_node().child("iter"));
            comprehension_from(e, 0);
            return;
        }
        if (k == "JoinedStr") {
            exprs(e->list("values"));
            return;
        }
        if (k == "FormattedValue") {
            if (!inert(e->child("value"))) ok = false;
            expr(e->child("value"));
            expr(e->child("format_spec"));
            return;
        }
        if (k == "List" || k == "Tuple" || k == "Set") {
            for (const natpy::frontend::AstValue& v : e->list("elts")) {
                if (v.is_node() && v.as_node().kind() == "Starred") ok = false;
            }
            exprs(e->list("elts"));
            return;
        }
        ok = false;
    }

    // `d[k]` of another builtin `dict`, hashed by an inert key, whose values release nothing observable.
    bool dict_slot(const AstNode* subscript) {
        const natpy::sema::ResolvedType* dt = typed_type(subscript->child("value"), types);
        return other && dt != nullptr && !dt->nullable && is_builtin_named(dt->id, {"dict"}) && dt->id.args.size() == 2 &&
               other(subscript->child("value")) &&
               release_safe(dt->id.args[1], interfaces) && inert(subscript->child("slice"));
    }

    bool strict_droppable(const natpy::sema::ResolvedType* t) {
        return t != nullptr && (is_inert_value(*t) || (!t->is_native_cpp && release_safe(t->id, interfaces)));
    }

    void target(const AstNode* t, const AstNode* value) {
        if (!ok || t == nullptr) return;
        const natpy::sema::ResolvedType* vt = typed_type(value, types);
        if (t->kind() == "Name") {
            if (t->string_field("id").value_or("") == source) ok = false;
            if (!(is_inert_value_ptr(vt) && is_inert_value_ptr(typed_type(t, types))) &&
                !(strict_droppable(vt) && (typed_type(t, types) == nullptr || strict_droppable(typed_type(t, types)))) &&
                !(fresh && fresh(t, value))) {
                ok = false;
            }
            return;
        }
        if (t->kind() == "Attribute") {
            stored_attrs.insert(t->string_field("attr").value_or(""));
            expr(t->child("value"));
            const natpy::sema::ResolvedType* bt = typed_type(t->child("value"), types);
            // The value released is the field's old one, whose dynamic class is any subclass of the declared type.
            if (bt == nullptr || member_kind(interfaces, bt->id, t->string_field("attr").value_or("")) != 1 ||
                !strict_droppable(field_type(interfaces, bt->id, t->string_field("attr").value_or("")))) {
                ok = false;
            }
            return;
        }
        if (t->kind() == "Subscript" && plain_pointer(typed_type(t->child("value"), types))) {
            // A raw `cython.pointer[T]` slot of plain data: written in place, nothing released, no list touched
            // (aliasing a list's storage through one is the program's own business, as in C++).
            expr(t->child("value"));
            expr(t->child("slice"));
            return;
        }
        if (t->kind() == "Subscript" && elem_store && elem_store(t)) {
            // A plain data element overwritten in place: nothing released, no reallocation (Phase 3c).
            expr(t->child("value"));
            expr(t->child("slice"));
            return;
        }
        if (t->kind() == "Subscript" && dict_slot(t) && strict_droppable(vt)) {
            expr(t->child("value"));
            expr(t->child("slice"));
            return;
        }
        ok = false;  // a subscript store may overwrite (and free) a list element
    }

    void stmts(const std::vector<natpy::frontend::AstValue>& l) {
        for (const natpy::frontend::AstValue& v : l) {
            if (v.is_node()) stmt(v.as_node());
        }
    }

    void stmt(const AstNode& s) {
        if (!ok) return;
        const std::string& k = s.kind();
        if (k == "Expr") {
            expr(s.child("value"));
        } else if (k == "Assign") {
            expr(s.child("value"));
            for (const natpy::frontend::AstValue& t : s.list("targets")) {
                if (t.is_node()) target(&t.as_node(), s.child("value"));
            }
        } else if (k == "AnnAssign") {
            if (s.child("value") == nullptr) return;
            expr(s.child("value"));
            target(s.child("target"), s.child("value"));
        } else if (k == "AugAssign") {
            const AstNode* t = s.child("target");
            if (t != nullptr && t->kind() == "Attribute" && inert(s.child("value"))) {
                // `b.vx += dx * m` on a plain field whose own type is inert: the operator is a builtin one
                // and the value it replaces has nothing to release.
                stored_attrs.insert(t->string_field("attr").value_or(""));
                expr(t->child("value"));
                const natpy::sema::ResolvedType* bt = typed_type(t->child("value"), types);
                const natpy::sema::ResolvedType* ft =
                    bt == nullptr ? nullptr : field_type(interfaces, bt->id, t->string_field("attr").value_or(""));
                if (ft == nullptr || !is_inert_value(*ft)) ok = false;
                expr(s.child("value"));
                return;
            }
            if (t != nullptr && t->kind() == "Subscript" && dict_slot(t) && inert(t) && inert(s.child("value"))) {
                expr(t->child("value"));
                expr(t->child("slice"));
                expr(s.child("value"));
                return;
            }
            // A target of any other type may have an in-place dunder, which changes the object itself: `ys *= 2` and
            // `ys += "ab"` grow the list `ys` names, a user's `__iadd__` runs whatever it likes.
            if (t == nullptr || t->kind() != "Name" || t->string_field("id").value_or("") == source || !inert(t) ||
                !inert(s.child("value"))) {
                ok = false;
                return;
            }
            expr(s.child("value"));
        } else if (k == "If" || k == "While") {
            if (!inert(s.child("test"))) ok = false;
            expr(s.child("test"));
            stmts(s.list("body"));
            stmts(s.list("orelse"));
        } else if (k == "For") {
            const AstNode* it = s.child("iter");
            const natpy::sema::ResolvedType* itt = typed_type(it, types);
            bool builtin_iter = it != nullptr && it->kind() == "Name" && itt != nullptr && !itt->is_generator &&
                                is_builtin_named(itt->id, {"list", "_VarTuple", "tuple", "str"});
            bool range_call = builtin_name_call(it, "range", types);
            if (!builtin_iter && !range_call && other && it != nullptr && itt != nullptr && !itt->is_generator &&
                !itt->nullable && is_builtin_named(itt->id, {"list", "_VarTuple", "tuple", "str"}) && strict_droppable(itt)) {
                // The loop drops the iterated value when it ends.
                builtin_iter = true;
                expr(it);
            }
            const AstNode* tgt = s.child("target");
            if ((!builtin_iter && !range_call) || tgt == nullptr || tgt->kind() != "Name" ||
                tgt->string_field("id").value_or("") == source) {
                ok = false;
                return;
            }
            // Each iteration rebinds the target, releasing its previous value.
            if (!range_call) {
                const natpy::sema::ResolvedType* tt = typed_type(tgt, types);
                if (!strict_droppable(tt) && !(fresh && fresh(tgt, it))) {
                    ok = false;
                    return;
                }
            }
            if (range_call) expr(it);
            stmts(s.list("body"));
            stmts(s.list("orelse"));
        } else if (k == "Break" || k == "Continue" || k == "Pass") {
        } else if (k == "Return") {
            expr(s.child("value"));
        } else if (k == "Try") {
            stmts(s.list("body"));
            for (const natpy::frontend::AstValue& h : s.list("handlers")) {
                if (h.is_node()) stmts(h.as_node().list("body"));
            }
            stmts(s.list("orelse"));
            stmts(s.list("finalbody"));
        } else {
            ok = false;
        }
    }
};

void collect_ast_nodes(const AstNode& n, std::unordered_set<const AstNode*>& out) {
    out.insert(&n);
    for (const auto& field : n.fields()) {
        const natpy::frontend::AstValue& value = field.second;
        if (value.is_node()) {
            collect_ast_nodes(value.as_node(), out);
        } else if (value.is_list()) {
            for (const natpy::frontend::AstValue& v : value.as_list()) {
                if (v.is_node()) collect_ast_nodes(v.as_node(), out);
            }
        }
    }
}

struct CursorCopy {
    std::string target;
    TypedNode* stmt = nullptr;
};

// Every `X = var` assignment under `n` (a single bare-Name target), keyed by its RHS Name node.
void collect_cursor_copies(TypedNode& n, const std::string& var,
                           std::unordered_map<const AstNode*, CursorCopy>& out) {
    if (n.kind == natpy::ir::TypedNodeKind::Assign && n.ast != nullptr) {
        const std::vector<natpy::frontend::AstValue>& targets = n.ast->list("targets");
        const AstNode* value = n.ast->child("value");
        if (targets.size() == 1 && targets[0].is_node() && targets[0].as_node().kind() == "Name" && value != nullptr &&
            value->kind() == "Name" && value->string_field("id").value_or("") == var) {
            out[value] = CursorCopy{targets[0].as_node().string_field("id").value_or(""), &n};
        }
    }
    for (TypedNode& c : n.children) collect_cursor_copies(c, var, out);
}

// `x` may hold a raw shadow of the cursor for the whole loop and be re-owned once after it: a
// reference local (not a parameter) already bound before the loop, never read inside it, written
// there only by cursor copies. Its previous value is released after the loop.
bool deferrable_local(const std::string& x, const std::string& var, const FunctionCfg& cfg,
                      const std::unordered_map<const AstNode*, TypedNode*>& types,
                      const std::unordered_set<const AstNode*>& body_nodes,
                      const std::unordered_map<const AstNode*, CursorCopy>& copies, int loop_line) {
    if (x == var || std::find(cfg.ref_param_names.begin(), cfg.ref_param_names.end(), x) != cfg.ref_param_names.end()) {
        return false;
    }
    std::unordered_set<const AstNode*> copy_targets;
    for (const auto& [rhs, copy] : copies) {
        (void)rhs;
        if (copy.target == x && copy.stmt->ast != nullptr) copy_targets.insert(&copy.stmt->ast->list("targets")[0].as_node());
    }
    const natpy::sema::ResolvedType* x_type = nullptr;
    bool bound_before = false;
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.var != x) continue;
            const bool in_body = e.site != nullptr && body_nodes.count(e.site) != 0;
            if (e.kind == Event::Kind::Read) {
                if (in_body) return false;
                if (x_type == nullptr) x_type = typed_type(e.site, types);
            } else if (in_body) {
                if (copy_targets.count(e.site) == 0) return false;
            } else if (e.site != nullptr && e.site->span().line.value_or(loop_line) < loop_line) {
                bound_before = true;  // declared before the loop in the emitted C++
            }
        }
    }
    return bound_before && x_type != nullptr && is_borrowable_ref_type(*x_type);
}

// The target of the list loop `tn` may read the element in place (a cursor), the body scan aside: bound
// nowhere else, read only through `->` in the body (or copied into `deferred` locals, re-owned after the
// loop), never after it. Collects those locals into `deferred`.
bool loop_cursor_shape(TypedNode& tn, const FunctionCfg& cfg, const SsaResult& ssa, const EscapeResult& esc,
                       const std::unordered_map<const AstNode*, TypedNode*>& types,
                       const std::unordered_set<std::string>& narrowed,
                       std::set<std::string>& deferred) {
    TypedNode& target = tn.children[1];
    const AstNode* tgt_ast = tn.ast->child("target");
    if (tgt_ast == nullptr || tgt_ast->kind() != "Name" || !target.type.has_value() || target.type->nullable ||
        !is_borrowable_ref_type(*target.type)) {
        return false;
    }
    const std::string var = tgt_ast->string_field("id").value_or("");
    if (var.empty() || narrowed.count(var) != 0) return false;

    std::unordered_set<const AstNode*> body_nodes;
    for (const natpy::frontend::AstValue& v : tn.ast->list("body")) {
        if (v.is_node()) collect_ast_nodes(v.as_node(), body_nodes);
    }
    // `X = var` statements in the body: the one way the cursor may leave it (deferred ownership).
    std::unordered_map<const AstNode*, CursorCopy> copies;  // RHS Name node -> the copy
    collect_cursor_copies(tn.children[2], var, copies);

    const Event* loop_def = nullptr;
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.var != var) continue;
            if (e.kind == Event::Kind::Def) {
                if (e.site != tgt_ast || loop_def != nullptr) return false;  // bound anywhere else
                loop_def = &e;
            } else if (body_nodes.count(e.site) == 0) {
                return false;  // a use outside this loop's body
            } else if (e.role == ReadRole::AssignRHS && copies.count(e.site) != 0) {
                deferred.insert(copies[e.site].target);
            } else if (!is_deref_only_role(e.role)) {
                return false;  // a non-`->` use
            }
        }
    }
    if (loop_def == nullptr) return false;
    for (const std::string& x : deferred) {
        if (!deferrable_local(x, var, cfg, types, body_nodes, copies, tn.ast->span().line.value_or(0)) ||
            !tn.ast->list("orelse").empty()) {
            return false;
        }
    }
    auto dit = ssa.def_value_id.find(loop_def);
    // Escaping only into deferred locals is fine: those are re-owned right after the loop.
    if (dit == ssa.def_value_id.end() || (esc.escapes(dit->second) && deferred.empty())) return false;
    return true;
}

// loop_cursor_shape, with `deferred` left empty unless the target is a cursor candidate.
bool loop_cursor_candidate(TypedNode& tn, const FunctionCfg& cfg, const SsaResult& ssa, const EscapeResult& esc,
                           const std::unordered_map<const AstNode*, TypedNode*>& types,
                           const std::unordered_set<std::string>& narrowed, std::set<std::string>& deferred) {
    deferred.clear();
    if (loop_cursor_shape(tn, cfg, ssa, esc, types, narrowed, deferred)) return true;
    deferred.clear();
    return false;
}

// Two container types no object can have at once: a list and a dict, or two with an element type of theirs mapped to
// different C++ types.
bool distinct_containers(const natpy::sema::TypeId& a, const natpy::sema::TypeId& b) {
    if (a.name != b.name) return true;
    // Types an alias or an erased enum could spell twice are left out.
    auto plain = [](const natpy::sema::TypeId& t) {
        return !t.is_type_param && is_builtin_named(t, {"int", "float", "bool", "str", "list", "dict", "set", "tuple"});
    };
    for (size_t i = 0; i < a.args.size() && i < b.args.size(); ++i) {
        if (plain(a.args[i]) && plain(b.args[i]) && a.args[i].name != b.args[i].name) return true;
    }
    return false;
}

// How a frozen loop's scan may exempt a binding from the strict release rule (FrozenRegions below): `fresh`
// is FrozenRegions::fresh_binding for the loop, `fresh_target` says a loop target is declared afresh inside
// the loop body in the emitted C++ (bound by this statement alone, not pre-declared, not a parameter).
struct FreshBindings {
    std::function<bool(const AstNode* target, const AstNode* value, TypedNode& loop)> fresh;
    std::function<bool(const AstNode* target)> fresh_target;
    // The local names a container this function built and no other name, slot or function can reach.
    std::function<bool(const std::string& name)> unaliased;

    // The builtin container `c` is not the one of type `read` the loop reads (from the local `source`, if any).
    bool other_container(const AstNode* c, const std::string& source, const natpy::sema::TypeId& read,
                         const std::unordered_map<const AstNode*, TypedNode*>& types) const {
        const natpy::sema::ResolvedType* t = typed_type(c, types);
        if (t == nullptr) return false;
        if (distinct_containers(t->id, read)) return true;
        const std::string name = c->kind() == "Name" ? c->string_field("id").value_or("") : "";
        return !name.empty() && name != source && unaliased && unaliased(name);
    }
};

bool mentions_name(const AstNode& n, const std::string& name) {
    if (n.kind() == "Name" && n.string_field("id").value_or("") == name) return true;
    for (const auto& field : n.fields()) {
        const natpy::frontend::AstValue& value = field.second;
        if (value.is_node() && mentions_name(value.as_node(), name)) return true;
        if (!value.is_list()) continue;
        for (const natpy::frontend::AstValue& v : value.as_list()) {
            if (v.is_node() && mentions_name(v.as_node(), name)) return true;
        }
    }
    return false;
}

// Whether every use of the local `name` under `n`, whose parent is `parent`, leaves the container it names without
// another one: a method call, a subscript, an iteration, a `return`, an argument of a builtin that only reads it.
bool only_unaliasing_uses(const AstNode& n, const AstNode* parent, const std::string& name,
                          const std::unordered_map<const AstNode*, TypedNode*>& types) {
    const std::string& k = n.kind();
    if (k == "Name" && n.string_field("id").value_or("") == name) {
        const AstNode* ctx = n.child("ctx");
        if (ctx != nullptr && ctx->kind() != "Load") return true;
        if (parent == nullptr) return false;
        const std::string& p = parent->kind();
        if (p == "Return" || p == "Compare") return true;
        if (p == "Subscript") return parent->child("value") == &n;
        if (p == "For" || p == "comprehension") return parent->child("iter") == &n;
        if (p != "Call") return false;
        const AstNode* f = parent->child("func");
        if (f != nullptr && f->kind() == "Attribute" && f->string_field("attr").value_or("") == "join") {
            const natpy::sema::ResolvedType* rt = typed_type(f->child("value"), types);
            return rt != nullptr && is_builtin_named(rt->id, {"str"});
        }
        for (const char* reader : {"len", "sum", "sorted", "min", "max", "any", "all", "str", "repr", "print"}) {
            if (builtin_name_call(parent, reader, types)) return true;
        }
        return false;
    }
    const AstNode* receiver = k == "Attribute" ? n.child("value") : nullptr;
    if (receiver != nullptr && receiver->kind() == "Name" && receiver->string_field("id").value_or("") == name) {
        // A method called at once; an in-place dunder returns the container itself.
        return parent != nullptr && parent->kind() == "Call" && parent->child("func") == &n &&
               !n.string_field("attr").value_or("__").starts_with("__");
    }
    if (k == "Global" || k == "Nonlocal") {
        for (const natpy::frontend::AstValue& v : n.list("names")) {
            if (v.is_string() && v.as_string() == name) return false;
        }
    }
    const bool scope = k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda" || k == "ClassDef";
    const bool returned = k == "Tuple" && parent != nullptr && parent->kind() == "Return";
    auto child = [&](const AstNode& c) {
        if (returned && c.kind() == "Name") return true;
        return scope ? !mentions_name(c, name) : only_unaliasing_uses(c, &n, name, types);
    };
    for (const auto& field : n.fields()) {
        const natpy::frontend::AstValue& value = field.second;
        if (value.is_node() && !child(value.as_node())) return false;
        if (!value.is_list()) continue;
        for (const natpy::frontend::AstValue& v : value.as_list()) {
            if (v.is_node() && !child(v.as_node())) return false;
        }
    }
    return true;
}

// Phase 3b: a `for` over a `list` whose body cannot change any list (LoopBodyScan, strict mode) is
// frozen -- S6b reads the storage's begin and length once, before the loop. Its target, when it is read
// only through `->` there, is also a cursor into that storage -- `T* x = __lb[i].operator->();`, no
// handle copy per element.
bool all_target_names(const AstNode* target, const std::function<bool(const AstNode*)>& pred);

int insert_loop_cursors(TypedNode& tn, const FunctionCfg& cfg, const SsaResult& ssa, const EscapeResult& esc,
                        const std::unordered_map<const AstNode*, TypedNode*>& types,
                        const std::unordered_set<std::string>& narrowed,
                        const std::map<std::string, ResolvedInterface>& interfaces, const FreshBindings& fb) {
    int marked = 0;
    for (TypedNode& c : tn.children) {
        marked += insert_loop_cursors(c, cfg, ssa, esc, types, narrowed, interfaces, fb);
    }
    if (tn.kind != natpy::ir::TypedNodeKind::For || tn.children.size() < 3 || tn.ast == nullptr) return marked;
    const TypedNode& iter = tn.children[0];
    TypedNode& target = tn.children[1];
    if (!iter.type.has_value() || iter.type->is_generator || !is_builtin_named(iter.type->id, {"list"})) return marked;
    const AstNode* tgt_ast = tn.ast->child("target");
    std::set<std::string> deferred;
    const bool cursor = loop_cursor_candidate(tn, cfg, ssa, esc, types, narrowed, deferred);

    // The scan is strict (release_safe on the *old* value, Phase 3c): a store may drop a value whose dynamic
    // class is a subclass, declared anywhere, with a `__del__` that clears the list mid-loop. Exempt are the
    // bindings that drop nothing inside the loop: a fresh binding (FrozenRegions::fresh_binding), a cursor copy
    // into a deferred local (its old value is dropped after the loop), and the target itself when it is a
    // cursor (a raw `T*`) or declared afresh in the body (its handle holds an element the list still holds).
    LoopBodyScan scan{types, interfaces,
                      iter.ast != nullptr && iter.ast->kind() == "Name" ? iter.ast->string_field("id").value_or("")
                                                                         : std::string()};
    const std::string var = tgt_ast != nullptr && tgt_ast->kind() == "Name" ? tgt_ast->string_field("id").value_or("")
                                                                            : std::string();
    scan.fresh = [&](const AstNode* t, const AstNode* value) {
        if (cursor && value != nullptr && value->kind() == "Name" && value->string_field("id").value_or("") == var &&
            t != nullptr && deferred.count(t->string_field("id").value_or("")) != 0) {
            return true;
        }
        return fb.fresh && fb.fresh(t, value, tn);
    };
    scan.other = [&](const AstNode* c) { return fb.other_container(c, scan.source, iter.type->id, types); };
    if (!cursor && !all_target_names(tgt_ast, [&](const AstNode* name) {
            return name->string_field("id").value_or("") != scan.source &&
                   (scan.strict_droppable(typed_type(name, types)) || (fb.fresh_target && fb.fresh_target(name)));
        })) {
        scan.ok = false;
    }
    for (const natpy::frontend::AstValue& v : tn.ast->list("body")) {
        if (v.is_node()) scan.stmt(v.as_node());
    }
    // A body that cannot change the list leaves its storage and length as they were at the first iteration.
    tn.annotations.list_loop_frozen = scan.ok;
    if (!cursor || !scan.ok) return marked;
    target.annotations.storage = TypedAnnotations::Storage::Borrow;
    tn.annotations.deferred_owned_locals.assign(deferred.begin(), deferred.end());
    std::unordered_map<const AstNode*, CursorCopy> copies;
    collect_cursor_copies(tn.children[2], var, copies);
    for (auto& [rhs, copy] : copies) {
        (void)rhs;
        copy.stmt->annotations.deferred_borrow_store = true;
        // The cursor owns nothing to give up.
        copy.stmt->children.back().annotations.consume = TypedAnnotations::Consume::Copy;
    }
    return marked + 1;
}

// ---- Phase 3h: comprehensions and dict loops ------------------------------------------------

// Marks the `for` clauses of every comprehension under `n` whose items the generated loop may read in place.
void freeze_comprehensions(TypedNode& n, const std::unordered_map<const AstNode*, TypedNode*>& types,
                           const std::map<std::string, ResolvedInterface>& interfaces,
                           const std::function<bool(const AstNode* call)>& safe_call) {
    for (TypedNode& c : n.children) freeze_comprehensions(c, types, interfaces, safe_call);
    if (n.ast == nullptr || (n.kind != natpy::ir::TypedNodeKind::ListComp && n.kind != natpy::ir::TypedNodeKind::SetComp &&
                             n.kind != natpy::ir::TypedNodeKind::DictComp)) {
        return;
    }
    const size_t clauses = std::min<size_t>(n.ast->list("generators").size(), 32);
    for (size_t i = 0; i < clauses; ++i) {
        LoopBodyScan scan{types, interfaces, std::string()};
        scan.comprehensions = true;
        scan.safe_call = safe_call;
        scan.comprehension_from(n.ast, i);
        if (!scan.ok) continue;
        n.annotations.frozen_clauses |= uint32_t{1} << i;
        const natpy::frontend::AstValue& gen = n.ast->list("generators")[i];
        const AstNode* source = gen.is_node() ? gen.as_node().child("iter") : nullptr;
        if (scan.dict_view_call(source)) source = source->child("func")->child("value");
        // A property's value may be a temporary, gone before the loop starts.
        while (source != nullptr && source->kind() == "Attribute") {
            const natpy::sema::ResolvedType* bt = typed_type(source->child("value"), types);
            const bool field = bt != nullptr && member_kind(interfaces, bt->id, source->string_field("attr").value_or("")) == 1;
            source = field ? source->child("value") : nullptr;
        }
        if (source != nullptr && source->kind() == "Name") n.annotations.unpinned_clauses |= uint32_t{1} << i;
    }
}

// Every name `target` binds satisfies `pred`; false for anything but names and tuples of them.
bool all_target_names(const AstNode* target, const std::function<bool(const AstNode*)>& pred) {
    if (target == nullptr) return false;
    if (target->kind() == "Name") return pred(target);
    if (target->kind() != "Tuple") return false;
    for (const natpy::frontend::AstValue& v : target->list("elts")) {
        if (!v.is_node() || !all_target_names(&v.as_node(), pred)) return false;
    }
    return true;
}

// A `for` over a `dict` or one of its views whose body cannot change any container.
void freeze_dict_loops(TypedNode& tn, const std::unordered_map<const AstNode*, TypedNode*>& types,
                       const std::map<std::string, ResolvedInterface>& interfaces, const FreshBindings& fb,
                       const std::function<bool(const AstNode* call)>& safe_call) {
    for (TypedNode& c : tn.children) freeze_dict_loops(c, types, interfaces, fb, safe_call);
    if (tn.kind != natpy::ir::TypedNodeKind::For || tn.children.size() < 3 || tn.ast == nullptr) return;
    LoopBodyScan scan{types, interfaces, std::string()};
    const AstNode* iter = tn.ast->child("iter");
    const natpy::sema::ResolvedType* it = typed_type(iter, types);
    const bool view = scan.dict_view_call(iter);
    if (!view && (it == nullptr || it->nullable || it->is_generator || !is_builtin_named(it->id, {"dict"}))) return;
    const AstNode* source = view ? iter->child("func")->child("value") : iter;
    if (source->kind() == "Name") scan.source = source->string_field("id").value_or("");
    scan.safe_call = safe_call;
    scan.fresh = [&](const AstNode* t, const AstNode* value) { return fb.fresh && fb.fresh(t, value, tn); };
    const natpy::sema::ResolvedType* read = typed_type(source, types);
    if (read == nullptr) return;
    scan.other = [&](const AstNode* c) { return fb.other_container(c, scan.source, read->id, types); };
    // Rebinding a target drops its previous value: one the dict still holds, unless the name predates the loop.
    if (!all_target_names(tn.ast->child("target"), [&](const AstNode* name) {
            return name->string_field("id").value_or("") != scan.source &&
                   (scan.strict_droppable(typed_type(name, types)) || (fb.fresh_target && fb.fresh_target(name)));
        })) {
        return;
    }
    for (const natpy::frontend::AstValue& v : tn.ast->list("body")) {
        if (v.is_node()) scan.stmt(v.as_node());
    }
    tn.annotations.dict_loop_frozen = scan.ok;
}

// ---- Phase 3c: frozen regions -- hoisted list storage and borrowed elements ----------------

// Every binding of a plain name anywhere in a function's source -- a `Name` stored or deleted (assignment,
// augmented assignment, `for` / `with` / comprehension target, walrus), an `except ... as`, a `match` capture,
// an import alias, a nested `def` / `class` -- counted per name; a `global` / `nonlocal` declaration counts as
// many. Over-counting only costs a missed optimization.
void count_name_bindings(const AstNode& n, std::unordered_map<std::string, int>& out) {
    const std::string& k = n.kind();
    if (k == "Name") {
        const AstNode* ctx = n.child("ctx");
        if (ctx != nullptr && ctx->kind() != "Load") out[n.string_field("id").value_or("")]++;
    } else if (k == "ExceptHandler" || k == "MatchAs" || k == "MatchStar" || k == "FunctionDef" ||
               k == "AsyncFunctionDef" || k == "ClassDef") {
        if (std::optional<std::string> nm = n.string_field("name")) out[*nm]++;
    } else if (k == "MatchMapping") {
        if (std::optional<std::string> nm = n.string_field("rest")) out[*nm]++;
    } else if (k == "alias") {
        std::string nm = n.string_field("asname").value_or(n.string_field("name").value_or(""));
        out[nm.substr(0, nm.find('.'))]++;
    } else if (k == "Global" || k == "Nonlocal") {
        for (const natpy::frontend::AstValue& v : n.list("names")) {
            if (v.is_string()) out[v.as_string()] += 1000;
        }
    }
    for (const auto& [f, v] : n.fields()) {
        (void)f;
        if (v.is_node()) {
            count_name_bindings(v.as_node(), out);
        } else if (v.is_list()) {
            for (const natpy::frontend::AstValue& e : v.as_list()) {
                if (e.is_node()) count_name_bindings(e.as_node(), out);
            }
        }
    }
}

// Whether any node of `n` binds `name` (the same forms count_name_bindings counts).
bool binds_name(const AstNode& n, const std::string& name) {
    std::unordered_map<std::string, int> b;
    count_name_bindings(n, b);
    auto it = b.find(name);
    return it != b.end() && it->second > 0;
}

bool is_range_call(const AstNode* it, const std::unordered_map<const AstNode*, TypedNode*>& types) {
    return builtin_name_call(it, "range", types) && it->list("keywords").empty();
}

const AstNode* list_node(const natpy::frontend::AstValue& v) { return v.is_node() ? &v.as_node() : nullptr; }

bool is_nonneg_int_constant(const AstNode* n) {
    if (n == nullptr || n->kind() != "Constant") return false;
    std::optional<int64_t> v = n->int_field("value");
    return v.has_value() && *v >= 0;
}

bool is_len_of(const AstNode* n, const std::string& list_name,
               const std::unordered_map<const AstNode*, TypedNode*>& types) {
    if (!builtin_name_call(n, "len", types) || !n->list("keywords").empty()) return false;
    const std::vector<natpy::frontend::AstValue>& args = n->list("args");
    return args.size() == 1 &&
           args[0].is_node() && args[0].as_node().kind() == "Name" &&
           args[0].as_node().string_field("id").value_or("") == list_name;
}

// One `for` statement enclosing the node being visited, outermost first.
struct EnclosingLoop {
    TypedNode* node = nullptr;
    std::string target;     // its bare-name target ("" otherwise)
    bool range = false;     // `for <target> in range(...)`, no keywords
    TypedNode* block = nullptr;  // the Block statement list holding it (null when not directly in one)
    size_t stmt_index = 0;       // its position there
    bool unrolled = false;       // marked unroll_full (Phase 3d): its target takes constant values once unrolled
    size_t path_mark = 0;        // FrozenRegions::path's size when its body started
    bool in_orelse = false;      // visiting its `else:` clause, where its variable may hold a value from before it
};

struct FrozenRegions {
    const FunctionCfg& cfg;
    const std::unordered_map<const AstNode*, TypedNode*>& types;
    const std::map<std::string, ResolvedInterface>& interfaces;
    const std::unordered_set<std::string>& narrowed;
    std::unordered_map<std::string, int> bindings;  // count_name_bindings over the whole function
    std::unordered_map<const TypedNode*, bool> region_ok;
    std::unordered_map<const TypedNode*, std::unordered_set<const AstNode*>> region_nodes;
    // list name -> the outermost region that hoists it, while visiting inside that region
    std::vector<std::pair<std::string, TypedNode*>> active;
    std::vector<EnclosingLoop> loops;
    int hoisted = 0;
    int borrowed = 0;
    // Phase 3g: whether a call is of a loop-safe function (set by insert_frozen_loops).
    std::function<bool(const AstNode*)> safe_call;
    // The attribute names each region stores (LoopBodyScan::stored_attrs).
    std::unordered_map<const TypedNode*, std::set<std::string>> region_stores;
    // The statement being visited, outermost first: a block, the statement's index in it and how many loops
    // enclosed the block.
    struct StmtPos {
        const TypedNode* block = nullptr;
        size_t index = 0;
        size_t loops_depth = 0;
    };
    std::vector<StmtPos> path;
    // Phase 3f hoists (RegionHoist) in force while visiting inside their region: key, region, kind.
    struct ActiveHoist {
        std::string key;
        TypedNode* region = nullptr;
        natpy::ir::HoistKind kind = natpy::ir::HoistKind::List;
    };
    std::vector<ActiveHoist> active_hoists;

    // The AST nodes of a `for` statement's body and else clause.
    const std::unordered_set<const AstNode*>& body_nodes(const TypedNode& f) {
        auto it = region_nodes.find(&f);
        if (it != region_nodes.end()) return it->second;
        std::unordered_set<const AstNode*>& out = region_nodes[&f];
        for (const char* field : {"body", "orelse"}) {
            for (const natpy::frontend::AstValue& v : f.ast->list(field)) {
                if (v.is_node()) collect_ast_nodes(v.as_node(), out);
            }
        }
        return out;
    }

    // A `for` over `range(...)` or over a builtin sequence local whose body (nested loops included) provably
    // cannot change any list (LoopBodyScan): every list it reads keeps its storage and length while it runs.
    bool is_region(const TypedNode& f) {
        auto it = region_ok.find(&f);
        if (it != region_ok.end()) return it->second;
        bool ok = false;
        const AstNode* iter = f.ast->child("iter");
        const AstNode* tgt = f.ast->child("target");
        if (f.kind == natpy::ir::TypedNodeKind::While) {
            // Phase 3f: a `while` whose test and body pass the same strict scan.
            LoopBodyScan scan{types, interfaces, std::string()};
            TypedNode& region = const_cast<TypedNode&>(f);
            scan.fresh = [this, &region](const AstNode* t, const AstNode* value) {
                return fresh_binding(t, value, region);
            };
            scan.elem_store = [this](const AstNode* sub) { return plain_elem_store(sub); };
            scan.safe_call = safe_call;
            const AstNode* test = f.ast->child("test");
            if (test == nullptr || !scan.inert(test)) scan.ok = false;
            scan.expr(test);
            for (const char* field : {"body", "orelse"}) {
                for (const natpy::frontend::AstValue& v : f.ast->list(field)) {
                    if (v.is_node()) scan.stmt(v.as_node());
                }
            }
            region_stores[&f] = scan.stored_attrs;
            region_ok[&f] = scan.ok;
            return scan.ok;
        }
        if (iter != nullptr && tgt != nullptr && tgt->kind() == "Name") {
            const natpy::sema::ResolvedType* itt = typed_type(iter, types);
            const bool seq = iter->kind() == "Name" && itt != nullptr && !itt->is_generator && !itt->nullable &&
                             is_builtin_named(itt->id, {"list", "_VarTuple", "tuple", "str"});
            if (seq || is_range_call(iter, types)) {
                LoopBodyScan scan{types, interfaces, seq ? iter->string_field("id").value_or("") : std::string()};
                TypedNode& region = const_cast<TypedNode&>(f);
                scan.fresh = [this, &region](const AstNode* t, const AstNode* value) {
                    return fresh_binding(t, value, region);
                };
                scan.elem_store = [this](const AstNode* sub) { return plain_elem_store(sub); };
                scan.safe_call = safe_call;
                if (!seq) scan.expr(iter);
                if (tgt->string_field("id").value_or("") == scan.source) scan.ok = false;
                // A list loop rebinds its own target on every iteration, releasing the previous element.
                if (seq && !scan.strict_droppable(typed_type(tgt, types)) && !fresh_binding(tgt, iter, region)) {
                    scan.ok = false;
                }
                for (const char* field : {"body", "orelse"}) {
                    for (const natpy::frontend::AstValue& v : f.ast->list(field)) {
                        if (v.is_node()) scan.stmt(v.as_node());
                    }
                }
                ok = scan.ok;
                region_stores[&f] = scan.stored_attrs;
            }
        }
        region_ok[&f] = ok;
        return ok;
    }

    // `L[k] = v` overwrites one element of a builtin `list` of plain data (plain_data_type) at an int index: the
    // slot's old value holds nothing to release and the list keeps its storage and length (refcount-elision.md
    // Phase 3c, element stores). The list may be any expression the scan accepts; only a bare-name list local or
    // parameter is ever hoisted.
    bool plain_elem_store(const AstNode* sub) {
        if (sub == nullptr || sub->kind() != "Subscript") return false;
        const AstNode* key = sub->child("slice");
        if (key == nullptr || key->kind() == "Slice" || key->kind() == "Tuple") return false;
        const natpy::sema::ResolvedType* lt = typed_type(sub->child("value"), types);
        // A number stored into a bytearray or an array: its storage keeps its size (Phase 3f).
        const std::optional<natpy::ir::HoistKind> hk = hoist_kind(lt, interfaces);
        const bool numbers = hk == natpy::ir::HoistKind::ByteArray || hk == natpy::ir::HoistKind::Array;
        if (!numbers && (lt == nullptr || lt->is_generator || lt->nullable || lt->is_native_cpp ||
                         !is_builtin_named(lt->id, {"list"}) || lt->id.args.size() != 1 ||
                         !plain_data_id(lt->id.args[0], interfaces))) {
            return false;
        }
        const natpy::sema::ResolvedType* kt = typed_type(key, types);
        return kt != nullptr && !kt->nullable && is_builtin_named(kt->id, {"int"});
    }

    // `t` (a bare name) is bound by exactly this one statement in the whole function and declared afresh there
    // in the emitted C++ (local_decl_plan.h plans no earlier declaration for it), and what it is bound to --
    // `value`, an `L[k]` read, or, for a `for` target, the iterated list `L` -- is an element of a list local
    // or parameter that the region never rebinds and reads only through `->`, or of a fixed tuple local or
    // parameter the region never rebinds. Such a binding releases nothing
    // inside the region: there is no previous value, and the handle dropped when its block ends holds an
    // element the list still holds.
    bool fresh_binding(const AstNode* t, const AstNode* value, TypedNode& region) {
        if (t == nullptr || t->kind() != "Name" || value == nullptr) return false;
        const std::string x = t->string_field("id").value_or("");
        // A parameter has a previous value -- the argument, possibly the only handle to it.
        if (!params_known || params.count(x) != 0 || bindings[x] != 1 || predeclared().count(x) != 0) return false;
        const AstNode* list = value->kind() == "Subscript" ? value->child("value") : value;
        if (list == nullptr || list->kind() != "Name") return false;
        if (value->kind() == "Subscript" &&
            (value->child("slice") == nullptr || value->child("slice")->kind() == "Slice")) {
            return false;
        }
        const natpy::sema::ResolvedType* lt = typed_type(list, types);
        // A fixed tuple local or parameter the region never rebinds (Phase 3d): immutable, so it holds the element
        // for the whole region.
        if (fixed_tuple_arity(list).has_value()) {
            const std::string tn = list->string_field("id").value_or("");
            return (params.count(tn) != 0 || bindings[tn] != 0) && !rebound_in(region, tn);
        }
        if (lt == nullptr || lt->is_generator || lt->nullable || !is_builtin_named(lt->id, {"list"})) return false;
        return hoistable_list(list->string_field("id").value_or(""), region);
    }

    // `t` (a bare name, not a parameter) is bound by this one statement in the whole function and declared there
    // in the emitted C++, so it holds no value from before that statement.
    bool declared_fresh(const AstNode* t) {
        if (t == nullptr || t->kind() != "Name") return false;
        const std::string x = t->string_field("id").value_or("");
        return params_known && params.count(x) == 0 && bindings[x] == 1 && predeclared().count(x) == 0;
    }

    // The names local_decl_plan.h declares ahead of their first binding (computed once, the same plan S6b uses).
    const std::unordered_set<std::string>& predeclared() {
        if (!predeclared_ready) {
            natpy::codegen::LocalDeclPlan plan;
            natpy::codegen::plan_local_declarations(*body, plan);
            for (const auto& [block, by_stmt] : plan.before_stmt) {
                (void)block;
                for (const auto& [idx, decls] : by_stmt) {
                    (void)idx;
                    for (const natpy::codegen::PlannedLocalDecl& d : decls) predeclared_names.insert(d.name);
                }
            }
            predeclared_ready = true;
        }
        return predeclared_names;
    }
    const TypedNode* body = nullptr;
    const ResolvedInterface* module = nullptr;  // the function's own module, for its `Final` int constants
    std::unordered_set<std::string> params;  // every parameter name of the function
    bool params_known = false;
    bool predeclared_ready = false;
    std::unordered_set<std::string> predeclared_names;

    TypedNode* active_region(const std::string& l) const {
        for (const auto& [name, r] : active) {
            if (name == l) return r;
        }
        return nullptr;
    }

    bool shared(const std::string& n) const {
        return std::binary_search(cfg.shared_names.begin(), cfg.shared_names.end(), n);
    }
    bool tracked(const std::string& n) const {
        return std::find(cfg.ref_names.begin(), cfg.ref_names.end(), n) != cfg.ref_names.end() && !shared(n);
    }

    // `l` may have its storage hoisted to region `f`: a reference local or parameter of this frame (so only
    // the frame can rebind it), never narrowed, never bound inside the region, and read there only through
    // `->` (a subscript, `len(l)`, an iteration) -- never copied, moved or passed where it could be dropped.
    bool hoistable_list(const std::string& l, TypedNode& f) {
        if (!tracked(l) || narrowed.count(l) != 0) return false;
        const std::unordered_set<const AstNode*>& in = body_nodes(f);
        for (const BasicBlock& b : cfg.blocks) {
            for (const Event& e : b.events) {
                if (e.var != l || e.site == nullptr) continue;
                const bool inside = in.count(e.site) != 0 || e.site == f.ast->child("target");
                if (!inside) continue;
                if (e.kind == Event::Kind::Def || !is_deref_only_role(e.role)) return false;
            }
        }
        return true;
    }

    // Every `L[k]` load (an int index, not a slice) under `n` whose base is a bare-name builtin `list`, and every
    // plain data element store `L[k] = v` (plain_elem_store).
    void collect_indexed_lists(const AstNode& n, std::vector<std::string>& out) {
        if (n.kind() == "Subscript") {
            const AstNode* base = n.child("value");
            const AstNode* key = n.child("slice");
            const AstNode* ctx = n.child("ctx");
            const natpy::sema::ResolvedType* bt = typed_type(base, types);
            const bool load = ctx == nullptr || ctx->kind() == "Load";
            const bool store = ctx != nullptr && ctx->kind() == "Store" && plain_elem_store(&n);
            if (base != nullptr && base->kind() == "Name" && key != nullptr && key->kind() != "Slice" &&
                (load || store) && bt != nullptr && !bt->is_generator && !bt->nullable &&
                is_builtin_named(bt->id, {"list"})) {
                std::string l = base->string_field("id").value_or("");
                if (std::find(out.begin(), out.end(), l) == out.end()) out.push_back(l);
            }
        }
        for (const auto& [fld, v] : n.fields()) {
            (void)fld;
            if (v.is_node()) {
                collect_indexed_lists(v.as_node(), out);
            } else if (v.is_list()) {
                for (const natpy::frontend::AstValue& e : v.as_list()) {
                    if (e.is_node()) collect_indexed_lists(e.as_node(), out);
                }
            }
        }
    }

    // The innermost enclosing loop whose target is `name`, as an index into `loops` (-1 when none).
    int loop_of(const std::string& name, int below) const {
        for (int i = below - 1; i >= 0; --i) {
            if (loops[static_cast<size_t>(i)].target == name) return i;
        }
        return -1;
    }

    // The value of `e`, evaluated as the start of the range loop `loops[at]`, is provably >= 0.
    bool nonneg_at(const AstNode* e, int at, int depth = 0) {
        if (e == nullptr || depth > 8) return false;
        if (is_nonneg_int_constant(e)) return true;
        if (e->kind() == "BinOp" && e->child("op") != nullptr && e->child("op")->kind() == "Add") {
            const AstNode* l = e->child("left");
            const AstNode* r = e->child("right");
            return (is_nonneg_int_constant(r) && nonneg_at(l, at, depth + 1)) ||
                   (is_nonneg_int_constant(l) && nonneg_at(r, at, depth + 1));
        }
        if (e->kind() == "Name") {
            // A loop variable of an enclosing range loop whose own start is >= 0 and which its body never rebinds.
            int i = loop_of(e->string_field("id").value_or(""), at);
            if (i < 0) return false;
            const EnclosingLoop& lp = loops[static_cast<size_t>(i)];
            if (!lp.range || lp.in_orelse || variable_rebound_in_body(lp)) return false;
            const std::vector<natpy::frontend::AstValue>& args = lp.node->ast->child("iter")->list("args");
            if (args.size() == 1) return true;
            if (args.size() == 2) return nonneg_at(list_node(args[0]), i, depth + 1);
            return false;
        }
        return false;
    }

    bool variable_rebound_in_body(const EnclosingLoop& lp) {
        for (const char* field : {"body", "orelse"}) {
            for (const natpy::frontend::AstValue& v : lp.node->ast->list(field)) {
                if (v.is_node() && binds_name(v.as_node(), lp.target)) return true;
            }
        }
        return false;
    }

    // `stop`, evaluated at a point inside region `r` (the region loop itself or a loop nested in it), is at
    // most `len(l)`: it is `len(l)` itself (the list cannot change inside the region), or a local bound exactly
    // once in the function, to `len(l)`, by a statement of the same statement list as the region, before it,
    // with nothing in between that could change a list or rebind `l`.
    bool at_most_len(const AstNode* stop, const std::string& l, int region_at) {
        if (is_len_of(stop, l, types)) return true;
        if (stop == nullptr || stop->kind() != "Name") return false;
        const std::string n = stop->string_field("id").value_or("");
        if (bindings[n] != 1) return false;
        const EnclosingLoop& r = loops[static_cast<size_t>(region_at)];
        if (r.block == nullptr) return false;
        for (size_t i = r.stmt_index; i-- > 0;) {
            const AstNode* s = r.block->children[i].ast;
            if (s == nullptr) return false;
            if (s->kind() == "Assign" && s->list("targets").size() == 1 && list_node(s->list("targets")[0]) != nullptr &&
                list_node(s->list("targets")[0])->kind() == "Name" &&
                list_node(s->list("targets")[0])->string_field("id").value_or("") == n) {
                return is_len_of(s->child("value"), l, types);
            }
            // A statement between the binding and the region: it must leave every list, and `l`, as they were.
            LoopBodyScan scan{types, interfaces, l};
            scan.stmt(*s);
            if (!scan.ok || binds_name(*s, n)) return false;
        }
        return false;
    }

    // The arity of `e` when it is a name of a fixed tuple (`tuple[A, B, C]`; not `tuple[T, ...]`): a NatPy tuple's
    // length is part of its type, so every value that name can hold has it.
    std::optional<int64_t> fixed_tuple_arity(const AstNode* e) const {
        if (e == nullptr || e->kind() != "Name") return std::nullopt;
        const natpy::sema::ResolvedType* t = typed_type(e, types);
        if (t == nullptr || t->nullable || t->is_generator || !t->id.module.empty() || t->id.name != "tuple") {
            return std::nullopt;
        }
        return static_cast<int64_t>(t->id.args.size());
    }

    bool homogeneous_tuple(const AstNode* e) const {
        const natpy::sema::ResolvedType* t = typed_type(e, types);
        if (t == nullptr || t->id.args.empty()) return false;
        for (const natpy::sema::TypeId& a : t->id.args) {
            if (!(a == t->id.args.front())) return false;
        }
        return true;
    }

    static bool rebound_in(const TypedNode& loop, const std::string& name) {
        for (const char* field : {"body", "orelse"}) {
            for (const natpy::frontend::AstValue& v : loop.ast->list(field)) {
                if (v.is_node() && binds_name(v.as_node(), name)) return true;
            }
        }
        const AstNode* tgt = loop.ast->child("target");
        return tgt != nullptr && binds_name(*tgt, name);
    }

    // `len(X)` of a fixed tuple, with `len` the builtin (the function never binds it).
    std::optional<int64_t> tuple_len(const AstNode* e) {
        if (!builtin_name_call(e, "len", types) || !e->list("keywords").empty()) return std::nullopt;
        const std::vector<natpy::frontend::AstValue>& args = e->list("args");
        if (args.size() != 1) return std::nullopt;
        return fixed_tuple_arity(list_node(args[0]));
    }

    // The value of the one `n = <value>` statement that binds `n` in the function (nullptr when there is none).
    static const AstNode* single_binding_value(const AstNode& n, const std::string& name) {
        if (n.kind() == "FunctionDef" || n.kind() == "Lambda" || n.kind() == "ClassDef") return nullptr;
        if (n.kind() == "Assign" && n.list("targets").size() == 1 && list_node(n.list("targets")[0]) != nullptr &&
            list_node(n.list("targets")[0])->kind() == "Name" &&
            list_node(n.list("targets")[0])->string_field("id").value_or("") == name) {
            return n.child("value");
        }
        for (const auto& [fld, v] : n.fields()) {
            (void)fld;
            if (v.is_node()) {
                if (const AstNode* r = single_binding_value(v.as_node(), name)) return r;
            } else if (v.is_list()) {
                for (const natpy::frontend::AstValue& e : v.as_list()) {
                    if (!e.is_node()) continue;
                    if (const AstNode* r = single_binding_value(e.as_node(), name)) return r;
                }
            }
        }
        return nullptr;
    }

    // A compile-time int: a literal; `len(t)` of a fixed tuple; a name the function never binds (nor takes as a
    // parameter) that is one of its own module's `Final` int constants with a literal initializer
    // (`N_BODIES: Final = 5`); or a local bound exactly once, to `len(t)` of a fixed tuple (`n = len(bodies)`).
    std::optional<int64_t> const_int(const AstNode* e) {
        if (e == nullptr) return std::nullopt;
        if (e->kind() == "Constant") return e->int_field("value");
        if (std::optional<int64_t> a = tuple_len(e)) return a;
        if (e->kind() != "Name") return std::nullopt;
        const std::string n = e->string_field("id").value_or("");
        if (params.count(n) != 0) return std::nullopt;
        if (bindings[n] == 1 && body != nullptr) {
            for (const TypedNode& stmt : body->children) {
                if (stmt.ast == nullptr) continue;
                if (const AstNode* v = single_binding_value(*stmt.ast, n)) return tuple_len(v);
            }
            return std::nullopt;
        }
        if (bindings[n] != 0 || module == nullptr) return std::nullopt;
        auto it = module->literal_final_values.find(n);
        if (it == module->literal_final_values.end() || it->second.is_bool) return std::nullopt;
        return it->second.value;
    }

    // `k`, the index of a read of fixed tuple `t` of `arity` slots, is the target of a range loop never rebound in its
    // body, starting at a provable `>= 0` and stopping at a compile-time constant of at most `arity`: in range.
    bool tuple_index_in_range(const AstNode* key, int64_t arity) {
        if (key == nullptr || key->kind() != "Name") return false;
        int j = loop_of(key->string_field("id").value_or(""), static_cast<int>(loops.size()));
        if (j < 0) return false;
        const EnclosingLoop& lp = loops[static_cast<size_t>(j)];
        if (!lp.range || lp.in_orelse || variable_rebound_in_body(lp)) return false;
        const std::vector<natpy::frontend::AstValue>& args = lp.node->ast->child("iter")->list("args");
        if (args.size() != 1 && args.size() != 2) return false;
        if (args.size() == 2 && !nonneg_at(list_node(args[0]), j)) return false;
        std::optional<int64_t> c = const_int(list_node(args.back()));
        return c.has_value() && *c <= arity;
    }

    // ---- Phase 3e: function-frozen lists ----

    // A value that is a brand-new list nobody else holds: a display, a comprehension, `[...] * n` / `n * [...]`
    // resolved to the builtin list's own repetition (`list.__mul__` / `list.__rmul__` over an `int`), or a call of
    // the builtin `list` constructor. Judged by what the checker resolved, never by the shape alone: `[0] * x`
    // runs `x.__rmul__` when `x`'s class has one, which may return a list someone else holds, and `list(...)` may
    // name an imported function.
    bool fresh_list_value(const AstNode* v) {
        if (v == nullptr) return false;
        const std::string k = v->kind();
        if (k == "List" || k == "ListComp") return true;
        auto tn = types.find(v);
        if (tn == types.end() || tn->second == nullptr) return false;
        const TypedAnnotations& a = tn->second->annotations;
        const natpy::sema::ResolvedType* rt = typed_type(v, types);
        if (rt == nullptr || rt->nullable || rt->is_generator || !is_builtin_named(rt->id, {"list"})) return false;
        if (k == "BinOp" && v->child("op") != nullptr && v->child("op")->kind() == "Mult") {
            if (!a.callee.has_value() || a.callee->kind != natpy::ir::CalleeRef::Kind::Function) return false;
            auto builtin_list_dunder = [&](const char* dunder) {
                const std::string& key = a.callee->key;
                return key == std::string("builtins::list.") + dunder ||
                       key == std::string("natpy_stdlib.builtins::list.") + dunder;
            };
            const AstNode* l = v->child("left");
            const AstNode* r = v->child("right");
            const AstNode* other = !a.dunder_reflected ? r : l;
            const natpy::sema::ResolvedType* ot = typed_type(other, types);
            if (ot == nullptr || ot->nullable || !is_builtin_named(ot->id, {"int", "bool"})) return false;
            if (!a.dunder_reflected) return l != nullptr && l->kind() == "List" && builtin_list_dunder("__mul__");
            return r != nullptr && r->kind() == "List" && builtin_list_dunder("__rmul__");
        }
        if (k == "Call" && v->list("keywords").empty()) return builtin_name_call(v, "list", types);
        return false;
    }

    // `sub` is `L[k]` with a non-nullable int `k` (no slice).
    bool int_indexed(const AstNode& sub) {
        const AstNode* key = sub.child("slice");
        if (key == nullptr || key->kind() == "Slice" || key->kind() == "Tuple") return false;
        const natpy::sema::ResolvedType* kt = typed_type(key, types);
        return kt != nullptr && !kt->nullable && is_builtin_named(kt->id, {"int"});
    }

    // `L[k] = v` / `L[k] op= v` overwrites one plain data element (LoopBodyScan::plain_elem_store's rule).
    bool plain_element_of(const AstNode& sub) {
        const natpy::sema::ResolvedType* lt = typed_type(sub.child("value"), types);
        return lt != nullptr && !lt->is_generator && !lt->nullable && !lt->is_native_cpp &&
               is_builtin_named(lt->id, {"list"}) && lt->id.args.size() == 1 &&
               plain_data_id(lt->id.args[0], interfaces) && int_indexed(sub);
    }

    // Every use of `l` in `n` (other than `binding`) leaves its storage and length as they are and lets no one else
    // reach it: `l[k]` reads, plain data `l[k] = v` / `l[k] op= v` stores, `len(l)`, `for x in l`. `stores` is set
    // when there is a store. Anything else -- a call or method call that receives it, an alias, a return, a closure,
    // a slice, `del` -- fails.
    bool frozen_uses(const AstNode& n, const std::string& l, const AstNode* binding, bool& stores) {
        const std::string k = n.kind();
        auto is_l = [&](const AstNode* e) {
            return e != nullptr && e->kind() == "Name" && e->string_field("id").value_or("") == l;
        };
        if (&n == binding) {
            const AstNode* v = n.child("value");
            return v == nullptr || frozen_uses(*v, l, binding, stores);
        }
        if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda" || k == "ClassDef") {
            std::unordered_set<const AstNode*> inner;
            collect_ast_nodes(n, inner);
            for (const AstNode* x : inner) {
                if (is_l(x)) return false;
            }
            return true;
        }
        if (k == "Name") return !is_l(&n);
        if (k == "Subscript" && is_l(n.child("value"))) {
            const AstNode* ctx = n.child("ctx");
            const bool load = ctx == nullptr || ctx->kind() == "Load";
            const bool store = ctx != nullptr && ctx->kind() == "Store";
            if (!(load ? int_indexed(n) : store && plain_element_of(n))) return false;
            if (store) stores = true;
            return frozen_uses(*n.child("slice"), l, binding, stores);
        }
        if (k == "Call" && n.list("keywords").empty() && builtin_name_call(&n, "len", types) &&
            n.list("args").size() == 1 && is_l(list_node(n.list("args")[0]))) {
            return true;
        }
        if (k == "For" && is_l(n.child("iter"))) {
            for (const char* f : {"target", "body", "orelse"}) {
                if (const AstNode* c = n.child(f)) {
                    if (!frozen_uses(*c, l, binding, stores)) return false;
                }
                for (const natpy::frontend::AstValue& v : n.list(f)) {
                    if (v.is_node() && !frozen_uses(v.as_node(), l, binding, stores)) return false;
                }
            }
            return true;
        }
        for (const auto& [fld, v] : n.fields()) {
            (void)fld;
            if (v.is_node()) {
                if (!frozen_uses(v.as_node(), l, binding, stores)) return false;
            } else if (v.is_list()) {
                for (const natpy::frontend::AstValue& e : v.as_list()) {
                    if (e.is_node() && !frozen_uses(e.as_node(), l, binding, stores)) return false;
                }
            }
        }
        return true;
    }

    // Marks every `l[k]` read and plain data `l[k] = v` / `l[k] op= v` store of the typed tree as going through the
    // hoisted storage. An augmented store's key is evaluated once, into a local, before its read and its write.
    // Every read of the name `l` under `n` is the base of a subscript `l[k]`.
    static bool only_subscript_uses(const AstNode& n, const std::string& l) {
        if (n.kind() == "Name") return n.string_field("id").value_or("") != l;
        if (n.kind() == "Subscript") {
            const AstNode* base = n.child("value");
            if (base != nullptr && base->kind() == "Name" && base->string_field("id").value_or("") == l) {
                const AstNode* key = n.child("slice");
                return key == nullptr || only_subscript_uses(*key, l);
            }
        }
        for (const auto& [fld, v] : n.fields()) {
            (void)fld;
            if (v.is_node()) {
                if (!only_subscript_uses(v.as_node(), l)) return false;
            } else if (v.is_list()) {
                for (const natpy::frontend::AstValue& e : v.as_list()) {
                    if (e.is_node() && !only_subscript_uses(e.as_node(), l)) return false;
                }
            }
        }
        return true;
    }

    // `length`, when known, is the list's length for the whole function (a display's element count): a literal
    // index in `[0, length)` needs no check (Phase 3e, constant indexes).
    static void mark_frozen_accesses(TypedNode& tn, const std::string& l, std::optional<int64_t> length) {
        if (tn.kind == natpy::ir::TypedNodeKind::Subscript && tn.ast != nullptr) {
            const AstNode* base = tn.ast->child("value");
            if (base != nullptr && base->kind() == "Name" && base->string_field("id").value_or("") == l) {
                tn.annotations.list_index_hoisted = true;
                const AstNode* key = tn.ast->child("slice");
                std::optional<int64_t> k = key != nullptr && key->kind() == "Constant" ? key->int_field("value")
                                                                                        : std::nullopt;
                if (length.has_value() && k.has_value() && *k >= 0 && *k < *length) {
                    tn.annotations.list_index_in_range = true;
                }
            }
        }
        for (TypedNode& c : tn.children) mark_frozen_accesses(c, l, length);
    }

    // Phase 3e over the function body's top-level statements.
    void function_frozen_lists(TypedNode& fbody) {
        for (TypedNode& stmt : fbody.children) {
            if (stmt.kind != natpy::ir::TypedNodeKind::Assign || stmt.ast == nullptr) continue;
            const std::vector<natpy::frontend::AstValue>& targets = stmt.ast->list("targets");
            if (targets.size() != 1 || list_node(targets[0]) == nullptr || list_node(targets[0])->kind() != "Name") continue;
            const AstNode* tgt = list_node(targets[0]);
            const std::string l = tgt->string_field("id").value_or("");
            const natpy::sema::ResolvedType* lt = typed_type(tgt, types);
            if (lt == nullptr || lt->nullable || lt->is_generator || !is_builtin_named(lt->id, {"list"})) continue;
            if (params.count(l) != 0 || bindings[l] != 1 || !fresh_list_value(stmt.ast->child("value"))) continue;
            bool stores = false;
            bool ok = true;
            for (const TypedNode& s : fbody.children) {
                if (s.ast != nullptr && !frozen_uses(*s.ast, l, stmt.ast, stores)) {
                    ok = false;
                    break;
                }
            }
            if (!ok) continue;
            stmt.annotations.function_frozen_list = l;
            stmt.annotations.function_frozen_list_mutable = stores;
            std::optional<int64_t> length;
            const AstNode* value = stmt.ast->child("value");
            if (value != nullptr && value->kind() == "List") {
                length = 0;
                for (const natpy::frontend::AstValue& e : value->list("elts")) {
                    if (!e.is_node() || e.as_node().kind() == "Starred") {
                        length.reset();
                        break;
                    }
                    ++*length;
                }
            }
            for (TypedNode& s : fbody.children) mark_frozen_accesses(s, l, length);
            if (length.has_value() && *length > 0 && lt->id.args.size() == 1 && !lt->id.args[0].nullable &&
                is_builtin_named(lt->id.args[0], {"int", "float", "bool"})) {
                bool only_subscripts = true;
                for (const TypedNode& s : fbody.children) {
                    if (s.ast != nullptr && &s != &stmt && !only_subscript_uses(*s.ast, l)) only_subscripts = false;
                }
                const AstNode* v = stmt.ast->child("value");
                if (only_subscripts && v != nullptr && only_subscript_uses(*v, l)) {
                    stmt.annotations.function_frozen_list_stack = true;
                }
            }
            ++hoisted;
        }
    }

    enum class IndexRange { Unknown, InRange, Guarded };

    // `L[k]` inside region `loops[region_at]`: `k` is the target of a range loop nested in (or equal to) the
    // region, never rebound in that loop's body, whose start is provably >= 0. InRange when its stop is at most
    // len(L); Guarded (Phase 3d) when its stop is a compile-time constant `guard` instead: in range iff
    // `guard <= len(L)`, which the region tests once on entry.
    IndexRange index_in_range(const AstNode* key, const std::string& l, int region_at, int64_t& guard) {
        if (key == nullptr || key->kind() != "Name") return IndexRange::Unknown;
        int j = loop_of(key->string_field("id").value_or(""), static_cast<int>(loops.size()));
        if (j < region_at) return IndexRange::Unknown;
        const EnclosingLoop& lp = loops[static_cast<size_t>(j)];
        if (!lp.range || lp.in_orelse || variable_rebound_in_body(lp)) return IndexRange::Unknown;
        const std::vector<natpy::frontend::AstValue>& args = lp.node->ast->child("iter")->list("args");
        if (args.size() == 2 && !nonneg_at(list_node(args[0]), j)) return IndexRange::Unknown;
        if (args.size() != 1 && args.size() != 2) return IndexRange::Unknown;
        const AstNode* stop = list_node(args.back());
        if (at_most_len(stop, l, region_at)) return IndexRange::InRange;
        std::optional<int64_t> c = const_int(stop);
        if (!c.has_value() || *c < 0) return IndexRange::Unknown;
        guard = *c;
        return IndexRange::Guarded;
    }

    // Phase 3d: a range loop whose trip count is a small constant once every enclosing such loop is unrolled --
    // no step, a constant stop in [1, 8], and a start that is a literal >= 0 or the target of an enclosing
    // unrolled loop (plus a literal >= 0). Only a region's loop qualifies: its body has no user calls.
    bool unrollable(const TypedNode& f) {
        const AstNode* iter = f.ast->child("iter");
        if (!is_range_call(iter, types) || !is_region(f)) return false;
        const std::vector<natpy::frontend::AstValue>& args = iter->list("args");
        if (args.empty() || args.size() > 2) return false;
        std::optional<int64_t> stop = const_int(list_node(args.back()));
        if (!stop.has_value() || *stop < 1 || *stop > 8) return false;
        if (args.size() == 1) return true;
        const AstNode* start = list_node(args[0]);
        auto unrolled_target = [&](const AstNode* n) {
            if (n == nullptr || n->kind() != "Name") return false;
            int i = loop_of(n->string_field("id").value_or(""), static_cast<int>(loops.size()));
            return i >= 0 && loops[static_cast<size_t>(i)].unrolled && !variable_rebound_in_body(loops[static_cast<size_t>(i)]);
        };
        if (is_nonneg_int_constant(start) || unrolled_target(start)) return true;
        if (start != nullptr && start->kind() == "BinOp" && start->child("op") != nullptr &&
            start->child("op")->kind() == "Add") {
            const AstNode* a = start->child("left");
            const AstNode* b = start->child("right");
            return (unrolled_target(a) && is_nonneg_int_constant(b)) || (unrolled_target(b) && is_nonneg_int_constant(a));
        }
        return false;
    }

    int region_index(const TypedNode* r) const {
        for (size_t i = 0; i < loops.size(); ++i) {
            if (loops[i].node == r) return static_cast<int>(i);
        }
        return -1;
    }

    // `x = L[k]` with `L[k]` read out of hoisted storage: `x` may hold the element's raw pointee when it is a
    // reference local bound only here and read only through `->`, only inside the region -- the list holds
    // the element for the whole region, and nothing there can remove or replace it.
    void maybe_borrow(TypedNode& assign, TypedNode* region) {
        if (assign.ast == nullptr || assign.children.size() != 2) return;
        const std::vector<natpy::frontend::AstValue>& targets = assign.ast->list("targets");
        const AstNode* value = assign.ast->child("value");
        if (targets.size() != 1 || list_node(targets[0]) == nullptr || list_node(targets[0])->kind() != "Name") return;
        const TypedNode& sub = assign.children[1];
        if (sub.kind != natpy::ir::TypedNodeKind::Subscript || sub.ast != value ||
            !(sub.annotations.list_index_hoisted || sub.annotations.tuple_index_in_range) ||
            !sub.type.has_value() || sub.type->nullable || !is_borrowable_ref_type(*sub.type)) {
            return;
        }
        const AstNode* tgt = list_node(targets[0]);
        const std::string x = tgt->string_field("id").value_or("");
        if (!tracked(x) || narrowed.count(x) != 0 || predeclared().count(x) != 0 ||
            std::find(cfg.ref_param_names.begin(), cfg.ref_param_names.end(), x) != cfg.ref_param_names.end() ||
            bindings[x] != 1) {
            return;
        }
        const std::unordered_set<const AstNode*>& in = body_nodes(*region);
        int defs = 0;
        for (const BasicBlock& b : cfg.blocks) {
            for (const Event& e : b.events) {
                if (e.var != x) continue;
                if (e.kind == Event::Kind::Def) {
                    if (e.site != tgt) return;
                    ++defs;
                } else if (e.site == nullptr || in.count(e.site) == 0 || !is_deref_only_role(e.role)) {
                    return;  // read outside the region, or not through `->`
                }
            }
        }
        if (defs != 1) return;
        auto tit = types.find(tgt);
        if (tit == types.end() || tit->second == nullptr) return;
        tit->second->annotations.storage = TypedAnnotations::Storage::Borrow;
        ++borrowed;
    }

    // ---- Phase 3f: byte sequences, arrays, field chains, `while` regions and box guards ----

    // `e` as a hoist key: a bare name, or a chain of plain fields (`self.items`, `a.b.c`) whose links are
    // non-nullable and whose root is a name. "" for anything else.
    std::string chain_key(const AstNode* e, int depth = 0) const {
        if (e == nullptr || depth > 8) return "";
        if (e->kind() == "Name") return e->string_field("id").value_or("");
        if (e->kind() != "Attribute") return "";
        const AstNode* base = e->child("value");
        const natpy::sema::ResolvedType* bt = typed_type(base, types);
        const natpy::sema::ResolvedType* t = typed_type(e, types);
        const std::string attr = e->string_field("attr").value_or("");
        if (bt == nullptr || t == nullptr || bt->nullable || t->nullable || bt->is_type_param ||
            member_kind(interfaces, bt->id, attr) != 1) {
            return "";
        }
        // A narrowed read converts the field at the read (an unwrap, a downcast): it must stay where it is.
        for (const AstNode* x : {e, base}) {
            auto it = types.find(x);
            if (it == types.end() || it->second == nullptr || it->second->annotations.narrowed_from.has_value()) {
                return "";
            }
        }
        std::string inner = chain_key(base, depth + 1);
        return inner.empty() ? "" : inner + "." + attr;
    }
    static std::string chain_root(const std::string& key) { return key.substr(0, key.find('.')); }

    // The chain `key` (with at least one field) reads the same sequence for the whole region `r`: its root is a
    // parameter or local of this frame that the region never binds nor narrows, and the region stores no
    // attribute named like one of its links (nor calls anything that may: loop-safe callees store none).
    bool hoistable_chain(const std::string& key, TypedNode& r) {
        const std::string root = chain_root(key);
        if (root.empty() || root == key || narrowed.count(root) != 0 || shared(root)) return false;
        if (params.count(root) == 0 && bindings[root] == 0) return false;
        if (rebound_in(r, root)) return false;
        const std::set<std::string>& stored = region_stores[&r];
        std::string rest = key.substr(root.size());
        size_t at = 0;
        while (at < rest.size()) {
            size_t next = rest.find('.', at + 1);
            const std::string attr = rest.substr(at + 1, next == std::string::npos ? std::string::npos : next - at - 1);
            if (stored.count(attr) != 0) return false;
            at = next == std::string::npos ? rest.size() : next;
        }
        return true;
    }

    const ActiveHoist* active_hoist(const std::string& key) const {
        for (auto it = active_hoists.rbegin(); it != active_hoists.rend(); ++it) {
            if (it->key == key) return &*it;
        }
        return nullptr;
    }

    // The int-indexed subscripts of region `r` that read (or store into, as plain_elem_store allows) a byte
    // sequence or array named by a local, or any hoistable sequence read through a field chain: the region's
    // RegionHoists.
    void collect_region_hoists(const AstNode& n, TypedNode& r, std::vector<natpy::ir::RegionHoist>& out) {
        if (n.kind() == "FunctionDef" || n.kind() == "Lambda" || n.kind() == "ClassDef") return;
        if (n.kind() == "Subscript") {
            const AstNode* base = n.child("value");
            const AstNode* key = n.child("slice");
            const AstNode* ctx = n.child("ctx");
            const bool load = ctx == nullptr || ctx->kind() == "Load";
            const bool store = ctx != nullptr && ctx->kind() == "Store" && plain_elem_store(&n);
            const natpy::sema::ResolvedType* kt = typed_type(key, types);
            const std::optional<natpy::ir::HoistKind> kind = hoist_kind(typed_type(base, types), interfaces);
            if (base != nullptr && key != nullptr && key->kind() != "Slice" && (load || store) && kind.has_value() &&
                kt != nullptr && !kt->nullable && is_builtin_named(kt->id, {"int"})) {
                const std::string k = chain_key(base);
                const bool name = base->kind() == "Name";
                bool ok = !k.empty() && !(name && *kind == natpy::ir::HoistKind::List) && active_hoist(k) == nullptr &&
                          (name ? hoistable_list(k, r) : hoistable_chain(k, r));
                if (ok) {
                    auto it = std::find_if(out.begin(), out.end(), [&](const auto& h) { return h.key == k; });
                    if (it == out.end()) {
                        natpy::ir::RegionHoist h;
                        h.key = k;
                        h.kind = *kind;
                        auto tit = types.find(base);
                        h.base = tit == types.end() ? nullptr : tit->second;
                        if (h.base != nullptr) out.push_back(std::move(h));
                        it = out.end() - (h.base != nullptr ? 1 : 0);
                    }
                    if (it != out.end() && store) it->writes = true;
                }
            }
        }
        for (const auto& [fld, v] : n.fields()) {
            (void)fld;
            if (v.is_node()) {
                collect_region_hoists(v.as_node(), r, out);
            } else if (v.is_list()) {
                for (const natpy::frontend::AstValue& e : v.as_list()) {
                    if (e.is_node()) collect_region_hoists(e.as_node(), r, out);
                }
            }
        }
    }

    // ---- box guards ----

    using AffinePtr = std::shared_ptr<const natpy::ir::AffineIndex>;
    struct AffineCtx {
        TypedNode* region = nullptr;
        int region_at = 0;
        size_t max_loops = 0;   // loop variables of loops[region_at, max_loops) may vary
        std::vector<int> var_loops;
        int depth = 0;
        bool substitute = true;  // a local bound once in the region may stand for its right-hand side
    };
    static AffinePtr affine_node(natpy::ir::AffineIndex::Op op, AffinePtr l = nullptr, AffinePtr r = nullptr) {
        auto n = std::make_shared<natpy::ir::AffineIndex>();
        n->op = op;
        n->lhs = std::move(l);
        n->rhs = std::move(r);
        return n;
    }
    static bool has_var(const natpy::ir::AffineIndex* a) {
        if (a == nullptr) return false;
        if (a->op == natpy::ir::AffineIndex::Op::Var) return true;
        return has_var(a->lhs.get()) || has_var(a->rhs.get());
    }
    bool int_typed(const AstNode* e) const {
        const natpy::sema::ResolvedType* t = typed_type(e, types);
        return t != nullptr && !t->nullable && !t->is_native_cpp && is_builtin_named(t->id, {"int"});
    }
    // A value region `c.region` never changes, read once at its entry: an int name it never binds, an int field
    // chain it never stores, `len()` of a sequence it never rebinds (its size cannot change inside a region).
    AffinePtr invariant_leaf(const AstNode* e, AffineCtx& c, std::string& text) {
        auto tit = types.find(e);
        if (tit == types.end() || tit->second == nullptr) return nullptr;
        if (e->kind() == "Name") {
            const std::string n = e->string_field("id").value_or("");
            if (narrowed.count(n) != 0 || shared(n) || rebound_in(*c.region, n)) return nullptr;
            text = n;
        } else if (e->kind() == "Attribute") {
            const std::string k = chain_key(e);
            if (k.empty() || !hoistable_chain(k, *c.region)) return nullptr;
            text = k;
        } else if (builtin_name_call(e, "len", types) && e->list("keywords").empty() && e->list("args").size() == 1) {
            const AstNode* a = list_node(e->list("args")[0]);
            const std::string k = chain_key(a);
            const natpy::sema::ResolvedType* at = typed_type(a, types);
            if (k.empty() || at == nullptr || at->nullable ||
                !(hoist_kind(at, interfaces).has_value() || is_builtin_named(at->id, {"tuple", "_VarTuple", "str"}))) {
                return nullptr;
            }
            if (k.find('.') == std::string::npos ? rebound_in(*c.region, k) || narrowed.count(k) != 0
                                                  : !hoistable_chain(k, *c.region)) {
                return nullptr;
            }
            text = "len(" + k + ")";
        } else {
            return nullptr;
        }
        auto n = std::make_shared<natpy::ir::AffineIndex>();
        n->op = natpy::ir::AffineIndex::Op::Inv;
        n->inv = tit->second;
        return n;
    }
    // The value of the one binding `x = <rhs>` of `x` that precedes the current statement in a block of region
    // `c.region` enclosing it, and how many loops enclose that block; nullptr when there is none.
    const AstNode* preceding_binding(const std::string& x, size_t from_path, size_t& loops_depth) const {
        for (size_t p = path.size(); p-- > from_path;) {
            const StmtPos& pos = path[p];
            for (size_t i = 0; i < pos.index && i < pos.block->children.size(); ++i) {
                const AstNode* st = pos.block->children[i].ast;
                if (st == nullptr || st->kind() != "Assign" || st->list("targets").size() != 1) continue;
                const AstNode* t = list_node(st->list("targets")[0]);
                if (t != nullptr && t->kind() == "Name" && t->string_field("id").value_or("") == x) {
                    loops_depth = pos.loops_depth;
                    return st->child("value");
                }
            }
        }
        return nullptr;
    }
    AffinePtr affine(const AstNode* e, AffineCtx& c, std::string& text) {
        using Op = natpy::ir::AffineIndex::Op;
        if (e == nullptr || c.depth > 6 || !int_typed(e)) return nullptr;
        const std::string k = e->kind();
        if (k == "Constant") {
            std::optional<int64_t> v = e->int_field("value");
            if (!v.has_value()) return nullptr;
            auto n = std::make_shared<natpy::ir::AffineIndex>();
            n->op = Op::Const;
            n->value = *v;
            text = std::to_string(*v);
            return n;
        }
        if (k == "UnaryOp") {
            const AstNode* op = e->child("op");
            std::string t;
            ++c.depth;
            AffinePtr inner = affine(e->child("operand"), c, t);
            --c.depth;
            if (inner == nullptr || op == nullptr) return nullptr;
            if (op->kind() == "UAdd") {
                text = t;
                return inner;
            }
            if (op->kind() != "USub") return nullptr;
            text = "(-" + t + ")";
            return affine_node(Op::Neg, inner);
        }
        if (k == "BinOp") {
            const AstNode* op = e->child("op");
            if (op == nullptr) return nullptr;
            const std::string ok = op->kind();
            Op o = ok == "Add" ? Op::Add : ok == "Sub" ? Op::Sub : ok == "Mult" ? Op::Mul : Op::Const;
            if (o == Op::Const) return nullptr;
            auto it = types.find(e);
            if (it == types.end() || it->second == nullptr || it->second->annotations.resolved_dunder.has_value()) {
                return nullptr;
            }
            std::string lt, rt;
            ++c.depth;
            AffinePtr l = affine(e->child("left"), c, lt);
            AffinePtr r = l == nullptr ? nullptr : affine(e->child("right"), c, rt);
            --c.depth;
            if (l == nullptr || r == nullptr) return nullptr;
            if (o == Op::Mul && has_var(l.get()) && has_var(r.get())) return nullptr;
            text = "(" + lt + (o == Op::Add ? "+" : o == Op::Sub ? "-" : "*") + rt + ")";
            return affine_node(o, l, r);
        }
        if (k == "Name") {
            const std::string n = e->string_field("id").value_or("");
            const int j = loop_of(n, static_cast<int>(std::min(c.max_loops, loops.size())));
            if (j >= c.region_at) {
                // A range loop inside the region, its bounds fixed for the region.
                const EnclosingLoop& lp = loops[static_cast<size_t>(j)];
                if (!lp.range || lp.in_orelse || variable_rebound_in_body(lp)) return nullptr;
                const std::vector<natpy::frontend::AstValue>& args = lp.node->ast->child("iter")->list("args");
                if (args.empty() || args.size() > 2) return nullptr;
                // The bounds are emitted as written, at the region's entry: values the region never changes only,
                // no local standing for its right-hand side.
                for (const natpy::frontend::AstValue& a : args) {
                    AffineCtx bc{c.region, c.region_at, static_cast<size_t>(c.region_at), {}, c.depth + 1};
                    bc.substitute = false;
                    std::string bt;
                    AffinePtr b = affine(list_node(a), bc, bt);
                    if (b == nullptr || has_var(b.get())) return nullptr;
                }
                auto pos = std::find(c.var_loops.begin(), c.var_loops.end(), j);
                size_t idx = static_cast<size_t>(pos - c.var_loops.begin());
                if (pos == c.var_loops.end()) {
                    if (c.var_loops.size() >= 3) return nullptr;
                    c.var_loops.push_back(j);
                }
                auto v = std::make_shared<natpy::ir::AffineIndex>();
                v->op = Op::Var;
                v->var = idx;
                text = "v" + std::to_string(reinterpret_cast<uintptr_t>(lp.node));
                return v;
            }
            if (j < 0 && c.substitute && params.count(n) == 0 && bindings[n] == 1) {
                // A local bound once, earlier in a block of the region enclosing this read: its value at the read
                // is its right-hand side at a point of the same box.
                const size_t mark = loops[static_cast<size_t>(c.region_at)].path_mark;
                size_t depth = 0;
                if (const AstNode* rhs = preceding_binding(n, mark, depth)) {
                    AffineCtx sc{c.region, c.region_at, depth, c.var_loops, c.depth + 1, true};
                    std::string st;
                    AffinePtr a = affine(rhs, sc, st);
                    if (a == nullptr) return nullptr;
                    c.var_loops = sc.var_loops;
                    text = st;
                    return a;
                }
            }
            if (j >= 0 && j < c.region_at) return invariant_leaf(e, c, text);
            if (bindings[n] == 0 && params.count(n) == 0 && module == nullptr) return nullptr;
            return invariant_leaf(e, c, text);
        }
        if (k == "Attribute" || k == "Call") return invariant_leaf(e, c, text);
        return nullptr;
    }

    // Phase 3f: `L[key]` of a hoist of region `r` whose index Phase 3c/3d could not prove: when the index is affine
    // in loop variables with bounds fixed for the region, a guard tested once at the region's entry covers it.
    bool box_guard(const AstNode* key, const std::string& hoist, TypedNode* r) {
        const int at = region_index(r);
        if (at < 0) return false;
        AffineCtx c{r, at, loops.size(), {}, 0};
        std::string text;
        AffinePtr idx = affine(key, c, text);
        if (idx == nullptr) return false;
        natpy::ir::IndexBoxGuard g;
        g.hoist = hoist;
        g.index = idx;
        g.text = hoist + "|" + text;
        for (int j : c.var_loops) {
            const std::vector<natpy::frontend::AstValue>& args = loops[static_cast<size_t>(j)].node->ast->child("iter")->list("args");
            natpy::ir::BoxVar bv;
            auto stop = types.find(list_node(args.back()));
            if (stop == types.end() || stop->second == nullptr) return false;
            bv.stop = stop->second;
            if (args.size() == 2) {
                auto start = types.find(list_node(args[0]));
                if (start == types.end() || start->second == nullptr) return false;
                bv.start = start->second;
            }
            g.vars.push_back(bv);
            g.text += "|v" + std::to_string(reinterpret_cast<uintptr_t>(loops[static_cast<size_t>(j)].node));
        }
        std::vector<natpy::ir::IndexBoxGuard>& gs = r->annotations.region_box_guards;
        if (std::none_of(gs.begin(), gs.end(), [&](const auto& x) { return x.text == g.text; })) {
            if (gs.size() >= 8) return false;
            gs.push_back(std::move(g));
        }
        return true;
    }

    bool current_generator = false;

    void add_region_hoists(TypedNode& r) {
        std::vector<natpy::ir::RegionHoist> hs;
        for (const char* field : {"body", "orelse"}) {
            for (const natpy::frontend::AstValue& v : r.ast->list(field)) {
                if (v.is_node()) collect_region_hoists(v.as_node(), r, hs);
            }
        }
        for (natpy::ir::RegionHoist& h : hs) {
            active_hoists.push_back({h.key, &r, h.kind});
            r.annotations.region_hoists.push_back(std::move(h));
            ++hoisted;
        }
    }

    void mark_region_subscript(TypedNode& tn) {
        const AstNode* base = tn.ast->child("value");
        const AstNode* key = tn.ast->child("slice");
        const AstNode* ctx = tn.ast->child("ctx");
        if (base == nullptr || key == nullptr || key->kind() == "Slice") return;
        const bool load = ctx == nullptr || ctx->kind() == "Load";
        const bool store = ctx != nullptr && ctx->kind() == "Store";
        const natpy::sema::ResolvedType* kt = typed_type(key, types);
        if (!(load || store) || kt == nullptr || kt->nullable || !is_builtin_named(kt->id, {"int"})) return;
        if (store && !plain_elem_store(tn.ast)) return;
        const std::string k = chain_key(base);
        if (k.empty()) return;
        if (tn.annotations.list_index_hoisted && base->kind() == "Name") {
            // A list Phase 3c hoisted: a box guard when its index is still checked.
            if (tn.annotations.list_index_in_range || tn.annotations.list_index_guarded) return;
            TypedNode* r = active_region(k);
            if (r != nullptr && box_guard(key, k, r)) tn.annotations.list_index_guarded = true;
            return;
        }
        const ActiveHoist* h = active_hoist(k);
        if (h == nullptr) return;
        tn.annotations.list_index_hoisted = true;
        tn.annotations.hoist_key = k;
        int64_t guard = 0;
        const IndexRange range = base->kind() == "Name" ? index_in_range(key, k, region_index(h->region), guard)
                                                        : IndexRange::Unknown;
        if (range == IndexRange::InRange) {
            tn.annotations.list_index_in_range = true;
        } else if (range == IndexRange::Guarded) {
            tn.annotations.list_index_guarded = true;
            std::vector<std::pair<std::string, int64_t>>& g = h->region->annotations.region_len_guards;
            auto it = std::find_if(g.begin(), g.end(), [&](const auto& e) { return e.first == k; });
            if (it == g.end()) {
                g.emplace_back(k, guard);
            } else {
                it->second = std::max(it->second, guard);
            }
        } else if (box_guard(key, k, h->region)) {
            tn.annotations.list_index_guarded = true;
        }
    }

    void visit(TypedNode& tn, TypedNode* parent_block, size_t index) {
        // A closure body is another frame's code: its reads are not this region's.
        if (tn.kind == natpy::ir::TypedNodeKind::Lambda || tn.kind == natpy::ir::TypedNodeKind::FunctionDef) return;
        if (tn.kind == natpy::ir::TypedNodeKind::Block) {
            for (size_t i = 0; i < tn.children.size(); ++i) {
                path.push_back({&tn, i, loops.size()});
                visit(tn.children[i], &tn, i);
                path.pop_back();
            }
            return;
        }
        if (tn.kind == natpy::ir::TypedNodeKind::While && tn.ast != nullptr && tn.children.size() >= 2 &&
            !current_generator) {
            // Phase 3f: a `while` region hoists like a `for` one; it has no loop variable of its own.
            visit(tn.children[0], nullptr, 0);
            EnclosingLoop lp;
            lp.node = &tn;
            lp.block = parent_block;
            lp.stmt_index = index;
            lp.path_mark = path.size();
            const size_t active_before = active.size();
            const size_t hoists_before = active_hoists.size();
            if (is_region(tn)) add_region_hoists(tn);
            loops.push_back(lp);
            for (size_t i = 1; i < tn.children.size(); ++i) visit(tn.children[i], nullptr, 0);
            loops.pop_back();
            active.resize(active_before);
            active_hoists.resize(hoists_before);
            return;
        }
        if (tn.kind == natpy::ir::TypedNodeKind::For && tn.ast != nullptr && tn.children.size() >= 3) {
            visit(tn.children[0], nullptr, 0);  // the iterable is evaluated outside the loop
            const AstNode* tgt = tn.ast->child("target");
            EnclosingLoop lp;
            lp.node = &tn;
            lp.target = tgt != nullptr && tgt->kind() == "Name" ? tgt->string_field("id").value_or("") : std::string();
            lp.range = is_range_call(tn.ast->child("iter"), types);
            lp.block = parent_block;
            lp.stmt_index = index;
            if (lp.range && unrollable(tn)) {
                lp.unrolled = true;
                tn.annotations.unroll_full = true;
            }
            lp.path_mark = path.size();
            const size_t active_before = active.size();
            const size_t hoists_before = active_hoists.size();
            if (is_region(tn)) {
                std::vector<std::string> lists;
                for (const char* field : {"body", "orelse"}) {
                    for (const natpy::frontend::AstValue& v : tn.ast->list(field)) {
                        if (v.is_node()) collect_indexed_lists(v.as_node(), lists);
                    }
                }
                for (const std::string& l : lists) {
                    if (active_region(l) == nullptr && hoistable_list(l, tn)) {
                        active.emplace_back(l, &tn);
                        tn.annotations.region_hoisted_lists.push_back(l);
                        ++hoisted;
                    }
                }
                if (!current_generator) add_region_hoists(tn);
            }
            loops.push_back(lp);
            for (size_t i = 1; i < tn.children.size(); ++i) {
                loops.back().in_orelse = i >= 3;
                visit(tn.children[i], nullptr, 0);
            }
            loops.pop_back();
            active.resize(active_before);
            active_hoists.resize(hoists_before);
            return;
        }
        if (tn.kind == natpy::ir::TypedNodeKind::Subscript && tn.ast != nullptr && tn.children.size() >= 2) {
            const AstNode* base = tn.ast->child("value");
            const AstNode* key = tn.ast->child("slice");
            const AstNode* ctx = tn.ast->child("ctx");
            const bool load = ctx == nullptr || ctx->kind() == "Load";
            const bool store = ctx != nullptr && ctx->kind() == "Store";
            if (base != nullptr && base->kind() == "Name" && key != nullptr && key->kind() != "Slice" &&
                (load || store) && tn.children[0].type.has_value() &&
                is_builtin_named(tn.children[0].type->id, {"list"}) && !tn.children[0].type->is_generator) {
                const std::string l = base->string_field("id").value_or("");
                if (TypedNode* r = active_region(l)) {
                    const natpy::sema::ResolvedType* kt = typed_type(key, types);
                    // A store inside a region is one LoopBodyScan accepted: a plain data element (plain_elem_store).
                    if (kt != nullptr && is_builtin_named(kt->id, {"int"}) && !kt->nullable &&
                        (load || plain_elem_store(tn.ast))) {
                        tn.annotations.list_index_hoisted = true;
                        int64_t guard = 0;
                        const IndexRange range = index_in_range(key, l, region_index(r), guard);
                        tn.annotations.list_index_in_range = range == IndexRange::InRange;
                        if (range == IndexRange::Guarded) {
                            tn.annotations.list_index_guarded = true;
                            std::vector<std::pair<std::string, int64_t>>& g = r->annotations.region_len_guards;
                            auto it = std::find_if(g.begin(), g.end(), [&](const auto& e) { return e.first == l; });
                            if (it == g.end()) {
                                g.emplace_back(l, guard);
                            } else {
                                it->second = std::max(it->second, guard);
                            }
                        }
                        std::vector<std::string>& mut = r->annotations.region_mutable_lists;
                        if (store && std::find(mut.begin(), mut.end(), l) == mut.end()) mut.push_back(l);
                    }
                }
            }
        }
        // Phase 3f: a subscript of a RegionHoist, or a list subscript Phases 3c/3d left checked.
        if (tn.kind == natpy::ir::TypedNodeKind::Subscript && tn.ast != nullptr && tn.children.size() >= 2) {
            mark_region_subscript(tn);
        }
        // A read of a fixed tuple at an index proven in range (Phase 3d): no normalization, no check, and -- for a
        // homogeneous tuple -- the slot read in place. The tuple is immutable, so no region is needed.
        if (tn.kind == natpy::ir::TypedNodeKind::Subscript && tn.ast != nullptr && tn.children.size() >= 2) {
            const AstNode* ctx = tn.ast->child("ctx");
            const AstNode* key = tn.ast->child("slice");
            if ((ctx == nullptr || ctx->kind() == "Load") && key != nullptr && key->kind() == "Name") {
                const natpy::sema::ResolvedType* kt = typed_type(key, types);
                std::optional<int64_t> arity = fixed_tuple_arity(tn.ast->child("value"));
                if (arity.has_value() && kt != nullptr && is_builtin_named(kt->id, {"int"}) && !kt->nullable &&
                    tuple_index_in_range(key, *arity)) {
                    tn.annotations.tuple_index_in_range = true;
                }
            }
        }
        for (TypedNode& c : tn.children) visit(c, nullptr, 0);
        if (tn.kind == natpy::ir::TypedNodeKind::Assign && !loops.empty()) {
            const AstNode* value = tn.ast != nullptr ? tn.ast->child("value") : nullptr;
            const AstNode* base = value != nullptr && value->kind() == "Subscript" ? value->child("value") : nullptr;
            // `x = t[i]` of a homogeneous tuple local or parameter that the loop holding the statement never rebinds:
            // the tuple keeps the element for the whole loop.
            if (base != nullptr && base->kind() == "Name" && fixed_tuple_arity(base).has_value() &&
                homogeneous_tuple(base)) {
                const std::string t = base->string_field("id").value_or("");
                TypedNode* loop = loops.back().node;
                if ((params.count(t) != 0 || bindings[t] != 0) && !rebound_in(*loop, t)) maybe_borrow(tn, loop);
            }
        }
        if (tn.kind == natpy::ir::TypedNodeKind::Assign && !active.empty()) {
            const AstNode* value = tn.ast != nullptr ? tn.ast->child("value") : nullptr;
            if (value != nullptr && value->kind() == "Subscript" && value->child("value") != nullptr &&
                value->child("value")->kind() == "Name") {
                if (TypedNode* r = active_region(value->child("value")->string_field("id").value_or(""))) {
                    maybe_borrow(tn, r);
                }
            }
        }
    }
};

// The function a call resolves to exactly (a free function, a static method or a method no override can
// replace); nullptr for anything else, an overload set whose arm is not known included.
const ResolvedFunction* exact_callee(const TypedNode& call, const std::map<std::string, ResolvedInterface>& interfaces) {
    const TypedAnnotations& a = call.annotations;
    std::string key;
    if (a.callee.has_value()) {
        if (a.callee->kind != natpy::ir::CalleeRef::Kind::Function || !a.callee->exact) return nullptr;
        key = a.callee->key;
    } else if (a.callee_qualified_name.has_value()) {
        key = *a.callee_qualified_name;
    } else {
        return nullptr;
    }
    const std::string::size_type sep = key.find("::");
    if (sep == std::string::npos) return nullptr;
    auto mit = interfaces.find(key.substr(0, sep));
    if (mit == interfaces.end()) return nullptr;
    const ResolvedFunction* rf = find_resolved_function(mit->second, key.substr(sep + 2));
    if (rf == nullptr) return nullptr;
    if (!rf->overloads.empty()) {
        if (!a.selected_overload.has_value() || *a.selected_overload >= rf->overloads.size()) return nullptr;
        rf = &rf->overloads[*a.selected_overload];
    }
    return rf;
}

// A call whose callee is loop-safe (Phase 3g).
bool loop_safe_call(const AstNode* call, const std::unordered_map<const AstNode*, TypedNode*>& types,
                    const std::map<std::string, ResolvedInterface>& interfaces) {
    auto it = types.find(call);
    if (it == types.end() || it->second == nullptr) return false;
    // A construction (`C()` reaches `C.__init__`) makes an object whose release may run anything; the call's own
    // value must hold nothing to release.
    const TypedNode& n = *it->second;
    if (n.annotations.callee.has_value()) {
        const std::string& key = n.annotations.callee->key;
        if (key.size() >= 9 && key.compare(key.size() - 9, 9, ".__init__") == 0) return false;
    }
    if (n.type.has_value() && !n.type->is_none_marker && !is_inert_value(*n.type) &&
        !plain_data_type(&*n.type, interfaces)) {
        return false;
    }
    const ResolvedFunction* rf = exact_callee(n, interfaces);
    return rf != nullptr && rf->loop_safe;
}

// Phase 3g: which of the build's functions are loop-safe (ResolvedFunction::loop_safe). A candidate takes and
// returns only inert or plain data values (its receiver aside), has only constant defaults, is no generator,
// abstract slot or cached function, and its body passes the strict region scan without element stores, storing no
// attribute and calling only loop-safe functions: it can change no list, field or module variable and release
// nothing that runs user code. A greatest fixpoint over the build's functions (recursion included); imported
// functions keep the fact their interface carries.
void compute_loop_safe(std::map<std::string, TypedModule>& typed_modules,
                       std::map<std::string, ResolvedInterface>& interfaces) {
    struct Candidate {
        TypedFunctionBody* body;
        ResolvedFunction* rf;
        std::unordered_map<const AstNode*, TypedNode*> types;
    };
    std::vector<Candidate> cands;
    auto value_ok = [&](const natpy::sema::ResolvedType& t) {
        return is_inert_value(t) || plain_data_type(&t, interfaces);
    };
    for (auto& [module_name, tm] : typed_modules) {
        auto iface_it = interfaces.find(tm.dotted_name);
        if (iface_it == interfaces.end()) continue;
        for (auto& [qname, tfb] : tm.functions) {
            ResolvedFunction* rf = const_cast<ResolvedFunction*>(find_resolved_function(iface_it->second, qname));
            if (rf == nullptr) continue;
            rf->loop_safe = false;
            if (rf->is_generator || rf->is_abstract || rf->is_lru_cached || !rf->type_params.empty() ||
                rf->name == "__init__" || rf->name == "__del__") {
                continue;
            }
            bool ok = rf->returns_none || value_ok(rf->return_type);
            for (const natpy::sema::ResolvedParam& p : rf->params) {
                if (!value_ok(p.type) || (p.has_default && p.default_expr != nullptr &&
                                          p.default_expr->kind() != "Constant")) {
                    ok = false;
                }
            }
            if (!ok) continue;
            Candidate c{&tfb, rf, {}};
            index_typed_nodes(tfb.body, c.types);
            rf->loop_safe = true;
            cands.push_back(std::move(c));
        }
    }
    bool changed = true;
    while (changed) {
        changed = false;
        for (Candidate& c : cands) {
            if (!c.rf->loop_safe) continue;
            LoopBodyScan scan{c.types, interfaces, std::string()};
            const auto& types = c.types;
            scan.safe_call = [&types, &interfaces](const AstNode* call) { return loop_safe_call(call, types, interfaces); };
            for (const TypedNode& st : c.body->body.children) {
                if (st.ast != nullptr) scan.stmt(*st.ast);
            }
            if (!scan.ok || !scan.stored_attrs.empty()) {
                c.rf->loop_safe = false;
                changed = true;
            }
        }
    }
}

// `c = a.b.f` whose target may borrow the object the field holds (Phase 3i), when every parameter `c` is passed to turns
// out borrowed and S5.8 finds that nothing run up to its last use stores one of the fields.
struct FieldCursor {
    std::vector<TypedNode*> targets;  // the binding, and any `c = c.next` after it
    std::vector<std::pair<std::string, size_t>> flows;  // (callee "<mod>::<name>", slot)
};

struct FieldCursors {
    FrozenRegions& fr;
    const std::unordered_set<const AstNode*>& moved;  // the reads that take a name's reference away
    const std::unordered_set<std::string>& converted;  // the names with a read that is not the plain pointer
    TypedNode& body;
    std::vector<FieldCursor>& out;
    // The names each cursor found so far needs unchanged: those it was read through.
    std::unordered_map<std::string, std::vector<std::string>> roots;

    static bool in_closure(const AstNode& n, const std::string& name, bool inside = false) {
        if (n.kind() == "Name") return inside && n.string_field("id").value_or("") == name;
        const bool closure = inside || n.kind() == "Lambda" || n.kind() == "FunctionDef" || n.kind() == "ClassDef";
        bool found = false;
        for_each_child(n, [&](const AstNode& c) { found = found || in_closure(c, name, closure); });
        return found;
    }

    // The name a chain of plain, non-nullable field reads starts from; "" for anything else.
    std::string root_of(const TypedNode& value) const {
        const AstNode* e = value.ast;
        if (e == nullptr || e->kind() != "Attribute" || !value.annotations.conversions.empty()) return "";
        while (e != nullptr && e->kind() == "Attribute") {
            auto it = fr.types.find(e);
            const natpy::sema::ResolvedType* bt = typed_type(e->child("value"), fr.types);
            if (it == fr.types.end() || it->second == nullptr || it->second->annotations.narrowed_from.has_value() ||
                bt == nullptr || bt->nullable || bt->is_type_param || bt->is_native_cpp ||
                member_kind(fr.interfaces, bt->id, e->string_field("attr").value_or("")) != 1) {
                return "";
            }
            e = e->child("value");
        }
        const natpy::sema::ResolvedType* rt = typed_type(e, fr.types);
        if (e == nullptr || e->kind() != "Name" || rt == nullptr || rt->category != natpy::sema::TypeCategory::Reference) {
            return "";
        }
        const std::string root = e->string_field("id").value_or("");
        return fr.tracked(root) ? root : "";
    }

    void consider(TypedNode& block, size_t at) {
        TypedNode& s = block.children[at];
        if (s.kind != natpy::ir::TypedNodeKind::Assign || s.ast == nullptr || s.children.size() != 2) return;
        TypedNode& target = s.children[0];
        const TypedNode& value = s.children[1];
        if (target.ast == nullptr || target.ast->kind() != "Name" || !value.type.has_value() ||
            !is_borrowable_ref_type(*value.type)) {
            return;
        }
        const std::string c = target.ast->string_field("id").value_or("");
        const std::string root = root_of(value);
        if (root.empty() || root == c || roots.count(c) != 0 || !fr.tracked(c) || converted.count(c) != 0 ||
            fr.params.count(c) != 0 || fr.predeclared().count(c) != 0) {
            return;
        }

        std::unordered_set<const AstNode*> region;  // the statements from the binding to the last use
        for (size_t last = block.children.size(); --last > at;) {
            const AstNode* st = block.children[last].ast;
            if (st == nullptr) return;
            if (region.empty() && !mentions_name(*st, c)) continue;
            if (in_closure(*st, c)) return;
            collect_ast_nodes(*st, region);
        }
        std::vector<std::string> through = roots[root];
        through.push_back(root);
        // `c = c.next`, or another chain from where the first one starts: the same fields keep what it reads.
        std::vector<TypedNode*> targets{&target};
        std::unordered_set<const AstNode*> bindings{target.ast};
        std::function<void(TypedNode&)> rebinds = [&](TypedNode& n) {
            if (n.kind == natpy::ir::TypedNodeKind::Assign && n.children.size() == 2 && n.children[0].ast != nullptr &&
                n.children[0].ast->kind() == "Name" && n.children[0].ast->string_field("id").value_or("") == c) {
                const std::string from = root_of(n.children[1]);
                if ((from == c || from == root) && n.children[1].type->id == value.type->id) {
                    targets.push_back(&n.children[0]);
                    bindings.insert(n.children[0].ast);
                }
            }
            for (TypedNode& child : n.children) rebinds(child);
        };
        for (size_t j = at + 1; j < block.children.size(); ++j) rebinds(block.children[j]);
        if (fr.bindings[c] != static_cast<int>(bindings.size())) return;
        int args = 0;
        for (const BasicBlock& b : fr.cfg.blocks) {
            for (const Event& e : b.events) {
                const bool inside = e.site != nullptr && region.count(e.site) != 0;
                if (e.var == c) {
                    if (e.kind == Event::Kind::Def ? bindings.count(e.site) == 0 : !inside) return;
                    if (e.kind == Event::Kind::Read && e.role == ReadRole::CallArg) {
                        ++args;
                    } else if (e.kind == Event::Kind::Read && !is_deref_only_role(e.role)) {
                        return;
                    }
                } else if (inside && (e.kind == Event::Kind::Def || moved.count(e.site) != 0) &&
                           std::find(through.begin(), through.end(), e.var) != through.end()) {
                    return;  // the name the chain hangs from is bound again or given away
                }
            }
        }
        std::unordered_map<std::string, std::vector<std::pair<std::string, size_t>>> flows;
        collect_callarg_flows(body, {{c, 0}}, flows);
        if (static_cast<int>(flows[c].size()) != args) return;
        roots[c] = through;
        out.push_back({std::move(targets), flows[c]});
    }

    void visit(TypedNode& n) {
        for (size_t i = 0; i < n.children.size(); ++i) {
            if (n.kind == natpy::ir::TypedNodeKind::Block) consider(n, i);
            visit(n.children[i]);
        }
    }
};

// Phases 3b and 3c, which share the function's fresh-binding facts (FrozenRegions). Phase 3b freezes list loops
// and marks their cursors (insert_loop_cursors). Phase 3c: inside a frozen region -- a `for` whose body cannot
// change any list -- a list local or parameter that the body indexes has its storage start and length read once,
// before the loop; each `L[k]` reads the hoisted storage (with no normalization or bounds check when `k` is
// provably in range), and a local bound as `x = L[k]` and only dereferenced there holds the element's raw `T*`.
// Returns the loop cursors and the borrowed elements marked.
std::pair<int, int> insert_frozen_loops(TypedFunctionBody& tfb, const ResolvedFunction* rf, const ResolvedInterface* iface,
                                        const FunctionCfg& cfg, const SsaResult& ssa, const EscapeResult& esc,
                                        const std::unordered_map<const AstNode*, TypedNode*>& types,
                                        const std::unordered_set<std::string>& narrowed,
                                        const std::map<std::string, ResolvedInterface>& interfaces,
                                        const std::vector<std::pair<std::string, TypedNode*>>& param_reads,
                                        std::vector<FieldCursor>& field_cursors) {
    FrozenRegions fr{cfg, types, interfaces, narrowed, {}, {}, {}, {}, {}, 0, 0};
    fr.body = &tfb.body;
    fr.module = iface;
    if (rf != nullptr) {
        for (const natpy::sema::ResolvedParam& p : rf->params) fr.params.insert(p.name);
        if (!tfb.receiver_name.empty()) fr.params.insert(tfb.receiver_name);
        fr.params_known = true;
    }
    for (const TypedNode& stmt : tfb.body.children) {
        if (stmt.ast != nullptr) count_name_bindings(*stmt.ast, fr.bindings);
    }
    fr.safe_call = [&types, &interfaces](const AstNode* call) { return loop_safe_call(call, types, interfaces); };
    FreshBindings fb;
    fb.fresh = [&fr](const AstNode* t, const AstNode* value, TypedNode& loop) {
        return fr.fresh_binding(t, value, loop);
    };
    fb.fresh_target = [&fr](const AstNode* t) { return fr.declared_fresh(t); };
    std::unordered_map<std::string, bool> unaliased;
    fb.unaliased = [&](const std::string& name) {
        auto known = unaliased.find(name);
        if (known != unaliased.end()) return known->second;
        bool built = fr.params_known && fr.params.count(name) == 0 && fr.bindings[name] == 1;
        const AstNode* value = nullptr;
        for (const auto& [ast, typed] : types) {
            (void)typed;
            if (!built || ast == nullptr || (ast->kind() != "Assign" && ast->kind() != "AnnAssign")) continue;
            const std::vector<natpy::frontend::AstValue>* targets = ast->kind() == "Assign" ? &ast->list("targets") : nullptr;
            const AstNode* t = targets == nullptr ? ast->child("target")
                               : targets->size() == 1 && (*targets)[0].is_node() ? &(*targets)[0].as_node()
                                                                                 : nullptr;
            if (t != nullptr && t->kind() == "Name" && t->string_field("id").value_or("") == name) value = ast->child("value");
        }
        built = built && value != nullptr &&
                (value->kind() == "List" || value->kind() == "ListComp" || value->kind() == "Dict" ||
                 value->kind() == "DictComp" || builtin_name_call(value, "list", types) ||
                 builtin_name_call(value, "dict", types));
        for (const TypedNode& stmt : tfb.body.children) {
            built = built && (stmt.ast == nullptr || only_unaliasing_uses(*stmt.ast, nullptr, name, types));
        }
        return unaliased[name] = built;
    };
    const int cursors = insert_loop_cursors(tfb.body, cfg, ssa, esc, types, narrowed, interfaces, fb);
    freeze_dict_loops(tfb.body, types, interfaces, fb, fr.safe_call);
    fr.function_frozen_lists(tfb.body);
    fr.visit(tfb.body, nullptr, 0);
    std::unordered_set<const AstNode*> moved;
    for (const auto& [ast, typed] : types) {
        if (typed->annotations.consume == TypedAnnotations::Consume::Move) moved.insert(ast);
    }
    for (const auto& [param, read] : param_reads) moved.insert(read->ast);
    std::unordered_set<std::string> converted;
    collect_converted_names(tfb.body, converted);
    FieldCursors{fr, moved, converted, tfb.body, field_cursors, {}}.visit(tfb.body);
    return {cursors, fr.borrowed};
}

}  // namespace

AddressTaken collect_address_taken(const TypedModule& module) {
    std::unordered_set<std::string> methods;
    std::unordered_set<std::string> free_functions;
    auto collect = [&](const TypedNode& code) {
        collect_address_taken_methods(code, methods);
        std::unordered_set<const AstNode*> callees;
        collect_call_callee_nodes(code, callees);
        collect_referenced_names(code, callees, free_functions);
    };
    for (const auto& [_, body] : module.functions) collect(body.body);
    collect(module.top_level);
    for (const auto& [_, value] : module.default_values) collect(value.value);
    return AddressTaken{std::set<std::string>(methods.begin(), methods.end()),
                        std::set<std::string>(free_functions.begin(), free_functions.end())};
}

static void mark_closures_within_frame(TypedNode& node, const std::unordered_set<const AstNode*>& within) {
    if (node.ast != nullptr && within.count(node.ast) != 0) node.annotations.closure_within_frame = true;
    for (TypedNode& c : node.children) mark_closures_within_frame(c, within);
}

void run_refcount_elision(std::map<std::string, TypedModule>& typed_modules,
                          std::map<std::string, ResolvedInterface>& interfaces,
                          const natpy::cli::Config& config, const AddressTaken* address_taken,
                          const std::set<std::string>* settled_modules) {
    if (!config.refcount_opt) {
        return;
    }
    g_building_stdlib = config.no_stdlib && config.lib_name == "natpy_stdlib";
    const bool dump = dump_enabled();
    std::vector<FnBorrowFacts> borrow_facts;
    std::vector<ParamMove> param_moves;
    std::vector<FieldCursor> field_cursors;

    AddressTaken collected;
    if (address_taken == nullptr) {
        for (const auto& [module_name, tm] : typed_modules) {
            AddressTaken one = collect_address_taken(tm);
            collected.methods.insert(one.methods.begin(), one.methods.end());
            collected.free_functions.insert(one.free_functions.begin(), one.free_functions.end());
        }
        address_taken = &collected;
    }
    const std::set<std::string>& address_taken_methods = address_taken->methods;
    const std::set<std::string>& address_taken_free_functions = address_taken->free_functions;

    compute_loop_safe(typed_modules, interfaces);

    for (auto& [module_name, tm] : typed_modules) {
        auto iface_it = interfaces.find(tm.dotted_name);
        const ResolvedInterface* iface = iface_it == interfaces.end() ? nullptr : &iface_it->second;

        for (auto& [qname, tfb] : tm.functions) {
            std::unordered_map<const AstNode*, TypedNode*> types;
            index_typed_nodes(tfb.body, types);
            std::unordered_set<std::string> narrowed;
            collect_narrowed_names(tfb.body, narrowed);

            const ResolvedFunction* rf = iface != nullptr ? find_resolved_function(*iface, qname) : nullptr;

            if (!tfb.receiver_name.empty()) {
                const std::unordered_set<const AstNode*> within = closures_within_frame(tfb, rf, tfb.receiver_name);
                if (!within.empty()) mark_closures_within_frame(tfb.body, within);
            }

            FunctionCfg cfg = build_function_cfg(tfb, rf, tfb.receiver_name, types);
            SsaResult ssa = build_ssa(cfg);
            LivenessResult live = compute_liveness(cfg, ssa);
            EscapeResult esc = compute_escape(cfg, ssa);

            std::unordered_set<std::string> moved_vars;
            std::vector<std::pair<std::string, TypedNode*>> param_reads;
            int moves = insert_moves(cfg, live, tfb, types, moved_vars, param_reads);
            std::unordered_set<std::string> cursor_sources;
            int cursors = insert_cursors(cfg, ssa, esc, types, narrowed, moved_vars,
                                         rf != nullptr && rf->is_generator, cursor_sources);
            for (auto& [param, read] : param_reads) {
                if (cursor_sources.count(param) == 0) param_moves.push_back({read, tm.dotted_name, qname, param});
            }
            if (rf == nullptr || !rf->is_generator) {
                // A borrow into the coroutine frame could dangle across a suspension: generators are out.
                std::pair<int, int> frozen = insert_frozen_loops(tfb, rf, iface, cfg, ssa, esc, types, narrowed, interfaces,
                                                                param_reads, field_cursors);
                cursors += frozen.first + frozen.second;
            }

            freeze_comprehensions(tfb.body, types, interfaces, [&](const AstNode* call) {
                return loop_safe_call(call, types, interfaces);
            });

            // Phase 5: a read of a frame-bound local through a NullableRef may dereference it without the
            // retaining `unwrap()` (see mark_deref_borrow_reads). A generator keeps its locals in the coroutine
            // frame and a suspension inside the full-expression would outlive the raw pointer, so it is out.
            if (rf != nullptr && !rf->is_generator && !cfg.ref_names.empty()) {
                std::unordered_set<std::string> walrus;
                for (const TypedNode& stmt : tfb.body.children) {
                    if (stmt.ast != nullptr) collect_walrus_targets(*stmt.ast, walrus);
                }
                std::unordered_set<std::string> eligible;
                for (const std::string& n : cfg.ref_names) {
                    if (walrus.count(n) == 0 && !std::binary_search(cfg.shared_names.begin(), cfg.shared_names.end(), n)) {
                        eligible.insert(n);
                    }
                }
                if (!eligible.empty()) mark_deref_borrow_reads(tfb.body, eligible);
            }

            if (dump) {
                std::cerr << "=== refcount-elision " << module_name << " === (" << moves << " moves, "
                          << cursors << " cursors)\n"
                          << cfg.dump(&live) << dump_ssa(ssa, esc);
            }

            // Phase 4 fact-gathering: eligible functions only. A method taken
            // as a bound-method value anywhere stays Owned -- its params must
            // keep the `Ref<T>` signature the stored `std::function` expects.
            // A free function referenced by bare name anywhere (`key=my_fn`)
            // has its address taken and needs the same protection; matched by
            // bare name, since that is all a reference site carries.
            // An overload's parameters are one C++ overload's of several sharing a
            // name; borrowing is keyed by name, so every overload stays Owned.
            // A generator's frame outlives the call that created it: a borrowed `T*` would dangle.
            if (rf == nullptr || rf->is_overload || rf->is_generator || !is_eligible_fn(qname, *rf, iface, interfaces) ||
                address_taken_methods.count(tm.dotted_name + "::" + qname) != 0 ||
                (qname.find('.') == std::string::npos &&
                 address_taken_free_functions.count(qname) != 0)) {
                continue;
            }
            FnBorrowFacts f;
            f.module = tm.dotted_name;
            f.name = qname;
            std::unordered_map<std::string, size_t> param_slot;
            for (size_t i = 0; i < rf->params.size(); ++i) {
                const auto pass = rf->params[i].type.passing();
                if (pass != natpy::sema::ParamPassing::Ref && pass != natpy::sema::ParamPassing::NullableRef) {
                    continue;
                }
                if (!is_borrowable_ref_type(rf->params[i].type) || rf->params[i].has_default ||
                    rf->params[i].kind != natpy::frontend::ParamKind::PositionalOrKeyword) {
                    // Callable/tuple/type-param, or a defaulted / *args / kw-only slot: a borrowed `T*` has no
                    // default value, which also keeps a decorator wrapper's defaulted `__natpy_<attr>` metadata
                    // params (function-decorators.md §10) owning.
                    continue;
                }
                param_slot[rf->params[i].name] = i;
            }
            if (param_slot.empty()) {
                continue;
            }
            // A parameter the body rebinds in any form (`p = q`, `p = None`, `p += ...`, a tuple / `for` /
            // `with ... as` / `except ... as` target, `del p`, a walrus, a nested def or import of that name) is
            // assigned an owning handle a borrowed `T*` cannot take (and must keep the old value alive by itself),
            // so it stays an owning `Ref<T>`. Checked on the source: the CFG has no def event for some of these.
            std::unordered_set<std::string> rebound_names;
            for (const TypedNode& stmt : tfb.body.children) {
                if (stmt.ast == nullptr) continue;
                collect_scope_bindings(*stmt.ast, rebound_names);
                collect_walrus_targets(*stmt.ast, rebound_names);  // a walrus in a nested lambda, too
            }
            // A narrowed read of a `T | None` parameter that only drops the None reads the same pointer.
            std::unordered_set<std::string> converted;
            collect_converted_names(tfb.body, converted);
            std::unordered_map<std::string, std::vector<std::pair<std::string, size_t>>> flows;
            collect_callarg_flows(tfb.body, param_slot, flows);

            // Per-param use scan. A Borrowed candidate is used only through
            // `->` or as a call argument, and *every* call-argument use must
            // be a resolved free-function flow we can follow (a method call,
            // constructor call, or opaque callee could take ownership).
            std::unordered_map<std::string, bool> role_ok;
            std::unordered_map<std::string, int> callarg_uses;
            for (const auto& [pn, slot] : param_slot) {
                (void)slot;
                role_ok[pn] = true;
                callarg_uses[pn] = 0;
            }
            for (const BasicBlock& b : cfg.blocks) {
                for (const Event& e : b.events) {
                    if (e.kind != Event::Kind::Read || param_slot.count(e.var) == 0) {
                        continue;
                    }
                    if (e.role == ReadRole::CallArg) {
                        callarg_uses[e.var]++;
                    } else if (!is_deref_only_role(e.role)) {
                        role_ok[e.var] = false;
                    }
                }
            }

            for (const auto& [pn, i] : param_slot) {
                f.ref_param_idx.push_back(i);
                auto flit0 = flows.find(pn);
                const int known_flows = flit0 == flows.end() ? 0 : static_cast<int>(flit0->second.size());
                // A `global`/`nonlocal` spelling anywhere in the body (a nested def included) leaves the name
                // out of the CFG, so neither the use scan nor the escape check above saw a capture of it.
                const bool declared_shared =
                    std::binary_search(cfg.shared_names.begin(), cfg.shared_names.end(), pn);
                bool bad = !role_ok[pn] || callarg_uses[pn] != known_flows || converted.count(pn) != 0 ||
                           moved_vars.count(pn) != 0 || declared_shared || rebound_names.count(pn) != 0;
                auto pv = ssa.param_value.find(pn);
                if (pv != ssa.param_value.end() && esc.escapes(pv->second)) {
                    bad = true;  // stored / returned / containerised / captured
                }
                f.disqualified.push_back(bad);
                auto flit = flows.find(pn);
                f.callarg_of.push_back(flit == flows.end()
                                           ? std::vector<std::pair<std::string, size_t>>{}
                                           : flit->second);
            }
            borrow_facts.push_back(std::move(f));
        }
    }

    // Call-graph escape fixpoint: every eligible Ref parameter starts
    // Borrowed and monotonically retreats to Owned on any evidence of escape
    // -- a local escape, or flowing into an Owned / opaque parameter slot of
    // another call. Terminates because the lattice only moves one way.
    std::unordered_map<std::string, std::vector<bool>> owned;  // fn key -> per-ref-param "is Owned"
    for (const FnBorrowFacts& f : borrow_facts) {
        owned[fn_key(f.module, f.name)] = std::vector<bool>(f.ref_param_idx.size(), false);
    }
    // slot (ResolvedFunction param index) -> position in ref_param_idx
    std::unordered_map<std::string, std::unordered_map<size_t, size_t>> slot_to_pos;
    for (const FnBorrowFacts& f : borrow_facts) {
        auto& m = slot_to_pos[fn_key(f.module, f.name)];
        for (size_t p = 0; p < f.ref_param_idx.size(); ++p) {
            m[f.ref_param_idx[p]] = p;
        }
    }
    auto callee_slot_owned = [&](const std::string& callee_key, size_t slot) -> bool {
        const std::size_t separator = callee_key.find("::");
        if (settled_modules != nullptr && separator != std::string::npos &&
            settled_modules->count(callee_key.substr(0, separator)) != 0) {
            auto iit = interfaces.find(callee_key.substr(0, separator));
            const ResolvedFunction* rf =
                iit == interfaces.end() ? nullptr : find_resolved_function(iit->second, callee_key.substr(separator + 2));
            return rf == nullptr || slot >= rf->params.size() ||
                   rf->params[slot].ownership != natpy::sema::ParamOwnership::Borrowed;
        }
        auto oit = owned.find(callee_key);
        auto sit = slot_to_pos.find(callee_key);
        if (oit == owned.end() || sit == slot_to_pos.end()) {
            return true;  // opaque / ineligible callee -- assume it retains
        }
        auto pit = sit->second.find(slot);
        if (pit == sit->second.end()) {
            return true;  // a non-Ref slot of an eligible callee (by-value, ...) -- treat as owning
        }
        return oit->second[pit->second];
    };
    bool changed = true;
    while (changed) {
        changed = false;
        for (const FnBorrowFacts& f : borrow_facts) {
            std::vector<bool>& row = owned[fn_key(f.module, f.name)];
            for (size_t p = 0; p < f.ref_param_idx.size(); ++p) {
                if (row[p]) {
                    continue;
                }
                bool retreat = f.disqualified[p];
                for (const auto& [callee_key, slot] : f.callarg_of[p]) {
                    if (callee_slot_owned(callee_key, slot)) {
                        retreat = true;
                        break;
                    }
                }
                if (retreat) {
                    row[p] = true;
                    changed = true;
                }
            }
        }
    }

    // Write the result back into the resolved interfaces so S6 emits the
    // borrowed `T*` signature and the pointer-passing call sites.
    int borrowed_total = 0;
    for (const FnBorrowFacts& f : borrow_facts) {
        auto mit = interfaces.find(f.module);
        if (mit == interfaces.end()) {
            continue;
        }
        ResolvedFunction* fn = find_resolved_function_mut(mit->second, f.name);
        if (fn == nullptr) {
            continue;
        }
        const std::vector<bool>& row = owned[fn_key(f.module, f.name)];
        for (size_t p = 0; p < f.ref_param_idx.size(); ++p) {
            if (!row[p]) {
                fn->params[f.ref_param_idx[p]].ownership = natpy::sema::ParamOwnership::Borrowed;
                ++borrowed_total;
            }
        }
    }
    for (const FieldCursor& c : field_cursors) {
        const bool lent = std::none_of(c.flows.begin(), c.flows.end(), [&](const auto& flow) {
            const std::string::size_type sep = flow.first.find("::");
            auto mit = interfaces.find(flow.first.substr(0, sep));
            const ResolvedFunction* fn =
                mit == interfaces.end() ? nullptr : find_resolved_function(mit->second, flow.first.substr(sep + 2));
            return fn == nullptr || flow.second >= fn->params.size() ||
                   fn->params[flow.second].ownership != natpy::sema::ParamOwnership::Borrowed;
        });
        for (TypedNode* t : c.targets) t->annotations.field_cursor = lent;
    }

    // An owning parameter forwarded at its last use gives its reference up, like a local.
    for (const ParamMove& m : param_moves) {
        auto mit = interfaces.find(m.module);
        const ResolvedFunction* fn = mit == interfaces.end() ? nullptr : find_resolved_function(mit->second, m.function);
        if (fn == nullptr) continue;
        const bool owning = std::none_of(fn->params.begin(), fn->params.end(), [&](const natpy::sema::ResolvedParam& p) {
            return p.name == m.param && p.ownership == natpy::sema::ParamOwnership::Borrowed;
        });
        if (owning) m.read->annotations.consume = TypedAnnotations::Consume::Move;
    }
    if (dump) {
        std::cerr << "=== refcount-elision: " << borrowed_total << " borrowed parameters over "
                  << borrow_facts.size() << " eligible functions ===\n";
    }
}

}  // namespace natpy::analysis
