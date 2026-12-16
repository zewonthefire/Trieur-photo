"""GUI entry point: application setup, theme, global error handling."""

from __future__ import annotations

import logging
import logging.handlers
import sys
import traceback
from types import TracebackType

from trieur import APP_ID, APP_NAME, __version__

STYLE = """
QPushButton#primary { font-weight: bold; padding: 6px 18px; }
QFrame#tile { border-radius: 6px; }
QLabel#tileValue { font-size: 18px; font-weight: bold; }
QLabel#tileLabel { font-size: 11px; }
QLabel#banner { background: #fff3cd; color: #5c4400; padding: 8px; border-radius: 4px; }
"""


def _setup_logging() -> None:
    from trieur.core.config import data_dir

    logdir = data_dir() / "logs"
    try:
        logdir.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            logdir / "trieur.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        logging.getLogger().addHandler(handler)
        logging.getLogger().setLevel(logging.INFO)
    except OSError:
        pass


def _dark_palette(app: object) -> None:
    from PySide6.QtGui import QColor, QPalette

    p = QPalette()
    base, text = QColor(37, 37, 38), QColor(230, 230, 230)
    p.setColor(QPalette.ColorRole.Window, QColor(45, 45, 48))
    p.setColor(QPalette.ColorRole.WindowText, text)
    p.setColor(QPalette.ColorRole.Base, base)
    p.setColor(QPalette.ColorRole.AlternateBase, QColor(50, 50, 52))
    p.setColor(QPalette.ColorRole.ToolTipBase, base)
    p.setColor(QPalette.ColorRole.ToolTipText, text)
    p.setColor(QPalette.ColorRole.Text, text)
    p.setColor(QPalette.ColorRole.Button, QColor(55, 55, 58))
    p.setColor(QPalette.ColorRole.ButtonText, text)
    p.setColor(QPalette.ColorRole.Highlight, QColor(0, 120, 215))
    p.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
    p.setColor(QPalette.ColorRole.PlaceholderText, QColor(150, 150, 150))
    app.setPalette(p)  # type: ignore[attr-defined]


def _install_qt_translations(app: object, lang: str) -> None:
    """Qt's own texts (Yes / No buttons, file dialogs) in the interface language."""
    if lang == "en":
        return
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator

    QLocale.setDefault(QLocale(QLocale.Language.French))
    translator = QTranslator(app)  # type: ignore[arg-type]
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(f"qtbase_{lang}", path):
        app.installTranslator(translator)  # type: ignore[attr-defined]


def _restart() -> None:
    """Start a new instance (same executable and arguments) after the language change."""
    import subprocess

    if getattr(sys, "frozen", False):
        cmd = [sys.executable, *sys.argv[1:]]
    else:
        cmd = [sys.executable, "-m", "trieur", *sys.argv[1:]]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(cmd, close_fds=True, creationflags=flags)


def _option(argv: list[str], name: str) -> str | None:
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            value = argv[i + 1]
            del argv[i:i + 2]
            return value
    return None


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--self-test" in argv:
        from trieur.selftest import run_self_test

        return run_self_test()
    if len(argv) > 1 and argv[1] in ("preview", "execute", "resume", "undo", "history",
                                     "report", "scan", "close", "--version", "-h", "--help"):
        from trieur.cli import main as cli_main

        code: int = cli_main(argv[1:])
        return code

    shot = _option(argv, "--screenshot")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    _setup_logging()
    from trieur import i18n
    from trieur.core.config import Config, data_dir

    saved = Config.load(data_dir() / "config.json")
    i18n.set_language(saved.ui_language or i18n.default_language())
    app = QApplication(argv)
    _install_qt_translations(app, i18n.language())
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_ID)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    try:
        if app.styleHints().colorScheme() == Qt.ColorScheme.Dark:
            _dark_palette(app)
    except AttributeError:
        pass
    app.setStyleSheet(STYLE)

    def excepthook(exc_type: type[BaseException], exc: BaseException,
                   tb: TracebackType | None) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        logging.getLogger("trieur").error("Unhandled exception\n%s", text)
        QMessageBox.critical(None, APP_NAME, i18n.tr("Erreur inattendue :\n\n")
                             + "".join(traceback.format_exception_only(exc_type, exc)))

    sys.excepthook = excepthook

    from trieur.core.api import Engine, exiftool_info
    from trieur.gui.main_window import MainWindow

    if exiftool_info() is None:
        QMessageBox.critical(None, APP_NAME, i18n.tr(
            "ExifTool est introuvable. Réinstallez l'application : ExifTool est normalement "
            "fourni avec elle."))
        return 1
    engine = Engine()
    win = MainWindow(engine)
    win.show()
    if shot:  # packaging smoke test: render the main window, save it, quit
        from PySide6.QtCore import QTimer

        def grab() -> None:
            win.grab().save(shot)
            win.close()
            app.exit(0)

        QTimer.singleShot(1500, grab)
    code = app.exec()
    engine.close()
    if win.restart_requested:
        _restart()
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
