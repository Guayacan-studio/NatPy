# Bases whose methods take keyword-only parameters, overridden from another module.
from __future__ import annotations
from abc import ABC, abstractmethod


class TestingRunnerHelper:
    frames_run: int

    def __init__(self) -> None:
        self.frames_run = 0

    def run_frame(self, *, frames: int = 1) -> int:
        self.frames_run += frames
        return self.frames_run


class Stepper(ABC):
    @abstractmethod
    def step(self, x: int, *, by: int = 1) -> int: ...


class Cell[T]:
    def put(self, value: T, *, times: int = 1) -> str:
        return "Cell" + str(times)
