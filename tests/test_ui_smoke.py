# ruff: noqa: E402

from __future__ import annotations

import os
from pathlib import Path

import pytest

PySide6 = pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

from cc_session_keeper.core.models import Profile
from cc_session_keeper.core.profiles import ProfileStore
from cc_session_keeper.ui.main_window import MainWindow


def test_main_window_scans_and_previews_fake_session(
    tmp_path: Path, session_file_factory
) -> None:
    session_file_factory(tmp_path, text="离屏界面预览测试")
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    store = ProfileStore(settings)
    profile = Profile(name="临时测试档案", root=str(tmp_path))
    window = MainWindow(settings, store, profile)
    window.show()
    failures: list[str] = []
    attempts = {"count": 0}

    def verify() -> None:
        attempts["count"] += 1
        if window.sessions and not window.session_table.selected_sessions():
            window.session_table.selectRow(0)
        if window.sessions and window.preview.tree.topLevelItemCount() > 0:
            window.close()
            app.quit()
            return
        if attempts["count"] > 150:
            failures.append("扫描或预览超时")
            window.close()
            app.quit()

    timer = QTimer(window)
    timer.setInterval(100)
    timer.timeout.connect(verify)
    timer.start()
    app.exec()
    assert not failures
    assert len(window.sessions) == 1
    assert "离屏界面预览测试" in window.details.toPlainText()
    assert window.preview.tree.topLevelItemCount() >= 2
