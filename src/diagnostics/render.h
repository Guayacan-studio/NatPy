// render.h -- the two diagnostic renderers required by
// docs/04-compiler-internals/cli.md §2's `--error-format human|json`:
//   - render_human: text, one diagnostic per block, colored and iconed when the
//     `Style` is enabled (cli/terminal.h), with a source excerpt under -v.
//   - render_json: one JSON object per diagnostic, one per line -- "consumed
//     by the test harness and editors" per cli.md, so the schema is kept
//     simple and stable.
#pragma once

#include <ostream>
#include <string>
#include <vector>

#include "../cli/terminal.h"
#include "diagnostic.h"

namespace natpy::diagnostics {

// Human-readable rendering, one diagnostic per block, in the shape:
//
//   file.py:7:5: error: message here
//
// or, for a file-level diagnostic with no span:
//
//   file.py: error: message here
//
// (loosely modeled on clang/rustc's `file:line:col: severity: message`
// convention). A disabled `style` gives exactly that text; an enabled one adds
// color and an icon before the severity, keeping `file:line:col:` first so
// terminals and editors still recognize it (cli.md `--color`). `verbose` adds
// the line before, the line and the line after, the line marked `<--`.
void render_human(const std::vector<Diagnostic>& diagnostics, std::ostream& out, const natpy::cli::Style& style,
                  bool verbose = false);

// Machine-readable rendering: one JSON object per diagnostic, one per line
// (JSON Lines, not a JSON array -- easy to stream and to `grep`/parse line by
// line in a test harness). Per diagnostic:
//
//   {"severity":"error","stage":"parse","message":"...","file":"...","line":1,"col":5}
//
// `file` is always present; `line`/`col` are omitted entirely when the
// diagnostic has no span (rather than emitted as `null`), and `end_line`/
// `end_col` are included only when present. This keeps the common case
// (span-less or point diagnostics) compact while still allowing a range when
// the diagnostic has one.
void render_json(const std::vector<Diagnostic>& diagnostics, std::ostream& out);

// MSBuild's canonical form, `file(line,col): error NP000<n>: message` with an absolute file, so a regeneration step
// in a Visual Studio project lists the diagnostic in the Error List and jumps to the `.py` (visual-studio.md §6).
void render_msvc(const std::vector<Diagnostic>& diagnostics, std::ostream& out);

// Renders in the form `--error-format` names: human, json or msvc. `style` and `verbose` are the human one's.
void render(const std::vector<Diagnostic>& diagnostics, const std::string& error_format, std::ostream& out,
            const natpy::cli::Style& style, bool verbose);

}  // namespace natpy::diagnostics
