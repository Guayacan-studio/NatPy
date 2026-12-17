#!/usr/bin/env bash
# A/B micro-benchmark for the final builtin containers (collections.md §4a): builds
# bench/containers_ab.py with two NatPy checkouts -- each with its own natpy and its own stdlib,
# compiled here at the benchmark's flavor -- and reports, for each:
#   * best-of-5 wall time of the fixed workload, and
#   * how many indirect calls the hot `list_methods` function makes (x86-64/arm64 disassembly).
#
# Each checkout must already have a `local_debug` build (`scons build/scons/<key>/bin/natpy stdlib`).
# Not CI-gated; a PR artifact.
#
# Usage: bench/run_containers_ab.sh <checkout-A> <checkout-B> [--no-gc] [-flto]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
A="$(cd "$1" && pwd)"
B="$(cd "$2" && pwd)"
shift 2
EXTRA=("$@")
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

build_dir() { ls -d "$1"/build/scons/local_debug-*/ | head -1; }

run_one() {
    local tag="$1" checkout="$2"
    local bdir natpy version libs bin
    bdir="$(build_dir "$checkout")"
    natpy="$bdir/bin/natpy"
    version="$("$natpy" --version | awk '{print $2}')"
    libs="$WORK/$tag/bundles"
    bin="$WORK/$tag/containers_ab"
    mkdir -p "$libs"
    "$natpy" --emit library --no-stdlib --lib-name natpy_stdlib --lib-version "$version" -O 3 ${EXTRA[@]+"${EXTRA[@]}"} \
        --native-archive "$bdir/stdlib/lib/libnatpy_miniz.a" -I "$checkout/runtime/python/natpy_stdlib" \
        --out-dir "$WORK/$tag/stdlib-out" --cache-dir "$WORK/$tag/stdlib-cache" -o "$libs" \
        "$checkout/runtime/python/natpy_stdlib" >/dev/null
    "$natpy" -O 3 ${EXTRA[@]+"${EXTRA[@]}"} --lib-search "$libs" -o "$bin" --out-dir "$WORK/$tag/out" \
        --cache-dir "$WORK/$tag/cache" --main containers_ab "$ROOT/bench/containers_ab.py" >/dev/null

    printf '\n=== %s (%s %s) ===\n' "$tag" "$version" "${EXTRA[*]-}"
    local indirect
    indirect="$(objdump -d --no-show-raw-insn "$bin" 2>/dev/null |
        awk '/list_methods.*>:$/{f=1;next} f&&/^$/{f=0} f' | grep -cE '\b(blr|callq?\s+\*)' || true)"
    printf '  indirect calls in list_methods : %s\n' "$indirect"

    local reps=5 best=99999 t
    for _ in $(seq $reps); do
        t=$(python3 -c 'import subprocess,time; s=time.perf_counter(); subprocess.run(["'"$bin"'"],capture_output=True,check=True); print(time.perf_counter()-s)')
        awk -v a="$t" -v b="$best" 'BEGIN{exit !(a<b)}' && best=$t
    done
    printf '  best of %d wall                 : %.4fs\n' "$reps" "$best"
    printf '  per workload (last run)        : %s\n' "$("$bin" | tail -1)"
}

run_one A "$A"
run_one B "$B"
