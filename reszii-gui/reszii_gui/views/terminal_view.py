"""Embedded interactive terminal widget in haZii aesthetic for clonezilla, rsync, reszii-cli, or shell."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import threading

from PySide6.QtCore import QEvent, Qt, Signal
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

_ANSI_ESCAPE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~]|\][^\x07\x1B]*(?:\x07|\x1B\\))")

# Full-screen programs need cursor control: the embedded line view cannot draw them, so they get a real window
_TUI_PROGRAMS = frozenset(
    {"claude", "agy", "clonezilla", "nwipe", "testdisk", "photorec", "htop", "top", "btop", "nano", "vim", "vi",
     "less", "man", "mc", "cfdisk", "gdisk", "fdisk", "parted", "nmtui", "bluetoothctl", "chntpw", "ssh"}
)
_EXTERNAL_TERMINALS = ("xfce4-terminal", "x-terminal-emulator", "xterm")


def _tui_program(cmd: str) -> str | None:
    """Name of the full-screen program a command line starts (after sudo/env prefixes), else None."""
    try:
        words = shlex.split(cmd)
    except ValueError:
        return None
    while words and (words[0] in {"sudo", "env", "exec"} or "=" in words[0] or words[0].startswith("-")):
        words.pop(0)
    if not words or any(tok in {"|", ">", ">>", "<"} for tok in words):
        return None
    name = os.path.basename(words[0])
    # `parted --script`, `fdisk -l`, `top -b` print and exit: fine inline
    if name in {"parted", "fdisk", "gdisk", "top", "ssh"} and len(words) > 2:
        return None
    return name if name in _TUI_PROGRAMS else None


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
            ("Eigenes Fenster", "__EXTERNAL__", "chip"),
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
            elif cmd == "__EXTERNAL__":
                btn.setToolTip("Öffnet ein vollwertiges Terminalfenster (für Vollbild-Programme)")
                btn.clicked.connect(lambda _=False: self.open_external_terminal())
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
        self.cmd_input.installEventFilter(self)
        self._history_pos = 0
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
                self._apply_window_size()

                # `setsid -c` makes the PTY the controlling terminal of a new session: job control, Ctrl+C
                # reaching the foreground job, and /dev/tty for sudo/ssh password prompts
                setsid = shutil.which("setsid")
                argv = [setsid, "-c", shell, "-i"] if setsid else [shell, "-i"]
                # TERM=dumb: the view shows plain lines, so programs must not send cursor movements
                env = {**os.environ, "TERM": "dumb", "PAGER": "cat", "GIT_PAGER": "cat", "SYSTEMD_PAGER": ""}
                self._proc = subprocess.Popen(
                    argv,
                    stdin=slave_fd,
                    stdout=slave_fd,
                    stderr=slave_fd,
                    close_fds=True,
                    # with setsid the child must not be a group leader yet, otherwise setsid forks
                    start_new_session=setsid is None,
                    env=env,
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
        cursor = self.output.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        # Minimal line discipline for progress output: \r rewrites the current line, \b erases one character
        for chunk in re.split(r"(\r\n|\r|\x08|\x07)", text):
            if chunk == "\r\n":
                cursor.insertText("\n")
            elif chunk == "\r":
                cursor.movePosition(QTextCursor.MoveOperation.StartOfLine, QTextCursor.MoveMode.KeepAnchor)
                cursor.removeSelectedText()
            elif chunk == "\x08":
                if not cursor.atBlockStart():
                    cursor.deletePreviousChar()
            elif chunk and chunk != "\x07":
                cursor.insertText(chunk)
        self.output.setTextCursor(cursor)
        self.output.ensureCursorVisible()

    def _apply_window_size(self) -> None:
        """Tell the PTY how many columns/rows the view shows, so wrapping and tables fit."""
        if self._pty_master_fd is None or sys.platform == "win32":
            return
        import fcntl  # noqa: PLC0415
        import termios  # noqa: PLC0415

        metrics = self.output.fontMetrics()
        viewport = self.output.viewport().size()
        cols = max(40, viewport.width() // max(1, metrics.horizontalAdvance("M")))
        rows = max(10, viewport.height() // max(1, metrics.lineSpacing()))
        try:
            fcntl.ioctl(self._pty_master_fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except OSError:
            pass

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_window_size()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.cmd_input and event.type() == QEvent.Type.KeyPress:
            key, mods = event.key(), event.modifiers()
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self._history:
                step = -1 if key == Qt.Key.Key_Up else 1
                self._history_pos = max(0, min(len(self._history), self._history_pos + step))
                self.cmd_input.setText(self._history[self._history_pos] if self._history_pos < len(self._history) else "")
                return True
            if mods == Qt.KeyboardModifier.ControlModifier and not self.cmd_input.hasSelectedText():
                if key == Qt.Key.Key_C:
                    self.send_sigint()
                    return True
                if key == Qt.Key.Key_D and not self.cmd_input.text():
                    self._write_raw(b"\x04")
                    return True
        return super().eventFilter(obj, event)

    def open_external_terminal(self, cmd: str | None = None) -> bool:
        """Open a real terminal emulator, optionally running `cmd` and waiting for Enter afterwards."""
        term = next((t for t in _EXTERNAL_TERMINALS if shutil.which(t)), None)
        if term is None:
            self.output_received.emit("// Kein Terminal-Emulator gefunden (xfce4-terminal/xterm).\n")
            return False
        argv = [term]
        if cmd:
            script = f"{cmd}; echo; read -rp 'Beendet. Enter zum Schließen...'"
            argv += ["--title", f"ResZii: {cmd}", "-x", "bash", "-lc", script] if term == "xfce4-terminal" else ["-e", "bash", "-lc", script]
        try:
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            self.output_received.emit(f"// Terminalfenster konnte nicht gestartet werden: {exc}\n")
            return False
        self.output_received.emit(f"// {cmd or 'Shell'} läuft in einem eigenen Terminalfenster.\n")
        return True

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
        if cmd.strip() and (not self._history or self._history[-1] != cmd):
            self._history.append(cmd)
        self._history_pos = len(self._history)
        if sys.platform != "win32" and _tui_program(cmd) and self.open_external_terminal(cmd.strip()):
            return
        self._write_raw((cmd + "\n").encode("utf-8"))

    def _write_raw(self, payload: bytes) -> None:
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
                if sys.platform != "win32":
                    # SIGHUP to the whole session, like a closing terminal window: also ends background jobs
                    os.killpg(self._proc.pid, signal.SIGHUP)
                self._proc.terminate()
            except OSError:
                pass
        self._proc = None

    def closeEvent(self, event) -> None:
        self.stop_shell()
        super().closeEvent(event)
