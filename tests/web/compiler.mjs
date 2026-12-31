// natpy compiled to WebAssembly (tools/build_natpy_wasm.py), driven the way a page drives it.
//   node tests/web/compiler.mjs <dir with natpy.mjs> <natpy_stdlib-*.natpylib built for web-wasm32>
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const [out, bundle] = process.argv.slice(2).map((p) => resolve(p));
const root = join(dirname(fileURLToPath(import.meta.url)), "../..");
const { default: createNatpy } = await import(pathToFileURL(join(out, "natpy.mjs")).href);
const PREFIX = "/natpy", STDLIB = `${PREFIX}/lib/natpy/stdlib/${basename(bundle)}`;
const flavor = basename(bundle, ".natpylib").split("+").at(-1);

async function natpy(args, files, runProcess) {
  const stdout = [], stderr = [];
  const M = await createNatpy({ thisProgram: `${PREFIX}/bin/natpy`, print: (s) => stdout.push(s), printErr: (s) => stderr.push(s),
    preRun: [(m) => { m.ENV.NATPY_PREFIX = PREFIX; m.ENV.HOME = ""; }] });
  const copy = (from, to) => { M.FS.mkdirTree(to); for (const e of readdirSync(from, { withFileTypes: true })) {
    const a = join(from, e.name), b = `${to}/${e.name}`; e.isDirectory() ? copy(a, b) : M.FS.writeFile(b, readFileSync(a)); } };
  copy(join(root, "runtime/include"), `${PREFIX}/include`);
  copy(bundle, STDLIB);
  M.FS.mkdirTree("/src"); M.FS.mkdirTree(`${PREFIX}/bin`);
  for (const t of ["em++", "emar"]) { M.FS.writeFile(`${PREFIX}/bin/${t}`, "tool"); M.FS.chmod(`${PREFIX}/bin/${t}`, 0o755); }
  for (const [p, text] of Object.entries(files)) M.FS.writeFile(`/src/${p}`, text);
  if (runProcess) M.natpyRunProcess = (argv, options) => runProcess(argv, options, M);
  let code;
  try { code = M.callMain([...args]); } catch (e) { if (typeof e?.status !== "number") throw e; code = e.status; }
  return { code, stdout: stdout.join("\n"), stderr: stderr.join("\n"), M };
}

const good = { "main.py": "def __main__() -> int:\n    print(sum([1, 2, 3]))\n    return 0\n" };
const check = ["--error-format", "json", "--check", "-I", "src", "src"];

let r = await natpy(check, good);
assert.equal(r.code, 0, r.stdout + r.stderr);

r = await natpy(check, { "main.py": "def __main__() -> int:\n    x: int = 'a'\n    return x\n" });
assert.equal(r.code, 1);
const d = r.stdout.split("\n").filter((l) => l.startsWith("{")).map((l) => JSON.parse(l)).find((x) => x.severity === "error");
assert.equal(d.line, 2, r.stdout);

r = await natpy(["-c", "--out-dir", "out", "--main", "main", "-I", "src", "src"], good);
assert.equal(r.code, 0, r.stderr);
assert.match(r.M.FS.readFile("/out/main/__init__.cpp", { encoding: "utf8" }), /namespace NatPy::main/);

// A full build hands every tool to the page: the call arrives with its arguments, its outputs are used and its exit code
// comes back.
const build = ["--error-format", "json", "-j", "1", "--no-gc", "--target", "web-wasm32", "--stdlib-flavor", flavor, "--no-section-gc",
  "--ccflag", "-fwasm-exceptions", "-O3", "--cxx", `${PREFIX}/bin/em++`, "--ar", `${PREFIX}/bin/emar`,
  "--out-dir", "out", "-o", "out/app.js", "--main", "main", "-I", "src", "src"];
const fakeCompiler = (calls, fail) => (argv, options, M) => {
  assert.equal(typeof options.cwd, "string");
  assert.ok(Array.isArray(options.unset));
  calls.push(argv);
  if (argv.includes("--version")) return { code: 0, output: "clang version 22.0.0\n" };
  if (fail && argv.includes("-c")) return { code: 1, output: "main.py:2:5: error: made up by the test\n" };
  M.FS.writeFile(`/${argv[argv.indexOf("-o") + 1]}`, "x");
  if (argv.includes("-MF")) M.FS.writeFile(`/${argv[argv.indexOf("-MF") + 1]}`, "x.o: out/main/__init__.cpp\n");
  return { code: 0, output: "" };
};
const calls = [];
r = await natpy(build, good, fakeCompiler(calls, false));
assert.equal(r.code, 0, r.stdout + r.stderr);
assert.equal(calls.filter((a) => a.includes("-c")).length, 2); // the module and natpy's bootstrap
assert.equal(calls.filter((a) => a.includes("out/app.js")).length, 1);
r = await natpy(build, good, fakeCompiler([], true));
assert.notEqual(r.code, 0);
assert.match(r.stdout, /made up by the test/);

// Without a hook there is no compiler, and natpy says so instead of crashing.
r = await natpy(build, good);
assert.notEqual(r.code, 0);
assert.match(r.stdout + r.stderr, /runs no external tools|C\+\+ compiler/);

// The page can show C++ names.
const name = r.M.stringToNewUTF8("_ZN5NatPy4main3fibEx");
assert.equal(r.M.UTF8ToString(r.M.___cxa_demangle(name, 0, 0, 0)), "NatPy::main::fib(long long)");
console.log("natpy.wasm: ok");
process.exit(0); // natpy sets the exit code of the process to that of its last run
