# Differential-audit repros (not run by the harness)

Minimal programs where the NatPy-compiled binary diverges from CPython, or where the checker accepts a program
the C++ compiler then rejects, found by the CPython-vs-NatPy differential audit and **not fixed** in that branch
(they touch areas other work is changing, or need a design decision). Each file states what CPython prints and
what NatPy does. Run one with `natpy --main <stem> <file>` and compare with
`PYTHONPATH=runtime/python python -c "import <stem>, sys; sys.exit(<stem>.__main__())"`.
When a repro is fixed, turn it into a `tests/cases` fixture and delete it here.
