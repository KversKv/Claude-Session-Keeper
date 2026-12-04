from __future__ import annotations

import html
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QSize, Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from cc_session_keeper.core.action_log import log_action
from cc_session_keeper.core.cwd_utils import resume_command
from cc_session_keeper.core.exporter import backup_projects, export_sessions
from cc_session_keeper.core.history import filter_history
from cc_session_keeper.core.models import Profile, ScanResult, Session
from cc_session_keeper.core.paths import normalize_root
from cc_session_keeper.core.probe import probe_root
from cc_session_keeper.core.profiles import ProfileStore
from cc_session_keeper.core.scanner import SessionScanner, find_fulltext_matches
from cc_session_keeper.core.trash import TrashManager

from .cleanup_wizard import CleanupWizard
from .formatting import format_datetime, format_offset, format_size
from .i18n import tr
from .icons import semantic_icon
from .preview_view import PreviewView
from .profile_dialog import ProfileDialog
from .project_tree import ProjectTree
from .session_table import SessionTableView
from .settings_dialog import SettingsDialog
from .setup_wizard import SetupWizard
from .theme import style_dialog_button
from .trash_dialog import TrashDialog
from .workers import Worker

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    def __init__(
        self, settings, store: ProfileStore, initial_profile: Profile | None = None
    ) -> None:
        super().__init__()
        self.settings = settings
        self.store = store
        self.profile: Profile | None = None
        self.sessions: list[Session] = []
        self._workers: set[Worker] = set()
        self.scan_worker: Worker | None = None
        self.fulltext_worker: Worker | None = None
        self.poll_worker: Worker | None = None
        self._scan_serial = 0
        self._profile_serial = 0
        self._poll_fingerprint = ""
        self._trash_size = 0
        self._auto_cleaned: set[str] = set()
        self._closing = False
        self.setAcceptDrops(True)
        self.setObjectName("mainWindow")
        self.resize(1480, 860)
        self.setMinimumSize(1050, 650)

        self._build_actions()
        self._build_body()
        self._build_statusbar()
        self._build_shortcuts()
        self._connect_signals()

        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self._change_detected)
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_changes)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(400)
        self.search_timer.timeout.connect(self._start_fulltext_search)

        self._reload_profiles(initial_profile.profile_id if initial_profile else "")
        QTimer.singleShot(0, lambda: self._initial_open(initial_profile))

    def _build_actions(self) -> None:
        self.choose_action = QAction(
            tr("选择数据目录…", "Choose data directory…"), self
        )
        self.rescan_action = QAction(tr("重新扫描", "Rescan"), self)
        self.delete_action = QAction(tr("删除", "Delete"), self)
        self.cleanup_action = QAction(tr("批量清理", "Bulk cleanup"), self)
        self.history_action = QAction(
            tr("清理提示词历史", "Clean prompt history"), self
        )
        self.trash_action = QAction(tr("回收站", "Trash"), self)
        self.export_action = QAction(tr("导出", "Export"), self)
        self.backup_action = QAction(tr("整库备份", "Backup library"), self)
        self.settings_action = QAction(tr("设置", "Settings"), self)
        self.manage_profiles_action = QAction(tr("管理档案", "Manage profiles"), self)
        for action, name, token in (
            (self.choose_action, "folder", "muted_text"),
            (self.rescan_action, "refresh", "on_primary"),
            (self.delete_action, "trash", "danger"),
            (self.cleanup_action, "cleanup", "muted_text"),
            (self.history_action, "history", "muted_text"),
            (self.trash_action, "trash", "muted_text"),
            (self.export_action, "export", "muted_text"),
            (self.backup_action, "backup", "muted_text"),
            (self.settings_action, "settings", "muted_text"),
            (self.manage_profiles_action, "profiles", "muted_text"),
        ):
            action.setIcon(semantic_icon(name, token))
        self.rescan_action.setShortcut(QKeySequence.StandardKey.Refresh)
        self.choose_action.setShortcut(QKeySequence.StandardKey.Open)
        self.export_action.setShortcut("Ctrl+E")
        for action in (self.delete_action, self.export_action):
            action.setEnabled(False)

    @staticmethod
    def _action_button(
        action: QAction, parent: QWidget, role: str | None = None
    ) -> QToolButton:
        button = QToolButton(parent)
        button.setDefaultAction(action)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setIconSize(QSize(17, 17))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if role:
            button.setProperty("role", role)
        return button

    def _build_app_header(self, parent: QWidget) -> QWidget:
        header = QWidget(parent)
        header.setObjectName("appHeader")
        header.setMinimumHeight(66)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(12)
        brand_icon = QLabel(header)
        app_icon = QApplication.windowIcon()
        brand_icon.setPixmap(
            app_icon.pixmap(34, 34)
            if not app_icon.isNull()
            else semantic_icon("terminal", "primary", 34).pixmap(34, 34)
        )
        brand_icon.setAccessibleName(tr("应用图标", "Application icon"))
        layout.addWidget(brand_icon)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        title = QLabel("Claude Session Keeper", header)
        title.setObjectName("brandTitle")
        subtitle = QLabel(
            tr("会话管家 · 安全浏览、导出与清理", "Browse, export and clean sessions safely"),
            header,
        )
        subtitle.setObjectName("brandSubtitle")
        brand_text.addWidget(title)
        brand_text.addWidget(subtitle)
        layout.addLayout(brand_text)
        layout.addStretch(1)
        profile_label = QLabel(tr("数据档案", "Profile"), header)
        profile_label.setObjectName("panelMeta")
        layout.addWidget(profile_label)
        self.profile_combo = QComboBox(header)
        self.profile_combo.setObjectName("profileCombo")
        self.profile_combo.setMinimumWidth(190)
        self.profile_combo.setAccessibleName(tr("当前数据档案", "Current profile"))
        self.profile_combo.setToolTip(
            tr("快速切换数据目录档案", "Quickly switch data directory profiles")
        )
        layout.addWidget(self.profile_combo)
        layout.addWidget(
            self._action_button(self.manage_profiles_action, header, "subtle")
        )
        layout.addWidget(self._action_button(self.choose_action, header))
        return header

    def _build_command_bar(self, parent: QWidget) -> QWidget:
        bar = QWidget(parent)
        bar.setObjectName("commandBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(8)
        for action, role in (
            (self.rescan_action, "primary"),
            (self.export_action, None),
            (self.delete_action, "danger"),
            (self.cleanup_action, None),
        ):
            layout.addWidget(self._action_button(action, bar, role))
        layout.addStretch(1)
        for action in (
            self.history_action,
            self.trash_action,
            self.backup_action,
            self.settings_action,
        ):
            layout.addWidget(self._action_button(action, bar, "subtle"))
        return bar

    def _build_filter_bar(self, parent: QWidget) -> QWidget:
        bar = QWidget(parent)
        bar.setObjectName("filterBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)
        self.search_edit = QLineEdit(bar)
        self.search_edit.setObjectName("searchEdit")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText(
            tr("搜索标题、首条消息、ID、cwd", "Search title, first message, ID, cwd")
        )
        self.search_edit.setMinimumWidth(250)
        self.search_edit.setToolTip(tr("搜索会话（Ctrl+F）", "Search sessions (Ctrl+F)"))
        self.search_edit.addAction(
            semantic_icon("search"), QLineEdit.ActionPosition.LeadingPosition
        )
        layout.addWidget(self.search_edit, 1)
        self.fulltext_check = QCheckBox(tr("全文", "Full text"), bar)
        self.fulltext_check.setToolTip(
            tr("同时搜索会话正文", "Also search message bodies")
        )
        layout.addWidget(self.fulltext_check)
        self.time_combo = QComboBox(bar)
        self.time_combo.setObjectName("timeFilter")
        self.time_combo.setAccessibleName(tr("时间筛选", "Time filter"))
        for label, days in (
            (tr("全部时间", "All time"), 0),
            (tr("最近 24 小时", "Last 24 hours"), 1),
            (tr("最近 7 天", "Last 7 days"), 7),
            (tr("最近 30 天", "Last 30 days"), 30),
            (tr("最近 90 天", "Last 90 days"), 90),
        ):
            self.time_combo.addItem(label, days)
        layout.addWidget(self.time_combo)
        self.size_combo = QComboBox(bar)
        self.size_combo.setObjectName("sizeFilter")
        self.size_combo.setAccessibleName(tr("大小筛选", "Size filter"))
        for label, size in (
            (tr("全部大小", "All sizes"), 0),
            ("> 1 MB", 1024**2),
            ("> 10 MB", 10 * 1024**2),
            ("> 100 MB", 100 * 1024**2),
        ):
            self.size_combo.addItem(label, size)
        layout.addWidget(self.size_combo)
        self.hide_empty_check = QCheckBox(tr("隐藏空会话", "Hide empty"), bar)
        layout.addWidget(self.hide_empty_check)
        return bar

    @staticmethod
    def _workspace_panel(
        title_text: str, meta_text: str, parent: QWidget
    ) -> tuple[QWidget, QVBoxLayout]:
        panel = QWidget(parent)
        panel.setObjectName("workspacePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        title = QLabel(title_text, panel)
        title.setObjectName("panelTitle")
        meta = QLabel(meta_text, panel)
        meta.setObjectName("panelMeta")
        heading.addWidget(title)
        heading.addStretch(1)
        heading.addWidget(meta)
        layout.addLayout(heading)
        return panel, layout

    def _build_body(self) -> None:
        central = QWidget(self)
        central.setObjectName("centralWorkspace")
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)
        self.app_header = self._build_app_header(central)
        self.command_bar = self._build_command_bar(central)
        self.filter_bar = self._build_filter_bar(central)
        layout.addWidget(self.app_header)
        layout.addWidget(self.command_bar)
        layout.addWidget(self.filter_bar)
        self.readonly_bar = QLabel(central)
        self.readonly_bar.setObjectName("noticeBar")
        self.readonly_bar.setWordWrap(True)
        self.readonly_bar.hide()
        layout.addWidget(self.readonly_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal, central)
        splitter.setObjectName("workspaceSplitter")
        splitter.setChildrenCollapsible(False)
        self.workspace_splitter = splitter
        project_panel, project_layout = self._workspace_panel(
            tr("项目", "Projects"), tr("按目录浏览", "Browse by directory"), splitter
        )
        self.project_tree = ProjectTree(project_panel)
        self.project_tree.setHeaderHidden(True)
        project_layout.addWidget(self.project_tree, 1)

        session_panel, session_layout = self._workspace_panel(
            tr("会话", "Sessions"), tr("多选 · 排序", "Multi-select · Sort"), splitter
        )
        self.session_table = SessionTableView(session_panel)
        self.session_table.setMinimumWidth(400)
        session_layout.addWidget(self.session_table, 1)

        right, right_layout = self._workspace_panel(
            tr("会话详情", "Session details"), tr("只读预览", "Read-only preview"), splitter
        )
        right.setMinimumWidth(340)
        self.details = QTextBrowser(right)
        self.details.setObjectName("sessionDetails")
        self.details.setOpenExternalLinks(False)
        self.details.setPlaceholderText(
            tr("选择会话以查看元数据", "Select a session to view metadata")
        )
        self.details.setMaximumHeight(210)
        self.details.setMinimumHeight(140)
        right_layout.addWidget(self.details)

        self.copy_cwd_button = QPushButton(tr("复制 cwd", "Copy cwd"), right)
        self.copy_path_button = QPushButton(
            tr("复制本地路径", "Copy local path"), right
        )
        self.copy_id_button = QPushButton(tr("复制 Session ID", "Copy session ID"), right)
        self.resume_button = QPushButton(
            tr("复制恢复命令", "Copy resume command"), right
        )
        self.open_location_button = QPushButton(
            tr("打开所在目录", "Open location"), right
        )
        buttons = (
            (self.copy_cwd_button, "copy"),
            (self.copy_path_button, "path"),
            (self.copy_id_button, "id"),
            (self.resume_button, "terminal"),
            (self.open_location_button, "external"),
        )
        for button, icon_name in buttons:
            button.setEnabled(False)
            button.setIcon(semantic_icon(icon_name))
            button.setIconSize(QSize(16, 16))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_grid = QGridLayout()
        copy_grid.setHorizontalSpacing(8)
        copy_grid.setVerticalSpacing(8)
        copy_grid.addWidget(self.copy_cwd_button, 0, 0)
        copy_grid.addWidget(self.copy_path_button, 0, 1)
        copy_grid.addWidget(self.copy_id_button, 1, 0)
        copy_grid.addWidget(self.resume_button, 1, 1)
        copy_grid.addWidget(self.open_location_button, 2, 0, 1, 2)
        right_layout.addLayout(copy_grid)
        preview_title = QLabel(tr("对话预览", "Conversation preview"), right)
        preview_title.setObjectName("sectionTitle")
        right_layout.addWidget(preview_title)
        self.preview = PreviewView(right)
        right_layout.addWidget(self.preview, 1)

        splitter.addWidget(project_panel)
        splitter.addWidget(session_panel)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 1)
        splitter.setSizes([220, 720, 480])
        layout.addWidget(splitter, 1)
        self.setCentralWidget(central)

    def _build_statusbar(self) -> None:
        status = QStatusBar(self)
        status.setObjectName("statusBar")
        self.setStatusBar(status)
        self.change_button = QPushButton(tr("刷新", "Refresh"), self)
        self.change_button.setIcon(semantic_icon("refresh"))
        self.change_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.change_button.hide()
        status.addWidget(self.change_button)
        self.progress = QProgressBar(self)
        self.progress.setMaximumWidth(220)
        self.progress.setTextVisible(True)
        self.progress.hide()
        status.addPermanentWidget(self.progress)
        self.status_summary = QLabel(self)
        self.status_summary.setObjectName("statusSummary")
        self.status_summary.setMaximumWidth(660)
        status.addPermanentWidget(self.status_summary)

    def _build_shortcuts(self) -> None:
        self.addAction(self.choose_action)
        self.addAction(self.rescan_action)
        self.addAction(self.delete_action)
        self.addAction(self.export_action)
        find_shortcut = QShortcut(QKeySequence.StandardKey.Find, self)
        find_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        find_shortcut.activated.connect(self._focus_search)

    def _connect_signals(self) -> None:
        self.profile_combo.activated.connect(self._profile_activated)
        self.manage_profiles_action.triggered.connect(self._manage_profiles)
        self.choose_action.triggered.connect(self._choose_root)
        self.rescan_action.triggered.connect(lambda: self._start_scan())
        self.delete_action.triggered.connect(self._delete_selected)
        self.cleanup_action.triggered.connect(self._cleanup)
        self.history_action.triggered.connect(self._clean_history)
        self.trash_action.triggered.connect(self._show_trash)
        self.export_action.triggered.connect(self._export_selected)
        self.backup_action.triggered.connect(self._backup)
        self.settings_action.triggered.connect(self._settings)
        self.project_tree.project_selected.connect(self._project_selected)
        self.session_table.selectionModel().selectionChanged.connect(
            self._selection_changed
        )
        self.session_table.delete_requested.connect(self._delete_selected)
        self.session_table.export_requested.connect(self._export_selected)
        self.session_table.open_location_requested.connect(self._open_location)
        self.session_table.resume_requested.connect(self._copy_resume)
        self.search_edit.textChanged.connect(self._query_changed)
        self.fulltext_check.toggled.connect(self._filters_changed)
        self.time_combo.currentIndexChanged.connect(self._filters_changed)
        self.size_combo.currentIndexChanged.connect(self._filters_changed)
        self.hide_empty_check.toggled.connect(self._filters_changed)
        self.copy_cwd_button.clicked.connect(lambda: self._copy_field("cwd"))
        self.copy_path_button.clicked.connect(lambda: self._copy_field("path"))
        self.copy_id_button.clicked.connect(lambda: self._copy_field("id"))
        self.resume_button.clicked.connect(self._copy_resume)
        self.open_location_button.clicked.connect(self._open_location)
        self.change_button.clicked.connect(lambda: self._start_scan())

    def _initial_open(self, initial_profile: Profile | None) -> None:
        if initial_profile is not None:
            self._open_profile(initial_profile)
            return
        last = self.store.get(self.store.last_profile_id())
        if last:
            self._open_profile(last)
        else:
            self._choose_root(first_run=True)

    def _run_worker(
        self,
        worker: Worker,
        done: Callable[[object], None],
        error: Callable[[object], None] | None = None,
        cancelled: Callable[[], None] | None = None,
    ) -> Worker:
        self._workers.add(worker)
        worker.signals.finished.connect(done)
        if error:
            worker.signals.error.connect(error)
        else:
            worker.signals.error.connect(self._generic_error)
        if cancelled:
            worker.signals.cancelled.connect(cancelled)
        worker.signals.finished.connect(lambda _result: self._workers.discard(worker))
        worker.signals.error.connect(lambda _error: self._workers.discard(worker))
        worker.signals.cancelled.connect(lambda: self._workers.discard(worker))
        QThreadPool.globalInstance().start(worker)
        return worker

    def _open_profile(self, profile: Profile) -> None:
        self._profile_serial += 1
        serial = self._profile_serial
        self._cancel_scan()
        self.profile = profile
        self.sessions = []
        self.session_table.set_sessions([])
        self.project_tree.set_projects([])
        self.preview.clear()
        self.details.clear()
        self._poll_fingerprint = ""
        self._trash_size = 0
        self.poll_timer.stop()
        if self.watcher.directories():
            self.watcher.removePaths(self.watcher.directories())
        self.setWindowTitle(f"Claude 会话管家 - Claude Session Keeper — {profile.name}")
        self.statusBar().showMessage(tr("正在校验 ", "Validating ") + profile.root)
        worker = Worker(self._probe_profile_root, profile.root)
        self._run_worker(
            worker,
            lambda result: self._profile_probed(serial, result),
            self._root_error,
        )

    @staticmethod
    def _probe_profile_root(raw_root: str) -> tuple[Path, str | None, object]:
        from cc_session_keeper.core.paths import smart_correct_root

        root, correction = smart_correct_root(raw_root)
        return root, correction, probe_root(root)

    def _profile_probed(self, serial: int, value: object) -> None:
        if serial != self._profile_serial or self.profile is None:
            return
        root, correction, result = value
        if not result.exists or not result.readable:
            self._show_root_unavailable(root)
            return
        self.profile.root = str(root)
        self.profile.path_type = result.path_type
        self.profile.read_only = result.read_only
        self.profile.clock_offset = result.clock_offset
        self.store.save(self.profile)
        self._reload_profiles(self.profile.profile_id)
        if correction:
            self.statusBar().showMessage(correction, 15000)
        self.readonly_bar.setVisible(result.read_only or result.vscode_cache)
        messages = []
        if result.read_only:
            messages.append(
                tr(
                    "只读模式：删除、清理和恢复已禁用。请检查目录写权限；浏览与导出仍可用。",
                    "Read-only: delete, cleanup and restore are disabled. Check write permissions; browsing and export remain available.",
                )
            )
        if result.vscode_cache:
            messages.append(
                tr(
                    "检测到 VS Code 插件缓存；本应用只提示，不会修改。",
                    "VS Code extension cache detected; it is never modified.",
                )
            )
        self.readonly_bar.setText(" ".join(messages))
        self._apply_read_only()
        self._start_scan()

    def _show_root_unavailable(self, root: Path) -> None:
        box = QMessageBox(
            QMessageBox.Icon.Warning,
            tr("数据目录不可访问", "Data directory unavailable"),
            tr("无法访问 ", "Cannot access ")
            + str(root)
            + tr(
                "，请确认网络盘已连接或路径正确。",
                ". Confirm that the network drive is connected and the path is correct.",
            ),
            parent=self,
        )
        retry = box.addButton(tr("重试", "Retry"), QMessageBox.ButtonRole.AcceptRole)
        other = box.addButton(
            tr("选择其他目录", "Choose another directory"),
            QMessageBox.ButtonRole.ActionRole,
        )
        close = box.addButton(QDialogButtonBox.StandardButton.Cancel)
        box.setDefaultButton(retry)
        box.exec()
        if box.clickedButton() == other:
            self._choose_root()
        elif box.clickedButton() == retry and self.profile:
            self._open_profile(self.profile)
        elif box.clickedButton() == close:
            self.statusBar().showMessage(tr("目录未打开", "Directory not opened"))

    def _root_error(self, error: object) -> None:
        root = self.profile.root if self.profile else ""
        logger.error("数据目录校验失败：%s", root, exc_info=True)
        self._show_root_unavailable(Path(root))

    def _reload_profiles(self, selected_id: str = "") -> None:
        current = selected_id or (self.profile.profile_id if self.profile else "")
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        selected_index = -1
        for index, profile in enumerate(self.store.list_profiles()):
            self.profile_combo.addItem(
                semantic_icon("profiles"), profile.name, profile.profile_id
            )
            self.profile_combo.setItemData(
                index, profile.root, Qt.ItemDataRole.ToolTipRole
            )
            if profile.profile_id == current:
                selected_index = index
        if selected_index >= 0:
            self.profile_combo.setCurrentIndex(selected_index)
        self.profile_combo.blockSignals(False)

    def _profile_activated(self, index: int) -> None:
        profile_id = str(self.profile_combo.itemData(index))
        profile = self.store.get(profile_id)
        if profile and (
            not self.profile or profile.profile_id != self.profile.profile_id
        ):
            self._open_profile(profile)

    def _choose_root(self, _checked: bool = False, first_run: bool = False) -> None:
        wizard = SetupWizard(self.store.recent_roots(), self)
        if not first_run:
            wizard.setWindowTitle(tr("选择数据目录", "Choose data directory"))
        if wizard.exec() and wizard.profile:
            self.store.save(wizard.profile)
            self._reload_profiles(wizard.profile.profile_id)
            self._open_profile(wizard.profile)
        elif first_run and not self.store.list_profiles():
            self.close()

    def _manage_profiles(self) -> None:
        old_root = self.profile.root if self.profile else None
        dialog = ProfileDialog(self.store, self)
        dialog.exec()
        profiles = self.store.list_profiles()
        self._reload_profiles()
        if self.profile:
            current = self.store.get(self.profile.profile_id)
            if current is None:
                if profiles:
                    self._open_profile(profiles[0])
                else:
                    self._choose_root(first_run=True)
            elif current.root != old_root or current.name != self.profile.name:
                self._open_profile(current)

    def _effective(self, key: str, default):
        profile_keys = {
            "scan/active_minutes": "active_minutes",
            "trash/retention_days": "trash_retention_days",
            "network/poll_interval": "poll_interval",
            "scan/deep": "deep_scan",
            "search/fulltext": "full_text_search",
        }
        if self.profile and self.profile.override_settings and key in profile_keys:
            return getattr(self.profile, profile_keys[key])
        return self.settings.value(key, default)

    def _start_scan(self, deep: bool = False) -> None:
        if not self.profile:
            return
        self._cancel_scan()
        self._scan_serial += 1
        serial = self._scan_serial
        self.change_button.hide()
        self.progress.show()
        self.progress.setRange(0, 0)
        self.progress.setFormat(tr("准备扫描…", "Preparing scan…"))
        scanner = SessionScanner(
            self.profile.root,
            clock_offset=self.profile.clock_offset,
            active_minutes=int(self._effective("scan/active_minutes", 5)),
            deep=deep,
        )
        worker = Worker(scanner.scan, with_callbacks=True)
        self.scan_worker = worker
        worker.signals.progress.connect(self._scan_progress)
        self._run_worker(
            worker,
            lambda result: self._scan_finished(serial, deep, result),
            lambda error: self._scan_failed(serial, deep, error),
            lambda: self._scan_cancelled(serial),
        )

    def _cancel_scan(self) -> None:
        if self.scan_worker:
            self.scan_worker.cancel()
            self.scan_worker = None
        self._scan_serial += 1

    def _scan_progress(self, done: int, total: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.progress.setFormat(tr("已扫描 ", "Scanned ") + f"{done} / {total}")

    def _scan_finished(self, serial: int, deep: bool, result: ScanResult) -> None:
        if serial != self._scan_serial or not self.profile:
            return
        self.scan_worker = None
        self.progress.hide()
        self.sessions = result.sessions
        self.session_table.set_sessions(result.sessions)
        self.project_tree.set_projects(result.projects)
        self.profile.last_scan = datetime.now().astimezone().isoformat()
        self.store.save(self.profile)
        self._update_status(result.trash_size)
        self._apply_filters()
        self._configure_watcher()
        self.statusBar().showMessage(
            tr("扫描完成：", "Scan complete: ")
            + f"{len(result.sessions)}"
            + tr(" 个会话", " sessions"),
            10000,
        )
        if result.errors:
            self.statusBar().showMessage(
                tr(
                    "扫描完成，部分文件读取失败。", "Scan completed; some files failed."
                ),
                12000,
            )
        if not deep:
            self._maybe_auto_clean_trash()
        if bool(self._effective("scan/deep", False)) and not deep:
            QTimer.singleShot(0, lambda: self._start_scan(deep=True))

    def _scan_failed(self, serial: int, deep: bool, error: object) -> None:
        if serial != self._scan_serial:
            return
        self.scan_worker = None
        self.progress.hide()
        if deep:
            self.statusBar().showMessage(
                tr(
                    "深度扫描失败，浅扫描结果仍可用：",
                    "Deep scan failed; shallow results remain available: ",
                )
                + str(error),
                15000,
            )
        else:
            QMessageBox.critical(self, tr("扫描失败", "Scan failed"), str(error))

    def _scan_cancelled(self, serial: int) -> None:
        if serial == self._scan_serial:
            self.progress.hide()

    def _update_status(self, trash_size: int | None = None) -> None:
        if trash_size is not None:
            self._trash_size = trash_size
        if not self.profile:
            self.status_summary.clear()
            return
        selected = self.session_table.selected_sessions()
        selected_size = sum(item.size for item in selected)
        mode = tr("只读", "RO") if self.profile.read_only else tr("读写", "RW")
        types = {
            "local": tr("本地", "Local"),
            "mapped": tr("映射盘", "Mapped"),
            "unc": "UNC",
            "wsl": "WSL",
            "unknown": tr("未知", "Unknown"),
        }
        text = (
            f"{self.profile.root} [{types.get(self.profile.path_type, self.profile.path_type)} · {mode}] | "
            + tr("时钟 ", "Clock ")
            + format_offset(self.profile.clock_offset)
            + " | "
            + tr("会话 ", "Sessions ")
            + f"{len(self.sessions)} / {format_size(sum(item.size for item in self.sessions))}"
            + " | "
            + tr("选中 ", "Selected ")
            + f"{len(selected)} / {format_size(selected_size)}"
            + " | "
            + tr("回收站 ", "Trash ")
            + format_size(self._trash_size)
        )
        self.status_summary.setText(
            self.status_summary.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideMiddle, 640
            )
        )
        self.status_summary.setToolTip(text)
        self.status_summary.setAccessibleName(text)

    def _maybe_auto_clean_trash(self) -> None:
        if (
            not self.profile
            or self.profile.read_only
            or self.profile.profile_id in self._auto_cleaned
        ):
            return
        profile_id = self.profile.profile_id
        self._auto_cleaned.add(profile_id)
        worker = Worker(
            self._auto_clean_task,
            self.profile.root,
            self.profile.name,
            int(self._effective("trash/retention_days", 30)),
        )
        self._run_worker(
            worker,
            lambda result: self._auto_clean_done(profile_id, result),
            lambda error: self.statusBar().showMessage(
                tr("回收站自动清理失败：", "Trash auto-cleanup failed: ") + str(error),
                12000,
            ),
        )

    @staticmethod
    def _auto_clean_task(root: str, profile_name: str, days: int) -> tuple[int, int]:
        manager = TrashManager(root)
        removed = manager.auto_clean(days)
        if removed:
            log_action(profile_name, root, "trash_auto_clean", f"removed={removed}")
        return removed, manager.total_size()

    def _auto_clean_done(self, profile_id: str, result: object) -> None:
        if not self.profile or self.profile.profile_id != profile_id:
            return
        removed, trash_size = result
        self._update_status(trash_size)
        if removed:
            self.statusBar().showMessage(
                tr("已按保留策略自动清理 ", "Automatically removed ")
                + str(removed)
                + tr(" 个过期回收站条目。", " expired trash entries."),
                10000,
            )

    def _apply_read_only(self) -> None:
        read_only = bool(self.profile and self.profile.read_only)
        for action in (self.cleanup_action, self.history_action):
            action.setEnabled(not read_only)
        self.delete_action.setEnabled(
            not read_only and bool(self.session_table.selected_sessions())
        )
        self._update_status()

    def _selection_changed(self, *_args) -> None:
        selected = self.session_table.selected_sessions()
        read_only = bool(self.profile and self.profile.read_only)
        self.delete_action.setEnabled(bool(selected) and not read_only)
        self.export_action.setEnabled(bool(selected))
        for button in (
            self.copy_cwd_button,
            self.copy_path_button,
            self.copy_id_button,
            self.resume_button,
            self.open_location_button,
        ):
            button.setEnabled(len(selected) == 1)
        if len(selected) == 1:
            self._show_details(selected[0])
            self.preview.load_session(selected[0])
        else:
            self.details.setPlainText(
                tr("已选中 ", "Selected ")
                + f"{len(selected)}"
                + tr(" 个会话", " sessions")
                if selected
                else ""
            )
            self.preview.clear()
        self._update_status()

    def _show_details(self, session: Session) -> None:
        rows = [
            (tr("标题", "Title"), session.title),
            ("Session ID", session.session_id),
            ("cwd", session.cwd),
            (tr("本地文件", "Local file"), session.file_path),
            (tr("创建时间", "Created"), format_datetime(session.created_at)),
            (tr("最后活动", "Last activity"), format_datetime(session.last_active)),
            (tr("大小", "Size"), format_size(session.size)),
            (
                tr("用户 / 助手消息", "User / assistant messages"),
                f"{session.user_messages} / {session.assistant_messages}"
                + ("" if session.deep_scanned else tr("（浅扫描）", " (shallow)")),
            ),
            (tr("工具调用", "Tool calls"), str(session.tool_calls)),
            (tr("模型", "Models"), ", ".join(sorted(session.models)) or "—"),
            (tr("Git 分支", "Git branch"), session.git_branch or "—"),
            (tr("Claude Code 版本", "Claude Code version"), session.version or "—"),
            (
                tr("子代理消息", "Sidechain messages"),
                tr("是", "Yes") if session.has_sidechain else tr("否", "No"),
            ),
            (tr("Todo 文件", "Todo files"), str(session.todo_count)),
            (tr("解析错误行", "Parse error lines"), str(session.error_lines)),
            (
                tr("活跃", "Active"),
                tr("是", "Yes") if session.active else tr("否", "No"),
            ),
            (
                tr("读取失败", "Read failed"),
                tr("是", "Yes") if session.read_failed else tr("否", "No"),
            ),
        ]
        body = "".join(
            f"<tr><th align='left' style='padding:2px 10px 2px 0'>{html.escape(label)}</th><td>{html.escape(str(value))}</td></tr>"
            for label, value in rows
        )
        self.details.setHtml(f"<table>{body}</table>")

    def _current_session(self) -> Session | None:
        selected = self.session_table.selected_sessions()
        return selected[0] if len(selected) == 1 else None

    def _copy_field(self, field: str) -> None:
        session = self._current_session()
        if not session:
            return
        value = {
            "cwd": session.cwd,
            "path": session.file_path,
            "id": session.session_id,
        }[field]
        QApplication.clipboard().setText(value)
        self.statusBar().showMessage(tr("已复制到剪贴板", "Copied to clipboard"), 3000)

    def _copy_resume(self) -> None:
        session = self._current_session()
        if session:
            QApplication.clipboard().setText(
                resume_command(session.cwd, session.session_id)
            )
            self.statusBar().showMessage(
                tr(
                    "恢复命令已复制；请在 Claude Code 所在机器执行。",
                    "Resume command copied; run it on the Claude Code machine.",
                ),
                6000,
            )

    def _open_location(self) -> None:
        session = self._current_session()
        if session:
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(Path(session.file_path).parent))
            )

    def _delete_selected(self) -> None:
        if not self.profile or self.profile.read_only:
            return
        selected = self.session_table.selected_sessions()
        if not selected:
            return
        active = [item for item in selected if item.active]
        message = (
            tr("将把 ", "Move ")
            + f"{len(selected)}"
            + tr(" 个会话及附属文件（", " sessions and related files (")
            + format_size(sum(item.size for item in selected))
            + tr(
                "）移入数据目录内回收站。", ") to the trash inside the data directory."
            )
        )
        if active:
            message += (
                "\n\n"
                + tr("强警告：其中 ", "WARNING: ")
                + f"{len(active)}"
                + tr(
                    " 个会话可能正在使用，删除可能中断 Claude Code。",
                    " sessions may be in use; deletion may interrupt Claude Code.",
                )
            )
        answer = QMessageBox.warning(
            self,
            tr("确认删除会话", "Confirm session deletion"),
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        manager = TrashManager(self.profile.root)
        worker = Worker(manager.delete_sessions, selected, with_callbacks=True)
        worker.signals.progress.connect(self._operation_progress)
        self._run_worker(
            worker, lambda result: self._delete_done(result), self._generic_error
        )

    def _delete_done(self, result: object) -> None:
        if self.profile:
            log_action(
                self.profile.name,
                self.profile.root,
                "delete_sessions",
                f"entries={len(result)}",
            )
        self.statusBar().showMessage(
            tr(
                "已移入回收站。请在 VS Code 中执行 Developer: Reload Window 刷新会话列表。",
                "Moved to trash. Run Developer: Reload Window in VS Code to refresh its session list.",
            ),
            20000,
        )
        self._start_scan()

    def _operation_progress(self, done: int, total: int) -> None:
        self.progress.show()
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.progress.setFormat(f"{done} / {total}")
        if done >= total:
            self.progress.hide()

    def _cleanup(self) -> None:
        if not self.profile or self.profile.read_only:
            return
        dialog = CleanupWizard(
            self.sessions, self.profile.root, self.profile.name, self
        )
        dialog.completed.connect(lambda: self._start_scan())
        dialog.exec()

    def _show_trash(self) -> None:
        if not self.profile:
            return
        dialog = TrashDialog(
            self.profile.root,
            int(self._effective("trash/retention_days", 30)),
            self.profile.read_only,
            self.profile.name,
            self,
        )
        dialog.exec()
        self._start_scan()

    def _clean_history(self) -> None:
        if not self.profile or self.profile.read_only:
            return
        dialog = QDialog(self)
        dialog.setObjectName("historyDialog")
        dialog.setWindowTitle(
            tr("按项目清理提示词历史", "Clean prompt history by project")
        )
        dialog.resize(640, 440)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(12)
        title = QLabel(tr("清理提示词历史", "Clean prompt history"), dialog)
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        description = QLabel(
            tr(
                "勾选要从 history.jsonl 剔除的项目；无法解析的原始行会保留。",
                "Check projects to remove from history.jsonl; unparsable lines are preserved.",
            ),
            dialog,
        )
        description.setObjectName("dialogSubtitle")
        description.setWordWrap(True)
        layout.addWidget(description)
        list_widget = QListWidget(dialog)
        list_widget.setObjectName("historyProjectList")
        list_widget.setAlternatingRowColors(True)
        cwds = sorted({session.cwd for session in self.sessions if session.cwd})
        for cwd in cwds:
            item = QListWidgetItem(cwd)
            item.setCheckState(Qt.CheckState.Unchecked)
            list_widget.addItem(item)
        layout.addWidget(list_widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            dialog,
        )
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_button.setText(tr("清理", "Clean"))
        ok_button.setDefault(True)
        ok_button.setObjectName("dangerAction")
        style_dialog_button(ok_button, "danger")
        ok_button.setIcon(semantic_icon("cleanup", "danger"))
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel_button.setText(tr("取消", "Cancel"))
        cancel_button.setAutoDefault(False)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if not dialog.exec():
            return
        selected = [
            list_widget.item(index).text()
            for index in range(list_widget.count())
            if list_widget.item(index).checkState() == Qt.CheckState.Checked
        ]
        if not selected:
            return
        answer = QMessageBox.warning(
            self,
            tr("确认清理提示词历史", "Confirm prompt history cleanup"),
            tr("将从 history.jsonl 删除 ", "Remove ")
            + str(len(selected))
            + tr(
                " 个项目的记录。执行前会自动备份，是否继续？",
                " projects' records. A backup is created first. Continue?",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        worker = Worker(filter_history, self.profile.root, selected)
        self._run_worker(worker, self._history_done)

    def _history_done(self, result: object) -> None:
        if self.profile:
            log_action(
                self.profile.name,
                self.profile.root,
                "clean_history",
                f"removed={result.removed};backup={result.backup_path}",
            )
        QMessageBox.information(
            self,
            tr("提示词历史已清理", "Prompt history cleaned"),
            tr("已剔除 ", "Removed ")
            + str(result.removed)
            + tr(" 行；备份：", " lines. Backup: ")
            + result.backup_path,
        )

    def _export_selected(self) -> None:
        selected = self.session_table.selected_sessions()
        if not selected:
            return
        destination = QFileDialog.getExistingDirectory(
            self, tr("选择导出目录", "Choose export directory")
        )
        if not destination:
            return
        fmt, ok = QInputDialog.getItem(
            self,
            tr("导出格式", "Export format"),
            tr("格式", "Format"),
            ["Markdown", "JSON"],
            0,
            False,
        )
        if not ok:
            return
        worker = Worker(
            export_sessions,
            selected,
            destination,
            "json" if fmt == "JSON" else "markdown",
            with_callbacks=True,
        )
        worker.signals.progress.connect(self._operation_progress)
        self._run_worker(worker, self._export_done)

    def _export_done(self, paths: object) -> None:
        if self.profile:
            log_action(
                self.profile.name,
                self.profile.root,
                "export_sessions",
                f"files={len(paths)}",
            )
        self.statusBar().showMessage(
            tr("已导出 ", "Exported ") + str(len(paths)) + tr(" 个会话", " sessions"),
            10000,
        )

    def _backup(self) -> None:
        if not self.profile:
            return
        destination, _filter = QFileDialog.getSaveFileName(
            self,
            tr("备份 projects/", "Back up projects/"),
            "claude-projects-backup.zip",
            "ZIP (*.zip)",
        )
        if not destination:
            return
        if not destination.lower().endswith(".zip"):
            destination += ".zip"
        worker = Worker(
            backup_projects, self.profile.root, destination, with_callbacks=True
        )
        worker.signals.progress.connect(self._operation_progress)
        self._run_worker(worker, self._backup_done)

    def _backup_done(self, path: object) -> None:
        if self.profile:
            log_action(
                self.profile.name, self.profile.root, "backup_projects", str(path)
            )
        self.statusBar().showMessage(
            tr("备份完成：", "Backup complete: ") + str(path), 15000
        )

    def _settings(self) -> None:
        dialog = SettingsDialog(self.settings, self.store, self.profile, self)
        if dialog.exec():
            self.fulltext_check.setChecked(
                self._bool(self._effective("search/fulltext", False))
            )
            if self.profile:
                self.profile = self.store.get(self.profile.profile_id) or self.profile
            self._start_scan()

    @staticmethod
    def _bool(value) -> bool:
        return (
            value
            if isinstance(value, bool)
            else str(value).lower() in {"1", "true", "yes", "on"}
        )

    def _project_selected(self, _cwd: object) -> None:
        self._apply_filters()

    def _query_changed(self, _text: str) -> None:
        self._apply_filters()
        if self.fulltext_check.isChecked() and self.search_edit.text().strip():
            self.search_timer.start()
        else:
            self.search_timer.stop()

    def _filters_changed(self, *_args) -> None:
        self._apply_filters()
        self.search_timer.start()

    def _apply_filters(self) -> None:
        proxy = self.session_table.proxy
        proxy.query = self.search_edit.text().strip().casefold()
        proxy.project_cwd = self.project_tree.selected_project()
        days = int(self.time_combo.currentData() or 0)
        proxy.minimum_time = (
            datetime.now().astimezone() - timedelta(days=days) if days else None
        )
        proxy.minimum_size = int(self.size_combo.currentData() or 0)
        proxy.hide_empty = self.hide_empty_check.isChecked()
        proxy.fulltext_enabled = self.fulltext_check.isChecked()
        if not proxy.fulltext_enabled or not proxy.query:
            proxy.fulltext_matches = None
        proxy.invalidate()
        self._update_status()

    def _start_fulltext_search(self) -> None:
        query = self.search_edit.text().strip()
        if not query or not self.fulltext_check.isChecked() or not self.sessions:
            return
        if self.fulltext_worker:
            self.fulltext_worker.cancel()
        self.session_table.proxy.fulltext_matches = set()
        worker = Worker(
            find_fulltext_matches, list(self.sessions), query, with_callbacks=True
        )
        self.fulltext_worker = worker
        self._run_worker(
            worker,
            self._fulltext_done,
            lambda error: self.statusBar().showMessage(
                tr("全文搜索失败：", "Full-text search failed: ") + str(error)
            ),
        )

    def _fulltext_done(self, matches: object) -> None:
        self.fulltext_worker = None
        self.session_table.proxy.fulltext_matches = set(matches)
        self.session_table.proxy.invalidate()
        self.statusBar().showMessage(
            tr("全文搜索命中 ", "Full-text matches: ") + str(len(matches)), 5000
        )

    def _focus_search(self) -> None:
        focused = QApplication.focusWidget()
        if focused is not None and self.preview.isAncestorOf(focused):
            self.preview.show_find()
            return
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def _configure_watcher(self) -> None:
        if not self.profile:
            return
        if self.watcher.directories():
            self.watcher.removePaths(self.watcher.directories())
        self.poll_timer.stop()
        self._poll_fingerprint = ""
        if self.profile.path_type == "local":
            paths = [str(Path(self.profile.root) / "projects")]
            paths.extend(str(Path(item.file_path).parent) for item in self.sessions)
            existing = list(dict.fromkeys(paths))
            if existing:
                self.watcher.addPaths(existing)
        else:
            interval = int(self._effective("network/poll_interval", 60))
            if interval > 0:
                self.poll_timer.start(interval * 1000)

    def _poll_changes(self) -> None:
        if self.poll_worker or self.scan_worker or not self.profile:
            return
        scanner = SessionScanner(self.profile.root)
        worker = Worker(scanner.poll_fingerprint)
        self.poll_worker = worker
        self._run_worker(
            worker,
            self._poll_finished,
            lambda _error: setattr(self, "poll_worker", None),
        )

    def _poll_finished(self, fingerprint: object) -> None:
        self.poll_worker = None
        value = str(fingerprint)
        if self._poll_fingerprint and value != self._poll_fingerprint:
            self._change_detected()
        self._poll_fingerprint = value

    def _change_detected(self, *_args) -> None:
        self.change_button.show()
        self.statusBar().showMessage(
            tr(
                "检测到变化，点击“刷新”或按 F5 更新列表。",
                "Changes detected; click Refresh or press F5.",
            ),
            15000,
        )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if not urls:
            return
        raw = urls[0].toLocalFile() or urls[0].toString()
        if not raw:
            return
        answer = QMessageBox.question(
            self,
            tr("打开拖放目录", "Open dropped directory"),
            tr("是否将“", "Open '")
            + raw
            + tr("”作为数据目录打开？", "' as the data directory?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            root = normalize_root(raw)
            profile = Profile(
                name=root.parent.name or root.name or tr("拖放档案", "Dropped profile"),
                root=str(root),
            )
            self._open_profile(profile)

    def _generic_error(self, error: object) -> None:
        logger.error("操作失败", exc_info=True)
        self.progress.hide()
        QMessageBox.critical(self, tr("操作失败", "Operation failed"), str(error))

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._closing:
            event.accept()
            return
        self._closing = True
        self._cancel_scan()
        for worker in list(self._workers):
            worker.cancel()
        self.poll_timer.stop()
        self.settings.sync()
        event.accept()
