"""Background QThread workers so I/O, rsync, Clonezilla, and LLM calls never block Qt6 UI."""

from __future__ import annotations

import threading
import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QThread, Signal


class CallableWorker(QThread):
    """Generic background worker running a Python callable and emitting result or error."""

    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:
        try:
            res = self._fn(*self._args, **self._kwargs)
            self.finished_ok.emit(res)
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc()}")


class JobExecutionWorker(QThread):
    """Background worker for streaming progress & log jobs with cancellation support."""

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
