#include "render.h"
#include <filesystem>
#include <fstream>

#include "../frontend/json.h"

namespace natpy::diagnostics {

void render_human(const std::vector<Diagnostic>& diagnostics, std::ostream& out, const natpy::cli::Style& style,
                  bool verbose) {
    using natpy::cli::Icon;
    using natpy::cli::Tone;
    for (const Diagnostic& diag : diagnostics) {
        if (diag.span.has_value()) {
            std::string location = diag.span->file;
            if (diag.span->line.has_value()) {
                location += ":" + std::to_string(*diag.span->line);
                if (diag.span->column.has_value()) location += ":" + std::to_string(*diag.span->column);
            }
            out << style.paint(location + ":", Tone::Location) << " ";
        }
        Tone tone = Tone::Note;
        Icon icon = Icon::Note;
        if (diag.severity == Severity::Error) {
            tone = Tone::Error;
            icon = Icon::Error;
        } else if (diag.severity == Severity::Warning) {
            tone = Tone::Warning;
            icon = Icon::Warning;
        }
        out << style.icon(icon) << style.paint(std::string(severity_name(diag.severity)) + ":", tone) << " "
            << diag.message << " " << style.paint("[" + std::string(stage_name(diag.stage)) + "]", Tone::Dim)
            << "\n";
        if (verbose && diag.span.has_value() && diag.span->line.has_value()) {
            const int target = *diag.span->line;
            std::ifstream src(diag.span->file);
            std::string line;
            for (int number = 1; number <= target + 1 && std::getline(src, line); ++number) {
                if (number < target - 1) continue;
                if (number == target) {
                    out << style.paint("  " + line + " <--", Tone::Location) << "\n";
                } else {
                    out << style.paint("  " + line, Tone::Dim) << "\n";
                }
            }
        }
    }
}

void render_msvc(const std::vector<Diagnostic>& diagnostics, std::ostream& out) {
    for (const Diagnostic& diag : diagnostics) {
        if (diag.span.has_value() && !diag.span->file.empty()) {
            std::error_code ec;
            const std::filesystem::path absolute = std::filesystem::absolute(diag.span->file, ec);
            out << (ec ? diag.span->file : absolute.lexically_normal().string());
            if (diag.span->line.has_value()) {
                out << "(" << *diag.span->line;
                if (diag.span->column.has_value()) out << "," << *diag.span->column;
                out << ")";
            }
        } else {
            out << "natpy";
        }
        out << ": " << severity_name(diag.severity) << " NP000" << static_cast<int>(diag.stage) + 1 << ": "
            << diag.message << " [" << stage_name(diag.stage) << "]\n";
    }
}

void render_json(const std::vector<Diagnostic>& diagnostics, std::ostream& out) {
    for (const Diagnostic& diag : diagnostics) {
        out << "{\"schema_version\":" << kDiagnosticSchemaVersion;
        out << ",\"severity\":";
        out << frontend::json::json_quote(severity_name(diag.severity));
        out << ",\"stage\":";
        out << frontend::json::json_quote(stage_name(diag.stage));
        out << ",\"message\":";
        out << frontend::json::json_quote(diag.message);
        if (diag.span.has_value()) {
            out << ",\"file\":";
            out << frontend::json::json_quote(diag.span->file);
            if (diag.span->line.has_value()) {
                out << ",\"line\":" << *diag.span->line;
            }
            if (diag.span->column.has_value()) {
                out << ",\"col\":" << *diag.span->column;
            }
            if (diag.span->end_line.has_value()) {
                out << ",\"end_line\":" << *diag.span->end_line;
            }
            if (diag.span->end_column.has_value()) {
                out << ",\"end_col\":" << *diag.span->end_column;
            }
        }
        out << "}\n";
    }
}

void render(const std::vector<Diagnostic>& diagnostics, const std::string& error_format, std::ostream& out,
            const natpy::cli::Style& style, bool verbose) {
    if (error_format == "json") {
        render_json(diagnostics, out);
    } else if (error_format == "msvc") {
        render_msvc(diagnostics, out);
    } else {
        render_human(diagnostics, out, style, verbose);
    }
}

}  // namespace natpy::diagnostics
