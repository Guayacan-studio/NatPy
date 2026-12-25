#!/usr/bin/env bash
# A/B micro-benchmark for the store-effects pass (docs/04-compiler-internals/store-effects.md §5).
#
# Builds bench/store_effects_ab.py under --no-gc and the GC, -O2, two ways each:
#   * analysis -- the pass as shipped: only the reads something may release are pinned;
#   * none     -- -fno-store-effect-pins: nothing pinned (unsound in general).
# and reports the pinned reads in the emitted TU and the best wall time of a few runs, interleaved so machine drift
# hits every variant alike. Not CI-gated.
#
# Usage: bench/run_store_effects_ab.sh [path-to-natpy] [extra natpy args, e.g. --cxx <clang++>]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NATPY="${1:-$ROOT/build/natpy}"
shift || true
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

build_one() {
    local tag="$1" backend="$2"
    shift 2
    local out="$WORK/$tag-$backend" bin="$WORK/$tag-$backend.exe" flags=()
    [ "$backend" = "no-gc" ] && flags+=(--no-gc)
    [ "$tag" = "none" ] && flags+=(-fno-store-effect-pins)
    "$NATPY" "${flags[@]}" --cxxflags "-O2" "$@" \
        -o "$bin" --out-dir "$out" --main store_effects_ab "$ROOT/bench/store_effects_ab.py" >/dev/null
    printf '%-8s %-6s pinned reads: %s\n' "$tag" "$backend" \
        "$(grep -c 'natpy_copy(' "$out/store_effects_ab/__init__.cpp" || true)"
}

time_one() {
    python -c 'import subprocess,sys,time; s=time.perf_counter(); subprocess.run([sys.argv[1]],capture_output=True,check=True); print(time.perf_counter()-s)' "$1"
}

for backend in no-gc gc; do
    build_one analysis "$backend" "$@"
    build_one none "$backend" "$@"
done

for backend in no-gc gc; do
    declare -A best=([analysis]=99999 [none]=99999)
    for _ in 1 2 3 4 5; do
        for tag in analysis none; do
            t=$(time_one "$WORK/$tag-$backend.exe")
            awk -v a="$t" -v b="${best[$tag]}" 'BEGIN{exit !(a<b)}' && best[$tag]=$t
        done
    done
    for tag in analysis none; do
        printf '%-6s %-8s best of 5: %.4fs\n' "$backend" "$tag" "${best[$tag]}"
    done
    unset best
done
