# Replaces the stdlib's `io`, whose `FileIO` `zipfile` re-exports.
from __future__ import annotations

import zipfile


def size() -> int:
    return 0


def write(target: zipfile.FileIO) -> None:
    target.write(b"a")
