"""unittest -- unit testing framework.

NatPy's ``unittest`` module (scope-triage.md). This is a **no-op whitelist** entry:
real unit testing would need OS-level process model and introspection, which are out
of scope for this pass.  The module exists purely so user code can import from it
without triggering an unresolved-import error.

All classes/functions here raise ``NotImplementedError`` -- they are placeholders for
a future implementation pass that would depend on OS-level primitives.
"""
from __future__ import annotations


class TestCase:
    """Stub: test case base class (not yet implemented).

    NatPy has no embedded interpreter or process model.  This stub lets user code
    that imports from ``unittest`` compile without error.
    """

    def __init__(self) -> None:
        pass

    def setUp(self) -> None:
        pass

    def tearDown(self) -> None:
        pass

    def assertEqual(self, first: object, second: object, msg: str | None = None) -> None:
        raise NotImplementedError("TestCase.assertEqual is not yet implemented")

    def assertNotEqual(self, first: object, second: object, msg: str | None = None) -> None:
        raise NotImplementedError("TestCase.assertNotEqual is not yet implemented")

    def assertTrue(self, expr: bool, msg: str | None = None) -> None:
        raise NotImplementedError("TestCase.assertTrue is not yet implemented")

    def assertFalse(self, expr: bool, msg: str | None = None) -> None:
        raise NotImplementedError("TestCase.assertFalse is not yet implemented")

    def assertIsNone(self, obj: object, msg: str | None = None) -> None:
        raise NotImplementedError("TestCase.assertIsNone is not yet implemented")

    def assertIsNotNone(self, obj: object, msg: str | None = None) -> None:
        raise NotImplementedError("TestCase.assertIsNotNone is not yet implemented")


class TestSuite:
    """Stub: test suite (not yet implemented).

    Same rationale as ``TestCase`` above -- not yet implemented, just a stub.
    """

    def __init__(self) -> None:
        pass

    def addTest(self, test: TestCase) -> None:
        raise NotImplementedError("TestSuite.addTest is not yet implemented")


def main() -> None:
    """Stub: run all tests (not yet implemented).

    Same rationale as ``TestCase`` above -- not yet implemented, just a stub.
    """
    pass
