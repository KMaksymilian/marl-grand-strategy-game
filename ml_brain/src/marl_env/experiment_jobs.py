"""Bounded scheduling and artifact provenance for experiment workers."""

import os
import platform
import re
import subprocess
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar


Job = TypeVar("Job")


@dataclass(frozen=True)
class WorkerSettings:
    devices: tuple[str, ...]
    workers_per_device: int = 1

    def __post_init__(self) -> None:
        if not self.devices or self.workers_per_device < 1:
            raise ValueError("choose at least one device and one worker per device")
        if any(not re.fullmatch(r"auto|cpu|cuda(?::[0-9]+)?", device) for device in self.devices):
            raise ValueError("use auto, cpu, cuda, or cuda:N for each device")
        if len(self.devices) > 1 and any(device in ("auto", "cuda") for device in self.devices):
            raise ValueError("use explicit cuda:N indices when specifying several devices")
        normalized = {("cuda", int(device[5:])) if device.startswith("cuda:") else device
                      for device in self.devices}
        if len(normalized) != len(self.devices):
            raise ValueError("each physical device must be listed only once")


@dataclass(frozen=True)
class JobStatus:
    run_id: str
    status: str
    message: str = ""


def run_jobs(
    jobs: Sequence[Job],
    settings: WorkerSettings,
    identify: Callable[[Job], str],
    execute: Callable[[Job, str], JobStatus],
) -> list[JobStatus]:
    """Run jobs concurrently while reporting in protocol order."""
    def attempt(job: Job, device: str) -> JobStatus:
        try:
            return execute(job, device)
        except Exception as error:
            return JobStatus(identify(job), "failed", f"{type(error).__name__}: {error}")

    with ExitStack() as stack:
        pools = [
            stack.enter_context(ThreadPoolExecutor(max_workers=settings.workers_per_device))
            for _ in settings.devices
        ]
        pending = []
        for index, job in enumerate(jobs):
            lane = index % len(pools)
            pending.append(pools[lane].submit(attempt, job, settings.devices[lane]))
        return [future.result() for future in pending]


def code_revision() -> str:
    """Resolve the installed source checkout revision when Git is available."""
    try:
        result = subprocess.run(
            ["git", "-C", str(Path(__file__).parent), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("source revision is unavailable, supply --revision explicitly") from error
    return result.stdout.strip()


def runtime_hardware(device: str) -> dict[str, str]:
    return {
        "device": device,
        "system": platform.platform(),
        "logical_cpus": str(os.cpu_count() or 1),
    }
