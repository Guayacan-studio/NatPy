# miniz (vendored)

Amalgamated single-file distribution of [miniz](https://github.com/richgel999/miniz)
version **3.1.2**, fetched from the upstream GitHub release
(`https://github.com/richgel999/miniz/releases/download/3.1.2/miniz-3.1.2.zip`),
unmodified except for this README and the CMake wiring in `CMakeLists.txt`.

## Why vendored (not a submodule, not fetched at build time)

`docs/05-stdlib/modules.md`'s `zlib` row: NatPy's `zlib` module needs a
zlib-API-compatible DEFLATE implementation. No system `zlib` is used (no
`find_package(ZLIB)`) so every CI worker (macOS/Linux/Windows) gets
identical behavior without a new external system package dependency.
miniz is small (~350KB, two files), permissively licensed (public
domain / MIT-equivalent, see `LICENSE`), and changes rarely -- a direct
vendored copy is simpler than a git submodule (`third_party/sgcl`'s
pattern) or a build-time fetch (`cmake/FetchCpthonAst.cmake`'s pattern),
neither of which buys anything for a library this small and stable.

## What's used

Only two miniz APIs are called, from `runtime/include/natpy_rt/zlib.h`:

- `mz_crc32` -- CRC-32 checksum (backs `zlib.crc32`).
- `tinfl_decompress_mem_to_heap` -- one-shot DEFLATE/zlib-stream
  decompression into a dynamically-sized heap buffer (backs
  `zlib.decompress`).

miniz's compression (`tdefl_*`), ZIP archive, and PNG-writing APIs are
compiled in (this vendored copy carries no `MINIZ_NO_*` scope-reduction
macros -- see `CMakeLists.txt`) but never called; NatPy's `zlib` module
deliberately does not implement compression (see
`runtime/python/natpy_stdlib/zlib.py`'s docstring).

## Updating

Fetch the new release's `miniz-<version>.zip` from
`https://github.com/richgel999/miniz/releases`, and replace `miniz.c`/
`miniz.h`/`LICENSE` verbatim. Bump the version noted above.
