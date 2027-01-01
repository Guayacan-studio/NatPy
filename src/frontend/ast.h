// ast.h -- thin, generic views over the AST that tools/natpy_ast_dump.py
// serializes (see docs/04-compiler-internals/project-layout.md's
// `frontend/ast.{h,cpp} # thin views over the resulting AST`).
//
// Design choice: rather than hand-writing one C++ class per Python AST node
// kind (there are 100+ across the fixture battery), a single generic
// AstNode/AstValue shape represents *any* node the dump script can emit.
// S2 (outline extraction) and later stages build typed accessors over this
// generic shape as needed -- this header only provides the representation
// and small, variant-hiding accessor helpers (`kind()`, `get()`, `child()`,
// `list()`, plus scalar convenience accessors) so later code doesn't have to
// hand-roll `std::visit`/`std::get` everywhere.
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <iterator>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>
#include <variant>
#include <vector>

#include "../diagnostics/diagnostic.h"

namespace natpy::frontend {

namespace json {
class JsonValue;
}

// Thrown for a tree natpy itself built wrongly, a bug of natpy and not an error of the NatPy source.
class AstBuildError : public std::runtime_error {
public:
    explicit AstBuildError(const std::string& message) : std::runtime_error(message) {}
};

class AstNode;
class NodeRange;

// One field value in an AstNode's `fields` map. Mirrors exactly what
// ast.iter_fields() can produce once serialized to JSON by
// tools/natpy_ast_dump.py:
//   - null            (e.g. an absent `asname`, or a `None` in `kw_defaults`)
//   - bool             (e.g. AST fields that happen to hold True/False --
//                        Python's `bool` is JSON-encoded as a real boolean,
//                        not as 0/1, so it round-trips distinctly from int)
//   - int64_t          (line/col offsets, integer literals, `level`, ...)
//   - double           (float literals, e.g. Constant.value == 2.5)
//   - string           (identifiers, string/bytes literal values, `kind`
//                        strings for Constant nodes, ...)
//   - a single owned child node (e.g. Assign.value, BinOp.left)
//   - a list of values (e.g. Module.body, Call.args -- and note some lists
//     are *mixed*: `arguments.kw_defaults` interleaves expr nodes with
//     `null` entries for parameters that have no default, so list elements
//     must themselves be full AstValues, not just child nodes)
class AstValue {
public:
    AstValue() : storage_(std::monostate{}) {}
    explicit AstValue(bool value) : storage_(value) {}
    explicit AstValue(int64_t value) : storage_(value) {}
    explicit AstValue(double value) : storage_(value) {}
    explicit AstValue(std::string value) : storage_(std::move(value)) {}
    explicit AstValue(std::unique_ptr<AstNode> node) : storage_(std::move(node)) {}
    explicit AstValue(std::vector<AstValue> list) : storage_(std::move(list)) {}
    // Tag type distinguishing a `b"..."` bytes literal's raw byte data from
    // an ordinary `std::string` field (identifiers, str literals, ...) --
    // see natpy_ast_dump.py's `{"__bytes__": ...}` marker object this
    // mirrors. `data` is a latin-1 round-tripped string: each char is
    // exactly one original byte value (0-255), not a real text string.
    struct BytesTag {
        std::string data;
        bool operator==(const BytesTag&) const = default;
    };
    explicit AstValue(BytesTag value) : storage_(std::move(value)) {}

    bool is_null() const { return std::holds_alternative<std::monostate>(storage_); }
    bool is_bool() const { return std::holds_alternative<bool>(storage_); }
    bool is_int() const { return std::holds_alternative<int64_t>(storage_); }
    bool is_double() const { return std::holds_alternative<double>(storage_); }
    bool is_string() const { return std::holds_alternative<std::string>(storage_); }
    bool is_bytes() const { return std::holds_alternative<BytesTag>(storage_); }
    bool is_node() const { return std::holds_alternative<std::unique_ptr<AstNode>>(storage_); }
    bool is_list() const { return std::holds_alternative<std::vector<AstValue>>(storage_); }

    bool as_bool() const { return std::get<bool>(storage_); }
    int64_t as_int() const { return std::get<int64_t>(storage_); }
    double as_double() const { return std::get<double>(storage_); }
    // An integer literal past int64_t: its digits, beside its nearest double (JsonValue::big_int).
    const std::string& big_int_digits() const { return big_int_digits_; }
    void set_big_int_digits(std::string digits) { big_int_digits_ = std::move(digits); }
    const std::string& as_string() const { return std::get<std::string>(storage_); }
    const std::string& as_bytes() const { return std::get<BytesTag>(storage_).data; }
    const AstNode& as_node() const { return *std::get<std::unique_ptr<AstNode>>(storage_); }
    const std::vector<AstValue>& as_list() const { return std::get<std::vector<AstValue>>(storage_); }
    // Mutable access to a list value -- used only where a caller owns the
    // AstValue and needs to extend an in-place list. Undefined behavior if this value is not a list.
    std::vector<AstValue>& as_list_mutable() { return std::get<std::vector<AstValue>>(storage_); }
    // Mutable access to an owned child node -- used by frontend desugaring
    // passes (e.g. src/frontend/desugar_with.cpp's `with` -> `try` lowering)
    // that need to rewrite a subtree's fields in place after the initial
    // parse, rather than only ever replacing
    // whole list elements. Undefined behavior if this value is not a node.
    AstNode& as_node_mutable() { return *std::get<std::unique_ptr<AstNode>>(storage_); }

    // Whether both are the same syntax, wherever it was written.
    bool operator==(const AstValue& other) const;

private:
    // monostate == null; the remaining alternatives are listed in the order
    // documented above (BytesTag added alongside string for the `b"..."`
    // marker object -- see natpy_ast_dump.py).
    std::variant<std::monostate, bool, int64_t, double, std::string, BytesTag, std::unique_ptr<AstNode>,
                 std::vector<AstValue>>
        storage_;
    std::string big_int_digits_;
};

// A single AST node: its kind (the CPython AST class name, e.g. "Module",
// "Assign", "Name" -- or the lowercase "alias" for the one node type
// ast.iter_fields() emits in lowercase), its source span, and its fields in
// declaration order (the order ast.iter_fields()/_fields defines, preserved
// through natpy_ast_dump.py's JSON object and this module's JSON parser).
//
// `span().file` is what build_ast's caller names: the JSON
// payload for an individual node carries only line/column offsets (see
// tools/natpy_ast_dump.py), not a path, since the whole document describes
// one file. Every node in a tree built from the same document shares the
// same `span().file`.
class AstNode {
public:
    AstNode(std::string kind, natpy::diagnostics::SourceSpan span)
        : kind_(std::move(kind)), span_(std::move(span)) {}

    const std::string& kind() const { return kind_; }
    const natpy::diagnostics::SourceSpan& span() const { return span_; }

    void set_field(std::string name, AstValue value) { fields_.emplace_back(std::move(name), std::move(value)); }

    // All fields, in declaration order. Rarely needed directly -- prefer
    // get()/child()/list() below -- but useful for generic walks (e.g. a
    // debug dumper) that need every field regardless of name.
    const std::vector<std::pair<std::string, AstValue>>& fields() const { return fields_; }
    // Mutable counterpart, for frontend desugaring passes that rewrite subtrees in place.
    std::vector<std::pair<std::string, AstValue>>& fields_mutable() { return fields_; }

    bool has(const std::string& field_name) const { return get(field_name) != nullptr; }

    // Returns the raw value stored at `field_name`, or nullptr if the node
    // has no such field.
    const AstValue* get(const std::string& field_name) const {
        for (const auto& [name, value] : fields_) {
            if (name == field_name) {
                return &value;
            }
        }
        return nullptr;
    }

    // The value of a field every node of this kind has, to rewrite it in place (set_field only ever appends). Throws
    // like node().
    AstValue& field(const std::string& field_name) {
        for (auto& [name, value] : fields_) {
            if (name == field_name) return value;
        }
        throw AstBuildError(kind_ + " without its '" + field_name + "' field");
    }

    // Returns the child node at `field_name`, or nullptr if the field is
    // absent, null, a list, or a scalar (i.e. this returns non-null only
    // when the field holds exactly one owned child node).
    const AstNode* child(const std::string& field_name) const {
        const AstValue* value = get(field_name);
        if (value == nullptr || !value->is_node()) {
            return nullptr;
        }
        return &value->as_node();
    }

    // The child node at `field_name`, where the grammar requires one (`BinOp.left`, `Call.func`, `If.test`). An optional
    // field (`Return.value`, `arg.annotation`, a `slice` bound) is read with child(). Throws AstBuildError if it is
    // missing, which only a tree that natpy itself built wrongly can cause.
    const AstNode& node(const std::string& field_name) const {
        const AstNode* found = child(field_name);
        if (found == nullptr) throw AstBuildError(kind_ + " without its '" + field_name + "' node");
        return *found;
    }

    // The list at `field_name`, empty for a kind of node without that field. Throws if the field is no list.
    const std::vector<AstValue>& list(const std::string& field_name) const {
        static const std::vector<AstValue> empty_list;
        const AstValue* value = get(field_name);
        return value == nullptr ? empty_list : value->as_list();
    }

    // The nodes of the list at `field_name`: every element, but for the holes of `kw_defaults` and a dict display's
    // `keys`, and the plain strings of `global`'s `names`.
    NodeRange nodes(const std::string& field_name) const;

    // Scalar convenience accessors: nullopt if the field is absent, null, or
    // not of the requested type. These cover the very common case of
    // reading a plain identifier/flag/number without touching AstValue
    // directly (e.g. `name->string_field("id")` for a Name node).
    std::optional<std::string> string_field(const std::string& field_name) const {
        const AstValue* value = get(field_name);
        if (value == nullptr || !value->is_string()) {
            return std::nullopt;
        }
        return value->as_string();
    }

    std::optional<int64_t> int_field(const std::string& field_name) const {
        const AstValue* value = get(field_name);
        if (value == nullptr || !value->is_int()) {
            return std::nullopt;
        }
        return value->as_int();
    }

    std::optional<bool> bool_field(const std::string& field_name) const {
        const AstValue* value = get(field_name);
        if (value == nullptr || !value->is_bool()) {
            return std::nullopt;
        }
        return value->as_bool();
    }

private:
    std::string kind_;
    natpy::diagnostics::SourceSpan span_;
    std::vector<std::pair<std::string, AstValue>> fields_;
};

// The tree of a bridge's JSON document (parser.h reports the `{"error": ...}` shape instead of calling this), `file`
// in every node's span. Throws json::JsonParseError if a node lacks one of its members.
AstNode build_ast(const json::JsonValue& document, const std::string& file);

// Deep-copies an AstNode subtree (every field: scalar AstValues copied by
// value, child nodes recursively cloned, list values recursively mapped,
// bytes copied). Needed by S2 to copy user annotation subtrees (e.g. a
// property getter's `-> list[dict[str, int]] | None`) into synthesized
// descriptor-class nodes (Phase B of the @property plan) -- the source tree
// is owned by the ModuleOutline and must not be aliased.
std::unique_ptr<AstNode> clone_ast_node(const AstNode& src);

// Whether `a` and `b` are the same syntax, wherever they were written.
bool same_syntax(const AstNode& a, const AstNode& b);

// True for a bare `None` literal, which CPython always parses as
// Constant(value=None) -- never a Name("None") -- confirmed by dumping
// `ast.parse("x: int | None = None")`. Shared across sema/ and codegen/.
inline bool is_none_literal(const AstNode& node) {
    return node.kind() == "Constant" && node.get("value")->is_null();
}

// What a decorator names: `d` in `@d` and in `@d(...)`.
inline const AstNode& decorator_callee(const AstNode& decorator) {
    return decorator.kind() == "Call" ? decorator.node("func") : decorator;
}

// The callee of a call, without the type arguments of `f[int](...)`.
inline const AstNode& callee_without_type_args(const AstNode& call) {
    const AstNode& func = call.node("func");
    return func.kind() == "Subscript" ? func.node("value") : func;
}

// The object at the root of a chain of attributes and subscripts: `a` in `a.b[i].c`.
inline const AstNode& access_root(const AstNode& expr) {
    const AstNode* root = &expr;
    while (root->kind() == "Attribute" || root->kind() == "Subscript") root = &root->node("value");
    return *root;
}

// How an annotation spells typing.Final (modules.md §8): not at all, as a bare `Final` (its type
// is the initializer's, inferred by S4 for a module variable or class-body constant and by S5 for
// a local), or as `Final[T]`. `typing.Final` is matched like `Final`. Shared by S2, S4, S5 and S6.
enum class FinalAnnotation { None, Bare, Subscript };
inline FinalAnnotation final_annotation_kind(const AstNode* annotation) {  // never null
    auto names_final = [](const AstNode& n) {
        if (n.kind() == "Name") return n.string_field("id").value_or("") == "Final";
        if (n.kind() == "Attribute") return n.string_field("attr").value_or("") == "Final";
        return false;
    };
    if (names_final(*annotation)) return FinalAnnotation::Bare;
    if (annotation->kind() == "Subscript") {
        if (names_final(annotation->node("value"))) return FinalAnnotation::Subscript;
    }
    return FinalAnnotation::None;
}

// The elements of an AST list that are nodes (AstNode::nodes).
class NodeRange {
public:
    explicit NodeRange(const std::vector<AstValue>& items) : items_(items) {}

    class iterator {
    public:
        using iterator_category = std::forward_iterator_tag;
        using value_type = AstNode;
        using difference_type = std::ptrdiff_t;
        using pointer = const AstNode*;
        using reference = const AstNode&;

        iterator() = default;
        iterator(const AstValue* at, const AstValue* end) : at_(at), end_(end) { skip(); }
        const AstNode& operator*() const { return at_->as_node(); }
        iterator& operator++() {
            ++at_;
            skip();
            return *this;
        }
        bool operator==(const iterator& other) const { return at_ == other.at_; }

    private:
        void skip() {
            while (at_ != end_ && !at_->is_node()) ++at_;
        }
        const AstValue* at_ = nullptr;
        const AstValue* end_ = nullptr;
    };

    iterator begin() const { return {items_.data(), items_.data() + items_.size()}; }
    iterator end() const { return {items_.data() + items_.size(), items_.data() + items_.size()}; }

private:
    const std::vector<AstValue>& items_;
};

inline NodeRange AstNode::nodes(const std::string& field_name) const { return NodeRange(list(field_name)); }

// Whether `pred` holds for a direct child of `node`, in source order of its fields.
template <typename Pred>
bool any_child(const AstNode& node, Pred&& pred) {
    for (const auto& [field, value] : node.fields()) {
        if (value.is_node() && pred(value.as_node())) return true;
        if (!value.is_list()) continue;
        for (const AstNode& child : NodeRange(value.as_list())) {
            if (pred(child)) return true;
        }
    }
    return false;
}

template <typename Visit>
void for_each_child(const AstNode& node, Visit&& visit) {
    any_child(node, [&](const AstNode& child) {
        visit(child);
        return false;
    });
}

// Calls `visit(value, field_name)` with every value that holds a direct child of `node`, which `visit` may replace.
template <typename Visit>
void for_each_child_value(AstNode& node, Visit&& visit) {
    for (auto& [field, value] : node.fields_mutable()) {
        if (value.is_node()) visit(value, field);
        if (!value.is_list()) continue;
        for (AstValue& item : value.as_list_mutable()) {
            if (item.is_node()) visit(item, field);
        }
    }
}

// The name a pattern node of a `match` binds itself, its sub-patterns' aside: `x` in `case x`, `case ... as x`, `case [*x]`
// and `case {**x}`; nullopt for any other node. S5 sees no pattern (match_lowering.h).
std::optional<std::string> captured_name(const AstNode& node);

// How a name gets bound in a scope. A function body holds no import, class or `async` construct
// (unsupported_syntax.h) and no `with` (desugar_with.h).
enum class NameBinding {
    Store,                // an assignment, `for` or walrus target, or a name a pattern captures
    Delete,               // `del x`
    ComprehensionTarget,  // a comprehension's own target
    Handler,              // `except E as x`
    Definition,           // a nested `def`
    Parameter,            // a nested `def`'s or lambda's parameter
    Global,               // declared by `global x`
    Nonlocal,             // declared by `nonlocal x`
};

// Calls `visit` once per name binding in the subtree of `node`, a statement or an expression. What belongs to a nested
// function or lambda (its parameters, defaults and body) is left out unless `nested`.
void visit_name_bindings(const AstNode& node, bool nested,
                         const std::function<void(NameBinding kind, const std::string& name)>& visit);

}  // namespace natpy::frontend
