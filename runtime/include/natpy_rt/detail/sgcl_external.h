#pragma once

// The one way the runtime includes SGCL: its state lives in the `builtins` owner like the runtime's own
// (shared-libraries.md I1), so every image of a process shares one collector. detail/state_impl.h defines it.

#include "../export.h"

#define SGCL_API NATPY_RT_API
// The hook codegen emits on the topmost class of a `__del__` hierarchy (dunder-methods.md §1).
#define SGCL_FINALIZE_HOOK natpy_finalize

#include "sgcl/sgcl.h"
#include "sgcl/unordered_map.h"
