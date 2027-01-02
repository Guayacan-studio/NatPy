#include "refcount_elision.h"

#include <algorithm>
#include <cstddef>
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
#include "../sema/match_lowering.h"
#include "../sema/types.h"
#include "cfg.h"
#include "definite_assign.h"
#include "escape.h"
#include "interface_lookup.h"
#include "liveness.h"
#include "pattern_locals.h"
#include "queries.h"
#include "ssa.h"

namespace natpy::analysis {

namespace {

using natpy::frontend::AstNode;
using natpy::frontend::NameBinding;
using natpy::ir::TypedAnnotations;
using natpy::ir::TypedFunctionBody;
using natpy::ir::TypedModule;
using natpy::ir::TypedNode;
using natpy::sema::ClassInterface;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedType;

// Every expression and statement the checker typed, by its syntax. The parts of a program that are no value have no node:
// the type in `cast(T, x)`, the class in `isinstance(x, C)`, a function's own name, a call of a glue primitive
// (`__emit_cpp__`), and the code of a branch that an `isinstance` decided at compile time leaves out.
using Types = std::unordered_map<const AstNode*, TypedNode*>;

void index_typed_nodes(TypedNode& tn, Types& out) {
    if (tn.ast != nullptr) out.emplace(tn.ast, &tn);
    for (TypedNode& c : tn.children) index_typed_nodes(c, out);
}

// The type of `n`; nullopt for what is no value.
const std::optional<ResolvedType>& type_of(const AstNode& n, const Types& types) {
    static const std::optional<ResolvedType> none;
    const auto it = types.find(&n);
    return it == types.end() ? none : it->second->type;
}

// The node of `n`, which is a value the checker typed or a name a statement binds.
TypedNode& typed(const AstNode& n, const Types& types) { return *types.at(&n); }

// Locals with at least one narrowed read (nullability.md §4): each such read converts the local's
// storage where it is read, so the local is no cursor.
void collect_narrowed_names(const TypedNode& tn, std::unordered_set<std::string>& narrowed) {
    if (tn.kind == natpy::ir::TypedNodeKind::Name && tn.annotations.narrowed_from.has_value()) {
        narrowed.insert(name_read(tn.ast));
    }
    for (const TypedNode& c : tn.children) {
        collect_narrowed_names(c, narrowed);
    }
}

// Locals with a narrowed read that no pointer to the object can stand for: a value out of an `object`, a variance view; and,
// unless `downcasts`, a downcast.
void collect_converted_names(const TypedNode& tn, std::unordered_set<std::string>& converted, bool downcasts = false) {
    if (tn.kind == natpy::ir::TypedNodeKind::Name && tn.annotations.narrowed_from.has_value()) {
        const std::vector<natpy::ir::Conversion>& steps = tn.annotations.narrowing.steps();
        const bool pointer = steps.size() == 1 && (steps[0].kind == natpy::ir::ConversionKind::Unwrap ||
                                                   (downcasts && steps[0].kind == natpy::ir::ConversionKind::Downcast));
        if (!pointer) converted.insert(name_read(tn.ast));
    }
    for (const TypedNode& c : tn.children) collect_converted_names(c, converted, downcasts);
}

// Every name bound by a walrus (`(x := ...)`) anywhere in the source subtree, nested defs and
// lambdas included (a comprehension's walrus binds the enclosing function's name).
void collect_walrus_targets(const AstNode& n, std::unordered_set<std::string>& out) {
    if (n.kind() == "NamedExpr") out.insert(name_read(&n.node("target")));
    for_each_child(n, [&](const AstNode& c) { collect_walrus_targets(c, out); });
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
    if (tn.kind == natpy::ir::TypedNodeKind::Name && eligible.count(name_read(tn.ast)) != 0) {
        tn.annotations.deref_borrow_read = true;
        ++marked;
    }
    for (TypedNode& c : tn.children) {
        marked += mark_deref_borrow_reads(c, eligible);
    }
    return marked;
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

// The reads no move may take: a name a loop reads through a raw pointer while it runs -- what it iterates, what it
// subscripts (`x = t[i]` may borrow the element) -- and which the loop does not bind itself. Such a read can only be a
// last use on a way out of the loop, where a cursor or a hoisted storage may still be read after it.
void collect_loop_held_reads(const AstNode& n, const std::unordered_set<std::string>& held,
                             std::unordered_set<const AstNode*>& out) {
    if (n.kind() == "Name") {
        if (held.count(name_read(&n)) != 0) out.insert(&n);
        return;
    }
    if (n.kind() != "For" && n.kind() != "While") {
        for_each_child(n, [&](const AstNode& c) { collect_loop_held_reads(c, held, out); });
        return;
    }
    std::unordered_set<std::string> inner = held;
    std::function<void(const AstNode&, bool)> names = [&](const AstNode& e, bool base) {
        if (e.kind() == "Name") {
            if (base) inner.insert(name_read(&e));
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
// count marked (for the debug dump). `borrows`: the locals that own nothing. `param_reads` gets the parameters' own last uses as call arguments.
int insert_moves(const FunctionCfg& cfg, const LivenessResult& live, const TypedFunctionBody& tfb, const Types& types,
                 const std::map<std::string, natpy::ir::TypedAnnotations::Storage>& borrows,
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
        collect_loop_held_reads(*stmt.ast, {}, held);
    }
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.kind != Event::Kind::Read || !live.is_true_last_use(&e)) {
                continue;
            }
            if (!is_move_sink(e.role) || e.repeated || reads[{e.statement, e.var}] != 1 || held.count(e.site) != 0) {
                continue;
            }
            const std::optional<ResolvedType>& type = type_of(*e.site, types);
            if (!type.has_value()) continue;
            if (borrows.count(e.var) != 0) continue;
            TypedNode& read = typed(*e.site, types);
            // The checker may have made another expression of the name (`return self` as a `Callable`), and a value type's
            // variable holds no reference.
            const std::optional<ResolvedType>& stored =
                read.annotations.narrowed_from.has_value() ? read.annotations.narrowed_from : type;
            if (read.kind != natpy::ir::TypedNodeKind::Name ||
                stored->category == natpy::sema::TypeCategory::Value) {
                continue;
            }
            // A reference *parameter* passed as a call argument is left for
            // Phase 4 to borrow -- moving it here would preclude the (better)
            // `T*` borrowed-parameter lowering. A local in the same position
            // still moves.
            const bool is_param = std::find(cfg.ref_param_names.begin(), cfg.ref_param_names.end(), e.var) !=
                                  cfg.ref_param_names.end();
            if (e.role == ReadRole::CallArg && is_param) {
                if (e.var != tfb.receiver_name) param_reads.emplace_back(e.var, &read);
                continue;
            }
            read.annotations.consume = TypedAnnotations::Consume::Move;
            moved_vars.insert(e.var);
            ++marked;
        }
    }
    return marked;
}

// Phase 3: mark a local that only borrows a parameter it never outlives and
// never lets escape as a cursor -- S6b emits a bare `T* c = p.operator->();`
// (no handle, no retain, no release). v1 restricts the source to a Ref
// parameter and every use of the cursor to a `->` dereference, which also keeps it from escaping.
int insert_cursors(const FunctionCfg& cfg, const Types& types, const std::unordered_set<std::string>& narrowed,
                   const std::unordered_set<std::string>& moved_vars, bool is_generator,
                   std::unordered_set<std::string>& sources) {
    if (is_generator) {
        return 0;  // a borrow into the coroutine frame can dangle after suspension
    }
    // A parameter is a safe cursor source when it is never reassigned and
    // never moved-from anywhere in the body.
    std::unordered_set<std::string> safe_source(cfg.ref_param_names.begin(), cfg.ref_param_names.end());
    for (const std::string& n : moved_vars) {
        safe_source.erase(n);
    }

    // Count Defs per local name (a cursor must be single-bound) and gather
    // every use event per name.
    std::unordered_map<std::string, int> def_count;
    std::unordered_map<std::string, std::vector<const Event*>> uses_of;
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.kind != Event::Kind::Def) {
                uses_of[e.var].push_back(&e);
                continue;
            }
            def_count[e.var]++;
            if (e.site != nullptr) safe_source.erase(e.var);  // not the entry Def: a reassignment
        }
    }

    int marked = 0;
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            // The value must be a bare Name that is a safe-source parameter.
            if (e.kind != Event::Kind::Def || e.site == nullptr) continue;
            const std::string source = name_read(e.def_value);
            if (safe_source.count(source) == 0 || def_count[e.var] != 1 || narrowed.count(e.var) != 0) continue;
            if (!is_borrowable_ref_type(type_of(*e.def_value, types).value())) continue;
            const std::vector<const Event*>& uses = uses_of[e.var];
            if (!std::all_of(uses.begin(), uses.end(), [](const Event* u) { return is_deref_only_role(u->role); })) {
                continue;
            }
            typed(*e.site, types).annotations.storage = TypedAnnotations::Storage::Borrow;
            sources.insert(source);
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

// ---- Phase 4: borrowed parameters -----------------------------------------

// Per eligible function, the facts the call-graph fixpoint needs about
// each of its Ref/NullableRef parameters.
struct FnBorrowFacts {
    std::string key;  // "<module>::<name>", as CalleeRef::key
    struct Param {
        size_t slot = 0;            // index into ResolvedFunction::params
        bool disqualified = false;  // hard-out (escapes locally, ...)
        std::vector<std::pair<std::string, size_t>> flows;  // the (callee key, slot) pairs it is passed to
    };
    std::vector<Param> params;
};

// A `@final` class's own, statically-dispatched instance method: no subclass
// can exist (C++ `final`) and no base declares it, so its one C++ signature
// is private and safe to give the borrowed `T*` convention. A member template
// is private in exactly the same sense -- every instantiation is reachable
// only through this one declaration -- so a method whose own type parameters all
// come from bare `Enum`/`IntEnum`/`StrEnum` parameter annotations (value-vs-reference.md §7)
// stays eligible: such a parameter is a flat, by-value enum struct that can neither alias nor
// retain what the others carry. Any other type parameter keeps the whole method Owned, since an
// opaque `T` slot has no `T*` spelling for the analysis to reason about.
bool is_final_static_dispatch_method(const ResolvedFunction& rf, const ClassInterface& ci, const Interfaces& interfaces) {
    if (rf.is_classmethod || rf.is_abstract || !ci.is_final || !ci.type_params.empty() ||
        rf.name.starts_with("__") ||  // dunders / synthesized accessors keep the standard convention
        !std::all_of(rf.type_params.begin(), rf.type_params.end(),
                     [](const natpy::sema::ResolvedTypeParam& tp) { return natpy::sema::enum_bound_of(tp).has_value(); })) {
        return false;
    }
    return std::none_of(ci.bases.begin(), ci.bases.end(), [&](const natpy::sema::ResolvedBase& b) {
        const ClassInterface* base = find_class(interfaces, b.id);
        return base == nullptr || chain_declares(interfaces, *base, rf.name);
    });
}

// A free function, a `@staticmethod`, or a `@final` class's statically-
// dispatched instance method is a borrowed-parameter candidate. Overridable
// methods, classmethods and constructors carry an override set / receiver
// convention and stay Owned. `owner` is a method's class.
bool is_eligible_fn(const ResolvedFunction& rf, const ClassInterface* owner, const Interfaces& interfaces) {
    if (rf.is_lru_cached) return false;  // the cache key holds every argument
    return owner == nullptr || rf.is_static || is_final_static_dispatch_method(rf, *owner, interfaces);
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
    if (is_kind(tn.ast, "Call") && tn.annotations.callee_may_borrow) {
        const std::vector<const AstNode*>& in_order = tn.annotations.call_binding.value().args_in_param_order;
        for (size_t slot = 0; slot < in_order.size(); ++slot) {
            const std::string name = name_read(in_order[slot]);
            if (param_slot.count(name) != 0) out[name].push_back({tn.annotations.callee.value().key, slot});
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
    if (is_kind(tn.ast, "Call")) out.insert(&tn.ast->node("func"));
    for (const TypedNode& c : tn.children) {
        collect_call_callee_nodes(c, out);
    }
}

// The name, attribute or subscript `n` reads what it names: it is no target of a store or a `del`.
bool is_load(const AstNode& n) { return n.node("ctx").kind() == "Load"; }

void collect_referenced_names(const TypedNode& tn, const std::unordered_set<const AstNode*>& callees,
                              std::unordered_set<std::string>& out) {
    // A typed Name is a variable (a local or module variable of the same spelling), not a function
    // reference: the checker leaves a function named as a value untyped, except an overload
    // captured into a Callable slot, which carries that slot's type.
    if (is_kind(tn.ast, "Name") && is_load(*tn.ast) && callees.count(tn.ast) == 0 &&
        (!tn.type.has_value() || tn.annotations.selected_overload_value.has_value())) {
        out.insert(name_read(tn.ast));
    }
    for (const TypedNode& c : tn.children) {
        collect_referenced_names(c, callees, out);
    }
}

// ---- Phase 3b: loop cursors ------------------------------------------------

// `sub` is `x[k]` with a non-nullable int `k`: no slice, no tuple.
bool int_indexed(const AstNode& sub, const Types& types) {
    return is_builtin_value(type_of(sub.node("slice"), types), {"int"});
}

// The positional argument `i` of `call`, which has one.
const AstNode& argument(const AstNode& call, size_t i) { return call.list("args").at(i).as_node(); }

// `call` is `name(...)` spelled as a bare name that the checker resolved to the builtin of that name: no local
// and no module-level function, variable, class or import rebinds it (TypedAnnotations::callee_name_rebound).
// Deciding by the spelling alone would take `from helpers import grow as len` for the builtin.
bool builtin_name_call(const AstNode& call, const char* name, const Types& types) {
    if (call.kind() != "Call" || !is_name(&call.node("func"), name)) return false;
    const auto it = types.find(&call);
    // The arguments of a call with a `*spread` are not the ones its AST lists.
    return it != types.end() && !it->second->annotations.callee_name_rebound &&
           it->second->annotations.expanded_args == nullptr;
}

// A value whose operators, comparisons, formatting, hashing and truth test never run user code.
// A `cython.*` numeric scalar (`cython.double`, `cython.int`, `cython.libc.stdint.uint32_t`, `cython.bint`, ...): a
// C++ arithmetic value with no handle, whose operators are the C++ builtin ones (primitives.md §1). Not a pointer,
// a libcpp container or iterator, a function or `void`.
bool is_native_numeric_id(const natpy::sema::TypeId& id) {
    return natpy::sema::find_native_scalar(id) != nullptr;
}

bool is_inert_value(const ResolvedType& t) {
    if (t.is_none_marker) return true;
    if (t.is_type_param || t.is_generator) return false;
    // A native numeric scalar is as inert as a Python `float` -- `from cython import double as float` makes every
    // `float` of a module one.
    if (natpy::sema::is_native_cpp(t)) return !t.nullable && is_native_numeric_id(t.id);
    return is_builtin_named(t.id, {"int", "float", "bool", "str"});
}

// The stdlib's own `array.array`, not a project's class of that name.
bool is_stdlib_array(const std::optional<ResolvedType>& t, const Interfaces& interfaces) {
    return is_class(t, "array", "array") && interfaces.at("array").from_stdlib;
}

// The kind of a sequence a frozen region may hoist (Phase 3f): a builtin `list`, `bytes`, `bytearray`, or the
// stdlib's `array`; none for anything else (a nullable one included).
std::optional<natpy::ir::HoistKind> hoist_kind(const std::optional<ResolvedType>& t, const Interfaces& interfaces) {
    if (is_builtin_value(t, {"list"})) return natpy::ir::HoistKind::List;
    if (is_builtin_value(t, {"bytes"})) return natpy::ir::HoistKind::Bytes;
    if (is_builtin_value(t, {"bytearray"})) return natpy::ir::HoistKind::ByteArray;
    if (is_stdlib_array(t, interfaces)) return natpy::ir::HoistKind::Array;
    return std::nullopt;
}

// The plain field `attr` of class `id` (searching its bases); null for a property (its getter is a call), a method or an
// unknown name.
const natpy::sema::ResolvedField* plain_field(const Interfaces& interfaces, const natpy::sema::TypeId& id,
                                              const std::string& attr) {
    const ClassInterface* ci = find_class(interfaces, id);
    if (ci == nullptr) return nullptr;
    for (const natpy::sema::PropertyInfo& p : ci->properties) {
        if (p.name == attr) return nullptr;
    }
    for (const natpy::sema::ResolvedField& f : ci->fields) {
        if (f.name == attr) return &f;
    }
    for (const natpy::sema::ResolvedBase& b : ci->bases) {
        if (const natpy::sema::ResolvedField* f = plain_field(interfaces, b.id, attr)) return f;
    }
    return nullptr;
}

// The plain field that the attribute `x.f` reads or stores, or null.
const natpy::sema::ResolvedField* accessed_field(const AstNode& attribute, const Types& types,
                                                 const Interfaces& interfaces) {
    const std::optional<ResolvedType>& owner = type_of(attribute.node("value"), types);
    if (!owner.has_value() || owner->is_type_param) return nullptr;
    return plain_field(interfaces, owner->id, attribute.string_field("attr").value());
}

bool declares_method(const ClassInterface& ci, std::initializer_list<std::string_view> names) {
    return std::any_of(ci.methods.begin(), ci.methods.end(), [&](const ResolvedFunction& m) {
        return std::find(names.begin(), names.end(), m.name) != names.end();
    });
}

// Releasing a value of this type can run no code a program could observe or that could touch a list: a
// builtin scalar, a builtin or native container of such values, a raw pointer (it owns nothing), or a class nothing can
// subclass (`@final`, a `@value_type`) that has, bases included, no `__del__`, no C++ members of its own and only such
// fields. Not judged by the class's own members alone: a subclass declared in a module that imports this one may add a
// `__del__` that no compilation of this module can see (store-effects.md §2). A type that contains itself gives false.
bool release_safe(const natpy::sema::TypeId& id, const Interfaces& interfaces, int depth = 0) {
    if (depth > 16 || id.is_type_param) return false;
    auto items_safe = [&] {
        return std::all_of(id.args.begin(), id.args.end(),
                           [&](const natpy::sema::TypeId& a) { return release_safe(a, interfaces, depth + 1); });
    };
    if (natpy::sema::is_native_cpp_module(id.module)) return id.name == "pointer" || items_safe();
    if (is_builtin_named(id, {"int", "float", "bool", "str", "bytes", "None", "range", "slice"})) return true;
    if (is_builtin_named(id, {"list", "dict", "set", "frozenset", "tuple", "_VarTuple"})) return items_safe();
    const ClassInterface* ci = find_class(interfaces, id);
    if (ci == nullptr || !(ci->is_final || ci->is_value_type) || !ci->type_params.empty()) return false;
    const auto chain = class_chain(interfaces, *ci);
    return chain.has_value() && std::all_of(chain->begin(), chain->end(), [&](const ClassInterface* c) {
               return c->emit_cpp.empty() && !declares_method(*c, {"__del__"}) &&
                      std::all_of(c->fields.begin(), c->fields.end(), [&](const natpy::sema::ResolvedField& f) {
                          return release_safe(f.type.id, interfaces, depth + 1);
                      });
           });
}

bool plain_data_id(const natpy::sema::TypeId& id, const Interfaces& interfaces);

// `t` is stored as plain data: a generator handle is none, whatever it yields.
bool plain_data_type(const ResolvedType& t, const Interfaces& interfaces) {
    return !t.is_generator && plain_data_id(t.id, interfaces);
}

// The class `ci` and its bases are plain data: a non-generic `@value_type` (no enum is one) with no C++ members of its own, no
// user code in its construction or destruction (`__init__`, `__post_init__`, `__del__`) and only plain
// data fields.
bool plain_data_class(const ClassInterface& ci, const Interfaces& interfaces) {
    const auto chain = class_chain(interfaces, ci);
    return chain.has_value() && std::all_of(chain->begin(), chain->end(), [&](const ClassInterface* c) {
               return c->is_value_type && c->type_params.empty() &&
                      c->emit_cpp.empty() && !declares_method(*c, {"__init__", "__post_init__", "__del__"}) &&
                      std::all_of(c->fields.begin(), c->fields.end(), [&](const natpy::sema::ResolvedField& f) {
                          return plain_data_type(f.type, interfaces);
                      });
           });
}

// Plain data (refcount-elision.md Phase 3c, element stores): a value that holds no handle, nothing with a
// destructor and nothing a store could release -- `int`/`float`/`bool`, a fixed `tuple` of plain data, or a
// plain_data_class `@value_type`. A `| None` of one is a `std::optional` of it, plain data too. Overwriting a list
// slot of such a type copies bytes into the slot: it releases nothing and never reallocates the list's storage.
bool plain_data_id(const natpy::sema::TypeId& id, const Interfaces& interfaces) {
    if (id.is_type_param) return false;
    if (is_native_numeric_id(id) || is_builtin_named(id, {"int", "float", "bool"})) return true;
    if (is_builtin_named(id, "tuple")) {
        return std::all_of(id.args.begin(), id.args.end(),
                           [&](const natpy::sema::TypeId& a) { return plain_data_id(a, interfaces); });
    }
    const ClassInterface* ci = find_class(interfaces, id);
    return ci != nullptr && plain_data_class(*ci, interfaces);
}

// A builtin `list` whose elements are plain data: a store into one releases nothing.
bool plain_data_list(const std::optional<ResolvedType>& t, const Interfaces& interfaces) {
    return is_builtin_value(t, {"list"}) && plain_data_id(t->id.args.at(0), interfaces);
}

// Whether a loop body provably never removes an element from any list nor runs user code that
// could (a dunder, a property getter, an opaque call, a `__del__` triggered by dropping a handle)
// -- the condition for reading a list element through a bare `T*` for the whole iteration. A
// conservative allowlist: anything it does not recognise fails.
struct LoopBodyScan {
    const Types& types;
    const Interfaces& interfaces;
    std::string source;
    bool ok = true;
    // Every release is judged by release_safe: a store whose old value may be released must hold a type nothing can
    // subclass with a `__del__`, unless `fresh` says the store releases nothing inside the loop (a local declared
    // afresh there from an element its list keeps alive, a cursor copy into a deferred-ownership local).
    std::function<bool(const AstNode& target, const AstNode& value)> fresh;
    // Phase 3c regions only: an element store `L[k] = v` or `L[k] op= v` this accepts (a plain_data element, an int
    // index) leaves every list's storage and length as they were and releases nothing, and the region may keep it.
    // Unset, any subscript store fails the scan. With it set the scan also accepts plain_data_ctor calls.
    std::function<bool(const AstNode& subscript)> elem_store;
    // Phase 3g: a call of a user function proven loop-safe (ResolvedFunction::loop_safe) with inert or plain data
    // arguments changes no list, stores no field and releases nothing that could. Unset, any user call fails.
    std::function<bool(const AstNode& call)> safe_call;
    // Phase 3h: a nested comprehension over builtin containers is scanned too. Unset, any fails the scan: it lowers to
    // a closure, which no region may hold.
    bool comprehensions = false;
    // Phases 3b and 3h, whose scan answers for one container only, the one the loop reads: an `append` to a list, or a
    // store into a dict whose old value releases nothing observable, passes when this says that one is another.
    std::function<bool(const AstNode& container)> other;
    // The attribute names the scanned code stores (`x.f = v`, `x.f op= v`): a field chain the region hoists must
    // name none of them.
    std::set<std::string> stored_attrs;

    const std::optional<ResolvedType>& type(const AstNode& n) const { return type_of(n, types); }

    // `C(a, b, ...)`: the synthesized constructor of a plain_data class with every field passed positionally (so no
    // field default is evaluated): it builds a value out of its arguments and runs no user code.
    bool plain_data_ctor(const AstNode& call) const {
        const TypedAnnotations& a = typed(call, types).annotations;
        if (!a.callee.has_value() || a.callee->kind != natpy::ir::CalleeRef::Kind::SynthesizedDataclassCtor ||
            a.expanded_args != nullptr) {
            return false;
        }
        const ClassInterface& ci = *find_class(interfaces, type(call).value().id);
        if (!plain_data_class(ci, interfaces)) return false;
        size_t fields = 0;
        const auto chain = class_chain(interfaces, ci);
        for (const ClassInterface* c : *chain) fields += c->fields.size();
        return fields == call.list("args").size();
    }

    // `cython.pointer[T]` to a native number or a plain data `@value_type` (refcount-elision.md Phase 3f).
    bool plain_pointer(const std::optional<ResolvedType>& t) const {
        return is_class(t, "cython", "pointer") && plain_data_id(t->id.args.at(0), interfaces);
    }
    bool inert(const AstNode& n) const {
        const std::optional<ResolvedType>& t = type(n);
        return t.has_value() && is_inert_value(*t);
    }
    bool all_inert(const AstNode& n, const char* field) const {
        for (const AstNode& v : n.nodes(field)) {
            if (!inert(v)) return false;
        }
        return true;
    }
    // The call resolves to one of the stdlib `math` module's numeric functions.
    bool is_inert_math_call(const AstNode& call) const {
        static const std::set<std::string> kMath = {
            "sqrt", "cbrt", "sin",  "cos",   "tan",   "asin",     "acos",     "atan",     "atan2", "sinh",
            "cosh", "tanh", "asinh", "acosh", "atanh", "exp",     "exp2",     "expm1",    "log",   "log2",
            "log10", "log1p", "fabs", "floor", "ceil", "trunc",   "copysign", "hypot",    "pow",   "fmod",
            "radians", "degrees", "isnan", "isinf", "isfinite", "erf", "erfc", "fma", "remainder", "ldexp"};
        const TypedAnnotations& a = typed(call, types).annotations;
        const std::string key = a.callee.has_value() ? a.callee->key : "";
        // The stdlib's `math`, by origin: a project's own `math.py` shadows it under the same name, and its `sqrt`
        // may do anything.
        if (!key.starts_with("math::") || !interfaces.at("math").from_stdlib) return false;
        return kMath.count(natpy::sema::split_overload_body_key(key.substr(6)).first) != 0;
    }
    // `x in c` / `x not in c` over a builtin container of inert items: it hashes and compares inert values.
    bool inert_membership(const AstNode& compare) const {
        if (compare.list("ops").size() != 1) return false;
        const std::string& op = compare.list("ops")[0].as_node().kind();
        if (op != "In" && op != "NotIn") return false;
        const std::optional<ResolvedType>& ct = type(compare.list("comparators")[0].as_node());
        return is_builtin_value(ct, {"list", "_VarTuple", "set", "frozenset", "dict"}) &&
               is_builtin_named(ct->id.args.at(0), {"int", "float", "bool", "str"}) && inert(compare.node("left"));
    }
    // `d.items()`, `d.keys()` or `d.values()` of a builtin `dict`.
    bool dict_view_call(const AstNode& call) const {
        if (call.kind() != "Call" || call.node("func").kind() != "Attribute") return false;
        const std::string attr = call.node("func").string_field("attr").value();
        return (attr == "items" || attr == "keys" || attr == "values") &&
               is_builtin_value(type(call.node("func").node("value")), {"dict"});
    }
    // What a `for` clause iterates: reading it to the end runs no user code.
    void iterable(const AstNode& it) {
        if (dict_view_call(it)) return expr(it.node("func").node("value"));
        if (!builtin_name_call(it, "range", types) &&
            !is_builtin_value(type(it), {"list", "_VarTuple", "tuple", "str", "set", "frozenset", "dict"})) {
            ok = false;
        }
        expr(it);
    }
    // What clause `at` of a comprehension runs for each of its items: its conditions, the later clauses, the element.
    // `hashed`: a generator expression whose items go straight into a set.
    void comprehension_from(const AstNode& comp, size_t at, bool hashed = false) {
        const std::vector<natpy::frontend::AstValue>& gens = comp.list("generators");
        for (size_t i = at; i < gens.size() && ok; ++i) {
            const AstNode& g = gens[i].as_node();
            if (i > at) iterable(g.node("iter"));
            if (!all_inert(g, "ifs")) ok = false;
            exprs(g, "ifs");
        }
        // A set or a dict hashes its keys, and a dict drops the value an equal key had.
        if (comp.kind() == "DictComp") {
            if (!inert(comp.node("key")) || !droppable(type(comp.node("value")))) ok = false;
            expr(comp.node("key"));
            expr(comp.node("value"));
        } else {
            if ((hashed || comp.kind() == "SetComp") && !inert(comp.node("elt"))) ok = false;
            expr(comp.node("elt"));
        }
    }
    // `any`, `all`, `sum`, `min` or `max` over one comprehension of inert elements.
    bool inert_fold(const AstNode& call, const std::string& name) const {
        static const std::set<std::string> kFolds = {"any", "all", "sum", "min", "max"};
        if (!comprehensions || kFolds.count(name) == 0 || call.list("args").size() != 1) return false;
        const AstNode& items = argument(call, 0);
        return (items.kind() == "GeneratorExp" || items.kind() == "ListComp") && inert(items.node("elt"));
    }
    void exprs(const AstNode& n, const char* field) {
        for (const AstNode& v : n.nodes(field)) expr(v);
    }
    void optional_expr(const AstNode* e) {
        if (e != nullptr) expr(*e);
    }

    void expr(const AstNode& e) {
        if (!ok) return;
        const std::string& k = e.kind();
        if (k == "Constant" || k == "Name") return;
        if (k == "Attribute") {
            if (accessed_field(e, types, interfaces) == nullptr) ok = false;
            expr(e.node("value"));
        } else if (k == "BinOp") {
            if (!inert(e.node("left")) || !inert(e.node("right"))) ok = false;
            expr(e.node("left"));
            expr(e.node("right"));
        } else if (k == "UnaryOp") {
            if (!inert(e.node("operand"))) ok = false;
            expr(e.node("operand"));
        } else if (k == "BoolOp") {
            if (!all_inert(e, "values")) ok = false;
            exprs(e, "values");
        } else if (k == "Compare") {
            bool identity_only = true;
            for (const AstNode& op : e.nodes("ops")) {
                if (op.kind() != "Is" && op.kind() != "IsNot") identity_only = false;
            }
            if (!identity_only && !inert_membership(e) && !(inert(e.node("left")) && all_inert(e, "comparators"))) {
                ok = false;
            }
            expr(e.node("left"));
            exprs(e, "comparators");
        } else if (k == "IfExp") {
            if (!inert(e.node("test"))) ok = false;
            expr(e.node("test"));
            expr(e.node("body"));
            expr(e.node("orelse"));
        } else if (k == "Subscript") {
            const std::optional<ResolvedType>& base = type(e.node("value"));
            const bool dict_inert_key = is_builtin(base, {"dict"}) && inert(e.node("slice"));
            if (!is_builtin(base, {"list", "_VarTuple", "tuple", "str", "bytes", "bytearray"}) &&
                !is_stdlib_array(base, interfaces) && !dict_inert_key && !plain_pointer(base)) {
                ok = false;
            }
            expr(e.node("value"));
            expr(e.node("slice"));
        } else if (k == "Slice") {
            optional_expr(e.child("lower"));
            optional_expr(e.child("upper"));
            optional_expr(e.child("step"));
        } else if (k == "Call") {
            if (builtin_name_call(e, "isinstance", types)) return expr(argument(e, 0));  // the other one names classes
            if (!call_runs_no_user_code(e)) ok = false;
            if (e.node("func").kind() == "Attribute") expr(e.node("func").node("value"));
            exprs(e, "args");
        } else if (comprehensions && (k == "ListComp" || k == "SetComp" || k == "DictComp" || k == "GeneratorExp")) {
            iterable(e.list("generators")[0].as_node().node("iter"));
            comprehension_from(e, 0);
        } else if (k == "JoinedStr") {
            exprs(e, "values");
        } else if (k == "FormattedValue") {
            if (!inert(e.node("value"))) ok = false;
            expr(e.node("value"));
            optional_expr(e.child("format_spec"));
        } else if (k == "List" || k == "Tuple" || k == "Set") {
            exprs(e, "elts");
        } else {
            ok = false;  // a starred item, a lambda, a walrus, ...
        }
    }

    // The call itself, its receiver and its arguments aside.
    bool call_runs_no_user_code(const AstNode& e) const {
        if (types.count(&e) == 0 || !e.list("keywords").empty()) return false;
        const AstNode& f = e.node("func");
        if (f.kind() == "Name" && !type(f).has_value() && !typed(e, types).annotations.callee_name_rebound) {
            static const std::set<std::string> kInertBuiltins = {"abs", "min", "max", "int", "float",
                                                                 "bool", "str", "round", "range", "print"};
            const std::string name = name_read(&f);
            if (name == "len") {
                const std::optional<ResolvedType>& sized = type(argument(e, 0));
                return is_builtin(sized, {"list", "_VarTuple", "tuple", "str", "dict", "set", "bytes", "bytearray"}) ||
                       is_stdlib_array(sized, interfaces);
            }
            if (inert_fold(e, name)) return true;
            if (kInertBuiltins.count(name) != 0) return all_inert(e, "args");
        }
        if (f.kind() == "Attribute") {
            const AstNode& receiver = f.node("value");
            const std::optional<ResolvedType>& rt = type(receiver);
            const std::string attr = f.string_field("attr").value();
            if (other && attr == "append" && is_builtin(rt, {"list"}) && other(receiver)) return true;
            if (other && attr == "add" && is_builtin(rt, {"set"})) return all_inert(e, "args");
            if (is_builtin(rt, {"str"}) || (attr == "get" && is_builtin(rt, {"dict"}) && inert(e))) {
                return all_inert(e, "args");
            }
        }
        // A numeric function of the stdlib's `math` (`math.sqrt(d2)`, `from math import sqrt`) over
        // inert arguments: it reads its numbers and returns one, with no handle, field or list in reach.
        if (is_inert_math_call(e)) return all_inert(e, "args");
        // Inside a region that may store plain data elements: building one (`Body(x, y, vx)`). A loop-safe user function
        // (Phase 3g); a method's receiver is only read. Both over inert or plain data arguments (a nested value, a tuple
        // of numbers).
        if ((elem_store && plain_data_ctor(e)) || (safe_call && safe_call(e))) {
            for (const AstNode& a : e.nodes("args")) {
                const std::optional<ResolvedType>& t = type(a);
                if (!t.has_value() || !(is_inert_value(*t) || plain_data_type(*t, interfaces))) return false;
            }
            return true;
        }
        return false;
    }

    // `d[k]` of another builtin `dict`, hashed by an inert key, whose values release nothing observable.
    bool dict_slot(const AstNode& subscript) const {
        const std::optional<ResolvedType>& dict = type(subscript.node("value"));
        return other && is_builtin_value(dict, {"dict"}) && other(subscript.node("value")) &&
               release_safe(dict->id.args.at(1), interfaces) && inert(subscript.node("slice"));
    }

    // Dropping a value of this type runs nothing observable.
    bool droppable(const std::optional<ResolvedType>& t) const {
        return t.has_value() && (is_inert_value(*t) || release_safe(t->id, interfaces));
    }

    void target(const AstNode& t, const AstNode& value) {
        if (!ok) return;
        if (t.kind() == "Name") {
            const bool quiet = droppable(type(value)) && (!type(t).has_value() || droppable(type(t)));
            if (name_read(&t) == source || (!quiet && !(fresh && fresh(t, value)))) ok = false;
        } else if (t.kind() == "Attribute") {
            stored_attrs.insert(t.string_field("attr").value());
            // The value released is the field's old one, whose dynamic class is any subclass of the declared type.
            const natpy::sema::ResolvedField* field = accessed_field(t, types, interfaces);
            if (field == nullptr || !droppable(field->type)) ok = false;
            expr(t.node("value"));
        } else if (t.kind() == "Subscript" &&
                   // A raw `cython.pointer[T]` slot of plain data: written in place, nothing released, no list touched
                   // (aliasing a list's storage through one is the program's own business, as in C++).
                   (plain_pointer(type(t.node("value"))) ||
                    // A plain data element overwritten in place: nothing released, no reallocation (Phase 3c).
                    (elem_store && elem_store(t)) || dict_slot(t))) {
            expr(t.node("value"));
            expr(t.node("slice"));
        } else {
            ok = false;  // a subscript store may overwrite (and free) a list element
        }
    }

    // `a, b = x, y`, neither with a star, which the checker knows to be as many.
    static bool pairwise(const AstNode& targets, const AstNode& value) {
        auto starred = [](const AstNode& e) { return e.kind() == "Starred"; };
        return targets.kind() == "Tuple" && value.kind() == "Tuple" && !any_child(targets, starred) &&
               !any_child(value, starred);
    }

    void stmts(const AstNode& s, const char* field) {
        for (const AstNode& v : s.nodes(field)) stmt(v);
    }

    void stmt(const AstNode& s) {
        if (!ok) return;
        const std::string& k = s.kind();
        if (k == "Expr") {
            expr(s.node("value"));
        } else if (k == "Assign") {
            expr(s.node("value"));
            const AstNode& value = s.node("value");
            for (const AstNode& t : s.nodes("targets")) {
                if (!pairwise(t, value)) {
                    target(t, value);
                    continue;
                }
                // Every item is evaluated before the first store, each of which is one of its own.
                for (size_t i = 0; i < t.list("elts").size(); ++i) {
                    target(t.list("elts")[i].as_node(), value.list("elts")[i].as_node());
                }
            }
        } else if (k == "AnnAssign") {
            if (s.child("value") == nullptr) return;
            expr(s.node("value"));
            target(s.node("target"), s.node("value"));
        } else if (k == "AugAssign") {
            // A target of any other type may have an in-place dunder, which changes the object itself: `ys *= 2` and
            // `ys += "ab"` grow the list `ys` names, a user's `__iadd__` runs whatever it likes. So may the value's
            // reflected one.
            const AstNode& t = s.node("target");
            if (!inert(s.node("value")) || !inert(t)) {
                ok = false;
            } else if (t.kind() == "Attribute") {
                // `b.vx += dx * m` on a plain field: the value it replaces has nothing to release.
                stored_attrs.insert(t.string_field("attr").value());
                const natpy::sema::ResolvedField* field = accessed_field(t, types, interfaces);
                if (field == nullptr || !is_inert_value(field->type)) ok = false;
                expr(t.node("value"));
            } else if (t.kind() == "Subscript") {
                if (!dict_slot(t) && !(elem_store && elem_store(t))) ok = false;
                expr(t.node("value"));
                expr(t.node("slice"));
            }
            expr(s.node("value"));
        } else if (k == "If" || k == "While") {
            if (!inert(s.node("test"))) ok = false;
            expr(s.node("test"));
            stmts(s, "body");
            stmts(s, "orelse");
        } else if (k == "For") {
            const AstNode& it = s.node("iter");
            const AstNode& t = s.node("target");
            if (!builtin_name_call(it, "range", types)) {
                // The loop drops the iterated value when it ends, and each iteration rebinds the target, releasing its
                // previous value.
                if (!is_builtin_value(type(it), {"list", "_VarTuple", "tuple", "str"}) ||
                    !(it.kind() == "Name" || (other && droppable(type(it)))) ||
                    !(droppable(type(t)) || (fresh && fresh(t, it)))) {
                    ok = false;
                }
            }
            if (t.kind() != "Name" || name_read(&t) == source) ok = false;
            expr(it);
            stmts(s, "body");
            stmts(s, "orelse");
        } else if (k == "Return") {
            optional_expr(s.child("value"));
        } else if (k == "Try") {
            stmts(s, "body");
            for (const AstNode& h : s.nodes("handlers")) stmts(h, "body");
            stmts(s, "orelse");
            stmts(s, "finalbody");
        } else if (k != "Break" && k != "Continue" && k != "Pass") {
            ok = false;
        }
    }
};

void collect_ast_nodes(const AstNode& n, std::unordered_set<const AstNode*>& out) {
    out.insert(&n);
    for_each_child(n, [&](const AstNode& c) { collect_ast_nodes(c, out); });
}

// The name `x` that the statement `x = value` binds; null for any other statement, one that unpacks or has several
// targets included.
const AstNode* assigned_name(const AstNode& s) {
    if (s.kind() != "Assign" || s.list("targets").size() != 1) return nullptr;
    const AstNode& target = s.list("targets")[0].as_node();
    return target.kind() == "Name" ? &target : nullptr;
}

struct CursorCopy {
    const AstNode* target = nullptr;
    TypedNode* stmt = nullptr;
};

// Every `X = var` assignment under `n` (a single bare-Name target), keyed by its RHS Name node.
void collect_cursor_copies(TypedNode& n, const std::string& var,
                           std::unordered_map<const AstNode*, CursorCopy>& out) {
    if (n.kind == natpy::ir::TypedNodeKind::Assign) {
        const AstNode* target = assigned_name(*n.ast);
        const AstNode& value = n.ast->node("value");
        if (target != nullptr && is_name(&value, var)) out[&value] = CursorCopy{target, &n};
    }
    for (TypedNode& c : n.children) collect_cursor_copies(c, var, out);
}

// `x` may hold a raw shadow of the cursor for the whole loop and be re-owned once after it: a
// reference local (not a parameter) already bound before the loop, never read inside it, written
// there only by cursor copies. Its previous value is released after the loop.
bool deferrable_local(const std::string& x, const FunctionCfg& cfg, const Types& types,
                      const std::unordered_set<const AstNode*>& body_nodes,
                      const std::unordered_map<const AstNode*, CursorCopy>& copies, int loop_line) {
    if (std::find(cfg.ref_param_names.begin(), cfg.ref_param_names.end(), x) != cfg.ref_param_names.end()) {
        return false;
    }
    std::unordered_set<const AstNode*> copy_targets;
    for (const auto& [_, copy] : copies) copy_targets.insert(copy.target);
    std::optional<ResolvedType> x_type;
    bool bound_before = false;
    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.var != x) continue;
            const bool in_body = body_nodes.count(e.site) != 0;
            if (e.kind == Event::Kind::Read) {
                if (in_body) return false;
                if (!x_type.has_value()) x_type = type_of(*e.site, types);
            } else if (in_body) {
                if (copy_targets.count(e.site) == 0) return false;
            } else if (e.site->span().line.value() < loop_line) {
                bound_before = true;  // declared before the loop in the emitted C++
            }
        }
    }
    return bound_before && x_type.has_value() && is_borrowable_ref_type(*x_type);
}

// The target of the list loop `tn` may read the element in place (a cursor), the body scan aside: bound
// nowhere else, read only through `->` in the body (or copied into `deferred` locals, re-owned after the
// loop), never after it. Collects those locals into `deferred`.
bool loop_cursor_shape(TypedNode& tn, const FunctionCfg& cfg, const Types& types,
                       const std::unordered_set<std::string>& narrowed, std::set<std::string>& deferred) {
    const AstNode& target = tn.ast->node("target");
    if (target.kind() != "Name") return false;
    const ResolvedType& type = tn.children[1].type.value();
    const std::string var = name_read(&target);
    if (type.nullable || !is_borrowable_ref_type(type) || narrowed.count(var) != 0) return false;
    // A `global` name, or one of a nested function, whose uses the CFG does not show.
    if (std::find(cfg.ref_names.begin(), cfg.ref_names.end(), var) == cfg.ref_names.end()) return false;

    std::unordered_set<const AstNode*> body_nodes;
    for (const AstNode& v : tn.ast->nodes("body")) collect_ast_nodes(v, body_nodes);
    // `X = var` statements in the body: the one way the cursor may leave it (deferred ownership).
    std::unordered_map<const AstNode*, CursorCopy> copies;  // RHS Name node -> the copy
    collect_cursor_copies(tn.children[2], var, copies);

    for (const BasicBlock& b : cfg.blocks) {
        for (const Event& e : b.events) {
            if (e.var != var) continue;
            if (e.kind == Event::Kind::Def) {
                if (e.site != &target) return false;  // bound anywhere else
            } else if (body_nodes.count(e.site) == 0) {
                return false;  // a use outside this loop's body
            } else if (e.role == ReadRole::AssignRHS && copies.count(e.site) != 0) {
                deferred.insert(name_read(copies[e.site].target));
            } else if (!is_deref_only_role(e.role)) {
                return false;  // a non-`->` use
            }
        }
    }
    for (const std::string& x : deferred) {
        if (!deferrable_local(x, cfg, types, body_nodes, copies, tn.ast->span().line.value()) ||
            !tn.ast->list("orelse").empty()) {
            return false;
        }
    }
    return true;
}

// loop_cursor_shape, with `deferred` left empty unless the target is a cursor candidate.
bool loop_cursor_candidate(TypedNode& tn, const FunctionCfg& cfg, const Types& types,
                           const std::unordered_set<std::string>& narrowed, std::set<std::string>& deferred) {
    if (loop_cursor_shape(tn, cfg, types, narrowed, deferred)) return true;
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
    for (size_t i = 0; i < a.args.size(); ++i) {
        if (plain(a.args[i]) && plain(b.args.at(i)) && a.args[i].name != b.args[i].name) return true;
    }
    return false;
}

// How a frozen loop's scan may exempt a binding from the strict release rule (FrozenRegions below): `fresh`
// is FrozenRegions::fresh_binding for the loop, `fresh_target` says a loop target is declared afresh inside
// the loop body in the emitted C++ (bound by this statement alone, not pre-declared, not a parameter).
struct FreshBindings {
    std::function<bool(const AstNode& target, const AstNode& value, TypedNode& loop)> fresh;
    std::function<bool(const AstNode& target)> fresh_target;
    // The local names a container this function built and no other name, slot or function can reach.
    std::function<bool(const std::string& name)> unaliased;

    // The builtin container `c` is not the one of type `read` the loop reads (from the local `source`, if any).
    bool other_container(const AstNode& c, const std::string& source, const natpy::sema::TypeId& read,
                         const Types& types) const {
        if (distinct_containers(type_of(c, types).value().id, read)) return true;
        const std::string name = name_read(&c);
        return name != source && unaliased(name);
    }
};

bool mentions_name(const AstNode& n, const std::string& name) {
    return is_name(&n, name) || any_child(n, [&](const AstNode& c) { return mentions_name(c, name); });
}

// Whether every use of the local `name` under `n`, whose parent is `parent`, leaves the container it names without
// another one: a method call, a subscript, an iteration, a `return`, an argument of a builtin that only reads it.
bool only_unaliasing_uses(const AstNode& n, const AstNode& parent, const std::string& name, const Types& types) {
    const std::string& k = n.kind();
    if (is_name(&n, name)) {
        if (!is_load(n)) return true;
        const std::string& p = parent.kind();
        if (p == "Return" || p == "Compare") return true;
        if (p == "Subscript") return parent.child("value") == &n;
        if (p == "For" || p == "comprehension") return parent.child("iter") == &n;
        if (p != "Call") return false;
        const AstNode& f = parent.node("func");
        if (f.kind() == "Attribute") {
            return f.string_field("attr").value() == "join" && is_builtin(type_of(f.node("value"), types), {"str"});
        }
        for (const char* reader : {"len", "sum", "sorted", "min", "max", "any", "all", "str", "repr", "print"}) {
            if (builtin_name_call(parent, reader, types)) return true;
        }
        return false;
    }
    if (k == "Attribute" && is_name(n.child("value"), name)) {
        // A method called at once; an in-place dunder returns the container itself.
        return parent.kind() == "Call" && parent.child("func") == &n &&
               !n.string_field("attr").value().starts_with("__");
    }
    if (k == "FunctionDef" || k == "Lambda") return !any_child(n, [&](const AstNode& c) { return mentions_name(c, name); });
    const bool returned = k == "Tuple" && parent.kind() == "Return";
    return !any_child(n, [&](const AstNode& c) {
        return !(returned && c.kind() == "Name") && !only_unaliasing_uses(c, n, name, types);
    });
}

// Every name `target` binds satisfies `pred`; false for anything but names and tuples of them.
bool all_target_names(const AstNode& target, const std::function<bool(const AstNode&)>& pred) {
    if (target.kind() == "Name") return pred(target);
    if (target.kind() != "Tuple") return false;
    for (const AstNode& v : target.nodes("elts")) {
        if (!all_target_names(v, pred)) return false;
    }
    return true;
}

// Phase 3b: a `for` over a `list` whose body cannot change any list (LoopBodyScan, strict mode) is
// frozen -- S6b reads the storage's begin and length once, before the loop. Its target, when it is read
// only through `->` there, is also a cursor into that storage -- `T* x = __lb[i].operator->();`, no
// handle copy per element.
int insert_loop_cursors(TypedNode& tn, const FunctionCfg& cfg, const Types& types,
                        const std::unordered_set<std::string>& narrowed, const Interfaces& interfaces,
                        const FreshBindings& fb) {
    int marked = 0;
    for (TypedNode& c : tn.children) {
        marked += insert_loop_cursors(c, cfg, types, narrowed, interfaces, fb);
    }
    if (tn.kind != natpy::ir::TypedNodeKind::For) return marked;
    const TypedNode& iter = tn.children[0];
    TypedNode& target = tn.children[1];
    if (!is_builtin_value(iter.type, {"list"})) return marked;
    const AstNode& tgt_ast = tn.ast->node("target");
    std::set<std::string> deferred;
    const bool cursor = loop_cursor_candidate(tn, cfg, types, narrowed, deferred);

    // The scan is strict (release_safe on the *old* value, Phase 3c): a store may drop a value whose dynamic
    // class is a subclass, declared anywhere, with a `__del__` that clears the list mid-loop. Exempt are the
    // bindings that drop nothing inside the loop: a fresh binding (FrozenRegions::fresh_binding), a cursor copy
    // into a deferred local (its old value is dropped after the loop), and the target itself when it is a
    // cursor (a raw `T*`) or declared afresh in the body (its handle holds an element the list still holds).
    LoopBodyScan scan{types, interfaces, name_read(iter.ast)};
    const std::string var = name_read(&tgt_ast);
    scan.fresh = [&](const AstNode& t, const AstNode& value) {
        if (cursor && is_name(&value, var) && deferred.count(name_read(&t)) != 0) return true;
        return fb.fresh(t, value, tn);
    };
    scan.other = [&](const AstNode& c) { return fb.other_container(c, scan.source, iter.type->id, types); };
    if (!cursor && !all_target_names(tgt_ast, [&](const AstNode& name) {
            return scan.droppable(type_of(name, types)) || fb.fresh_target(name);
        })) {
        scan.ok = false;
    }
    scan.stmts(*tn.ast, "body");
    // A body that cannot change the list leaves its storage and length as they were at the first iteration.
    tn.annotations.list_loop_frozen = scan.ok;
    if (!cursor || !scan.ok) return marked;
    target.annotations.storage = TypedAnnotations::Storage::Borrow;
    tn.annotations.deferred_owned_locals.assign(deferred.begin(), deferred.end());
    std::unordered_map<const AstNode*, CursorCopy> copies;
    collect_cursor_copies(tn.children[2], var, copies);
    for (auto& [_, copy] : copies) {
        copy.stmt->annotations.deferred_borrow_store = true;
        // The cursor owns nothing to give up.
        copy.stmt->children.back().annotations.consume = TypedAnnotations::Consume::Copy;
    }
    return marked + 1;
}

// ---- Phase 3h: comprehensions and dict loops ------------------------------------------------

// `set(g)`, `frozenset(g)` or `dict(g)`, which hashes each item of a generator expression `g` as its loops yield it.
bool hashes_its_items(const TypedNode& call) {
    if (call.kind != natpy::ir::TypedNodeKind::Call || call.annotations.callee_name_rebound) return false;
    const std::string name = name_read(&call.ast->node("func"));
    return name == "set" || name == "frozenset" || name == "dict";
}

// Marks the `for` clauses of every comprehension under `n` whose items the generated loop may read in place. `hashed`:
// `n` is the argument of a hashes_its_items call.
void freeze_comprehensions(TypedNode& n, const Types& types, const Interfaces& interfaces,
                           const std::function<bool(const AstNode& call)>& safe_call, bool hashed = false) {
    const bool into_set = hashes_its_items(n);
    for (TypedNode& c : n.children) freeze_comprehensions(c, types, interfaces, safe_call, into_set);
    if (n.kind != natpy::ir::TypedNodeKind::ListComp && n.kind != natpy::ir::TypedNodeKind::SetComp &&
        n.kind != natpy::ir::TypedNodeKind::DictComp) {
        return;
    }
    const std::vector<natpy::frontend::AstValue>& generators = n.ast->list("generators");
    for (size_t i = 0; i < std::min<size_t>(generators.size(), 32); ++i) {
        LoopBodyScan scan{types, interfaces, std::string()};
        scan.comprehensions = true;
        scan.safe_call = safe_call;
        scan.comprehension_from(*n.ast, i, hashed);
        if (!scan.ok) continue;
        n.annotations.frozen_clauses |= uint32_t{1} << i;
        const AstNode* source = &generators[i].as_node().node("iter");
        if (scan.dict_view_call(*source)) source = &source->node("func").node("value");
        // A property's value may be a temporary, gone before the loop starts.
        while (source->kind() == "Attribute" && accessed_field(*source, types, interfaces) != nullptr) {
            source = &source->node("value");
        }
        if (source->kind() == "Name") n.annotations.unpinned_clauses |= uint32_t{1} << i;
    }
}

// A `for` over a `dict` or one of its views whose body cannot change any container.
void freeze_dict_loops(TypedNode& tn, const Types& types, const Interfaces& interfaces, const FreshBindings& fb,
                       const std::function<bool(const AstNode& call)>& safe_call) {
    for (TypedNode& c : tn.children) freeze_dict_loops(c, types, interfaces, fb, safe_call);
    if (tn.kind != natpy::ir::TypedNodeKind::For) return;
    LoopBodyScan scan{types, interfaces, std::string()};
    const AstNode& iter = tn.ast->node("iter");
    const AstNode& source = scan.dict_view_call(iter) ? iter.node("func").node("value") : iter;
    const std::optional<ResolvedType>& read = type_of(source, types);
    if (!is_builtin_value(read, {"dict"})) return;
    scan.source = name_read(&source);
    scan.safe_call = safe_call;
    scan.fresh = [&](const AstNode& t, const AstNode& value) { return fb.fresh(t, value, tn); };
    scan.other = [&](const AstNode& c) { return fb.other_container(c, scan.source, read->id, types); };
    // Rebinding a target drops its previous value: one the dict still holds, unless the name predates the loop.
    if (!all_target_names(tn.ast->node("target"), [&](const AstNode& name) {
            return scan.droppable(type_of(name, types)) || fb.fresh_target(name);
        })) {
        return;
    }
    scan.stmts(*tn.ast, "body");
    tn.annotations.dict_loop_frozen = scan.ok;
}

// ---- Phase 3c: frozen regions -- hoisted list storage and borrowed elements ----------------

// Every binding of a plain name anywhere in a function's source -- a `Name` stored or deleted (assignment,
// augmented assignment, `for` / `with` / comprehension target, walrus), an `except ... as`,
// a nested `def` -- counted per name; a `global` / `nonlocal` declaration counts as
// many. Over-counting only costs a missed optimization.
void count_name_bindings(const AstNode& n, std::unordered_map<std::string, int>& out) {
    natpy::frontend::visit_name_bindings(n, /*nested=*/true, [&](NameBinding kind, const std::string& name) {
        if (kind == NameBinding::Parameter) return;
        out[name] += kind == NameBinding::Global || kind == NameBinding::Nonlocal ? 1000 : 1;
    });
}

// Whether any node of `n` binds `name` (the same forms count_name_bindings counts).
bool binds_name(const AstNode& n, const std::string& name) {
    std::unordered_map<std::string, int> b;
    count_name_bindings(n, b);
    return b.count(name) != 0;
}

bool is_nonneg_int_constant(const AstNode& n) {
    return n.kind() == "Constant" && n.int_field("value").value_or(-1) >= 0;
}

bool is_len_of(const AstNode& n, const std::string& list_name, const Types& types) {
    return builtin_name_call(n, "len", types) && is_name(&argument(n, 0), list_name);
}

// One loop statement enclosing the node being visited, outermost first.
struct EnclosingLoop {
    TypedNode* node = nullptr;
    std::string target;     // its bare-name target ("" otherwise)
    // `for <target> in range(stop)` or `range(start, stop)`: its bounds, `start` null for 0. `stop` is null for any other
    // loop, one with a step included.
    const AstNode* start = nullptr;
    const AstNode* stop = nullptr;
    TypedNode* block = nullptr;  // the Block statement list holding it
    size_t stmt_index = 0;       // its position there
    bool unrolled = false;       // marked unroll_full (Phase 3d): its target takes constant values once unrolled
    size_t path_mark = 0;        // FrozenRegions::path's size when its body started
    bool in_orelse = false;      // visiting its `else:` clause, where its variable may hold a value from before it
};

struct FrozenRegions {
    const FunctionCfg& cfg;
    const Types& types;
    const Interfaces& interfaces;
    const std::unordered_set<std::string>& narrowed;
    const TypedNode& body;
    const ResolvedInterface& module;         // the function's own module, for its `Final` int constants
    std::unordered_set<std::string> params;  // every parameter name of the function and of the functions nested in it
    std::unordered_map<std::string, int> bindings;  // count_name_bindings over the whole function, nested ones included
    std::unordered_set<std::string> own_names;  // the parameters and bound names of the function alone
    // Phase 3g: whether a call is of a loop-safe function.
    std::function<bool(const AstNode&)> safe_call;

    std::unordered_map<const TypedNode*, bool> region_ok;
    std::unordered_map<const TypedNode*, std::unordered_set<const AstNode*>> region_nodes;
    // The attribute names each region stores (LoopBodyScan::stored_attrs).
    std::unordered_map<const TypedNode*, std::set<std::string>> region_stores;
    std::vector<EnclosingLoop> loops;
    // list name -> the outermost region that hoists it, an index into `loops`, while visiting inside that region
    std::vector<std::pair<std::string, int>> active;
    // Phase 3f hoists (RegionHoist) in force while visiting inside their region: key, region.
    std::vector<std::pair<std::string, int>> active_hoists;
    int hoisted = 0;
    int borrowed = 0;
    // The statement being visited, outermost first: a block, the statement's index in it and how many loops
    // enclosed the block.
    struct StmtPos {
        const TypedNode* block = nullptr;
        size_t index = 0;
        size_t loops_depth = 0;
    };
    std::vector<StmtPos> path;
    std::optional<std::unordered_set<std::string>> predeclared_names;

    const std::optional<ResolvedType>& type(const AstNode& n) const { return type_of(n, types); }
    EnclosingLoop& loop(int i) { return loops[static_cast<size_t>(i)]; }

    // The AST nodes of a `for` statement's body and else clause.
    const std::unordered_set<const AstNode*>& body_nodes(const TypedNode& f) {
        auto it = region_nodes.find(&f);
        if (it != region_nodes.end()) return it->second;
        std::unordered_set<const AstNode*>& out = region_nodes[&f];
        for (const char* field : {"body", "orelse"}) {
            for (const AstNode& v : f.ast->nodes(field)) collect_ast_nodes(v, out);
        }
        return out;
    }

    // A `for` over `range(...)` or over a builtin sequence local, or a `while` (Phase 3f), whose body and test (nested
    // loops included) provably cannot change any list (LoopBodyScan): every list it reads keeps its storage and length
    // while it runs.
    bool is_region(TypedNode& f) {
        auto it = region_ok.find(&f);
        if (it != region_ok.end()) return it->second;
        LoopBodyScan scan{types, interfaces, std::string()};
        scan.fresh = [&](const AstNode& t, const AstNode& value) { return fresh_binding(t, value, f); };
        scan.elem_store = [&](const AstNode& sub) { return plain_elem_store(sub); };
        scan.safe_call = safe_call;
        if (f.kind == natpy::ir::TypedNodeKind::While) {
            const AstNode& test = f.ast->node("test");
            scan.ok = scan.inert(test);
            scan.expr(test);
        } else {
            const AstNode& iter = f.ast->node("iter");
            const AstNode& target = f.ast->node("target");
            scan.source = name_read(&iter);
            if (target.kind() != "Name") {
                scan.ok = false;
            } else if (!builtin_name_call(iter, "range", types)) {
                // A list loop rebinds its own target on every iteration, releasing the previous element.
                scan.ok = iter.kind() == "Name" && is_builtin_value(type(iter), {"list", "_VarTuple", "tuple", "str"}) &&
                          (scan.droppable(type(target)) || fresh_binding(target, iter, f));
            }
            scan.expr(iter);
        }
        scan.stmts(*f.ast, "body");
        scan.stmts(*f.ast, "orelse");
        region_stores[&f] = scan.stored_attrs;
        return region_ok[&f] = scan.ok;
    }

    // `L[k] = v` overwrites one element of a builtin `list` of plain data (plain_data_type) at an int index: the
    // slot's old value holds nothing to release and the list keeps its storage and length (refcount-elision.md
    // Phase 3c, element stores). The list may be any expression the scan accepts; only a bare-name list local or
    // parameter is ever hoisted.
    bool plain_elem_store(const AstNode& sub) const {
        const std::optional<ResolvedType>& lt = type(sub.node("value"));
        // A number stored into a bytearray or an array: its storage keeps its size (Phase 3f).
        const std::optional<natpy::ir::HoistKind> hk = hoist_kind(lt, interfaces);
        const bool numbers = hk == natpy::ir::HoistKind::ByteArray || hk == natpy::ir::HoistKind::Array;
        return (numbers || plain_data_list(lt, interfaces)) && int_indexed(sub, types);
    }

    // `t` (a bare name) is bound by exactly this one statement in the whole function and declared afresh there
    // in the emitted C++ (local_decl_plan.h plans no earlier declaration for it), and what it is bound to --
    // `value`, an `L[k]` read, or, for a `for` target, the iterated list `L` -- is an element of a list local
    // or parameter that the region never rebinds and reads only through `->`, or of a fixed tuple local or
    // parameter the region never rebinds. Such a binding releases nothing
    // inside the region: there is no previous value, and the handle dropped when its block ends holds an
    // element the list still holds.
    bool fresh_binding(const AstNode& t, const AstNode& value, TypedNode& region) {
        const bool element = value.kind() == "Subscript";
        const AstNode& sequence = element ? value.node("value") : value;
        const std::string name = name_read(&sequence);
        if (!declared_fresh(t) || name.empty() || (element && value.node("slice").kind() == "Slice")) return false;
        // A fixed tuple local or parameter the region never rebinds (Phase 3d): immutable, so it holds the element
        // for the whole region.
        if (fixed_tuple_arity(sequence).has_value()) return frame_name(name) && !rebound_in(region, name);
        return is_builtin_value(type(sequence), {"list"}) && hoistable_list(name, region);
    }

    // `name` is a parameter or local of this function: no other function can bind it.
    bool frame_name(const std::string& name) const { return own_names.count(name) != 0 && !shared(name); }

    // `t` (a bare name) is no parameter, whose previous value is the argument, and is bound by this one statement in the
    // whole function and declared there in the emitted C++, so it holds no value from before that statement.
    bool declared_fresh(const AstNode& t) {
        const std::string x = name_read(&t);
        return params.count(x) == 0 && bindings[x] == 1 && predeclared().count(x) == 0;
    }

    // The names local_decl_plan.h declares ahead of their first binding (computed once, the same plan S6b uses).
    const std::unordered_set<std::string>& predeclared() {
        if (!predeclared_names.has_value()) {
            predeclared_names.emplace();
            natpy::codegen::LocalDeclPlan plan;
            natpy::codegen::plan_local_declarations(body, plan);
            for (const auto& [block, by_stmt] : plan.before_stmt) {
                for (const auto& [index, decls] : by_stmt) {
                    for (const natpy::codegen::PlannedLocalDecl& d : decls) predeclared_names->insert(d.name);
                }
            }
        }
        return *predeclared_names;
    }

    // The region that hoists `key`, an index into `loops`; -1 when none does.
    static int hoisting_region(const std::vector<std::pair<std::string, int>>& hoists, const std::string& key) {
        for (const auto& [name, region] : hoists) {
            if (name == key) return region;
        }
        return -1;
    }

    // A nested scope declares `n` `global` or `nonlocal`, or this function does.
    bool shared(const std::string& n) const {
        return std::binary_search(cfg.shared_names.begin(), cfg.shared_names.end(), n);
    }
    // A reference local or parameter of this frame, so only the frame can rebind it (none of them is shared()).
    bool tracked(const std::string& n) const {
        return std::find(cfg.ref_names.begin(), cfg.ref_names.end(), n) != cfg.ref_names.end();
    }

    // `l` may have its storage hoisted to region `f`: a tracked name, never narrowed, never bound inside the region, and
    // read there only through `->` (a subscript, `len(l)`, an iteration) -- never copied, moved or passed where it could
    // be dropped.
    bool hoistable_list(const std::string& l, const TypedNode& f) {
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

    // Every `L[k]` (not a slice) under `n`, a statement of a region, whose base is a bare-name builtin `list`: a load, or
    // one of the plain data element stores the region's scan accepted.
    void collect_indexed_lists(const AstNode& n, std::vector<std::string>& out) const {
        if (n.kind() == "Subscript" && n.node("value").kind() == "Name" && n.node("slice").kind() != "Slice" &&
            is_builtin_value(type(n.node("value")), {"list"})) {
            const std::string l = name_read(&n.node("value"));
            if (std::find(out.begin(), out.end(), l) == out.end()) out.push_back(l);
        }
        for_each_child(n, [&](const AstNode& c) { collect_indexed_lists(c, out); });
    }

    // The innermost loop of `loops[0, below)` whose target is `name` (-1 when none, as for "", which is no name).
    int loop_of(const std::string& name, int below) const {
        if (name.empty()) return -1;
        for (int i = below - 1; i >= 0; --i) {
            if (loops[static_cast<size_t>(i)].target == name) return i;
        }
        return -1;
    }
    int loop_of(const std::string& name) const { return loop_of(name, static_cast<int>(loops.size())); }

    // Where the visit is, the variable of `lp` holds one of the values between its bounds: a range loop without a step
    // whose body never rebinds it.
    static bool in_bounds(const EnclosingLoop& lp) {
        return lp.stop != nullptr && !lp.in_orelse && !rebound_in(*lp.node, lp.target, /*by_loop=*/false);
    }

    // The value of `e`, evaluated as the start of the range loop `loops[at]`, is provably >= 0.
    bool nonneg_at(const AstNode& e, int at) const {
        if (is_nonneg_int_constant(e)) return true;
        if (e.kind() == "BinOp" && e.node("op").kind() == "Add") {
            const AstNode& l = e.node("left");
            const AstNode& r = e.node("right");
            return (is_nonneg_int_constant(r) && nonneg_at(l, at)) || (is_nonneg_int_constant(l) && nonneg_at(r, at));
        }
        // A loop variable of an enclosing range loop whose own start is >= 0 and which its body never rebinds.
        const int i = loop_of(name_read(&e), at);
        return i >= 0 && in_bounds(loops[static_cast<size_t>(i)]) && starts_nonneg(i);
    }
    bool starts_nonneg(int i) const {
        const AstNode* start = loops[static_cast<size_t>(i)].start;
        return start == nullptr || nonneg_at(*start, i);
    }

    // `stop`, evaluated at a point inside region `r` (the region loop itself or a loop nested in it), is at
    // most `len(l)`: it is `len(l)` itself (the list cannot change inside the region), or a local bound exactly
    // once in the function, to `len(l)`, by a statement of the same statement list as the region, before it,
    // with nothing in between that could change a list or rebind `l`.
    bool at_most_len(const AstNode& stop, const std::string& l, const EnclosingLoop& r) {
        if (is_len_of(stop, l, types)) return true;
        const std::string n = name_read(&stop);
        if (bindings[n] != 1) return false;
        for (size_t i = r.stmt_index; i-- > 0;) {
            const AstNode& s = *r.block->children[i].ast;
            if (is_name(assigned_name(s), n)) return is_len_of(s.node("value"), l, types);
            // A statement between the binding and the region: it must leave every list, and `l`, as they were.
            LoopBodyScan scan{types, interfaces, l};
            scan.stmt(s);
            if (!scan.ok || binds_name(s, n)) return false;
        }
        return false;
    }

    // The arity of `e` when it is a name of a fixed tuple (`tuple[A, B, C]`; not `tuple[T, ...]`): a NatPy tuple's
    // length is part of its type, so every value that name can hold has it.
    std::optional<int64_t> fixed_tuple_arity(const AstNode& e) const {
        const std::optional<ResolvedType>& t = type(e);
        if (e.kind() != "Name" || !is_builtin(t, {"tuple"})) return std::nullopt;
        return static_cast<int64_t>(t->id.args.size());
    }

    bool homogeneous_tuple(const AstNode& e) const {
        const std::vector<natpy::sema::TypeId>& items = type(e).value().id.args;
        return std::all_of(items.begin(), items.end(), [&](const natpy::sema::TypeId& a) { return a == items.front(); });
    }

    // The body or else clause of `f` binds `name`, or (`by_loop`) the loop itself does.
    static bool rebound_in(const TypedNode& f, const std::string& name, bool by_loop = true) {
        for (const char* field : {"body", "orelse"}) {
            for (const AstNode& v : f.ast->nodes(field)) {
                if (binds_name(v, name)) return true;
            }
        }
        const AstNode* target = by_loop ? f.ast->child("target") : nullptr;
        return target != nullptr && binds_name(*target, name);
    }

    // `len(X)` of a fixed tuple, with `len` the builtin (the function never binds it).
    std::optional<int64_t> tuple_len(const AstNode& e) const {
        return builtin_name_call(e, "len", types) ? fixed_tuple_arity(argument(e, 0)) : std::nullopt;
    }

    // The value of the one `n = <value>` or `n: T = <value>` statement that binds `n` in the function (nullptr when there
    // is none).
    static const AstNode* single_binding_value(const AstNode& n, const std::string& name) {
        if (n.kind() == "FunctionDef") return nullptr;  // a local of its own
        if (n.kind() == "AnnAssign" && is_name(&n.node("target"), name)) return n.child("value");
        if (is_name(assigned_name(n), name)) return &n.node("value");
        const AstNode* found = nullptr;
        for_each_child(n, [&](const AstNode& c) {
            if (found == nullptr) found = single_binding_value(c, name);
        });
        return found;
    }

    // A compile-time int: a literal; `len(t)` of a fixed tuple; a name the function never binds (nor takes as a
    // parameter) that is one of its own module's `Final` int constants with a literal initializer
    // (`N_BODIES: Final = 5`); or a local bound exactly once, to `len(t)` of a fixed tuple (`n = len(bodies)`).
    std::optional<int64_t> const_int(const AstNode& e) {
        if (e.kind() == "Constant") return e.int_field("value");
        if (e.kind() != "Name") return tuple_len(e);
        const std::string n = name_read(&e);
        if (params.count(n) != 0) return std::nullopt;
        if (bindings[n] == 1) {
            for (const TypedNode& stmt : body.children) {
                if (const AstNode* v = single_binding_value(*stmt.ast, n)) return tuple_len(*v);
            }
        }
        const auto it = module.literal_final_values.find(n);
        if (bindings[n] != 0 || it == module.literal_final_values.end() || it->second.is_bool) return std::nullopt;
        return it->second.value;
    }

    // `key`, the index of a read of fixed tuple `t` of `arity` slots, is the target of a range loop never rebound in its
    // body, starting at a provable `>= 0` and stopping at a compile-time constant of at most `arity`: in range.
    bool tuple_index_in_range(const AstNode& key, int64_t arity) {
        const int j = loop_of(name_read(&key));
        if (j < 0 || !in_bounds(loop(j)) || !starts_nonneg(j)) return false;
        const std::optional<int64_t> stop = const_int(*loop(j).stop);
        return stop.has_value() && *stop <= arity;
    }

    // ---- Phase 3e: function-frozen lists ----

    // A value that is a brand-new list nobody else holds: a display, a comprehension, `xs * n` / `n * xs`
    // resolved to the builtin list's own repetition (`list.__mul__` / `list.__rmul__` over an `int`), or a call of
    // the builtin `list` constructor. Judged by what the checker resolved, never by the shape alone: `[0] * x`
    // runs `x.__rmul__` when `x`'s class has one, which may return a list someone else holds, and `list(...)` may
    // name an imported function.
    bool fresh_list_value(const AstNode& v) const {
        if (v.kind() == "List" || v.kind() == "ListComp") return true;
        if (v.kind() == "BinOp") {
            const std::string& repeat = typed(v, types).annotations.callee.value().key;
            return repeat == "builtins::list.__mul__" || repeat == "builtins::list.__rmul__";
        }
        return builtin_name_call(v, "list", types);
    }

    // Every use of `l` in `n` (other than `binding`) leaves its storage and length as they are and lets no one else
    // reach it: `l[k]` reads, plain data `l[k] = v` / `l[k] op= v` stores, `len(l)`, `for x in l`. `stores` is set
    // when there is a store. Anything else -- a call or method call that receives it, an alias, a return, a closure,
    // a slice, `del` -- fails.
    bool frozen_uses(const AstNode& n, const std::string& l, const AstNode* binding, bool& stores) const {
        const std::string& k = n.kind();
        // The binding's own value cannot read `l`, which has none before it.
        if (&n == binding || is_len_of(n, l, types)) return true;
        if (k == "FunctionDef" || k == "Lambda") return !mentions_name(n, l);
        if (k == "Name") return name_read(&n) != l;
        if (k == "Subscript" && is_name(&n.node("value"), l)) {
            if (n.node("ctx").kind() == "Store") {
                if (!plain_elem_store(n)) return false;
                stores = true;
            } else if (!is_load(n) || !int_indexed(n, types)) {
                return false;
            }
            return frozen_uses(n.node("slice"), l, binding, stores);
        }
        const AstNode* iterated = k == "For" && is_name(&n.node("iter"), l) ? &n.node("iter") : nullptr;
        return !any_child(n, [&](const AstNode& c) { return &c != iterated && !frozen_uses(c, l, binding, stores); });
    }

    // Every read of the name `l` under `n` is the base of a subscript `l[k]`.
    static bool only_subscript_uses(const AstNode& n, const std::string& l) {
        const AstNode* base = n.kind() == "Subscript" ? &n.node("value") : nullptr;
        return !is_name(&n, l) && !any_child(n, [&](const AstNode& c) {
            return !(&c == base && is_name(base, l)) && !only_subscript_uses(c, l);
        });
    }

    // Marks every `l[k]` read and plain data `l[k] = v` / `l[k] op= v` store of the typed tree as going through the
    // hoisted storage. An augmented store's key is evaluated once, into a local, before its read and its write.
    // `length`, when known, is the list's length for the whole function (a display's element count): a literal
    // index in `[0, length)` needs no check (Phase 3e, constant indexes).
    static void mark_frozen_accesses(TypedNode& tn, const std::string& l, std::optional<int64_t> length) {
        if (tn.kind == natpy::ir::TypedNodeKind::Subscript && is_name(&tn.ast->node("value"), l)) {
            tn.annotations.list_index_hoisted = true;
            const AstNode& key = tn.ast->node("slice");
            if (is_nonneg_int_constant(key) && *key.int_field("value") < length.value_or(0)) {
                tn.annotations.list_index_in_range = true;
            }
        }
        for (TypedNode& c : tn.children) mark_frozen_accesses(c, l, length);
    }

    // Phase 3e over the function body's top-level statements.
    void function_frozen_lists(TypedNode& fbody) {
        for (TypedNode& stmt : fbody.children) {
            const AstNode* target = assigned_name(*stmt.ast);
            if (target == nullptr) continue;
            const std::optional<ResolvedType>& lt = type(*target);
            const std::string l = name_read(target);
            const AstNode& value = stmt.ast->node("value");
            if (!is_builtin_value(lt, {"list"}) || params.count(l) != 0 || bindings[l] != 1 || !fresh_list_value(value)) {
                continue;
            }
            bool stores = false;
            if (!std::all_of(fbody.children.begin(), fbody.children.end(),
                             [&](const TypedNode& s) { return frozen_uses(*s.ast, l, stmt.ast, stores); })) {
                continue;
            }
            stmt.annotations.function_frozen_list = l;
            stmt.annotations.function_frozen_list_mutable = stores;
            std::optional<int64_t> length;
            if (value.kind() == "List") {
                length = 0;
                for (const AstNode& e : value.nodes("elts")) {
                    if (e.kind() == "Starred") {
                        length.reset();
                        break;
                    }
                    ++*length;
                }
            }
            for (TypedNode& s : fbody.children) mark_frozen_accesses(s, l, length);
            const natpy::sema::TypeId& item = lt->id.args.at(0);
            if (length.has_value() && !item.nullable && is_builtin_named(item, {"int", "float", "bool"})) {
                stmt.annotations.function_frozen_list_stack =
                    std::all_of(fbody.children.begin(), fbody.children.end(),
                                [&](const TypedNode& s) { return &s == &stmt || only_subscript_uses(*s.ast, l); });
            }
            ++hoisted;
        }
    }

    // Marks the subscript `tn`, `L[k]` of a list or sequence whose storage and length region `loops[region]` hoists, when
    // `k` is the target of a range loop nested in (or equal to) the region, never rebound in that loop's body, whose start
    // is provably >= 0: in range when its stop is at most len(L), guarded (Phase 3d) when its stop is a compile-time
    // constant, in range iff that is at most len(L), which the region tests once on entry.
    void prove_index(TypedNode& tn, const std::string& l, int region) {
        const int j = loop_of(name_read(&tn.ast->node("slice")));
        if (j < region || !in_bounds(loop(j)) || !starts_nonneg(j)) return;
        const AstNode& stop = *loop(j).stop;
        if (at_most_len(stop, l, loop(region))) {
            tn.annotations.list_index_in_range = true;
            return;
        }
        const std::optional<int64_t> length = const_int(stop);
        if (!length.has_value() || *length < 0) return;
        tn.annotations.list_index_guarded = true;
        std::vector<std::pair<std::string, int64_t>>& guards = loop(region).node->annotations.region_len_guards;
        const auto it = std::find_if(guards.begin(), guards.end(), [&](const auto& g) { return g.first == l; });
        if (it == guards.end()) {
            guards.emplace_back(l, *length);
        } else {
            it->second = std::max(it->second, *length);
        }
    }

    // Phase 3d: a range loop whose trip count is a small constant once every enclosing such loop is unrolled --
    // no step, a constant stop in [1, 8], and a start that is a literal >= 0 or the target of an enclosing
    // unrolled loop (plus a literal >= 0). Only a region's loop qualifies: its body has no user calls.
    bool unrollable(const EnclosingLoop& lp) {
        if (lp.stop == nullptr || !is_region(*lp.node)) return false;
        const std::optional<int64_t> stop = const_int(*lp.stop);
        if (!stop.has_value() || *stop < 1 || *stop > 8) return false;
        auto unrolled_target = [&](const AstNode& n) {
            const int i = loop_of(name_read(&n));
            return i >= 0 && loop(i).unrolled && in_bounds(loop(i));
        };
        if (lp.start == nullptr || is_nonneg_int_constant(*lp.start) || unrolled_target(*lp.start)) return true;
        if (lp.start->kind() != "BinOp" || lp.start->node("op").kind() != "Add") return false;
        const AstNode& a = lp.start->node("left");
        const AstNode& b = lp.start->node("right");
        return (unrolled_target(a) && is_nonneg_int_constant(b)) || (unrolled_target(b) && is_nonneg_int_constant(a));
    }

    // `x = L[k]` with `L[k]` read out of hoisted storage: `x` may hold the element's raw pointee when it is a
    // reference local bound only here, declared here in the emitted C++ and so never read outside the region, and read
    // only through `->` -- the list holds the element for the whole region, and nothing there can remove or replace it.
    void maybe_borrow(TypedNode& assign) {
        const AstNode* target = assigned_name(*assign.ast);
        const TypedNode& sub = assign.children[1];
        if (target == nullptr || !(sub.annotations.list_index_hoisted || sub.annotations.tuple_index_in_range) ||
            sub.type.value().nullable || !is_borrowable_ref_type(*sub.type)) {
            return;
        }
        const std::string x = name_read(target);
        if (!tracked(x) || narrowed.count(x) != 0 || !declared_fresh(*target)) return;
        for (const BasicBlock& b : cfg.blocks) {
            for (const Event& e : b.events) {
                if (e.var == x && e.kind == Event::Kind::Read && !is_deref_only_role(e.role)) return;
            }
        }
        typed(*target, types).annotations.storage = TypedAnnotations::Storage::Borrow;
        ++borrowed;
    }

    // ---- Phase 3f: byte sequences, arrays, field chains, `while` regions and box guards ----

    // `e` as a hoist key: a bare name, or a chain of plain fields (`self.items`, `a.b.c`) whose root is a name. "" for
    // anything else.
    std::string chain_key(const AstNode& e) const {
        if (e.kind() != "Attribute" || accessed_field(e, types, interfaces) == nullptr) return name_read(&e);
        const AstNode& base = e.node("value");
        // A narrowed read converts the field at the read (an unwrap, a downcast): it must stay where it is.
        for (const AstNode* x : {&e, &base}) {
            if (typed(*x, types).annotations.narrowed_from.has_value()) return "";
        }
        const std::string inner = chain_key(base);
        return inner.empty() ? "" : inner + "." + e.string_field("attr").value();
    }

    // The sequence `key`, a name or a chain of fields, is the same one for the whole region `r`: its root is a
    // parameter or local of this frame that the region never binds nor narrows, and the region stores no
    // attribute named like one of its links (nor calls anything that may: loop-safe callees store none).
    bool invariant_chain(const std::string& key, const TypedNode& r) {
        const std::string root = key.substr(0, key.find('.'));
        if (narrowed.count(root) != 0 || shared(root) || rebound_in(r, root)) return false;
        if (root != key && !frame_name(root)) return false;
        const std::set<std::string>& stored = region_stores[&r];
        for (size_t at = root.size(); at < key.size();) {
            const size_t next = std::min(key.find('.', at + 1), key.size());
            if (stored.count(key.substr(at + 1, next - at - 1)) != 0) return false;
            at = next;
        }
        return true;
    }

    // The int-indexed subscripts of region `r` that read (or store into, as plain_elem_store allows) a byte
    // sequence or array named by a local, or any hoistable sequence read through a field chain: the region's
    // RegionHoists.
    void collect_region_hoists(const AstNode& n, const TypedNode& r, std::vector<natpy::ir::RegionHoist>& out) {
        if (n.kind() == "Subscript") hoist_base(n, r, out);
        for_each_child(n, [&](const AstNode& c) { collect_region_hoists(c, r, out); });
    }
    void hoist_base(const AstNode& n, const TypedNode& r, std::vector<natpy::ir::RegionHoist>& out) {
        const AstNode& base = n.node("value");
        const std::optional<natpy::ir::HoistKind> kind = hoist_kind(type(base), interfaces);
        const std::string key = chain_key(base);
        const bool name = base.kind() == "Name";
        if (!kind.has_value() || !int_indexed(n, types) || key.empty() || (name && *kind == natpy::ir::HoistKind::List) ||
            hoisting_region(active_hoists, key) >= 0 || !(name ? hoistable_list(key, r) : invariant_chain(key, r))) {
            return;
        }
        auto it = std::find_if(out.begin(), out.end(), [&](const auto& h) { return h.key == key; });
        if (it == out.end()) {
            natpy::ir::RegionHoist h;
            h.key = key;
            h.kind = *kind;
            h.base = &typed(base, types);
            it = out.insert(out.end(), std::move(h));
        }
        if (!is_load(n)) it->writes = true;
    }

    // ---- box guards ----

    using AffinePtr = std::shared_ptr<const natpy::ir::AffineIndex>;
    struct AffineCtx {
        int region = 0;         // an index into `loops`
        int max_loops = 0;      // loop variables of loops[region, max_loops) may vary
        std::vector<int> var_loops;
        int depth = 0;
        bool substitute = true;  // a local bound once in the region may stand for its right-hand side
    };
    static AffinePtr affine_node(natpy::ir::AffineIndex::Op op, AffinePtr l, AffinePtr r = nullptr) {
        auto n = std::make_shared<natpy::ir::AffineIndex>();
        n->op = op;
        n->lhs = std::move(l);
        n->rhs = std::move(r);
        return n;
    }
    static bool has_var(const natpy::ir::AffineIndex* a) {
        return a != nullptr &&
               (a->op == natpy::ir::AffineIndex::Op::Var || has_var(a->lhs.get()) || has_var(a->rhs.get()));
    }
    // A value region `c.region` never changes, read once at its entry: an int name it never binds, an int field
    // chain it never stores, `len()` of a sequence it never rebinds (its size cannot change inside a region).
    AffinePtr invariant_leaf(const AstNode& e, const AffineCtx& c, std::string& text) {
        const bool length = builtin_name_call(e, "len", types);
        const AstNode& read = length ? argument(e, 0) : e;
        const std::string key = chain_key(read);
        if (key.empty() || !invariant_chain(key, *loop(c.region).node)) return nullptr;
        if (length && !hoist_kind(type(read), interfaces).has_value() &&
            !is_builtin_value(type(read), {"tuple", "_VarTuple", "str"})) {
            return nullptr;
        }
        text = length ? "len(" + key + ")" : key;
        auto n = std::make_shared<natpy::ir::AffineIndex>();
        n->op = natpy::ir::AffineIndex::Op::Inv;
        n->inv = &typed(e, types);
        return n;
    }
    // The value of the one binding `x = <rhs>` of `x` that precedes the current statement in a block of region
    // `c.region` enclosing it, and how many loops enclose that block; nullptr when there is none.
    const AstNode* preceding_binding(const std::string& x, size_t from_path, int& loops_depth) const {
        for (size_t p = path.size(); p-- > from_path;) {
            const StmtPos& pos = path[p];
            for (size_t i = 0; i < pos.index; ++i) {
                const AstNode& st = *pos.block->children[i].ast;
                if (is_name(assigned_name(st), x)) {
                    loops_depth = static_cast<int>(pos.loops_depth);
                    return &st.node("value");
                }
            }
        }
        return nullptr;
    }
    // `e` as an affine function of the loop variables of the region `c`, spelled into `text`; null when it is none.
    AffinePtr affine(const AstNode& e, AffineCtx& c, std::string& text) {
        using Op = natpy::ir::AffineIndex::Op;
        if (c.depth > 6 || !is_builtin_value(type(e), {"int"})) return nullptr;
        const std::string& k = e.kind();
        if (k == "Constant") {
            const std::optional<int64_t> value = e.int_field("value");
            if (!value.has_value()) return nullptr;  // the 2**63 of -2**63
            auto n = std::make_shared<natpy::ir::AffineIndex>();
            n->op = Op::Const;
            n->value = *value;
            text = std::to_string(n->value);
            return n;
        }
        if (k == "UnaryOp") {
            std::string t;
            ++c.depth;
            const AffinePtr inner = affine(e.node("operand"), c, t);
            --c.depth;
            const std::string& op = e.node("op").kind();
            if (inner != nullptr && op == "UAdd") {
                text = t;
                return inner;
            }
            if (inner == nullptr || op != "USub") return nullptr;
            text = "(-" + t + ")";
            return affine_node(Op::Neg, inner);
        }
        if (k == "BinOp") {
            const std::string& op = e.node("op").kind();
            if (op != "Add" && op != "Sub" && op != "Mult") return nullptr;
            std::string lt, rt;
            ++c.depth;
            const AffinePtr l = affine(e.node("left"), c, lt);
            const AffinePtr r = affine(e.node("right"), c, rt);
            --c.depth;
            if (l == nullptr || r == nullptr || (op == "Mult" && has_var(l.get()) && has_var(r.get()))) return nullptr;
            text = "(" + lt + (op == "Add" ? "+" : op == "Sub" ? "-" : "*") + rt + ")";
            return affine_node(op == "Add" ? Op::Add : op == "Sub" ? Op::Sub : Op::Mul, l, r);
        }
        if (k == "Name") {
            const std::string n = name_read(&e);
            const int j = loop_of(n, c.max_loops);
            if (j >= c.region) {
                // A range loop inside the region, its bounds fixed for the region. They are emitted as written, at the
                // region's entry: values the region never changes only, no local standing for its right-hand side.
                const EnclosingLoop& lp = loop(j);
                if (!in_bounds(lp)) return nullptr;
                for (const AstNode* bound : {lp.start, lp.stop}) {
                    AffineCtx bc{c.region, c.region, {}, c.depth + 1, /*substitute=*/false};
                    std::string bt;
                    if (bound != nullptr && affine(*bound, bc, bt) == nullptr) return nullptr;
                }
                const auto pos = std::find(c.var_loops.begin(), c.var_loops.end(), j);
                auto v = std::make_shared<natpy::ir::AffineIndex>();
                v->op = Op::Var;
                v->var = static_cast<size_t>(pos - c.var_loops.begin());
                if (pos == c.var_loops.end()) c.var_loops.push_back(j);
                if (c.var_loops.size() > 3) return nullptr;
                text = "v" + std::to_string(reinterpret_cast<uintptr_t>(lp.node));
                return v;
            }
            if (c.substitute && params.count(n) == 0 && bindings[n] == 1) {
                // A local bound once, earlier in a block of the region enclosing this read: its value at the read
                // is its right-hand side at a point of the same box.
                AffineCtx sc{c.region, 0, c.var_loops, c.depth + 1};
                if (const AstNode* rhs = preceding_binding(n, loop(c.region).path_mark, sc.max_loops)) {
                    const AffinePtr a = affine(*rhs, sc, text);
                    c.var_loops = sc.var_loops;
                    return a;
                }
            }
        }
        return invariant_leaf(e, c, text);
    }

    // Phase 3f: `L[key]` of a hoist of region `loops[region]` whose index Phase 3c/3d could not prove: when the index is
    // affine in loop variables with bounds fixed for the region, a guard tested once at the region's entry covers it.
    bool box_guard(const AstNode& key, const std::string& hoist, int region) {
        AffineCtx c{region, static_cast<int>(loops.size()), {}, 0};
        std::string text;
        natpy::ir::IndexBoxGuard g;
        g.hoist = hoist;
        g.index = affine(key, c, text);
        if (g.index == nullptr) return false;
        g.text = hoist + "|" + text;
        for (int j : c.var_loops) {
            natpy::ir::BoxVar bv;
            bv.stop = &typed(*loop(j).stop, types);
            if (loop(j).start != nullptr) bv.start = &typed(*loop(j).start, types);
            g.vars.push_back(bv);
            g.text += "|v" + std::to_string(reinterpret_cast<uintptr_t>(loop(j).node));
        }
        std::vector<natpy::ir::IndexBoxGuard>& gs = loop(region).node->annotations.region_box_guards;
        if (std::any_of(gs.begin(), gs.end(), [&](const auto& x) { return x.text == g.text; })) return true;
        if (gs.size() >= 8) return false;
        gs.push_back(std::move(g));
        return true;
    }

    // `index` is covered by a box guard of `hoist`: so is each operation in it. Each is affine in the loop variables (a
    // product varies on one side only), so its extremes are at the corners, where the guard computes it too. Only the
    // index's own nodes: a local's right-hand side also runs where an empty inner loop makes the guard hold untested.
    static void mark_guarded_arithmetic(TypedNode& index, const std::string& hoist) {
        if (index.kind != natpy::ir::TypedNodeKind::BinOp && index.kind != natpy::ir::TypedNodeKind::UnaryOp) return;
        index.annotations.hoist_key = hoist;
        for (TypedNode& c : index.children) mark_guarded_arithmetic(c, hoist);
    }

    // A subscript whose storage a region hoists: a list local (Phase 3c), a sequence of Phase 3f. A store inside a region
    // is one LoopBodyScan accepted, a plain data element (plain_elem_store).
    void mark_subscript(TypedNode& tn) {
        const std::string key = chain_key(tn.ast->node("value"));
        const int list_region = hoisting_region(active, key);
        const int region = list_region >= 0 ? list_region : hoisting_region(active_hoists, key);
        if (region < 0 || !int_indexed(*tn.ast, types)) return;
        const bool proven = tn.annotations.list_index_in_range;  // a constant index of a function-frozen list
        tn.annotations.list_index_hoisted = true;
        if (list_region < 0) {
            tn.annotations.hoist_key = key;
        } else if (!is_load(*tn.ast)) {
            std::vector<std::string>& stored = loop(region).node->annotations.region_mutable_lists;
            if (std::find(stored.begin(), stored.end(), key) == stored.end()) stored.push_back(key);
        }
        // The test of the region itself reads a position the last iteration left: nothing bounds it.
        if (proven || region == static_cast<int>(loops.size())) return;
        if (tn.ast->node("value").kind() == "Name") prove_index(tn, key, region);
        if (!tn.annotations.list_index_in_range && !tn.annotations.list_index_guarded) {
            tn.annotations.list_index_guarded = box_guard(tn.ast->node("slice"), key, region);
            if (tn.annotations.list_index_guarded) mark_guarded_arithmetic(tn.children[1], key);
        }
    }

    // Visits a loop; a region has its hoists in force for its body and the test of a `while`, which runs again for every
    // iteration; not for the iterable of a `for` nor an `else:` clause, which run once, outside the block that holds them.
    void visit_loop(TypedNode& tn, TypedNode* block, size_t index) {
        const bool is_for = tn.kind == natpy::ir::TypedNodeKind::For;
        if (is_for) visit(tn.children[0], nullptr, 0);
        EnclosingLoop lp;
        lp.node = &tn;
        lp.block = block;
        lp.stmt_index = index;
        lp.path_mark = path.size();
        if (is_for) {
            lp.target = name_read(&tn.ast->node("target"));
            const AstNode& iter = tn.ast->node("iter");
            const size_t bounds = iter.list("args").size();
            if (builtin_name_call(iter, "range", types) && bounds <= 2) {
                lp.stop = &argument(iter, bounds - 1);
                if (bounds == 2) lp.start = &argument(iter, 0);
            }
            lp.unrolled = unrollable(lp);
            tn.annotations.unroll_full = lp.unrolled;
        }
        const size_t active_before = active.size();
        const size_t hoists_before = active_hoists.size();
        if (is_region(tn)) {
            const int region = static_cast<int>(loops.size());
            std::vector<std::string> lists;
            std::vector<natpy::ir::RegionHoist> hoists;
            auto collect = [&](const AstNode& v) {
                collect_indexed_lists(v, lists);
                collect_region_hoists(v, tn, hoists);
            };
            if (!is_for) collect(tn.ast->node("test"));
            for (const AstNode& v : tn.ast->nodes("body")) collect(v);
            for (const std::string& l : lists) {
                if (hoisting_region(active, l) >= 0 || !hoistable_list(l, tn)) continue;
                active.emplace_back(l, region);
                tn.annotations.region_hoisted_lists.push_back(l);
                ++hoisted;
            }
            for (natpy::ir::RegionHoist& h : hoists) {
                active_hoists.emplace_back(h.key, region);
                tn.annotations.region_hoists.push_back(std::move(h));
                ++hoisted;
            }
        }
        if (!is_for) visit(tn.children[0], nullptr, 0);
        loops.push_back(lp);
        for (size_t i = 1; i < tn.children.size(); ++i) {
            const bool orelse = i >= (is_for ? 3u : 2u);
            loops.back().in_orelse = orelse;
            if (orelse) {
                active.resize(active_before);
                active_hoists.resize(hoists_before);
            }
            visit(tn.children[i], nullptr, 0);
        }
        loops.pop_back();
        active.resize(active_before);
        active_hoists.resize(hoists_before);
    }

    // `index` is the position of the statement `tn` in `block`.
    void visit(TypedNode& tn, TypedNode* block, size_t index) {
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
        if (tn.kind == natpy::ir::TypedNodeKind::While || tn.kind == natpy::ir::TypedNodeKind::For) {
            return visit_loop(tn, block, index);
        }
        if (tn.kind == natpy::ir::TypedNodeKind::Subscript) {
            mark_subscript(tn);
            // A read of a fixed tuple at an index proven in range (Phase 3d): no normalization, no check, and -- for a
            // homogeneous tuple -- the slot read in place. The tuple is immutable, so no region is needed.
            const AstNode& key = tn.ast->node("slice");
            const std::optional<int64_t> arity = fixed_tuple_arity(tn.ast->node("value"));
            if (arity.has_value() && int_indexed(*tn.ast, types) && tuple_index_in_range(key, *arity)) {
                tn.annotations.tuple_index_in_range = true;
            }
        }
        for (TypedNode& c : tn.children) visit(c, nullptr, 0);
        if (tn.kind != natpy::ir::TypedNodeKind::Assign || loops.empty() || tn.ast->node("value").kind() != "Subscript") {
            return;
        }
        const AstNode& base = tn.ast->node("value").node("value");
        const std::string name = name_read(&base);
        if (hoisting_region(active, name) >= 0) {
            maybe_borrow(tn);
        } else if (fixed_tuple_arity(base).has_value() && homogeneous_tuple(base) && frame_name(name) &&
                   !rebound_in(*loops.back().node, name)) {
            // `x = t[i]` of a homogeneous tuple local or parameter that the loop holding the statement never rebinds:
            // the tuple keeps the element for the whole loop.
            maybe_borrow(tn);
        }
    }
};

// The function a call resolves to exactly (a free function, a static method or a method no override can
// replace); nullptr for anything else.
const ResolvedFunction* exact_callee(const TypedNode& call, const Interfaces& interfaces) {
    const std::optional<natpy::ir::CalleeRef>& callee = call.annotations.callee;
    if (!callee.has_value() || callee->kind != natpy::ir::CalleeRef::Kind::Function || !callee->exact) return nullptr;
    const ResolvedFunction& rf = function_of(interfaces, callee->key);
    return rf.overloads.empty() ? &rf : &rf.overloads.at(call.annotations.selected_overload.value());
}

// A call whose callee is loop-safe (Phase 3g).
bool loop_safe_call(const AstNode& call, const Types& types, const Interfaces& interfaces) {
    // The call's own value must hold nothing to release; a construction makes an object whose release may run anything.
    const TypedNode& n = typed(call, types);
    if (n.type.has_value() && !is_inert_value(*n.type) && !plain_data_type(*n.type, interfaces)) return false;
    const ResolvedFunction* rf = exact_callee(n, interfaces);
    return rf != nullptr && rf->loop_safe;
}

// Phase 3g: which of the build's functions are loop-safe (ResolvedFunction::loop_safe). A candidate takes and
// returns only inert or plain data values (its receiver aside), has only constant defaults, is no generator,
// abstract slot or cached function, and its body passes the strict region scan without element stores, storing no
// attribute and calling only loop-safe functions: it can change no list, field or module variable and release
// nothing that runs user code. A greatest fixpoint over the build's functions (recursion included); imported
// functions keep the fact their interface carries.
void compute_loop_safe(std::map<std::string, TypedModule>& typed_modules, Interfaces& interfaces) {
    struct Candidate {
        const TypedFunctionBody* body;
        ResolvedFunction* rf;
        Types types;
    };
    std::vector<Candidate> cands;
    auto value_ok = [&](const ResolvedType& t) { return is_inert_value(t) || plain_data_type(t, interfaces); };
    for (auto& [module_name, tm] : typed_modules) {
        for (auto& [qname, tfb] : tm.functions) {
            ResolvedFunction& rf = function_of(interfaces, tm.dotted_name + "::" + qname);
            rf.loop_safe = !rf.suspends() && !rf.is_abstract && !rf.is_lru_cached && rf.type_params.empty() &&
                           rf.name != "__init__" && rf.name != "__del__" &&
                           (rf.returns_none || value_ok(rf.return_type)) &&
                           std::all_of(rf.params.begin(), rf.params.end(), [&](const natpy::sema::ResolvedParam& p) {
                               return value_ok(p.type) && (p.default_expr == nullptr || is_kind(p.default_expr, "Constant"));
                           });
            if (!rf.loop_safe) continue;
            cands.push_back({&tfb, &rf, {}});
            index_typed_nodes(tfb.body, cands.back().types);
        }
    }
    bool changed = true;
    while (changed) {
        changed = false;
        for (Candidate& c : cands) {
            if (!c.rf->loop_safe) continue;
            LoopBodyScan scan{c.types, interfaces, std::string()};
            scan.safe_call = [&](const AstNode& call) { return loop_safe_call(call, c.types, interfaces); };
            for (const TypedNode& st : c.body->body.children) scan.stmt(*st.ast);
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
    std::unordered_set<std::string> lent_places;  // the locals of patterns that own nothing (Phase 3j)

    // Such a local stands for the fields it was read through; one that was read out of a container has no `roots`.
    void note_places(const TypedNode& n) {
        if (const std::optional<PatternLocal> local = pattern_local(n); local.has_value() && !local->owns) {
            lent_places.insert(local->name);
            const AstNode* e = local->value->ast;
            while (e->kind() == "Attribute") e = &e->node("value");
            const std::string base = name_read(e);
            if (!base.empty() && holds(base)) {
                std::vector<std::string> through = roots[base];
                through.push_back(base);
                roots[local->name] = std::move(through);
            }
        }
        for (const TypedNode& c : n.children) note_places(c);
    }
    // Whether what `name` refers to is kept by the names of the frame it was read through.
    bool holds(const std::string& name) const { return lent_places.count(name) != 0 ? roots.count(name) != 0 : fr.tracked(name); }

    static bool in_closure(const AstNode& n, const std::string& name) {
        if (n.kind() == "Lambda" || n.kind() == "FunctionDef") return mentions_name(n, name);
        return any_child(n, [&](const AstNode& c) { return in_closure(c, name); });
    }

    // The name a chain of plain, non-nullable field reads starts from; "" for anything else.
    std::string root_of(const TypedNode& value) const {
        const AstNode* e = value.ast;
        if (!value.annotations.conversions.empty()) return "";
        if (lent_places.count(name_read(e)) != 0 && holds(name_read(e))) return name_read(e);  // `case C() as c`
        if (e->kind() != "Attribute") return "";
        for (; e->kind() == "Attribute"; e = &e->node("value")) {
            if (typed(*e, fr.types).annotations.narrowed_from.has_value() ||
                accessed_field(*e, fr.types, fr.interfaces) == nullptr) {
                return "";
            }
        }
        const std::string root = name_read(e);
        return holds(root) ? root : "";
    }

    void consider(TypedNode& block, size_t at) {
        TypedNode& s = block.children[at];
        const AstNode* target = assigned_name(*s.ast);
        if (target == nullptr) return;
        const TypedNode& value = s.children[1];
        if (!value.type.has_value() || !is_borrowable_ref_type(*value.type)) return;
        const std::string c = name_read(target);
        const std::string root = root_of(value);
        if (root.empty() || root == c || roots.count(c) != 0 || !fr.tracked(c) || converted.count(c) != 0 ||
            fr.params.count(c) != 0 || fr.predeclared().count(c) != 0) {
            return;
        }

        std::unordered_set<const AstNode*> region;  // the statements from the binding to the last use
        for (size_t last = block.children.size(); --last > at;) {
            const AstNode& st = *block.children[last].ast;
            if (region.empty() && !mentions_name(st, c)) continue;
            if (in_closure(st, c)) return;
            collect_ast_nodes(st, region);
        }
        std::vector<std::string> through = roots[root];
        through.push_back(root);
        // `c = c.next`, or another chain from where the first one starts: the same fields keep what it reads.
        std::vector<TypedNode*> targets{&s.children[0]};
        std::unordered_set<const AstNode*> bindings{target};
        std::function<void(TypedNode&)> rebinds = [&](TypedNode& n) {
            if (n.kind == natpy::ir::TypedNodeKind::Assign && is_name(assigned_name(*n.ast), c)) {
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
        size_t args = 0;
        for (const BasicBlock& b : fr.cfg.blocks) {
            for (const Event& e : b.events) {
                const bool inside = region.count(e.site) != 0;
                if (e.var == c) {
                    if (e.kind == Event::Kind::Def) continue;  // one of `bindings`, which are all there are
                    if (!inside) return;
                    if (e.role == ReadRole::CallArg) {
                        ++args;
                    } else if (!is_deref_only_role(e.role)) {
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
        if (flows[c].size() != args) return;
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

// Phase 3j: what the patterns of a `match` read, borrowed instead of copied (pattern-matching.md §10). The lowering keeps
// each such value in a local of its own (match_lowering.h) that is read by the tests after it and by the captures its case
// starts with, nothing else. It may borrow while everything between its binding and its last read runs no user code and
// releases nothing that could.
class PatternBorrows {
public:
    PatternBorrows(TypedFunctionBody& tfb, const ResolvedFunction& rf, const Types& types, const Interfaces& interfaces,
                   std::function<bool(const AstNode&)> safe_call)
        : tfb_(tfb), types_(types), interfaces_(interfaces), safe_call_(std::move(safe_call)) {
        for (const TypedNode& stmt : tfb.body.children) count_name_bindings(*stmt.ast, bindings_);
        for (const natpy::sema::ResolvedParam& p : rf.params) params_.insert(p.name);
        params_.insert(tfb.receiver_name);
    }

    void run() {
        visit(tfb_.body, /*in_loop=*/false);
        for (const auto& [name, read] : borrowed_) {
            read.node->annotations.storage = read.storage;
            borrows_[name] = read.storage;
        }
    }
    // The locals that own nothing.
    const std::map<std::string, TypedAnnotations::Storage>& borrows() const { return borrows_; }

private:
    using Storage = TypedAnnotations::Storage;
    struct Case {
        std::vector<TypedNode*> tests;     // its conditions,
        std::vector<TypedNode*> captures;  // and the captures its body starts with
    };
    struct Read {
        TypedNode* node = nullptr;  // the walrus, or the target of the assignment, that binds it
        Storage storage = Storage::Owned;
    };

    TypedFunctionBody& tfb_;
    const Types& types_;
    const Interfaces& interfaces_;
    std::function<bool(const AstNode&)> safe_call_;
    std::unordered_map<std::string, int> bindings_;
    std::unordered_set<std::string> params_;
    std::map<std::string, Read> borrowed_;
    std::map<std::string, Storage> borrows_;
    std::vector<Case> cases_;
    bool in_loop_ = false;

    void visit(TypedNode& n, bool in_loop) {
        if (n.kind == natpy::ir::TypedNodeKind::Block) {
            for (size_t i = 0; i < n.children.size(); ++i) {
                if (n.children[i].ast->has(natpy::sema::kMatchFirstField)) consider(n, i, in_loop);
            }
        }
        const bool loops = n.kind == natpy::ir::TypedNodeKind::For || n.kind == natpy::ir::TypedNodeKind::While;
        for (TypedNode& c : n.children) visit(c, in_loop || loops);
    }

    static void add_tests(TypedNode& test, std::vector<TypedNode*>& out) {
        if (test.kind == natpy::ir::TypedNodeKind::BoolOp) {
            for (TypedNode& part : test.children) add_tests(part, out);
        } else {
            out.push_back(&test);
        }
    }
    static void add_captures(TypedNode& block, std::vector<TypedNode*>& out) {
        for (TypedNode& s : block.children) {
            if (natpy::sema::match_role_of(*s.ast) != natpy::sema::match_role::kCapture) return;
            out.push_back(&s);
        }
    }

    // The `match` that starts at statement `at` of `block`, after the copies of its subject.
    void consider(TypedNode& block, size_t at, bool in_loop) {
        cases_.clear();
        in_loop_ = in_loop;
        for (TypedNode* branch = &block.children[at]; branch != nullptr;) {
            Case c;
            add_tests(branch->children[0], c.tests);
            add_captures(branch->children[1], c.captures);
            cases_.push_back(std::move(c));
            TypedNode* rest = branch->children.size() > 2 ? &branch->children[2] : nullptr;
            branch = nullptr;
            if (rest == nullptr) break;
            TypedNode& next = rest->children[0];
            if (next.ast->has(natpy::sema::kMatchCaseField) && !next.ast->has(natpy::sema::kMatchFirstField)) {
                branch = &next;
            } else {
                cases_.emplace_back();
                add_captures(*rest, cases_.back().captures);
            }
        }
        std::vector<std::string> found;
        for (size_t i = at; i-- > 0 && natpy::sema::match_role_of(*block.children[i].ast) == natpy::sema::match_role::kSubject;) {
            add_candidate(block.children[i].children[0], block.children[i].children[1], found);
        }
        for (const Case& c : cases_) {
            for (TypedNode* s : c.tests) {
                if (natpy::sema::match_role_of(*s->ast) == natpy::sema::match_role::kPlace) {
                    add_candidate(*s, s->children[0], found);
                }
            }
        }
        // Each retreat to an owner may make another value's stretch release something.
        for (bool changed = true; changed;) {
            changed = false;
            for (const std::string& name : found) {
                if (borrowed_.count(name) != 0 && !stays(name)) {
                    borrowed_.erase(name);
                    changed = true;
                }
            }
        }
    }

    static std::string bound_name(const TypedNode& n) {
        return n.kind == natpy::ir::TypedNodeKind::NamedExpr ? name_read(&n.ast->node("target"))
                                                             : n.ast->string_field("id").value();
    }

    void add_candidate(TypedNode& target, const TypedNode& value, std::vector<std::string>& found) {
        const Storage storage = storage_for(value);
        if (storage == Storage::Owned) return;
        const std::string name = bound_name(target);
        borrowed_[name] = {&target, storage};
        found.push_back(name);
    }

    // How a local can stand for `value` without a copy of it.
    Storage storage_for(const TypedNode& value) const {
        const ResolvedType& type = *value.type;
        if (value.kind == natpy::ir::TypedNodeKind::Name) {
            const std::string name = name_read(value.ast);
            if (!held_by_local(name)) return Storage::Owned;
            if (is_borrowable_ref_type(type)) return Storage::Borrow;
            // A value class, enums aside, is read where it lies; what `builtins` has is small, or boxed in more than one form.
            const ClassInterface* ci = type.nullable || type.id.module == "builtins" ? nullptr : find_class(interfaces_, type.id);
            if (ci == nullptr || ci->enum_kind != natpy::sema::EnumKind::None) return Storage::Owned;
            if (ci->category == natpy::sema::TypeCategory::Value) return Storage::View;
            // An abstract class; a generic one may be seen through a variance view, which only a handle keeps.
            return type.id.args.empty() ? Storage::Borrow : Storage::Owned;
        }
        if (value.annotations.narrowed_from.has_value()) return Storage::Owned;
        // The value a key was found with is where the search left it.
        if (natpy::sema::match_role_of(*value.ast) == natpy::sema::match_role::kItem) {
            return is_place(*value.ast) ? Storage::View : Storage::Owned;
        }
        // A number costs no more to copy than to point at.
        const bool scalar = type.category == natpy::sema::TypeCategory::Value && is_inert_value(type);
        return !scalar && is_place(*value.ast) ? Storage::View : Storage::Owned;
    }

    bool held_by_local(const std::string& name) const {
        return params_.count(name) != 0 || bindings_.count(name) != 0;
    }

    // A field reached from a local, or what a pattern reads of a builtin container, which a local always holds
    // (match_lowering.cpp). A field of what a call returns goes with it.
    bool is_place(const AstNode& e) const {
        if (e.kind() == "Name") return true;
        if (e.kind() == "Attribute") return accessed_field(e, types_, interfaces_) != nullptr && is_place(e.node("value"));
        if (e.kind() != "Subscript") return false;
        const std::string role = natpy::sema::match_role_of(e);
        const std::optional<ResolvedType>& base = type_of(e.node("value"), types_);
        if (role == natpy::sema::match_role::kElement) return is_builtin(base, {"list", "_VarTuple", "tuple"});
        return role == natpy::sema::match_role::kItem && is_builtin(base, {"dict"});
    }

    bool stays(const std::string& name) {
        const TypedNode& target = *borrowed_.at(name).node;
        const TypedNode* value = target.kind == natpy::ir::TypedNodeKind::NamedExpr ? &target.children[0] : nullptr;
        // What a local owns is there until the local is bound again, which no pattern of its `match` does.
        if (value != nullptr && value->kind == natpy::ir::TypedNodeKind::Name && borrowed_.count(name_read(value->ast)) == 0) {
            return true;
        }
        bool started = value == nullptr;  // the subject's copy is bound before the first case
        std::vector<const TypedNode*> before;  // what ran since the binding
        for (const Case& c : cases_) {
            for (TypedNode* s : c.tests) {
                if (!started) {
                    started = s == &target;
                    continue;
                }
                before.push_back(s);
                if (mentions_name(*s->ast, name) && !all_quiet(before, before.size())) return false;
            }
            if (!started) continue;
            std::vector<const TypedNode*> path = before;
            for (TypedNode* s : c.captures) {
                path.push_back(s);
                // What the last read's own capture replaces is released after it.
                if (mentions_name(*s->ast, name) && !all_quiet(path, path.size() - 1)) return false;
            }
            if (value != nullptr) return true;
        }
        return true;
    }

    // Whether the first `whole` of `steps` run no user code, their releases included, and the rest none but in theirs.
    bool all_quiet(const std::vector<const TypedNode*>& steps, size_t whole) {
        for (size_t i = 0; i < steps.size(); ++i) {
            if (!runs_no_user_code(*steps[i]) || (i < whole && !releases_quietly(*steps[i]))) return false;
        }
        return true;
    }

    const AstNode& computed(const TypedNode& step) const {
        const bool binds = step.kind == natpy::ir::TypedNodeKind::NamedExpr || step.kind == natpy::ir::TypedNodeKind::Assign;
        return binds ? step.ast->node("value") : *step.ast;
    }

    bool runs_no_user_code(const TypedNode& step) const {
        if (step.kind == natpy::ir::TypedNodeKind::Compare && step.annotations.constant_bool.has_value()) return true;
        const AstNode* e = &computed(step);
        // `list(s[1:])`, a starred capture.
        if (e->kind() == "Call" && e->node("func").has(natpy::sema::kMatchBuiltinField) &&
            name_read(&e->node("func")) == "list") {
            e = &argument(*e, 0);
        }
        LoopBodyScan scan{types_, interfaces_};
        scan.safe_call = safe_call_;
        scan.comprehensions = true;
        if (is_enum_test(*e)) {
            scan.expr(e->node("left"));
        } else {
            scan.expr(*e);
        }
        return scan.ok;
    }
    // A member compares as the number or the string it is.
    bool is_enum_test(const AstNode& e) const {
        if (e.kind() != "Compare" || natpy::sema::match_role_of(e) != natpy::sema::match_role::kValue) return false;
        const auto is_enum = [&](const AstNode& n) {
            const std::optional<ResolvedType>& t = type_of(n, types_);
            const ClassInterface* ci = find_class(interfaces_, t->id);
            return ci != nullptr && ci->enum_kind != natpy::sema::EnumKind::None;
        };
        const AstNode& value = e.list("comparators")[0].as_node();
        const std::optional<ResolvedType>& left = type_of(e.node("left"), types_);
        return is_enum(value) && (is_enum(e.node("left")) || is_inert_value(*left));
    }

    bool releases_quietly(const TypedNode& step) const {
        const bool walrus = step.kind == natpy::ir::TypedNodeKind::NamedExpr;
        if (!walrus && step.kind != natpy::ir::TypedNodeKind::Assign) return true;
        const std::string name = walrus ? name_read(&step.ast->node("target")) : name_read(assigned_name(*step.ast));
        if (borrowed_.count(name) != 0) return true;
        const auto bound = bindings_.find(name);
        if (!in_loop_ && bound->second == 1 && params_.count(name) == 0) return true;  // it held nothing
        const ResolvedType& held = *(walrus ? step.type : step.children[0].type);
        return is_inert_value(held) || release_safe(held.id, interfaces_);
    }
};

// Phases 3b and 3c, which share the function's fresh-binding facts (FrozenRegions). Phase 3b freezes list loops
// and marks their cursors (insert_loop_cursors). Phase 3c: inside a frozen region -- a `for` whose body cannot
// change any list -- a list local or parameter that the body indexes has its storage start and length read once,
// before the loop; each `L[k]` reads the hoisted storage (with no normalization or bounds check when `k` is
// provably in range), and a local bound as `x = L[k]` and only dereferenced there holds the element's raw `T*`.
// Returns the number of loop cursors and borrowed elements marked. Not for a generator: a borrow into the coroutine
// frame could dangle across a suspension.
int insert_frozen_loops(TypedFunctionBody& tfb, const ResolvedFunction& rf, const ResolvedInterface& iface,
                        const FunctionCfg& cfg, const Types& types, const std::unordered_set<std::string>& narrowed,
                        const Interfaces& interfaces,
                        const std::vector<std::pair<std::string, TypedNode*>>& param_reads,
                        std::vector<FieldCursor>& field_cursors) {
    FrozenRegions fr{cfg, types, interfaces, narrowed, tfb.body, iface, {}, {}, {}, {}};
    for (const natpy::sema::ResolvedParam& p : rf.params) fr.params.insert(p.name);
    fr.params.insert(tfb.receiver_name);  // "" for a function without one, which is no name
    fr.own_names = fr.params;
    for (const TypedNode& stmt : tfb.body.children) {
        count_name_bindings(*stmt.ast, fr.bindings);
        natpy::frontend::visit_name_bindings(*stmt.ast, /*nested=*/true, [&](NameBinding kind, const std::string& name) {
            if (kind == NameBinding::Parameter) fr.params.insert(name);
        });
        natpy::frontend::visit_name_bindings(*stmt.ast, /*nested=*/false, [&](NameBinding, const std::string& name) {
            fr.own_names.insert(name);
        });
    }
    fr.safe_call = [&](const AstNode& call) { return loop_safe_call(call, types, interfaces); };

    FreshBindings fb;
    fb.fresh = [&fr](const AstNode& t, const AstNode& value, TypedNode& loop) { return fr.fresh_binding(t, value, loop); };
    fb.fresh_target = [&fr](const AstNode& t) { return fr.declared_fresh(t); };
    fb.unaliased = [&](const std::string& name) {
        if (fr.params.count(name) != 0 || fr.bindings[name] != 1) return false;
        const AstNode* value = nullptr;
        for (const TypedNode& stmt : tfb.body.children) {
            if (value == nullptr) value = FrozenRegions::single_binding_value(*stmt.ast, name);
        }
        return value != nullptr &&
               (value->kind() == "Dict" || value->kind() == "DictComp" || fr.fresh_list_value(*value) ||
                builtin_name_call(*value, "dict", types)) &&
               std::all_of(tfb.body.children.begin(), tfb.body.children.end(), [&](const TypedNode& stmt) {
                   return only_unaliasing_uses(*stmt.ast, *stmt.ast, name, types);
               });
    };
    const int cursors = insert_loop_cursors(tfb.body, cfg, types, narrowed, interfaces, fb);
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
    FieldCursors field{fr, moved, converted, tfb.body, field_cursors, {}, {}};
    field.note_places(tfb.body);
    field.visit(tfb.body);
    return cursors + fr.borrowed;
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
    if (within.count(node.ast) != 0) node.annotations.closure_within_frame = true;
    for (TypedNode& c : node.children) mark_closures_within_frame(c, within);
}

void run_refcount_elision(std::map<std::string, TypedModule>& typed_modules,
                          std::map<std::string, ResolvedInterface>& interfaces,
                          const natpy::cli::Config& config, const AddressTaken* address_taken,
                          const std::set<std::string>* settled_modules) {
    if (!config.refcount_opt) {
        return;
    }
    const bool dump = std::getenv("NATPY_DUMP_REFCOUNT") != nullptr;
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

    compute_loop_safe(typed_modules, interfaces);

    for (auto& [module_name, tm] : typed_modules) {
        const ResolvedInterface& iface = interfaces.at(tm.dotted_name);

        for (auto& [qname, tfb] : tm.functions) {
            Types types;
            index_typed_nodes(tfb.body, types);
            std::unordered_set<std::string> narrowed;
            collect_narrowed_names(tfb.body, narrowed);

            const std::string key = tm.dotted_name + "::" + qname;
            ClassInterface* owner = nullptr;
            const ResolvedFunction& rf = function_of(interfaces, key, &owner);

            if (!tfb.receiver_name.empty()) {
                mark_closures_within_frame(tfb.body, closures_within_frame(tfb));
            }

            PatternBorrows patterns(tfb, rf, types, interfaces,
                                    [&](const AstNode& call) { return loop_safe_call(call, types, interfaces); });
            patterns.run();

            FunctionCfg cfg = build_function_cfg(tfb, &rf, tfb.receiver_name, types);
            SsaResult ssa = build_ssa(cfg);
            LivenessResult live = compute_liveness(cfg, ssa);
            EscapeResult esc = compute_escape(cfg, ssa);

            std::unordered_set<std::string> moved_vars;
            std::vector<std::pair<std::string, TypedNode*>> param_reads;
            int moves = insert_moves(cfg, live, tfb, types, patterns.borrows(), moved_vars, param_reads);
            std::unordered_set<std::string> cursor_sources;
            int cursors = insert_cursors(cfg, types, narrowed, moved_vars, rf.suspends(), cursor_sources);
            for (auto& [param, read] : param_reads) {
                if (cursor_sources.count(param) == 0) param_moves.push_back({read, tm.dotted_name, qname, param});
            }
            if (!rf.is_generator) {
                cursors += insert_frozen_loops(tfb, rf, iface, cfg, types, narrowed, interfaces, param_reads, field_cursors);
            }

            freeze_comprehensions(tfb.body, types, interfaces, [&](const AstNode& call) {
                return loop_safe_call(call, types, interfaces);
            });

            // Phase 5: a read of a frame-bound local through a NullableRef may dereference it without the
            // retaining `unwrap()` (see mark_deref_borrow_reads). A generator keeps its locals in the coroutine
            // frame and a suspension inside the full-expression would outlive the raw pointer, so it is out.
            if (!rf.suspends()) {
                std::unordered_set<std::string> walrus;
                for (const TypedNode& stmt : tfb.body.children) {
                    collect_walrus_targets(*stmt.ast, walrus);
                }
                // A pattern binds a value once, before the reads of it.
                std::erase_if(walrus, natpy::sema::is_pattern_place);
                std::unordered_set<std::string> eligible(cfg.ref_names.begin(), cfg.ref_names.end());
                std::erase_if(eligible, [&](const std::string& n) { return walrus.count(n) != 0; });
                mark_deref_borrow_reads(tfb.body, eligible);
            }

            if (dump) {
                std::cerr << "=== refcount-elision " << module_name << " === (" << moves << " moves, "
                          << cursors << " cursors)\n"
                          << cfg.dump(live) << dump_ssa(ssa, esc);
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
            if (rf.is_overload || rf.suspends() || !is_eligible_fn(rf, owner, interfaces) ||
                address_taken->methods.count(key) != 0 ||
                (owner == nullptr && address_taken->free_functions.count(qname) != 0)) {
                continue;
            }
            std::unordered_map<std::string, size_t> param_slot;
            for (size_t i = 0; i < rf.params.size(); ++i) {
                const natpy::sema::ResolvedParam& p = rf.params[i];
                const auto pass = p.type.passing();
                // Callable/tuple/type-param, or a defaulted / *args / kw-only slot: a borrowed `T*` has no
                // default value, which also keeps a decorator wrapper's defaulted `__natpy_<attr>` metadata
                // params (function-decorators.md §10) owning.
                if ((pass == natpy::sema::ParamPassing::Ref || pass == natpy::sema::ParamPassing::NullableRef) &&
                    is_borrowable_ref_type(p.type) && !p.has_default &&
                    p.kind == natpy::frontend::ParamKind::PositionalOrKeyword) {
                    param_slot[p.name] = i;
                }
            }
            if (param_slot.empty()) {
                continue;
            }
            // The parameters that are more than read through `->` or passed on. A parameter the body rebinds in any form
            // (`p = q`, `p = None`, `p += ...`, a tuple / `for` / `with ... as` / `except ... as` target, `del p`, a
            // walrus, a nested def or import of that name) is assigned an owning handle a borrowed `T*` cannot take (and
            // must keep the old value alive by itself): checked on the source, as the CFG has no def event for some of
            // these. A narrowed read of a `T | None` parameter that only drops the None reads the same pointer; so does
            // one at a class that an `isinstance` proved.
            std::unordered_set<std::string> owning;
            for (const TypedNode& stmt : tfb.body.children) {
                collect_scope_bindings(*stmt.ast, owning);
                collect_walrus_targets(*stmt.ast, owning);  // a walrus in a nested lambda, too
            }
            collect_converted_names(tfb.body, owning, /*downcasts=*/true);
            // *Every* call-argument use must be a resolved free-function flow we can follow (a method call,
            // constructor call, or opaque callee could take ownership).
            std::unordered_map<std::string, std::vector<std::pair<std::string, size_t>>> flows;
            collect_callarg_flows(tfb.body, param_slot, flows);
            std::unordered_map<std::string, size_t> callarg_uses;
            for (const BasicBlock& b : cfg.blocks) {
                for (const Event& e : b.events) {
                    if (e.kind != Event::Kind::Read) continue;
                    if (e.role == ReadRole::CallArg) {
                        callarg_uses[e.var]++;
                    } else if (!is_deref_only_role(e.role)) {
                        owning.insert(e.var);
                    }
                }
            }

            FnBorrowFacts f;
            f.key = key;
            for (const auto& [pn, i] : param_slot) {
                // A name a nested scope declares `nonlocal` is left out of the CFG, which so saw no capture of it.
                const auto entry = ssa.param_value.find(pn);
                f.params.push_back({i, entry == ssa.param_value.end() || esc.escapes(entry->second) ||
                                           owning.count(pn) != 0 || callarg_uses[pn] != flows[pn].size(),
                                    flows[pn]});
            }
            borrow_facts.push_back(std::move(f));
        }
    }

    // Call-graph escape fixpoint: every eligible Ref parameter starts
    // Borrowed and monotonically retreats to Owned on any evidence of escape
    // -- a local escape, or flowing into an Owned / opaque parameter slot of
    // another call. Terminates because the lattice only moves one way.
    std::map<std::pair<std::string, size_t>, bool> borrows;  // (function key, slot); any other slot retains
    for (const FnBorrowFacts& f : borrow_facts) {
        for (const FnBorrowFacts::Param& p : f.params) borrows[{f.key, p.slot}] = !p.disqualified;
    }
    // The interfaces say that the function `key` names only borrows its parameter `slot`.
    auto lends = [&](const std::string& key, size_t slot) {
        return function_of(interfaces, key).params.at(slot).ownership == natpy::sema::ParamOwnership::Borrowed;
    };
    auto slot_borrows = [&](const std::pair<std::string, size_t>& flow) {
        if (settled_modules != nullptr && settled_modules->count(flow.first.substr(0, flow.first.find("::"))) != 0) {
            return lends(flow.first, flow.second);
        }
        const auto known = borrows.find(flow);
        return known != borrows.end() && known->second;
    };
    bool changed = true;
    while (changed) {
        changed = false;
        for (const FnBorrowFacts& f : borrow_facts) {
            for (const FnBorrowFacts::Param& p : f.params) {
                bool& borrowed = borrows[{f.key, p.slot}];
                if (borrowed && !std::all_of(p.flows.begin(), p.flows.end(), slot_borrows)) {
                    borrowed = false;
                    changed = true;
                }
            }
        }
    }

    // Write the result back into the resolved interfaces so S6 emits the
    // borrowed `T*` signature and the pointer-passing call sites.
    int borrowed_total = 0;
    for (const auto& [parameter, borrowed] : borrows) {
        if (!borrowed) continue;
        function_of(interfaces, parameter.first).params[parameter.second].ownership = natpy::sema::ParamOwnership::Borrowed;
        ++borrowed_total;
    }
    for (const FieldCursor& c : field_cursors) {
        const bool lent = std::all_of(c.flows.begin(), c.flows.end(),
                                      [&](const auto& flow) { return lends(flow.first, flow.second); });
        for (TypedNode* t : c.targets) t->annotations.field_cursor = lent;
    }

    // An owning parameter forwarded at its last use gives its reference up, like a local.
    for (const ParamMove& m : param_moves) {
        const ResolvedFunction& fn = function_of(interfaces, m.module + "::" + m.function);
        const bool owning = std::none_of(fn.params.begin(), fn.params.end(), [&](const natpy::sema::ResolvedParam& p) {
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
