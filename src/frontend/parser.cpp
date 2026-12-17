#include "parser.h"

#include <filesystem>

#include "json.h"
#include "parser_subprocess.h"
#ifdef NATPY_NATIVE_AST
#include "parser_native.h"
#endif

namespace natpy::frontend {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;

namespace {

// The `--ast-bridge python` fallback's helper script. The caller resolves it
// against the layout (driver.cpp's resolve_ast_dump_script, which knows where
// the executable lives); this only supplies the last-resort relative path for
// a caller that had nothing to offer.
std::string resolve_dump_ast_json_path(const std::string& dump_ast_json_path) {
    return dump_ast_json_path.empty() ? "tools/natpy_ast_dump.py" : dump_ast_json_path;
}

// Reads an `int | null` JSON field the way natpy_ast_dump.py's SyntaxError
// report shape uses for `lineno`/`col_offset`. Absent, null, or wrong-typed
// all map to nullopt -- a best-effort span is better than none, but a
// malformed field here should not itself become a second diagnostic.
std::optional<int> optional_int_field(const json::JsonValue& document, const std::string& field_name) {
    const json::JsonValue* value = document.find(field_name);
    if (value == nullptr || value->is_null() || value->type() != json::JsonType::Int) {
        return std::nullopt;
    }
    return static_cast<int>(value->as_int());
}

}  // namespace

std::optional<AstNode> parse_module(const std::string& source_path, std::vector<Diagnostic>& diagnostics,
                                     AstBridge bridge,
                                     bool verbose,
                                     const std::string& dump_ast_json_path,
                                     const std::string& python_executable,
                                     const std::string& display_path) {
    const std::string& span_file = display_path.empty() ? source_path : display_path;
    std::string json_text;
    try {
        const std::string resolved_dump_ast_json_path = resolve_dump_ast_json_path(dump_ast_json_path);
        if (bridge == AstBridge::Python) {
            json_text = dump_ast_json(source_path, resolved_dump_ast_json_path, python_executable, verbose);
        } else {
#ifdef NATPY_NATIVE_AST
            json_text = dump_ast_json_native(source_path, verbose);
#else
            diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                      "the native AST bridge is not available in this build "
                                      "(rebuilt with NATPY_NATIVE_AST=ON, or pass --ast-bridge python)",
                                      SourceSpan(span_file));
            return std::nullopt;
#endif
        }
    } catch (const std::exception& e) {
        // dump_ast_json() only throws when the subprocess could not even be
        // launched (see parser_subprocess.cpp) -- a genuine bridge failure,
        // not a NatPy-source syntax error (that case is reported as a
        // SyntaxError JSON document instead, handled below).
        diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                  std::string("could not run the CPython AST bridge: ") + e.what(),
                                  SourceSpan(span_file));
        return std::nullopt;
    }

    // Sniff the top-level shape before handing off to ast.h's builder: a
    // successful parse and natpy_ast_dump.py's `{"error": "SyntaxError",
    // ...}` report are both valid JSON, but only one of them is an AST node
    // build_ast_from_json knows how to walk. Parsing the JSON text here and
    // again inside build_ast_from_json on the success path is a small
    // redundancy traded for keeping ast.h's public surface free of the
    // internal json:: type (see ast.h's header comment).
    json::JsonValue document;
    try {
        document = json::parse(json_text);
    } catch (const json::JsonParseError& e) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                  std::string("the CPython AST bridge produced malformed JSON: ") + e.what(),
                                  SourceSpan(span_file));
        return std::nullopt;
    }

    // Generic over the error *kind* string on purpose: "SyntaxError" is the
    // original (and still most common) case, but the bridge also reports
    // e.g. "OverflowError" for a non-finite float literal (`1e400`,
    // known-gaps.md) -- every kind carries the identical {message, lineno,
    // col_offset} shape and maps to the same ordinary source-attributed
    // Stage::Parse diagnostic, so there is nothing kind-specific to branch
    // on here.
    const json::JsonValue* error_field = document.find("error");
    if (error_field != nullptr && error_field->type() == json::JsonType::String) {
        const json::JsonValue* message_field = document.find("message");

        // CPython places an error about the file as a whole (an encoding declaration naming an unknown codec) at
        // line 0, offset -1: no position, which the span leaves out rather than printing.
        SourceSpan span(span_file);
        span.line = optional_int_field(document, "lineno");
        if (span.line.has_value() && *span.line < 1) span.line.reset();
        span.column = optional_int_field(document, "col_offset");
        if (!span.line.has_value() || (span.column.has_value() && *span.column < 0)) span.column.reset();

        std::string message =
            (message_field != nullptr && message_field->type() == json::JsonType::String)
                ? message_field->as_string()
                : "syntax error";

        diagnostics.emplace_back(Severity::Error, Stage::Parse, message, span);
        return std::nullopt;
    }

    try {
        return build_ast_from_json(json_text, span_file);
    } catch (const AstBuildError& e) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                  std::string("could not build an AST from the bridge's output: ") + e.what(),
                                  SourceSpan(span_file));
        return std::nullopt;
    }
}

}  // namespace natpy::frontend
