#include "parser_subprocess.h"

#include "../backend/process.h"

namespace natpy::frontend {

std::string dump_ast_json(const std::string& source_path,
                           const std::string& dump_ast_json_path,
                           const std::string& python_executable,
                           bool verbose) {
    backend::ProcessOptions options;
    options.verbose = verbose;
    const backend::ProcessResult result =
        backend::run_process({python_executable, dump_ast_json_path, source_path}, options);
    if (!result.spawn_error.empty()) throw ParserSubprocessError(result.spawn_error);
    // 3: the script reports a source it cannot parse, as a JSON document too (tools/natpy_ast_dump.py).
    if (result.exit_code != 0 && result.exit_code != 3) {
        throw ParserSubprocessError(python_executable + " exited with status " + std::to_string(result.exit_code) +
                                    ": " + result.output);
    }
    // The document is one line; run_process may append a report of the failed command after it.
    return result.output.substr(0, result.output.find('\n'));
}

}  // namespace natpy::frontend
