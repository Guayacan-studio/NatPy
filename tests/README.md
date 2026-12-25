# NatPy Test Battery

Fixtures and the harness that drive NatPy's development. The design is specified
in [`docs/04-compiler-internals/testing.md`](../docs/04-compiler-internals/testing.md);
this README is the operational quick-start.

## Layout

```
tests/
├── cases/    # single-module positive fixtures (must compile, run, and self-check)
├── errors/   # single-module negative fixtures (must be rejected with a diagnostic)
├── check/    # modules whose exact diagnostics are marked line by line (# ERR ...)
├── multi/    # multi-module projects (one directory + natpy-test.toml each)
└── harness/  # run_tests.py + directives.py
```

Every positive fixture is **valid, self-checking NatPy source**: it validates
its own logic with `assert`, and it is *also* valid CPython, so the harness can
run it under CPython (the reference oracle) and under the NatPy-compiled binary
and require identical behavior (differential testing).

## Fixture conventions

- First lines are a directive block of `#` comments (`# natpy-test: …`,
  `# summary:`, `# exercises:`, and for negatives `# expect-error:`).
- `from __future__ import annotations` is the first statement (so forward
  references and `T | None` never need runtime evaluation).
- `@dataclass` is imported from `dataclasses`; `value_type` and `cast` from
  `natpy` (the shim in `../runtime/python`).
- None-returning functions are annotated `-> None` (Python has no `void`).
- Multi-module projects declare their entry module and expectation in
  `natpy-test.toml`.

## Running

The harness needs no compiler for the oracle tier — this validates the fixtures
themselves today:

```bash
python3 tests/harness/run_tests.py --oracle-only
```

Once the `natpy` compiler is built, run the full differential suite (drop
`--oracle-only`, point at the executable, and give a C++ compiler for the
build/run tiers):

```bash
python3 tests/harness/run_tests.py --natpy build/natpy --cxx clang++
```

Useful flags: `--max-stage {parse,check,emit,build,run}` caps how far each
fixture is pushed (raise it as the compiler grows); `--filter '<glob>'` selects
fixtures by name.

## Adding a fixture

1. Drop a `.py` in `cases/` (positive) or `errors/` (negative), or a directory
   with `natpy-test.toml` in `multi/`.
2. Give it a directive header and, for positives, `assert`s that prove the
   behavior.
3. Confirm it passes the oracle: `python3 tests/harness/run_tests.py --oracle-only --filter '<name>'`.
4. List the doc(s) it pins in `exercises:` so a spec change can find it.
