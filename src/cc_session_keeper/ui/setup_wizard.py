from __future__ import annotations

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
)

from cc_session_keeper.core.models import ProbeResult, Profile
from cc_session_keeper.core.probe import discover_candidates

from .i18n import tr
from .icons import semantic_icon
from .root_picker import RootPicker
from .theme import style_dialog_button
from .workers import Worker


class SetupWizard(QDialog):
    def __init__(self, recent_roots: list[str] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            tr(
                "首次启动 — 选择 Claude 数据目录",
                "First run — Select Claude data directory",
            )
        )
        self.resize(720, 640)
        self.setObjectName("setupWizard")
        self.profile: Profile | None = None
        self._opening = False
        self._discovery_worker: Worker | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        title = QLabel(tr("连接 Claude 数据目录", "Connect a Claude data directory"), self)
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        intro = QLabel(
            tr(
                "请选择包含 projects/ 的 .claude 目录。也可以选择它的上级主目录，应用会自动纠正。",
                "Select the .claude directory containing projects/. Its parent home directory is corrected automatically.",
            ),
            self,
        )
        intro.setObjectName("dialogSubtitle")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        candidates_label = QLabel(tr("自动探测候选位置", "Detected candidates"), self)
        candidates_label.setObjectName("sectionTitle")
        layout.addWidget(candidates_label)
        self.candidates = QListWidget(self)
        self.candidates.setObjectName("candidateList")
        self.candidates.setAlternatingRowColors(True)
        self.candidates.setMaximumHeight(140)
        layout.addWidget(self.candidates)
        self.root_picker = RootPicker(self)
        layout.addWidget(self.root_picker, 1)
        self.name_edit = QLineEdit(tr("默认档案", "Default profile"), self)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.addRow(tr("档案名称", "Profile name"), self.name_edit)
        layout.addLayout(form)
        self.buttons = QDialogButtonBox(self)
        self.open_button = self.buttons.addButton(
            tr("打开数据目录", "Open data directory"),
            QDialogButtonBox.ButtonRole.AcceptRole,
        )
        self.cancel_button = self.buttons.addButton(
            QDialogButtonBox.StandardButton.Cancel
        )
        self.open_button.setDefault(True)
        self.open_button.setObjectName("primaryAction")
        style_dialog_button(self.open_button, "primary")
        self.open_button.setIcon(semantic_icon("folder", "on_primary"))
        self.cancel_button.setText(tr("取消", "Cancel"))
        self.cancel_button.setAutoDefault(False)
        self.buttons.accepted.connect(self._open)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.candidates.itemClicked.connect(self._candidate_selected)
        self.root_picker.validation_finished.connect(self._validated)
        self._discover(recent_roots or [])

    def _discover(self, recent: list[str]) -> None:
        self.candidates.addItem(tr("正在后台探测…", "Detecting in background…"))
        worker = Worker(discover_candidates, recent)
        self._discovery_worker = worker
        worker.signals.finished.connect(self._candidates_ready)
        worker.signals.error.connect(lambda _error: self._candidates_ready([]))
        QThreadPool.globalInstance().start(worker)

    def _candidates_ready(self, roots: object) -> None:
        self._discovery_worker = None
        self.candidates.clear()
        if not roots:
            item = QListWidgetItem(
                tr(
                    "未发现候选位置，请浏览或手动输入。",
                    "No candidates found; browse or enter a path.",
                )
            )
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.candidates.addItem(item)
            return
        for root in roots:
            item = QListWidgetItem(semantic_icon("folder"), str(root))
            self.candidates.addItem(item)

    def _candidate_selected(self, item: QListWidgetItem) -> None:
        self.root_picker.set_path(item.text())

    def _open(self) -> None:
        self._opening = True
        self.root_picker.validate()

    def _validated(self, result: ProbeResult) -> None:
        if not self._opening:
            return
        self._opening = False
        if not result.exists or not result.readable:
            QMessageBox.warning(
                self,
                tr("无法打开", "Cannot open"),
                tr(
                    "目录不存在或不可读，请重新选择。",
                    "The directory does not exist or is not readable.",
                ),
            )
            return
        name = self.name_edit.text().strip() or tr("默认档案", "Default profile")
        self.profile = Profile(
            name=name,
            root=result.root,
            path_type=result.path_type,
            read_only=result.read_only,
            clock_offset=result.clock_offset,
        )
        self.accept()
