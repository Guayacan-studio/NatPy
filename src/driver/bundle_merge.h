// bundle_merge.h -- `natpy --bundle-merge` (docs/04-compiler-internals/library-bundles.md §5.4a).
#pragma once

#include "../cli/config.h"
#include "driver.h"

namespace natpy::driver {

// Merges the slots of the bundles named as inputs, which must be of one producer build and differ in target and backend
// only, into one bundle under `-o`.
RunResult run_bundle_merge(const cli::Config& config);

}  // namespace natpy::driver
