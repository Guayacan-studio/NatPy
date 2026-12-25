# A package that offers what a module of the same name declares, and a function named like a module nobody imports.
from .tool import tool


def helper() -> str:
    return "of the package"
