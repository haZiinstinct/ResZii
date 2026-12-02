"""Embedded interactive terminal widget in haZii aesthetic for clonezilla, rsync, reszii-cli, or shell."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor, QFont, QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..theme import COLORS
from ..widgets import BentoCard, PageHeader

_ANSI_ESCAPE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


class TerminalView(QWidget):
    """Embedded shell widget using native POSIX PTY on Linux and subprocess shell fallback on Windows."""

    output_received = Signal(str)
    open_library_requested = Signal()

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
        root.setContentsMargins(28, 22, 28, 16)
        root.setSpacing(12)

        header = PageHeader(
            "// WERKZEUG",
            "Rescue-Terminal",
            "Shell für claude, agy, Clonezilla, rsync und reszii-cli.",
        )

        quick_cmds = [
            ("claude", "claude", "chip-primary"),
            ("agy", "agy", "chip-primary"),
            ("Befehls-Hilfe", "__LIBRARY__", "chip"),
            ("sudo clonezilla", "sudo clonezilla", "chip"),
            ("lsblk -f", "lsblk -f", "chip"),
            ("Strg+C", "__SIGINT__", "chip-danger"),
            ("Neu starten", "__RESTART__", "chip"),
        ]
        for label, cmd, variant in quick_cmds:
            btn = QPushButton(label)
            btn.setProperty("variant", variant)
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            if cmd == "__SIGINT__":
                btn.clicked.connect(self.send_sigint)
            elif cmd == "__RESTART__":
                btn.clicked.connect(self.restart_shell)
            elif cmd == "__LIBRARY__":
                btn.clicked.connect(self.open_library_requested.emit)
            else:
                btn.clicked.connect(lambda _=False, c=cmd: self.send_command(c))
            header.add_action(btn)
        root.addWidget(header)

        term_card = BentoCard("// SHELL-SITZUNG")
        term_card.root_layout.setContentsMargins(14, 12, 14, 14)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        mono = QFont("JetBrains Mono", 10)
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.output.setFont(mono)
        self.output.setStyleSheet(
            # font-family here: the application stylesheet would otherwise win over setFont() and
            # render shell output (tables, progress bars) in the proportional UI font
            f"QPlainTextEdit {{ background-color: {COLORS['bg_darker']}; color: {COLORS['text']}; "
            f"border: 1px solid {COLORS['border']}; border-radius: 10px; padding: 10px; "
            f"font-family: 'JetBrains Mono', 'JetBrainsMono Nerd Font', 'DejaVu Sans Mono', monospace; font-size: 12px; }}"
        )
        term_card.body_layout.addWidget(self.output, 1)

        in_row = QHBoxLayout()
        in_row.setSpacing(8)
        self.prompt_lbl = QLabel("$")
        self.prompt_lbl.setStyleSheet(
            f"color: {COLORS['cyan']}; font-weight: 700; font-family: 'JetBrains Mono', monospace; font-size: 13px;"
        )
        self.cmd_input = QLineEdit()
        self.cmd_input.setPlaceholderText("Befehl eingeben (z. B. claude, clonezilla, rsync, reszii-cli inspect storage)…")
        self.cmd_input.returnPressed.connect(self._on_submit)
        btn_run = QPushButton("Ausführen")
        btn_run.setProperty("variant", "primary")
        btn_run.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_run.clicked.connect(self._on_submit)

        in_row.addWidget(self.prompt_lbl)
        in_row.addWidget(self.cmd_input, 1)
        in_row.addWidget(btn_run)
        term_card.body_layout.addLayout(in_row)

        root.addWidget(term_card, 1)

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
                self.output_received.emit(f"// ResZii PTY Terminal gestartet: {shell}\n")
                return
            except Exception as exc:
                self.output_received.emit(f"// PTY-Fallback aktiv: {exc}\n")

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

    def prefill_command(self, cmd: str) -> None:
        """Insert a command into the terminal input field WITHOUT executing it."""
        self.cmd_input.setText(cmd)
        self.cmd_input.setFocus()
        self.cmd_input.setCursorPosition(len(cmd))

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
