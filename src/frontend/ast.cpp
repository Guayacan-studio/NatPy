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
// This decodes that UTF-8 back into one output byte per input code point
// (every code point here is guaranteed <= 0xFF by construction, since it
// originated from a single latin-1 byte), completing the round trip.
std::string decode_latin1_bytes_marker(const std::string& utf8) {
    std::string out;
    out.reserve(utf8.size());
    size_t i = 0;
    while (i < utf8.size()) {
        unsigned char c = static_cast<unsigned char>(utf8[i]);
        if (c < 0x80) {
            out.push_back(static_cast<char>(c));
            i += 1;
        } else if ((c >> 5) == 0x6 && i + 1 < utf8.size()) {
            unsigned char c1 = static_cast<unsigned char>(utf8[i + 1]);
            uint32_t cp = (static_cast<uint32_t>(c & 0x1F) << 6) | (c1 & 0x3F);
            out.push_back(static_cast<char>(cp & 0xFF));
            i += 2;
        } else {
            // Not a genuine latin-1 marker (a code point above 0xFF, which
            // this encoding never produces) -- pass the byte through
            // verbatim rather than crash on malformed input.
            out.push_back(static_cast<char>(c));
            i += 1;
        }
    }
    return out;
}

AstValue clone_ast_value(const AstValue& value);

// Deep-copies one AstValue, recursively (see clone_ast_node in ast.h).
AstValue clone_ast_value(const AstValue& value) {
    if (value.is_null()) return AstValue();
    if (value.is_bool()) return AstValue(value.as_bool());
    if (value.is_int()) return AstValue(value.as_int());
    if (value.is_double()) {
        AstValue v(value.as_double());
        v.set_big_int_digits(value.big_int_digits());
        return v;
    }
    if (value.is_string()) return AstValue(value.as_string());
    if (value.is_bytes()) return AstValue(AstValue::BytesTag{value.as_bytes()});
    if (value.is_node()) return AstValue(clone_ast_node(value.as_node()));
    if (value.is_list()) {
        std::vector<AstValue> items;
        items.reserve(value.as_list().size());
        for (const AstValue& item : value.as_list()) items.push_back(clone_ast_value(item));
        return AstValue(std::move(items));
    }
    return AstValue();
}

// Reads an optional integer field (line/col offsets are `int | null` in
// natpy_ast_dump.py's output). `nullptr` (field absent) and JSON `null` both
// map to nullopt.
std::optional<int> optional_int(const json::JsonValue* value) {
    if (value == nullptr || value->is_null()) {
        return std::nullopt;
    }
    if (value->type() == json::JsonType::Int) {
        return static_cast<int>(value->as_int());
    }
    if (value->type() == json::JsonType::Double) {
        return static_cast<int>(value->as_double());
    }
    throw AstBuildError("expected an integer or null for a line/column field");
}

AstValue convert_value(const json::JsonValue& value, const std::string& file);

AstNode convert_node(const json::JsonValue& node_json, const std::string& file) {
    if (node_json.type() != json::JsonType::Object) {
        throw AstBuildError("expected an AST node object");
    }
    const json::JsonValue* kind = node_json.find("kind");
    if (kind == nullptr || kind->type() != json::JsonType::String) {
        throw AstBuildError("AST node JSON is missing a string 'kind' field");
    }

    natpy::diagnostics::SourceSpan span(file);
    span.line = optional_int(node_json.find("lineno"));
    span.column = optional_int(node_json.find("col_offset"));
    span.end_line = optional_int(node_json.find("end_lineno"));
    span.end_column = optional_int(node_json.find("end_col_offset"));

    AstNode node(kind->as_string(), std::move(span));

    const json::JsonValue* fields = node_json.find("fields");
    if (fields != nullptr) {
        if (fields->type() != json::JsonType::Object) {
            throw AstBuildError("AST node 'fields' is not an object");
        }
        for (const auto& [name, field_value] : fields->as_object()) {
            node.set_field(name, convert_value(field_value, file));
        }
    }
    return node;
}

AstValue convert_value(const json::JsonValue& value, const std::string& file) {
    switch (value.type()) {
        case json::JsonType::Null:
            return AstValue();
        case json::JsonType::Bool:
            return AstValue(value.as_bool());
        case json::JsonType::Int:
            return AstValue(value.as_int());
        case json::JsonType::Double: {
            AstValue v(value.as_double());
            v.set_big_int_digits(value.big_int_digits());
            return v;
        }
        case json::JsonType::String:
            return AstValue(value.as_string());
        case json::JsonType::Array: {
            std::vector<AstValue> items;
            items.reserve(value.as_array().size());
            for (const auto& item : value.as_array()) {
                items.push_back(convert_value(item, file));
            }
            return AstValue(std::move(items));
        }
        case json::JsonType::Object: {
            // A `{"__bytes__": "..."}` marker (natpy_ast_dump.py's encoding
            // of a `b"..."` literal's raw byte data, distinguishing it from
            // an otherwise-identical str literal) is not an AST node -- it
            // has no "kind"/"fields" shape -- so it's intercepted here
            // before falling through to the generic node case below.
            const json::JsonValue* bytes_marker = value.find("__bytes__");
            if (bytes_marker != nullptr && bytes_marker->type() == json::JsonType::String) {
                return AstValue(AstValue::BytesTag{decode_latin1_bytes_marker(bytes_marker->as_string())});
            }
            // Every other object in a natpy_ast_dump.py payload other than
            // the top-level {"error": ...} shape (which parser.h intercepts
            // before reaching here) is itself an AST node.
            return AstValue(std::make_unique<AstNode>(convert_node(value, file)));
        }
    }
    throw AstBuildError("unreachable JSON value type");
}

}  // namespace

AstNode build_ast_from_json(const std::string& json_text, const std::string& file) {
    json::JsonValue document;
    try {
        document = json::parse(json_text);
    } catch (const json::JsonParseError& e) {
        throw AstBuildError(std::string("failed to parse AST JSON: ") + e.what());
    }
    return convert_node(document, file);
}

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
