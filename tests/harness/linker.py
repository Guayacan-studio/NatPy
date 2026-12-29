"""The linker every test program is linked with (testing.md §9)."""
from __future__ import annotations

import shutil
import sys

# GNU ld, Clang's default on Linux, takes over 15 GB to link the instrumented aggregate; lld a few.
CXX_FLAGS = ["-fuse-ld=lld"] if sys.platform.startswith("linux") and shutil.which("ld.lld") else []
NATPY_FLAGS = [part for flag in CXX_FLAGS for part in ("--ldflag", flag)]
