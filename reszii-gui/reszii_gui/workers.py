"""Background QThread workers so I/O, rsync, Clonezilla, and LLM calls never block Qt6 UI."""

from __future__ import annotations

import threading
import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QThread, Signal

# Views keep a single `self._worker` attribute and overwrite it for the next task. Without this registry the
# previous QThread object would be garbage-collected while still running, which aborts the whole process.
_ALIVE: set[_TrackedThread] = set()


class _TrackedThread(QThread):
    """QThread that stays referenced until it has finished."""

    # Write jobs (backup, restore, wipe, repair) are mutually exclusive and guarded on application exit.
    is_write_job = False

    def __init__(self) -> None:
        super().__init__()
        self.finished.connect(self._release)

    def start(self, *args: Any) -> None:
        _ALIVE.add(self)
        super().start(*args)

    def _release(self) -> None:
        _ALIVE.discard(self)


def running_write_jobs() -> list[_TrackedThread]:
    return [w for w in _ALIVE if w.is_write_job and w.isRunning()]


def write_job_running() -> bool:
    return bool(running_write_jobs())


def stop_all_workers(timeout_ms: int = 8000) -> None:
    """Cancel cancellable jobs and wait briefly for every worker (called on application exit)."""
    workers = list(_ALIVE)
    for worker in workers:
        if isinstance(worker, JobExecutionWorker):
            worker.request_cancel()
    for worker in workers:
        worker.wait(timeout_ms)


class CallableWorker(_TrackedThread):
    """Generic background worker running a Python callable and emitting result or error."""

    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[..., Any], *args: Any, write_job: bool = False, **kwargs: Any) -> None:
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self.is_write_job = write_job

    def run(self) -> None:
        try:
            res = self._fn(*self._args, **self._kwargs)
            self.finished_ok.emit(res)
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc()}")


class JobExecutionWorker(_TrackedThread):
    """Background worker for streaming progress & log jobs with cancellation support."""

    is_write_job = True

    progress = Signal(object)  # ProgressEvent
    log_line = Signal(str)
    finished_job = Signal(object)  # JobResult
    failed = Signal(str)

    def __init__(self, run_fn: Callable[..., Any]) -> None:
        super().__init__()
        self._run_fn = run_fn
        self.cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            res = self._run_fn(
                on_progress=self.progress.emit,
                on_log=self.log_line.emit,
                cancel_event=self.cancel_event,
            )
            self.finished_job.emit(res)
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc()}")
