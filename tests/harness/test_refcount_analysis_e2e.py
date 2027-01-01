#!/usr/bin/env python3
"""Refcount-elision analysis (S5.5) structural regression test.

Compiles a small project with `NATPY_DUMP_REFCOUNT=1` and asserts the
per-function control-flow graph the ownership/borrow analysis builds
(`src/analysis/cfg.cpp`) has the shape later phases depend on:

  - reference-typed parameters and locals are the tracked universe;
    primitives (`int`, `bool`) never appear;
  - a value's reads land in the blocks that actually evaluate them, so
    backward liveness can find a true last use (Phase 2);
  - a `for` loop's iterable is read from the (repeating) loop header, not
    once before it -- the property that stops liveness from moving the
    iterable away before the loop runs (the `auto&& __list_src` hazard);
  - `return`/`raise` inside a `try` route through `finally`, and a
    potentially-throwing expression edges to every enclosing handler;
  - a parameter captured only by a synchronous stdlib HOF's `key=` lambda
    (`sorted`) does not escape and is emitted as a borrowed `T*`, while one
    captured into a `threading.Thread` target genuinely escapes and stays an
    owning `Ref<T>` (Phase 4 + the non-escaping-closure refinement).

Asserts specific presence AND absence, so a regression that drops an edge or
starts tracking the wrong values is caught rather than only a crash.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from bundle_e2e_common import reset_workdir

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

PROJECT = {
    "rcmod.py": '''from __future__ import annotations

from enum import StrEnum, auto
from typing import Callable, Iterator, final
import threading


class Node:
    val: int
    def __init__(self, v: int) -> None:
        self.val = v


class Loud:
    def __del__(self) -> None:
        print("del")


def tuple_objects(n: Node) -> tuple[object, ...]:
    held: list[object] = [n]
    return tuple(held)


def tuple_louds() -> tuple[Loud, ...]:
    held = [Loud()]
    return tuple(held)


def tuple_louds_kept() -> int:
    held = [Loud()]
    t = tuple(held)
    return len(t)


def tuple_reread(n: Node) -> int:
    held = [n]
    t = tuple(held)
    return len(t) + len(held)


def tuple_of_comprehension(n: int) -> tuple[int, ...]:
    return tuple([i * 2 for i in range(n)])


def pick(a: Node, b: Node, flag: bool) -> Node:
    c = a
    if flag:
        c = b
    return c


def loopy(items: list[Node], base: Node) -> int:
    total = 0
    for it in items:
        total = total + it.val
        if total > 100:
            break
    return total


def trying(x: Node) -> int:
    try:
        y = Node(checked(x.val))
        return y.val
    except Exception as e:
        return x.val
    finally:
        z = x


def take(n: Node) -> Node:
    return n                          # n escapes -> a move sink at call sites


def might(v: int) -> None:
    if v > 100:
        raise ValueError("v")


def checked(v: int) -> int:                # may raise: keeps an exception edge (noexcept-inference.md)
    might(v)
    return v


def take_checked(n: Node) -> Node:          # `take` that may raise
    might(n.val)
    return n


def handler_raise(x: Node) -> int:
    try:
        might(x.val)
    except Exception:
        take(x)
        raise
    finally:
        print(x.val)
    return 0


def break_finally(x: Node, items: list[int]) -> int:
    for i in items:
        try:
            take(x)
            break
        finally:
            print(x.val)
    return 0


def else_raise(x: Node) -> int:
    try:
        might(1)
    except Exception:
        pass
    else:
        take(x)
        might(2)
    finally:
        print(x.val)
    return 0


def nested_finally_def() -> int:
    r = Node(0)
    try:
        try:
            might(1)
        finally:
            take_checked(r)
            r = Node(2)
            might(2)
    except Exception:
        print(r.val)
    return 0


def def_after_throw(x: Node) -> int:
    try:
        y = take_checked(x)
        x = Node(1)
    except Exception:
        print(x.val)
    return 0


def gen_try(x: Node) -> Iterator[int]:
    try:
        take(x)
        yield 1
    finally:
        print(x.val)


class Sink:
    held: list[Node]
    def __init__(self) -> None:
        self.held = []
    def stash(self, n: Node) -> None:
        self.held.append(n)          # n escapes -- container store
    def read_only(self, n: Node) -> int:
        return n.val                 # n does not escape
    def give_back(self, n: Node) -> Node:
        return n                     # n escapes -- returned


def alias_escape(a: Node) -> int:
    c = a                            # c aliases a
    box = [c]                        # c (hence a) escapes into a list literal
    return len(box)


def cursor_case(cfg: Node, other: Node) -> int:
    v = cfg                          # cfg read again below -> v borrows, never owns
    part = v.val + v.val
    return part + cfg.val + other.val


def norm(v: Node) -> int:           # v only read via -> : Borrowed -> `Node* v`
    return v.val * v.val


def combine(a: Node, b: Node) -> int:   # a, b read + passed to norm (Borrowed) : Borrowed
    return norm(a) + norm(b) + a.val


def keep_ref(box: list[Node], v: Node) -> None:
    box.append(v)                    # v escapes -> stays `Ref<Node>`


class Bias:
    base: int
    def __init__(self, b: int) -> None:
        self.base = b


def order_by_adjusted(items: list[Node], bias: Bias) -> int:
    # `bias` is captured only by the `key=` lambda handed to sorted(), a
    # synchronous stdlib HOF that consumes its callable inline and never
    # retains it -> the capture does not escape this frame -> `Bias* bias`.
    # (`items` is read once as the iterable and escapes into sorted()'s
    # result universe -> stays an owning handle.)
    ranked = sorted(items, key=lambda it: it.val + bias.base)
    return len(ranked)


def spawn(payload: Node) -> None:
    # `payload` is captured by a def handed to threading.Thread(target=),
    # which stores it and runs it later -> genuine escape -> stays Ref<Node>.
    def body() -> None:
        _ = payload.val
    threading.Thread(target=body).start()


def only_called_lambda(v: Node) -> int:
    # `v` is captured only by a local lambda that is itself only ever
    # called (never returned/stored/passed elsewhere) -> the capture does
    # not escape this frame -> stays borrowed `Node*`.
    f = lambda: v.val
    return f() + f()


def only_called_def(w: Node) -> int:
    # Same, but the local closure is a `def` rather than a lambda.
    def g() -> int:
        return w.val
    return g() + g()


def stash_reader(box: list[Callable[[], int]], v: Node) -> None:
    # `v` is captured by a nested closure that is stored into a container
    # -> genuine escape -> stays owning `Ref<Node>`.
    def read() -> int:
        return v.val
    box.append(read)


# ---- @final-class statically-dispatched instance methods (Phase 4) --------
# A `@final` class cannot be subclassed and its own non-override methods have
# no override set, so a read-only reference parameter is borrowed exactly like
# a free function's: `FinalScaler.scale`'s `b` -> `FinalBox* b`; `hold`'s `b`
# escapes into a container and stays `Ref<FinalBox>`.
class FinalBox:
    tag: int
    def __init__(self, t: int) -> None:
        self.tag = t


@final
class FinalScaler:
    factor: int
    def __init__(self, f: int) -> None:
        self.factor = f
    def scale(self, b: FinalBox) -> int:     # b only read via -> : Borrowed -> `FinalBox* b`
        return b.tag * self.factor
    def hold(self, sink: list[FinalBox], b: FinalBox) -> None:
        sink.append(b)                        # b escapes -> stays `Ref<FinalBox>`


# Same shape as FinalScaler, minus @final: an open override set (in
# principle) means the receiver convention must stay standard -- `b` stays
# `Ref<FinalBox>` even though it is only ever dereferenced.
class PlainScaler:
    factor: int
    def __init__(self, f: int) -> None:
        self.factor = f
    def scale(self, b: FinalBox) -> int:
        return b.tag * self.factor
# An `IntEnum`/`StrEnum` parameter erases to a plain `int`/`str`
# (value-vs-reference.md §7), so the method stays an ordinary non-template one
# and its *other* reference parameters keep the borrowed convention:
# `EnumScaler.scale`'s `b` -> `FinalBox* b`, exactly like FinalScaler.scale.
class RcMode(StrEnum):
    FAST = auto()


@final
class EnumScaler:
    def scale(self, b: FinalBox, m: StrEnum) -> int:
        return b.tag + len(m)
    def hold(self, sink: list[FinalBox], b: FinalBox, m: StrEnum) -> None:
        sink.append(b)                        # b escapes -> stays `Ref<FinalBox>`
    def shout(self, m: RcMode) -> str:
        return m.upper()                      # deref-only use -> `str* m`
    def size(self, m: RcMode) -> int:
        return len(m)                         # len() lowers to `m->len()` -> `str* m`
    def leak(self, m: RcMode) -> str:
        return m.value                        # identity read, escapes -> owning


# ---- end @final-class region --------------------------------------------------


# ---- loops over a list (loop cursors, deferred ownership) ----------------------
def loop_sum(items: list[Node]) -> int:      # items borrowed; n a cursor into the storage
    s = 0
    for n in items:
        s += n.val
    return s


def loop_keep_last(items: list[Node]) -> Node | None:
    last: Node | None = None                  # raw shadow in the loop, re-owned once after it
    for n in items:
        last = n
    return last


def loop_floats(items: list[float]) -> float:  # frozen: storage and length read once, no getitem
    s = 0.0
    for v in items:
        s += v
    return s


def loop_mutating(items: list[Node]) -> int:  # body removes elements -> no cursor
    s = 0
    for n in items:
        s += n.val
        items.pop()
    return s


def loop_reads_prev(items: list[Node]) -> int:  # prev read inside the loop -> no deferral; moved
    prev: Node | None = None
    s = 0
    for n in items:
        if prev is not None:
            s += prev.val
        prev = n
    return s


# ---- module variables declared `global` are not function-scoped locals ----------
shared_node: Node = Node(0)
shared_text: str = ""


def global_return(v: Node) -> Node:
    global shared_node
    shared_node = v
    return shared_node                   # last use of a global: never moved


def global_assign(t: str) -> int:
    global shared_text
    shared_text = t
    u = shared_text                      # last use of a global: never moved
    return len(u) + take_len(shared_text)


def take_len(t: str) -> int:
    return len(t)


def global_read_only() -> Node:
    return shared_node                   # a module variable only read here is untracked: the read copies the handle


def returned_reader(p: Node) -> Callable[[], int]:
    # `p` is captured by a def that is returned -> genuine escape -> stays `Ref<Node>`, never a borrowed `Node*`.
    def read() -> int:
        return p.val
    return read


def nested_global_installer(n: Node) -> Callable[[], int]:
    # The nested def declares `shared_node` global (not tracked by this frame, listed in shared_names) and
    # stores the captured `n` into it when it runs after this call returned -> `n` stays `Ref<Node>`.
    def install() -> int:
        global shared_node
        shared_node = n
        return n.val
    return install


class Lamp:
    power: int
    def __init__(self, p: int) -> None:
        self.power = p
    def lit(self) -> bool:
        return self.power > 0
    def merge(self, o: Lamp) -> int:
        return self.power + o.power
    @property
    def glow(self) -> int:
        return self.power * 2


class Stall:
    lamps: list[Lamp]
    spare: Lamp | None
    def __init__(self) -> None:
        self.lamps = []
        self.spare = None
    def field_read(self) -> int:
        if self.spare is not None:
            return self.spare.glow        # field-sourced receiver: the callee may clear `spare`, keeps its retain
        return 0
    def field_call(self) -> bool:
        if self.spare is not None:
            return self.spare.lit()
        return False


shared_lamp: Lamp | None = None


def glow_of(lp: Lamp) -> int:              # lp only read via -> : Borrowed -> `Lamp* lp`
    return lp.glow


def deref_loop(lamps: list[Lamp]) -> int:
    lamp: Lamp                            # declared ahead of the loop: deferred NullableRef storage
    total = 0
    for lamp in lamps:
        if lamp.lit() and lamp.glow > 0:
            total += lamp.power
    return total


def deref_kept(lp: Lamp | None, out: list[Lamp]) -> int:
    if lp is not None:
        n = lp.glow + lp.power            # narrowed, and owned: the list below takes it
        out.append(lp)
        return n
    return 0


def deref_narrowed(lp: Lamp | None) -> int:
    if lp is not None:
        return lp.glow + lp.power
    return 0


def deref_borrowed_arg(lp: Lamp | None) -> int:
    if lp is not None:
        return glow_of(lp)
    return 0


def deref_global() -> int:
    global shared_lamp
    shared_lamp = Lamp(1)
    if shared_lamp is not None:
        return shared_lamp.glow           # a module variable: a callee may rebind it, keeps its retain
    return 0


def deref_walrus(b: Lamp, flag: bool) -> int:
    cur: Lamp                             # bound on two branches: deferred NullableRef storage
    if flag:
        cur = Lamp(2)
    else:
        cur = Lamp(3)
    t = cur.merge(cur := b)               # the walrus rebinds `cur` while merge() runs: keeps its retain
    return t + cur.power


def deref_closure(flag: bool) -> int:
    cap: Lamp
    if flag:
        cap = Lamp(4)
    else:
        cap = Lamp(5)
    f = lambda: cap.glow                  # captured by the closure: the closure object, not this frame, owns it
    return f() + cap.power


def deref_generator(lamps: list[Lamp]) -> Iterator[int]:
    lamp: Lamp
    for lamp in lamps:
        yield lamp.glow                   # generator frame: keeps its retain


def loud_argument() -> int:
    x = Loud()
    return hold_loud(x)                   # its `__del__` does not keep it here


def hold_loud(x: Loud) -> int:
    x = Loud()
    return 1


def forwarded(out: list[Node], n: Node) -> Node:
    take(n)
    return take(n)                        # `take` keeps its parameter owning, so n's last use gives it up


def yielded(items: list[Node]) -> Iterator[Node]:
    for n in items:
        yield n


def found_node(items: list[Node], v: int) -> Node:
    best: Node | None = None
    for n in items:
        if n.val == v:
            best = n
    if best is None:
        raise ValueError("none")
    return best


def two_deferred(items: list[Node]) -> int:
    low = Node(1)
    high = Node(2)
    for n in items:
        if n.val < 3:
            low = n
        if n.val > 3:
            high = n
    return low.val + high.val


def given_up_in_its_loop() -> int:
    t = (Node(1), Node(2), Node(3))
    for i in range(3):
        x = t[i]
        if x.val == 2:
            hold = [t]
            hold.clear()
            return x.val
    return 0


def evaluated_ahead(v: int) -> tuple[Node, Node]:
    return (take_checked(Node(v)), take_checked(Node(v + 1)))


def same_node(a: Node, b: Node) -> bool:
    return a is b


@final
class Dim:
    level: int
    next: Dim | None
    def __init__(self, level: int) -> None:
        self.level = level
        self.next = None
    def raise_by(self, n: int) -> int:
        self.level += n
        return self.level


def dim_total(d: Dim | None) -> int:
    if d is None:
        return 0
    return d.level + dim_total(d.next)


# A cursor held across a call of the function it is in: it borrows unless the function stores the field.
def twice(d: Dim | None) -> int:
    if d is None:
        return 0
    rest = d.next
    return twice(rest) + twice(rest)


def matched_twice(d: Dim | None) -> int:
    match d:
        case Dim(level=0):
            return 0
        case Dim(next=rest):
            return matched_twice(rest) + matched_twice(rest)
        case None:
            return 1


def cut(d: Dim | None) -> int:
    if d is None:
        return 0
    rest = d.next
    n = cut(rest)
    d.next = None
    return n + cut(rest)


@final
class Rig:
    dim: Dim
    spare: Dim | None
    lock: threading.Lock
    def __init__(self) -> None:
        self.dim = Dim(1)
        self.spare = None
        self.lock = threading.Lock()
    def change(self) -> None:
        self.dim = Dim(2)
    def cursor_read(self) -> int:
        d = self.dim
        d.level = 3
        return d.raise_by(1) + dim_total(d)
    def cursor_nullable(self) -> int:
        d = self.spare
        if d is None:
            return 0
        return d.level
    def cursor_walk(self) -> int:
        n = 0
        d = self.spare
        while d is not None:
            n += d.level
            d = d.next
        return n
    def cursor_stored(self) -> int:
        d = self.dim
        self.change()
        return d.level
    def cursor_locked(self) -> int:
        with self.lock:
            d = self.dim
            n = d.level
        return n + d.level
    def cursor_unlocked(self) -> int:
        with self.lock:
            d = self.dim
        self.lock.acquire()
        self.lock.release()
        return d.level
    def cursor_escapes(self) -> Dim:
        d = self.dim
        d.level = 0
        return d
    def spare_read(self) -> int:
        if self.spare is not None:
            return self.spare.raise_by(1)     # nothing here can store `spare`: read through the pointer
        return 0
    def drop_spare(self, d: Dim) -> int:
        self.spare = None
        return d.level
    def spare_dropped(self) -> int:
        if self.spare is not None:
            return self.spare.raise_by(self.drop_spare(self.dim))
        return 0


def plain_receiver_call(a: Lamp, b: Lamp) -> int:
    c = Lamp(6)
    x = c.merge(b)                        # the hot path: a bare `c->merge(b)`, no copy, no walrus hold
    return x + a.merge(b)


def rebound_param(p: Lamp, q: Lamp, c: bool) -> int:
    if c:
        p = q                             # rebound in any form: an owning `Ref<Lamp>`, never a borrowed `Lamp*`
    return p.power + q.power


def walrus_receiver_call(b: Lamp) -> int:
    c = Lamp(7)
    return c.merge(c := b)                # the walrus parks the old `c` until the full-expression ends


def __main__() -> int:
    n = Node(1)
    m = Node(2)
    s = Sink()
    s.stash(n)
    box: list[Node] = []
    keep_ref(box, m)
    spawn(n)
    readers: list[Callable[[], int]] = []
    stash_reader(readers, n)
    print(pick(n, m, True).val + loopy([n, m], n) + trying(n)
          + s.read_only(m) + alias_escape(n) + cursor_case(n, m)
          + norm(n) + combine(n, m) + len(box)
          + order_by_adjusted([n, m], Bias(3)) + int(loop_floats([1.0, 2.0]))
          + only_called_lambda(n) + only_called_def(m) + len(readers))
    print(twice(Dim(1)), matched_twice(Dim(1)), cut(Dim(1)))
    # @final-class statically-dispatched instance-method calls (Phase 4)
    fb = FinalBox(7)
    fs = FinalScaler(3)
    fsink: list[FinalBox] = []
    fs.hold(fsink, fb)
    ps = PlainScaler(3)
    print(fs.scale(fb) + len(fsink) + ps.scale(fb))
    return 0
''',
}


class Cfg:
    def __init__(self, name: str) -> None:
        self.name = name
        self.ref_names: list[str] = []
        self.ref_params: list[str] = []
        self.shared_names: list[str] = []
        # block index -> {"label": str, "succ": [int], "flags": set[str],
        #                 "reads": [str], "defs": [str]}
        self.blocks: dict[int, dict] = {}
        # ssa value id -> {"kind": str, "var": str, "block": int,
        #                  "ops": [int], "uses": int}
        self.ssa: dict[int, dict] = {}

    def any_block(self, pred) -> bool:
        return any(pred(b) for b in self.blocks.values())

    def ssa_for(self, var: str, kind: str | None = None) -> list[dict]:
        return [v for v in self.ssa.values()
                if v["var"] == var and (kind is None or v["kind"] == kind)]


def parse_cfgs(text: str) -> dict[str, Cfg]:
    cfgs: dict[str, Cfg] = {}
    cur: Cfg | None = None
    curblk: dict | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        m = re.match(r"cfg (\S+)\s+entry=B(\d+)", line.strip())
        if m:
            cur = Cfg(m.group(1))
            cfgs[cur.name] = cur
            curblk = None
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("ref_names:"):
            cur.ref_names = s[len("ref_names:"):].split()
        elif s.startswith("ref_params:"):
            cur.ref_params = s[len("ref_params:"):].split()
        elif s.startswith("shared_names:"):
            cur.shared_names = s[len("shared_names:"):].split()
        else:
            mb = re.match(r"B(\d+) \[([^\]]*)\](.*?)->(.*)$", s)
            if mb:
                idx = int(mb.group(1))
                flags = set(mb.group(3).split())
                succ = [int(x[1:]) for x in mb.group(4).split()]
                curblk = {"label": mb.group(2), "succ": succ, "flags": flags,
                          "reads": [], "defs": [], "last_reads": []}
                cur.blocks[idx] = curblk
            else:
                mv = re.match(r"v(\d+)\s+(param|phi|def)\s+(\S+)\s+@B(\d+)(?:\s+\[([^\]]*)\])?\s+uses=(\d+)(\s+ESCAPES)?", s)
                if mv:
                    cur.ssa[int(mv.group(1))] = {
                        "kind": mv.group(2).strip(),
                        "var": mv.group(3),
                        "block": int(mv.group(4)),
                        "ops": [int(x[1:]) for x in (mv.group(5) or "").split()],
                        "uses": int(mv.group(6)),
                        "escapes": bool(mv.group(7)),
                    }
                    continue
                me = re.match(r"(read|def)\s+(\S+?)(\s+LAST)?$", s)
                if me and curblk is not None:
                    if me.group(1) == "read":
                        curblk["reads"].append(me.group(2))
                        if me.group(3):
                            curblk["last_reads"].append(me.group(2))
                    else:
                        curblk["defs"].append(me.group(2))
    return cfgs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", help="C++ Compiler")
    ap.add_argument("--ar", help="Archiver (e.g. llvm-ar)")
    ap.add_argument("--natpy", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--windows-toolchain", default=None)
    args = ap.parse_args()

    # Reset, not reuse: an incremental rerun over an unchanged source skips S4-S6 and prints no dump.
    work = reset_workdir(Path(args.workdir))
    src, out = work / "src", work / "out"
    src.mkdir(parents=True, exist_ok=True)
    for name, text in PROJECT.items():
        (src / name).write_text(text, encoding="utf-8")

    def emit(extra: list[str], tag: str) -> tuple[str, str]:
        odir = out / tag
        cmd = [args.natpy, str(src), "--main", "rcmod", "-c", "--out-dir", str(odir),
               "--cache-dir", str(work / f"cache-{tag}")] + extra

        if args.windows_toolchain:
            cmd += ["--windows-toolchain", args.windows_toolchain]
        if args.cxx:
            cmd += ["--cxx", args.cxx]
        if args.ar:
            cmd += ["--ar", args.ar]

        print(f"[refcount_analysis:{tag}] running:", " ".join(cmd))
        env = dict(os.environ, NATPY_DUMP_REFCOUNT="1")
        p = subprocess.run(cmd, cwd=REPO_ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode != 0:
            print(f"FAIL: natpy could not emit the project ({tag})")
            print(p.stderr[-4000:])
            sys.exit(1)
        return (p.stderr,
                (odir / "rcmod" / "__init__.cpp").read_text(encoding="utf-8"),
                (odir / "rcmod" / "__init__.h").read_text(encoding="utf-8"))

    dump_on, cpp_on, hdr_on = emit([], "on")
    _, cpp_off, hdr_off = emit(["-fno-refcount-opt"], "off")

    cfgs = parse_cfgs(dump_on)
    failures: list[str] = []

    def want(cond: bool, msg: str) -> None:
        if not cond:
            failures.append(msg)

    want("pick" in cfgs and "loopy" in cfgs and "trying" in cfgs,
         f"missing expected function CFGs; got {sorted(cfgs)}")

    def param_escapes(fn: str, var: str) -> bool | None:
        c = cfgs.get(fn)
        if not c:
            return None
        vals = c.ssa_for(var, "param")
        return vals[0]["escapes"] if len(vals) == 1 else None

    # Escape analysis: a param stored in a container or returned escapes; one
    # only read does not; an alias of an escaping value escapes too.
    want(param_escapes("Sink.stash", "n") is True, "Sink.stash: 'n' should escape (container store)")
    want(param_escapes("Sink.give_back", "n") is True, "Sink.give_back: 'n' should escape (returned)")
    want(param_escapes("Sink.read_only", "n") is False, "Sink.read_only: 'n' should NOT escape")
    want(param_escapes("alias_escape", "a") is True,
         "alias_escape: 'a' should escape through its alias 'c' into the list literal")

    if "pick" in cfgs:
        p = cfgs["pick"]
        want(set(p.ref_params) == {"a", "b"}, f"pick ref_params: {p.ref_params}")
        want("c" in p.ref_names and "c" not in p.ref_params, f"pick ref_names: {p.ref_names}")
        want("flag" not in p.ref_names, "pick: bool param 'flag' must not be tracked")
        want(p.any_block(lambda b: b["label"] == "entry" and "a" in b["reads"]),
             "pick: the entry block should read 'a'")
        want(p.any_block(lambda b: b["label"] == "if.then" and "b" in b["reads"]),
             "pick: an if.then block should read 'b'")
        want(p.any_block(lambda b: b["label"] == "if.join" and "c" in b["reads"]),
             "pick: an if.join block should read 'c'")
        # SSA: `a` (a param) has exactly one use -> a true-last-use candidate
        # for Phase 2's std::move.
        a_val = p.ssa_for("a", "param")
        want(len(a_val) == 1 and a_val[0]["uses"] == 1,
             f"pick: param 'a' should be one SSA value with one use; {a_val}")
        # `c` merges at a phi and that phi is what `return c` reads.
        want(len(p.ssa_for("c", "phi")) == 1 and p.ssa_for("c", "phi")[0]["uses"] == 1,
             f"pick: 'c' should have exactly one phi with one use; {p.ssa_for('c')}")
        want(len(p.ssa_for("c", "def")) == 2, f"pick: 'c' should have two defs; {p.ssa_for('c')}")
        # Liveness: every read in `pick` is a true last use (nothing is
        # aliased or reused) -- the shape Phase 2 turns into std::move.
        want(p.any_block(lambda b: b["label"] == "entry" and "a" in b["last_reads"]),
             "pick: 'read a' in entry must be a true last use")
        want(p.any_block(lambda b: b["label"] == "if.then" and "b" in b["last_reads"]),
             "pick: 'read b' in if.then must be a true last use")
        want(p.any_block(lambda b: b["label"] == "if.join" and "c" in b["last_reads"]),
             "pick: 'read c' in if.join must be a true last use")

    if "loopy" in cfgs:
        lo = cfgs["loopy"]
        want(set(lo.ref_params) == {"items", "base"}, f"loopy ref_params: {lo.ref_params}")
        want("total" not in lo.ref_names, "loopy: int local 'total' must not be tracked")
        want(lo.any_block(lambda b: b["label"] == "for.header" and "items" in b["reads"]),
             "loopy: the for.header block must read 'items' (loop-carried iterable)")
        want(not lo.any_block(lambda b: b["label"] == "entry" and "items" in b["reads"]),
             "loopy: the iterable read must NOT sit in the entry block")
        # SSA: `items` is used (in the loop header), so it is NOT dead -- but
        # because that use repeats, Phase 2 must not treat it as a last use.
        it_val = lo.ssa_for("items", "param")
        want(len(it_val) == 1 and it_val[0]["uses"] >= 1,
             f"loopy: param 'items' should be a live SSA value; {it_val}")
        # Liveness: the iterable read repeats (loop header), so it is NOT a
        # true last use -- the property that keeps Phase 2 from moving the
        # iterable away before the loop runs.
        want(not lo.any_block(lambda b: b["label"] == "for.header" and "items" in b["last_reads"]),
             "loopy: 'read items' in the for.header must NOT be a true last use")

    if "trying" in cfgs:
        tr = cfgs["trying"]
        want(tr.ref_params == ["x"], f"trying ref_params: {tr.ref_params}")
        want({"y", "z"} <= set(tr.ref_names), f"trying ref_names: {tr.ref_names}")
        want(tr.any_block(lambda b: b["label"] == "try.body" and "x" in b["reads"]),
             "trying: try.body should read 'x'")
        want(tr.any_block(lambda b: b["label"] == "try.handler0" and "x" in b["reads"]),
             "trying: try.handler0 should read 'x'")
        want(tr.any_block(lambda b: b["label"] == "try.finally" and "x" in b["reads"] and "z" in b["defs"]),
             "trying: try.finally should read 'x' and def 'z'")
        # the try.body's `return y.val` must reach the finally, not exit directly
        body = [i for i, b in tr.blocks.items() if b["label"].startswith("try.body")]
        fin = [i for i, b in tr.blocks.items() if b["label"] == "try.finally"]
        want(bool(body) and bool(fin) and any(fin[0] in tr.blocks[i]["succ"] for i in body),
             "trying: try.body must edge to try.finally (return routes through finally)")
        # Liveness: `y` (built in the try body, returned) is dead after its
        # read -> a true last use; `x` (also read in the handler and finally)
        # is not.
        want(tr.any_block(lambda b: b["label"].startswith("try.body") and "y" in b["last_reads"]),
             "trying: 'read y' in try.body must be a true last use")
        # `y = Node(...)` follows the throwing call, so it starts a `.cont` block
        want(tr.any_block(lambda b: b["label"] == "try.body.cont" and "y" in b["defs"]),
             "trying: the def of 'y' must sit in a try.body.cont block (exception-precise)")
        want(tr.any_block(lambda b: b["label"] == "try.body" and "x" in b["reads"]
                          and "x" not in b["last_reads"]),
             "trying: 'read x' in try.body must NOT be a last use (handler/finally read it)")

    # ---- exception/finally soundness: a value read on any path an exception
    # or jump can take out of a region is never a last use inside it ----
    def cpp_fn_early(text: str, name: str) -> str:
        best = ""
        for m in re.finditer(rf"^[^\n{{}};]*\b{re.escape(name)}\([^\n]*\{{$", text, re.M):
            end = text.find("\n}\n", m.start())
            if end != -1:
                best = text[m.start():end + 3]
        return best

    def no_last_use(fn: str, var: str, prefixes: tuple[str, ...]) -> None:
        c = cfgs.get(fn)
        want(c is not None, f"{fn}: missing CFG")
        if c is None:
            return
        want(c.any_block(lambda b: var in b["reads"]), f"{fn}: expected reads of {var!r}")
        bad = [b["label"] for b in c.blocks.values()
               if var in b["last_reads"] and b["label"].startswith(prefixes)]
        want(not bad, f"{fn}: read of {var!r} must not be a last use in {bad}")

    no_last_use("handler_raise", "x", ("try.body", "try.handler"))
    no_last_use("break_finally", "x", ("try.body",))
    no_last_use("else_raise", "x", ("try.body", "try.else"))
    no_last_use("nested_finally_def", "r", ("try.finally",))
    no_last_use("def_after_throw", "x", ("try.body",))
    no_last_use("gen_try", "x", ("try.body",))
    for fn in ("handler_raise", "break_finally", "else_raise", "def_after_throw"):
        body = cpp_fn_early(cpp_on, fn)
        want(body != "" and "std::move(x)" not in body, f"{fn} (opt on): must not std::move(x); got:\n{body}")
    nf = cpp_fn_early(cpp_on, "nested_finally_def")
    want(nf != "" and "std::move(r)" not in nf, f"nested_finally_def (opt on): must not std::move(r); got:\n{nf}")
    # a binding after a throw point is not seen by the throw edge
    dat = cfgs.get("def_after_throw")
    if dat is not None:
        want(dat.any_block(lambda b: b["label"].startswith("try.body.cont") and "x" in b["defs"]),
             "def_after_throw: the redefinition of 'x' must sit in a .cont block")

    # ---- Phase 2: emitted std::move, both directions ----
    def cpp_fn(text: str, name: str) -> str:
        """The emitted body of the (last) top-level definition of `name`:
        from its signature line to the next `}` at column 0."""
        best = ""
        for m in re.finditer(rf"^[^\n{{}};]*\b{re.escape(name)}\([^\n]*\{{$", text, re.M):
            end = text.find("\n}\n", m.start())
            if end != -1:
                best = text[m.start():end + 3]
        return best

    pick_on = cpp_fn(cpp_on, "pick")
    # `return c` moves a local without being told to.
    want(pick_on.count("std::move(") == 2 and "return c;" in pick_on,
         f"pick (opt on): expected 2 std::move (c=a, c=b) and a plain `return c`; got {pick_on}")
    want("std::move" not in cpp_fn(cpp_off, "pick"),
         "pick (opt off): -fno-refcount-opt must emit no std::move")
    # alias_escape: `c = a` (AssignRHS) and `[c]` (ContainerElement, Node has
    # no __del__) are last uses -> both moved.
    want("std::move" in cpp_fn(cpp_on, "alias_escape"), "alias_escape (opt on): expected a std::move")
    # `tuple(xs)` of a list: `natpy_from_list` takes the storage of a list given up, in `return tuple(xs)`
    # and everywhere else, whatever an item's `__del__` does (memory-model.md §4).
    for fn, moved in (("tuple_objects", True), ("tuple_louds", True), ("tuple_louds_kept", True), ("tuple_reread", False)):
        body = cpp_fn(cpp_on, fn)
        want("::natpy_from_list(" in body and ("natpy_from_list(std::move(held))" in body) == moved,
             f"{fn} (opt on): natpy_from_list {'must' if moved else 'must not'} take std::move(held); got: {body}")
    want("natpy_from_list(std::move(__result" in cpp_fn(cpp_on, "tuple_of_comprehension"),
         f"tuple_of_comprehension: got {cpp_fn(cpp_on, 'tuple_of_comprehension')}")
    want("hold_loud(std::move(x))" in cpp_fn(cpp_on, "loud_argument"),
         f"loud_argument (opt on): a `__del__` keeps no argument from moving; got: {cpp_fn(cpp_on, 'loud_argument')}")
    fw = cpp_fn(cpp_on, "forwarded")
    want(fw.count("std::move(n)") == 1 and "return rcmod::take(std::move(n));" in fw and "take(n);" in fw,
         f"forwarded (opt on): only the last use of an owning parameter moves; got: {fw}")
    want("co_yield std::move(n);" in cpp_fn(cpp_on, "yielded"),
         f"yielded (opt on): a yielded last use moves; got: {cpp_fn(cpp_on, 'yielded')}")
    want("return std::move(best).unwrap();" in cpp_fn(cpp_on, "found_node"),
         f"found_node (opt on): a narrowed local gives its reference up; got: {cpp_fn(cpp_on, 'found_node')}")
    td = cpp_fn(cpp_on, "two_deferred")
    want(re.search(r"auto high\w*_own = [^\n]*\n\s*auto low\w*_own = [^\n]*\n\s*if \(", td) is not None,
         f"two_deferred (opt on): both locals are owned before the first is stored; got: {td}")
    gl = cpp_fn(cpp_on, "given_up_in_its_loop")
    want("Node* x = " in gl and "std::move(t)" not in gl,
         f"given_up_in_its_loop (opt on): a loop's own tuple does not move inside it; got: {gl}")
    ea = cpp_fn(cpp_on, "evaluated_ahead")
    want(re.search(r"auto (__v\d+) = .*\n(?:.*\n)*?.*std::move\(\1\)", ea) is not None and "[&]" not in ea,
         f"evaluated_ahead (opt on): the first element's local is given up, with no lambda; got: {ea}")
    for name in ("Rig::cursor_read", "Rig::cursor_stored"):
        want(cpp_fn(cpp_off, name) != "" and ".get();" not in cpp_fn(cpp_off, name),
             f"{name} (opt off): no cursor; got: {cpp_fn(cpp_off, name)}")
    # Phase 3i: a local bound to a field borrows what it holds, in both directions.
    for name, decl in (("cursor_read", "Dim* d = this->dim.get();"), ("cursor_nullable", "Dim* d = this->spare.get();"),
                       ("cursor_walk", "Dim* d = this->spare.get();"), ("cursor_walk", "d = d->next.get();"),
                       ("cursor_stored", "rt::Ref<Dim> d = this->dim;"), ("cursor_unlocked", "d = this->dim;"),
                       ("cursor_locked", "d = this->dim;"), ("cursor_escapes", "rt::Ref<Dim> d = this->dim;"),
                       ("spare_read", "this->spare.natpy_deref()->raise_by("), ("spare_dropped", "this->spare.unwrap()")):
        body = cpp_fn(cpp_on, f"Rig::{name}")
        want(decl in body, f"Rig.{name} (opt on): expected `{decl}`; got: {body}")
    for name, decl in (("twice", "Dim* rest = d->next.get();"), ("matched_twice", "Dim* rest = __natpy_part"),
                       ("cut", "rt::NullableRef<Dim> rest = d->next;")):
        body = cpp_fn(cpp_on, name)
        want(decl in body, f"{name} (opt on): expected `{decl}`; got: {body}")
    # trying: `z = x` in the finally is x's last use -> AssignRHS move; the
    # earlier `x.val` reads are Plain (not moved).
    tr_on = cpp_fn(cpp_on, "trying")
    want(tr_on.count("std::move(x)") == 1,
         f"trying (opt on): exactly one std::move(x) (`z = x` in finally); got {tr_on.count('std::move(x)')}")
    # Sink.give_back returns its by-value param, which moves by itself; read_only only reads .val.
    gb_on = cpp_fn(cpp_on, "give_back")
    want("return n;" in gb_on and "Ref<Node> n)" in gb_on, f"give_back (opt on): a plain `return n` of an owning param; got {gb_on}")
    want("std::move" not in cpp_fn(cpp_on, "read_only"), "read_only (opt on): must not move (only reads .val)")
    # A name declared `global` is a module variable that outlives the frame: no move from it at its last use.
    for fn, name in (("global_return", "shared_node"), ("global_assign", "shared_text")):
        body = cpp_fn(cpp_on, fn)
        want(body != "" and f"std::move({name})" not in body,
             f"{fn} (opt on): must not std::move({name}); got: {body}")
    want("std::move(v)" in cpp_fn(cpp_on, "global_return"),
         "global_return (opt on): `shared_node = v` still moves the parameter v at its last use")
    # A module variable the function only reads is never tracked, so its read keeps copying the handle.
    gro = cpp_fn(cpp_on, "global_read_only")
    want(gro != "" and "std::move(shared_node)" not in gro and "shared_node" in gro,
         f"global_read_only (opt on): the module variable is read, never moved from; got: {gro}")
    gro_cfg = cfgs.get("global_read_only")
    want(gro_cfg is not None and "shared_node" not in gro_cfg.ref_names and not gro_cfg.shared_names,
         f"global_read_only: an undeclared module variable is neither tracked nor listed as shared; "
         f"{gro_cfg.ref_names if gro_cfg else None} {gro_cfg.shared_names if gro_cfg else None}")
    # A name declared global anywhere in the body, a nested def included, leaves the tracked names and is
    # listed as shared.
    for fn, name in (("global_return", "shared_node"), ("global_assign", "shared_text"),
                     ("nested_global_installer", "shared_node")):
        c = cfgs.get(fn)
        want(c is not None and name in c.shared_names and name not in c.ref_names,
             f"{fn}: {name!r} must be listed in shared_names and absent from ref_names; "
             f"{(c.shared_names, c.ref_names) if c else None}")

    # ---- Phase 3: cursor lowered to a bare T* alias ----
    cur_on = cpp_fn(cpp_on, "cursor_case")
    want(re.search(r"\bNode ?\* ?v ?= ?cfg\.get\(\);", cur_on) is not None,
         f"cursor_case (opt on): expected `Node* v = cfg.get();`; got:\n{cur_on}")
    want("operator->()" not in cpp_fn(cpp_off, "cursor_case"),
         "cursor_case (opt off): -fno-refcount-opt must not create a cursor")

    # ---- Phase 4: borrowed parameters as `T*` ----
    def sig(text: str, name: str) -> str:
        # a top-level definition line: `<ret-type> <name>(<params>) {`
        m = re.search(rf"^(?:int64_t|void|bool|double|(?:NatPy|rt)::[\w:<>* ]+) {re.escape(name)}\([^;{{]*\)(?: noexcept)?\s*\{{",
                      text, re.M)
        return m.group(0) if m else ""

    want(re.search(r"\bnorm\(Node ?\* ?v\)", sig(cpp_on, "norm")) is not None,
         f"norm (opt on): expected `int64_t norm(Node* v)`; got: {sig(cpp_on, 'norm')!r}")
    want(re.search(r"\bcombine\(Node ?\* ?a, ?Node ?\* ?b\)", sig(cpp_on, "combine")) is not None,
         f"combine (opt on): both params should be `Node*`; got: {sig(cpp_on, 'combine')!r}")
    want("Node* " not in sig(cpp_on, "keep_ref").replace("list<", ""),
         f"keep_ref (opt on): `v` escapes -> must stay Ref<Node>; got: {sig(cpp_on, 'keep_ref')!r}")
    want("Ref<Node> v" in sig(cpp_off, "norm") or "Node* v" not in sig(cpp_off, "norm"),
         "norm (opt off): -fno-refcount-opt must keep the owning Ref<Node> parameter")
    # combine passes a, b straight through to norm as pointers (no copy, no ->() dance)
    want(re.search(r"norm\(a\).*norm\(b\)", cpp_fn(cpp_on, "combine"), re.S) is not None,
         f"combine (opt on): should pass a/b straight to norm; got:\n{cpp_fn(cpp_on, 'combine')}")

    # ---- Phase 4 + closures: a param captured only by a synchronous-HOF
    # `key=` lambda does NOT escape and is borrowed; one captured by a
    # threading.Thread target does escape and stays owning. (Behaviour of the
    # thread case is tests/cases/refcount_elision_closures.py; the HOF case
    # can only be a codegen assertion -- `sorted(key=lambda)` hits a separate
    # NatPy generic-inference gap at C++ compile time, not at emit.)
    want(re.search(r"\border_by_adjusted\(rt::Ref<[^,]+> items, ?Bias ?\* ?bias\)",
                   sig(cpp_on, "order_by_adjusted")) is not None,
         f"order_by_adjusted (opt on): `bias` (captured by a sorted() key= lambda) "
         f"should be `Bias*`; got: {sig(cpp_on, 'order_by_adjusted')!r}")
    want("Ref<Bias> bias" in sig(cpp_off, "order_by_adjusted"),
         "order_by_adjusted (opt off): -fno-refcount-opt must keep the owning Ref<Bias>")
    want("Bias*" not in sig(cpp_on, "spawn") and "Node* payload" not in sig(cpp_on, "spawn"),
         f"spawn (opt on): `payload` escapes into a Thread target -> must stay Ref<Node>; "
         f"got: {sig(cpp_on, 'spawn')!r}")
    ob = cfgs.get("order_by_adjusted")
    if ob is not None:
        bias_val = ob.ssa_for("bias", "param")
        want(len(bias_val) == 1 and not bias_val[0]["escapes"],
             f"order_by_adjusted: param 'bias' must not escape (synchronous HOF capture); {bias_val}")
    sp = cfgs.get("spawn")
    if sp is not None:
        pay_val = sp.ssa_for("payload", "param")
        want(len(pay_val) == 1 and pay_val[0]["escapes"],
             f"spawn: param 'payload' must escape (Thread target capture); {pay_val}")

    # ---- Phase 4 + the non-escaping-closure refinement: a param captured
    # only by a call-only local *lambda* does not escape and is borrowed.
    # The def flavor is correctly non-escaping at the CFG level too (SSA
    # check below) but stays owning here: a nested def's capture reads fall
    # back to a flat, non-role-aware walk (cfg.cpp's
    # emit_closure_capture_reads), so `w` never produces the
    # AttrBase/MethodReceiver-shaped read Phase 4's borrow test requires --
    # a documented precision gap (refcount-elision.md), not a soundness one.
    want(re.search(r"\bonly_called_lambda\(Node ?\* ?v\)", sig(cpp_on, "only_called_lambda")) is not None,
         f"only_called_lambda (opt on): `v` (call-only local lambda) should be `Node*`; "
         f"got: {sig(cpp_on, 'only_called_lambda')!r}")
    want("Ref<Node> v" in sig(cpp_off, "only_called_lambda"),
         "only_called_lambda (opt off): -fno-refcount-opt must keep the owning Ref<Node>")
    want("Ref<Node> w" in sig(cpp_on, "only_called_def"),
         f"only_called_def (opt on): `w` stays Ref<Node> today (def capture-role gap); "
         f"got: {sig(cpp_on, 'only_called_def')!r}")
    want("Node* v" not in sig(cpp_on, "stash_reader"),
         f"stash_reader (opt on): `v` escapes into a stored closure -> must stay Ref<Node>; "
         f"got: {sig(cpp_on, 'stash_reader')!r}")

    ocl = cfgs.get("only_called_lambda")
    if ocl is not None:
        v_val = ocl.ssa_for("v", "param")
        want(len(v_val) == 1 and not v_val[0]["escapes"],
             f"only_called_lambda: param 'v' must not escape (call-only local lambda); {v_val}")
    ocd = cfgs.get("only_called_def")
    if ocd is not None:
        w_val = ocd.ssa_for("w", "param")
        want(len(w_val) == 1 and not w_val[0]["escapes"],
             f"only_called_def: param 'w' must not escape at the CFG level (call-only local def); {w_val}")
    sr = cfgs.get("stash_reader")
    if sr is not None:
        v_val2 = sr.ssa_for("v", "param")
        want(len(v_val2) == 1 and v_val2[0]["escapes"],
             f"stash_reader: param 'v' must escape (closure stored into a container); {v_val2}")

    # A parameter captured by a returned nested def is never borrowed, with or without a `global` inside it.
    for fn, name in (("returned_reader", "p"), ("nested_global_installer", "n")):
        # a Callable return type is `std::function<...>`, which `sig` does not match: read the first line
        head = (cpp_fn(cpp_on, fn).splitlines() or [""])[0]
        want(f"Ref<Node> {name}" in head and f"Node* {name}" not in head,
             f"{fn} (opt on): captured parameter {name!r} must stay `Ref<Node>`; got: {head!r}")
        c = cfgs.get(fn)
        vals = c.ssa_for(name, "param") if c else []
        want(len(vals) == 1 and vals[0]["escapes"],
             f"{fn}: param {name!r} must escape (captured by a returned def); {vals}")

    # ---- Phase 4: @final-class statically-dispatched instance methods ----
    # `@final` (no subclass) + no override set -> a read-only ref param is
    # borrowed just like a free function's; an escaping one stays owning.
    # -fno-refcount-opt keeps the owning Ref<...> either way.
    want(re.search(r"\bFinalScaler::scale\(FinalBox ?\* ?b\)", sig(cpp_on, "FinalScaler::scale")) is not None,
         f"FinalScaler::scale (opt on): read-only ref param should be `FinalBox*`; "
         f"got: {sig(cpp_on, 'FinalScaler::scale')!r}")
    want("Ref<FinalBox> b" in sig(cpp_off, "FinalScaler::scale"),
         "FinalScaler::scale (opt off): -fno-refcount-opt must keep the owning Ref<FinalBox>")
    want("FinalBox* b" not in sig(cpp_on, "FinalScaler::hold").replace("list<", ""),
         f"FinalScaler::hold (opt on): `b` escapes into a container -> must stay Ref<FinalBox>; "
         f"got: {sig(cpp_on, 'FinalScaler::hold')!r}")
    # An enum-kind parameter makes the method a member template; its *other*
    # reference parameters must keep the borrowed convention. The body is
    # header-only (a template cannot be split across .h/.cpp), so these read the
    # generated header rather than the .cpp the assertions above use.
    want(re.search(r"EnumScaler::scale\(FinalBox ?\* ?b, ", sig(cpp_on, "EnumScaler::scale")) is not None,
         f"EnumScaler::scale (opt on): an erased-enum param must not cost `b` the borrowed `FinalBox*`; "
         f"got: {sig(cpp_on, 'EnumScaler::scale')!r}")
    want("Ref<FinalBox> b" in sig(cpp_off, "EnumScaler::scale"),
         "EnumScaler::scale (opt off): -fno-refcount-opt must keep the owning Ref<FinalBox>")
    want("FinalBox* b" not in sig(cpp_on, "EnumScaler::hold").replace("list<", ""),
         f"EnumScaler::hold (opt on): `b` escapes into a container -> must stay Ref<FinalBox>; "
         f"got: {sig(cpp_on, 'EnumScaler::hold')!r}")
    # An erased enum parameter is treated exactly like the `str` it lowers to:
    # a deref-only use borrows it as `str*`...
    want(re.search(r"EnumScaler::shout\((?:NatPy::builtins::)?str ?\* ?m\)", sig(cpp_on, "EnumScaler::shout")) is not None,
         f"EnumScaler::shout (opt on): a deref-only erased-enum param should borrow as `str*`; "
         f"got: {sig(cpp_on, 'EnumScaler::shout')!r}")
    # ...but `.value` lowers to the RECEIVER ITSELF, so returning it hands out
    # the raw handle -- the CFG models that read as an identity (inheriting the
    # outer role) rather than a harmless `x->attr`, so this one stays owning.
    # `len(x)` is not a call once lowered -- it becomes `x->len()`, so its
    # argument sits in a deref-only position and borrows like `x.len()` does.
    want(re.search(r"EnumScaler::size\((?:NatPy::builtins::)?str ?\* ?m\)", sig(cpp_on, "EnumScaler::size")) is not None,
         f"EnumScaler::size (opt on): a `len()` argument should borrow as `str*`; "
         f"got: {sig(cpp_on, 'EnumScaler::size')!r}")
    want("Ref<str> m" in sig(cpp_on, "EnumScaler::leak"),
         f"EnumScaler::leak (opt on): an escaping `.value` identity read must keep the owning Ref<str>; "
         f"got: {sig(cpp_on, 'EnumScaler::leak')!r}")

    # the non-@final twin: identical method shape, but an open override set in
    # principle -> the structural (not just behavioural) proof that `ci.is_final`
    # is the actual gate, not e.g. "any class with only a read-only ref param".
    want("Ref<FinalBox> b" in sig(cpp_on, "PlainScaler::scale"),
         f"PlainScaler::scale (opt on): non-@final class must keep the owning Ref<FinalBox>; "
         f"got: {sig(cpp_on, 'PlainScaler::scale')!r}")
    # the borrowed param is passed straight through at the call site (no copy)
    want(re.search(r"scale\(fb\.get\(\)\)", cpp_fn(cpp_on, "__main__")) is not None,
         f"__main__ (opt on): `fs.scale(fb)` should pass `fb.get()`; "
         f"got:\n{cpp_fn(cpp_on, '__main__')}")

    def fn_body(cpp: str, name: str) -> str:
        m = re.search(r"^[^\n]*\b" + name + r"\([^\n]*\)(?: noexcept)? \{\n(.*?)^\}", cpp, re.S | re.M)
        return m.group(0) if m else ""

    ls = fn_body(cpp_on, "loop_sum")
    want("list<rt::Ref<Node>>* items" in ls, "loop_sum: iterated param 'items' should be borrowed")
    want("Node* n = __e.get();" in ls and "for (const auto& __e : *" in ls,
         "loop_sum: 'n' should be a loop cursor of a frozen loop")
    lf = fn_body(cpp_on, "loop_floats")
    want(re.search(r"for \((?:auto|double) v : \*\w+\)", lf) is not None and
         "getitem(" not in lf, f"loop_floats: a body that cannot change the list should be a frozen loop; got:\n{lf}")
    kl = fn_body(cpp_on, "loop_keep_last")
    want("last__natpy_borrow = n;" in kl and
         "if (last__natpy_borrow != nullptr) last = rt::natpy_borrow_to_owned(last__natpy_borrow);" in kl,
         "loop_keep_last: 'last' should be a raw shadow re-owned once after the loop")
    lm = fn_body(cpp_on, "loop_mutating")
    want("for (int64_t __li = 0;" in lm and "__li < rt::natpy_len(items)" in lm and "getitem(" in lm,
         "loop_mutating: a mutating body must keep the live length and getitem")
    lp = fn_body(cpp_on, "loop_reads_prev")
    want("operator->();" not in lp and "prev = std::move(n);" in lp,
         "loop_reads_prev: 'prev' read in the loop -> no cursor, but the loop variable moves at its last use")
    want("__e.get()" not in cpp_off, "-fno-refcount-opt must not emit loop cursors or frozen loops")

    # ---- Phase 5: frame-bound NullableRef locals dereference in place (`natpy_deref`), both directions ----
    dl = cpp_fn(cpp_on, "deref_loop")
    want(re.search(r"\blamp\.natpy_deref\(\)->lit\(", dl) is not None and
         re.search(r"\blamp\.natpy_deref\(\)->__natpy_get_glow\(", dl) is not None and
         re.search(r"\blamp\.natpy_deref\(\)->power\b", dl) is not None and "lamp.unwrap()" not in dl,
         f"deref_loop (opt on): the deferred loop local must be read through natpy_deref(); got:\n{dl}")
    dk = cpp_fn(cpp_on, "deref_kept")
    want(re.search(r"\blp\.natpy_deref\(\)->__natpy_get_glow\(", dk) is not None and
         re.search(r"\blp\.natpy_deref\(\)->power\b", dk) is not None and "append(std::move(lp).unwrap())" in dk,
         f"deref_kept (opt on): an owned narrowed parameter is read through natpy_deref(), then given up; got:\n{dk}")
    dn = cpp_fn(cpp_on, "deref_narrowed")
    want("(Lamp* lp)" in dn and "if (lp != nullptr)" in dn and "lp->__natpy_get_glow(" in dn and "lp->power" in dn,
         f"deref_narrowed (opt on): a `T | None` parameter only read is a `Lamp*`; got:\n{dn}")
    dba = cpp_fn(cpp_on, "deref_borrowed_arg")
    want("glow_of(lp)" in dba,
         f"deref_borrowed_arg (opt on): a borrowed parameter is lent on as it is; got:\n{dba}")
    want(re.search(r"\bsame_node\(Node ?\* ?a, ?Node ?\* ?b\)", cpp_fn(cpp_on, "same_node")) is not None,
         f"same_node (opt on): `is` only compares pointers; got: {cpp_fn(cpp_on, 'same_node')}")
    want("dim_total(d->next.get())" in cpp_fn(cpp_on, "dim_total"),
         f"dim_total (opt on): a nullable field is lent without a copy; got: {cpp_fn(cpp_on, 'dim_total')}")
    want(re.search(r"\bglow_of\(Lamp ?\* ?lp\)", sig(cpp_on, "glow_of")) is not None,
         f"glow_of (opt on): expected a borrowed `Lamp* lp`; got {sig(cpp_on, 'glow_of')!r}")
    # negatives: nothing a callee could rebind or drop out from under the pointer may borrow
    for fn, why in (("field_read", "a field-sourced receiver"), ("field_call", "a field-sourced receiver"),
                    ("deref_global", "a module variable"), ("deref_walrus", "a walrus-rebound local"),
                    ("deref_generator", "a generator frame local")):
        body = cpp_fn(cpp_on, fn)
        want(body != "" and "natpy_deref" not in body and "unwrap()->" in body,
             f"{fn} (opt on): {why} must keep the retaining unwrap() read; got:\n{body}")
    dc = cpp_fn(cpp_on, "deref_closure")
    want("cap.unwrap()->__natpy_get_glow(" in dc and "cap.natpy_deref()->power" in dc,
         f"deref_closure (opt on): the closure-captured read keeps unwrap(), the frame's own read borrows; got:\n{dc}")
    want("natpy_deref" not in cpp_off and "lamp.unwrap()->" in cpp_fn(cpp_off, "deref_loop"),
         "-fno-refcount-opt must emit no natpy_deref and keep the literal unwrap() reads")

    # ---- a walrus rebinding a method call's receiver (control-flow.md §5, "evaluation order") ----
    # The hot path is untouched: an ordinary call on a local / borrowed receiver stays the bare `->` call, with no
    # copy of the receiver and no walrus helper, exactly as before the fix.
    prc = cpp_fn(cpp_on, "plain_receiver_call")
    want(" = c->merge(b);\n" in prc and "a->merge(std::move(b))" in prc and "natpy_walrus_rebind" not in prc and
         "natpy_copy" not in prc and re.search(r"\b__v\d", prc) is None,
         f"plain_receiver_call (opt on): an ordinary receiver call must be the bare `c->merge(b)`; got:\n{prc}")
    want(re.search(r"\bplain_receiver_call\(Lamp ?\* ?a,", sig(cpp_on, "plain_receiver_call")) is not None,
         f"plain_receiver_call (opt on): `a` stays a borrowed `Lamp*`; got {sig(cpp_on, 'plain_receiver_call')!r}")
    want(re.search(r"\brebound_param\(rt::Ref<Lamp> p,", sig(cpp_on, "rebound_param")) is not None,
         f"rebound_param (opt on): a rebound parameter must own a `Ref<Lamp>`; got {sig(cpp_on, 'rebound_param')!r}")
    wrc = cpp_fn(cpp_on, "walrus_receiver_call")
    # Python evaluates the receiver before the argument's walrus: the receiver is copied first, in order
    # (control-flow.md §5, "Evaluation order"), so the old `c` stays alive for the call.
    want(re.search(r"auto (__v\d+) = c;\s+(?:#line [^\n]*\n\s+)?return \1->merge\(rt::natpy_walrus_rebind\(c, b\)\);", wrc) is not None,
         f"walrus_receiver_call (opt on): `c.merge(c := b)` must keep the old `c` alive; got:\n{wrc}")

    if failures:
        for f in failures:
            if f:
                print("FAIL:", f)
        print("\n--- dump ---\n", dump_on[-6000:])
        return 1
    print(f"PASS: refcount-elision CFG + move insertion ({len(cfgs)} function CFGs analyzed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
