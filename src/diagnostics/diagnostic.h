// diagnostic.h -- the shared diagnostic model every pipeline stage reports
// through, per docs/04-compiler-internals/pipeline.md ("Diagnostics are
// artifacts too") and docs/04-compiler-internals/cli.md §2 ("Diagnostics and
// reporting"). This header is intentionally small and stable: later phases
// (S2 outline extraction onward) are handed this exact shape and must not
// need to guess at it.
#pragma once

#include <optional>
#include <string>
#include <vector>

namespace natpy::diagnostics {

// The `schema_version` field emitted on every JSON diagnostic (cli.md §4a,
// render_json in render.cpp). Monotonically increasing; bump this constant
// (and only this constant) on a future breaking schema change so the bump is
// a one-line change rather than a hunt for a hardcoded literal.
constexpr int kDiagnosticSchemaVersion = 1;

// Severity of a single diagnostic. `Error` and `Warning` are the two kinds
// cli.md's `-W<name>` / `-Werror` machinery cares about; keeping the enum
// open-ended (rather than a bool) leaves room for `Note` (e.g. "previous
// definition here") without changing every call site later.
enum class Severity {
    Error,
    Warning,
    Note,
};

// Which pipeline stage (pipeline.md §2/§4) produced the diagnostic. This
// maps onto cli.md §4's exit-code categories: a `Parse` diagnostic is a
// syntax error (exit 1), `Internal` is a NatPy assertion failure / bug
// (exit 4), `Backend` is an external C++ compiler failure (exit 3), `Config`
// is a project-file (`pyproject.toml`) error reported before any pipeline
// stage runs (exit 2), and the remaining stages are all "compilation error"
// (exit 1) territory.
enum class Stage {
    Parse,     // S1
    Outline,   // S2
    Graph,     // S3
    Resolve,   // S4
    Check,     // S5
    Codegen,   // S6a/S6b
    Backend,   // S7 (external C++ compiler / linker)
    Config,    // pyproject.toml / project-mode configuration (before S0)
    Internal,  // NatPy-side bug (assertion failure, subprocess crash, ...)
};

// A location in a source file. Every field but `file` is optional because
// some diagnostics are file-level (e.g. "module not found") rather than
// pinned to a specific span, and CPython's AST itself reports `lineno` /
// `col_offset` as nullable for certain synthetic nodes (see
// tools/natpy_ast_dump.py's docstring). `end_line` / `end_col` are omitted
// (nullopt) whenever the diagnostic has no meaningful range, e.g. a
// single-point error.
struct SourceSpan {
    std::string file;
    std::optional<int> line;
    std::optional<int> column;
    std::optional<int> end_line;
    std::optional<int> end_column;

    SourceSpan() = default;
    explicit SourceSpan(std::string file_) : file(std::move(file_)) {}
    SourceSpan(std::string file_, int line_, int column_)
        : file(std::move(file_)), line(line_), column(column_) {}
};

// One diagnostic: what stage produced it, how severe it is, the message,
// and (optionally) where in the source it points.
struct Diagnostic {
    Severity severity;
    Stage stage;
    std::string message;
    std::optional<SourceSpan> span;

    Diagnostic(Severity severity_, Stage stage_, std::string message_,
               std::optional<SourceSpan> span_ = std::nullopt)
        : severity(severity_), stage(stage_), message(std::move(message_)), span(std::move(span_)) {}
};

// The collector every stage accumulates into. A plain `std::vector<Diagnostic>`
// passed by reference is the idiomatic, dependency-free choice here (no
// custom sink type to learn) -- later phases should keep threading
// `std::vector<Diagnostic>&` through their APIs to match `parser.h`'s
// `parse_module`.
using DiagnosticSink = std::vector<Diagnostic>;

inline bool has_errors(const DiagnosticSink& diagnostics) {
    for (const Diagnostic& diagnostic : diagnostics) {
        if (diagnostic.severity == Severity::Error) return true;
    }
    return false;
}

// Renders `stage` as the lowercase token used in JSON diagnostics
// (render_json in render.h) and as a natural-language stage name for human
// output.
inline const char* stage_name(Stage stage) {
    switch (stage) {
        case Stage::Parse:
            return "parse";
        case Stage::Outline:
            return "outline";
        case Stage::Graph:
            return "graph";
        case Stage::Resolve:
            return "resolve";
        case Stage::Check:
            return "check";
        case Stage::Codegen:
            return "codegen";
        case Stage::Backend:
            return "backend";
        case Stage::Config:
            return "config";
        case Stage::Internal:
            break;
    }
    return "internal";
}

// Renders `severity` as the lowercase token used in JSON diagnostics and in
// the `file:line:col: <severity>: message` human shape.
inline const char* severity_name(Severity severity) {
    switch (severity) {
        case Severity::Error:
            break;
        case Severity::Warning:
            return "warning";
        case Severity::Note:
            return "note";
    }
    return "error";
}

}  // namespace natpy::diagnostics
