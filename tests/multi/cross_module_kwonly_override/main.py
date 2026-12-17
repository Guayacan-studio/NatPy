# Overrides of imported keyword-only methods share the base's bundle struct.
from __future__ import annotations
from runners import Cell, Stepper, TestingRunnerHelper


class GameRunner(TestingRunnerHelper):
    def run_frame(self, *, frames: int = 1) -> int:
        return super().run_frame(frames=frames * 10)


class DoubleStepper(Stepper):
    def step(self, x: int, *, by: int = 1) -> int:
        return x + 2 * by


class IntCell(Cell[int]):
    def put(self, value: int, *, times: int = 1) -> str:
        return "IntCell:" + super().put(value, times=times + 1)


class EchoCell[T](Cell[T]):
    def put(self, value: T, *, times: int = 1) -> str:
        return "Echo" + str(value) + ":" + super().put(value, times=times)


def __main__() -> int:
    game = GameRunner()
    assert game.run_frame() == 10
    assert game.run_frame(frames=2) == 30
    helper: TestingRunnerHelper = game
    assert helper.run_frame(frames=1) == 40

    stepper: Stepper = DoubleStepper()
    assert stepper.step(1) == 3
    assert stepper.step(1, by=4) == 9

    cell: Cell[int] = IntCell()
    assert cell.put(1) == "IntCell:Cell2"
    assert cell.put(1, times=5) == "IntCell:Cell6"
    echo: Cell[str] = EchoCell[str]()
    assert echo.put("z", times=2) == "Echoz:Cell2"
    print("ok")
    return 0
