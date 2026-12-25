// log.h -- the `-v` log line of the driver's stages.
#pragma once

#include <iostream>
#include <mutex>
#include <string>

#include "../cli/config.h"
#include "../cli/terminal.h"

namespace natpy::driver {

// The stages log from the -j worker threads: one lock, so lines never interleave.
inline void verbose_log(const cli::Config& config, const std::string& message) {
    static std::mutex mutex;
    if (!config.verbose) return;
    std::lock_guard<std::mutex> lock(mutex);
    std::cerr << cli::decorate_log_line(message, cli::terminal_style()) << "\n";
}

}  // namespace natpy::driver
