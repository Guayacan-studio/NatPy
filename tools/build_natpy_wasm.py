"""Builds the natpy compiler itself as WebAssembly: <out>/natpy.mjs and <out>/natpy.wasm.

A page (or Node) creates the module, writes the sources, runtime/include and a stdlib bundle into its file system and
calls natpy's main with `callMain`. `--check` and `-c` need nothing else. A full build runs the C++ compiler through
`Module.natpyRunProcess` (src/backend/process.cpp). tests/web/compiler.mjs shows both.

    python tools/build_natpy_wasm.py [--out build/natpy-wasm] [--version V] [-j N]

The Emscripten SDK and the CPython sources are the ones the build uses: `EMSDK` and `NATPY_CPYTHON_SOURCE_DIR` when set,
otherwise downloaded once and checked against their pinned digests. `scons web_compiler` builds and tests it.
"""
import argparse, ast, hashlib, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from builder import cpython_ast_support, emscripten_support  # noqa: E402

COMMON = ["-O2", "-DNDEBUG", "-fwasm-exceptions"]


def source_lists():
    """The source lists of builder/scons_main.py, read from its syntax tree so that they cannot drift."""
    found = {}
    for node in ast.parse((ROOT / "builder/scons_main.py").read_text("utf-8")).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.List):
            try:
                found[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass  # a list computed from other values
    return found["NATPY_SOURCES"], found["CPYTHON_AST_SOURCES_COMMON"]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=ROOT / "build/natpy-wasm")
    p.add_argument("--version", default="dev")
    p.add_argument("-j", type=int, default=2)
    a = p.parse_args()
    emsdk = emscripten_support.prepare_emsdk(dict(os.environ)).resolve()
    cpython = cpython_ast_support.ensure_cpython_source(
        Path(os.environ.get("NATPY_CPYTHON_SOURCE_DIR") or cpython_ast_support.default_cpython_cache_dir())).resolve()
    out = a.out.resolve()
    objects = out / "obj"
    objects.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, EMSDK=str(emsdk), EM_CONFIG=str(emsdk / ".emscripten"))

    def em(tool, *args):
        return [sys.executable, "-E", str(emsdk / "upstream/emscripten" / (tool + ".py")), *map(str, args)]

    glue = ROOT / "src/frontend/cpython_glue"
    py_inc = [f"-I{glue}", *(f"-I{cpython / d}" for d in ("Include", "Include/internal", "Include/internal/mimalloc", "."))]
    c_flags = ["-DPy_BUILD_CORE", '-DSOABI="cpython-314-wasm32-emscripten"', "-Wno-everything", *py_inc]
    natpy_inc = [f"-I{ROOT / 'src'}", f"-I{ROOT / 'third_party/tomlplusplus/include'}", f"-I{ROOT / 'third_party/miniz'}",
                 "-DMINIZ_NO_ZLIB_COMPATIBLE_NAMES", "-DNATPY_NATIVE_AST=1"]
    cxx, py_c = source_lists()
    jobs = []

    def add(src, tool, *flags):
        obj = objects / (re.sub(r"[^A-Za-z0-9_.]", "_", str(src)[-90:]) + ".o")
        jobs.append((src, obj, em(tool, "-c", src, "-o", obj, *COMMON, *flags)))

    # No dynamic loading in a page: the stub importer in place of dynload_shlib.c / dynload_win.c.
    for s in [*py_c, "Python/dynload_stub.c"]:
        add(cpython / s, "emcc", *c_flags)
    add(glue / "stubs.c", "emcc", *c_flags)
    for s in cxx:
        version = [f'-DNATPY_VERSION="{a.version}"'] if s.endswith("cli/config.cpp") else []
        add(ROOT / s, "em++", "-std=c++20", *py_inc, *natpy_inc, *version)
    add(ROOT / "src/frontend/parser_native.cpp", "em++", "-std=c++20", "-DPy_BUILD_CORE", *py_inc, *natpy_inc)
    add(ROOT / "third_party/miniz/miniz.c", "emcc", *natpy_inc)

    # One key for every object: a content hash of the sources, so an interrupted build resumes and an edit rebuilds all.
    tree = hashlib.sha256()
    for f in sorted(f for d in ("src", "third_party/miniz", "third_party/tomlplusplus/include") for f in (ROOT / d).rglob("*")):
        if f.is_file():
            tree.update(f.read_bytes())

    def compile_one(job):
        src, obj, cmd = job
        key = hashlib.sha256(tree.digest() + "\0".join(cmd).encode()).hexdigest()
        stamp = obj.with_suffix(".key")
        if obj.exists() and stamp.exists() and stamp.read_text() == key:
            return 0
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode:
            print(f"FAILED {src}\n{r.stderr[:4000]}", flush=True)
        else:
            stamp.write_text(key)
        return r.returncode

    with ThreadPoolExecutor(a.j) as pool:
        if any(list(pool.map(compile_one, jobs))):
            return 1
    rsp = out / "objects.rsp"
    rsp.write_text("\n".join(f'"{obj.as_posix()}"' for _, obj, _ in jobs), "utf-8")
    # __cxa_demangle lets the page show readable C++ names in the compiler's output.
    return subprocess.run(em(
        "em++", f"@{rsp}", "-o", out / "natpy.mjs", *COMMON, "-sMODULARIZE=1", "-sEXPORT_ES6=1", "-sEXPORT_NAME=createNatpy",
        "-sALLOW_MEMORY_GROWTH=1", "-sINITIAL_MEMORY=64MB", "-sMAXIMUM_MEMORY=4GB", "-sSTACK_SIZE=8MB", "-sINVOKE_RUN=0",
        "-sEXIT_RUNTIME=0", "-sFORCE_FILESYSTEM=1", "-sENVIRONMENT=web,worker,node",
        "-sEXPORTED_FUNCTIONS=_main,_free,___cxa_demangle",
        "-sEXPORTED_RUNTIME_METHODS=FS,callMain,ENV,HEAPU8,UTF8ToString,stringToNewUTF8"), env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
