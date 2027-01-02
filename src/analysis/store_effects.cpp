#include "store_effects.h"

#include <algorithm>
#include <cstdlib>
#include <functional>
#include <initializer_list>
#include <iostream>
#include <iterator>
#include <optional>
#include <set>
#include <sstream>
#include <utility>
#include <vector>

#include "../cli/config.h"
#include "../frontend/glue_call.h"
#include "interface_lookup.h"
#include "pattern_locals.h"

namespace natpy::analysis {
namespace {

using natpy::frontend::AstNode;
using natpy::frontend::NameBinding;
using natpy::ir::CalleeRef;
using natpy::ir::TypedFunctionBody;
using natpy::ir::TypedModule;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;
using natpy::sema::ClassInterface;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedType;
using natpy::sema::StoreSummary;
using natpy::sema::TypeCategory;
using natpy::sema::TypeId;

// How a callee's own stores reach the caller (store-effects.md §2).
enum class Mode {
    Full,  // an ordinary call: the callee's stores through its receiver land on some object the caller can reach
    Self,  // a call on the caller's own receiver (`self.m()`, `super().m()`): receiver stores stay receiver stores
    Ctor,  // a constructor: stores through the receiver initialize the fresh object, which nothing else holds yet
};

struct Dep {
    std::string key;
    Mode mode;
    bool operator<(const Dep& o) const { return key != o.key ? key < o.key : mode < o.mode; }
};

// What evaluating a subtree may store, with the calls whose summaries are not known yet.
struct Eff {
    bool top = false;
    bool type_callbacks = false;
    bool receiver_callbacks = false;
    bool synchronizes = false;
    std::set<std::string> fields;
    std::set<std::string> self_fields;
    std::set<std::string> globals;
    std::set<Dep> deps;
    std::string why;  // the first source of `top`, for NATPY_DUMP_STORE_EFFECTS

    void mark_top(const std::string& where) {
        if (!top) why = where;
        top = true;
    }
    void merge(const Eff& o) {
        if (!top && o.top) why = o.why;
        top |= o.top;
        type_callbacks |= o.type_callbacks;
        receiver_callbacks |= o.receiver_callbacks;
        synchronizes |= o.synchronizes;
        fields.insert(o.fields.begin(), o.fields.end());
        self_fields.insert(o.self_fields.begin(), o.self_fields.end());
        globals.insert(o.globals.begin(), o.globals.end());
        deps.insert(o.deps.begin(), o.deps.end());
    }
    // Adds a callee summary as seen through `mode`.
    void apply(const StoreSummary& s, Mode mode) {
        top |= s.top;
        synchronizes |= s.synchronizes;
        fields.insert(s.fields.begin(), s.fields.end());
        globals.insert(s.globals.begin(), s.globals.end());
        if (mode == Mode::Full) fields.insert(s.self_fields.begin(), s.self_fields.end());
        if (mode == Mode::Self) self_fields.insert(s.self_fields.begin(), s.self_fields.end());
    }
};

StoreSummary to_summary(const Eff& e) {
    StoreSummary s;
    s.top = e.top;
    s.type_callbacks = e.type_callbacks;
    s.receiver_callbacks = e.receiver_callbacks;
    s.synchronizes = e.synchronizes;
    if (s.top) return s;  // the names add nothing to "may store anything"
    s.fields.assign(e.fields.begin(), e.fields.end());
    s.self_fields.assign(e.self_fields.begin(), e.self_fields.end());
    s.globals.assign(e.globals.begin(), e.globals.end());
    return s;
}

// Types whose values run no user code when compared, hashed, printed or released.
bool is_inert_builtin(const TypeId& id) {
    if (!(id.module == "builtins" || id.module.empty())) return false;
    for (const char* n : {"int", "float", "bool", "str", "bytes", "bytearray", "complex", "None", "NoneType",
                          "_NoneType", "range", "slice", "type"}) {
        if (id.name == n) return true;
    }
    return false;
}

// The stdlib modules whose glue takes no lock a program can see; any other's may.
bool orders_no_thread(const std::string& module) {
    static const std::set<std::string> kModules = {
        "abc",      "array",     "base64",    "binascii", "builtins", "collections", "collections.abc", "copy",
        "csv",      "dataclasses", "datetime", "enum",    "functools", "html",       "itertools",       "json",
        "math",     "random",    "re",        "statistics", "string", "struct",      "time",            "types",
        "typing",   "typing_extensions", "uuid"};
    return kModules.count(module) != 0;
}

// `c = a.b.f` that S5.5 found to be only dereferenced (TypedAnnotations::field_cursor): its `targets`, the binding and
// any `c = c.next` after it, borrow the object when `effect`, what the statements up to its last use run, leaves the
// chain's fields as they are.
struct FieldCursor {
    std::vector<TypedNode*> targets;
    std::set<std::string> chain;
    Eff effect;
};

// A pending pin decision: `node` is held while `effect` is evaluated (store-effects.md §3).
struct PinCandidate {
    TypedNode* node;
    bool loan = false;            // `node` reads a `T | None` field proved non-null: an owning copy unless nothing may store it
    bool callee = false;          // `node` is a call of a Callable held in the field / variable (pin_callee)
    std::set<std::string> chain;  // the field names the held value was read through
    std::string global;           // the module variable at the root of the chain, if any
    Eff effect;
};

class Analyzer {
public:
    Analyzer(Interfaces& interfaces, const cli::Config& config) : interfaces_(interfaces), config_(config) {}

    void run(std::map<std::string, TypedModule>& typed_modules, const std::vector<std::vector<std::string>>& waves) {
        for (const auto& wave : waves) {
            for (const std::string& m : wave) {
                if (const auto typed = typed_modules.find(m); typed != typed_modules.end())
                    analyze_module(typed->second);
            }
        }
    }

private:
    Interfaces& interfaces_;
    const cli::Config& config_;

    std::string module_;
    // The stdlib's own glue is trusted to store only its own class's fields and to run user code only through the
    // types it is instantiated with; any other `__emit_cpp__` may do anything (store-effects.md §4).
    bool trusted_glue_ = false;
    // The function being walked.
    std::string receiver_;
    const ClassInterface* owner_ = nullptr;  // its class
    bool generic_context_ = false;
    std::set<std::string> frame_names_;
    std::set<std::string> global_names_;
    std::map<std::string, TypedNode*> closures_;  // local closures called by name -> their `def` or lambda
    std::vector<PinCandidate> pins_;
    std::vector<FieldCursor> cursors_;
    // This module's facts while the fixpoint runs: key -> (local effect, current summary).
    struct Fact {
        Eff local;
        StoreSummary value;
    };
    std::map<std::string, Fact> facts_;

    // ---- interface lookups ----

    const ClassInterface* find_class(const TypeId& id) const { return analysis::find_class(interfaces_, id); }
    // Nothing derives from `ci`: an object of it runs its own methods (a final interface has no objects).
    static bool is_sealed(const ClassInterface& ci) { return ci.is_final || ci.is_value_type; }

    // The current summary of `key`: this module's fixpoint value, or the interface's.
    StoreSummary summary_of(const std::string& key) {
        auto it = facts_.find(key);
        if (it != facts_.end()) return it->second.value;
        return function_of(interfaces_, key).store_effects;
    }

    // ---- what releasing / calling back into a value may store ----

    // A value of type `id` may run user code when it is released (Release), when the runtime compares, hashes,
    // formats, iterates or measures it (Dunders, which includes its release), or when a method reached through a
    // base class's `self` calls any of its methods (Methods): adds what that code may store to `e`. A class that may be subclassed runs code no module here can see (an override, a subclass's
    // `__del__`), so it is `top`; so are `object`, `Callable` (a closure releases what it captured) and every type
    // with hand-written C++ outside the stdlib.
    enum class Reach { Release, Dunders, Methods };
    void type_effect(const TypeId& id, Reach reach, Eff& e, std::set<std::string>& seen) {
        if (e.top) return;
        if (id.is_type_param) {
            if (generic_context_) {
                e.type_callbacks = true;
            } else {
                e.mark_top("L250");
            }
            return;
        }
        if (is_inert_builtin(id)) return;
        const Reach held = reach == Reach::Methods ? Reach::Dunders : reach;  // what it holds is at most compared
        // A native C++ type (`cython.*`): a scalar, a pointer, or a libcpp container of its arguments.
        if (id.module.rfind("cython", 0) == 0) {
            for (const TypeId& a : id.args) type_effect(a, held, e, seen);
            return;
        }
        if (is_builtin_container(id)) {
            for (const TypeId& a : id.args) type_effect(a, held, e, seen);
            return;
        }
        if (id.name == "Callable" || is_builtin_named(id, "object")) {
            return e.mark_top("type " + id.name);
        }
        const ClassInterface* ci = find_class(id);
        if (ci == nullptr) {
            return e.mark_top("unknown type " + id.module + "::" + id.name);
        }
        if (ci->enum_kind != natpy::sema::EnumKind::None) return;
        std::string key = ci->id.module + "::" + ci->name + "#" + std::to_string(static_cast<int>(reach));
        for (const TypeId& a : id.args) key += "," + natpy::sema::canonical_type_id(a);
        if (!seen.insert(key).second) return;
        if (!is_sealed(*ci)) {
            return e.mark_top("open class " + ci->id.module + "::" + ci->name);
        }
        const auto chain = class_chain(interfaces_, *ci);
        if (!chain.has_value()) return e.mark_top("a base of " + ci->id.module + "::" + ci->name);
        for (const ClassInterface* c : *chain) {
            if (!c->trusted_glue && !inert_class_glue(*c)) {
                e.mark_top("L284");  // a hand-written C++ destructor or storage
                return;
            }
            for (const ResolvedFunction& m : c->methods) {
                // Its release runs `__del__`; the runtime's comparisons, hashing, formatting and iteration run its
                // dunders; a base-class method reached through `self` may call any of its methods.
                bool runs = m.name == "__del__";
                const bool dunder = m.name.size() > 4 && m.name.rfind("__", 0) == 0 &&
                                    m.name.compare(m.name.size() - 2, 2, "__") == 0;
                const bool ctor = m.name == "__init__" || m.name == "__post_init__";
                if (!runs && !ctor && !m.is_static && !m.is_classmethod) {
                    runs = (reach == Reach::Dunders && dunder) || reach == Reach::Methods;
                }
                if (!runs) continue;
                std::string mkey = c->id.module + "::" + c->name + "." + m.name;
                if (m.overloads.empty()) {
                    e.deps.insert({mkey, Mode::Full});
                } else {
                    for (size_t i = 0; i < m.overloads.size(); ++i) {
                        e.deps.insert({mkey + "#" + std::to_string(i), Mode::Full});
                    }
                }
            }
            // Releasing the object releases its fields; a synthesized dataclass dunder reads them too.
            for (const natpy::sema::ResolvedField& f : c->fields) {
                type_effect(f.type.id, held, e, seen);
            }
        }
        // A generic class's storage holds its type arguments.
        for (const TypeId& a : id.args) type_effect(a, held, e, seen);
    }
    // A class's own `__emit_cpp__` block releases nothing a NatPy program can observe only when every declaration in
    // it is a data member of a native scalar or a raw pointer (`MIX_Mixer* _mixer = nullptr;`), between access
    // specifiers: a raw pointer owns nothing, a scalar holds no handle. Anything else -- a container or template
    // (`std::vector<Box>` may hold a value type with a handle inside), an alias, a method body, a destructor -- may
    // release anything. A whitelist, not a blacklist of names: a member can hold a reference under any spelling.
    static bool inert_class_glue(const ClassInterface& c) {
        static const std::set<std::string> specifiers = {
            "static",       "const",         "constexpr",    "mutable",       "volatile",      "inline",
            "bool",         "char",          "short",        "int",           "long",          "unsigned",
            "signed",       "float",         "double",       "size_t",        "ptrdiff_t",     "int8_t",
            "int16_t",      "int32_t",       "int64_t",      "uint8_t",       "uint16_t",      "uint32_t",
            "uint64_t",     "intptr_t",      "uintptr_t",    "std::size_t",   "std::int64_t",  "std::uint64_t",
            "std::int32_t", "std::uint32_t", "std::uint8_t", "std::intptr_t", "std::uintptr_t"};
        for (std::string text : c.emit_cpp) {
            for (const std::string access : {"public:", "private:", "protected:"}) {
                for (size_t at = text.find(access); at != std::string::npos; at = text.find(access)) {
                    text.replace(at, access.size(), ";");
                }
            }
            std::istringstream declarations(text);
            for (std::string declaration; std::getline(declarations, declaration, ';');) {
                if (declaration.find_first_of("(){}<>[]~#&,\"'") != std::string::npos) return false;
                declaration.erase(std::min(declaration.find('='), declaration.size()));
                if (declaration.find('/') != std::string::npos) return false;  // a comment may hold a '*'
                if (declaration.find('*') != std::string::npos) continue;  // a raw pointer of any pointee owns nothing
                std::istringstream stream(declaration);
                std::vector<std::string> words{std::istream_iterator<std::string>(stream), {}};
                if (words.empty()) continue;
                words.pop_back();  // the member's name
                if (words.empty()) return false;
                for (const std::string& word : words) {
                    if (specifiers.count(word) == 0) return false;
                }
            }
        }
        return true;
    }
    void release_of(const std::optional<ResolvedType>& t, Eff& e) {
        if (!t.has_value() || t->is_native_cpp) return;
        if (t->is_generator) {
            e.mark_top("L319");  // a suspended generator's frame holds anything
            return;
        }
        std::set<std::string> seen;
        type_effect(t->id, Reach::Release, e, seen);
    }
    // callbacks_of for the value `n`: the method's own receiver is whatever class the call site binds, which the
    // caller resolves (receiver_callbacks), so a stdlib base's `key in self` is not a virtual dead end.
    void callbacks_of_node(const TypedNode& n, Eff& e) {
        if (open_self(n)) {
            e.receiver_callbacks = true;
            return;
        }
        callbacks_of(n.type, e);
    }
    // Any method of the value `n` (a callee that reaches its receiver's own methods virtually).
    void methods_of_node(const TypedNode& n, Eff& e) {
        if (open_self(n) || is_super_call(n)) {
            e.receiver_callbacks = true;
            return;
        }
        if (!n.type.has_value()) return callbacks_of(n.type, e);
        std::set<std::string> seen;
        type_effect(n.type->id, Reach::Methods, e, seen);
    }
    void type_args_callbacks(const std::optional<ResolvedType>& t, Eff& e) {
        if (!t.has_value() || t->is_native_cpp) return;
        if (t->is_type_param || t->is_generator || is_builtin_container(t->id)) {
            callbacks_of(t, e);
            return;
        }
        // A class that may be subclassed may have its glue's own dunders overridden.
        const ClassInterface* ci = find_class(t->id);
        if (ci == nullptr || !is_sealed(*ci)) {
            callbacks_of(t, e);
            return;
        }
        for (const TypeId& a : t->id.args) {
            std::set<std::string> seen;
            type_effect(a, Reach::Dunders, e, seen);
        }
    }
    void callbacks_of(const std::optional<ResolvedType>& t, Eff& e) {
        if (!t.has_value()) {
            e.mark_top("L353");
            return;
        }
        if (t->is_native_cpp) return;
        if (t->is_generator) {
            e.mark_top("L358");
            return;
        }
        std::set<std::string> seen;
        type_effect(t->id, Reach::Dunders, e, seen);
    }

    // ---- classification ----

    static std::string name_of(const TypedNode& n) {
        return n.ast->string_field("id").value_or("");
    }
    static std::string ctx_of(const TypedNode& n) {
        const AstNode& ctx = n.ast->node("ctx");
        return ctx.kind();
    }
    static std::string func_name(const TypedNode& call) {
        const AstNode& f = call.ast->node("func");
        if (f.kind() == "Name") return f.string_field("id").value_or("");
        return "";
    }
    // `self` of a method whose class may be subclassed: its dynamic class is the caller's to name.
    bool open_self(const TypedNode& n) const { return is_self(n) && !owner_sealed_; }
    bool owner_sealed_ = false;
    bool is_self(const TypedNode& n) const {
        return n.kind == TypedNodeKind::Name && !receiver_.empty() && name_of(n) == receiver_;
    }
    static bool is_super_call(const TypedNode& n) {
        return n.kind == TypedNodeKind::Call && n.children.empty() && func_name(n) == "super";
    }

    // The module variable a Name reads, "<module>::<name>", or "".
    // A class variable's or class-body value's cell (TypedAnnotations::class_attr_cell): process-wide storage like a
    // module variable, keyed the same way. Only a ClassVar's is ever stored (`C.x = v`).
    static std::string class_attr_key(const TypedNode& n) {
        if (n.kind != TypedNodeKind::Attribute || n.annotations.class_attr_cell.empty()) return "";
        return n.annotations.class_attr_cell_module + "::" + n.annotations.class_attr_cell;
    }

    std::string global_key(const TypedNode& name) const { return global_key_of(name_of(name)); }
    std::string global_key_of(const std::string& id) const {
        if (frame_names_.count(id) != 0 && global_names_.count(id) == 0) return "";
        return module_variable(id);
    }
    // The module variable `id` names at module level, this module's or an imported one, or "".
    std::string module_variable(const std::string& id) const {
        const ResolvedInterface& own = interfaces_.at(module_);
        if (own.variables.count(id) != 0) return module_ + "::" + id;
        const auto imported = own.symbol_table.find(id);
        if (imported == own.symbol_table.end()) return "";
        if (interfaces_.at(imported->second.module).variables.count(imported->second.name) == 0) return "";
        return imported->second.module + "::" + imported->second.name;
    }

    // The receiver operand of `site` (an operator's reflected form dispatches on its right operand).
    const TypedNode* receiver_of(const TypedNode& site) const {
        if (site.children.empty()) return nullptr;
        if (site.kind == TypedNodeKind::Call) {
            const natpy::ir::TypedAnnotations& a = site.annotations;
            if (!(a.call_binding.has_value() && a.call_binding->has_receiver)) return nullptr;
        }
        if (site.annotations.dunder_reflected) return &site.children[1];
        return &site.children[0];
    }

    void callee_into(const CalleeRef& c, std::optional<size_t> selected_overload, Mode mode, Eff& e,
                     const TypedNode& site) {
        if (c.kind == CalleeRef::Kind::TrivialCtor) return;
        if (c.kind == CalleeRef::Kind::SynthesizedDataclassCtor) {
            // The field defaults it evaluates; the stores initialize the fresh object.
            const auto chain = class_chain(interfaces_, class_of(interfaces_, c.key));
            if (!chain.has_value()) return e.mark_top("a base of " + c.key);
            for (const ClassInterface* k : *chain) {
                for (const ResolvedFunction& m : k->methods) {
                    if (m.name == "__post_init__") e.deps.insert({k->id.module + "::" + k->name + ".__post_init__", Mode::Ctor});
                }
                for (const natpy::sema::ResolvedField& f : k->fields) {
                    // A default with a cell was evaluated once, when the class was made.
                    if (f.has_default_factory) default_into(k->id.module, f.default_factory, /*factory=*/true, e);
                    if (f.has_default && f.default_cell.empty() && f.default_expr != nullptr)
                        default_into(k->id.module, f.default_expr, /*factory=*/false, e);
                }
            }
            return;
        }
        const TypedNode* recv = receiver_of(site);
        if (!c.exact) {
            // A virtual slot: any override, in any importing module, may run -- unless the receiver is this
            // method's own `self`, whose class the caller's call site names (type_callbacks resolves it there).
            if (recv != nullptr && is_self(*recv)) {
                e.receiver_callbacks = true;
            } else {
                e.mark_top("L461");
            }
            return;
        }
        std::string key = c.key;
        const ResolvedFunction& rf = function_of(interfaces_, key);
        if (!rf.overloads.empty()) {
            if (!selected_overload.has_value()) {
                e.mark_top("L473");
                return;
            }
            key += "#" + std::to_string(*selected_overload);
        }
        for (const natpy::sema::ResolvedParam& p : rf.params) {
            if (p.has_default) default_into(key.substr(0, key.find("::")), p.default_expr, /*factory=*/false, e);
        }
        e.deps.insert({key, mode});
        // The callee releases its owning copy of each argument when it returns.
        for (const TypedNode& ch : site.children) {
            if (&ch != recv && !lent(site, ch, rf)) release_of(ch.type, e);
        }
        if (e.top) return;
        // Resolve the callee's callbacks against the types this site binds.
        std::pair<bool, bool> cb = callee_callbacks(key);
        if (cb.first) {
            // The types the callee's generic code is instantiated with: the arguments', and the receiver's and the
            // result's type arguments (the receiver class's own methods are its own summaries).
            for (const TypedNode& ch : site.children) {
                if (&ch == recv && !open_self(ch)) {
                    type_args_callbacks(ch.type, e);
                } else {
                    callbacks_of_node(ch, e);
                }
            }
            type_args_callbacks(site.type, e);
        }
        if (cb.second) {
            if (recv == nullptr) {
                e.mark_top("L492");
            } else {
                methods_of_node(*recv, e);
            }
        }
    }

    // Whether `arg` goes into a borrowed parameter of `rf` (S5.5, Phase 4), which holds no reference to release.
    static bool lent(const TypedNode& call, const TypedNode& arg, const ResolvedFunction& rf) {
        if (!call.annotations.call_binding.has_value() || !rf.overloads.empty()) return false;
        const auto& slots = call.annotations.call_binding->args_in_param_order;
        for (size_t i = 0; i < slots.size(); ++i) {
            if (slots[i] == arg.ast) return rf.params[i].ownership == natpy::sema::ParamOwnership::Borrowed;
        }
        return false;
    }

    // A compound default value evaluated at the call (`def f(x=make())`, a dataclass `default_factory`).
    void default_into(const std::string& module, const AstNode* expr, bool factory, Eff& e) {
        // Another module's default: its typed tree is not here, nor its syntax when the module is a library's.
        // A `default_factory` is a lambda (canonical_markers.cpp) whose body a construction runs.
        if (factory && expr != nullptr) expr = expr->child("body");
        if (expr == nullptr) return e.mark_top("a library's default");
        const std::string& k = expr->kind();
        if (k == "Constant" || k == "Name" || k == "Attribute" ||
            (k == "UnaryOp" && expr->node("operand").kind() == "Constant")) {
            return;
        }
        if (module != module_) return e.mark_top("a default of " + module);
        TypedNode& value = current_typed_->default_values.at(expr).value;
        std::string saved_receiver = receiver_;
        receiver_.clear();
        e.merge(walk_value(value));
        receiver_ = saved_receiver;
    }
    TypedModule* current_typed_ = nullptr;
    const TypedNode* raised_ = nullptr;  // the exception a `raise` is evaluating

    // Walks an expression without recording pins (a default value, typed outside any function).
    Eff walk_value(TypedNode& n) {
        size_t mark = pins_.size();
        Eff e = walk(n);
        pins_.resize(mark);
        return e;
    }

    Mode call_mode(const TypedNode& call) const {
        const natpy::ir::TypedAnnotations& a = call.annotations;
        bool has_receiver = a.call_binding.has_value() && a.call_binding->has_receiver;
        if (has_receiver && (is_self(call.children[0]) || is_super_call(call.children[0]))) return Mode::Self;
        if (!has_receiver && a.callee->kind == CalleeRef::Kind::Function) {
            const std::string& k = a.callee->key;
            if (k.size() > 9 && k.compare(k.size() - 9, 9, ".__init__") == 0) return Mode::Ctor;
        }
        return Mode::Full;
    }

    // The operation of a call, its arguments excluded.
    Eff call_own(TypedNode& n) {
        Eff e;
        const natpy::ir::TypedAnnotations& a = n.annotations;
        std::string fname = func_name(n);
        if (dict_read_call(n, e)) return e;
        // The temporary result is released at the end of the statement. A generator made by an exact call runs
        // nothing but its own body when dropped (its `finally` blocks), which the call's dependency covers.
        if (&n != raised_ && !(is_generator(n.type) && a.callee.has_value() && a.callee->exact)) {
            release_of(n.type, e);
        }
        if (a.is_range_ctor_call || a.is_slice_ctor_call || a.is_list_from_range_call || a.cython_native_call ||
            a.is_typing_cast) {
            return e;
        }
        if (fname == "isinstance" || fname == "issubclass" || fname == "id" || fname == "type" || fname == "callable" ||
            fname == "super") {
            if (!a.callee_name_rebound) return e;
        }
        if (a.is_next_call || a.fixed_tuple_method || a.stdlib_intrinsic_call || a.enum_class_builtin_type ||
            a.attr_dunder_call) {
            // Lowered by the compiler: it may run the dunders of what it is given.
            for (const TypedNode& c : n.children) callbacks_of_node(c, e);
            return e;
        }
        bool builtin_callee = !a.callee.has_value() || a.callee->key == "builtins::" + fname;
        if (!fname.empty() && builtin_callee && !a.callee_narrowed_from.has_value() && !a.call_binding.has_value()) {
            if (closures_.count(fname) != 0) {
                closure_into(*closures_.at(fname), e);
                return e;
            }
        }
        // A name rebound by a local or at module level is an ordinary call, whatever its spelling.
        if (!fname.empty() && builtin_callee && !a.callee_name_rebound && builtin_intrinsic(n, fname, e)) {
            return e;
        }
        if (a.callee.has_value()) {
            callee_into(*a.callee, a.selected_overload, call_mode(n), e, n);
            return e;
        }
        e.mark_top("L587");  // a Callable value, `__call__` through a value, or anything unresolved
        return e;
    }

    // (type_callbacks, receiver_callbacks) of the function `key` (an overload arm's key included): local facts,
    // known before the fixpoint, for this module's functions.
    std::pair<bool, bool> callee_callbacks(const std::string& key) {
        auto it = facts_.find(key);
        if (it != facts_.end()) return {it->second.local.type_callbacks, it->second.local.receiver_callbacks};
        const StoreSummary known = summary_of(key);
        return {known.type_callbacks, known.receiver_callbacks};
    }

    // A builtin the compiler lowers by name; false when `fname` is not one.
    bool builtin_intrinsic(TypedNode& n, const std::string& fname, Eff& e) {
        static const std::set<std::string> pure = {"range", "abs", "round", "int", "float", "bool", "chr", "ord",
                                                   "bin", "hex", "oct", "divmod", "pow"};
        static const std::set<std::string> dunder_users = {
            "len",    "print",  "str",    "repr",     "hash",     "iter",     "next",  "min",  "max",
            "sum",    "any",    "all",    "sorted",   "reversed", "enumerate", "zip",  "list", "tuple",
            "set",    "dict",   "frozenset", "format", "ascii",   "map",      "filter", "getattr", "hasattr"};
        if (pure.count(fname) != 0) {
            for (const TypedNode& c : n.children) {
                if (c.type.has_value() && !c.type->is_native_cpp && !is_inert_builtin(c.type->id)) callbacks_of_node(c, e);
            }
            return true;
        }
        if (fname == "len") {
            // `len` of a builtin container or string measures its storage; anything else runs `__len__`.
            const std::optional<ResolvedType>& sized = n.children[0].type;
            if (sized.has_value() && !sized->is_type_param &&
                (is_builtin_container(sized->id) || is_inert_builtin(sized->id))) {
                return true;
            }
            if (!open_self(n.children[0])) {
                named_dunders(n.children[0].type, {"__len__"}, e);
                return true;
            }
        }
        if (dunder_users.count(fname) != 0) {
            for (const TypedNode& c : n.children) callbacks_of_node(c, e);
            return true;
        }
        return false;
    }

    // What a call of `closure` does: it runs the body.
    void closure_into(TypedNode& closure, Eff& e) {
        inside(closure, [&] { e.merge(walk_value(closure.children[0])); });
    }

    // A store into `target`. `value_effect` is for the pin decisions of an assignment whose target's receiver is
    // evaluated before its value (store-effects.md §3).
    // A local that owns nothing, so that binding it releases nothing.
    static bool borrows(const TypedNode& local) {
        return local.annotations.field_cursor || local.annotations.storage != natpy::ir::TypedAnnotations::Storage::Owned;
    }

    void store_into(TypedNode& target, Eff& e) {
        switch (target.kind) {
        case TypedNodeKind::Name:
            if (global_names_.count(name_of(target)) != 0) e.globals.insert(module_ + "::" + name_of(target));
            if (!borrows(target)) release_of(target.type, e);
            return;
        case TypedNodeKind::Attribute: {
            for (TypedNode& c : target.children) e.merge(walk(c));
            if (std::string key = class_attr_key(target); !key.empty()) {
                e.globals.insert(key);
                release_of(target.type, e);
                return;
            }
            if (target.annotations.field_access) {
                std::string attr = target.ast->string_field("attr").value_or("");
                if (is_self(target.children[0])) {
                    e.self_fields.insert(attr);
                } else {
                    e.fields.insert(attr);
                }
                pin(target.children[0], Eff{});  // read after the value, for the store alone
                release_of(target.type, e);
                return;
            }
            if (target.annotations.callee.has_value()) {
                Mode m = is_self(target.children[0]) ? Mode::Self : Mode::Full;
                callee_into(*target.annotations.callee, std::nullopt, m, e, target);
                release_of(target.type, e);  // the setter releases its copy of the value
                return;
            }
            e.mark_top("L667");
            return;
        }
        case TypedNodeKind::Subscript: {
            // The container is read before the key runs, and used by the store after it.
            Eff key;
            for (size_t i = 1; i < target.children.size(); ++i) key.merge(walk(target.children[i]));
            e.merge(walk(target.children[0]));
            pin(target.children[0], key);
            e.merge(key);
            // A number stored into a byte sequence or an array at an int index: it replaces a number.
            if (number_store(target)) return;
            // A builtin store hashes / compares its key and releases the old value.
            callbacks_of_node(target.children[0], e);
            return;
        }
        case TypedNodeKind::TupleExpr:
            for (TypedNode& c : target.children) store_into(c, e);
            return;
        default:
            e.merge(walk(target));
            e.mark_top("L687");
            return;
        }
    }

    // The stdlib's own `array.array` (in the stdlib's build, the module being compiled).
    bool stdlib_array(const TypeId& id) const {
        return id.module == "array" && id.name == "array" && interfaces_.at("array").from_stdlib;
    }
    static bool int_key(const TypedNode& k) {
        return is_builtin(k.type, {"int", "bool"}) ||
               (k.type.has_value() && natpy::sema::find_native_scalar(k.type->id) != nullptr);
    }
    // `x[k]` (a load) of a list, tuple, str, bytes, bytearray or the stdlib's array at an int index or a slice.
    bool sequence_read(const TypedNode& n) const {
        if (!n.children[0].type.has_value() || ctx_of(n) != "Load") return false;
        const ResolvedType& b = *n.children[0].type;
        if (b.is_native_cpp) return false;
        const TypeId& id = b.id;
        const bool seq = is_builtin_named(id, "list") || is_builtin_named(id, "tuple") ||
                         is_builtin_named(id, "_VarTuple") || is_builtin_named(id, "str") ||
                         is_builtin_named(id, "bytes") || is_builtin_named(id, "bytearray") || stdlib_array(id);
        const TypedNode& k = n.children[1];
        return seq && (k.kind == TypedNodeKind::SliceExpr || int_key(k));
    }
    // `m[k]` (a load) of an exact `dict` or `OrderedDict` (not a `defaultdict`, whose miss calls its factory).
    bool mapping_read(const TypedNode& n) const { return ctx_of(n) == "Load" && exact_dict(n.children[0].type); }
    static bool exact_dict(const std::optional<ResolvedType>& t) {
        if (!t.has_value()) return false;
        const ResolvedType& b = *t;
        if (b.is_type_param || b.is_native_cpp || b.nullable || b.id.args.size() != 2) return false;
        return is_builtin_named(b.id, "dict") || is_builtin_named(b.id, "_OrderedDict");
    }
    // A method of an exact `dict` that only reads it: `get` hashes and compares the key and gives a copy of a value the
    // dict holds, or the default; `keys()` & co. give an iterator that has read nothing yet.
    bool dict_read_call(const TypedNode& call, Eff& e) {
        if (!call.annotations.callee.has_value() || call.children.empty() || !exact_dict(call.children[0].type)) return false;
        const std::string& key = call.annotations.callee->key;
        if (key == "builtins::dict._natpy_keys" || key == "builtins::dict._natpy_values" || key == "builtins::dict._natpy_items") return true;
        if (key != "builtins::dict._natpy_get" && key != "builtins::dict._natpy_get_or") return false;
        std::set<std::string> seen;
        type_effect(call.children[0].type->id.args[0], Reach::Dunders, e, seen);
        for (size_t i = 1; i < call.children.size(); ++i) release_of(call.children[i].type, e);
        return true;
    }
    // `x[k] = v` of a bytearray or the stdlib's array at an int index: one number replaces another.
    bool number_store(const TypedNode& target) const {
        const std::optional<ResolvedType>& b = target.children[0].type;
        return (is_builtin(b, {"bytearray"}) || (b.has_value() && stdlib_array(b->id))) && int_key(target.children[1]);
    }

    // ---- pin candidates ----

    static bool ref_like(const std::optional<ResolvedType>& t) {
        if (!t.has_value() || t->is_native_cpp || t->is_none_marker) return false;
        return t->category == TypeCategory::Reference || t->category == TypeCategory::Interface;
    }
    // A `@value_type` struct: passed by const reference, so it is held like a handle.
    bool value_struct(const std::optional<ResolvedType>& t) const {
        if (!is_value(t) || t->is_native_cpp) return false;
        if (t->id.module.empty() || t->id.module == "builtins") return t->id.name == "tuple";
        return interfaces_.at(t->id.module).classes.at(t->id.name).enum_kind == natpy::sema::EnumKind::None;
    }
    // `x.f` of a `T | None` field, narrowed to `T` and nothing more.
    static bool narrowed_field_read(const TypedNode& n) {
        return n.kind == TypedNodeKind::Attribute && n.annotations.field_access &&
               n.annotations.narrowed_from.has_value() &&
               n.annotations.narrowed_from->category == TypeCategory::Reference &&
               !n.annotations.narrowed_from->is_type_param && n.annotations.narrowing.steps().size() == 1 &&
               n.annotations.narrowing.steps()[0].kind == natpy::ir::ConversionKind::Unwrap;
    }
    static bool plain_field_read(const TypedNode& n) {
        return n.kind == TypedNodeKind::Attribute && n.annotations.field_access && !n.annotations.narrowed_from;
    }

    // The read `held` evaluates to a value that lives in a field or a module variable, not in a handle of its own:
    // the node to pin (the outermost handle-typed read), the field names it was read through, its global root.
    bool candidate(TypedNode& held, PinCandidate& out) {
        TypedNode* n = &held;
        if (n->annotations.conversions.has(natpy::ir::ConversionKind::Unbox)) return false;
        // A value struct read out of a handle: the handle below it is what must stay alive.
        while (plain_field_read(*n) && value_struct(n->type)) n = &n->children[0];
        if (std::string key = class_attr_key(*n); !key.empty()) {
            if (!ref_like(n->type)) return false;
            out.node = n;
            out.global = key;
            return true;
        }
        if (n->kind == TypedNodeKind::Name) {
            std::string g = global_key(*n);
            if (g.empty() || !ref_like(n->type) || n->annotations.narrowed_from.has_value()) return false;
            out.node = n;
            out.global = g;
            return true;
        }
        out.loan = narrowed_field_read(*n);
        if (!(plain_field_read(*n) || out.loan) || !ref_like(n->type)) return false;
        out.node = n;
        TypedNode* base = n;
        // Through a narrowed link too: it may be on loan.
        while (plain_field_read(*base) || narrowed_field_read(*base)) {
            out.chain.insert(base->ast->string_field("attr").value_or(""));
            base = &base->children[0];
        }
        if (base->kind == TypedNodeKind::Name && !base->annotations.narrowed_from.has_value()) out.global = global_key(*base);
        return true;
    }

    // Notes `held`, in use while `effect` runs; of a conditional value, whichever part it gives. The hold is `at`'s to make
    // when it is not the read's own.
    void pin(TypedNode& held, const Eff& effect, TypedNode* at = nullptr) {
        if (held.kind == TypedNodeKind::IfExp || held.kind == TypedNodeKind::BoolOp) {
            for (size_t i = held.kind == TypedNodeKind::IfExp && held.children.size() > 2 ? 1 : 0; i < held.children.size(); ++i) {
                pin(held.children[i], effect, at);
            }
            return;
        }
        PinCandidate c;
        if (!candidate(held, c)) return;
        if (at != nullptr && c.loan) return;
        c.effect = effect;
        if (at != nullptr) c.node = at;
        pins_.push_back(std::move(c));
    }

    // A call of a `Callable` read out of a field (`self.on_done()`) or a module variable (`_handler()`): the
    // std::function lives in that storage, and the closure it holds dies with it if the call replaces it.
    void callable_callee(TypedNode& call, const Eff& effect) {
        const natpy::ir::TypedAnnotations& a = call.annotations;
        if (a.callee.has_value()) return;
        const AstNode& func = call.ast->node("func");
        PinCandidate c;
        c.node = &call;
        c.callee = true;
        c.effect = effect;
        if (func.kind() == "Attribute") {
            const bool has_receiver = a.call_binding.has_value() && a.call_binding->has_receiver;
            if (!has_receiver || a.attr_dunder_call) return;
            c.chain.insert(func.string_field("attr").value_or(""));
            TypedNode* base = &call.children[0];
            while (plain_field_read(*base)) {
                c.chain.insert(base->ast->string_field("attr").value_or(""));
                base = &base->children[0];
            }
            if (base->kind == TypedNodeKind::Name && !base->annotations.narrowed_from.has_value()) {
                c.global = global_key(*base);
            }
        } else if (func.kind() == "Name") {
            std::string id = func.string_field("id").value_or("");
            if (closures_.count(id) != 0) return;
            c.global = global_key_of(id);
            if (c.global.empty()) return;
        } else {
            return;
        }
        pins_.push_back(std::move(c));
    }

    // `children` are evaluated as the operands of one operation whose own effect is `own`: each held operand is
    // live while the others and the operation run.
    void hold(std::vector<TypedNode*> held, const std::vector<Eff>& effects, const Eff& own) {
        for (size_t i = 0; i < held.size(); ++i) {
            Eff effect = own;
            for (size_t j = 0; j < effects.size(); ++j) {
                if (j != i) effect.merge(effects[j]);
            }
            pin(*held[i], effect);
        }
    }

    Eff walk_children_held(TypedNode& n, const Eff& own, size_t from = 0) {
        std::vector<TypedNode*> held;
        std::vector<Eff> effects;
        for (size_t i = from; i < n.children.size(); ++i) {
            held.push_back(&n.children[i]);
            effects.push_back(walk(n.children[i]));
        }
        hold(held, effects, own);
        Eff e = own;
        for (const Eff& c : effects) e.merge(c);
        return e;
    }

    Eff walk_children(TypedNode& n, size_t from = 0) {
        Eff e;
        for (size_t i = from; i < n.children.size(); ++i) e.merge(walk(n.children[i]));
        return e;
    }

    Eff conversions(const TypedNode& n) {
        Eff e;
        if (n.annotations.conversions.has(natpy::ir::ConversionKind::Box)) release_of(n.type, e);
        for (size_t i = 0; i < n.annotations.compare_pairs.size(); ++i) {
            const natpy::ir::TypedAnnotations::ComparePair& pair = n.annotations.compare_pairs[i];
            if (pair.left.conversions.has(natpy::ir::ConversionKind::Box)) release_of(n.children[i].type, e);
            if (pair.right.conversions.has(natpy::ir::ConversionKind::Box)) release_of(n.children[i + 1].type, e);
        }
        return e;
    }

    // ---- the walk ----

    Eff walk(TypedNode& n) {
        Eff e = walk_own(n);
        e.merge(conversions(n));
        return e;
    }

    Eff walk_own(TypedNode& n) {
        const natpy::ir::TypedAnnotations& a = n.annotations;
        Eff e;
        switch (n.kind) {
        case TypedNodeKind::Pass:
        case TypedNodeKind::Break:
        case TypedNodeKind::Continue:
        case TypedNodeKind::Constant:
        case TypedNodeKind::Name:
            return e;
        case TypedNodeKind::Block:
        case TypedNodeKind::ExprStmt:
        case TypedNodeKind::Return:
        case TypedNodeKind::Yield:
        case TypedNodeKind::If:
        case TypedNodeKind::While:
        case TypedNodeKind::Assert:
        case TypedNodeKind::IfExp:
        case TypedNodeKind::BoolOp:
        case TypedNodeKind::SliceExpr:
            e = walk_children(n);
            if (n.kind == TypedNodeKind::If || n.kind == TypedNodeKind::While || n.kind == TypedNodeKind::IfExp ||
                n.kind == TypedNodeKind::BoolOp) {
                // A truth test of a user class runs its `__bool__` / `__len__`.
                for (const TypedNode& c : n.children) {
                    if (c.kind != TypedNodeKind::NamedExpr || !natpy::sema::binds_in_pattern(*c.ast)) truth_into(c.type, e);
                }
            }
            return e;
        case TypedNodeKind::Raise:
            // The exception is released wherever it is caught: a handler here accounts for it, so the call that
            // makes it releases nothing.
            for (TypedNode& c : n.children) {
                raised_ = &c;
                e.merge(walk(c));
            }
            raised_ = nullptr;
            return e;
        case TypedNodeKind::NamedExpr: {
            if (borrows(n) && n.children[0].kind == TypedNodeKind::Name) return e;  // copies a pointer
            e = walk_children(n);
            std::string target;
            const AstNode& t = n.ast->node("target");
            target = t.string_field("id").value_or("");
            if (global_names_.count(target) != 0) e.globals.insert(module_ + "::" + target);
            if (!borrows(n)) release_of(n.type, e);
            return e;
        }
        case TypedNodeKind::Await: {
            Eff own;
            own.mark_top("await");  // other tasks run meanwhile
            return walk_children_held(n, own);
        }
        case TypedNodeKind::EmitCpp:
        case TypedNodeKind::EmitCppExpr:
            if (!natpy::frontend::glue_of(n.ast).stores) {
                // Declared to store nothing (cpp-glue.md): what is left is what its arguments and its result release.
                if (n.kind == TypedNodeKind::EmitCppExpr) release_of(n.type, e);
            } else if (trusted_glue_) {
                e.type_callbacks = true;
                e.synchronizes = !orders_no_thread(module_);
                // It may store its own class's fields.
                if (owner_ != nullptr) {
                    for (const natpy::sema::ResolvedField& f : owner_->fields) e.self_fields.insert(f.name);
                }
            } else {
                e.mark_top("L880");
            }
            return walk_children_held(n, e);
        case TypedNodeKind::FunctionDef:
            // Creating a closure evaluates its defaults; the body runs when it is called.
            e = walk_children(n, 1);
            capture_release(n, e);
            nested_body(n);
            return e;
        case TypedNodeKind::Lambda:
            e = walk_children(n, 1);
            // The closure object releases its captures when it goes.
            capture_release(n, e);
            nested_body(n);
            return e;
        case TypedNodeKind::Assign:
        case TypedNodeKind::AnnAssign:
            return walk_assign(n);
        case TypedNodeKind::AugAssign:
            return walk_aug_assign(n);
        case TypedNodeKind::For: {
            e.merge(walk(n.children[0]));
            iteration_into(n.children[0], e);
            store_into(n.children[1], e);
            e.merge(walk_children(n, 2));
            return e;
        }
        case TypedNodeKind::Try:
            e = walk_children(n);
            for (const TypedNode& c : n.children) {
                if (c.type.has_value()) release_of(c.type, e);
            }
            return e;
        case TypedNodeKind::Delete:
            for (TypedNode& c : n.children) {
                if (c.kind == TypedNodeKind::Name) {
                    release_of(c.type, e);
                    continue;
                }
                store_into(c, e);
            }
            return e;
        case TypedNodeKind::Attribute: {
            Eff own;
            if (a.callee.has_value()) {
                Mode m = is_self(n.children[0]) ? Mode::Self : Mode::Full;
                callee_into(*a.callee, std::nullopt, m, own, n);
                release_of(n.type, own);
            } else if (!(a.field_access || !a.class_attr_cell.empty() || a.bound_method_value ||
                         a.static_method_value || a.enum_member_access || a.enum_members_dict_access ||
                         a.class_constant_access || a.class_type_alias_access || a.erased_enum_identity_read ||
                         a.direct_function_name || a.decorator_metadata_attr || a.exception_args_access)) {
                own.mark_top("L952");
            }
            if (a.bound_method_value) release_of(n.type, own);
            return walk_children_held(n, own);
        }
        case TypedNodeKind::Call: {
            Eff own = call_own(n);
            for (const TypedNode& c : n.children) {
                if (c.annotations.is_spread_arg) iteration_into(c, own);
            }
            Eff all = walk_children_held(n, own);
            callable_callee(n, all);
            return all;
        }
        case TypedNodeKind::BinOp:
        case TypedNodeKind::UnaryOp: {
            Eff own;
            if (a.resolved_dunder.has_value() || a.percent_format) {
                if (a.callee.has_value()) {
                    Mode m = is_self(n.children[0]) ? Mode::Self : Mode::Full;
                    callee_into(*a.callee, a.selected_overload, m, own, n);
                } else {
                    for (const TypedNode& c : n.children) callbacks_of_node(c, own);
                }
            } else if (n.kind == TypedNodeKind::UnaryOp && n.ast->node("op").kind() == "Not") {
                truth_into(n.children[0].type, own);
            }
            release_of(n.type, own);
            return walk_children_held(n, own);
        }
        case TypedNodeKind::Compare: {
            Eff own;
            // `==`, `in`, ordering of anything but numbers and strings may dispatch to a dunder.
            const std::vector<natpy::frontend::AstValue>& ops = n.ast->list("ops");
            // `is` compares two pointers.
            if (std::all_of(ops.begin(), ops.end(), [](const natpy::frontend::AstValue& op) {
                    return op.as_node().kind() == "Is" || op.as_node().kind() == "IsNot";
                })) {
                return walk_children_held(n, own);
            }
            const std::string& first = ops[0].as_node().kind();
            const bool lookup =
                ops.size() == 1 && (first == "In" || first == "NotIn") && exact_dict(n.children[1].type);
            if (lookup) {  // compares keys, never a value
                std::set<std::string> seen;
                type_effect(n.children[1].type->id.args[0], Reach::Dunders, own, seen);
            }
            for (const TypedNode& c : n.children) {
                if (lookup && &c == &n.children[1]) continue;
                if (c.type.has_value() && !c.type->is_native_cpp && !is_inert_builtin(c.type->id)) {
                    callbacks_of_node(c, own);
                }
            }
            return walk_children_held(n, own);
        }
        case TypedNodeKind::Subscript: {
            Eff own;
            const std::optional<ResolvedType> base = n.children[0].type;
            // An element (or slice) of a builtin sequence: a copy of a value the sequence still holds, so reading it
            // runs nothing and its release frees nothing (§2, "Reads of builtin sequences").
            if (sequence_read(n)) return walk_children_held(n, own);
            // A `dict` / `OrderedDict` lookup hashes and compares the key (and formats it into a KeyError); the value
            // it returns is, again, a copy of one the mapping holds.
            if (mapping_read(n)) {
                std::set<std::string> seen;
                type_effect(n.children[0].type->id.args[0], Reach::Dunders, own, seen);
                return walk_children_held(n, own);
            }
            if (base.has_value() && base->id.name != "list" && base->id.name != "_VarTuple" &&
                !is_inert_builtin(base->id)) {
                callbacks_of_node(n.children[0], own);  // a dict hashes and compares its key
            }
            release_of(n.type, own);
            return walk_children_held(n, own);
        }
        case TypedNodeKind::ListExpr:
        case TypedNodeKind::TupleExpr:
        case TypedNodeKind::SetExpr:
        case TypedNodeKind::DictExpr:
        case TypedNodeKind::JoinedStr:
        case TypedNodeKind::StrFormat: {
            Eff own;
            if (n.kind == TypedNodeKind::SetExpr || n.kind == TypedNodeKind::DictExpr ||
                n.kind == TypedNodeKind::JoinedStr || n.kind == TypedNodeKind::StrFormat) {
                // Hashing keys, formatting values.
                for (const TypedNode& c : n.children) callbacks_of_node(c, own);
            }
            release_of(n.type, own);
            return walk_children_held(n, own);
        }
        case TypedNodeKind::Unpack:
            e = walk_children(n);
            if (!n.children.empty()) iteration_into(n.children[0], e);
            return e;
        case TypedNodeKind::ListComp:
        case TypedNodeKind::SetComp:
        case TypedNodeKind::DictComp: {
            // The targets name the comprehension's own variables, except in its first iterable.
            e = walk(n.children[0]);
            const std::set<std::string> outer = frame_names_;
            for (const AstNode& gen : n.ast->nodes("generators")) {
                const AstNode& target = gen.node("target");
                collect_ast_bindings(target, frame_names_);
            }
            e.merge(walk_children(n, 1));
            frame_names_ = outer;
            // Each clause's iterable, then its target; a set/dict hashes its keys.
            iteration_into(n.children[0], e);
            for (TypedNode& c : n.children) {
                if (c.kind == TypedNodeKind::Name || c.kind == TypedNodeKind::TupleExpr) release_of(c.type, e);
            }
            if (n.kind != TypedNodeKind::ListComp) {
                for (const TypedNode& c : n.children) callbacks_of_node(c, e);
            }
            release_of(n.type, e);
            return e;
        }
        default:
            e = walk_children(n);
            // Declarations that evaluate nothing; anything else unmodeled may do anything.
            if (n.kind == TypedNodeKind::Other) {
                const std::string& k = n.ast->kind();
                if (k == "Global" || k == "Nonlocal" || k == "TypeAlias") {
                    return e;
                }
            }
            e.mark_top("L1057");
            return e;
        }
    }

    void truth_into(const std::optional<ResolvedType>& t, Eff& e) {
        if (!t.has_value() || t->is_native_cpp || t->is_generator || is_inert_builtin(t->id) ||
            is_builtin_container(t->id))
            return;
        named_dunders(t, {"__bool__", "__len__"}, e);
    }

    // The runtime calls exactly these dunders of a value of type `t` (`len(x)`: `__len__`; a truth test: `__bool__`
    // or `__len__`): a sealed class runs its own (inherited) ones, or none; anything that may be subclassed may run
    // an override.
    void named_dunders(const std::optional<ResolvedType>& t, std::initializer_list<const char*> names, Eff& e) {
        const ClassInterface* ci = t.has_value() ? find_class(t->id) : nullptr;
        if (ci == nullptr || !is_sealed(*ci)) {
            callbacks_of(t, e);
            return;
        }
        if (ci->enum_kind != natpy::sema::EnumKind::None) return;
        const auto chain = class_chain(interfaces_, *ci);
        if (!chain.has_value()) return e.mark_top("a base of " + ci->id.module + "::" + ci->name);
        for (const char* name : names) {
            for (const ClassInterface* c : *chain) {
                const ResolvedFunction* found = nullptr;
                for (const ResolvedFunction& m : c->methods) {
                    if (m.name == name) found = &m;
                }
                if (found == nullptr) continue;
                std::string mkey = c->id.module + "::" + c->name + "." + found->name;
                e.deps.insert({mkey, Mode::Full});
                break;  // the most derived one runs
            }
        }
    }

    // Iterating `iter`: a builtin container or string runs nothing; anything else runs its iteration dunders.
    void iteration_into(const TypedNode& iter, Eff& e) {
        const natpy::ir::TypedAnnotations& a = iter.annotations;
        if (a.is_range_ctor_call) return;
        const std::optional<ResolvedType>& t = iter.type;
        if (is_generator(t)) {
            if (iter.kind == TypedNodeKind::Call && a.callee.has_value() && a.callee->exact) {
                return;  // the call's own effect is the generator body's (call_own)
            }
            e.mark_top("L1080");
            return;
        }
        if (t.has_value() && !a.iteration_element_type.has_value() &&
            (is_builtin_container(t->id) || is_inert_builtin(t->id))) {
            return;
        }
        callbacks_of(t, e);
    }

    void capture_release(const TypedNode& closure, Eff& e) {
        if (!closure.annotations.closure.has_value()) return;
        const std::vector<std::string>& names = closure.annotations.closure->captured_names;
        capture_release(closure.children[0], std::set<std::string>(names.begin(), names.end()), e);
    }
    void capture_release(const TypedNode& n, const std::set<std::string>& captured, Eff& e) {
        if (n.kind == TypedNodeKind::Name && captured.count(name_of(n)) != 0) release_of(n.type, e);
        for (const TypedNode& c : n.children) capture_release(c, captured, e);
    }

    // Runs `walk_body` in the scope of the body of `closure`, a nested `def` or a lambda.
    template <typename Walk> void inside(const TypedNode& closure, Walk&& walk_body) {
        const std::map<std::string, TypedNode*> outer_closures = closures_;
        const std::set<std::string> outer_globals = global_names_;
        // A name it binds itself is not the outer closure of that name.
        natpy::frontend::visit_name_bindings(*closure.ast, /*nested=*/true,
                                             [&](NameBinding, const std::string& name) { closures_.erase(name); });
        if (closure.kind == TypedNodeKind::FunctionDef) {
            global_names_ = closure.annotations.closure.value().global_names;
        }
        walk_body();
        closures_ = outer_closures;
        global_names_ = outer_globals;
    }

    // The body of a nested `def` or lambda where it is created: its pin decisions use its own frame, and its effects
    // belong to its calls.
    void nested_body(TypedNode& closure) {
        const std::set<std::string> outer_frame = frame_names_;
        const std::string outer_receiver = receiver_;
        receiver_.clear();  // a captured `self` is the closure's own copy: an owning handle
        collect_frame_names(closure.children[0], frame_names_);
        inside(closure, [&] { (void)walk(closure.children[0]); });
        frame_names_ = outer_frame;
        receiver_ = outer_receiver;
    }

    Eff walk_assign(TypedNode& n) {
        Eff e;
        size_t value_index = n.children.size() - 1;
        if (n.kind == TypedNodeKind::AnnAssign && n.ast->child("value") == nullptr) {
            value_index = n.children.size();
        }
        Eff value;
        if (value_index < n.children.size()) value = walk(n.children[value_index]);
        e.merge(value);
        for (size_t i = 0; i < std::min(value_index, n.children.size()); ++i) {
            TypedNode& target = n.children[i];
            // `x[k] = v` / `x.prop = v` lower to a call on `x`, which C++ evaluates before `v`; Python evaluates
            // `v` first. When `v` may store into `x`'s chain, the value is evaluated first (assign_value_first).
            bool call_target = target.kind == TypedNodeKind::Subscript ||
                               (target.kind == TypedNodeKind::Attribute && !target.annotations.field_access);
            if (call_target && n.kind == TypedNodeKind::Assign) {
                pin(target.children[0], value, &n);  // the decision lands on the statement
            }
            store_into(target, e);
        }
        return e;
    }

    Eff walk_aug_assign(TypedNode& n) {
        Eff e;
        Eff value = walk(n.children[1]);
        e.merge(value);
        TypedNode& target = n.children[0];
        const natpy::ir::TypedAnnotations& a = n.annotations;
        if (a.augmented_has_inplace_dunder || a.resolved_dunder.has_value()) {
            callee_into(a.callee.value(), a.selected_overload, Mode::Full, e, n);
        }
        // The target's receiver is read before the value runs and used until the store: a global name there is
        // copied first when the value may rebind it; a field chain (`self.ui.revision += 1`) is held through an owning
        // copy only when the statement may store one of its fields, else through its raw pointer (emit_aug_assign).
        const bool has_receiver = target.kind == TypedNodeKind::Attribute || target.kind == TypedNodeKind::Subscript;
        if (target.kind == TypedNodeKind::Attribute && target.annotations.callee.has_value()) {
            CalleeRef setter = *target.annotations.callee;
            setter.key = setter_key(setter.key);
            callee_into(setter, std::nullopt, Mode::Full, e, target);
            release_of(target.type, e);
            e.merge(walk(target));
            pin(target.children[0], e);
            return e;
        }
        if (has_receiver) {
            // Read and written back.
            Eff read = walk(target);
            e.merge(read);
            if (n.children.size() > 2) e.merge(walk(n.children[2]));
        }
        Eff store;
        if (has_receiver) {
            store_store_only(target, store);
        } else {
            store_into(target, store);
        }
        e.merge(store);
        if (has_receiver) pin(target.children[0], e);
        return e;
    }

    // The store part of a subscript / attribute target whose subexpressions were already walked.
    void store_store_only(TypedNode& target, Eff& e) {
        if (target.kind == TypedNodeKind::Attribute) {
            if (target.annotations.field_access) {
                std::string attr = target.ast->string_field("attr").value_or("");
                if (is_self(target.children[0])) {
                    e.self_fields.insert(attr);
                } else {
                    e.fields.insert(attr);
                }
                release_of(target.type, e);
            }
            return;
        }
        callbacks_of_node(target.children[0], e);
    }

    // ---- per-function setup ----

    static void collect_frame_names(const TypedNode& n, std::set<std::string>& names) {
        if (n.kind == TypedNodeKind::FunctionDef || n.kind == TypedNodeKind::Lambda) {
            if (n.kind == TypedNodeKind::FunctionDef) {
                names.insert(n.ast->string_field("name").value_or(""));
            }
            return;
        }
        auto bind = [&](const TypedNode& t, auto& self) -> void {
            if (t.kind == TypedNodeKind::Name) {
                names.insert(t.ast->string_field("id").value_or(""));
            } else if (t.kind == TypedNodeKind::TupleExpr) {
                for (const TypedNode& c : t.children) self(c, self);
            }
        };
        switch (n.kind) {  // a comprehension's targets are its own (walk_own)
        case TypedNodeKind::Assign:
        case TypedNodeKind::AnnAssign:
        case TypedNodeKind::AugAssign: bind(n.children[0], bind); break;
        case TypedNodeKind::For: bind(n.children[1], bind); break;
        case TypedNodeKind::NamedExpr: names.insert(n.ast->node("target").string_field("id").value_or("")); break;
        default:
            break;
        }
        for (const TypedNode& c : n.children) collect_frame_names(c, names);
    }
    static void collect_ast_bindings(const AstNode& n, std::set<std::string>& names) {
        natpy::frontend::visit_name_bindings(n, /*nested=*/false, [&](NameBinding kind, const std::string& name) {
            if (kind != NameBinding::ComprehensionTarget && kind != NameBinding::Global) {
                names.insert(name);
            }
        });
    }

    static void collect_closures(TypedNode& n, std::map<std::string, TypedNode*>& closures) {
        if (n.kind == TypedNodeKind::FunctionDef) {
            closures[n.ast->string_field("name").value_or("")] = &n;
            return;
        }
        if (n.kind == TypedNodeKind::Lambda) return;
        if ((n.kind == TypedNodeKind::Assign || n.kind == TypedNodeKind::AnnAssign) && n.children.size() == 2 &&
            n.children[0].kind == TypedNodeKind::Name && n.children[1].kind == TypedNodeKind::Lambda &&
            n.children[1].annotations.lambda_init_captures.empty()) {
            closures[name_of(n.children[0])] = &n.children[1];
        }
        for (TypedNode& c : n.children) collect_closures(c, closures);
    }

    void begin_function(TypedFunctionBody& body, const ResolvedFunction& rf, const std::string& qname) {
        receiver_ = body.receiver_name;
        std::string::size_type dot = qname.find('.');
        owner_ = dot == std::string::npos ? nullptr : &interfaces_.at(module_).classes.at(qname.substr(0, dot));
        owner_sealed_ = owner_ != nullptr && is_sealed(*owner_);
        generic_context_ = !rf.type_params.empty() || (owner_ != nullptr && !owner_->type_params.empty());
        frame_names_.clear();
        for (const natpy::sema::ResolvedParam& p : rf.params) frame_names_.insert(p.name);
        if (!receiver_.empty()) frame_names_.insert(receiver_);
        collect_frame_names(body.body, frame_names_);
        for (const TypedNode& stmt : body.body.children) {
            collect_ast_bindings(*stmt.ast, frame_names_);
        }
        global_names_ = body.global_names;
        // A local closure bound once and called by name runs its body exactly.
        closures_.clear();
        std::map<std::string, TypedNode*> closures;
        collect_closures(body.body, closures);
        std::map<std::string, int> bindings;
        for (const TypedNode& stmt : body.body.children) {
            count_bindings(*stmt.ast, bindings);
        }
        for (const natpy::sema::ResolvedParam& p : rf.params) ++bindings[p.name];
        for (auto& [name, node] : closures) {
            if (bindings[name] == 1) closures_[name] = node;
        }
    }

    static void count_bindings(const AstNode& n, std::map<std::string, int>& counts) {
        natpy::frontend::visit_name_bindings(n, /*nested=*/false, [&](NameBinding kind, const std::string& name) {
            counts[name] += kind == NameBinding::Global ? 2 : 1;
        });
    }

    // ---- field cursors (refcount-elision.md Phase 3i) ----

    static bool mentions(const AstNode& n, const std::string& name) {
        if (n.kind() == "Name" && n.string_field("id").value_or("") == name) return true;
        return any_child(n, [&](const AstNode& c) { return mentions(c, name); });
    }

    static bool cursor_binding(const TypedNode& s) {
        return s.kind == TypedNodeKind::Assign && s.children.size() == 2 && s.children[0].annotations.field_cursor;
    }
    template <typename Visit>
    static void each_binding(TypedNode& n, const std::string& name, Visit visit) {
        if (cursor_binding(n) && name_of(n.children[0]) == name) visit(n);
        for (TypedNode& c : n.children) each_binding(c, name, visit);
    }

    // The chains of the locals of a pattern that own nothing, which its captures are read out of.
    void collect_pattern_chains(const TypedNode& n, std::map<std::string, std::set<std::string>>& chains) {
        if (const std::optional<PatternLocal> local = pattern_local(n); local.has_value() && !local->owns) {
            std::set<std::string> chain;
            const AstNode* base = local->value->ast;
            for (; base->kind() == "Attribute"; base = &base->node("value")) chain.insert(*base->string_field("attr"));
            if (const auto outer = chains.find(name_read(base)); outer != chains.end()) chain.insert(outer->second.begin(), outer->second.end());
            chains[local->name] = std::move(chain);
        }
        for (const TypedNode& c : n.children) collect_pattern_chains(c, chains);
    }

    // `chains`: the fields each cursor seen so far was read through, which a cursor read out of it needs unchanged too.
    void collect_field_cursors(TypedNode& block, std::map<std::string, std::set<std::string>>& chains) {
        for (size_t i = 0; i < block.children.size(); ++i) {
            TypedNode& s = block.children[i];
            collect_field_cursors(s, chains);
            if (!cursor_binding(s) || chains.count(name_of(s.children[0])) != 0) continue;
            const std::string name = name_of(s.children[0]);
            FieldCursor c;
            // S5.5 lets a cursor hang only from a name of the frame, through plain field reads.
            auto bind = [&](TypedNode& binding) {
                c.targets.push_back(&binding.children[0]);
                const TypedNode* base = &binding.children[1];
                while (plain_field_read(*base)) {
                    c.chain.insert(base->ast->string_field("attr").value_or(""));
                    base = &base->children[0];
                }
                if (auto outer = chains.find(name_of(*base)); outer != chains.end()) {
                    c.chain.insert(outer->second.begin(), outer->second.end());
                }
            };
            bind(s);
            for (size_t j = i + 1; j < block.children.size(); ++j) each_binding(block.children[j], name, bind);
            chains[name] = c.chain;
            size_t last = i;
            for (size_t j = i + 1; j < block.children.size(); ++j) {
                if (mentions(*block.children[j].ast, name)) last = j;
            }
            for (size_t j = i + 1; j <= last; ++j) c.effect.merge(walk_value(block.children[j]));
            cursors_.push_back(std::move(c));
        }
    }

    // What `e`, resolved, may do that this frame cannot name: any store, a virtual call, a handover to another thread.
    static bool opaque(const Eff& e) { return e.top || e.receiver_callbacks || e.type_callbacks; }
    static bool stores_any(const Eff& e, const std::set<std::string>& chain) {
        return std::any_of(chain.begin(), chain.end(), [&](const std::string& f) {
            return e.fields.count(f) != 0 || e.self_fields.count(f) != 0;
        });
    }

    // ---- the module ----

    // Every candidate for a field cursor is taken to borrow until the effects computed so refute it: the release of an
    // owning `left = e.left` is what would keep a function that only walks a tree from being seen to store nothing.
    void analyze_module(TypedModule& typed) {
        do {
            collect_module(typed);
            settle_module();
        } while (refute_cursors());
        decide_module();
    }

    void collect_module(TypedModule& typed) {
        module_ = typed.dotted_name;
        current_typed_ = &typed;
        facts_.clear();
        pins_.clear();
        cursors_.clear();
        trusted_glue_ = config_.no_stdlib && config_.lib_name == "natpy_stdlib";
        for (auto& [cname, ci] : interfaces_.at(module_).classes) ci.trusted_glue = trusted_glue_;

        for (auto& [qname, body] : typed.functions) {
            std::string key = module_ + "::" + qname;
            const ResolvedFunction& rf = function_of(interfaces_, key);
            begin_function(body, rf, qname);
            Fact fact;
            fact.local = walk(body.body);
            std::map<std::string, std::set<std::string>> chains;
            collect_pattern_chains(body.body, chains);
            collect_field_cursors(body.body, chains);
            // An owning parameter is released when the call returns: the call site accounts for it, with the
            // argument's own (narrower) static type -- `x: object` holds whatever the caller passed.
            if (rf.is_lru_cached || rf.is_abstract) fact.local.mark_top("L1404");
            fact.value.top = false;
            facts_[key] = std::move(fact);
        }
        // Module top level (`__natpy_init_module__`): only its pin decisions matter.
        receiver_.clear();
        owner_ = nullptr;
        generic_context_ = false;
        frame_names_.clear();
        global_names_.clear();
        closures_.clear();
        (void)walk(typed.top_level);
    }

    void settle_module() {
        // Least fixpoint: summaries only grow.
        for (auto& [key, fact] : facts_) {
            fact.value = to_summary(fact.local);
            fact.value.fields.clear();
            fact.value.self_fields.clear();
            fact.value.globals.clear();
            fact.value.top = false;
        }
        bool changed = true;
        while (changed) {
            changed = false;
            for (auto& [key, fact] : facts_) {
                StoreSummary next = to_summary(resolve(fact.local));
                if (!(next == fact.value)) {
                    fact.value = std::move(next);
                    changed = true;
                }
            }
        }
    }

    // Takes the candidates away whose fields may change while they are read; whether there were any.
    bool refute_cursors() {
        bool refuted = false;
        for (const FieldCursor& c : cursors_) {
            const Eff r = resolve(c.effect);
            if (!opaque(r) && !r.synchronizes && !stores_any(r, c.chain)) continue;
            for (TypedNode* t : c.targets) t->annotations.field_cursor = false;
            refuted = true;
        }
        return refuted;
    }

    void decide_module() {
        for (auto& [key, fact] : facts_) {
            function_of(interfaces_, key).store_effects = fact.value;
        }

        // Pin decisions.
        std::map<TypedNode*, bool> loans;  // a narrowed field read -> nothing it is held for may store the field
        for (PinCandidate& c : pins_) {
            Eff r = resolve(c.effect);
            // A virtual call through this method's own `self` (receiver_callbacks) or a generic body's operation on
            // its type parameters (type_callbacks) runs code this frame cannot name: an override, a dunder of the
            // instantiation. The caller resolves both for its summary, but the hold happens here.
            const bool hit =
                opaque(r) || (!c.global.empty() && r.globals.count(c.global) != 0) || stores_any(r, c.chain);
            if (c.loan) {
                auto it = loans.emplace(c.node, true).first;
                it->second &= !hit;
                continue;
            }
            if (!hit) continue;
            // -fno-store-effect-pins: the analysis still decided (summaries and .ntpi are unchanged), but no
            // natpy_copy is emitted. The assignment hoist is evaluation order, not a retention, and stays.
            const bool is_hoist = !c.callee && c.node->kind == TypedNodeKind::Assign;
            if (!is_hoist && !config_.store_effect_pins) continue;
            if (c.callee) {
                c.node->annotations.pin_callee = true;
            } else if (c.node->kind == TypedNodeKind::Assign) {
                c.node->annotations.assign_value_first = true;
            } else {
                c.node->annotations.pin_read = true;
            }
        }
        for (const auto& [read, lent] : loans) {
            if (lent && config_.refcount_opt) read->annotations.deref_borrow_read = true;
        }
        for (const FieldCursor& c : cursors_) {
            for (TypedNode* t : c.targets) t->annotations.storage = natpy::ir::TypedAnnotations::Storage::Borrow;
        }
        if (std::getenv("NATPY_DUMP_STORE_EFFECTS") != nullptr) dump();
        pins_.clear();
        current_typed_ = nullptr;
    }

    // `e` with every dependency replaced by its current summary.
    Eff resolve(const Eff& e) {
        Eff r = e;
        r.deps.clear();
        for (const Dep& d : e.deps) {
            if (r.top) break;
            StoreSummary s = summary_of(d.key);
            if (s.top) r.why = "call " + d.key;
            r.apply(s, d.mode);
        }
        return r;
    }

    void dump() {
        for (auto& [key, fact] : facts_) {
            const StoreSummary& s = fact.value;
            std::cerr << "[store-effects] " << key << (s.top ? " top" : "")
                      << (s.top ? " (" + resolve(fact.local).why + ")" : std::string())
                      << (s.type_callbacks ? " callbacks" : "")
                      << (s.receiver_callbacks ? " receiver-callbacks" : "")
                      << (s.synchronizes ? " synchronizes" : "")
                      << " fields=";
            for (const std::string& f : s.fields) std::cerr << f << ",";
            std::cerr << " self=";
            for (const std::string& f : s.self_fields) std::cerr << f << ",";
            std::cerr << " globals=";
            for (const std::string& g : s.globals) std::cerr << g << ",";
            std::cerr << "\n";
        }
        for (PinCandidate& c : pins_) {
            if (!c.node->annotations.pin_read && !c.node->annotations.assign_value_first &&
                !c.node->annotations.pin_callee) {
                continue;
            }
            std::cerr << "[store-effects] pin " << c.node->span.line.value_or(0) << ":"
                      << c.node->span.column.value_or(0) << "\n";
        }
    }
};

}  // namespace

void run_store_effects(std::map<std::string, ir::TypedModule>& typed_modules,
                       std::map<std::string, sema::ResolvedInterface>& interfaces,
                       const std::vector<std::vector<std::string>>& waves, const cli::Config& config) {
    Analyzer(interfaces, config).run(typed_modules, waves);
}

}  // namespace natpy::analysis
