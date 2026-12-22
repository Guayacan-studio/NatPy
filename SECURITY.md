# Security policy

Report a vulnerability privately through
[GitHub's private vulnerability reporting](https://github.com/Guayacan-studio/NatPy/security/advisories/new), not in a
public issue or pull request.

Useful in a report: the NatPy version (`natpy --version`) or commit, the platform and C++ toolchain, the smallest input
that shows the problem, and what an attacker gains from it.

In scope: the compiler (`natpy`), the runtime and standard library that compiled programs link, and the build and
release pipeline. Fixes go into `main` and the next release.
