#include "parser_subprocess.h"

#include "../backend/process.h"

namespace natpy::frontend {

namespace {

// The host interpreter's command: python.org's Windows installer and virtual environments there have no `python3`.
#if defined(_WIN32)
const std::string kHostPython = "python";
#else
const std::string kHostPython = "python3";
#endif

}  // namespace

std::string dump_ast_json(const std::string& source_path, const std::string& dump_ast_json_path, bool verbose) {
    backend::ProcessOptions options;
    options.verbose = verbose;
    const backend::ProcessResult result =
        backend::run_process({kHostPython, dump_ast_json_path, source_path}, options);
    if (!result.spawn_error.empty()) throw ParserSubprocessError(result.spawn_error);
    // 3: the script reports a source it cannot parse, as a JSON document too (tools/natpy_ast_dump.py).
    if (result.exit_code != 0 && result.exit_code != 3) {
        throw ParserSubprocessError(kHostPython + " exited with status " + std::to_string(result.exit_code) +
                                    ": " + result.output);
    }
    // The document is one line; run_process may append a report of the failed command after it.
    return result.output.substr(0, result.output.find('\n'));
}

}  // namespace natpy::frontend
