from __future__ import annotations

from deflib.framing import Record, header, holder, mix, tag_with


def __main__() -> int:
    # `magic` is skipped while a later argument is passed: the consumer fills it from the default
    # expression the bundle's .ntpi carries.
    assert header(width=3) == b"NP\x00NP\x00NP\x00."
    assert mix(1, c="y") == "1 -3 y [1, 2] 2.5 2"
    assert mix(1, e=0.1) == "1 -3 x [1, 2] 0.1 2"
    assert mix(1, f=b"abc") == "1 -3 x [1, 2] 2.5 3"
    assert mix(1, 2, d=[7]) == "1 2 x [7] 2.5 2"
    # The factory of Record's field replaces the frame that the call has already read.
    assert tag_with(holder.frame, Record()) == "b'old' [3]"
    assert holder.frame.tag == b"new"
    print("ok")
    return 0
