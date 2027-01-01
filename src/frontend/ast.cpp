#include "ast.h"

#include "json.h"

namespace natpy::frontend {

namespace {

// Undoes the writer side's `emit_escaped_latin1` (parser_native.cpp): a
// `b"..."` literal's raw byte data is transported as a JSON string where
// each original byte value (0-255) was encoded as its own Unicode code
// point (`\u00XX` for any byte >= 0x80), i.e. a latin-1 decode. The JSON
// parser (json.cpp) then re-encodes every `\uXXXX` escape back to real
// UTF-8 on the way out (correct behavior for an ordinary JSON string) --
// so a byte like 0xff round-trips through `ÿ` and comes back out as
// the two-byte UTF-8 sequence 0xC3 0xBF, not the single original byte.
// This decodes that UTF-8 back into one output byte per input code point,
// completing the round trip: every code point comes from one latin-1 byte, so
// it is at most 0xFF and takes one or two UTF-8 bytes.
std::string decode_latin1_bytes_marker(const std::string& utf8) {
    std::string out;
    out.reserve(utf8.size());
    size_t i = 0;
    while (i < utf8.size()) {
        unsigned char c = static_cast<unsigned char>(utf8[i]);
        if (c < 0x80) {
            out.push_back(static_cast<char>(c));
            i += 1;
        } else {
            unsigned char c1 = static_cast<unsigned char>(utf8[i + 1]);
            out.push_back(static_cast<char>(((c & 0x1F) << 6) | (c1 & 0x3F)));
            i += 2;
        }
    }
    return out;
}

AstValue number_value(double value, const std::string& big_int_digits) {
    AstValue v(value);
    v.set_big_int_digits(big_int_digits);
    return v;
}

// Deep-copies one AstValue, recursively (see clone_ast_node in ast.h).
AstValue clone_ast_value(const AstValue& value) {
    if (value.is_null()) return AstValue();
    if (value.is_bool()) return AstValue(value.as_bool());
    if (value.is_int()) return AstValue(value.as_int());
    if (value.is_double()) return number_value(value.as_double(), value.big_int_digits());
    if (value.is_string()) return AstValue(value.as_string());
    if (value.is_bytes()) return AstValue(AstValue::BytesTag{value.as_bytes()});
    if (value.is_node()) return AstValue(clone_ast_node(value.as_node()));
    std::vector<AstValue> items;
    items.reserve(value.as_list().size());
    for (const AstValue& item : value.as_list()) items.push_back(clone_ast_value(item));
    return AstValue(std::move(items));
}

// A line or column, null in a node without a position.
std::optional<int> optional_int(const json::JsonValue& value) {
    if (value.is_null()) return std::nullopt;
    return static_cast<int>(value.as_int());
}

AstNode convert_node(const json::JsonValue& node_json, const std::string& file);

AstValue convert_value(const json::JsonValue& value, const std::string& file);

AstValue convert_list(const json::JsonArray& array, const std::string& file) {
    std::vector<AstValue> items;
    items.reserve(array.size());
    for (const json::JsonValue& item : array) items.push_back(convert_value(item, file));
    return AstValue(std::move(items));
}

AstValue convert_value(const json::JsonValue& value, const std::string& file) {
    switch (value.type()) {
        case json::JsonType::Null:
            return AstValue();
        case json::JsonType::Bool:
            return AstValue(value.as_bool());
        case json::JsonType::Int:
            return AstValue(value.as_int());
        case json::JsonType::Double:
            return number_value(value.as_double(), value.big_int_digits());
        case json::JsonType::String:
            return AstValue(value.as_string());
        case json::JsonType::Array:
            return convert_list(value.as_array(), file);
        default:  // an object
            // `{"__bytes__": "..."}` holds the raw data of a `b"..."` literal, which tells it from a str literal;
            // every other object is a node.
            if (const json::JsonValue* bytes = value.find("__bytes__")) {
                return AstValue(AstValue::BytesTag{decode_latin1_bytes_marker(bytes->as_string())});
            }
            return AstValue(std::make_unique<AstNode>(convert_node(value, file)));
    }
}

AstNode convert_node(const json::JsonValue& node_json, const std::string& file) {
    natpy::diagnostics::SourceSpan span(file);
    span.line = optional_int(node_json.at("lineno"));
    span.column = optional_int(node_json.at("col_offset"));
    span.end_line = optional_int(node_json.at("end_lineno"));
    span.end_column = optional_int(node_json.at("end_col_offset"));

    AstNode node(node_json.at("kind").as_string(), std::move(span));
    for (const auto& [name, field_value] : node_json.at("fields").as_object()) {
        node.set_field(name, convert_value(field_value, file));
    }
    return node;
}

}  // namespace

AstNode build_ast(const json::JsonValue& document, const std::string& file) { return convert_node(document, file); }

bool AstValue::operator==(const AstValue& other) const {
    if (is_node() && other.is_node()) return same_syntax(as_node(), other.as_node());
    return storage_ == other.storage_ && big_int_digits_ == other.big_int_digits_;
}

bool same_syntax(const AstNode& a, const AstNode& b) { return a.kind() == b.kind() && a.fields() == b.fields(); }

std::unique_ptr<AstNode> clone_ast_node(const AstNode& src) {
    auto clone = std::make_unique<AstNode>(src.kind(), src.span());
    for (const auto& [field_name, value] : src.fields()) {
        clone->set_field(field_name, clone_ast_value(value));
    }
    return clone;
}

std::optional<std::string> captured_name(const AstNode& node) {
    const std::string& k = node.kind();
    if (k == "MatchAs" || k == "MatchStar") return node.string_field("name");
    return k == "MatchMapping" ? node.string_field("rest") : std::nullopt;
}

namespace {

void walk_name_bindings(const AstNode& node, bool nested, bool comprehension_target,
                        const std::function<void(NameBinding, const std::string&)>& visit) {
    const std::string& k = node.kind();
    if (k == "Name") {
        const AstNode& ctx = node.node("ctx");
        if (ctx.kind() == "Load") return;
        visit(comprehension_target   ? NameBinding::ComprehensionTarget
              : ctx.kind() == "Del" ? NameBinding::Delete
                                     : NameBinding::Store,
              node.string_field("id").value_or(""));
        return;
    }
    if (k == "FunctionDef" || k == "Lambda") {
        if (k == "FunctionDef") visit(NameBinding::Definition, node.string_field("name").value_or(""));
        if (!nested) return;
    } else if (k == "arg") {
        visit(NameBinding::Parameter, node.string_field("arg").value_or(""));
    } else if (k == "ExceptHandler") {
        if (std::optional<std::string> name = node.string_field("name")) visit(NameBinding::Handler, *name);
    } else if (const std::optional<std::string> captured = captured_name(node)) {
        visit(NameBinding::Store, *captured);
    } else if (k == "Global" || k == "Nonlocal") {
        const NameBinding kind = k == "Global" ? NameBinding::Global : NameBinding::Nonlocal;
        for (const AstValue& v : node.list("names")) visit(kind, v.as_string());
        return;
    }
    for (const auto& [field, value] : node.fields()) {
        const bool target = comprehension_target || (k == "comprehension" && field == "target");
        if (value.is_node()) {
            walk_name_bindings(value.as_node(), nested, target, visit);
        } else if (value.is_list()) {
            for (const AstValue& v : value.as_list()) {
                if (v.is_node()) walk_name_bindings(v.as_node(), nested, target, visit);
            }
        }
    }
}

}  // namespace

void visit_name_bindings(const AstNode& node, bool nested,
                         const std::function<void(NameBinding, const std::string&)>& visit) {
    walk_name_bindings(node, nested, /*comprehension_target=*/false, visit);
}

}  // namespace natpy::frontend
