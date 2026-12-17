"""A CPU- and memory-budgeted job scheduler for the test harness (testing.md §9).

Every piece of work of a harness run -- a fixture's natpy build and run, a shard of the aggregate's run, the fuzzing
step, an end-to-end script -- is one `Job`. A job asks for a range of CPUs (`cpus_min`..`cpus_max`: a natpy build passes
its grant on as `-j`) and an amount of memory that grows with the CPUs it gets, and the scheduler starts it only when
both fit in what the running jobs leave of the budget. Jobs start longest first (`weight`, an estimate in seconds), so
the long ones never end up alone at the tail of the run; a job that cannot start yet does not hold back shorter jobs
that fit, but a CPU-hungry one waiting at the head of the queue is granted at least `cpus_min` as soon as that much is
free, before any shorter job is started in its place.

The budget defaults to the machine: every CPU this process may run on, and the physical memory available when the run
starts (less a reserve for the system). A job may submit follow-up jobs (an aggregate build submits its run shards), so
the queue grows while it runs.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from typing import Callable

# Kept free of the budget: the OS, the harness itself and whatever the agent runs beside the tests.
_MEMORY_RESERVE_MB = 1024


def machine_cpus() -> int:
    """The CPUs this process may run on (its affinity, cgroup quota on Python 3.13+), at least 1."""
    count = getattr(os, "process_cpu_count", None)
    value = count() if count is not None else None
    if not value and hasattr(os, "sched_getaffinity"):
        value = len(os.sched_getaffinity(0))
    return max(1, value or os.cpu_count() or 1)


def available_memory_mb() -> int:
    """Physical memory available to new processes now, in MiB (total physical memory when the OS does not say)."""
    if sys.platform == "win32":
        class _MemoryStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        status = _MemoryStatus()
        status.dwLength = ctypes.sizeof(_MemoryStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullAvailPhys // (1024 * 1024))
        return 8192
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/meminfo", encoding="ascii") as meminfo:
                for line in meminfo:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) // 1024
        except OSError:
            pass
    if sys.platform == "darwin":
        # macOS reclaims its file cache and compresses memory on demand, so its "free" pages understate what a new
        # process gets: count everything but what is wired and what the compressor holds.
        try:
            total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True,
                                       check=True).stdout.strip())
            vm = subprocess.run(["vm_stat"], capture_output=True, text=True, check=True).stdout
            page = 4096
            pinned = 0
            for line in vm.splitlines():
                if "page size of" in line:
                    page = int(line.split("page size of")[1].split()[0])
                elif line.startswith(("Pages wired down:", "Pages occupied by compressor:")):
                    pinned += int(line.split(":")[1].strip().rstrip("."))
            return max(1024, (total - pinned * page) // (1024 * 1024))
        except (OSError, ValueError, subprocess.CalledProcessError):
            pass
    try:
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // (1024 * 1024))
    except (AttributeError, ValueError, OSError):
        return 8192


def default_memory_budget_mb() -> int:
    return max(1024, available_memory_mb() - _MEMORY_RESERVE_MB)


@dataclass
class Job:
    """One unit of work. `run(cpus)` does it with the CPUs granted and returns its result."""
    name: str
    run: Callable[[int], object]
    weight: float = 1.0
    cpus_min: int = 1
    cpus_max: int = 1
    # Memory the job needs: `mem_base_mb` plus `mem_per_cpu_mb` for every CPU granted.
    mem_base_mb: int = 256
    mem_per_cpu_mb: int = 0
    # Filled in by the scheduler.
    cpus: int = 0
    result: object = None
    error: BaseException | None = None
    seq: int = field(default=0, repr=False)

    def memory_mb(self, cpus: int) -> int:
        return self.mem_base_mb + self.mem_per_cpu_mb * cpus


class Scheduler:
    """Runs jobs under a CPU and a memory budget; see the module docstring."""

    def __init__(self, cpus: int, memory_mb: int, on_done: Callable[["Scheduler", Job], None]) -> None:
        self.cpus = max(1, cpus)
        self.memory_mb = max(256, memory_mb)
        self._on_done = on_done
        self._lock = threading.Condition()
        self._pending: list[Job] = []
        self._free_cpus = self.cpus
        self._free_mb = self.memory_mb
        self._running = 0      # jobs holding CPUs and memory
        self._unfinished = 0   # jobs started whose on_done has not returned yet
        self._seq = 0

    def submit(self, job: Job) -> None:
        """Queues a job; callable from `on_done` and from inside a running job."""
        job.cpus_max = max(1, min(job.cpus_max, self.cpus))
        job.cpus_min = max(1, min(job.cpus_min, job.cpus_max))
        with self._lock:
            self._seq += 1
            job.seq = self._seq
            self._pending.append(job)
            self._pending.sort(key=lambda j: (-j.weight, j.seq))
            self._lock.notify_all()

    def _grant(self, job: Job) -> int:
        """The CPUs `job` would get now (0: it does not fit). A job that needs more memory than the whole budget runs
        alone rather than never."""
        cpus = min(job.cpus_max, self._free_cpus)
        while cpus >= job.cpus_min:
            need = job.memory_mb(cpus)
            if need <= self._free_mb or (self._running == 0 and cpus == job.cpus_min):
                return cpus
            cpus -= 1
        return 0

    def _pick(self) -> tuple[Job, int] | None:
        for index, job in enumerate(self._pending):
            cpus = self._grant(job)
            if cpus:
                del self._pending[index]
                return job, cpus
            # The head of the queue waits for more than one CPU: what frees up goes to it first.
            if index == 0 and job.cpus_min > 1:
                return None
        return None

    def _start(self, job: Job, cpus: int) -> None:
        job.cpus = cpus
        self._free_cpus -= cpus
        self._free_mb -= job.memory_mb(cpus)
        self._running += 1
        threading.Thread(target=self._work, args=(job,), name=job.name, daemon=True).start()

    def _work(self, job: Job) -> None:
        try:
            job.result = job.run(job.cpus)
        except BaseException as error:  # reported by on_done, never lost with the thread
            job.error = error
        with self._lock:
            self._free_cpus += job.cpus
            self._free_mb += job.memory_mb(job.cpus)
            self._running -= 1
            self._lock.notify_all()
        # Outside the lock: on_done may print, and may submit more jobs.
        try:
            self._on_done(self, job)
        finally:
            with self._lock:
                self._unfinished -= 1
                self._lock.notify_all()

    def run(self) -> None:
        """Runs until every submitted job (and every job those submit) has finished."""
        with self._lock:
            while self._pending or self._unfinished:
                picked = self._pick()
                if picked is None:
                    self._lock.wait()
                    continue
                job, cpus = picked
                self._unfinished += 1
                self._start(job, cpus)
