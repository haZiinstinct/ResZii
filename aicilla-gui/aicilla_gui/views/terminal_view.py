"""Embedded interactive terminal widget for running clonezilla, rsync, aicilla-cli, or shell commands."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading

from PySide6.QtCore import Signal
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

_ANSI_ESCAPE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


class TerminalView(QWidget):
    """Embedded shell widget using native POSIX PTY on Linux and subprocess shell fallback on Windows."""

    output_received = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._proc: subprocess.Popen | None = None
        self._pty_master_fd: int | None = None
        self._reader_thread: threading.Thread | None = None
        self._history: list[str] = []
        self._build_ui()
        self.output_received.connect(self._append_output)
        self.start_shell()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        title = QLabel("Integriertes Rescue-Terminal")
        title.setObjectName("SectionTitle")
        top.addWidget(title)
        top.addStretch()

        quick_cmds = [
            ("sudo clonezilla", "sudo clonezilla"),
            ("lsblk -f", "lsblk -f"),
            ("aicilla-cli --help", "aicilla-cli --help"),
            ("Ctrl+C", "__SIGINT__"),
            ("Neu starten", "__RESTART__"),
        ]
        for label, cmd in quick_cmds:
            btn = QPushButton(label)
            if cmd == "__SIGINT__":
                btn.setProperty("variant", "danger")
                btn.clicked.connect(self.send_sigint)
            elif cmd == "__RESTART__":
                btn.clicked.connect(self.restart_shell)
            else:
                btn.clicked.connect(lambda _=False, c=cmd: self.send_command(c))
            top.addWidget(btn)
        root.addLayout(top)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        mono = QFont("JetBrains Mono")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)
        self.output.setFont(mono)
        self.output.setStyleSheet("background-color: #020617; color: #e2e8f0; border: 1px solid #1e293b;")
        root.addWidget(self.output, 1)

        in_row = QHBoxLayout()
        self.prompt_lbl = QLabel("$")
        self.prompt_lbl.setStyleSheet("color: #38bdf8; font-weight: 700; font-family: monospace;")
        self.cmd_input = QLineEdit()
        self.cmd_input.setPlaceholderText("Befehl eingeben (z. B. clonezilla, rsync, aicilla-cli inspect storage)…")
        self.cmd_input.returnPressed.connect(self._on_submit)
        btn_run = QPushButton("Ausführen")
        btn_run.setProperty("variant", "primary")
        btn_run.clicked.connect(self._on_submit)

        in_row.addWidget(self.prompt_lbl)
        in_row.addWidget(self.cmd_input, 1)
        in_row.addWidget(btn_run)
        root.addLayout(in_row)

    def start_shell(self) -> None:
        self.stop_shell()
        if sys.platform != "win32":
            try:
                import pty  # noqa: PLC0415

                master_fd, slave_fd = pty.openpty()
                shell = os.environ.get("SHELL", "/bin/bash")
                self._pty_master_fd = master_fd
                self._proc = subprocess.Popen(
                    [shell, "-i"],
                    stdin=slave_fd,
                    stdout=slave_fd,
                    stderr=slave_fd,
                    close_fds=True,
                    start_new_session=True,
                )
                os.close(slave_fd)
                self._reader_thread = threading.Thread(target=self._read_pty_loop, daemon=True)
                self._reader_thread.start()
                self.output_received.emit(f"[AI-Cilla PTY Terminal gestartet: {shell}]\n")
                return
            except Exception as exc:
                self.output_received.emit(f"[PTY-Fallback aktiv: {exc}]\n")

        # Cross-platform fallback shell
        shell_cmd = ["cmd.exe"] if sys.platform == "win32" else ["/bin/sh"]
        self._proc = subprocess.Popen(
            shell_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
        )
        self._reader_thread = threading.Thread(target=self._read_pipe_loop, daemon=True)
        self._reader_thread.start()

    def _read_pty_loop(self) -> None:
        while self._pty_master_fd is not None:
            try:
                data = os.read(self._pty_master_fd, 4096)
                if not data:
                    break
                text = _ANSI_ESCAPE.sub("", data.decode("utf-8", errors="replace"))
                self.output_received.emit(text)
            except OSError:
                break

    def _read_pipe_loop(self) -> None:
        if self._proc is None or self._proc.stdout is None:
            return
        while True:
            data = self._proc.stdout.read(1024)
            if not data:
                break
            text = _ANSI_ESCAPE.sub("", data.decode("utf-8", errors="replace"))
            self.output_received.emit(text)

    def _append_output(self, text: str) -> None:
        self.output.moveCursor(QTextCursor.MoveOperation.End)
        self.output.insertPlainText(text)
        self.output.moveCursor(QTextCursor.MoveOperation.End)

    def _on_submit(self) -> None:
        cmd = self.cmd_input.text()
        self.cmd_input.clear()
        self.send_command(cmd)

    def send_command(self, cmd: str) -> None:
        if cmd.strip():
            self._history.append(cmd)
        payload = (cmd + "\n").encode("utf-8")
        if self._pty_master_fd is not None:
            try:
                os.write(self._pty_master_fd, payload)
            except OSError:
                pass
        elif self._proc and self._proc.stdin:
            try:
                self._proc.stdin.write(payload)
                self._proc.stdin.flush()
            except OSError:
                pass

    def send_sigint(self) -> None:
        if self._pty_master_fd is not None:
            try:
                os.write(self._pty_master_fd, b"\x03")
                return
            except OSError:
                pass
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.send_signal(signal.SIGINT)
            except Exception:
                pass

    def restart_shell(self) -> None:
        self.output.clear()
        self.start_shell()

    def stop_shell(self) -> None:
        if self._pty_master_fd is not None:
            try:
                os.close(self._pty_master_fd)
            except OSError:
                pass
            self._pty_master_fd = None
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass
        self._proc = None

    def closeEvent(self, event) -> None:
        self.stop_shell()
        super().closeEvent(event)
