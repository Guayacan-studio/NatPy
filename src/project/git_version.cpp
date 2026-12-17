// git_version.cpp -- see git_version.h.

#include "git_version.h"

#include <cctype>
#include <string_view>
#include <vector>

#include "../backend/process.h"
#include "../package/pep.h"

namespace natpy::project {

namespace {

std::string_view trim(std::string_view text) {
    while (!text.empty() && std::isspace(static_cast<unsigned char>(text.front())) != 0) text.remove_prefix(1);
    while (!text.empty() && std::isspace(static_cast<unsigned char>(text.back())) != 0) text.remove_suffix(1);
    return text;
}

bool starts_with(std::string_view text, std::string_view prefix) { return text.substr(0, prefix.size()) == prefix; }

// run_process merges stdout and stderr, so git's advice (`warning: ...`, `hint: ...`) can precede or follow the
// answer: the answer is the last line that is neither. After a failure run_process appends the command line it ran
// under a `[natpy backend] command failed` banner, which is not git's.
std::string last_answer_line(std::string_view output) {
    output = output.substr(0, output.find("[natpy backend] command failed"));
    std::string answer;
    while (!output.empty()) {
        const std::size_t end = output.find('\n');
        const std::string_view line = trim(output.substr(0, end));
        if (!line.empty() && !starts_with(line, "warning:") && !starts_with(line, "hint:")) answer = std::string(line);
        if (end == std::string_view::npos) break;
        output.remove_prefix(end + 1);
    }
    return answer;
}

}  // namespace

std::optional<std::string> git_describe_version(const std::string& dir, bool verbose, std::string& error,
                                                std::string& warning) {
    backend::ProcessOptions options;
    options.verbose = verbose;
    options.cwd = dir;
    options.unset_env = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"};
    options.env = {{"GIT_OPTIONAL_LOCKS", "0"}, {"LC_ALL", "C"}};
    const backend::ProcessResult result =
        backend::run_process({"git", "describe", "--tags", "--always", "--dirty"}, options);

    if (result.exit_code == 127 || !result.spawn_error.empty()) {
        error = "`--lib-version git` needs git on PATH" +
                (result.spawn_error.empty() ? std::string() : " (" + result.spawn_error + ")");
        return std::nullopt;
    }
    const std::string answer = last_answer_line(result.output);
    if (result.exit_code != 0) {
        error = "git describe failed in " + dir + " (exit " + std::to_string(result.exit_code) + ")" +
                (answer.empty() ? std::string() : ": " + answer);
        return std::nullopt;
    }
    if (answer.empty()) {
        error = "git describe printed nothing in " + dir;
        return std::nullopt;
    }

    std::string mapping_error;
    const std::optional<std::string> version = package::version_from_git_describe(answer, &mapping_error);
    if (!version.has_value()) {
        error = "the output of git describe cannot be a version: " + mapping_error;
        return std::nullopt;
    }
    if (version->rfind("0+g", 0) == 0) {
        warning = "no tag is reachable from the current commit in " + dir + ", so the version is " + *version +
                  "; fetch the tags (git fetch --tags)";
    }
    return version;
}

}  // namespace natpy::project
