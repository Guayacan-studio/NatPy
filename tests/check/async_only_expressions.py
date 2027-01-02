"""A module that uses a name of the async classes in an expression alone: one error, and not one about imports."""
print(str(ExceptionGroup("only expressions", [ValueError("x")])))  # ERR statement of kind 'Expr' is not allowed at module top level; only imports, class/function declarations, annotated variable declarations, and type aliases are permitted
