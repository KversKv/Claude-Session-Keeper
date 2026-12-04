from __future__ import annotations

import argparse
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox

from cc_session_keeper.core.action_log import action_log_path
from cc_session_keeper.core.models import Profile
from cc_session_keeper.core.paths import clean_path_input, normalize_root
from cc_session_keeper.core.profiles import ProfileStore
from cc_session_keeper.ui.i18n import set_language, tr
from cc_session_keeper.ui.main_window import MainWindow
from cc_session_keeper.version import __version__

logger = logging.getLogger(__name__)


def _configure_logging() -> None:
    log_path = action_log_path().with_name("app.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        log_path, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def _apply_theme(app: QApplication, theme: str) -> None:
    app.setStyleSheet("")
    if theme == "dark":
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, QColor("#202124"))
        palette.setColor(QPalette.ColorRole.WindowText, QColor("#e8eaed"))
        palette.setColor(QPalette.ColorRole.Base, QColor("#18191b"))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#26272a"))
        palette.setColor(QPalette.ColorRole.Text, QColor("#e8eaed"))
        palette.setColor(QPalette.ColorRole.Button, QColor("#2b2c2f"))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor("#e8eaed"))
        palette.setColor(QPalette.ColorRole.Highlight, QColor("#3b82c4"))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
        palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#303134"))
        palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#e8eaed"))
        app.setPalette(palette)
    else:
        app.setPalette(app.style().standardPalette())


def _initial_profile(store: ProfileStore, cli_root: str | None) -> Profile | None:
    configured_root = cli_root or os.environ.get("CLAUDE_CONFIG_DIR")
    if configured_root:
        root = normalize_root(clean_path_input(configured_root))
        existing = store.find_by_root(str(root))
        if existing:
            return existing
        source = (
            tr("命令行目录", "Command-line directory")
            if cli_root
            else tr("环境变量目录", "Environment directory")
        )
        return Profile(name=source, root=str(root))
    return store.get(store.last_profile_id())


def _install_exception_hook(app: QApplication) -> None:
    def handle_exception(exc_type, exc_value, exc_traceback) -> None:
        logger.critical(
            "未处理的界面异常", exc_info=(exc_type, exc_value, exc_traceback)
        )
        parent = app.activeWindow()
        QMessageBox.critical(
            parent,
            tr("应用错误", "Application error"),
            tr(
                "发生异常，详细信息已写入本机日志：",
                "An error occurred. Details were written to the local log: ",
            )
            + str(exc_value),
        )

    sys.excepthook = handle_exception


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cc-keeper", description="Claude Session Keeper"
    )
    parser.add_argument(
        "--root", help="Claude data directory (overrides CLAUDE_CONFIG_DIR)"
    )
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    _configure_logging()

    app = QApplication(sys.argv[:1] if argv is None else [sys.argv[0], *argv])
    app.setOrganizationName("cc-session-keeper")
    app.setApplicationName("Claude Session Keeper")
    app.setApplicationDisplayName("Claude 会话管家 - Claude Session Keeper")
    app.setApplicationVersion(__version__)
    resource_base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    icon_path = resource_base / "assets" / "cc-session-keeper.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    else:
        logger.warning("应用图标资源不存在：%s", icon_path)
    app.setQuitOnLastWindowClosed(True)
    settings = QSettings()
    set_language(str(settings.value("ui/language", "zh")))
    _apply_theme(app, str(settings.value("ui/theme", "system")))
    _install_exception_hook(app)
    store = ProfileStore(settings)
    window = MainWindow(settings, store, _initial_profile(store, args.root))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
