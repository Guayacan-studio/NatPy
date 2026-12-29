#!/usr/bin/env python3
"""Store-effects analysis (S5.8, docs/04-compiler-internals/store-effects.md) codegen regression test.

Emits a small two-module project with `-c` and asserts, in both directions, which field and module-variable reads
the emitted C++ holds through `rt::natpy_copy(...)`:

  - a receiver, borrowed argument or operand whose expression may store into its chain (an argument that replaces
    the field, a method that replaces the field it was called through, a module variable an argument rebinds, a call
    into another module that does it) is pinned, and an assignment whose value replaces the receiver of its
    subscript store evaluates the value first;
  - the hot shapes of field-heavy code -- `self.items.append(x)`, a method on a `@final` field that stores only its
    own fields, a `@value_type` field's method, `len(self.items)`, `self.name.startswith(...)`, a dict lookup on a
    field, iterating a field -- stay the raw, retain-free `this->field->m(...)`.

The same project is then emitted with `-fno-store-effect-pins` (the unsafe switch of store-effects.md): no
`natpy_copy` anywhere, the value-first local of `x[k] = v` kept, the same summaries, a changed flag rebuilding the
same output directory in place (the incremental key covers it), a program with a pinned shape that stores nothing at
run time building and running the same either way, the `pyproject.toml` key, and the diagnostics.

It also checks the per-function summaries the pass dumps (NATPY_DUMP_STORE_EFFECTS): the stores a method makes
through its receiver, through another object, a module variable, and `top` for a virtual call.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import linker
from bundle_e2e_common import reset_workdir

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

PROJECT = {
    "sfmod.py": '''from __future__ import annotations
import os
from dataclasses import dataclass
from typing import Callable, final
from natpy import value_type
import sfother
from sfother import Slot, refill


@value_type
@dataclass
class Vec2:
    x: float
    y: float

    def length2(self) -> float:
        return self.x * self.x + self.y * self.y


@final
class Sprite:
    pos: Vec2
    name: str
    frame: int

    def __init__(self, name: str) -> None:
        self.pos = Vec2(0.0, 0.0)
        self.name = name
        self.frame = 0

    def advance(self, dt: float) -> None:
        self.frame += 1
        self.pos = Vec2(self.pos.x + dt, self.pos.y)

    def replace_in(self, scene: Scene) -> str:
        scene.hero = Sprite("replacement")
        return self.name


class Open:
    def poke(self) -> int:
        return 1

    def poke_twice(self) -> int:
        return self.poke() + self.poke()


def shown[T](value: T) -> str:
    return str(value)


def process() -> int:
    return os.getpid()


@final
class Button:
    on_click: Callable[[], None]

    def __init__(self, on_click: Callable[[], None]) -> None:
        self.on_click = on_click

    def click(self) -> None:
        self.on_click()


_current: Sprite = Sprite("current")


def rebind_current() -> float:
    global _current
    _current = Sprite("next")
    return 1.0


def borrow_two(a: Sprite, b: Sprite) -> int:
    return a.frame + b.frame


@final
class Scene:
    hero: Sprite
    items: list[Sprite]
    by_name: dict[str, Sprite]
    label: str
    slot: Slot
    open: Open

    def __init__(self) -> None:
        self.hero = Sprite("hero")
        self.items = []
        self.by_name = {}
        self.label = "scene"
        self.slot = Slot()
        self.open = Open()

    def swap_dt(self) -> float:
        self.hero = Sprite("other")
        return 1.0

    def take(self, s: Sprite) -> Sprite:
        self.hero = s
        return s

    def reset_items(self) -> Sprite:
        self.items = [Sprite("fresh")]
        return self.items[0]

    def calm_dt(self) -> float:
        return 1.0

    def hot(self, dt: float) -> float:
        self.items.append(self.hero)
        self.hero.advance(dt)
        n = len(self.items)
        ok = self.label.startswith("sc")
        found = self.by_name.get(self.label)
        total = self.hero.pos.length2()
        for s in self.items:
            s.advance(dt)
        return total + float(n) + (1.0 if ok and found is not None else 0.0)

    def hoist_unpinned(self) -> None:
        self.hero.advance(self.calm_dt())

    def pin_arg_rebinds(self) -> None:
        self.hero.advance(self.swap_dt())

    def pin_callee_rebinds(self) -> str:
        return self.hero.replace_in(self)

    def pin_global(self) -> None:
        _current.advance(rebind_current())

    def pin_borrowed(self) -> int:
        return borrow_two(self.hero, self.take(Sprite("t")))

    def pin_other_module(self) -> int:
        return self.slot.payload.size(refill(self.slot))

    def pin_virtual(self) -> int:
        return self.open.poke()

    def value_first(self) -> None:
        self.items[0] = self.reset_items()
''',
    "sfother.py": '''from __future__ import annotations
from typing import final


@final
class Payload:
    data: list[int]

    def __init__(self) -> None:
        self.data = [1, 2]

    def size(self, extra: int) -> int:
        return len(self.data) + extra


@final
class Slot:
    payload: Payload

    def __init__(self) -> None:
        self.payload = Payload()


def refill(slot: Slot) -> int:
    slot.payload = Payload()
    return 0
''',
}


# `self.hero.advance(self.maybe_swap(False))` is pinned by the analysis (the argument may replace the field) but
# replaces nothing at run time, so it is safe with and without the pins.
PROGRAM = '''from __future__ import annotations
from typing import final


@final
class Sprite:
    frame: int

    def __init__(self, frame: int) -> None:
        self.frame = frame

    def advance(self, dt: int) -> int:
        self.frame += dt
        return self.frame


@final
class Scene:
    hero: Sprite
    swaps: int

    def __init__(self) -> None:
        self.hero = Sprite(1)
        self.swaps = 0

    def maybe_swap(self, really: bool) -> int:
        if really:
            self.hero = Sprite(100)
            self.swaps += 1
        return 2

    def step(self) -> int:
        return self.hero.advance(self.maybe_swap(False))


def __main__() -> int:
    scene = Scene()
    total = 0
    for _ in range(3):
        total += scene.step()
    print(total, scene.swaps)
    assert total == 3 + 5 + 7
    return 0
'''


# `__emit_cpp__`'s options (cpp-glue.md): what each lets the code around the same glue become.
GLUE = '''from typing import final
from natpy import __emit_cpp__


@final
class Body:
    hp: int

    def __init__(self) -> None:
        self.hp = 3

    def power(self) -> int:
        return self.hp


@final
class Host:
    body: Body
    data: bytes

    def __init__(self) -> None:
        self.body = Body()
        self.data = b"abc"

    def loud(self) -> int:
        b = self.body
        n = b.power()
        __emit_cpp__("(void)data;", data=self.data)
        return n + b.power()

    def silent(self) -> int:
        b = self.body
        n = b.power()
        __emit_cpp__("(void)data;", data=self.data, stores=False)
        return n + b.power()

    def quiet(self) -> int:
        b = self.body
        n = b.power()
        __emit_cpp__("(void)n;", stores=False, nothrow=True)
        return n + b.power()


def __main__() -> int:
    h = Host()
    return h.loud() + h.silent() + h.quiet() - 18
'''


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", help="C++ Compiler")
    ap.add_argument("--ar", help="Archiver (e.g. llvm-ar)")
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--windows-toolchain", default=None)
    ap.add_argument("--mode-flags", default="", help="the build mode's -O/-g/-flto flags (the linked pinprog needs the stdlib flavor)")
    args = ap.parse_args()

    work = reset_workdir(Path(args.workdir))
    src, out = work / "src", work / "out"
    src.mkdir(parents=True, exist_ok=True)
    for name, text in PROJECT.items():
        (src / name).write_text(text, encoding="utf-8")

    def natpy_cmd(source: Path, main: str, out_dir: Path, cache: Path, flags: list[str], compile_only: bool = True):
        cmd = [args.natpy, str(source), "--main", main, "--out-dir", str(out_dir), "--cache-dir", str(cache)]
        if compile_only:
            cmd.append("-c")
        if args.windows_toolchain:
            cmd += ["--windows-toolchain", args.windows_toolchain]
        if args.cxx:
            cmd += ["--cxx", args.cxx]
        return cmd + flags

    def run(cmd: list[str], dump: bool = False) -> subprocess.CompletedProcess:
        env = dict(os.environ, NATPY_DUMP_STORE_EFFECTS="1") if dump else dict(os.environ)
        print("[store_effects] running:", " ".join(cmd))
        return subprocess.run(cmd, cwd=REPO_ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                              errors="replace")

    def read_summaries(stderr: str) -> dict[str, str]:
        found: dict[str, str] = {}
        for line in stderr.splitlines():
            m = re.match(r"\[store-effects\] (\S+::\S+)(.*)$", line)
            if m:
                found[m.group(1)] = m.group(2)
        return found

    p = run(natpy_cmd(src, "sfmod", out, work / "cache", []), dump=True)
    if p.returncode != 0:
        print("FAIL: natpy could not emit the project")
        print(p.stderr[-4000:])
        return 1
    cpp = (out / "sfmod" / "__init__.cpp").read_text(encoding="utf-8")
    summaries = read_summaries(p.stderr)

    failures: list[str] = []

    def body(fn: str) -> str:
        m = re.search(r"\bScene::" + re.escape(fn) + r"\([^)]*\)[^{]*\{(.*?)\n\}", cpp, re.S)
        if m is None:
            failures.append(f"no body for Scene::{fn} in the emitted C++")
            return ""
        return "\n".join(l for l in m.group(1).splitlines() if not l.lstrip().startswith("#line"))

    def want(cond: bool, msg: str) -> None:
        if not cond:
            failures.append(msg)

    def pinned(text: str, recv: str, method: str) -> bool:
        # The receiver is pinned by a copy: inline (`natpy_copy(recv)->m(...)`) or, when the call's operands are
        # evaluated in Python's order first (control-flow.md §5, "Evaluation order"), as the first hoisted operand.
        return (re.search(r"rt::natpy_copy\(" + recv + r"\)->" + method + r"\(", text) is not None or
                re.search(r"auto (__v\d+) = rt::natpy_copy\(" + recv + r"\);.*\1->" + method +
                          r"\(", text, re.DOTALL) is not None)

    hot = body("hot")
    want("natpy_copy" not in hot, f"the hot shapes must stay raw, got:\n{hot}")
    # The evaluation-order hoist (control-flow.md §5) follows the analysis: pinned, the local owns a copy made once;
    # not pinned, it borrows the pointer the inline form uses and retains nothing.
    want(re.search(r"auto (__v\d+) = rt::natpy_copy\(this->hero\);\s+(?:#line [^\n]*\n\s+)?(?:return )?\1->advance\(this->swap_dt\(\)\);",
                   body("pin_arg_rebinds")) is not None,
         "a pinned hoisted receiver must be `auto x = natpy_copy(...)`: one retain")
    hu = body("hoist_unpinned")
    want(re.search(r"auto (__v\d+) = this->hero\.get\(\);\s+(?:#line [^\n]*\n\s+)?(?:return )?\1->advance\(this->calm_dt\(\)\)", hu) is not None,
         f"an unpinned hoisted receiver must be a borrowed pointer:\n{hu}")
    want("natpy_copy" not in hu and re.search(r"auto __v\d+ = this->hero;", hu) is None,
         f"an unpinned hoisted receiver must not retain:\n{hu}")
    want("this->items->append(" in hot, f"`self.items.append(...)` should be a raw receiver:\n{hot}")
    want("this->hero->advance(dt)" in hot, f"`self.hero.advance(dt)` should be a raw receiver:\n{hot}")
    want("this->hero->pos.length2()" in hot, f"a value field's method should be raw:\n{hot}")

    want(pinned(body("pin_arg_rebinds"), r"this->hero", "advance"),
         "an argument that replaces the receiver's field must pin it")
    want("rt::natpy_copy(this->hero)->replace_in(" in body("pin_callee_rebinds"),
         "a method that replaces the field it is called through must pin it")
    want(pinned(body("pin_global"), r"(?:NatPy::sfmod::)?_current", "advance"),
         "a module variable an argument rebinds must pin it")
    want(re.search(r"auto (__v\d+) = this->hero;\s+(?:#line [^\n]*\n\s+)?return [\w:]*borrow_two\(\1\.get\(\)", body("pin_borrowed")) is not None,
         "a borrowed argument read out of a field an argument replaces must come from a copy")
    want(pinned(body("pin_other_module"), r"this->slot->payload", "size"),
         "a call into another module that replaces the field must pin it")
    want("rt::natpy_copy(this->open)->poke()" in body("pin_virtual"),
         "a virtual call may run any override: its field receiver must be pinned")
    vf = body("value_first")
    want(re.search(r"auto __store_value\w* = this->reset_items\(\);\s*\n\s*this->items->setitem\(", vf) is not None,
         f"a subscript store whose value replaces the receiver must evaluate the value first:\n{vf}")

    def summary(key: str) -> str:
        s = summaries.get(key)
        if s is None:
            failures.append(f"no store-effects summary for {key}; got {sorted(summaries)}")
            return ""
        return s

    s = summary("sfmod::Sprite.advance")
    want("top" not in s and "self=frame,pos," in s, f"Sprite.advance stores its own frame and pos: {s}")
    s = summary("sfmod::Sprite.replace_in")
    want("top" not in s and "fields=hero," in s, f"Sprite.replace_in stores another object's hero: {s}")
    s = summary("sfmod::rebind_current")
    want("globals=sfmod::_current," in s, f"rebind_current rebinds the module variable: {s}")
    s = summary("sfmod::Scene.pin_virtual")
    want(s.startswith(" top"), f"a call through an overridable method is top: {s}")
    s = summary("sfmod::Scene.hot")
    want("top" not in s and "hero" not in s and "items" not in s, f"Scene.hot stores no Scene field: {s}")
    s = summary("sfmod::shown")
    want(s.startswith(" callbacks fields="), f"a generic body may run its type arguments' dunders, nothing else: {s}")
    s = summary("sfmod::Open.poke_twice")
    want(s.startswith(" receiver-callbacks fields="), f"a call through an open `self` runs the caller's class: {s}")
    s = summary("sfmod::process")
    want(s.startswith(" synchronizes fields="), f"the glue of `os` may order this thread with another: {s}")
    # The dump names each read that is held; a Callable called out of a field is held by the call.
    click = PROJECT["sfmod.py"].splitlines().index("        self.on_click()") + 1
    want(f"[store-effects] pin {click}:" in p.stderr, f"the call at line {click} must hold its Callable")

    # ---- -fno-store-effect-pins ----------------------------------------------------------------------------------
    flag = "-fno-store-effect-pins"
    out_off = work / "out_off"
    p_off = run(natpy_cmd(src, "sfmod", out_off, work / "cache_off", [flag]), dump=True)
    if p_off.returncode != 0:
        failures.append(f"{flag} could not emit the project:\n{p_off.stderr[-2000:]}")
    else:
        cpp_off = (out_off / "sfmod" / "__init__.cpp").read_text(encoding="utf-8")
        want("natpy_copy" in cpp, "without the flag the project must contain natpy_copy pins")
        want("natpy_copy" not in cpp_off, f"{flag}: no natpy_copy may be emitted")
        want("natpy_copy" not in (out_off / "sfmod" / "__init__.h").read_text(encoding="utf-8"),
             f"{flag}: no natpy_copy in the header")
        # The argument has effects, so control-flow.md §5 hoists the operands into locals, left to right: the receiver
        # local is the borrowed pointer of the inline form, never a retaining `auto` copy of the handle nor a pin.
        want(re.search(r"auto (__v\d+) = this->hero\.get\(\);\s+(?:#line [^\n]*\n\s+)?(?:return )?\1->advance\(this->swap_dt\(\)\)", cpp_off) is not None,
             f"{flag}: the receiver is read into the evaluation-order local without a retain")
        want(re.search(r"auto __v\d+ = (?:this->hero|this->slot->payload|_current|NatPy::sfmod::_current);",
                       cpp_off) is None,
             f"{flag}: no evaluation-order local may copy a handle (a retain)")
        want(re.search(r"auto __store_value\w* = this->reset_items\(\);", cpp_off) is not None,
             f"{flag}: the value-first order of `x[k] = v` is not a pin and must stay")
        want(read_summaries(p_off.stderr) == summaries,
             f"{flag}: the summaries (what a .ntpi carries) must not change")

    # The incremental key: the flag flips in the same out and cache directories.
    inc_out, inc_cache = work / "inc_out", work / "inc_cache"
    for step, flags, pinned in (("plain", [], True), ("flag", [flag], False), ("plain again", [], True)):
        r = run(natpy_cmd(src, "sfmod", inc_out, inc_cache, flags))
        if r.returncode != 0:
            failures.append(f"incremental {step}: natpy failed:\n{r.stderr[-2000:]}")
            break
        text = (inc_out / "sfmod" / "__init__.cpp").read_text(encoding="utf-8")
        want(("natpy_copy" in text) == pinned,
             f"incremental {step}: the emitted C++ must {'keep' if pinned else 'drop'} its pins (a stale "
             "output was reused across a change of the flag)")

    # A program with a pinned shape that never stores at run time builds and runs the same either way.
    prog_dir = work / "prog"
    prog_dir.mkdir(parents=True, exist_ok=True)
    (prog_dir / "pinprog.py").write_text(PROGRAM, encoding="utf-8")
    results = []
    for tag, flags in (("on", []), ("off", [flag])):
        exe = work / f"pinprog_{tag}"
        r = run(natpy_cmd(prog_dir, "pinprog", work / f"prog_out_{tag}", work / f"prog_cache_{tag}",
                          flags + args.mode_flags.split() + linker.NATPY_FLAGS + ["-o", str(exe)], compile_only=False))
        if r.returncode != 0:
            failures.append(f"pinprog ({tag}) did not build:\n{(r.stdout + r.stderr)[-3000:]}")
            continue
        run_env = dict(os.environ, PATH=str(Path(args.natpy).resolve().parent) + os.pathsep + os.environ.get("PATH", ""))
        ran = subprocess.run([str(exe) if exe.exists() else str(exe) + ".exe"], capture_output=True, text=True,
                             env=run_env)
        results.append((tag, ran.returncode, ran.stdout))
        cpp_prog = (work / f"prog_out_{tag}" / "pinprog" / "__init__.cpp").read_text(encoding="utf-8")
        if tag == "on":
            want("natpy_copy" in cpp_prog, "pinprog: the program must exercise a pin without the flag")
        else:
            want("natpy_copy" not in cpp_prog, f"pinprog: {flag} must drop its pin")
    if len(results) == 2:
        want(results[0][1:] == results[1][1:] and results[0][1] == 0,
             f"pinprog: the flag must not change the result: {results}")

    # `store-effect-pins = false` in [tool.natpy] lowers to the flag.
    proj = work / "proj"
    shutil.copytree(src, proj / "src")
    head = '[project]\nname = "pins"\nversion = "0.1.0"\n\n[tool.natpy]\nmain = "sfmod"\ntarget = "host"\n'
    for key, pinned in ((None, True), ("false", False), ("true", True)):
        (proj / "pyproject.toml").write_text(head + ("" if key is None else f"store-effect-pins = {key}\n"),
                                             encoding="utf-8")
        pout = work / f"proj_out_{key}"
        cmd = [args.natpy, "--project", str(proj), "-c", "--out-dir", str(pout),
               "--cache-dir", str(work / f"proj_cache_{key}")]
        if args.windows_toolchain:
            cmd += ["--windows-toolchain", args.windows_toolchain]
        if args.cxx:
            cmd += ["--cxx", args.cxx]
        r = run(cmd)
        produced = sorted(pout.rglob("__init__.cpp")) if pout.exists() else []
        if r.returncode != 0 or not produced:
            failures.append(f"project key {key}: build failed (exit {r.returncode}):\n{(r.stdout + r.stderr)[-2000:]}")
            continue
        want(any("natpy_copy" in f.read_text(encoding="utf-8") for f in produced) == pinned,
             f"project key store-effect-pins = {key}: pins must be {'kept' if pinned else 'dropped'}")

    glue_src = work / "glue_options.py"
    glue_src.write_text(GLUE, encoding="utf-8")
    r = run([args.natpy, str(glue_src), "-c", "--no-gc", "--out-dir", str(work / "glue_out")])
    glue_cpp = work / "glue_out" / "glue_options" / "__init__.cpp"
    if r.returncode != 0 or not glue_cpp.exists():
        failures.append(f"glue options: emit failed (exit {r.returncode}):\n{(r.stdout + r.stderr)[-2000:]}")
    else:
        text = glue_cpp.read_text(encoding="utf-8")

        def method(name: str) -> str:
            found = re.search(r"int64_t Host::" + name + r"\(\).*?\n}", text, re.S)
            return found.group(0) if found else ""

        owned, borrowed = "Ref<Body> b = this->body;", "Body* b = this->body.get();"
        want(owned in method("loud") and "natpy_copy(this->data)" in method("loud"),
             "glue that may store: the object it is used around is held, and so is the buffer's owner:\n" + method("loud"))
        want(borrowed in method("silent") and "natpy_copy" not in method("silent"),
             "stores=False: the object and the buffer are borrowed:\n" + method("silent"))
        want("noexcept" not in method("silent") and "noexcept" in method("quiet") and borrowed in method("quiet"),
             "nothrow=True: the method is noexcept:\n" + method("quiet"))

    # Diagnostics: a spelling the repo does not have, and a value the key does not take.
    r = run([args.natpy, str(src), "--main", "sfmod", "-c", "--out-dir", str(work / "bad1"), "--no-store-effect-pins"])
    want(r.returncode != 0 and "--no-store-effect-pins" in r.stderr + r.stdout,
         f"an unknown option must be named in the diagnostic: exit {r.returncode}: {r.stderr[-500:]}")
    (proj / "pyproject.toml").write_text(head + 'store-effect-pins = "off"\n', encoding="utf-8")
    r = run([args.natpy, "--project", str(proj), "--list-variants"])
    both = r.stderr + r.stdout
    want(r.returncode == 2 and "store-effect-pins" in both and "pyproject.toml:" in both,
         f"a non-boolean store-effect-pins must be a located config error: exit {r.returncode}: {both[-500:]}")

    if failures:
        print("FAIL: store-effects e2e")
        for f in failures:
            print("  -", f)
        return 1
    print("PASS: store-effects e2e")
    return 0


if __name__ == "__main__":
    sys.exit(main())
