"""Subprocess execution layer with forced LC_ALL=C, streaming callbacks, and cancellation."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass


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
            proc = subprocess.run(
                cmd_list,
                input=stdin_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=c_locale_env(extra_env),
                cwd=cwd,
                timeout=timeout,
                check=False,
            )
            res = CommandResult(
                command=cmd_list,
                returncode=proc.returncode,
                stdout=proc.stdout or "",
                stderr=proc.stderr or "",
                duration_seconds=time.monotonic() - start,
            )
        except FileNotFoundError as exc:
            res = CommandResult(
                command=cmd_list,
                returncode=127,
                stdout="",
                stderr=f"Befehl nicht gefunden: {cmd_list[0]} ({exc})",
                duration_seconds=time.monotonic() - start,
            )
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            res = CommandResult(
                command=cmd_list,
                returncode=124,
                stdout=stdout,
                stderr=(stderr + f"\nTimeout nach {timeout}s überschritten.").strip(),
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
        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []
        cancelled = False

        try:
            proc = subprocess.Popen(
                cmd_list,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=c_locale_env(extra_env),
                cwd=cwd,
                bufsize=0,
            )
        except FileNotFoundError as exc:
            return CommandResult(
                command=cmd_list,
                returncode=127,
                stdout="",
                stderr=f"Befehl nicht gefunden: {cmd_list[0]} ({exc})",
                duration_seconds=time.monotonic() - start,
            )

        def _pump(stream, sink: list[str], callback: Callable[[str], None] | None) -> None:
            if stream is None:
                return
            buf = bytearray()
            while True:
                chunk = stream.read(1024)
                if not chunk:
                    break
                buf.extend(chunk)
                while True:
                    idx_n = buf.find(b"\n")
                    idx_r = buf.find(b"\r")
                    candidates = [i for i in (idx_n, idx_r) if i != -1]
                    if not candidates:
                        break
                    cut = min(candidates)
                    raw_line = bytes(buf[:cut])
                    del buf[: cut + 1]
                    text = raw_line.decode("utf-8", errors="replace")
                    if text:
                        sink.append(text)
                        if callback:
                            callback(text)
            if buf:
                text = bytes(buf).decode("utf-8", errors="replace")
                sink.append(text)
                if callback:
                    callback(text)
            stream.close()

        t_out = threading.Thread(
            target=_pump, args=(proc.stdout, stdout_chunks, on_stdout_line), daemon=True
        )
        t_err = threading.Thread(
            target=_pump, args=(proc.stderr, stderr_chunks, on_stderr_line), daemon=True
        )
        t_out.start()
        t_err.start()

        while proc.poll() is None:
            if cancel_event and cancel_event.is_set():
                cancelled = True
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                break
            time.sleep(0.05)

        t_out.join(timeout=5)
        t_err.join(timeout=5)
        rc = proc.wait()

        return CommandResult(
            command=cmd_list,
            returncode=rc,
            stdout="\n".join(stdout_chunks),
            stderr="\n".join(stderr_chunks),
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
        stderr_buffers: list[list[str]] = [[] for _ in cmd_lists]
        threads: list[threading.Thread] = []
        cancelled = False

        try:
            prev_stdout = None
            for idx, cmd in enumerate(cmd_lists):
                is_last = idx == len(cmd_lists) - 1
                proc = subprocess.Popen(
                    cmd,
                    stdin=prev_stdout,
                    stdout=subprocess.PIPE if not is_last else subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    env=env,
                    bufsize=0,
                )
                if prev_stdout is not None:
                    prev_stdout.close()
                prev_stdout = proc.stdout
                procs.append(proc)

            def _pump_err(stage_idx: int, stream) -> None:
                if stream is None:
                    return
                buf = bytearray()
                while True:
                    chunk = stream.read(1024)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    while True:
                        idx_n = buf.find(b"\n")
                        idx_r = buf.find(b"\r")
                        cands = [i for i in (idx_n, idx_r) if i != -1]
                        if not cands:
                            break
                        cut = min(cands)
                        line = bytes(buf[:cut]).decode("utf-8", errors="replace")
                        del buf[: cut + 1]
                        if line:
                            stderr_buffers[stage_idx].append(line)
                            if on_stage_stderr:
                                on_stage_stderr(stage_idx, line)
                if buf:
                    line = bytes(buf).decode("utf-8", errors="replace")
                    stderr_buffers[stage_idx].append(line)
                    if on_stage_stderr:
                        on_stage_stderr(stage_idx, line)
                stream.close()

            for idx, proc in enumerate(procs):
                t = threading.Thread(target=_pump_err, args=(idx, proc.stderr), daemon=True)
                t.start()
                threads.append(t)

            while any(p.poll() is None for p in procs):
                if cancel_event and cancel_event.is_set():
                    cancelled = True
                    for p in procs:
                        if p.poll() is None:
                            try:
                                p.terminate()
                            except OSError:
                                pass
                    time.sleep(1.0)
                    for p in procs:
                        if p.poll() is None:
                            try:
                                p.kill()
                            except OSError:
                                pass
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
        except FileNotFoundError as exc:
            for p in procs:
                if p.poll() is None:
                    p.kill()
            return [
                CommandResult(
                    command=cmd_lists[0],
                    returncode=127,
                    stdout="",
                    stderr=f"Pipeline-Befehl nicht gefunden: {exc}",
                    duration_seconds=time.monotonic() - start,
                )
            ]
