"""Entry point for `aicilla-studio` GUI application in haZii aesthetic."""

from __future__ import annotations

import argparse
import sys

from aicilla_auth import AuthStore
from PySide6.QtWidgets import QApplication

from .login_dialog import LoginDialog
from .main_window import MainWindow
from .theme import build_stylesheet, load_bundled_fonts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aicilla-studio", description="AI-Cilla Studio (Qt6 GUI)")
    parser.add_argument(
        "--prompt-login",
        action="store_true",
        help="Optionalen Login-Dialog beim Start anzeigen (jederzeit überspringbar)",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Direkt im Offline-Modus starten ohne Login-Abfrage",
    )
    args, qt_args = parser.parse_known_args(argv)

    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("AI-Cilla Studio")
    app.setOrganizationName("haZii / AI-Cilla")

    sans_fam, mono_fam = load_bundled_fonts(app)
    app.setStyleSheet(build_stylesheet(sans_fam, mono_fam))

    store = AuthStore()
    if args.prompt_login and not args.offline:
        profile = store.load()
        if not profile.is_configured:
            dlg = LoginDialog(store)
            dlg.exec()

    win = MainWindow(auth_store=store)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
