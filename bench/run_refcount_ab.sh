#!/usr/bin/env bash
# A/B micro-benchmark for the refcount-elision pass
# (docs/04-compiler-internals/refcount-elision.md).
#
# Builds bench/refcount_ab.py to a real binary twice under --no-gc -O2 --
# once with the pass on, once off -- and reports, for each:
#   * the elision forms the pass emitted into the project TU
#     (std::move sites, borrowed `T*` parameters, cursor aliases), and
#   * wall time of a fixed workload.
#
# The retain/release tallies (-DNATPY_RT_REFCOUNT_STATS) are also wired in
# refcount_ab.py; enable them by rebuilding the stdlib archive with that
# define if you want exact counts. Not CI-gated; a PR artifact.
#
# Usage: bench/run_refcount_ab.sh [path-to-natpy]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NATPY="${1:-$ROOT/build/natpy}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

run_one() {
    local tag="$1" flag="$2"
    local out="$WORK/$tag" bin="$WORK/$tag.bin"
    "$NATPY" --no-gc "$flag" --cxxflags "-O2" \
        -o "$bin" --out-dir "$out" --main refcount_ab "$ROOT/bench/refcount_ab.py" >/dev/null

    local cpp="$out/refcount_ab/__init__.cpp"
    printf '\n=== %s (%s) ===\n' "$tag" "$flag"
    printf '  std::move sites      : %s\n' "$(grep -c 'std::move(' "$cpp" || true)"
    printf '  borrowed T* params   : %s\n' "$(grep -cE '\b(Vec|int64_t) \w+\(Vec ?\*' "$cpp" || true)"
    printf '  cursor / -> passes   : %s\n' "$(grep -cE '\.operator->\(\)' "$cpp" || true)"

    local reps=5 best=99999 t
    for _ in $(seq $reps); do
        t=$(python3 -c 'import subprocess,time; s=time.perf_counter(); subprocess.run(["'"$bin"'"],capture_output=True); print(time.perf_counter()-s)')
        awk -v a="$t" -v b="$best" 'BEGIN{exit !(a<b)}' && best=$t
    done
    printf '  best of %d wall       : %.4fs\n' "$reps" "$best"
}

run_one "opt-on"  "-frefcount-opt"
run_one "opt-off" "-fno-refcount-opt"
