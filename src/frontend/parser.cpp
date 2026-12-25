#include "parser.h"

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

std::string dump_ast(AstBridge bridge, const std::string& source_path, const std::string& dump_ast_json_path,
                     bool verbose) {
    if (bridge == AstBridge::Python) return dump_ast_json(source_path, dump_ast_json_path, verbose);
#ifdef NATPY_NATIVE_AST
    return dump_ast_json_native(source_path, verbose);
#else
    throw ParserSubprocessError("this build has no native one (rebuild with NATPY_NATIVE_AST=ON, or pass --ast-bridge python)");
#endif
}

}  // namespace

std::optional<AstNode> parse_module(const std::string& source_path, std::vector<Diagnostic>& diagnostics,
                                     AstBridge bridge, bool verbose, const std::string& dump_ast_json_path,
                                     const std::string& display_path) {
    SourceSpan span(display_path);
    try {
        const json::JsonValue document = json::parse(dump_ast(bridge, source_path, dump_ast_json_path, verbose));
        // `{"error": <kind>, "message", "lineno", "col_offset"}` instead of a tree: a source the bridge cannot parse.
        if (document.find("error") == nullptr) return build_ast(document, display_path);

        // An error about the file as a whole has no position: null, or CPython's line 0 for an encoding declaration
        // that names an unknown codec.
        if (const int64_t line = document.at("lineno").as_int(); line > 0) {
            span.line = static_cast<int>(line);
            span.column = static_cast<int>(document.at("col_offset").as_int());
        }
        diagnostics.emplace_back(Severity::Error, Stage::Parse, document.at("message").as_string(), span);
    } catch (const std::exception& e) {
        diagnostics.emplace_back(Severity::Error, Stage::Internal, std::string("the CPython AST bridge failed: ") + e.what(),
                                 span);
    }
    return std::nullopt;
}

}  // namespace natpy::frontend
