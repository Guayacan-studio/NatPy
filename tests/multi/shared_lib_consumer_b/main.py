# A program of test_library_bundle_shared_e2e.py that imports library B alone: library A, which B was linked against,
# is linked and deployed all the same, and a searched bundle it never imports is neither (shared-libraries.md §3b).
from __future__ import annotations

from sharedlibb.ext import make_derived, read_counter


def __main__() -> int:
    print(make_derived().name(), read_counter())
    return 0
