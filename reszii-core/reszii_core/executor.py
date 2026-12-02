"""Subprocess execution layer with forced LC_ALL=C, streaming callbacks, and cancellation."""

from __future__ import annotations

import contextlib
import os
import shlex
import shutil
import signal
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

# Progress tools emit one line per second for hours: keep only the tail in memory.
MAX_BUFFERED_LINES = 4000
_TERMINATE_GRACE_SECONDS = 5.0


@dataclass(slots=True)
class CommandResult:
    command: list[str]
    returncode: int
    stdout: str
    stderr: str
    duration_seconds: float
    cancelled: bool = False

    @property
    def command_str(self) -> str:
        return format_command(self.command)


def format_command(cmd: Sequence[str]) -> str:
    return " ".join(shlex.quote(str(part)) for part in cmd)


def c_locale_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return process environment with LC_ALL=C so tool outputs parse deterministically."""
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    env["LANGUAGE"] = "C"
    if extra_env:
        env.update(extra_env)
    return env


def _signal_tree(proc: subprocess.Popen, sig: int) -> None:
    """Signal the whole process group (ocs-sr, sh -c, ... spawn children that must not survive a cancel)."""
    if proc.poll() is not None:
        return
    with contextlib.suppress(OSError):
        if hasattr(os, "killpg"):
            os.killpg(proc.pid, sig)  # the child is its own group leader (start_new_session=True)
        elif sig == signal.SIGTERM:
            proc.terminate()
        else:
            proc.kill()


def terminate_processes(procs: Sequence[subprocess.Popen]) -> None:
    """SIGTERM every process tree, give them a moment to flush/unmount, then SIGKILL the rest."""
    for proc in procs:
        _signal_tree(proc, signal.SIGTERM)
    deadline = time.monotonic() + _TERMINATE_GRACE_SECONDS
    while time.monotonic() < deadline and any(p.poll() is None for p in procs):
        time.sleep(0.05)
    kill_sig = getattr(signal, "SIGKILL", signal.SIGTERM)
    for proc in procs:
        _signal_tree(proc, kill_sig)


def _pump_lines(stream, sink: deque[str], callback: Callable[[str], None] | None) -> None:
    """Read a byte stream and emit lines split on both \\n and \\r (progress bars redraw with \\r)."""
    if stream is None:
        return

    def _emit(raw: bytes) -> None:
        text = raw.decode("utf-8", errors="replace")
        if text:
            sink.append(text)
            if callback:
                callback(text)

    buf = bytearray()
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            buf.extend(chunk)
            while True:
                cands = [i for i in (buf.find(b"\n"), buf.find(b"\r")) if i != -1]
                if not cands:
                    break
                cut = min(cands)
                line = bytes(buf[:cut])
                del buf[: cut + 1]
                _emit(line)
        _emit(bytes(buf))
    finally:
        stream.close()


class CommandExecutor:
    """Thin abstraction over subprocess for testability, cancellation, and live output streaming."""

    def which(self, binary: str) -> str | None:
        return shutil.which(binary)

    def run(
        self,
        cmd: Sequence[str],
        *,
        timeout: float | None = None,
        stdin_text: str | None = None,
        extra_env: dict[str, str] | None = None,
        cwd: str | None = None,
        check: bool = False,
    ) -> CommandResult:
        start = time.monotonic()
        cmd_list = [str(c) for c in cmd]
        try:
            proc = subprocess.Popen(
                cmd_list,
                # Never inherit the terminal: a tool asking a question would block the GUI/agent forever.
                stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=c_locale_env(extra_env),
                cwd=cwd,
                start_new_session=True,
            )
        except FileNotFoundError as exc:
            res = CommandResult(
                command=cmd_list,
                returncode=127,
                stdout="",
                stderr=f"Befehl nicht gefunden: {cmd_list[0]} ({exc})",
                duration_seconds=time.monotonic() - start,
            )
        else:
            try:
                stdout, stderr = proc.communicate(stdin_text, timeout=timeout)
                returncode = proc.returncode
            except subprocess.TimeoutExpired:
                # Kill the whole tree, not just the direct child (e.g. the partclone behind a wrapper script).
                terminate_processes([proc])
                stdout, stderr = proc.communicate()
                returncode = 124
                stderr = ((stderr or "") + f"\nTimeout nach {timeout}s überschritten.").strip()
            res = CommandResult(
                command=cmd_list,
                returncode=returncode,
                stdout=stdout or "",
                stderr=stderr or "",
                duration_seconds=time.monotonic() - start,
            )

        if check and res.returncode != 0:
            raise RuntimeError(
                f"Befehl fehlgeschlagen (Exit {res.returncode}): {res.command_str}\n{res.stderr}"
            )
        return res

    def run_streaming(
        self,
        cmd: Sequence[str],
        *,
        on_stdout_line: Callable[[str], None] | None = None,
        on_stderr_line: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
        extra_env: dict[str, str] | None = None,
        cwd: str | None = None,
    ) -> CommandResult:
        """Run a command and stream lines (splitting on both \\n and \\r for progress bars)."""
        start = time.monotonic()
        cmd_list = [str(c) for c in cmd]
        stdout_lines: deque[str] = deque(maxlen=MAX_BUFFERED_LINES)
        stderr_lines: deque[str] = deque(maxlen=MAX_BUFFERED_LINES)
        cancelled = False

        try:
            proc = subprocess.Popen(
                cmd_list,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=c_locale_env(extra_env),
                cwd=cwd,
                bufsize=0,
                start_new_session=True,
            )
        except FileNotFoundError as exc:
            return CommandResult(
                command=cmd_list,
                returncode=127,
                stdout="",
                stderr=f"Befehl nicht gefunden: {cmd_list[0]} ({exc})",
                duration_seconds=time.monotonic() - start,
            )

        threads = [
            threading.Thread(target=_pump_lines, args=(proc.stdout, stdout_lines, on_stdout_line), daemon=True),
            threading.Thread(target=_pump_lines, args=(proc.stderr, stderr_lines, on_stderr_line), daemon=True),
        ]
        for t in threads:
            t.start()

        while proc.poll() is None:
            if cancel_event and cancel_event.is_set():
                cancelled = True
                terminate_processes([proc])
                break
            time.sleep(0.05)

        for t in threads:
            t.join(timeout=5)
        rc = proc.wait()

        return CommandResult(
            command=cmd_list,
            returncode=rc,
            stdout="\n".join(stdout_lines),
            stderr="\n".join(stderr_lines),
            duration_seconds=time.monotonic() - start,
            cancelled=cancelled,
        )

    def run_pipeline(
        self,
        commands: Iterable[Sequence[str]],
        *,
        on_stage_stderr: Callable[[int, str], None] | None = None,
        cancel_event: threading.Event | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> list[CommandResult]:
        """Run a Unix-style pipe chain (cmd0 | cmd1 | cmd2) with stderr progress callbacks."""
        cmd_lists = [[str(c) for c in cmd] for cmd in commands]
        if not cmd_lists:
            return []

        start = time.monotonic()
        env = c_locale_env(extra_env)
        procs: list[subprocess.Popen] = []
        stderr_buffers: list[deque[str]] = [deque(maxlen=MAX_BUFFERED_LINES) for _ in cmd_lists]
        threads: list[threading.Thread] = []
        cancelled = False

        try:
            prev_stdout = None
            for idx, cmd in enumerate(cmd_lists):
                is_last = idx == len(cmd_lists) - 1
                proc = subprocess.Popen(
                    cmd,
                    stdin=prev_stdout if prev_stdout is not None else subprocess.DEVNULL,
                    stdout=subprocess.PIPE if not is_last else subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    env=env,
                    bufsize=0,
                    start_new_session=True,
                )
                if prev_stdout is not None:
                    prev_stdout.close()
                prev_stdout = proc.stdout
                procs.append(proc)
        except FileNotFoundError as exc:
            terminate_processes(procs)
            return [
                CommandResult(
                    command=cmd_lists[len(procs)],
                    returncode=127,
                    stdout="",
                    stderr=f"Pipeline-Befehl nicht gefunden: {exc}",
                    duration_seconds=time.monotonic() - start,
                )
            ]

        for idx, proc in enumerate(procs):

            def _on_line(line: str, stage_idx: int = idx) -> None:
                if on_stage_stderr:
                    on_stage_stderr(stage_idx, line)

            t = threading.Thread(target=_pump_lines, args=(proc.stderr, stderr_buffers[idx], _on_line), daemon=True)
            t.start()
            threads.append(t)

        while any(p.poll() is None for p in procs):
            if cancel_event and cancel_event.is_set():
                cancelled = True
                terminate_processes(procs)
                break
            time.sleep(0.05)

        for t in threads:
            t.join(timeout=5)

        elapsed = time.monotonic() - start
        return [
            CommandResult(
                command=cmd_lists[idx],
                returncode=procs[idx].wait(),
                stdout="",
                stderr="\n".join(stderr_buffers[idx]),
                duration_seconds=elapsed,
                cancelled=cancelled,
            )
            for idx in range(len(procs))
        ]
