# ruff: noqa: E402

from __future__ import annotations

import os
from pathlib import Path

import pytest

PySide6 = pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, QThreadPool, QTimer
from PySide6.QtWidgets import QApplication, QWidget

from cc_session_keeper.core.models import Profile
from cc_session_keeper.core.profiles import ProfileStore
from cc_session_keeper.ui.cleanup_wizard import CleanupWizard
from cc_session_keeper.ui.main_window import MainWindow
from cc_session_keeper.ui.profile_dialog import ProfileDialog
from cc_session_keeper.ui.settings_dialog import SettingsDialog
from cc_session_keeper.ui.setup_wizard import SetupWizard
from cc_session_keeper.ui.theme import apply_theme
from cc_session_keeper.ui.trash_dialog import TrashDialog


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_main_window_scans_and_previews_fake_session(
    tmp_path: Path, session_file_factory, monkeypatch, theme: str
) -> None:
    monkeypatch.setattr(
        "cc_session_keeper.core.scanner.default_cache_dir", lambda: tmp_path / "cache"
    )
    session_file_factory(tmp_path, text="离屏界面预览测试")
    app = QApplication.instance() or QApplication([])
    apply_theme(app, theme)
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
            if os.environ.get("CC_KEEPER_UI_SHOTS") == "1":
                app.processEvents()
                shots = Path(__file__).resolve().parent / "tmp"
                shots.mkdir(parents=True, exist_ok=True)
                assert window.grab().save(str(shots / f"ui-{theme}.png"))
                window.resize(1050, 650)
                app.processEvents()
                assert window.grab().save(str(shots / f"ui-{theme}-compact.png"))
            timer.stop()
            window.close()
            app.quit()
            return
        if attempts["count"] > 150:
            failures.append(
                "扫描或预览超时："
                f"sessions={len(window.sessions)}, "
                f"preview={window.preview.tree.topLevelItemCount()}, "
                f"workers={len(window._workers)}, scan={window.scan_worker is not None}"
            )
            timer.stop()
            window.close()
            app.quit()

    timer = QTimer(window)
    timer.setInterval(100)
    timer.timeout.connect(verify)
    timer.start()
    app.exec()
    assert not failures
    assert app.property("colorTheme") == theme
    assert window.workspace_splitter.count() == 3
    assert window.search_edit.objectName() == "searchEdit"
    assert not window.rescan_action.icon().isNull()
    assert len(window.sessions) == 1
    assert "离屏界面预览测试" in window.details.toPlainText()
    assert window.preview.tree.topLevelItemCount() >= 2


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_dialogs_share_theme(tmp_path: Path, monkeypatch, theme: str) -> None:
    monkeypatch.setattr(
        "cc_session_keeper.ui.setup_wizard.discover_candidates", lambda _recent: []
    )
    app = QApplication.instance() or QApplication([])
    apply_theme(app, theme)
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    store = ProfileStore(settings)
    profile = Profile(name="临时测试档案", root=str(tmp_path))
    parent = QWidget()
    dialogs = [
        SetupWizard([], parent),
        ProfileDialog(store, parent),
        SettingsDialog(settings, store, profile, parent),
        CleanupWizard([], str(tmp_path), profile.name, parent),
        TrashDialog(str(tmp_path), 30, profile_name=profile.name, parent=parent),
    ]
    for dialog in dialogs:
        assert dialog.objectName()
        dialog.show()
    QThreadPool.globalInstance().waitForDone(2000)
    app.processEvents()
    if os.environ.get("CC_KEEPER_UI_SHOTS") == "1":
        shots = Path(__file__).resolve().parent / "tmp"
        shots.mkdir(parents=True, exist_ok=True)
        for dialog in dialogs:
            name = dialog.objectName()
            assert dialog.grab().save(str(shots / f"{name}-{theme}.png"))
    for dialog in dialogs:
        dialog.close()
    parent.close()
    assert app.property("colorTheme") == theme
