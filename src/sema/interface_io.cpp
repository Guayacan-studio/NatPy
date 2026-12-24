#include "interface_io.h"

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <memory>

namespace natpy::sema {

namespace {

// Bumped on any incompatible `.ntpi` layout change. NatPy does not consume
// artifacts from an earlier version of itself, so `deserialize_interface`
// requires an exact match rather than carrying a compatibility ladder.
//   4: ResolvedParam::ownership (S5.5 borrowed parameters)
//   5: ResolvedFunction::is_final (cross-module @final-method enforcement)
//   6: ResolvedField::has_default/should_hoist_default (dataclass field
//      defaults in the synthesized constructor)
//   7: serialized user-defined decorator contracts
//   8: ResolvedFunction::super_init_call (SuperInitCallShape ground truth for
//      cross-module deep-inheritance super().__init__() forwarding)
//  10: ResolvedTypeParam::constraints (constrained type parameters,
//      generics.md §6)
//  11: ClassInterface::is_protocol (structural bounds, generics.md §3)
//  12: bare Enum/IntEnum/StrEnum parameter annotations desugar to an implicit
//      enum-kind-bounded type parameter (value-vs-reference.md §7). The layout
//      is unchanged -- the marker rides in the existing ResolvedTypeParam
//      bound -- but a previously non-generic function becomes generic, so a
//      stale .ntpi would deserialize cleanly and hand codegen a non-template
//      signature.
//  13: ResolvedTypeParam::variance (generic-variance.md) -- inferred from the
//      owning class's own method/field usage (interface.cpp's
//      infer_module_type_param_variance), so it cannot be recovered from
//      anything else already on the wire and needs a real byte per type
//      parameter.
//  14: PropertyInfo::setter_value_type (asymmetric properties: a setter's
//      value type may differ from the getter's return type).
//  15: ResolvedFunction::overloads/overload_index (typing.overload
//      signatures, functions-and-calls.md §11).
//  16: ResolvedType::value_union_arms and ResolvedType::union_arms
//      (unions.md) -- an imported signature's union parameter/return/field
//      keeps its own members.
//  17: DataclassInfo::unsafe_hash and ResolvedField's `field(...)` options
//      (has_default_factory/compare/hash) -- they decide which dunders a
//      dataclass synthesizes (classes-inheritance.md §5a).
//  18: ResolvedParam::override_vtable_type (generic-variance.md §8 override
//      parameter widening) -- the base method's narrower substituted
//      parameter type at a widened override slot, needed by an importing
//      module's own S6a header emission for the class it's declared on.
//  19: ResolvedTypeParam::variance gained a fourth value, Bivariant (a
//      "phantom" type parameter no member ever observes, generic-variance.md
//      §4) -- a previously three-valued byte can now legitimately carry a
//      fourth encoding, so an importing module built against an older
//      producer must not silently misread it as Invariant.
//  20: ResolvedFunction::is_lru_cached/lru_cache_maxsize (functools.lru_cache).
//  21: ResolvedInterface::literal_final_values (conditional imports read a
//      bundle module's int/bool Final constants, modules.md §9).
//  22: dropped ResolvedType::value_union_arms/union_arms (the runtime union
//      machinery is gone -- unions.md is now pure compile-time overload
//      sugar, resolved away by S4 before anything reaches the wire) and
//      added ResolvedFunction::is_union_expansion (an importing module's own
//      diagnostics distinguish an explicit @overload set from one expanded
//      from a union parameter).
//  23: DataclassInfo::repr / ResolvedField::repr (the synthesized dataclass __repr__).
//  24: ResolvedParam::default_expr (a deep copy of the default's AST, so a call that skips an
//      earlier defaulted parameter can fill it from a bundle).
//  25: GenericAliasInfo::value (the RHS AST of a generic `type X[T] = ...`), so `X[int]` resolves from a bundle.
//  26: ClassInterface::type_aliases (a class-body `type AP = _AP`), so `Cls.AP.member` resolves from a bundle.
//  27: ResolvedInterface::constexpr_final_var_text (an importer's omitted argument defaulting to this module's
//      Final constant renders its value, from a bundle or a reused module of an incremental build).
//  28: ResolvedFunction::noexcept_spec (replacing is_noexcept), nothrow, gen_body_nothrow, defaults_nothrow,
//      noexcept_inferred and ClassInterface::field_defaults_nothrow (S5.7, noexcept-inference.md).
//  29: module-level __cpp_include__ blocks (cpp-glue.md).
//  30: ResolvedParam/ResolvedField::default_cell/default_cell_module (a default evaluated once, at def time, read
//      from its declaring module's cell, functions-and-calls.md §6), ClassInterface::class_vars (`ClassVar`) and
//      super_call_names, ResolvedFunction::uses_cls_value (PR #186).
//  31: ResolvedFunction::store_effects and ClassInterface::trusted_glue (S5.8, store-effects.md).
//  32: ResolvedFunction::is_noreturn (`-> NoReturn`/`-> Never`, control-flow.md §5): an importer's definite
//      assignment treats a call of it as leaving the block.
//  33: ResolvedFunction::cpp_suffix (an overload whose C++ parameter types may be another overload's is emitted
//      under its own C++ name, functions-and-calls.md §11a): an importer calls and takes the address of that name.
//  34: no new field -- ResolvedParam::passing of a fixed tuple is `const T&` (value-vs-reference.md §4a), so an
//      interface written before it describes other C++ signatures.
//  35: ResolvedFunction::loop_safe (refcount-elision.md Phase 3g): a frozen region keeps a call of it.
//  36: ResolvedField::init (`field(init=False)`): an importer's constructor call passes no such field.
//  37: GenericAliasInfo::resolved (the alias's value resolved where it is defined).
//  38: ResolvedFunction::dispatches (a generic method with a virtual slot, generics.md §4a).
//  39: ClassInterface::is_runtime_checkable and ResolvedInterface::protocol_tests (runtime-type-info.md §5b): an importer's
//      class that has the members of such a Protocol derives from it, and a test that would miss a class is an error.
//  40: dropped ResolvedParam::override_vtable_type (S6 reads the inherited slots themselves, classes-inheritance.md §5d);
//      added ResolvedFunction::has_static_slot and has_reflected_slot (§5e).
//  41: StoreSummary::synchronizes (store-effects.md §2).
constexpr uint64_t kNtpiFormatVersion = 41;

// A netstring-token writer: every atomic value is emitted as
// "<byte-length>:<bytes>", so no delimiter character anywhere in a name,
// path, or emit_cpp blob can ever be ambiguous with the framing -- avoids
// inventing (and getting wrong) an escaping scheme for arbitrary user source
// text (class/field names, @__emit_cpp__ raw C++ blobs, file paths).
class Writer {
public:
    explicit Writer(bool with_spans = true) : with_spans_(with_spans) {}
    bool with_spans() const { return with_spans_; }

    void token(std::string_view s) {
        out_ += std::to_string(s.size());
        out_ += ':';
        out_ += s;
    }
    void u64(uint64_t v) { token(std::to_string(v)); }
    void i64(int64_t v) { token(std::to_string(v)); }
    void boolean(bool v) { token(v ? "1" : "0"); }
    void str(const std::string& s) { token(s); }

    template <typename T, typename F>
    void vec(const std::vector<T>& items, F write_one) {
        u64(items.size());
        for (const T& item : items) write_one(*this, item);
    }

    template <typename V, typename F>
    void map(const std::map<std::string, V>& items, F write_one) {
        u64(items.size());
        for (const auto& [key, value] : items) {
            str(key);
            write_one(*this, value);
        }
    }

    void opt_str(const std::optional<std::string>& v) {
        boolean(v.has_value());
        if (v) str(*v);
    }
    void opt_i64(const std::optional<int64_t>& v) {
        boolean(v.has_value());
        if (v) i64(*v);
    }
    void opt_int(const std::optional<int>& v) {
        boolean(v.has_value());
        if (v) i64(*v);
    }

    const std::string& result() const { return out_; }

private:
    std::string out_;
    bool with_spans_ = true;
};

// Mirrors Writer's token framing; tracks a `bad_` flag instead of throwing so
// a corrupt/truncated `.ntpi` file becomes a diagnostic, not a crash --
// bundle files are untrusted input (library-bundles.md §5.3's header note).
class Reader {
public:
    explicit Reader(std::string_view data) : data_(data) {}

    bool ok() const { return !bad_; }

    std::string token() {
        if (bad_) return {};
        size_t colon = data_.find(':', pos_);
        if (colon == std::string_view::npos) {
            bad_ = true;
            return {};
        }
        size_t len = 0;
        for (size_t i = pos_; i < colon; ++i) {
            char c = data_[i];
            if (c < '0' || c > '9') {
                bad_ = true;
                return {};
            }
            len = len * 10 + static_cast<size_t>(c - '0');
        }
        size_t start = colon + 1;
        if (start + len > data_.size()) {
            bad_ = true;
            return {};
        }
        pos_ = start + len;
        return std::string(data_.substr(start, len));
    }

    uint64_t u64() {
        std::string t = token();
        if (bad_) return 0;
        return std::strtoull(t.c_str(), nullptr, 10);
    }
    int64_t i64() {
        std::string t = token();
        if (bad_) return 0;
        return std::strtoll(t.c_str(), nullptr, 10);
    }
    bool boolean() { return token() == "1"; }
    std::string str() { return token(); }

    template <typename T, typename F>
    std::vector<T> vec(F read_one) {
        std::vector<T> out;
        uint64_t n = u64();
        if (bad_) return out;
        out.reserve(n);
        for (uint64_t i = 0; i < n && !bad_; ++i) out.push_back(read_one(*this));
        return out;
    }

    template <typename V, typename F>
    std::map<std::string, V> map(F read_one) {
        std::map<std::string, V> out;
        uint64_t n = u64();
        if (bad_) return out;
        for (uint64_t i = 0; i < n && !bad_; ++i) {
            std::string key = str();
            out.emplace(std::move(key), read_one(*this));
        }
        return out;
    }

    std::optional<std::string> opt_str() {
        bool present = boolean();
        if (!present || bad_) return std::nullopt;
        return str();
    }
    std::optional<int64_t> opt_i64() {
        bool present = boolean();
        if (!present || bad_) return std::nullopt;
        return i64();
    }
    std::optional<int> opt_int() {
        bool present = boolean();
        if (!present || bad_) return std::nullopt;
        return static_cast<int>(i64());
    }

private:
    std::string_view data_;
    size_t pos_ = 0;
    bool bad_ = false;
};

void write_span(Writer& w, const natpy::diagnostics::SourceSpan& span) {
    if (!w.with_spans()) return;
    w.str(span.file);
    w.opt_int(span.line);
    w.opt_int(span.column);
    w.opt_int(span.end_line);
    w.opt_int(span.end_column);
}

natpy::diagnostics::SourceSpan read_span(Reader& r) {
    natpy::diagnostics::SourceSpan span;
    span.file = r.str();
    span.line = r.opt_int();
    span.column = r.opt_int();
    span.end_line = r.opt_int();
    span.end_column = r.opt_int();
    return span;
}

void write_type_id(Writer& w, const TypeId& id) {
    w.str(id.module);
    w.str(id.name);
    w.vec(id.args, [](Writer& w2, const TypeId& arg) { write_type_id(w2, arg); });
    w.boolean(id.is_type_param);
    w.boolean(id.nullable);
}

TypeId read_type_id(Reader& r) {
    TypeId id;
    id.module = r.str();
    id.name = r.str();
    id.args = r.vec<TypeId>([](Reader& r2) { return read_type_id(r2); });
    id.is_type_param = r.boolean();
    id.nullable = r.boolean();
    return id;
}

void write_resolved_type(Writer& w, const ResolvedType& t) {
    write_type_id(w, t.id);
    w.u64(static_cast<uint64_t>(t.category));
    w.boolean(t.nullable);
    w.boolean(t.is_none_marker);
    w.boolean(t.is_type_param);
    w.boolean(t.is_generator);
    w.boolean(t.is_native_cpp);
    w.boolean(t.is_final);
}

ResolvedType read_resolved_type(Reader& r) {
    ResolvedType t;
    t.id = read_type_id(r);
    t.category = static_cast<TypeCategory>(r.u64());
    t.nullable = r.boolean();
    t.is_none_marker = r.boolean();
    t.is_type_param = r.boolean();
    t.is_generator = r.boolean();
    t.is_native_cpp = r.boolean();
    t.is_final = r.boolean();
    return t;
}

void write_opt_resolved_type(Writer& w, const std::optional<ResolvedType>& t) {
    w.boolean(t.has_value());
    if (t) write_resolved_type(w, *t);
}

std::optional<ResolvedType> read_opt_resolved_type(Reader& r) {
    if (!r.boolean()) return std::nullopt;
    return read_resolved_type(r);
}

void write_type_param(Writer& w, const ResolvedTypeParam& p) {
    w.str(p.name);
    w.opt_str(p.bound_name);
    w.boolean(p.bound.has_value());
    if (p.bound) write_resolved_type(w, *p.bound);
    w.vec(p.constraints, [](Writer& w2, const ResolvedType& c) { write_resolved_type(w2, c); });
    w.boolean(p.default_value.has_value());
    if (p.default_value) write_resolved_type(w, *p.default_value);
    // Variance (generic-variance.md) is *inferred* from the owning class's
    // body (interface.cpp's infer_module_type_param_variance), not derivable
    // from `p.name` or anything else already on the wire, so it needs a real
    // byte of its own (format version 13) -- an importing module's own
    // inference pass over a cross-module nested-generic reference looks this
    // up directly rather than re-resolving the defining module's method
    // bodies (which the .ntpi firewall deliberately doesn't carry source
    // for).
    w.u64(static_cast<uint64_t>(p.variance));
}

ResolvedTypeParam read_type_param(Reader& r) {
    ResolvedTypeParam p;
    p.name = r.str();
    p.bound_name = r.opt_str();
    if (r.boolean()) p.bound = read_resolved_type(r);
    p.constraints = r.vec<ResolvedType>([](Reader& r2) { return read_resolved_type(r2); });
    if (r.boolean()) p.default_value = read_resolved_type(r);
    p.variance = static_cast<Variance>(r.u64());
    return p;
}

// A parameter default is a raw AstNode* into the producing module's outline, so the
// wire carries a deep copy: a call that skips an earlier defaulted parameter has the
// consumer render the callee's default expression at the call site (checker.cpp
// note_explicit_default_fills). Spans are dropped; the copy is owned for the process
// lifetime like the other synthesized default nodes (interface.cpp make_default_*).
enum class AstTag : uint64_t { Null, Bool, Int, Double, String, Bytes, Node, List };

void write_ast_value(Writer& w, const natpy::frontend::AstValue& v);

void write_ast_node(Writer& w, const natpy::frontend::AstNode& node) {
    w.str(node.kind());
    w.vec(node.fields(), [](Writer& w2, const std::pair<std::string, natpy::frontend::AstValue>& f) {
        w2.str(f.first);
        write_ast_value(w2, f.second);
    });
}

void write_ast_value(Writer& w, const natpy::frontend::AstValue& v) {
    if (v.is_null()) {
        w.u64(static_cast<uint64_t>(AstTag::Null));
    } else if (v.is_bool()) {
        w.u64(static_cast<uint64_t>(AstTag::Bool));
        w.boolean(v.as_bool());
    } else if (v.is_int()) {
        w.u64(static_cast<uint64_t>(AstTag::Int));
        w.i64(v.as_int());
    } else if (v.is_double()) {
        char buf[64];
        std::snprintf(buf, sizeof buf, "%a", v.as_double());
        w.u64(static_cast<uint64_t>(AstTag::Double));
        w.str(buf);
    } else if (v.is_string()) {
        w.u64(static_cast<uint64_t>(AstTag::String));
        w.str(v.as_string());
    } else if (v.is_bytes()) {
        w.u64(static_cast<uint64_t>(AstTag::Bytes));
        w.str(v.as_bytes());
    } else if (v.is_node()) {
        w.u64(static_cast<uint64_t>(AstTag::Node));
        write_ast_node(w, v.as_node());
    } else {
        w.u64(static_cast<uint64_t>(AstTag::List));
        w.vec(v.as_list(), [](Writer& w2, const natpy::frontend::AstValue& item) { write_ast_value(w2, item); });
    }
}

natpy::frontend::AstValue read_ast_value(Reader& r, const natpy::diagnostics::SourceSpan& span);

std::unique_ptr<natpy::frontend::AstNode> read_ast_node(Reader& r, const natpy::diagnostics::SourceSpan& span) {
    auto node = std::make_unique<natpy::frontend::AstNode>(r.str(), span);
    const uint64_t count = r.u64();
    for (uint64_t i = 0; i < count && r.ok(); ++i) {
        std::string name = r.str();
        node->set_field(std::move(name), read_ast_value(r, span));
    }
    return node;
}

natpy::frontend::AstValue read_ast_value(Reader& r, const natpy::diagnostics::SourceSpan& span) {
    switch (static_cast<AstTag>(r.u64())) {
        case AstTag::Bool:
            return natpy::frontend::AstValue(r.boolean());
        case AstTag::Int:
            return natpy::frontend::AstValue(r.i64());
        case AstTag::Double:
            return natpy::frontend::AstValue(std::strtod(r.str().c_str(), nullptr));
        case AstTag::String:
            return natpy::frontend::AstValue(r.str());
        case AstTag::Bytes:
            return natpy::frontend::AstValue(natpy::frontend::AstValue::BytesTag{r.str()});
        case AstTag::Node:
            return natpy::frontend::AstValue(read_ast_node(r, span));
        case AstTag::List: {
            std::vector<natpy::frontend::AstValue> items;
            const uint64_t count = r.u64();
            for (uint64_t i = 0; i < count && r.ok(); ++i) items.push_back(read_ast_value(r, span));
            return natpy::frontend::AstValue(std::move(items));
        }
        case AstTag::Null:
        default:
            return natpy::frontend::AstValue();
    }
}

void write_param(Writer& w, const ResolvedParam& p) {
    w.str(p.name);
    write_resolved_type(w, p.type);
    w.u64(static_cast<uint64_t>(p.passing));
    w.boolean(p.has_default);
    write_span(w, p.span);
    w.u64(static_cast<uint64_t>(p.kind));
    write_opt_resolved_type(w, p.variadic_element_type);
    w.boolean(p.should_hoist_default);
    w.u64(static_cast<uint64_t>(p.ownership));  // format 4+ (S5.5 borrowed params)
    w.boolean(p.default_expr != nullptr);  // format 24+
    if (p.default_expr != nullptr) write_ast_node(w, *p.default_expr);
    w.str(p.default_cell);  // format 30+
    w.str(p.default_cell_module);
}

ResolvedParam read_param(Reader& r) {
    ResolvedParam p;
    p.name = r.str();
    p.type = read_resolved_type(r);
    p.passing = static_cast<ParamPassing>(r.u64());
    p.has_default = r.boolean();
    p.span = read_span(r);
    p.kind = static_cast<natpy::frontend::ParamKind>(r.u64());
    p.variadic_element_type = read_opt_resolved_type(r);
    p.should_hoist_default = r.boolean();
    p.ownership = static_cast<natpy::sema::ParamOwnership>(r.u64());  // S5.5 borrowed params
    if (r.boolean()) {
        p.default_expr = read_ast_node(r, p.span).release();
    }
    p.default_cell = r.str();  // format 30+
    p.default_cell_module = r.str();
    p.default_elided = p.has_default && p.default_expr == nullptr;
    return p;
}

void write_super_init_call_shape(Writer& w, const natpy::frontend::SuperInitCallShape& s) {
    w.boolean(s.is_bare);
    w.vec(s.args, [](Writer& w2, const natpy::frontend::SuperInitCallShape::Arg& a) {
        w2.str(a.keyword);
        w2.str(a.name_ref);
    });
}

std::optional<natpy::frontend::SuperInitCallShape> read_super_init_call_shape(Reader& r) {
    natpy::frontend::SuperInitCallShape s;
    s.is_bare = r.boolean();
    s.args = r.vec<natpy::frontend::SuperInitCallShape::Arg>([](Reader& r2) {
        natpy::frontend::SuperInitCallShape::Arg a;
        a.keyword = r2.str();
        a.name_ref = r2.str();
        return a;
    });
    return s;
}

void write_opt_super_init_call_shape(Writer& w, const std::optional<natpy::frontend::SuperInitCallShape>& s) {
    w.boolean(s.has_value());
    if (s) write_super_init_call_shape(w, *s);
}

std::optional<natpy::frontend::SuperInitCallShape> read_opt_super_init_call_shape(Reader& r) {
    bool present = r.boolean();
    if (!present) return std::nullopt;
    return read_super_init_call_shape(r);
}

void write_store_summary(Writer& w, const StoreSummary& s) {
    w.boolean(s.top);
    w.boolean(s.type_callbacks);
    w.boolean(s.receiver_callbacks);
    w.boolean(s.synchronizes);  // format 41+
    auto names = [](Writer& w2, const std::string& n) { w2.str(n); };
    w.vec(s.fields, names);
    w.vec(s.self_fields, names);
    w.vec(s.globals, names);
}

StoreSummary read_store_summary(Reader& r) {
    StoreSummary s;
    s.top = r.boolean();
    s.type_callbacks = r.boolean();
    s.receiver_callbacks = r.boolean();
    s.synchronizes = r.boolean();
    auto names = [](Reader& r2) { return r2.str(); };
    s.fields = r.vec<std::string>(names);
    s.self_fields = r.vec<std::string>(names);
    s.globals = r.vec<std::string>(names);
    return s;
}

void write_function(Writer& w, const ResolvedFunction& f) {
    w.str(f.name);
    w.vec(f.params, [](Writer& w2, const ResolvedParam& p) { write_param(w2, p); });
    write_resolved_type(w, f.return_type);
    w.boolean(f.returns_none);
    w.boolean(f.is_static);
    w.boolean(f.is_classmethod);
    w.boolean(f.uses_cls_value);  // format 30+
    w.boolean(f.dispatches);      // format 38+
    w.boolean(f.has_static_slot);  // format 40+
    w.boolean(f.has_reflected_slot);  // format 40+
    w.boolean(f.is_overload);
    w.boolean(f.is_abstract);
    w.boolean(f.is_inline);
    w.u64(static_cast<uint64_t>(f.noexcept_spec));  // format 28+
    w.boolean(f.nothrow);                              // format 28+
    w.boolean(f.gen_body_nothrow);                     // format 28+
    w.boolean(f.defaults_nothrow);                     // format 28+
    w.boolean(f.noexcept_inferred);                    // format 28+
    write_store_summary(w, f.store_effects);           // format 31+
    w.boolean(f.is_final);  // format 5+ (cross-module @final-method enforcement)
    w.boolean(f.is_generator);
    write_opt_resolved_type(w, f.element_type);
    w.vec(f.type_params, [](Writer& w2, const ResolvedTypeParam& p) { write_type_param(w2, p); });
    write_span(w, f.span);
    write_opt_super_init_call_shape(w, f.super_init_call);  // format 8+
    w.vec(f.overloads, [](Writer& w2, const ResolvedFunction& ov) { write_function(w2, ov); });  // format 15+
    w.u64(f.overload_index);                                                                    // format 15+
    w.boolean(f.is_lru_cached);                                                                 // format 20+
    w.i64(f.lru_cache_maxsize);                                                                 // format 20+
    w.boolean(f.is_union_expansion);                                                            // format 22+
    w.boolean(f.is_noreturn);                                                                   // format 32+
    w.str(f.cpp_suffix);                                                                        // format 33+
    w.boolean(f.loop_safe);                                                                     // format 35+
}

ResolvedFunction read_function(Reader& r) {
    ResolvedFunction f;
    f.name = r.str();
    f.params = r.vec<ResolvedParam>([](Reader& r2) { return read_param(r2); });
    f.return_type = read_resolved_type(r);
    f.returns_none = r.boolean();
    f.is_static = r.boolean();
    f.is_classmethod = r.boolean();
    f.uses_cls_value = r.boolean();  // format 30+
    f.dispatches = r.boolean();      // format 38+
    f.has_static_slot = r.boolean();  // format 40+
    f.has_reflected_slot = r.boolean();  // format 40+
    f.is_overload = r.boolean();
    f.is_abstract = r.boolean();
    f.is_inline = r.boolean();
    f.noexcept_spec = static_cast<natpy::frontend::NoexceptSpec>(r.u64());  // format 28+
    f.nothrow = r.boolean();                                                 // format 28+
    f.gen_body_nothrow = r.boolean();                                        // format 28+
    f.defaults_nothrow = r.boolean();                                        // format 28+
    f.noexcept_inferred = r.boolean();                                       // format 28+
    f.store_effects = read_store_summary(r);                                 // format 31+
    f.is_final = r.boolean();  // format 5+
    f.is_generator = r.boolean();
    f.element_type = read_opt_resolved_type(r);
    f.type_params = r.vec<ResolvedTypeParam>([](Reader& r2) { return read_type_param(r2); });
    f.span = read_span(r);
    f.super_init_call = read_opt_super_init_call_shape(r);  // format 8+
    f.overloads = r.vec<ResolvedFunction>([](Reader& r2) { return read_function(r2); });  // format 15+
    f.overload_index = static_cast<size_t>(r.u64());                                      // format 15+
    f.is_lru_cached = r.boolean();                                                        // format 20+
    f.lru_cache_maxsize = r.i64();                                                        // format 20+
    f.is_union_expansion = r.boolean();                                                   // format 22+
    f.is_noreturn = r.boolean();                                                          // format 32+
    f.cpp_suffix = r.str();                                                               // format 33+
    f.loop_safe = r.boolean();                                                            // format 35+
    return f;
}

void write_field(Writer& w, const ResolvedField& f) {
    w.str(f.name);
    write_resolved_type(w, f.type);
    write_span(w, f.span);
    w.boolean(f.has_default);
    w.boolean(f.should_hoist_default);
    w.boolean(f.is_final);
    w.boolean(f.has_default_factory);
    w.boolean(f.compare);
    w.boolean(f.repr);
    w.boolean(f.init);
    w.boolean(f.hash.has_value());
    w.boolean(f.hash.value_or(false));
    w.str(f.default_cell);  // format 30+
    w.str(f.default_cell_module);
    w.boolean(f.default_shared);
}

ResolvedField read_field(Reader& r) {
    ResolvedField f;
    f.name = r.str();
    f.type = read_resolved_type(r);
    f.span = read_span(r);
    f.has_default = r.boolean();
    f.should_hoist_default = r.boolean();
    f.is_final = r.boolean();
    f.has_default_factory = r.boolean();
    f.compare = r.boolean();
    f.repr = r.boolean();
    f.init = r.boolean();
    bool has_hash = r.boolean();
    bool hash = r.boolean();
    if (has_hash) f.hash = hash;
    f.default_cell = r.str();  // format 30+
    f.default_cell_module = r.str();
    f.default_shared = r.boolean();
    // default_expr/default_factory are raw AstNode*s into the producing module's own outline
    // AST and cannot cross the serialization boundary (mirrors ResolvedParam below): a
    // dataclass's defaults are only ever rendered by its own defining module, into the
    // class's `__natpy_default_<field>()` helpers (emit_header.cpp) that importing modules
    // call by name.
    f.default_expr = nullptr;
    f.default_factory = nullptr;
    return f;
}

void write_cpp_include_capture(Writer& w, const natpy::frontend::CppIncludeCapture& cap) {
    w.str(cap.symbol);
    w.opt_str(cap.cpp_type);
}

natpy::frontend::CppIncludeCapture read_cpp_include_capture(Reader& r) {
    natpy::frontend::CppIncludeCapture cap;
    cap.symbol = r.str();
    cap.cpp_type = r.opt_str();
    return cap;
}

void write_cpp_include_spec(Writer& w, const natpy::frontend::CppIncludeSpec& spec) {
    w.str(spec.header);
    w.vec(spec.undef_capture, [](Writer& w2, const natpy::frontend::CppIncludeCapture& cap) {
        write_cpp_include_capture(w2, cap);
    });
    w.boolean(spec.cpp_only);
}

natpy::frontend::CppIncludeSpec read_cpp_include_spec(Reader& r) {
    natpy::frontend::CppIncludeSpec spec;
    spec.header = r.str();
    spec.undef_capture =
        r.vec<natpy::frontend::CppIncludeCapture>([](Reader& r2) { return read_cpp_include_capture(r2); });
    spec.cpp_only = r.boolean();
    return spec;
}

void write_property(Writer& w, const PropertyInfo& p) {
    w.str(p.name);
    write_resolved_type(w, p.value_type);
    write_resolved_type(w, p.setter_value_type);
    w.u64(p.getter);
    w.boolean(p.setter.has_value());
    if (p.setter) w.u64(*p.setter);
    w.boolean(p.deleter.has_value());
    if (p.deleter) w.u64(*p.deleter);
}

PropertyInfo read_property(Reader& r) {
    PropertyInfo p;
    p.name = r.str();
    p.value_type = read_resolved_type(r);
    p.setter_value_type = read_resolved_type(r);
    p.getter = r.u64();
    if (r.boolean()) p.setter = r.u64();
    if (r.boolean()) p.deleter = r.u64();
    return p;
}

void write_base(Writer& w, const ResolvedBase& b) {
    write_type_id(w, b.id);
    w.u64(static_cast<uint64_t>(b.category));
}

ResolvedBase read_base(Reader& r) {
    ResolvedBase b;
    b.id = read_type_id(r);
    b.category = static_cast<TypeCategory>(r.u64());
    return b;
}

void write_enum_member(Writer& w, const ResolvedEnumMember& m) {
    w.str(m.name);
    write_resolved_type(w, m.value_type);
    w.opt_i64(m.int_value);
    w.opt_str(m.str_value);
    write_span(w, m.span);
}

ResolvedEnumMember read_enum_member(Reader& r) {
    ResolvedEnumMember m;
    m.name = r.str();
    m.value_type = read_resolved_type(r);
    m.int_value = r.opt_i64();
    m.str_value = r.opt_str();
    m.span = read_span(r);
    return m;
}

void write_class(Writer& w, const ClassInterface& c) {
    w.str(c.name);
    write_type_id(w, c.id);
    w.u64(static_cast<uint64_t>(c.category));
    w.boolean(c.is_value_type);
    w.boolean(c.is_protocol);
    w.boolean(c.is_runtime_checkable);
    w.u64(static_cast<uint64_t>(c.enum_kind));
    w.u64(static_cast<uint64_t>(c.enum_value_shape));
    w.vec(c.enum_members, [](Writer& w2, const ResolvedEnumMember& m) { write_enum_member(w2, m); });
    w.boolean(c.dataclass.present);
    w.boolean(c.dataclass.frozen);
    w.boolean(c.dataclass.eq);
    w.boolean(c.dataclass.order);
    w.boolean(c.dataclass.unsafe_hash);
    w.boolean(c.dataclass.init);
    w.boolean(c.dataclass.repr);
    w.boolean(c.is_interface);
    w.boolean(c.is_final);
    w.boolean(c.field_defaults_nothrow);  // format 28+
    w.boolean(c.trusted_glue);            // format 31+
    w.vec(c.cpp_includes, [](Writer& w2, const natpy::frontend::CppIncludeSpec& spec) {
        write_cpp_include_spec(w2, spec);
    });
    w.vec(c.emit_cpp, [](Writer& w2, const std::string& s) { w2.str(s); });
    w.vec(c.bases, [](Writer& w2, const ResolvedBase& b) { write_base(w2, b); });
    w.vec(c.fields, [](Writer& w2, const ResolvedField& f) { write_field(w2, f); });
    w.vec(c.class_constants, [](Writer& w2, const ResolvedField& f) { write_field(w2, f); });
    w.vec(c.class_vars, [](Writer& w2, const ResolvedField& f) { write_field(w2, f); });  // format 30+
    w.vec(c.super_call_names, [](Writer& w2, const std::string& n) { w2.str(n); });       // format 30+
    w.vec(c.properties, [](Writer& w2, const PropertyInfo& p) { write_property(w2, p); });
    w.vec(c.methods, [](Writer& w2, const ResolvedFunction& f) { write_function(w2, f); });
    w.vec(c.type_params, [](Writer& w2, const ResolvedTypeParam& p) { write_type_param(w2, p); });
    w.map(c.type_aliases, [](Writer& w2, const ResolvedType& t) { write_resolved_type(w2, t); });
    write_span(w, c.span);
}

ClassInterface read_class(Reader& r) {
    ClassInterface c;
    c.name = r.str();
    c.id = read_type_id(r);
    c.category = static_cast<TypeCategory>(r.u64());
    c.is_value_type = r.boolean();
    c.is_protocol = r.boolean();
    c.is_runtime_checkable = r.boolean();
    c.enum_kind = static_cast<EnumKind>(r.u64());
    c.enum_value_shape = static_cast<EnumValueShape>(r.u64());
    c.enum_members = r.vec<ResolvedEnumMember>([](Reader& r2) { return read_enum_member(r2); });
    c.dataclass.present = r.boolean();
    c.dataclass.frozen = r.boolean();
    c.dataclass.eq = r.boolean();
    c.dataclass.order = r.boolean();
    c.dataclass.unsafe_hash = r.boolean();
    c.dataclass.init = r.boolean();
    c.dataclass.repr = r.boolean();
    c.is_interface = r.boolean();
    c.is_final = r.boolean();
    c.field_defaults_nothrow = r.boolean();  // format 28+
    c.trusted_glue = r.boolean();            // format 31+
    c.cpp_includes =
        r.vec<natpy::frontend::CppIncludeSpec>([](Reader& r2) { return read_cpp_include_spec(r2); });
    c.emit_cpp = r.vec<std::string>([](Reader& r2) { return r2.str(); });
    c.bases = r.vec<ResolvedBase>([](Reader& r2) { return read_base(r2); });
    c.fields = r.vec<ResolvedField>([](Reader& r2) { return read_field(r2); });
    // A class constant's own rendered initializer never crosses this
    // boundary (read_field drops default_expr), which is fine: only the
    // DEFINING module ever emits the `static inline const` declaration, and
    // an importing module's read of it needs nothing but the name and type.
    c.class_constants = r.vec<ResolvedField>([](Reader& r2) { return read_field(r2); });
    c.class_vars = r.vec<ResolvedField>([](Reader& r2) { return read_field(r2); });  // format 30+
    c.super_call_names = r.vec<std::string>([](Reader& r2) { return r2.str(); });  // format 30+
    c.properties = r.vec<PropertyInfo>([](Reader& r2) { return read_property(r2); });
    c.methods = r.vec<ResolvedFunction>([](Reader& r2) { return read_function(r2); });
    c.type_params = r.vec<ResolvedTypeParam>([](Reader& r2) { return read_type_param(r2); });
    c.type_aliases = r.map<ResolvedType>([](Reader& r2) { return read_resolved_type(r2); });
    c.span = read_span(r);
    return c;
}

void write_symbol(Writer& w, const SymbolEntry& s) {
    w.str(s.module);
    w.str(s.name);
}

SymbolEntry read_symbol(Reader& r) {
    SymbolEntry s;
    s.module = r.str();
    s.name = r.str();
    return s;
}

void write_reexport(Writer& w, const ReexportOrigin& ro) {
    w.str(ro.module);
    w.str(ro.name);
    w.u64(static_cast<uint64_t>(ro.kind));
}

ReexportOrigin read_reexport(Reader& r) {
    ReexportOrigin ro;
    ro.module = r.str();
    ro.name = r.str();
    ro.kind = static_cast<ReexportOrigin::Kind>(r.u64());
    return ro;
}

// A generic alias's `value` is the RHS type expression AST; like a parameter default it travels as a deep copy, so a
// consumer resolves `Pair[int]` against it exactly as it would against the producing module's own outline.
void write_generic_alias(Writer& w, const GenericAliasInfo& a) {
    w.vec(a.type_param_names, [](Writer& w2, const std::string& s) { w2.str(s); });
    w.boolean(a.value != nullptr);
    if (a.value != nullptr) write_ast_node(w, *a.value);
    write_opt_resolved_type(w, a.resolved);
}

GenericAliasInfo read_generic_alias(Reader& r) {
    GenericAliasInfo a;
    a.type_param_names = r.vec<std::string>([](Reader& r2) { return r2.str(); });
    if (r.boolean()) {
        a.value = read_ast_node(r, natpy::diagnostics::SourceSpan{}).release();
    }
    a.resolved = read_opt_resolved_type(r);
    return a;
}

// Decorator custom-argument defaults are restricted to scalar compile-time
// constants. Serialize that small AST subset rather than leaking an
// AstNode* from the producer's outline into a consumer interface.
void write_decorator_constant(Writer& w, const natpy::frontend::AstNode* node) {
    if (node == nullptr) {
        w.str("none");
        return;
    }
    if (node->kind() == "UnaryOp") {
        const natpy::frontend::AstNode* operand = node->child("operand");
        const natpy::frontend::AstNode* op = node->child("op");
        if (op != nullptr && op->kind() == "USub" && operand != nullptr && operand->kind() == "Constant") {
            w.str("neg");
            write_decorator_constant(w, operand);
            return;
        }
    }
    if (node->kind() != "Constant") {
        w.str("unsupported");
        return;
    }
    const natpy::frontend::AstValue* value = node->get("value");
    if (value == nullptr || value->is_null()) {
        w.str("none");
    } else if (value->is_bool()) {
        w.str(value->as_bool() ? "true" : "false");
    } else if (value->is_int()) {
        w.str("int");
        w.i64(value->as_int());
    } else if (value->is_double()) {
        w.str("float");
        w.str(std::to_string(value->as_double()));
    } else if (value->is_string()) {
        w.str("str");
        w.str(value->as_string());
    } else {
        w.str("unsupported");
    }
}

const natpy::frontend::AstNode* read_decorator_constant(Reader& r) {
    std::string kind = r.str();
    natpy::diagnostics::SourceSpan span;
    if (kind == "none") {
        auto* node = new natpy::frontend::AstNode("Constant", span);
        node->set_field("value", natpy::frontend::AstValue());
        return node;
    }
    if (kind == "neg") {
        const natpy::frontend::AstNode* operand = read_decorator_constant(r);
        auto* node = new natpy::frontend::AstNode("UnaryOp", span);
        auto* op = new natpy::frontend::AstNode("USub", span);
        node->set_field("op", natpy::frontend::AstValue(std::unique_ptr<natpy::frontend::AstNode>(op)));
        node->set_field("operand", natpy::frontend::AstValue(
                                      std::unique_ptr<natpy::frontend::AstNode>(const_cast<natpy::frontend::AstNode*>(operand))));
        return node;
    }
    auto* node = new natpy::frontend::AstNode("Constant", span);
    if (kind == "true" || kind == "false") {
        node->set_field("value", natpy::frontend::AstValue(kind == "true"));
    } else if (kind == "int") {
        node->set_field("value", natpy::frontend::AstValue(r.i64()));
    } else if (kind == "float") {
        std::string text = r.str();
        node->set_field("value", natpy::frontend::AstValue(std::strtod(text.c_str(), nullptr)));
    } else if (kind == "str") {
        node->set_field("value", natpy::frontend::AstValue(r.str()));
    } else {
        delete node;
        return nullptr;
    }
    return node;
}

void write_decorator(Writer& w, const DecoratorSchema& schema) {
    w.str(schema.defining_module);
    w.str(schema.origin_name);
    w.str(schema.func_param);
    w.str(schema.wrapper_param);
    w.str(schema.args_param);
    w.str(schema.kwargs_param);
    w.str(schema.return_var);
    w.boolean(schema.is_factory);
    w.boolean(schema.has_wraps);
    w.vec(schema.custom_args, [](Writer& w2, const DecoratorCustomArg& arg) {
        w2.str(arg.name);
        w2.boolean(arg.default_expr != nullptr);
        if (arg.default_expr != nullptr) write_decorator_constant(w2, arg.default_expr);
    });
    std::vector<std::string> metadata(schema.read_metadata.begin(), schema.read_metadata.end());
    w.vec(metadata, [](Writer& w2, const std::string& attr) { w2.str(attr); });
}

DecoratorSchema read_decorator(Reader& r, const std::string& local_name) {
    DecoratorSchema schema;
    schema.name = local_name;
    schema.defining_module = r.str();
    schema.origin_name = r.str();
    schema.func_param = r.str();
    schema.wrapper_param = r.str();
    schema.args_param = r.str();
    schema.kwargs_param = r.str();
    schema.return_var = r.str();
    schema.is_factory = r.boolean();
    schema.has_wraps = r.boolean();
    schema.custom_args = r.vec<DecoratorCustomArg>([](Reader& r2) {
        DecoratorCustomArg arg;
        arg.name = r2.str();
        if (r2.boolean()) arg.default_expr = read_decorator_constant(r2);
        return arg;
    });
    std::vector<std::string> metadata = r.vec<std::string>([](Reader& r2) { return r2.str(); });
    schema.read_metadata.insert(metadata.begin(), metadata.end());
    return schema;
}

}  // namespace

namespace {

// The `.ntpi` encoding of `iface`; without spans it is the content an importer depends on, not where it was written.
std::string serialize_interface_payload(const ResolvedInterface& iface, bool with_spans) {
    Writer w(with_spans);
    // Format version, ahead of the payload -- a future incompatible layout
    // change bumps this so deserialize_interface can reject a stale/newer
    // `.ntpi` cleanly instead of misparsing it (library-bundles.md §6
    // covers the higher-level compiler-version/abi_epoch check the bundle
    // manifest performs before any module's .ntpi is even opened; this is
    // the file-local companion to that).
    w.u64(kNtpiFormatVersion);
    w.str(iface.dotted_name);
    w.map(iface.classes, [](Writer& w2, const ClassInterface& c) { write_class(w2, c); });
    w.map(iface.functions, [](Writer& w2, const ResolvedFunction& f) { write_function(w2, f); });
    w.map(iface.decorators, [](Writer& w2, const DecoratorSchema& schema) { write_decorator(w2, schema); });
    w.map(iface.variables, [](Writer& w2, const ResolvedType& t) { write_resolved_type(w2, t); });
    w.map(iface.symbol_table, [](Writer& w2, const SymbolEntry& s) { write_symbol(w2, s); });
    w.map(iface.type_aliases, [](Writer& w2, const ResolvedType& t) { write_resolved_type(w2, t); });
    w.map(iface.generic_type_aliases,
          [](Writer& w2, const GenericAliasInfo& a) { write_generic_alias(w2, a); });
    w.map(iface.reexports, [](Writer& w2, const ReexportOrigin& ro) { write_reexport(w2, ro); });
    w.map(iface.literal_final_values, [](Writer& w2, const natpy::frontend::LiteralConst& lit) {
        w2.i64(lit.value);
        w2.boolean(lit.is_bool);
    });
    w.map(iface.constexpr_final_var_text, [](Writer& w2, const std::string& text) { w2.str(text); });
    w.vec(iface.protocol_tests, [](Writer& w2, const ProtocolTest& t) {
        write_type_id(w2, t.protocol);
        write_type_id(w2, t.operand);
        write_span(w2, t.span);
    });
    w.vec(iface.cpp_includes, [](Writer& w2, const natpy::frontend::CppIncludeSpec& spec) {
        write_cpp_include_spec(w2, spec);
    });  // format 29+
    w.u64(iface.fp_iface);
    return w.result();
}

}  // namespace

std::string serialize_interface(const ResolvedInterface& iface) { return serialize_interface_payload(iface, true); }

std::string interface_content_text(const ResolvedInterface& iface) {
    ResolvedInterface without_fingerprint = iface;
    without_fingerprint.fp_iface = 0;
    return serialize_interface_payload(without_fingerprint, false);
}

std::optional<ResolvedInterface> deserialize_interface(std::string_view data,
                                                         natpy::diagnostics::DiagnosticSink& diagnostics) {
    Reader r(data);
    uint64_t format_version = r.u64();
    // NatPy makes no commitment to consume artifacts produced by an earlier
    // version of itself (library-bundles.md §6's abi_epoch check is the
    // coarse gate); an exact-match requirement here keeps the reader simple.
    if (!r.ok() || format_version != kNtpiFormatVersion) {
        diagnostics.emplace_back(natpy::diagnostics::Severity::Error, natpy::diagnostics::Stage::Resolve,
                                  "malformed or unsupported .ntpi interface file (format version " +
                                      std::to_string(format_version) + ", expected " +
                                      std::to_string(kNtpiFormatVersion) + ")");
        return std::nullopt;
    }

    ResolvedInterface iface;
    iface.dotted_name = r.str();
    iface.classes = r.map<ClassInterface>([](Reader& r2) { return read_class(r2); });
    iface.functions = r.map<ResolvedFunction>([](Reader& r2) { return read_function(r2); });
    iface.decorators = r.map<DecoratorSchema>([](Reader& r2) {
        // The map key is read by Reader::map before this callback; the schema
        // name is restored by the caller below after deserialization.
        return read_decorator(r2, "");
    });
    for (auto& [name, schema] : iface.decorators) schema.name = name;
    iface.variables = r.map<ResolvedType>([](Reader& r2) { return read_resolved_type(r2); });
    iface.symbol_table = r.map<SymbolEntry>([](Reader& r2) { return read_symbol(r2); });
    iface.type_aliases = r.map<ResolvedType>([](Reader& r2) { return read_resolved_type(r2); });
    iface.generic_type_aliases =
        r.map<GenericAliasInfo>([](Reader& r2) { return read_generic_alias(r2); });
    iface.reexports = r.map<ReexportOrigin>([](Reader& r2) { return read_reexport(r2); });
    iface.literal_final_values = r.map<natpy::frontend::LiteralConst>([](Reader& r2) {
        natpy::frontend::LiteralConst lit;
        lit.value = r2.i64();
        lit.is_bool = r2.boolean();
        return lit;
    });
    iface.constexpr_final_var_text = r.map<std::string>([](Reader& r2) { return r2.str(); });
    iface.protocol_tests = r.vec<ProtocolTest>([](Reader& r2) {
        ProtocolTest t;
        t.protocol = read_type_id(r2);
        t.operand = read_type_id(r2);
        t.span = read_span(r2);
        return t;
    });
    iface.cpp_includes =
        r.vec<natpy::frontend::CppIncludeSpec>([](Reader& r2) { return read_cpp_include_spec(r2); });  // format 29+
    iface.fp_iface = r.u64();

    if (!r.ok()) {
        diagnostics.emplace_back(natpy::diagnostics::Severity::Error, natpy::diagnostics::Stage::Resolve,
                                  "truncated or corrupt .ntpi interface file for module '" +
                                      iface.dotted_name + "'");
        return std::nullopt;
    }
    return iface;
}

}  // namespace natpy::sema
