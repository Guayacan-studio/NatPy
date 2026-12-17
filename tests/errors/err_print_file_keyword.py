# natpy-test: kind=error expect=error error-stage=check
# summary: print() supports only the sep=/end=/flush= keywords; any other (file=) is a compile
#   error rather than being silently dropped
# exercises: 05-stdlib/builtins.md
# expect-error: print() keyword 'file' is not supported (only sep=, end= and flush=)


def __main__() -> int:
    print("x", file=None)
    return 0
