"""Windows packaging helpers shared with builder/packaging_support.py.

`natpy.exe` is dynamically linked against two non-system DLLs from the
LLVM-mingw toolchain it was built with (confirmed via
``llvm-objdump -p natpy.exe | findstr "DLL Name"`` on the windows11 worker):
``libc++.dll`` and ``libunwind.dll`` (the UCRT api-ms-win-crt-*.dll imports
are Windows-provided forwarders, no action needed there). Those two are
copied in from the toolchain's target-triple lib dir
(``<toolchain-bin>/../x86_64-w64-mingw32/bin/``) so a packaged zip runs
standalone without requiring LLVM-mingw to be installed just to *launch*
natpy. An MSVC build skips this: it depends on the end user having the
Microsoft Visual C++ Redistributable installed instead.
"""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

RUNTIME_DLLS = ["libc++.dll", "libunwind.dll"]


def find_runtime_dll_dir(mingw_bin_dir: str | None) -> Path:
    """Locate <toolchain-bin>/../x86_64-w64-mingw32/bin/, which holds the
    target-arch libc++.dll/libunwind.dll natpy.exe links against (distinct
    from the same-named DLLs under the toolchain's own host `bin/`, which
    back clang.exe itself and are not what natpy.exe imports)."""
    if mingw_bin_dir:
        bin_dir = Path(mingw_bin_dir)
    else:
        compiler = shutil.which("x86_64-w64-mingw32-clang++")
        if not compiler:
            raise SystemExit(
                "package_windows: --mingw-bin-dir not given and "
                "x86_64-w64-mingw32-clang++ not found on PATH -- can't "
                "locate libc++.dll/libunwind.dll to bundle"
            )
        bin_dir = Path(compiler).parent
    dll_dir = bin_dir / ".." / "x86_64-w64-mingw32" / "bin"
    for dll_name in RUNTIME_DLLS:
        if not (dll_dir / dll_name).exists():
            raise SystemExit(f"package_windows: expected {dll_dir / dll_name} to exist")
    return dll_dir


def zip_stage_dir(stage_dir: Path, output_zip: Path) -> None:
    output_zip.unlink(missing_ok=True)
    root_name = stage_dir.name
    with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in stage_dir.rglob("*"):
            if path.is_dir():
                continue
            arcname = Path(root_name) / path.relative_to(stage_dir)
            zf.write(path, arcname)
