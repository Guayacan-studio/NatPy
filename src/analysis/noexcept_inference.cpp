#include "noexcept_inference.h"

#include <algorithm>
#include <cstdlib>
#include <functional>
#include <iostream>
#include <optional>
#include <set>
#include <vector>

#include "../sema/redefinitions.h"
#include "../cli/config.h"
#include "../codegen/noexcept_check.h"
#include "../frontend/glue_call.h"
#include "interface_lookup.h"

namespace natpy::analysis {
namespace {

using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::frontend::NameBinding;
using natpy::frontend::NoexceptSpec;
using natpy::ir::CalleeRef;
using natpy::ir::TypedFunctionBody;
using natpy::ir::TypedModule;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;
using natpy::sema::ClassInterface;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedType;
using natpy::sema::TypeId;

// Between a function's key and the name of a closure in it, whose body is a fact of its own.
const std::string kLocals = ".<locals>.";

// A fact one subtree's nothrow-ness depends on.
enum class DepKind {
    Body,      // nothrow of exactly this implementation
    Defaults,  // its call-site defaults
    Fields,    // a class's synthesized-constructor field defaults
    Gen,       // a generator's body
    Slot,      // the vtable slot a non-exact call reaches is noexcept
};

struct Dep {
    DepKind kind;
    std::string key;
    bool operator<(const Dep& o) const { return kind != o.kind ? kind < o.kind : key < o.key; }
};

// What a subtree may throw: its own operations (`thrown`) or whatever a failed dependency throws. Every exception
// a typed `except` sees is a NatPy one (foreign C++ exceptions are translated, exceptions.md §7), so one bit is
// enough. `reason` names the first source, and is empty when nothing throws. `checked_reason` leaves out
// `__emit_cpp__` glue, which only its author can vouch for: an explicit `@__noexcept__` is verified against it
// (cpp-glue.md).
struct Effect {
    std::set<Dep> deps;
    std::string reason;
    std::string checked_reason;

    void raise(const std::string& why) {
        raise_glue(why);
        if (checked_reason.empty()) checked_reason = why;
    }
    void raise_glue(const std::string& why) {
        if (reason.empty()) reason = why;
    }
    void merge(const Effect& o) {
        if (reason.empty()) reason = o.reason;
        if (checked_reason.empty()) checked_reason = o.checked_reason;
        deps.insert(o.deps.begin(), o.deps.end());
    }
    bool local_throw() const { return !reason.empty(); }
};

std::string span_text(const TypedNode& n) {
    return std::to_string(n.span.line.value_or(0)) + ":" + std::to_string(n.span.column.value_or(0));
}

bool is_py_number(const ResolvedType& t) {
    return !t.is_native_cpp &&
           (is_builtin_named(t, "int") || is_builtin_named(t, "float") || is_builtin_named(t, "bool"));
}

bool is_text(const TypeId& id) {
    return is_builtin_named(id, "str") || is_builtin_named(id, "bytes") || is_builtin_named(id, "bytearray");
}

// `a`, a numeric literal: its value and whether a `-` stands before it; nullptr for anything else.
struct NumericLiteral {
    const AstValue* value = nullptr;
    bool negated = false;
};
NumericLiteral numeric_literal(const AstNode* a) {
    NumericLiteral literal;
    if (a->kind() == "UnaryOp" && a->node("op").kind() == "USub") {
        literal.negated = true;
        a = a->child("operand");
    }
    if (a->kind() != "Constant") return {};
    literal.value = a->get("value");
    if (!literal.value->is_int() && !literal.value->is_double()) return {};
    return literal;
}

// A numeric literal other than 0; `nonneg` also requires it to be positive.
bool is_nonzero_literal(const AstNode* a, bool nonneg = false) {
    const NumericLiteral literal = numeric_literal(a);
    if (literal.value == nullptr || (nonneg && literal.negated)) return false;
    return literal.value->is_double() ? literal.value->as_double() != 0.0 : literal.value->as_int() != 0;
}

// `a` divides an int, so a number there is one.
bool is_minus_one_literal(const AstNode* a) {
    const NumericLiteral literal = numeric_literal(a);
    return literal.negated && literal.value->as_int() == 1;
}

bool is_constant_true(const AstNode* a) {
    if (a->kind() != "Constant") return false;
    const AstValue* v = a->get("value");
    return v->is_bool() && v->as_bool();
}

// Whether control never leaves the statement `n` at its end (cfg.cpp builds no block after it).
bool never_falls_through(const TypedNode& n) {
    switch (n.kind) {
        case TypedNodeKind::Return:
        case TypedNodeKind::Raise:
        case TypedNodeKind::Break:
        case TypedNodeKind::Continue: return true;
        case TypedNodeKind::Block: return std::any_of(n.children.begin(), n.children.end(), never_falls_through);
        case TypedNodeKind::If:
            return n.children.size() == 3 && never_falls_through(n.children[1]) && never_falls_through(n.children[2]);
        case TypedNodeKind::Try: {
            const auto handlers = n.children.begin() + 1;
            const auto orelse = handlers + static_cast<std::ptrdiff_t>(n.ast->list("handlers").size());
            const bool body =
                never_falls_through(n.children[0]) || (!n.ast->list("orelse").empty() && never_falls_through(*orelse));
            return body && std::all_of(handlers, orelse, never_falls_through);
        }
        default: return false;
    }
}

bool yields(const TypedNode& n) {
    return n.kind == TypedNodeKind::Yield || std::any_of(n.children.begin(), n.children.end(), yields);
}

// Drops the statements that can never run: no analysis sees them, so none has decided how they read a local. A `yield`
// among them stays, since it is what makes the function a generator.
void drop_unreachable(TypedNode& n) {
    if (n.kind == TypedNodeKind::Block) {
        const auto last = std::find_if(n.children.begin(), n.children.end(), never_falls_through);
        if (last != n.children.end() && std::none_of(last + 1, n.children.end(), yields)) {
            n.children.erase(last + 1, n.children.end());
        }
    }
    for (TypedNode& c : n.children) drop_unreachable(c);
}

class Analyzer {
public:
    Analyzer(Interfaces& interfaces, const cli::Config& config) : interfaces_(interfaces), config_(config) {}

    bool run(std::map<std::string, TypedModule>& typed_modules, const std::vector<std::vector<std::string>>& waves,
             diagnostics::DiagnosticSink& diagnostics) {
        bool ok = true;
        for (const auto& wave : waves) {
            for (const std::string& m : wave) {
                const auto typed = typed_modules.find(m);
                if (typed != typed_modules.end() && !analyze_module(typed->second, diagnostics)) ok = false;
            }
        }
        return ok;
    }

private:
    Interfaces& interfaces_;
    const cli::Config& config_;

    // The module being analyzed: its fact nodes (key -> local effect, current value).
    struct Fact {
        Effect local;
        bool value = true;
        bool pinned = false;
    };
    std::string module_;
    std::map<Dep, Fact> facts_;
    // Per function: names bound in its own frame (params and assignment targets), for narrowed reads.
    std::set<std::string> frame_names_;
    std::set<std::string> global_names_;
    // The enclosing function's local closures called by name: name -> fact key (noexcept-inference.md §5).
    std::map<std::string, std::string> closures_;
    // The enclosing function's locals bound exactly once, by `name = <value>`: name -> the value, so that
    // `next(it, default)` can see what the iterator `it` was made from (noexcept-inference.md §6, Iteration).
    std::map<std::string, const TypedNode*> iter_locals_;
    // Nodes to stamp TypedAnnotations::may_throw on once the module's facts are final.
    std::vector<std::pair<TypedNode*, Effect>> stamps_;

    // ---- interface lookups ----

    const ClassInterface* find_class(const TypeId& id) const { return analysis::find_class(interfaces_, id); }

    // ---- type predicates (noexcept-inference.md §6) ----

    bool chain_declares(const ClassInterface& ci, const std::string& name) const {
        return analysis::chain_declares(interfaces_, ci, name);
    }
    bool eq_nothrow(const TypeId& id) const { return analysis::eq_nothrow(interfaces_, id); }

    // Hashing a value of type `id` cannot throw (and neither can the `==` a hash container pairs it with).
    bool hash_nothrow(const TypeId& id) const {
        if (!eq_nothrow(id)) return false;
        for (const char* n : {"int", "float", "bool", "str", "bytes"}) {
            if (is_builtin_named(id, n)) return true;
        }
        if (is_builtin_named(id, "tuple")) {
            for (const TypeId& a : id.args) {
                if (!hash_nothrow(a)) return false;
            }
            return true;
        }
        const ClassInterface* ci = find_class(id);
        if (ci == nullptr) return true;  // a primitive or None
        if (ci->enum_kind != natpy::sema::EnumKind::None) return true;
        if (ci->is_value_type) {
            bool user_hash = std::any_of(ci->methods.begin(), ci->methods.end(),
                                         [](const ResolvedFunction& m) { return m.name == "__hash__"; });
            // Only a synthesized hash is a pure function of the fields; an unhashable one raises TypeError.
            return !user_hash &&
                   natpy::sema::dataclass_hash_action(*ci) == natpy::sema::DataclassHashAction::Synthesize &&
                   value_fields_all(interfaces_, *ci, [&](const TypeId& t) { return hash_nothrow(t); });
        }
        return !chain_has_dunder(interfaces_, *ci, "__hash__");  // final, or eq_nothrow had refused it
    }

    // `if x:` / `not x` / `x and y` on a value of type `t`.
    bool truthiness_nothrow(const std::optional<ResolvedType>& t) const {
        if (!t.has_value() || t->is_type_param) return false;
        if (t->is_native_cpp || is_py_number(*t) || is_text(t->id) || is_builtin_container(t->id)) return true;
        if (t->id.name == "None") return true;
        const ClassInterface* ci = find_class(t->id);
        if (ci == nullptr) return false;
        if (ci->enum_kind != natpy::sema::EnumKind::None) return true;
        if (natpy::sema::truth_is_dynamic(*ci, [this](const TypeId& id) { return find_class(id); })) return false;
        if (t->nullable && !ci->is_value_type) return !chain_declares(*ci, "__bool__") && !chain_declares(*ci, "__len__");
        return !ci->is_interface && !chain_declares(*ci, "__bool__") && !chain_declares(*ci, "__len__");
    }

    // ---- the classifier ----

    Effect classify(TypedNode& n) {
        Effect full = classify_own(n);
        // A call's own operation is recorded by classify_call; any other node is stamped with its whole
        // subtree's effect, which over-approximates its own.
        if (n.kind != TypedNodeKind::Call) stamps_.emplace_back(&n, full);
        return full;
    }

    void children_into(TypedNode& n, Effect& e, size_t from = 0) {
        for (size_t i = from; i < n.children.size(); ++i) e.merge(classify(n.children[i]));
    }

    void conversions_into(const TypedNode& n, Effect& e) {
        const natpy::ir::TypedAnnotations& a = n.annotations;
        if (a.conversions.has(natpy::ir::ConversionKind::Unbox)) e.raise("unbox@" + span_text(n));
        // The type parameter may stand for a nullable type, whose None a non-nullable `object` refuses.
        const bool boxed = a.conversions.boxes() || (a.join.has_value() && a.join->conversions.boxes());
        if (boxed && is_type_param(n.type)) e.raise("box@" + span_text(n));
    }

    void callee_into(const TypedNode& n, Effect& e) {
        if (!n.annotations.callee.has_value()) {
            e.raise("dunder@" + span_text(n));
            return;
        }
        callee_ref_into(*n.annotations.callee, n.annotations.selected_overload, n, e);
    }

    void callee_ref_into(const CalleeRef& c, std::optional<size_t> selected_overload, const TypedNode& n, Effect& e) {
        if (c.kind == CalleeRef::Kind::TrivialCtor) return;
        if (c.kind == CalleeRef::Kind::SynthesizedDataclassCtor) {
            e.deps.insert({DepKind::Fields, c.key});
            return;
        }
        std::string key = c.key;
        const ResolvedFunction* rf = find_function(interfaces_, key);
        if (rf == nullptr) {
            e.raise("unresolved-callee@" + span_text(n));
            return;
        }
        if (!rf->overloads.empty()) {
            if (!selected_overload.has_value()) {
                e.raise("overload-set@" + span_text(n));
                return;
            }
            key += "#" + std::to_string(*selected_overload);
        }
        bool has_defaults = false;
        for (const natpy::sema::ResolvedParam& p : rf->params) has_defaults |= p.has_default;
        if (has_defaults) e.deps.insert({DepKind::Defaults, key});
        e.deps.insert({c.exact ? DepKind::Body : DepKind::Slot, key});
    }

    static std::string func_name(const TypedNode& call) {
        const AstNode& f = call.ast->node("func");
        if (f.kind() == "Name") return f.string_field("id").value_or("");
        return "";
    }

    // A builtin intrinsic codegen lowers by name (emit_source.cpp's emit_call); nullopt when not one.
    std::optional<bool> intrinsic_nothrow(TypedNode& n, const std::string& fname) {
        auto arg_type = [&](size_t i) -> std::optional<ResolvedType> {
            return i < n.children.size() ? n.children[i].type : std::nullopt;
        };
        auto all_args = [&](const std::function<bool(const ResolvedType&)>& pred) {
            for (const TypedNode& c : n.children) {
                if (!c.type.has_value() || !pred(*c.type)) return false;
            }
            return true;
        };
        auto primitive = [&](const ResolvedType& t) {
            return t.is_native_cpp || is_py_number(t) || is_builtin_named(t, "str") || t.id.name == "None";
        };
        if (fname == "isinstance" || fname == "issubclass" || fname == "id" || fname == "type" || fname == "callable" ||
            (fname == "super" && n.children.empty())) {
            return true;
        }
        if (fname == "len") {
            std::optional<ResolvedType> t = arg_type(0);
            return t.has_value() && !t->is_type_param && (is_builtin_container(t->id) || is_text(t->id));
        }
        if (fname == "abs") return all_args([](const ResolvedType& t) { return is_py_number(t); });
        // A native argument is excluded: int() of an unsigned 64-bit value above INT64_MAX raises OverflowError.
        // int() of a float raises on NaN, an infinity and past 64 bits (numeric.h's natpy_float_to_int).
        if (fname == "int") {
            return n.children.size() == 1 &&
                   all_args([](const ResolvedType& t) { return is_py_number(t) && !is_builtin_named(t, "float"); });
        }
        if (fname == "float") {
            return n.children.size() == 1 && all_args([](const ResolvedType& t) { return is_py_number(t); });
        }
        if (fname == "bool") return n.children.size() == 1 && truthiness_nothrow(arg_type(0));
        if (fname == "print" || fname == "str" || fname == "repr") return all_args(primitive);
        if (fname == "min" || fname == "max") {
            return n.annotations.is_multi_arg_max_min_call &&
                   all_args([](const ResolvedType& t) { return is_py_number(t) || is_builtin_named(t, "str"); });
        }
        // round() of a float raises like int() of one (natpy_round_half_even).
        if (fname == "round") {
            return n.children.size() == 1 && !n.annotations.round_ndigits &&
                   all_args([](const ResolvedType& t) { return is_py_number(t) && !is_builtin_named(t, "float"); });
        }
        return std::nullopt;
    }

    Effect classify_call(TypedNode& n) {
        Effect args;
        children_into(n, args);
        Effect e = classify_call_itself(n);
        // Part of the call itself (the CFG sees no node for it): a `*src` argument is iterated into the
        // call's pack, a `**src` one walked as a mapping.
        for (const TypedNode& c : n.children) {
            if (c.annotations.is_spread_arg) iteration_into(c, e);
        }
        if (n.annotations.call_binding.has_value() && !n.annotations.call_binding->kwarg_spreads.empty()) {
            e.raise("kwarg-spread@" + span_text(n));
        }
        stamps_.emplace_back(&n, e);
        e.merge(args);
        return e;
    }

    // A `set`/`dict` method that only hashes and compares its key: `s.add(x)`, `s.discard(x)`, `d.get(k[, default])`,
    // `d.pop(k, default)` (the two-argument form; `pop(k)` is bound to `_natpy_pop_required`, which raises KeyError) and
    // `d.setdefault(k, default)`. Their stdlib bodies are `x in c` / a store / an erase, so they cannot throw when the
    // key's `==` and hash cannot, the rule for an `in` test or a dict store (see compare/store classification). The
    // receiver must be the builtin final `set`/`dict` itself: `d.get` is `_Mapping`'s, dispatching through `__contains__`.
    // children: the receiver, then the arguments given.
    bool hashed_container_method_nothrow(const TypedNode& n) const {
        const natpy::ir::TypedAnnotations& a = n.annotations;
        if (!a.callee.has_value() || n.children.empty() || !n.children[0].type.has_value()) return false;
        const ResolvedType& recv = *n.children[0].type;
        if (recv.is_type_param || recv.id.args.empty() || !hash_nothrow(recv.id.args[0])) return false;
        const std::string& key = a.callee->key;
        if (key == "builtins::set.add" || key == "builtins::set.discard") return true;
        const bool dict_method = key == "builtins::_Mapping.get" || key == "builtins::dict._natpy_get" ||
                                 key == "builtins::dict._natpy_get_or" || key == "builtins::dict.pop" ||
                                 key == "builtins::dict.setdefault";
        return dict_method && is_builtin_named(recv, "dict");
    }

    // The call's own operation, its arguments excluded.
    Effect classify_call_itself(TypedNode& n) {
        Effect e;
        const natpy::ir::TypedAnnotations& a = n.annotations;
        std::string fname = func_name(n);
        if (a.is_range_ctor_call || a.is_slice_ctor_call || a.is_list_from_range_call || a.cython_native_call) return e;
        if (a.is_next_call) {
            // Only the one-argument form can raise (StopIteration, emit_source.cpp's `next` lowering); with a
            // default the lowered IIFE is `__iter__()`, `__next__()`, `__value__()`, else the default, which
            // cannot throw when advancing the iterator cannot (the iteration rule). Any other source may throw.
            Effect it;
            if (a.next_call_has_default) iteration_source_into(n.children[0], it);
            if (it.local_throw() || !a.next_call_has_default) {
                e.raise("next@" + span_text(n));
                return e;
            }
            return it;
        }
        // `iter(x)` is `x.__iter__()`: when iterating `x` cannot throw, creating its iterator (an allocation, like
        // a container display) cannot either. Otherwise it is the generic stdlib call, which may.
        if (is_builtin_iter_call(n)) {
            Effect it;
            iteration_into(n.children[0], it);
            if (!it.local_throw()) return it;
        }
        if (a.fixed_tuple_method || a.stdlib_intrinsic_call || a.enum_class_builtin_type || a.attr_dunder_call) {
            e.raise("intrinsic@" + span_text(n));
            return e;
        }
        if (a.is_typing_cast) {
            // An identity cast emits its operand; anything else checks at run time.
            if (n.children.empty() || !n.type.has_value() || !n.children.back().type.has_value() ||
                n.children.back().type->id != n.type->id) {
                e.raise("cast@" + span_text(n));
            }
            return e;
        }
        // A name rebound by a local or at module level is an ordinary call, whatever its spelling.
        bool builtin_callee =
            !a.callee_name_rebound && (!a.callee.has_value() || a.callee->key == "builtins::" + fname);
        if (!fname.empty() && builtin_callee) {
            if (std::optional<bool> ok = intrinsic_nothrow(n, fname)) {
                if (!*ok) e.raise("builtin-" + fname + "@" + span_text(n));
                return e;
            }
        }
        if (hashed_container_method_nothrow(n)) return e;
        if (a.callee.has_value()) {
            callee_into(n, e);
        } else if (auto c = closures_.find(fname); !fname.empty() && c != closures_.end() &&
                                                   !a.callee_narrowed_from.has_value() && !a.call_binding.has_value()) {
            e.deps.insert({DepKind::Body, c->second});
        } else {
            e.raise("call@" + span_text(n));
        }
        return e;
    }

    static const std::string& op_kind(const AstNode* ast) { return ast->node("op").kind(); }

    // The binary arithmetic operator `op` on `l` and `r`, whose right operand's AST is `rhs`.
    void binop_into(const std::string& op, const std::optional<ResolvedType>& l, const std::optional<ResolvedType>& r,
                    const AstNode* rhs, const TypedNode& at, Effect& e) {
        if (!l.has_value() || !r.has_value() || l->is_type_param || r->is_type_param) {
            e.raise("generic-op@" + span_text(at));
            return;
        }
        bool numbers = (is_py_number(*l) || l->is_native_cpp) && (is_py_number(*r) || r->is_native_cpp);
        if (!numbers) {
            if (op == "Add" && is_builtin_named(*l, "str") && is_builtin_named(*r, "str")) return;
            e.raise("op-" + op + "@" + span_text(at));
            return;
        }
        bool native = l->is_native_cpp || r->is_native_cpp;
        bool floaty = is_builtin_named(*l, "float") || is_builtin_named(*r, "float");
        if (op == "Div" || op == "FloorDiv" || op == "Mod") {
            // A native float divides by IEEE rules and a native integer `/` is raw C++; everything else
            // raises ZeroDivisionError on a zero divisor.
            bool native_float = native && (l->id.name.find("float") != std::string::npos ||
                                           l->id.name.find("double") != std::string::npos);
            // An int `// -1` overflows for the one dividend -2**63 (numeric.h's natpy_ifloordiv).
            const bool minus_one = !native && !floaty && op == "FloorDiv" && is_minus_one_literal(rhs);
            if ((native && (native_float || op == "Div") && !floaty) || (is_nonzero_literal(rhs) && !minus_one)) return;
            e.raise("zero-division@" + span_text(at));
            return;
        }
        // A Python-number `**` raises on overflow, a negative int exponent, `0.0 ** -1` and a negative base
        // under a fractional exponent (numeric.h's natpy_int_pow/natpy_float_pow); a native one wraps.
        if (op == "Pow" && !native) {
            e.raise("pow@" + span_text(at));
            return;
        }
        if ((op == "LShift" || op == "RShift") && !is_nonzero_literal(rhs, true) && rhs->kind() != "Constant") {
            e.raise("shift@" + span_text(at));  // a negative count raises ValueError
        }
    }

    Effect classify_compare(TypedNode& n) {
        Effect e;
        children_into(n, e);
        const std::vector<AstValue>& ops = n.ast->list("ops");
        for (size_t i = 0; i < ops.size(); ++i) {
            using Rule = natpy::ir::TypedAnnotations::ComparePair::Rule;
            const std::string& op = ops[i].as_node().kind();
            const natpy::ir::TypedAnnotations::ComparePair& pair = n.annotations.compare_pairs[i];
            const std::optional<ResolvedType>& l = n.children[i].type;
            const std::optional<ResolvedType>& r = n.children[i + 1].type;
            if (pair.rule == Rule::DynamicEq) {
                e.raise("py-eq@" + span_text(n));
                continue;
            }
            if (op == "Is" || op == "IsNot") {
                // Two Callables without a function of their own refuse to be compared (function.h).
                const auto is_callable = [](const auto& t) { return is_named(t, "Callable"); };
                // Values of a type parameter may be such, or have a user's `__eq__` (natpy_same_object).
                if ((is_callable(l) && is_callable(r)) || (is_type_param(l) && is_type_param(r)))
                    e.raise("callable-identity@" + span_text(n));
                continue;
            }
            if (pair.result.has_value()) {
                e.raise("compare-dunder@" + span_text(n));
                continue;
            }
            if ((op == "Eq" || op == "NotEq") && pair.rule == Rule::IsNone) continue;
            if (pair.rule == Rule::Dunder) {
                e.raise("compare-dunder@" + span_text(n));
                continue;
            }
            if (!l.has_value() || !r.has_value()) {
                e.raise("compare@" + span_text(n));
                continue;
            }
            if (op == "In" || op == "NotIn") {
                if (is_builtin_named(*r, "str") && is_builtin_named(*l, "str")) continue;
                bool hashed = is_builtin_named(*r, "dict") || is_builtin_named(*r, "set") ||
                              is_builtin_named(*r, "frozenset") || is_builtin_named(*r, "_OrderedDict");
                bool sequence = is_builtin_named(*r, "list") || is_builtin_named(*r, "tuple") ||
                                is_builtin_named(*r, "_VarTuple");
                if ((hashed || sequence) && !r->id.args.empty() &&
                    (hashed ? hash_nothrow(r->id.args[0]) : eq_nothrow(r->id.args[0]))) {
                    if (!is_builtin_named(*r, "tuple") || std::all_of(r->id.args.begin(), r->id.args.end(),
                                                                      [&](const TypeId& t) { return eq_nothrow(t); })) {
                        continue;
                    }
                }
                e.raise("in@" + span_text(n));
                continue;
            }
            if ((is_py_number(*l) || l->is_native_cpp) && (is_py_number(*r) || r->is_native_cpp)) continue;
            if (l->is_type_param || r->is_type_param) {
                e.raise("generic-compare@" + span_text(n));
                continue;
            }
            if ((op == "Eq" || op == "NotEq") && eq_nothrow(l->id) && eq_nothrow(r->id)) {
                continue;
            }
            if (op != "Eq" && op != "NotEq" && is_builtin_named(*l, "str") && is_builtin_named(*r, "str")) continue;
            e.raise("compare-" + op + "@" + span_text(n));
        }
        return e;
    }

    // Whether `n` is a call of the builtin one-argument `iter`.
    bool is_builtin_iter_call(const TypedNode& n) const {
        return n.kind == TypedNodeKind::Call && n.children.size() == 1 && n.annotations.callee.has_value() &&
               n.annotations.callee->key == "builtins::iter" && !n.children[0].annotations.is_spread_arg;
    }

    // What advancing `src`, the first argument of `next(src, default)`, may do: the `for`-loop iteration rule applied
    // to `src`, to `x` for `iter(x)`, or to the value a local bound exactly once was made from (`it = iter(x)`,
    // `g = gen()`). A name with another binding, a parameter and any other iterator may throw.
    void iteration_source_into(const TypedNode& src, Effect& e, bool via_local = false) {
        if (is_builtin_iter_call(src)) {
            iteration_into(src.children[0], e);
            return;
        }
        if (!via_local && src.kind == TypedNodeKind::Name) {
            auto it = iter_locals_.find(src.ast->string_field("id").value_or(""));
            if (it != iter_locals_.end()) {
                iteration_source_into(*it->second, e, true);
                return;
            }
        }
        iteration_into(src, e);
    }

    // `for`-loop / comprehension iteration over the value `iter`.
    void iteration_into(const TypedNode& iter, Effect& e) {
        const natpy::ir::TypedAnnotations& a = iter.annotations;
        if (a.is_range_ctor_call) return;
        const std::optional<ResolvedType>& t = iter.type;
        if (!t.has_value() || t->is_type_param) {
            e.raise("iteration@" + span_text(iter));
            return;
        }
        if (t->is_generator) {
            // Direct `for x in gen(...)`: the generator's own body fact.
            if (iter.kind == TypedNodeKind::Call && a.callee.has_value() && a.callee->exact) {
                e.deps.insert({DepKind::Gen, a.callee->key});
                return;
            }
            e.raise("generator-iteration@" + span_text(iter));
            return;
        }
        if (!a.iteration_element_type.has_value() && (is_builtin_container(t->id) || is_text(t->id))) {
            return;
        }
        e.raise("iteration@" + span_text(iter));
    }

    // A store into `target` (an assignment / `for` / `with` target).
    void store_into(TypedNode& target, Effect& e) {
        switch (target.kind) {
        case TypedNodeKind::Name:
            return;
        case TypedNodeKind::Attribute:
            children_into(target, e);
            if (target.annotations.field_access) return;
            if (target.annotations.callee.has_value()) {
                callee_into(target, e);
                return;
            }
            e.raise("attribute-store@" + span_text(target));
            return;
        case TypedNodeKind::TupleExpr:
        case TypedNodeKind::ListExpr:
            if (target.annotations.unpack.has_value() && !target.annotations.unpack->fixed) {
                e.raise("unpack@" + span_text(target));
            }
            for (TypedNode& c : target.children) store_into(c, e);
            return;
        case TypedNodeKind::Subscript: {
            children_into(target, e);
            const std::optional<ResolvedType>& base = target.children[0].type;
            bool dict_store =
                base.has_value() && (is_builtin_named(*base, "dict") || is_builtin_named(*base, "_OrderedDict")) &&
                !base->id.args.empty() && hash_nothrow(base->id.args[0]) && !target.annotations.callee.has_value();
            if (!dict_store) e.raise("item-store@" + span_text(target));
            return;
        }
        default:
            e.merge(classify(target));
            e.raise("store@" + span_text(target));
        }
    }

    Effect classify_try(TypedNode& n) {
        Effect e;
        Effect body = classify(n.children[0]);
        // A bare `except:` and `except Exception`/`except BaseException` absorb everything the block throws;
        // typed handlers absorb nothing (no exception-class summaries).
        bool catch_all = false;
        auto names_exception = [&](const AstNode& t) {
            if (t.kind() != "Name") return false;
            std::string id = t.string_field("id").value_or("");
            return (id == "Exception" || id == "BaseException") && !shadows_builtin(id);
        };
        for (const AstNode& handler : n.ast->nodes("handlers")) {
            const AstNode* type = handler.child("type");
            if (type == nullptr) {
                catch_all = true;
                continue;
            }
            catch_all |= names_exception(*type);
            if (type->kind() == "Tuple") {
                for (const AstNode& member : type->nodes("elts")) catch_all |= names_exception(member);
            }
        }
        if (catch_all) body = Effect{};
        e.merge(body);
        children_into(n, e, 1);
        return e;
    }

    // Whether `name` in this module means something other than the builtin of that name: a class, a type alias
    // or an imported name from another module.
    bool shadows_builtin(const std::string& name) const {
        const ResolvedInterface& own = interfaces_.at(module_);
        if (own.classes.count(name) + own.type_aliases.count(name) + own.generic_type_aliases.count(name) != 0)
            return true;
        auto sit = own.symbol_table.find(name);
        return sit != own.symbol_table.end();
    }

    // Comprehension children: per generator [iter, target, ifs...], then the element(s).
    Effect classify_comprehension(TypedNode& n) {
        Effect e;
        size_t i = 0;
        for (const AstNode& g : n.ast->nodes("generators")) {
            e.merge(classify(n.children[i]));
            iteration_into(n.children[i], e);
            store_into(n.children[i + 1], e);
            i += 2;
            for (size_t ifs = g.list("ifs").size(); ifs > 0; --ifs, ++i) {
                e.merge(classify(n.children[i]));
                if (!truthiness_nothrow(n.children[i].type)) e.raise("truthiness@" + span_text(n));
            }
        }
        children_into(n, e, i);
        if (n.kind != TypedNodeKind::ListComp) {
            const std::optional<ResolvedType>& t = n.type;
            if (!t.has_value() || t->id.args.empty() || !hash_nothrow(t->id.args[0])) e.raise("hash@" + span_text(n));
        }
        return e;
    }

    Effect classify_joined_str(TypedNode& n) {
        Effect e;
        children_into(n, e);
        for (const AstNode& v : n.ast->nodes("values")) {
            if (v.kind() == "FormattedValue" &&
                (v.child("format_spec") != nullptr || v.int_field("conversion") != -1)) {
                e.raise("fstring-spec@" + span_text(n));
            }
        }
        for (const TypedNode& c : n.children) {
            if (!c.type.has_value() || c.type->is_type_param ||
                !(is_builtin_named(*c.type, "str") || is_builtin_named(*c.type, "int")) || c.type->nullable) {
                e.raise("fstring-field@" + span_text(n));
            }
        }
        return e;
    }

    Effect classify_own(TypedNode& n) {
        Effect e;
        conversions_into(n, e);
        const natpy::ir::TypedAnnotations& a = n.annotations;
        switch (n.kind) {
        case TypedNodeKind::Block:
        case TypedNodeKind::ExprStmt:
        case TypedNodeKind::Return:
        case TypedNodeKind::NamedExpr:
        case TypedNodeKind::SliceExpr:
        case TypedNodeKind::ListExpr:
        case TypedNodeKind::TupleExpr:
            children_into(n, e);
            return e;
        case TypedNodeKind::Pass:
        case TypedNodeKind::Break:
        case TypedNodeKind::Continue:
        case TypedNodeKind::Constant:
            return e;
        case TypedNodeKind::Name:
            if (a.narrowed_from.has_value()) {
                std::string id = n.ast->string_field("id").value_or("");
                if (frame_names_.count(id) == 0 || global_names_.count(id) != 0) {
                    if (!a.narrow_read_clean) e.raise("narrowed-global@" + span_text(n));
                }
            }
            return e;
        case TypedNodeKind::Yield:
            children_into(n, e);
            return e;
        case TypedNodeKind::FunctionDef:
            // Creating a closure evaluates its defaults (the children after the body); the body runs when it is
            // called.
            children_into(n, e, 1);
            return e;
        case TypedNodeKind::Lambda:
            children_into(n, e, 1);
            return e;
        case TypedNodeKind::Assign:
        case TypedNodeKind::AnnAssign: {
            size_t value_index = n.children.size() - 1;
            if (n.kind == TypedNodeKind::AnnAssign && n.ast->child("value") == nullptr) {
                value_index = n.children.size();
            }
            if (value_index < n.children.size()) e.merge(classify(n.children[value_index]));
            for (size_t i = 0; i < std::min(value_index, n.children.size()); ++i) store_into(n.children[i], e);
            return e;
        }
        case TypedNodeKind::AugAssign: {
            e.merge(classify(n.children[1]));
            TypedNode& target = n.children[0];
            if (a.augmented_has_inplace_dunder || a.resolved_dunder.has_value()) {
                callee_into(n, e);
            } else {
                binop_into(op_kind(n.ast), target.type, n.children[1].type,
                           n.ast->child("value"), n, e);
            }
            // The target is read and written back; a property's write runs its setter, though the checker
            // recorded the getter on the target.
            if (target.kind == TypedNodeKind::Subscript || target.kind == TypedNodeKind::Attribute) {
                e.merge(classify(target));
            }
            if (target.kind == TypedNodeKind::Attribute && target.annotations.callee.has_value()) {
                CalleeRef setter = *target.annotations.callee;
                setter.key = setter_key(setter.key);
                callee_ref_into(setter, std::nullopt, target, e);
                return e;
            }
            store_into(target, e);
            return e;
        }
        case TypedNodeKind::If:
        case TypedNodeKind::While:
            if (!truthiness_nothrow(n.children[0].type)) e.raise("truthiness@" + span_text(n));
            children_into(n, e);
            return e;
        case TypedNodeKind::For:
            e.merge(classify(n.children[0]));
            iteration_into(n.children[0], e);
            store_into(n.children[1], e);
            children_into(n, e, 2);
            return e;
        case TypedNodeKind::Assert:
            children_into(n, e);
            if (!is_constant_true(n.ast->child("test"))) e.raise("assert@" + span_text(n));
            return e;
        case TypedNodeKind::Try:
            return classify_try(n);
        case TypedNodeKind::Raise:
            children_into(n, e);
            if (n.children.empty()) {
                e.raise("reraise@" + span_text(n));
            } else {
                e.raise("raise@" + span_text(n));
            }
            return e;
        case TypedNodeKind::Delete:
            for (TypedNode& c : n.children) {
                if (c.kind == TypedNodeKind::Name) continue;
                e.merge(classify(c));
                e.raise("del@" + span_text(c));
            }
            return e;
        case TypedNodeKind::EmitCpp:
        case TypedNodeKind::EmitCppExpr:
            children_into(n, e);
            if (!natpy::frontend::glue_of(n.ast).nothrow) e.raise_glue("emit-cpp@" + span_text(n));
            return e;
        case TypedNodeKind::Attribute:
            children_into(n, e);
            if (a.narrowed_from.has_value() && !a.narrow_read_clean) {
                e.raise("narrowed-attribute@" + span_text(n));
            }
            if (a.field_access || a.bound_method_value || a.static_method_value || a.enum_member_access ||
                a.enum_members_dict_access || a.class_constant_access || a.class_type_alias_access ||
                a.erased_enum_identity_read || a.direct_function_name || a.decorator_metadata_attr ||
                a.exception_args_access) {
                return e;
            }
            if (a.callee.has_value()) {
                callee_into(n, e);
                return e;
            }
            e.raise("attribute@" + span_text(n));
            return e;
        case TypedNodeKind::BinOp:
            children_into(n, e);
            if (a.percent_format) {
                e.raise("percent-format@" + span_text(n));
            } else if (a.resolved_dunder.has_value()) {
                callee_into(n, e);
            } else {
                binop_into(op_kind(n.ast), n.children[0].type, n.children[1].type,
                           n.ast->child("right"), n, e);
            }
            return e;
        case TypedNodeKind::UnaryOp: {
            children_into(n, e);
            std::string op = op_kind(n.ast);
            const std::optional<ResolvedType> t = n.children[0].type;
            if (op == "Not") {
                if (!truthiness_nothrow(t)) e.raise("truthiness@" + span_text(n));
            } else if (a.resolved_dunder.has_value()) {
                callee_into(n, e);
            } else if (!t.has_value() || !(is_py_number(*t) || t->is_native_cpp)) {
                e.raise("unary@" + span_text(n));
            }
            return e;
        }
        case TypedNodeKind::BoolOp:
            children_into(n, e);
            for (const TypedNode& c : n.children) {
                if (!truthiness_nothrow(c.type)) e.raise("truthiness@" + span_text(n));
            }
            return e;
        case TypedNodeKind::IfExp:
            children_into(n, e);
            if (!truthiness_nothrow(n.children[0].type)) e.raise("truthiness@" + span_text(n));
            return e;
        case TypedNodeKind::Compare:
            return classify_compare(n);
        case TypedNodeKind::Call:
            return classify_call(n);
        case TypedNodeKind::Subscript: {
            children_into(n, e);
            const std::optional<ResolvedType> base = n.children[0].type;
            if (a.fixed_tuple_slice.has_value()) return e;
            const AstNode& slice = n.ast->node("slice");
            bool tuple_get = base.has_value() && is_builtin_named(*base, "tuple") && slice.kind() == "Constant";
            if (tuple_get) return e;
            if (slice.kind() == "Slice" && base.has_value() && !base->is_type_param &&
                (is_builtin_named(*base, "list") || is_text(base->id) || is_builtin_named(*base, "tuple") ||
                 is_builtin_named(*base, "_VarTuple"))) {
                const AstNode* step = slice.child("step");
                if (step == nullptr || is_nonzero_literal(step)) return e;
            }
            if (a.resolved_dunder.has_value()) {
                e.raise("subscript-dunder@" + span_text(n));
            } else {
                e.raise("subscript@" + span_text(n));
            }
            return e;
        }
        case TypedNodeKind::SetExpr:
        case TypedNodeKind::DictExpr:
            children_into(n, e);
            if (!n.type.has_value() || n.type->id.args.empty() || !hash_nothrow(n.type->id.args[0])) {
                e.raise("hash@" + span_text(n));
            }
            return e;
        case TypedNodeKind::Unpack:
            children_into(n, e);
            if (n.ast == nullptr) {
                e.raise("unpack@" + span_text(n));
            } else {
                iteration_into(n.children[0], e);
            }
            return e;
        case TypedNodeKind::ListComp:
        case TypedNodeKind::SetComp:
        case TypedNodeKind::DictComp:
            return classify_comprehension(n);
        case TypedNodeKind::JoinedStr:
            return classify_joined_str(n);
        default:
            children_into(n, e);
            e.raise("unclassified@" + span_text(n));
            return e;
        }
    }

    // ---- per-function setup ----

    void collect_frame_names(const TypedNode& n) {
        if (n.kind == TypedNodeKind::FunctionDef || n.kind == TypedNodeKind::Lambda) return;
        auto bind = [&](const TypedNode& t, auto& self) -> void {
            if (t.kind == TypedNodeKind::Name) {
                frame_names_.insert(t.ast->string_field("id").value_or(""));
            } else if (t.kind == TypedNodeKind::TupleExpr || t.kind == TypedNodeKind::ListExpr) {
                for (const TypedNode& c : t.children) self(c, self);
            }
        };
        switch (n.kind) {
        case TypedNodeKind::Assign:
        case TypedNodeKind::AnnAssign:
        case TypedNodeKind::AugAssign: bind(n.children[0], bind); break;
        case TypedNodeKind::For: bind(n.children[1], bind); break;
        case TypedNodeKind::NamedExpr:
            frame_names_.insert(n.ast->node("target").string_field("id").value_or(""));
            break;
        default:
            break;
        }
        for (const TypedNode& c : n.children) collect_frame_names(c);
    }

    Effect defaults_effect(TypedModule& typed, const ResolvedFunction& rf) {
        Effect e;
        for (const natpy::sema::ResolvedParam& p : rf.params) {
            if (!p.has_default) continue;
            e.merge(default_expr_effect(typed, p.default_expr));
        }
        return e;
    }

    Effect default_expr_effect(TypedModule& typed, const AstNode* expr) {
        // The checker typed every default but a literal (TypedModule::default_values).
        if (expr == nullptr || expr->kind() == "Constant") return {};
        const auto found = typed.default_values.find(expr);
        if (found != typed.default_values.end()) return classify(found->second.value);
        Effect e;
        e.raise("default@" + std::to_string(expr->span().line.value_or(0)));
        return e;
    }

    // Every binding of a name in a function's own scope, from the source. A name declared global counts twice, which
    // disqualifies it.
    static void count_bindings(const AstNode& n, std::map<std::string, int>& counts) {
        natpy::frontend::visit_name_bindings(n, /*nested=*/false, [&](NameBinding kind, const std::string& name) {
            counts[name] += kind == NameBinding::Global ? 2 : 1;
        });
    }

    // The function's undecorated nested defs and name-bound lambdas, from the typed tree (nested bodies
    // excluded).
    // The function's `name = value` statements (nested bodies excluded), for iter_locals_.
    static void collect_simple_assigns(const TypedNode& n, std::map<std::string, const TypedNode*>& values) {
        if (n.kind == TypedNodeKind::FunctionDef || n.kind == TypedNodeKind::Lambda) return;
        if ((n.kind == TypedNodeKind::Assign || n.kind == TypedNodeKind::AnnAssign) && n.children.size() == 2 &&
            n.children[0].kind == TypedNodeKind::Name) {
            values[n.children[0].ast->string_field("id").value_or("")] = &n.children[1];
        }
        for (const TypedNode& c : n.children) collect_simple_assigns(c, values);
    }

    static void collect_closure_bodies(TypedNode& n, std::map<std::string, TypedNode*>& bodies) {
        if (n.kind == TypedNodeKind::FunctionDef) {
            bodies[n.ast->string_field("name").value_or("")] = &n.children[0];
            return;
        }
        if (n.kind == TypedNodeKind::Lambda) return;
        if ((n.kind == TypedNodeKind::Assign || n.kind == TypedNodeKind::AnnAssign) && n.children.size() == 2 &&
            n.children[0].kind == TypedNodeKind::Name && n.children[1].kind == TypedNodeKind::Lambda &&
            n.children[1].annotations.lambda_init_captures.empty()) {
            bodies[n.children[0].ast->string_field("id").value_or("")] = &n.children[1].children[0];
        }
        for (TypedNode& c : n.children) collect_closure_bodies(c, bodies);
    }

    // A nested def or lambda that is the only binding of its name in the function's scope (parameters
    // included) is called exactly; its body becomes a fact of its own. Returns the bodies to classify.
    std::vector<std::pair<std::string, TypedNode*>> discover_closures(const std::string& key, TypedNode& body,
                                                                      const ResolvedFunction& rf,
                                                                      const std::string& receiver) {
        std::map<std::string, int> counts;
        for (const natpy::sema::ResolvedParam& p : rf.params) ++counts[p.name];
        if (!receiver.empty()) ++counts[receiver];
        for (const TypedNode& stmt : body.children) {
            count_bindings(*stmt.ast, counts);
        }
        std::map<std::string, TypedNode*> bodies;
        collect_closure_bodies(body, bodies);
        closures_.clear();
        iter_locals_.clear();
        std::map<std::string, const TypedNode*> assigned;
        collect_simple_assigns(body, assigned);
        for (const auto& [name, value] : assigned) {
            if (counts[name] == 1) {
                iter_locals_[name] = value;
            }
        }
        std::vector<std::pair<std::string, TypedNode*>> out;
        for (auto& [name, node] : bodies) {
            if (counts[name] != 1) continue;
            std::string closure_key = key + kLocals + name;
            closures_[name] = closure_key;
            out.emplace_back(closure_key, node);
        }
        return out;
    }

    // ---- the module ----

    bool analyze_module(TypedModule& typed, diagnostics::DiagnosticSink& diagnostics) {
        module_ = typed.dotted_name;
        facts_.clear();
        stamps_.clear();
        ResolvedInterface& iface = interfaces_.at(module_);

        // Function bodies.
        for (auto& [qname, body] : typed.functions) {
            drop_unreachable(body.body);
            std::string key = module_ + "::" + qname;
            ResolvedFunction* rf = &function_of(interfaces_, key);
            frame_names_.clear();
            for (const natpy::sema::ResolvedParam& p : rf->params) frame_names_.insert(p.name);
            if (!body.receiver_name.empty()) frame_names_.insert(body.receiver_name);
            collect_frame_names(body.body);
            global_names_ = body.global_names;

            std::vector<std::pair<std::string, TypedNode*>> closure_bodies =
                discover_closures(key, body.body, *rf, body.receiver_name);
            Fact body_fact;
            body_fact.local = classify(body.body);
            // A closure's own body has its own scope: a name it calls may be its parameter or local.
            closures_.clear();
            iter_locals_.clear();
            for (auto& [closure_key, closure_body] : closure_bodies) {
                Fact closure_fact;
                closure_fact.local = classify(*closure_body);
                facts_[{DepKind::Body, closure_key}] = closure_fact;
            }
            closures_.clear();
            iter_locals_.clear();
            if (stub_body_raises(*rf, body.body)) {
                body_fact.local.raise("stub-body@" + span_text(body.body));
            }
            Fact defaults_fact;
            defaults_fact.local = defaults_effect(typed, *rf);
            bool prologue_defaults = false;
            for (const natpy::sema::ResolvedParam& p : rf->params) {
                prologue_defaults = prologue_defaults || (p.has_default && (p.should_hoist_default ||
                                                                            p.kind == natpy::frontend::ParamKind::KeywordOnly));
            }
            if (rf->is_generator) {
                Fact gen = body_fact;
                if (prologue_defaults) gen.local.deps.insert({DepKind::Defaults, key});
                facts_[{DepKind::Gen, key}] = gen;
                body_fact = Fact{};  // creating a generator runs nothing
            } else if (prologue_defaults) {
                body_fact.local.deps.insert({DepKind::Defaults, key});
            }
            if (rf->is_lru_cached || rf->is_abstract) {
                body_fact.pinned = true;
                body_fact.value = false;
                // The cache wrapper or the missing body, not something an explicit @__noexcept__ body evaluates.
                body_fact.local.raise_glue(rf->is_lru_cached ? "lru-cache" : "abstract");
            }
            if (rf->noexcept_spec == NoexceptSpec::On) {
                body_fact.pinned = true;
                body_fact.value = true;
                if (rf->is_generator) {
                    facts_[{DepKind::Gen, key}].pinned = true;
                    facts_[{DepKind::Gen, key}].value = true;
                }
            }
            facts_[{DepKind::Body, key}] = body_fact;
            facts_[{DepKind::Defaults, key}] = defaults_fact;
        }
        // Dataclass field defaults.
        for (auto& [cname, ci] : iface.classes) {
            Fact f;
            for (const natpy::sema::ResolvedField& field : ci.fields) {
                if (!field.has_default && !field.has_default_factory) continue;
                f.local.merge(default_expr_effect(typed, field.default_expr));
                if (field.has_default_factory) f.local.raise("default-factory");
            }
            for (const natpy::sema::ResolvedBase& b : ci.bases) {
                if (const ClassInterface* bci = find_class(b.id); bci != nullptr && bci->dataclass.present) {
                    f.local.deps.insert({DepKind::Fields, b.id.module + "::" + b.id.name});
                }
            }
            natpy::sema::TypeId owner;
            if (ci.dataclass.present && natpy::sema::dataclass_post_init(ci, [&](const natpy::sema::TypeId& id) { return find_class(id); }, &owner) != nullptr) {
                f.local.deps.insert({DepKind::Body, owner.module + "::" + owner.name + ".__post_init__"});
            }
            facts_[{DepKind::Fields, module_ + "::" + cname}] = f;
        }

        // Greatest fixpoint.
        for (auto& [dep, fact] : facts_) {
            if (!fact.pinned) fact.value = true;
        }
        bool changed = true;
        while (changed) {
            changed = false;
            for (auto& [dep, fact] : facts_) {
                if (fact.pinned || !fact.value) continue;
                bool ok = !fact.local.local_throw();
                for (const Dep& d : fact.local.deps) {
                    if (!ok) break;
                    ok = holds(d);
                }
                if (!ok) {
                    fact.value = false;
                    changed = true;
                }
            }
        }

        bool verified = verify_explicit(typed, diagnostics);
        verified = verify_nothrow_glue(typed.top_level, diagnostics) && verified;
        for (const auto& [qname, body] : typed.functions) verified = verify_nothrow_glue(body.body, diagnostics) && verified;

        // Write back.
        for (auto& [dep, fact] : facts_) {
            if (dep.kind == DepKind::Fields) {
                iface.classes.at(dep.key.substr(dep.key.find("::") + 2)).field_defaults_nothrow = fact.value;
                continue;
            }
            if (dep.key.find(kLocals) != std::string::npos) continue;  // a closure's: this module's own fact
            ResolvedFunction& rf = function_of(interfaces_, dep.key);
            if (dep.kind == DepKind::Body) rf.nothrow = fact.value;
            if (dep.kind == DepKind::Defaults) rf.defaults_nothrow = fact.value;
            if (dep.kind == DepKind::Gen) rf.gen_body_nothrow = fact.value;
        }
        // A generator's creating call runs nothing of its body.
        for (auto& [qname, body] : typed.functions) {
            (void)body;
            ResolvedFunction& rf = function_of(interfaces_, module_ + "::" + qname);
            if (rf.is_generator) rf.nothrow = !rf.is_abstract;
        }

        // For S5.5's exception edges; without inference S5.5 keeps its own coarse rule.
        if (!config_.noexcept_inference) stamps_.clear();
        for (auto& [node, effect] : stamps_) {
            bool may_throw = effect.local_throw();
            for (const Dep& d : effect.deps) may_throw = may_throw || !holds(d);
            node->annotations.may_throw = may_throw;
        }
        stamps_.clear();

        bool ok = decide_emission(typed, iface, diagnostics) && verified;
        if (std::getenv("NATPY_DUMP_NOEXCEPT") != nullptr) dump(typed);
        return ok;
    }

    bool holds(const Dep& d) {
        auto it = facts_.find(d);
        if (it != facts_.end()) return it->second.value;
        if (d.kind == DepKind::Fields) {
            const ClassInterface* ci = class_of(interfaces_, d.key);
            return ci != nullptr && ci->field_defaults_nothrow;
        }
        ClassInterface* owner = nullptr;
        const ResolvedFunction* rf = find_function(interfaces_, d.key, &owner);
        if (rf == nullptr) return false;
        if (d.kind == DepKind::Slot) return slot_noexcept(d.key, *rf, owner);
        if (d.kind == DepKind::Gen) return rf->gen_body_nothrow;
        return d.kind == DepKind::Body ? rf->nothrow : rf->defaults_nothrow;
    }

    // Whether the vtable slot `rf` (declared on `owner`) occupies is `noexcept`: explicit, or a getter whose
    // root is (noexcept-inference.md §4).
    bool slot_noexcept(const std::string& key, const ResolvedFunction& rf, const ClassInterface* owner) {
        if (rf.noexcept_spec == NoexceptSpec::On) return true;
        if (owner == nullptr) return false;
        if (!is_getter(rf) &&
            natpy::sema::is_noexcept_slot(*owner, rf, [&](const TypeId& id) { return find_class(id); })) {
            return true;
        }
        if (rf.noexcept_spec == NoexceptSpec::Off || !is_getter(rf)) return false;
        std::set<std::string> roots = root_getter_keys(*owner, rf.name);
        if (roots.count(key) != 0 && roots.size() == 1) return getter_root_noexcept(key, rf);
        return any_root_noexcept(*owner, rf.name);
    }

    static bool is_getter(const ResolvedFunction& rf) { return rf.name.rfind("__natpy_get_", 0) == 0; }

    // A method, setter or deleter as the source names it.
    static std::string member_kind(const ResolvedFunction& rf) {
        if (rf.name.rfind("__natpy_set_", 0) == 0) return "setter";
        if (rf.name.rfind("__natpy_del_", 0) == 0) return "deleter";
        return "method";
    }
    static std::string member_display(const ResolvedFunction& rf) {
        std::string kind = member_kind(rf);
        return kind + " '" + (kind == "method" ? rf.name : rf.name.substr(std::string("__natpy_set_").size())) + "'";
    }

    bool getter_root_noexcept(const std::string& key, const ResolvedFunction& rf) {
        if (rf.noexcept_spec == NoexceptSpec::On) return true;
        if (rf.noexcept_spec == NoexceptSpec::Off || rf.is_abstract) return false;
        return holds({DepKind::Body, key});
    }

    // The keys of the getter named `name` on the base-most class declaring it along each of `ci`'s base paths
    // (`ci` itself when no base declares it); empty when nothing declares it.
    std::set<std::string> root_getter_keys(const ClassInterface& ci, const std::string& name) const {
        std::set<const ClassInterface*> seen;
        std::function<std::set<std::string>(const ClassInterface&)> walk = [&](const ClassInterface& c) {
            std::set<std::string> roots;
            if (!seen.insert(&c).second) return roots;
            for (const natpy::sema::ResolvedBase& b : c.bases) {
                if (const ClassInterface* bci = find_class(b.id)) {
                    std::set<std::string> base_roots = walk(*bci);
                    roots.insert(base_roots.begin(), base_roots.end());
                }
            }
            if (roots.empty()) {
                for (const ResolvedFunction& m : c.methods) {
                    if (m.name == name) roots.insert(c.id.module + "::" + c.name + "." + name);
                }
            }
            return roots;
        };
        return walk(ci);
    }

    // Whether any root of the getter slot `name` that `ci` declares or overrides is noexcept.
    bool any_root_noexcept(const ClassInterface& ci, const std::string& name) {
        for (const std::string& root : root_getter_keys(ci, name)) {
            if (getter_root_noexcept(root, function_of(interfaces_, root))) return true;
        }
        return false;
    }

    // ---- emission decisions and the getter contract ----

    bool decide_emission(TypedModule& typed, ResolvedInterface& iface, diagnostics::DiagnosticSink& diagnostics) {
        bool ok = true;
        auto eligible = [&](const ResolvedFunction& rf, const ClassInterface* ci) {
            if (!rf.nothrow || rf.noexcept_spec != NoexceptSpec::Default) {
                return false;
            }
            return ci == nullptr || !natpy::sema::method_is_overridable(*ci, rf);
        };
        for (auto& [qname, body] : typed.functions) {
            (void)body;
            std::string key = module_ + "::" + qname;
            ClassInterface* owner = nullptr;
            ResolvedFunction* rf = &function_of(interfaces_, key, &owner);
            bool inferred = config_.noexcept_inference && eligible(*rf, owner);
            if (owner != nullptr && is_getter(*rf)) {
                std::string own_key = owner->id.module + "::" + owner->name + "." + rf->name;
                std::set<std::string> roots = root_getter_keys(*owner, rf->name);
                const bool is_root = roots.count(own_key) != 0;  // no base declares it
                if (is_root) {
                    inferred = inferred || (rf->noexcept_spec == NoexceptSpec::Default && !rf->is_abstract && rf->nothrow);
                } else if (any_root_noexcept(*owner, rf->name)) {
                    std::string prop = rf->name.substr(std::string("__natpy_get_").size());
                    if (rf->noexcept_spec == NoexceptSpec::Off) {
                        diagnostics.emplace_back(diagnostics::Severity::Error, diagnostics::Stage::Check,
                                                 "getter '" + prop + "' of class '" + owner->name +
                                                     "' cannot be @__noexcept__(False): it overrides a noexcept "
                                                     "getter (mark the base getter @__noexcept__(False) instead)",
                                                 rf->span);
                        ok = false;
                    } else if (rf->noexcept_spec == NoexceptSpec::Default) {
                        if (!rf->nothrow) {
                            diagnostics.emplace_back(
                                diagnostics::Severity::Error, diagnostics::Stage::Check,
                                "getter '" + prop + "' of class '" + owner->name +
                                    "' may raise, but it overrides a noexcept getter (getters are noexcept by "
                                    "default; mark the base getter @__noexcept__(False) to allow raising "
                                    "overrides)" + reason_suffix(key),
                                rf->span);
                            ok = false;
                        }
                        inferred = true;
                    }
                }
            }
            if (owner != nullptr && !is_getter(*rf) && rf->noexcept_spec == NoexceptSpec::Default && !rf->is_abstract &&
                !owner->is_value_type && !rf->is_static && !rf->is_classmethod && rf->type_params.empty() &&
                rf->name != "__init__") {
                // An override of a `noexcept` slot must be `noexcept` (C++ [except.spec]): proven, or rejected.
                std::set<std::string> owners = natpy::sema::noexcept_slot_owners(
                    *owner, rf->name, rf->params.size(), [&](const TypeId& id) { return find_class(id); });
                if (!owners.empty()) {
                    if (!rf->nothrow) {
                        diagnostics.emplace_back(
                            diagnostics::Severity::Error, diagnostics::Stage::Check,
                            member_display(*rf) + " of class '" + owner->name + "' may raise" + reason_suffix(key) +
                                ", but it overrides a noexcept " + member_kind(*rf) + " of base class " +
                                natpy::sema::quoted_class_list(owners) + "; keep the raise from escaping",
                            rf->span);
                        ok = false;
                    }
                    inferred = true;
                }
            }
            rf->noexcept_inferred = inferred;
        }
        (void)iface;
        return ok;
    }

    // An explicit `@__noexcept__` is trusted only for its `__emit_cpp__` glue: anything else its body (or a
    // generator's body) evaluates must be provably nothrow, since C++ would `std::terminate` on it.
    bool verify_explicit(TypedModule& typed, diagnostics::DiagnosticSink& diagnostics) {
        bool ok = true;
        for (auto& [qname, body] : typed.functions) {
            std::string key = module_ + "::" + qname;
            const ResolvedFunction* rf = &function_of(interfaces_, key);
            if (rf->noexcept_spec != NoexceptSpec::On || rf->is_abstract) continue;
            for (DepKind kind : {DepKind::Body, DepKind::Gen}) {
                auto it = facts_.find({kind, key});
                if (it == facts_.end()) continue;
                const Effect& local = it->second.local;
                std::string why = local.checked_reason;
                for (const Dep& d : local.deps) {
                    if (!why.empty()) break;
                    if (!holds(d)) why = "calls " + d.key.substr(d.key.find("::") + 2) + ", which may raise";
                }
                if (why.empty()) {
                    if (std::optional<std::string> glue = glue_violation(body.body)) {
                        why = "its __emit_cpp__ glue calls `" + *glue + "`";
                    }
                }
                if (why.empty()) continue;
                diagnostics.emplace_back(diagnostics::Severity::Error, diagnostics::Stage::Check,
                                         "'" + qname + "' is declared @__noexcept__ but may raise (" +
                                             describe_reason(why) + "); remove @__noexcept__ or keep the raise "
                                             "from escaping",
                                         rf->span);
                ok = false;
                break;
            }
        }
        return ok;
    }

    // Glue declared `nothrow=True` (cpp-glue.md) whose text visibly throws.
    static bool verify_nothrow_glue(const TypedNode& n, diagnostics::DiagnosticSink& diagnostics) {
        bool ok = true;
        if (n.kind == TypedNodeKind::EmitCpp || n.kind == TypedNodeKind::EmitCppExpr) {
            const natpy::frontend::GlueCall glue = natpy::frontend::glue_of(n.ast);
            if (glue.nothrow) {
                if (std::optional<std::string> what = natpy::codegen::noexcept_glue_violation(glue.text)) {
                    diagnostics.emplace_back(diagnostics::Severity::Error, diagnostics::Stage::Check,
                                             "this __emit_cpp__() is declared nothrow=True but calls `" + *what +
                                                 "`, which may raise",
                                             n.span);
                    ok = false;
                }
            }
        }
        for (const TypedNode& c : n.children) ok = verify_nothrow_glue(c, diagnostics) && ok;
        return ok;
    }

    // The first throwing construct in any `__emit_cpp__` text under `n` (noexcept_check.h).
    static std::optional<std::string> glue_violation(const TypedNode& n) {
        if (n.kind == TypedNodeKind::EmitCpp || n.kind == TypedNodeKind::EmitCppExpr) {
            if (std::optional<std::string> v = natpy::codegen::noexcept_glue_violation(natpy::frontend::glue_of(n.ast).text)) {
                return v;
            }
        }
        for (const TypedNode& c : n.children) {
            if (std::optional<std::string> v = glue_violation(c)) return v;
        }
        return std::nullopt;
    }

    // A classifier reason (`kind@line:col`) in words for a diagnostic.
    static std::string describe_reason(const std::string& reason) {
        std::string::size_type at = reason.rfind('@');
        if (at == std::string::npos) return reason;
        return reason.substr(0, at) + " at line " + reason.substr(at + 1, reason.find(':', at) - at - 1);
    }

    // Why `key`'s body may raise, in words: its first own source, else the first dependency that fails.
    std::string reason_suffix(const std::string& key) {
        const Effect& local = facts_.at({DepKind::Body, key}).local;
        if (!local.reason.empty()) return " (" + describe_reason(local.reason) + ")";
        for (const Dep& d : local.deps) {
            if (!holds(d)) return " (calls " + d.key.substr(d.key.find("::") + 2) + ", which may raise)";
        }
        return "";
    }

    void dump(TypedModule& typed) {
        for (auto& [qname, body] : typed.functions) {
            (void)body;
            std::string key = module_ + "::" + qname;
            const ResolvedFunction* rf = &function_of(interfaces_, key);
            const Fact& f = facts_[{DepKind::Body, key}];
            std::string reason = f.local.reason;
            if (reason.empty() && !f.value) {
                for (const Dep& d : f.local.deps) {
                    if (!holds(d)) {
                        reason = "dep:" + d.key;
                        break;
                    }
                }
            }
            std::cerr << "noexcept: " << key << " nothrow=" << rf->nothrow << " emitted=" << emits_noexcept(*rf)
                      << " reason=" << reason << "\n";
        }
    }
};

}  // namespace

bool run_noexcept_inference(std::map<std::string, ir::TypedModule>& typed_modules,
                            std::map<std::string, sema::ResolvedInterface>& interfaces,
                            const std::vector<std::vector<std::string>>& waves, const cli::Config& config,
                            diagnostics::DiagnosticSink& diagnostics) {
    Analyzer analyzer(interfaces, config);
    return analyzer.run(typed_modules, waves, diagnostics);
}

}  // namespace natpy::analysis
