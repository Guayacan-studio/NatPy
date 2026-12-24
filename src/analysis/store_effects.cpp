#include "store_effects.h"

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <functional>
#include <iostream>
#include <optional>
#include <set>
#include <utility>
#include <vector>

#include "../cli/config.h"
#include "../frontend/glue_call.h"

namespace natpy::analysis {
namespace {

using natpy::frontend::AstNode;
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
using Interfaces = std::map<std::string, ResolvedInterface>;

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

    void mark_top(const char* where) {
        if (!top) why = where;
        top = true;
    }
    void merge(const Eff& o) {
        if (!top && o.top) why = o.why;
        top = top || o.top;
        type_callbacks = type_callbacks || o.type_callbacks;
        receiver_callbacks = receiver_callbacks || o.receiver_callbacks;
        synchronizes = synchronizes || o.synchronizes;
        fields.insert(o.fields.begin(), o.fields.end());
        self_fields.insert(o.self_fields.begin(), o.self_fields.end());
        globals.insert(o.globals.begin(), o.globals.end());
        deps.insert(o.deps.begin(), o.deps.end());
    }
    // Adds a callee summary as seen through `mode`.
    void apply(const StoreSummary& s, Mode mode) {
        top = top || s.top;
        synchronizes = synchronizes || s.synchronizes;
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

bool is_builtin_named(const TypeId& id, const char* name) {
    return id.name == name && (id.module == "builtins" || id.module.empty());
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

// Builtin containers: they run user code only through their element types.
bool is_builtin_container(const TypeId& id) {
    for (const char* n : {"list", "dict", "set", "frozenset", "tuple", "_VarTuple", "OrderedDict", "deque",
                          "defaultdict", "Counter"}) {
        if (id.name == n && (id.module == "builtins" || id.module.empty() || id.module == "collections")) {
            return true;
        }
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
        std::vector<std::string> order;
        std::set<std::string> listed;
        for (const auto& wave : waves) {
            for (const std::string& m : wave) {
                if (typed_modules.count(m) != 0 && listed.insert(m).second) order.push_back(m);
            }
        }
        for (auto& [name, typed] : typed_modules) {
            if (listed.insert(name).second) order.push_back(name);
        }
        for (const std::string& m : order) analyze_module(typed_modules.at(m));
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
    std::string owner_class_;
    bool generic_context_ = false;
    std::set<std::string> frame_names_;
    std::set<std::string> global_names_;
    std::map<std::string, TypedNode*> closures_;   // local closures called by name -> their bodies
    std::set<const TypedNode*> closures_walking_;  // recursion guard for closure bodies
    std::vector<PinCandidate> pins_;
    std::vector<FieldCursor> cursors_;
    // This module's facts while the fixpoint runs: key -> (local effect, current summary).
    struct Fact {
        Eff local;
        StoreSummary value;
    };
    std::map<std::string, Fact> facts_;

    // ---- interface lookups ----

    const ClassInterface* find_class(const std::string& module, const std::string& name) const {
        auto mit = interfaces_.find(module.empty() ? "builtins" : module);
        if (mit == interfaces_.end()) return nullptr;
        auto cit = mit->second.classes.find(name);
        return cit == mit->second.classes.end() ? nullptr : &cit->second;
    }
    const ClassInterface* find_class(const TypeId& id) const { return find_class(id.module, id.name); }

    ResolvedFunction* find_function(const std::string& key, ClassInterface** owner = nullptr) {
        std::string::size_type sep = key.find("::");
        if (sep == std::string::npos) return nullptr;
        std::string module = key.substr(0, sep);
        auto [qname, arm] = natpy::sema::split_overload_body_key(key.substr(sep + 2));
        auto mit = interfaces_.find(module);
        if (mit == interfaces_.end()) return nullptr;
        ResolvedFunction* fn = nullptr;
        std::string::size_type dot = qname.find('.');
        if (dot == std::string::npos) {
            auto fit = mit->second.functions.find(qname);
            if (fit != mit->second.functions.end()) fn = &fit->second;
        } else {
            auto cit = mit->second.classes.find(qname.substr(0, dot));
            if (cit == mit->second.classes.end()) return nullptr;
            if (owner != nullptr) *owner = &cit->second;
            for (ResolvedFunction& m : cit->second.methods) {
                if (m.name == qname.substr(dot + 1)) {
                    fn = &m;
                    break;
                }
            }
        }
        if (fn == nullptr) return nullptr;
        if (arm.has_value()) return *arm < fn->overloads.size() ? &fn->overloads[*arm] : nullptr;
        return fn;
    }

    // The current summary of `key`: this module's fixpoint value, or the interface's.
    StoreSummary summary_of(const std::string& key) {
        auto it = facts_.find(key);
        if (it != facts_.end()) return it->second.value;
        ResolvedFunction* rf = find_function(key);
        if (rf == nullptr) return StoreSummary{};  // top
        return rf->store_effects;
    }

    // ---- what releasing / calling back into a value may store ----

    // Every class in `ci`'s chain, `ci` first; false when a base is unknown.
    bool class_chain(const ClassInterface& ci, std::vector<const ClassInterface*>& out) const {
        std::vector<const ClassInterface*> pending{&ci};
        std::set<const ClassInterface*> seen;
        while (!pending.empty()) {
            const ClassInterface* c = pending.back();
            pending.pop_back();
            if (!seen.insert(c).second) continue;
            out.push_back(c);
            for (const natpy::sema::ResolvedBase& b : c->bases) {
                const ClassInterface* bci = find_class(b.id);
                if (bci == nullptr) {
                    if (is_builtin_named(b.id, "object")) continue;
                    return false;
                }
                pending.push_back(bci);
            }
        }
        return true;
    }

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
        // A native C++ type (`cython.*`): a scalar, a pointer, or a libcpp container of its arguments.
        if (id.module.rfind("cython", 0) == 0) {
            for (const TypeId& a : id.args) type_effect(a, reach == Reach::Methods ? Reach::Dunders : reach, e, seen);
            return;
        }
        if (is_builtin_container(id)) {
            for (const TypeId& a : id.args) type_effect(a, reach == Reach::Methods ? Reach::Dunders : reach, e, seen);
            return;
        }
        if (id.name == "Callable" || is_builtin_named(id, "object")) {
            if (!e.top) e.why = "type " + id.name;
            e.top = true;
            return;
        }
        const ClassInterface* ci = find_class(id);
        if (ci == nullptr) {
            if (!e.top) e.why = "unknown type " + id.module + "::" + id.name;
            e.top = true;
            return;
        }
        if (ci->enum_kind != natpy::sema::EnumKind::None) return;
        std::string key = ci->id.module + "::" + ci->name + "#" + std::to_string(static_cast<int>(reach));
        for (const TypeId& a : id.args) key += "," + natpy::sema::canonical_type_id(a);
        if (!seen.insert(key).second) return;
        const bool sealed = ci->is_final || ci->is_value_type;
        if (!sealed || ci->is_interface || ci->is_protocol) {
            if (!e.top) e.why = "open class " + ci->id.module + "::" + ci->name;
            e.top = true;
            return;
        }
        std::vector<const ClassInterface*> chain;
        if (!class_chain(*ci, chain)) {
            e.mark_top("L279");
            return;
        }
        for (const ClassInterface* c : chain) {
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
                const bool ctor = m.name == "__init__" || m.name == "__new__" || m.name == "__init_subclass__" ||
                                  m.name == "__post_init__";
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
                type_effect(f.type.id, reach == Reach::Methods ? Reach::Dunders : reach, e, seen);
            }
        }
        // A generic class's storage holds its type arguments.
        for (const TypeId& a : id.args) type_effect(a, reach == Reach::Methods ? Reach::Dunders : reach, e, seen);
    }
    // A class's own `__emit_cpp__` block releases nothing a NatPy program can observe only when every declaration in
    // it is a data member of a native scalar or a raw pointer (`MIX_Mixer* _mixer = nullptr;`), between access
    // specifiers: a raw pointer owns nothing, a scalar holds no handle. Anything else -- a container or template
    // (`std::vector<Box>` may hold a value type with a handle inside), an alias, a method body, a destructor -- may
    // release anything. A whitelist, not a blacklist of names: a member can hold a reference under any spelling.
    static bool inert_class_glue(const ClassInterface& c) {
        static const std::set<std::string> scalars = {
            "bool",     "char",     "short",    "int",      "long",      "unsigned", "signed",   "float",
            "double",   "size_t",   "ptrdiff_t", "int8_t",  "int16_t",   "int32_t",  "int64_t",  "uint8_t",
            "uint16_t", "uint32_t", "uint64_t", "intptr_t", "uintptr_t", "std::size_t", "std::int64_t",
            "std::uint64_t", "std::int32_t", "std::uint32_t", "std::uint8_t", "std::intptr_t", "std::uintptr_t"};
        for (std::string text : c.emit_cpp) {
            for (const char* access : {"public:", "private:", "protected:"}) {
                for (std::string::size_type at = text.find(access); at != std::string::npos; at = text.find(access)) {
                    text.replace(at, std::string(access).size(), ";");
                }
            }
            std::string::size_type start = 0;
            while (start <= text.size()) {
                std::string::size_type end = text.find(';', start);
                std::string decl = text.substr(start, end == std::string::npos ? std::string::npos : end - start);
                start = end == std::string::npos ? text.size() + 1 : end + 1;
                // Drop an initializer: `= nullptr`, `= 0`, `{}`.
                if (std::string::size_type eq = decl.find('='); eq != std::string::npos) {
                    std::string init = decl.substr(eq + 1);
                    if (init.find_first_of("(){}<>") != std::string::npos) return false;
                    decl = decl.substr(0, eq);
                }
                if (decl.find_first_of("(){}<>[]~#&") != std::string::npos) return false;
                // Tokens: [static] [const] <type words...> [*...] <name>
                std::vector<std::string> words;
                std::string word;
                bool pointer = false;
                for (char ch : decl) {
                    if (ch == '*') {
                        pointer = true;
                        if (!word.empty()) words.push_back(word), word.clear();
                    } else if (ch == ' ' || ch == '\t' || ch == '\n' || ch == '\r') {
                        if (!word.empty()) words.push_back(word), word.clear();
                    } else if (std::isalnum(static_cast<unsigned char>(ch)) || ch == '_' || ch == ':') {
                        word += ch;
                    } else {
                        return false;
                    }
                }
                if (!word.empty()) words.push_back(word);
                if (words.empty()) continue;  // an empty statement
                if (words.size() < 2) return false;
                if (pointer) continue;  // a raw pointer of any pointee owns nothing
                for (size_t i = 0; i + 1 < words.size(); ++i) {
                    const std::string& w = words[i];
                    if (w == "static" || w == "const" || w == "constexpr" || w == "mutable" || w == "volatile" ||
                        w == "inline") {
                        continue;
                    }
                    if (scalars.count(w) == 0) return false;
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
        if (n.kind == TypedNodeKind::Keyword && n.children.size() == 1) {
            callbacks_of_node(n.children[0], e);
            return;
        }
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
        if (!n.type.has_value()) {
            e.mark_top("L345");
            return;
        }
        std::set<std::string> seen;
        type_effect(n.type->id, Reach::Methods, e, seen);
    }
    void type_args_callbacks(const std::optional<ResolvedType>& t, Eff& e) {
        if (!t.has_value() || t->is_native_cpp) return;
        if (t->is_type_param || t->is_generator || is_builtin_container(t->id) || t->id.name == "Callable" ||
            is_builtin_named(t->id, "object")) {
            callbacks_of(t, e);
            return;
        }
        // A class that may be subclassed may have its glue's own dunders overridden.
        const ClassInterface* ci = find_class(t->id);
        if (ci == nullptr || !(ci->is_final || ci->is_value_type)) {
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
        return n.ast != nullptr ? n.ast->string_field("id").value_or("") : "";
    }
    static std::string ctx_of(const TypedNode& n) {
        if (n.ast == nullptr) return "Load";
        const AstNode* ctx = n.ast->child("ctx");
        return ctx != nullptr ? ctx->kind() : "Load";
    }
    static std::string func_name(const TypedNode& call) {
        const AstNode* f = call.ast != nullptr ? call.ast->child("func") : nullptr;
        if (f != nullptr && f->kind() == "Name") return f->string_field("id").value_or("");
        return "";
    }
    // `self` of a method whose class may be subclassed: its dynamic class is the caller's to name.
    bool open_self(const TypedNode& n) const { return is_self(n) && !owner_sealed_; }
    bool owner_sealed_ = false;
    bool is_self(const TypedNode& n) const {
        return n.kind == TypedNodeKind::Name && !receiver_.empty() && name_of(n) == receiver_;
    }
    static bool is_super_call(const TypedNode& n) {
        return n.kind == TypedNodeKind::Call && func_name(n) == "super" && n.children.empty();
    }

    // The module variable a Name reads, "<module>::<name>", or "".
    // A class variable's or class-body value's cell (TypedAnnotations::class_attr_cell): process-wide storage like a
    // module variable, keyed the same way. Only a ClassVar's is ever stored (`C.x = v`).
    static std::string class_attr_key(const TypedNode& n) {
        if (n.kind != TypedNodeKind::Attribute || n.annotations.class_attr_cell.empty()) return "";
        return n.annotations.class_attr_cell_module + "::" + n.annotations.class_attr_cell;
    }

    std::string global_key(const TypedNode& n) const {
        if (n.kind != TypedNodeKind::Name) return "";
        std::string id = name_of(n);
        if (id.empty() || (frame_names_.count(id) != 0 && global_names_.count(id) == 0)) return "";
        auto mit = interfaces_.find(module_);
        if (mit == interfaces_.end()) return "";
        if (mit->second.variables.count(id) != 0) return module_ + "::" + id;
        auto sit = mit->second.symbol_table.find(id);
        if (sit != mit->second.symbol_table.end()) {
            auto other = interfaces_.find(sit->second.module);
            if (other != interfaces_.end() && other->second.variables.count(sit->second.name) != 0) {
                return sit->second.module + "::" + sit->second.name;
            }
        }
        return "";
    }

    // The receiver operand of `site` (an operator's reflected form dispatches on its right operand).
    const TypedNode* receiver_of(const TypedNode& site) const {
        if (site.children.empty()) return nullptr;
        if (site.kind == TypedNodeKind::Call) {
            const natpy::ir::TypedAnnotations& a = site.annotations;
            if (!(a.call_binding.has_value() && a.call_binding->has_receiver)) return nullptr;
        }
        if (site.annotations.dunder_reflected && site.children.size() > 1) return &site.children[1];
        return &site.children[0];
    }

    void callee_into(const CalleeRef& c, std::optional<size_t> selected_overload, Mode mode, Eff& e,
                     const TypedNode* site = nullptr) {
        switch (c.kind) {
        case CalleeRef::Kind::TrivialCtor:
            return;
        case CalleeRef::Kind::SynthesizedDataclassCtor: {
            // The field defaults it evaluates; the stores initialize the fresh object.
            std::string::size_type sep = c.key.find("::");
            const ClassInterface* ci =
                sep == std::string::npos ? nullptr : find_class(c.key.substr(0, sep), c.key.substr(sep + 2));
            if (ci == nullptr) {
                e.mark_top("L427");
                return;
            }
            std::vector<const ClassInterface*> chain;
            if (!class_chain(*ci, chain)) {
                e.mark_top("L432");
                return;
            }
            for (const ClassInterface* k : chain) {
                for (const ResolvedFunction& m : k->methods) {
                    if (m.name == "__post_init__") e.deps.insert({k->id.module + "::" + k->name + ".__post_init__", Mode::Ctor});
                }
                for (const natpy::sema::ResolvedField& f : k->fields) {
                    if (f.has_default_factory || (f.has_default && f.default_expr != nullptr &&
                                                  f.default_expr->kind() != "Constant")) {
                        default_into(k->id.module, f.has_default_factory ? f.default_factory : f.default_expr, e);
                    }
                }
            }
            return;
        }
        case CalleeRef::Kind::LocalClosure:
            e.mark_top("L449");
            return;
        case CalleeRef::Kind::Function:
            break;
        }
        if (!c.exact) {
            // A virtual slot: any override, in any importing module, may run -- unless the receiver is this
            // method's own `self`, whose class the caller's call site names (type_callbacks resolves it there).
            const TypedNode* recv = site != nullptr ? receiver_of(*site) : nullptr;
            if (recv != nullptr && is_self(*recv)) {
                e.receiver_callbacks = true;
            } else {
                e.mark_top("L461");
            }
            return;
        }
        std::string key = c.key;
        ResolvedFunction* rf = find_function(key);
        if (rf == nullptr) {
            e.mark_top("L468");
            return;
        }
        if (!rf->overloads.empty()) {
            if (!selected_overload.has_value()) {
                e.mark_top("L473");
                return;
            }
            key += "#" + std::to_string(*selected_overload);
        }
        for (const natpy::sema::ResolvedParam& p : rf->params) {
            if (p.has_default && p.default_expr != nullptr) default_into(key.substr(0, key.find("::")), p.default_expr, e);
        }
        e.deps.insert({key, mode});
        if (site != nullptr) {
            // The callee releases its owning copy of each argument when it returns.
            const TypedNode* recv = receiver_of(*site);
            for (const TypedNode& ch : site->children) {
                if (&ch == recv) continue;
                const TypedNode& arg = ch.kind == TypedNodeKind::Keyword && ch.children.size() == 1 ? ch.children[0] : ch;
                if (!lent(*site, arg, *rf)) release_of(arg.type, e);
            }
        }
        if (site != nullptr && !e.top) {
            // Resolve the callee's callbacks against the types this site binds.
            std::pair<bool, bool> cb = callee_callbacks(key);
            if (cb.first) {
                // The types the callee's generic code is instantiated with: the arguments', and the receiver's and
                // the result's type arguments (the receiver class's own methods are its own summaries).
                const TypedNode* recv = receiver_of(*site);
                for (const TypedNode& ch : site->children) {
                    if (&ch == recv && !open_self(ch)) {
                        type_args_callbacks(ch.type, e);
                    } else {
                        callbacks_of_node(ch, e);
                    }
                }
                type_args_callbacks(site->type, e);
            }
            if (cb.second) {
                const TypedNode* recv = receiver_of(*site);
                if (recv == nullptr) {
                    e.mark_top("L492");
                } else {
                    methods_of_node(*recv, e);
                }
            }
        }
    }

    // Whether `arg` goes into a borrowed parameter of `rf` (S5.5, Phase 4), which holds no reference to release.
    static bool lent(const TypedNode& call, const TypedNode& arg, const ResolvedFunction& rf) {
        if (!call.annotations.call_binding.has_value() || !rf.overloads.empty() || arg.ast == nullptr) return false;
        const auto& slots = call.annotations.call_binding->args_in_param_order;
        for (size_t i = 0; i < slots.size() && i < rf.params.size(); ++i) {
            if (slots[i] == arg.ast) return rf.params[i].ownership == natpy::sema::ParamOwnership::Borrowed;
        }
        return false;
    }

    // A compound default value evaluated at the call (`def f(x=make())`, a dataclass `default_factory`).
    void default_into(const std::string& module, const AstNode* expr, Eff& e) {
        if (expr == nullptr) return;
        std::string k = expr->kind();
        if (k == "Constant" || k == "Name" || k == "Attribute" ||
            (k == "UnaryOp" && expr->child("operand") != nullptr && expr->child("operand")->kind() == "Constant")) {
            return;
        }
        if (module != module_ || current_typed_ == nullptr) {
            e.mark_top("L509");  // another module's default: its typed tree is not here
            return;
        }
        auto it = current_typed_->default_values.find(expr);
        if (it == current_typed_->default_values.end()) {
            e.mark_top("L514");
            return;
        }
        std::string saved_receiver = receiver_;
        receiver_.clear();
        e.merge(walk_value(it->second.value));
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
        bool has_receiver = a.call_binding.has_value() && a.call_binding->has_receiver && !call.children.empty();
        if (has_receiver && (is_self(call.children[0]) || is_super_call(call.children[0]))) return Mode::Self;
        if (!has_receiver && a.callee.has_value() && a.callee->kind == CalleeRef::Kind::Function) {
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
        if (&n != raised_ && !(n.type.has_value() && n.type->is_generator && a.callee.has_value() && a.callee->exact &&
                                 a.callee->kind == CalleeRef::Kind::Function)) {
            release_of(n.type, e);
        }
        if (a.is_range_ctor_call || a.is_slice_ctor_call || a.is_list_from_range_call || a.cython_native_call ||
            a.is_typing_cast) {
            return e;
        }
        if (fname == "isinstance" || fname == "issubclass" || fname == "id" || fname == "type" ||
            fname == "callable" || fname == "super" || fname == "__emit_cpp__") {
            if (!a.callee_name_rebound && (!a.callee.has_value() || a.callee->key == "builtins::" + fname)) return e;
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
        if (!fname.empty() && builtin_callee && !a.callee_name_rebound && !a.callee_narrowed_from.has_value() &&
            builtin_intrinsic(n, fname, e)) {
            return e;
        }
        if (a.callee.has_value()) {
            callee_into(*a.callee, a.selected_overload, call_mode(n), e, &n);
            return e;
        }
        if (a.callee_qualified_name.has_value()) {
            callee_into(CalleeRef{CalleeRef::Kind::Function, *a.callee_qualified_name, true}, a.selected_overload,
                        Mode::Full, e, &n);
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
        ResolvedFunction* rf = find_function(key);
        if (rf == nullptr) return {true, true};
        return {rf->store_effects.type_callbacks, rf->store_effects.receiver_callbacks};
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
            if (n.children.size() == 1 && n.children[0].type.has_value() && !n.children[0].type->is_type_param &&
                (is_builtin_container(n.children[0].type->id) || is_inert_builtin(n.children[0].type->id))) {
                return true;
            }
            if (n.children.size() == 1 && !open_self(n.children[0])) {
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

    void closure_into(TypedNode& body, Eff& e) {
        if (closures_walking_.count(&body) != 0) return;  // recursion: the outer walk covers it
        closures_walking_.insert(&body);
        std::set<std::string> saved_globals = global_names_;
        if (auto g = closure_globals_.find(&body); g != closure_globals_.end()) global_names_ = g->second;
        e.merge(walk_value(body));
        global_names_ = std::move(saved_globals);
        closures_walking_.erase(&body);
    }
    std::map<const TypedNode*, std::set<std::string>> closure_globals_;

    // A store into `target`. `value_effect` is for the pin decisions of an assignment whose target's receiver is
    // evaluated before its value (store-effects.md §3).
    void store_into(TypedNode& target, Eff& e) {
        switch (target.kind) {
        case TypedNodeKind::Name: {
            std::string id = name_of(target);
            if (global_names_.count(id) != 0) e.globals.insert(module_ + "::" + id);
            release_of(target.type, e);
            return;
        }
        case TypedNodeKind::Attribute: {
            for (TypedNode& c : target.children) e.merge(walk(c));
            if (std::string key = class_attr_key(target); !key.empty()) {
                e.globals.insert(key);
                release_of(target.type, e);
                return;
            }
            if (target.annotations.field_access) {
                std::string attr = target.ast != nullptr ? target.ast->string_field("attr").value_or("") : "";
                if (!target.children.empty() && is_self(target.children[0])) {
                    e.self_fields.insert(attr);
                } else {
                    e.fields.insert(attr);
                }
                if (!target.children.empty()) pin(target.children[0], Eff{});  // read after the value, for the store alone
                release_of(target.type, e);
                return;
            }
            if (target.annotations.callee.has_value()) {
                Mode m = !target.children.empty() && is_self(target.children[0]) ? Mode::Self : Mode::Full;
                callee_into(*target.annotations.callee, std::nullopt, m, e, &target);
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
            if (!target.children.empty()) {
                e.merge(walk(target.children[0]));
                pin(target.children[0], key);
            }
            e.merge(key);
            // A number stored into a byte sequence or an array at an int index: it replaces a number.
            if (number_store(target)) return;
            if (target.annotations.callee.has_value() && !target.children.empty() &&
                !(target.children[0].type.has_value() && is_builtin_container(target.children[0].type->id))) {
                callee_into(*target.annotations.callee, target.annotations.selected_overload, Mode::Full, e, &target);
            } else {
                // A builtin store hashes / compares its key and releases the old value.
                if (!target.children.empty()) callbacks_of_node(target.children[0], e);
            }
            return;
        }
        case TypedNodeKind::TupleExpr:
        case TypedNodeKind::ListExpr:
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
        if (id.module != "array" || id.name != "array") return false;
        auto mit = interfaces_.find("array");
        return mit != interfaces_.end() && (mit->second.from_stdlib || trusted_glue_);
    }
    static bool int_key(const TypedNode& k) {
        if (!k.type.has_value() || k.type->nullable) return false;
        if (k.type->is_native_cpp) {
            const natpy::sema::NativeTypeInfo* info = natpy::sema::find_native_type(k.type->id.module, k.type->id.name);
            return info != nullptr && !info->is_pointer && !info->is_libcpp_container && !info->is_libcpp_iterator &&
                   !info->is_function && info->cpp_type != "void";
        }
        return is_builtin_named(k.type->id, "int") || is_builtin_named(k.type->id, "bool");
    }
    // `x[k]` (a load) of a list, tuple, str, bytes, bytearray or the stdlib's array at an int index or a slice.
    bool sequence_read(const TypedNode& n) const {
        if (n.children.size() < 2 || !n.children[0].type.has_value() || ctx_of(n) != "Load") return false;
        const ResolvedType& b = *n.children[0].type;
        if (b.is_type_param || b.is_native_cpp || b.nullable || b.is_generator) return false;
        const TypeId& id = b.id;
        const bool seq = is_builtin_named(id, "list") || is_builtin_named(id, "tuple") ||
                         is_builtin_named(id, "_VarTuple") || is_builtin_named(id, "str") ||
                         is_builtin_named(id, "bytes") || is_builtin_named(id, "bytearray") || stdlib_array(id);
        const TypedNode& k = n.children[1];
        return seq && (k.kind == TypedNodeKind::SliceExpr || int_key(k));
    }
    // `m[k]` (a load) of an exact `dict` or `OrderedDict` (not a `defaultdict`, whose miss calls its factory).
    bool mapping_read(const TypedNode& n) const {
        return n.children.size() >= 2 && ctx_of(n) == "Load" && exact_dict(n.children[0].type);
    }
    static bool exact_dict(const std::optional<ResolvedType>& t) {
        if (!t.has_value()) return false;
        const ResolvedType& b = *t;
        if (b.is_type_param || b.is_native_cpp || b.nullable || b.id.args.size() != 2) return false;
        const bool dict = is_builtin_named(b.id, "dict") ||
                          (b.id.name == "OrderedDict" && (b.id.module == "collections" || is_builtin_named(b.id, "OrderedDict")));
        return dict;
    }
    // A method of an exact `dict` that only reads it: `get` hashes and compares the key and gives a copy of a value the
    // dict holds, or the default; `keys()` & co. give an iterator that has read nothing yet.
    bool dict_read_call(const TypedNode& call, Eff& e) {
        if (!call.annotations.callee.has_value() || call.children.empty() || !exact_dict(call.children[0].type)) return false;
        const std::string& key = call.annotations.callee->key;
        if (key == "builtins::dict.keys" || key == "builtins::dict.values" || key == "builtins::dict.items") return true;
        if (key != "builtins::dict._natpy_get" && key != "builtins::dict._natpy_get_or") return false;
        std::set<std::string> seen;
        type_effect(call.children[0].type->id.args[0], Reach::Dunders, e, seen);
        for (size_t i = 1; i < call.children.size(); ++i) release_of(call.children[i].type, e);
        return true;
    }
    // `x[k] = v` of a bytearray or the stdlib's array at an int index: one number replaces another.
    bool number_store(const TypedNode& target) const {
        if (target.children.size() < 2 || !target.children[0].type.has_value()) return false;
        const ResolvedType& b = *target.children[0].type;
        if (b.is_type_param || b.is_native_cpp || b.nullable) return false;
        return (is_builtin_named(b.id, "bytearray") || stdlib_array(b.id)) && int_key(target.children[1]);
    }

    // ---- pin candidates ----

    static bool ref_like(const std::optional<ResolvedType>& t) {
        if (!t.has_value() || t->is_native_cpp || t->is_none_marker) return false;
        return t->category == TypeCategory::Reference || t->category == TypeCategory::Interface;
    }
    // A `@value_type` struct: passed by const reference, so it is held like a handle.
    bool value_struct(const std::optional<ResolvedType>& t) const {
        if (!t.has_value() || t->is_native_cpp || t->category != TypeCategory::Value || t->is_type_param) return false;
        if (t->id.module.empty() || t->id.module == "builtins") return t->id.name == "tuple";
        const ClassInterface* ci = find_class(t->id);
        return ci != nullptr && ci->enum_kind == natpy::sema::EnumKind::None;
    }
    // `x.f` of a `T | None` field, narrowed to `T` and nothing more.
    static bool narrowed_field_read(const TypedNode& n) {
        return n.kind == TypedNodeKind::Attribute && n.annotations.field_access && n.annotations.narrowed_from.has_value() &&
               n.annotations.narrowed_from->category == TypeCategory::Reference && !n.annotations.narrowed_from->is_type_param &&
               n.annotations.narrowing.steps().size() == 1 &&
               n.annotations.narrowing.steps()[0].kind == natpy::ir::ConversionKind::Unwrap && ctx_of(n) == "Load" &&
               !n.children.empty();
    }
    static bool plain_field_read(const TypedNode& n) {
        return n.kind == TypedNodeKind::Attribute && n.annotations.field_access && !n.annotations.narrowed_from &&
               ctx_of(n) == "Load" && !n.children.empty();
    }

    // The read `held` evaluates to a value that lives in a field or a module variable, not in a handle of its own:
    // the node to pin (the outermost handle-typed read), the field names it was read through, its global root.
    bool candidate(TypedNode& held, PinCandidate& out) {
        TypedNode* n = &held;
        if (n->kind == TypedNodeKind::Keyword && n->children.size() == 1) n = &n->children[0];
        if (n->annotations.conversions.has(natpy::ir::ConversionKind::Unbox)) return false;
        // A value struct read out of a handle: the handle below it is what must stay alive.
        while (plain_field_read(*n) && value_struct(n->type)) n = &n->children[0];
        if (std::string key = class_attr_key(*n); !key.empty()) {
            if (ctx_of(*n) != "Load" || !ref_like(n->type)) return false;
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
        if (a.callee.has_value() || a.callee_qualified_name.has_value() || call.ast == nullptr) return;
        const AstNode* func = call.ast->child("func");
        if (func == nullptr) return;
        PinCandidate c;
        c.node = &call;
        c.callee = true;
        c.effect = effect;
        if (func->kind() == "Attribute") {
            const bool has_receiver = a.call_binding.has_value() && a.call_binding->has_receiver;
            if (!has_receiver || call.children.empty() || a.attr_dunder_call) return;
            c.chain.insert(func->string_field("attr").value_or(""));
            TypedNode* base = &call.children[0];
            while (plain_field_read(*base)) {
                c.chain.insert(base->ast->string_field("attr").value_or(""));
                base = &base->children[0];
            }
            if (base->kind == TypedNodeKind::Name && !base->annotations.narrowed_from.has_value()) {
                c.global = global_key(*base);
            }
        } else if (func->kind() == "Name") {
            std::string id = func->string_field("id").value_or("");
            if (id.empty() || closures_.count(id) != 0 ||
                (frame_names_.count(id) != 0 && global_names_.count(id) == 0)) {
                return;
            }
            auto mit = interfaces_.find(module_);
            if (mit == interfaces_.end()) return;
            if (mit->second.variables.count(id) != 0) {
                c.global = module_ + "::" + id;
            } else if (auto sit = mit->second.symbol_table.find(id); sit != mit->second.symbol_table.end()) {
                auto other = interfaces_.find(sit->second.module);
                if (other == interfaces_.end() || other->second.variables.count(sit->second.name) == 0) return;
                c.global = sit->second.module + "::" + sit->second.name;
            } else {
                return;
            }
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
        for (size_t i = 0; i < n.annotations.compare_pairs.size() && i + 1 < n.children.size(); ++i) {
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
                    if (c.type.has_value() && c.kind != TypedNodeKind::Block) truth_into(c.type, e);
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
            e = walk_children(n);
            std::string target;
            if (n.ast != nullptr) {
                if (const AstNode* t = n.ast->child("target")) target = t->string_field("id").value_or("");
            }
            if (global_names_.count(target) != 0) e.globals.insert(module_ + "::" + target);
            release_of(n.type, e);
            return e;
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
                if (const ClassInterface* ci = find_class(module_, owner_class_)) {
                    for (const natpy::sema::ResolvedField& f : ci->fields) e.self_fields.insert(f.name);
                }
            } else {
                e.mark_top("L880");
            }
            return walk_children_held(n, e);
        case TypedNodeKind::FunctionDef:
            // Creating a closure evaluates its defaults; the body runs when it is called.
            e = walk_children(n, 1);
            if (!n.children.empty()) {
                std::set<std::string> globals;
                if (a.closure.has_value()) {
                    globals = a.closure->global_names;
                    std::set<std::string> captured(a.closure->captured_names.begin(), a.closure->captured_names.end());
                    capture_release(n.children[0], captured, e);
                }
                closure_globals_[&n.children[0]] = globals;
                nested_body(n.children[0], &globals);
            }
            return e;
        case TypedNodeKind::Lambda: {
            e = walk_children(n, 1);
            // The closure object releases its captures when it goes.
            if (a.closure.has_value() && !n.children.empty()) {
                std::set<std::string> captured(a.closure->captured_names.begin(), a.closure->captured_names.end());
                capture_release(n.children[0], captured, e);
            }
            // Its own body is a function of its own: pin decisions inside it, with its own frame.
            if (!n.children.empty()) nested_body(n.children[0], nullptr);
            return e;
        }
        case TypedNodeKind::ClassDef:
            return e;
        case TypedNodeKind::Assign:
        case TypedNodeKind::AnnAssign:
            return walk_assign(n);
        case TypedNodeKind::AugAssign:
            return walk_aug_assign(n);
        case TypedNodeKind::For: {
            if (n.children.size() < 3) {
                e = walk_children(n);
                e.mark_top("L918");
                return e;
            }
            e.merge(walk(n.children[0]));
            iteration_into(n.children[0], e);
            store_into(n.children[1], e);
            e.merge(walk_children(n, 2));
            return e;
        }
        case TypedNodeKind::Try:
            e = walk_children(n);
            for (const TypedNode& c : n.children) {
                if (c.kind == TypedNodeKind::Block && c.type.has_value()) release_of(c.type, e);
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
            if (a.callee.has_value() && !a.field_access) {
                Mode m = !n.children.empty() && is_self(n.children[0]) ? Mode::Self : Mode::Full;
                callee_into(*a.callee, std::nullopt, m, own, &n);
                release_of(n.type, own);
            } else if (!(a.field_access || !a.class_attr_cell.empty() || a.bound_method_value ||
                         a.static_method_value || a.enum_member_access ||
                         a.enum_members_dict_access || a.class_constant_access || a.class_type_alias_access ||
                         a.erased_enum_identity_read || a.direct_function_name || a.decorator_metadata_attr ||
                         a.exception_args_access)) {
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
                if (a.callee.has_value() && !a.percent_format) {
                    Mode m = !n.children.empty() && is_self(n.children[0]) ? Mode::Self : Mode::Full;
                    callee_into(*a.callee, a.selected_overload, m, own, &n);
                } else {
                    for (const TypedNode& c : n.children) callbacks_of_node(c, own);
                }
            } else if (n.kind == TypedNodeKind::UnaryOp && n.ast != nullptr && n.ast->child("op") != nullptr &&
                       n.ast->child("op")->kind() == "Not" && !n.children.empty()) {
                truth_into(n.children[0].type, own);
            }
            release_of(n.type, own);
            return walk_children_held(n, own);
        }
        case TypedNodeKind::Compare: {
            Eff own;
            if (a.resolved_dunder.has_value() && a.callee.has_value()) {
                callee_into(*a.callee, a.selected_overload, Mode::Full, own, &n);
            } else {
                // `==`, `in`, ordering of anything but numbers and strings may dispatch to a dunder.
                const std::vector<natpy::frontend::AstValue>* ops = n.ast != nullptr ? &n.ast->list("ops") : nullptr;
                // `is` compares two pointers.
                if (ops != nullptr && !ops->empty() && std::all_of(ops->begin(), ops->end(), [](const natpy::frontend::AstValue& op) {
                        return op.is_node() && (op.as_node().kind() == "Is" || op.as_node().kind() == "IsNot");
                    })) {
                    return walk_children_held(n, own);
                }
                const bool lookup = ops != nullptr && ops->size() == 1 && (*ops)[0].is_node() &&
                                    ((*ops)[0].as_node().kind() == "In" || (*ops)[0].as_node().kind() == "NotIn") &&
                                    n.children.size() == 2 && exact_dict(n.children[1].type);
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
            }
            return walk_children_held(n, own);
        }
        case TypedNodeKind::Subscript: {
            Eff own;
            const std::optional<ResolvedType> base = n.children.empty() ? std::nullopt : n.children[0].type;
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
            bool builtin_base = base.has_value() && !base->is_type_param &&
                                (is_builtin_container(base->id) || is_inert_builtin(base->id));
            if (a.callee.has_value() && !builtin_base) {
                callee_into(*a.callee, a.selected_overload, Mode::Full, own, &n);
            } else if (base.has_value() && base->id.name != "list" && base->id.name != "tuple" &&
                       base->id.name != "_VarTuple" && !is_inert_builtin(base->id)) {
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
        case TypedNodeKind::Keyword:
            return walk_children(n);
        case TypedNodeKind::ListComp:
        case TypedNodeKind::SetComp:
        case TypedNodeKind::DictComp: {
            // The targets name the comprehension's own variables, except in its first iterable.
            if (!n.children.empty()) e = walk(n.children[0]);
            const std::set<std::string> outer = frame_names_;
            if (n.ast != nullptr) {
                for (const natpy::frontend::AstValue& gen : n.ast->list("generators")) {
                    const AstNode* target = gen.is_node() ? gen.as_node().child("target") : nullptr;
                    if (target != nullptr) collect_ast_bindings(*target, frame_names_);
                }
            }
            e.merge(walk_children(n, 1));
            frame_names_ = outer;
            // Each clause's iterable, then its target; a set/dict hashes its keys.
            if (!n.children.empty()) iteration_into(n.children[0], e);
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
            if (n.kind == TypedNodeKind::Other && n.ast != nullptr) {
                const std::string& k = n.ast->kind();
                if (k == "Global" || k == "Nonlocal" || k == "Import" || k == "ImportFrom" || k == "Pass" ||
                    k == "TypeAlias") {
                    return e;
                }
            }
            e.mark_top("L1057");
            return e;
        }
    }

    void truth_into(const std::optional<ResolvedType>& t, Eff& e) {
        if (!t.has_value() || t->is_native_cpp || is_inert_builtin(t->id) || is_builtin_container(t->id)) return;
        named_dunders(t, {"__bool__", "__len__"}, e);
    }

    // The runtime calls exactly these dunders of a value of type `t` (`len(x)`: `__len__`; a truth test: `__bool__`
    // or `__len__`): a sealed class runs its own (inherited) ones, or none; anything that may be subclassed may run
    // an override.
    void named_dunders(const std::optional<ResolvedType>& t, std::initializer_list<const char*> names, Eff& e) {
        if (!t.has_value() || t->is_native_cpp || is_inert_builtin(t->id)) return;
        if (t->is_type_param || is_builtin_container(t->id) || t->is_generator) {
            callbacks_of(t, e);
            return;
        }
        const ClassInterface* ci = find_class(t->id);
        if (ci == nullptr || !(ci->is_final || ci->is_value_type) || ci->is_interface || ci->is_protocol) {
            callbacks_of(t, e);
            return;
        }
        if (ci->enum_kind != natpy::sema::EnumKind::None) return;
        std::vector<const ClassInterface*> chain;
        if (!class_chain(*ci, chain)) {
            e.mark_top("named-dunders");
            return;
        }
        for (const char* name : names) {
            for (const ClassInterface* c : chain) {
                const ResolvedFunction* found = nullptr;
                for (const ResolvedFunction& m : c->methods) {
                    if (m.name == name) found = &m;
                }
                if (found == nullptr) continue;
                std::string mkey = c->id.module + "::" + c->name + "." + found->name;
                if (found->overloads.empty()) {
                    e.deps.insert({mkey, Mode::Full});
                } else {
                    for (size_t i = 0; i < found->overloads.size(); ++i) {
                        e.deps.insert({mkey + "#" + std::to_string(i), Mode::Full});
                    }
                }
                break;  // the most derived one runs
            }
        }
    }

    // Iterating `iter`: a builtin container or string runs nothing; anything else runs its iteration dunders.
    void iteration_into(const TypedNode& iter, Eff& e) {
        const natpy::ir::TypedAnnotations& a = iter.annotations;
        if (a.is_range_ctor_call) return;
        const std::optional<ResolvedType>& t = iter.type;
        if (t.has_value() && t->is_generator) {
            if (iter.kind == TypedNodeKind::Call && a.callee.has_value() && a.callee->exact &&
                a.callee->kind == CalleeRef::Kind::Function) {
                return;  // the call's own effect is the generator body's (call_own)
            }
            e.mark_top("L1080");
            return;
        }
        if (t.has_value() && !t->is_type_param && !a.iteration_element_type.has_value() &&
            (is_builtin_container(t->id) || is_inert_builtin(t->id))) {
            return;
        }
        callbacks_of(t, e);
    }

    void capture_release(const TypedNode& n, const std::set<std::string>& captured, Eff& e) {
        if (n.kind == TypedNodeKind::Name && captured.count(name_of(n)) != 0) release_of(n.type, e);
        for (const TypedNode& c : n.children) capture_release(c, captured, e);
    }

    // A nested def / lambda body: its pin decisions use its own frame, and its effects belong to its calls.
    void nested_body(TypedNode& body, const std::set<std::string>* globals) {
        if (closures_walking_.count(&body) != 0) return;
        std::set<std::string> saved_frame = frame_names_;
        std::set<std::string> saved_globals = global_names_;
        std::string saved_receiver = receiver_;
        receiver_.clear();  // a captured `self` is the closure's own copy: an owning handle
        collect_frame_names(body, frame_names_);
        if (globals != nullptr) global_names_ = *globals;
        size_t mark = pins_.size();
        (void)walk(body);
        (void)mark;
        frame_names_ = std::move(saved_frame);
        global_names_ = std::move(saved_globals);
        receiver_ = saved_receiver;
    }

    Eff walk_assign(TypedNode& n) {
        Eff e;
        if (n.children.empty()) return e;
        size_t value_index = n.children.size() - 1;
        if (n.kind == TypedNodeKind::AnnAssign && n.ast != nullptr && n.ast->child("value") == nullptr) {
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
            if (call_target && n.kind == TypedNodeKind::Assign && !target.children.empty() &&
                value_index < n.children.size()) {
                pin(target.children[0], value, &n);  // the decision lands on the statement
            }
            store_into(target, e);
        }
        return e;
    }

    Eff walk_aug_assign(TypedNode& n) {
        Eff e;
        if (n.children.size() < 2) {
            e = walk_children(n);
            e.mark_top("L1146");
            return e;
        }
        Eff value = walk(n.children[1]);
        e.merge(value);
        TypedNode& target = n.children[0];
        const natpy::ir::TypedAnnotations& a = n.annotations;
        if (a.augmented_has_inplace_dunder || a.resolved_dunder.has_value()) {
            if (a.callee.has_value()) {
                callee_into(*a.callee, a.selected_overload, Mode::Full, e, &n);
            } else {
                callbacks_of_node(target, e);
                callbacks_of_node(n.children[1], e);
            }
        }
        // The target's receiver is read before the value runs and used until the store: a global name there is
        // copied first when the value may rebind it; a field chain (`self.ui.revision += 1`) is held through an owning
        // copy only when the statement may store one of its fields, else through its raw pointer (emit_aug_assign).
        const bool has_receiver =
            (target.kind == TypedNodeKind::Attribute || target.kind == TypedNodeKind::Subscript) && !target.children.empty();
        if (target.kind == TypedNodeKind::Attribute && target.annotations.callee.has_value() &&
            !target.annotations.field_access) {
            CalleeRef setter = *target.annotations.callee;
            std::string::size_type at = setter.key.rfind(".__natpy_get_");
            if (at == std::string::npos) {
                e.mark_top("L1176");
            } else {
                setter.key.replace(at, std::string(".__natpy_get_").size(), ".__natpy_set_");
                callee_into(setter, std::nullopt, Mode::Full, e, &target);
                release_of(target.type, e);
            }
            e.merge(walk(target));
            if (has_receiver) pin(target.children[0], e);
            return e;
        }
        if (target.kind == TypedNodeKind::Subscript || target.kind == TypedNodeKind::Attribute) {
            // Read and written back.
            Eff read = walk(target);
            e.merge(read);
            if (n.children.size() > 2) e.merge(walk(n.children[2]));
        }
        Eff store;
        if (target.kind == TypedNodeKind::Subscript || target.kind == TypedNodeKind::Attribute) {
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
                std::string attr = target.ast != nullptr ? target.ast->string_field("attr").value_or("") : "";
                if (!target.children.empty() && is_self(target.children[0])) {
                    e.self_fields.insert(attr);
                } else {
                    e.fields.insert(attr);
                }
                release_of(target.type, e);
            }
            return;
        }
        if (target.annotations.callee.has_value() && !target.children.empty() &&
            !(target.children[0].type.has_value() && is_builtin_container(target.children[0].type->id))) {
            CalleeRef setter = *target.annotations.callee;
            callee_into(setter, target.annotations.selected_overload, Mode::Full, e, &target);
        } else if (!target.children.empty()) {
            callbacks_of_node(target.children[0], e);
        }
    }

    // ---- per-function setup ----

    static void collect_frame_names(const TypedNode& n, std::set<std::string>& names) {
        if (n.kind == TypedNodeKind::FunctionDef || n.kind == TypedNodeKind::Lambda) {
            if (n.kind == TypedNodeKind::FunctionDef && n.ast != nullptr) {
                names.insert(n.ast->string_field("name").value_or(""));
            }
            return;
        }
        auto bind = [&](const TypedNode& t, auto& self) -> void {
            if (t.kind == TypedNodeKind::Name && t.ast != nullptr) {
                names.insert(t.ast->string_field("id").value_or(""));
            } else if (t.kind == TypedNodeKind::TupleExpr || t.kind == TypedNodeKind::ListExpr) {
                for (const TypedNode& c : t.children) self(c, self);
            }
        };
        switch (n.kind) {  // a comprehension's targets are its own (walk_own)
        case TypedNodeKind::Assign:
        case TypedNodeKind::AnnAssign:
        case TypedNodeKind::AugAssign:
            if (!n.children.empty()) bind(n.children[0], bind);
            break;
        case TypedNodeKind::For:
            if (n.children.size() > 1) bind(n.children[1], bind);
            break;
        case TypedNodeKind::NamedExpr:
            if (n.ast != nullptr) {
                if (const AstNode* t = n.ast->child("target")) names.insert(t->string_field("id").value_or(""));
            }
            break;
        default:
            break;
        }
        // Every name the source binds in this scope (except/with targets, imports), from the AST.
        if (n.ast != nullptr && n.kind == TypedNodeKind::Block) {
            // Blocks carry no AST of their own; statements below do.
        }
        for (const TypedNode& c : n.children) collect_frame_names(c, names);
    }
    static void collect_ast_bindings(const AstNode& n, std::set<std::string>& names) {
        const std::string& k = n.kind();
        if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef") {
            names.insert(n.string_field("name").value_or(""));
            return;
        }
        if (k == "Lambda") return;
        if (k == "Name") {
            const AstNode* ctx = n.child("ctx");
            if (ctx != nullptr && ctx->kind() != "Load") names.insert(n.string_field("id").value_or(""));
            return;
        }
        if (k == "ExceptHandler") {
            if (std::optional<std::string> name = n.string_field("name")) names.insert(*name);
        }
        if (k == "alias") {
            std::string bound = n.string_field("asname").value_or(n.string_field("name").value_or(""));
            names.insert(bound.substr(0, bound.find('.')));
        }
        for (const auto& [field, value] : n.fields()) {
            if (k == "comprehension" && field == "target") continue;  // the comprehension's own name
            if (value.is_node()) {
                collect_ast_bindings(value.as_node(), names);
            } else if (value.is_list()) {
                for (const natpy::frontend::AstValue& item : value.as_list()) {
                    if (item.is_node()) collect_ast_bindings(item.as_node(), names);
                }
            }
        }
    }

    static void collect_closures(TypedNode& n, std::map<std::string, TypedNode*>& bodies, std::map<std::string, int>& counts) {
        if (n.kind == TypedNodeKind::FunctionDef) {
            if (n.ast != nullptr && n.ast->list("decorator_list").empty() && !n.children.empty()) {
                bodies[n.ast->string_field("name").value_or("")] = &n.children[0];
            }
            return;
        }
        if (n.kind == TypedNodeKind::Lambda) return;
        if ((n.kind == TypedNodeKind::Assign || n.kind == TypedNodeKind::AnnAssign) && n.children.size() == 2 &&
            n.children[0].kind == TypedNodeKind::Name && n.children[1].kind == TypedNodeKind::Lambda &&
            !n.children[1].children.empty() && n.children[1].annotations.lambda_init_captures.empty()) {
            bodies[name_of(n.children[0])] = &n.children[1].children[0];
        }
        (void)counts;
        for (TypedNode& c : n.children) collect_closures(c, bodies, counts);
    }

    void begin_function(TypedFunctionBody& body, const ResolvedFunction& rf, const std::string& qname) {
        receiver_ = body.receiver_name;
        std::string::size_type dot = qname.find('.');
        owner_class_ = dot == std::string::npos ? "" : qname.substr(0, dot);
        owner_sealed_ = false;
        if (const ClassInterface* oc = owner_class_.empty() ? nullptr : find_class(module_, owner_class_)) {
            owner_sealed_ = oc->is_final || oc->is_value_type;
        }
        generic_context_ = !rf.type_params.empty();
        if (!owner_class_.empty()) {
            if (const ClassInterface* ci = find_class(module_, owner_class_); ci != nullptr && !ci->type_params.empty()) {
                generic_context_ = true;
            }
        }
        frame_names_.clear();
        for (const natpy::sema::ResolvedParam& p : rf.params) frame_names_.insert(p.name);
        if (!receiver_.empty()) frame_names_.insert(receiver_);
        collect_frame_names(body.body, frame_names_);
        for (const TypedNode& stmt : body.body.children) {
            if (stmt.ast != nullptr) collect_ast_bindings(*stmt.ast, frame_names_);
        }
        global_names_ = body.global_names;
        // A local closure bound once and called by name runs its body exactly.
        std::map<std::string, int> counts;
        for (const natpy::sema::ResolvedParam& p : rf.params) ++counts[p.name];
        closures_.clear();
        std::map<std::string, TypedNode*> bodies;
        collect_closures(body.body, bodies, counts);
        std::map<std::string, int> bindings;
        for (const TypedNode& stmt : body.body.children) {
            if (stmt.ast != nullptr) count_bindings(*stmt.ast, bindings);
        }
        for (const natpy::sema::ResolvedParam& p : rf.params) ++bindings[p.name];
        for (auto& [name, node] : bodies) {
            if (!name.empty() && bindings[name] == 1 && global_names_.count(name) == 0) closures_[name] = node;
        }
    }

    static void count_bindings(const AstNode& n, std::map<std::string, int>& counts) {
        const std::string& k = n.kind();
        if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "ClassDef") {
            ++counts[n.string_field("name").value_or("")];
            return;
        }
        if (k == "Lambda") return;
        if (k == "Name") {
            const AstNode* ctx = n.child("ctx");
            if (ctx != nullptr && ctx->kind() != "Load") ++counts[n.string_field("id").value_or("")];
            return;
        }
        if (k == "ExceptHandler") {
            if (std::optional<std::string> name = n.string_field("name")) ++counts[*name];
        }
        if (k == "Global" || k == "Nonlocal") {
            for (const natpy::frontend::AstValue& v : n.list("names")) {
                if (v.is_string()) counts[v.as_string()] += 2;
            }
        }
        for (const auto& [field, value] : n.fields()) {
            (void)field;
            if (value.is_node()) {
                count_bindings(value.as_node(), counts);
            } else if (value.is_list()) {
                for (const natpy::frontend::AstValue& item : value.as_list()) {
                    if (item.is_node()) count_bindings(item.as_node(), counts);
                }
            }
        }
    }

    // ---- field cursors (refcount-elision.md Phase 3i) ----

    static bool mentions(const AstNode& n, const std::string& name) {
        if (n.kind() == "Name" && n.string_field("id").value_or("") == name) return true;
        for (const auto& [field, value] : n.fields()) {
            (void)field;
            if (value.is_node() && mentions(value.as_node(), name)) return true;
            if (!value.is_list()) continue;
            for (const natpy::frontend::AstValue& v : value.as_list()) {
                if (v.is_node() && mentions(v.as_node(), name)) return true;
            }
        }
        return false;
    }

    static bool cursor_binding(const TypedNode& s) {
        return s.kind == TypedNodeKind::Assign && s.children.size() == 2 && s.children[0].annotations.field_cursor;
    }
    template <typename Visit>
    static void each_binding(TypedNode& n, const std::string& name, Visit visit) {
        if (cursor_binding(n) && name_of(n.children[0]) == name) visit(n);
        for (TypedNode& c : n.children) each_binding(c, name, visit);
    }

    // `chains`: the fields each cursor seen so far was read through, which a cursor read out of it needs unchanged too.
    void collect_field_cursors(TypedNode& block, std::map<std::string, std::set<std::string>>& chains) {
        for (size_t i = 0; i < block.children.size(); ++i) {
            TypedNode& s = block.children[i];
            collect_field_cursors(s, chains);
            if (!cursor_binding(s) || chains.count(name_of(s.children[0])) != 0) continue;
            const std::string name = name_of(s.children[0]);
            FieldCursor c;
            bool ok = true;
            auto bind = [&](TypedNode& binding) {
                c.targets.push_back(&binding.children[0]);
                const TypedNode* base = &binding.children[1];
                while (plain_field_read(*base)) {
                    c.chain.insert(base->ast->string_field("attr").value_or(""));
                    base = &base->children[0];
                }
                if (base->kind != TypedNodeKind::Name || !global_key(*base).empty()) ok = false;
                if (auto outer = chains.find(name_of(*base)); outer != chains.end()) {
                    c.chain.insert(outer->second.begin(), outer->second.end());
                }
            };
            bind(s);
            for (size_t j = i + 1; j < block.children.size(); ++j) each_binding(block.children[j], name, bind);
            if (!ok) continue;
            chains[name] = c.chain;
            size_t last = i;
            for (size_t j = i + 1; j < block.children.size(); ++j) {
                if (block.children[j].ast != nullptr && mentions(*block.children[j].ast, name)) last = j;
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

    void analyze_module(TypedModule& typed) {
        module_ = typed.dotted_name;
        current_typed_ = &typed;
        facts_.clear();
        pins_.clear();
        cursors_.clear();
        trusted_glue_ = config_.no_stdlib && config_.lib_name == "natpy_stdlib";
        auto mit = interfaces_.find(module_);
        if (mit == interfaces_.end()) return;
        for (auto& [cname, ci] : mit->second.classes) ci.trusted_glue = trusted_glue_;

        for (auto& [qname, body] : typed.functions) {
            std::string key = module_ + "::" + qname;
            ResolvedFunction* rf = find_function(key);
            if (rf == nullptr) continue;
            begin_function(body, *rf, qname);
            Fact fact;
            fact.local = walk(body.body);
            std::map<std::string, std::set<std::string>> chains;
            collect_field_cursors(body.body, chains);
            // An owning parameter is released when the call returns: the call site accounts for it, with the
            // argument's own (narrower) static type -- `x: object` holds whatever the caller passed.
            if (rf->is_lru_cached || rf->is_abstract) fact.local.mark_top("L1404");
            fact.value.top = false;
            facts_[key] = std::move(fact);
        }
        // Module top level (`__natpy_init_module__`): only its pin decisions matter.
        receiver_.clear();
        owner_class_.clear();
        generic_context_ = false;
        frame_names_.clear();
        global_names_.clear();
        closures_.clear();
        (void)walk(typed.top_level);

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
        for (auto& [key, fact] : facts_) {
            if (ResolvedFunction* rf = find_function(key)) rf->store_effects = fact.value;
        }

        // Pin decisions. NATPY_STORE_EFFECTS_AB=all|none overrides them for bench/run_store_effects_ab.sh only (every
        // candidate pinned: what retaining every field receiver costs; none: the code before this pass).
        const char* ab = std::getenv("NATPY_STORE_EFFECTS_AB");
        const std::string ab_mode = ab != nullptr ? ab : "";
        std::map<TypedNode*, bool> loans;  // a narrowed field read -> nothing it is held for may store the field
        for (PinCandidate& c : pins_) {
            Eff r = resolve(c.effect);
            // A virtual call through this method's own `self` (receiver_callbacks) or a generic body's operation on
            // its type parameters (type_callbacks) runs code this frame cannot name: an override, a dunder of the
            // instantiation. The caller resolves both for its summary, but the hold happens here.
            bool hit = opaque(r) || (!c.global.empty() && r.globals.count(c.global) != 0) || stores_any(r, c.chain);
            if (c.loan) {
                auto it = loans.emplace(c.node, true).first;
                it->second = it->second && !hit;
                continue;
            }
            if (ab_mode == "all") hit = true;
            if (ab_mode == "none") hit = false;
            if (!hit) continue;
            // -fno-store-effect-pins: the analysis still decided (summaries and .ntpi are unchanged), but no
            // natpy_copy is emitted. The assignment hoist is evaluation order, not a retention, and stays.
            const bool is_hoist = !c.callee && (c.node->kind == TypedNodeKind::Assign ||
                                                c.node->kind == TypedNodeKind::AnnAssign);
            if (!is_hoist && !config_.store_effect_pins) continue;
            if (c.callee) {
                c.node->annotations.pin_callee = true;
            } else if (c.node->kind == TypedNodeKind::Assign || c.node->kind == TypedNodeKind::AnnAssign) {
                c.node->annotations.assign_value_first = true;
            } else {
                c.node->annotations.pin_read = true;
            }
        }
        for (const auto& [read, lent] : loans) {
            if (lent && config_.refcount_opt) read->annotations.deref_borrow_read = true;
        }
        for (const FieldCursor& c : cursors_) {
            const Eff r = resolve(c.effect);
            if (!opaque(r) && !r.synchronizes && !stores_any(r, c.chain)) {
                for (TypedNode* t : c.targets) t->annotations.storage = natpy::ir::TypedAnnotations::Storage::Borrow;
            }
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
            if (s.top && !r.top) r.why = "call " + d.key;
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
