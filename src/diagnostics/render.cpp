#include "render.h"
#include <filesystem>
#include <fstream>
#include <string_view>

namespace natpy::diagnostics {

namespace {

// Minimal JSON string escaping sufficient for diagnostic messages and file
// paths: control characters, quotes, and backslashes. Not a general-purpose
// RFC 8259 escaper (no attempt at, e.g., lone surrogate handling), matching
// the "small, self-contained, scoped to what we actually emit" brief given
// for the JSON parser in ast.h/json.h.
void write_json_escaped(std::ostream& out, const std::string& value) {
    out << '"';
    for (unsigned char c : value) {
        switch (c) {
            case '"':
                out << "\\\"";
                break;
            case '\\':
                out << "\\\\";
                break;
            case '\b':
                out << "\\b";
                break;
            case '\f':
                out << "\\f";
                break;
            case '\n':
                out << "\\n";
                break;
            case '\r':
                out << "\\r";
                break;
            case '\t':
                out << "\\t";
                break;
            default:
                if (c < 0x20) {
                    static const char* hex_digits = "0123456789abcdef";
                    out << "\\u00" << hex_digits[(c >> 4) & 0xF] << hex_digits[c & 0xF];
                } else {
                    out << static_cast<char>(c);
                }
        }
    }
    out << '"';
}

}  // namespace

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
        write_json_escaped(out, severity_name(diag.severity));
        out << ",\"stage\":";
        write_json_escaped(out, stage_name(diag.stage));
        out << ",\"message\":";
        write_json_escaped(out, diag.message);
        if (diag.span.has_value()) {
            out << ",\"file\":";
            write_json_escaped(out, diag.span->file);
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

}  // namespace natpy::diagnostics
