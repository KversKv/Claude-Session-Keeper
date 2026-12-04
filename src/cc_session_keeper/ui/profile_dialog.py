from __future__ import annotations

from PySide6.QtCore import QDir, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from cc_session_keeper.core.models import Profile
from cc_session_keeper.core.paths import smart_correct_root
from cc_session_keeper.core.profiles import ProfileStore

from .i18n import tr
from .icons import semantic_icon
from .theme import style_dialog_button


class ProfileDialog(QDialog):
    def __init__(self, store: ProfileStore, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.current_id: str | None = None
        self.setWindowTitle(tr("管理档案", "Manage profiles"))
        self.setObjectName("profileDialog")
        self.resize(720, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(14)
        title = QLabel(tr("管理数据档案", "Manage data profiles"), self)
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        body = QHBoxLayout()
        body.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(8)
        self.list = QListWidget(self)
        self.list.setObjectName("profileList")
        self.list.setAlternatingRowColors(True)
        left.addWidget(self.list, 1)
        self.new_button = QPushButton(tr("新建", "New"), self)
        self.new_button.setIcon(semantic_icon("add"))
        self.delete_button = QPushButton(tr("删除档案", "Delete profile"), self)
        self.delete_button.setProperty("role", "danger")
        self.delete_button.setIcon(semantic_icon("trash", "danger"))
        left.addWidget(self.new_button)
        left.addWidget(self.delete_button)
        body.addLayout(left, 1)
        right = QFormLayout()
        right.setHorizontalSpacing(12)
        right.setVerticalSpacing(12)
        self.name_edit = QLineEdit(self)
        self.root_edit = QLineEdit(self)
        self.browse_button = QPushButton(tr("浏览…", "Browse…"), self)
        self.browse_button.setIcon(semantic_icon("folder"))
        root_row = QHBoxLayout()
        root_row.setSpacing(8)
        root_row.addWidget(self.root_edit, 1)
        root_row.addWidget(self.browse_button)
        right.addRow(tr("名称", "Name"), self.name_edit)
        right.addRow(tr("数据目录", "Data directory"), root_row)
        self.hint = QLabel(
            tr(
                "删除档案不会删除任何会话数据。",
                "Deleting a profile never deletes session data.",
            ),
            self,
        )
        self.hint.setObjectName("mutedLabel")
        self.hint.setWordWrap(True)
        right.addRow(self.hint)
        body.addLayout(right, 2)
        layout.addLayout(body)
        self.buttons = QDialogButtonBox(self)
        self.save_button = self.buttons.addButton(
            tr("保存档案", "Save profile"), QDialogButtonBox.ButtonRole.ApplyRole
        )
        self.close_button = self.buttons.addButton(
            QDialogButtonBox.StandardButton.Close
        )
        self.save_button.setDefault(True)
        self.save_button.setObjectName("primaryAction")
        style_dialog_button(self.save_button, "primary")
        self.save_button.setIcon(semantic_icon("check", "on_primary"))
        self.close_button.setText(tr("关闭", "Close"))
        self.close_button.setAutoDefault(False)
        layout.addWidget(self.buttons)
        self.list.currentItemChanged.connect(self._load)
        self.new_button.clicked.connect(self._new)
        self.delete_button.clicked.connect(self._delete)
        self.save_button.clicked.connect(self._save)
        self.close_button.clicked.connect(self.accept)
        self.browse_button.clicked.connect(self._browse)
        self._reload()

    def _reload(self) -> None:
        target_id = self.current_id
        self.list.clear()
        for profile in self.store.list_profiles():
            item = QListWidgetItem(semantic_icon("profiles"), profile.name)
            item.setData(Qt.ItemDataRole.UserRole, profile.profile_id)
            item.setToolTip(profile.root)
            self.list.addItem(item)
        if self.list.count():
            target_row = 0
            for row in range(self.list.count()):
                if self.list.item(row).data(Qt.ItemDataRole.UserRole) == target_id:
                    target_row = row
                    break
            self.list.setCurrentRow(target_row)
        else:
            self._new()

    def _load(self, current: QListWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        profile = self.store.get(str(current.data(Qt.ItemDataRole.UserRole)))
        if profile:
            self.current_id = profile.profile_id
            self.name_edit.setText(profile.name)
            self.root_edit.setText(profile.root)

    def _new(self) -> None:
        self.current_id = None
        self.name_edit.setText(tr("新档案", "New profile"))
        self.root_edit.clear()
        self.name_edit.setFocus()

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        raw_root = self.root_edit.text().strip()
        if not name or not raw_root:
            QMessageBox.warning(
                self,
                tr("信息不完整", "Missing information"),
                tr("请填写名称和数据目录。", "Enter a name and data directory."),
            )
            return
        root, correction = smart_correct_root(raw_root)
        if correction:
            QMessageBox.information(
                self, tr("已智能纠正", "Path corrected"), correction
            )
        old = self.store.get(self.current_id) if self.current_id else None
        profile = Profile(
            profile_id=old.profile_id if old else "",
            name=name,
            root=str(root),
            path_type=old.path_type if old else "unknown",
            read_only=old.read_only if old else False,
            active_minutes=old.active_minutes if old else 5,
            clock_offset=old.clock_offset if old else None,
            poll_interval=old.poll_interval if old else 60,
            deep_scan=old.deep_scan if old else False,
            full_text_search=old.full_text_search if old else False,
            trash_retention_days=old.trash_retention_days if old else 30,
            override_settings=old.override_settings if old else False,
        )
        self.store.save(profile)
        self.current_id = profile.profile_id
        self._reload()

    def _delete(self) -> None:
        if not self.current_id:
            return
        profile = self.store.get(self.current_id)
        if profile is None:
            return
        answer = QMessageBox.question(
            self,
            tr("删除档案", "Delete profile"),
            tr("仅删除档案记录“", "Delete only the profile record '")
            + profile.name
            + tr(
                "”，不会修改数据目录。是否继续？",
                "'; session data is unchanged. Continue?",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.store.delete(profile.profile_id)
            self.current_id = None
            self._reload()

    def _browse(self) -> None:
        dialog = QFileDialog(self, tr("选择数据目录", "Select data directory"))
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        dialog.setFilter(
            QDir.Filter.AllDirs
            | QDir.Filter.Hidden
            | QDir.Filter.System
            | QDir.Filter.Drives
        )
        if self.root_edit.text():
            dialog.setDirectory(self.root_edit.text())
        if dialog.exec() and dialog.selectedFiles():
            self.root_edit.setText(dialog.selectedFiles()[0])
