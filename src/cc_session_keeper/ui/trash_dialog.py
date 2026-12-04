from __future__ import annotations

import os

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from cc_session_keeper.core.action_log import log_action
from cc_session_keeper.core.models import TrashEntry
from cc_session_keeper.core.trash import TrashManager

from .formatting import format_datetime, format_size
from .i18n import tr
from .icons import semantic_icon
from .workers import Worker


class TrashDialog(QDialog):
    changed = Signal()

    def __init__(
        self,
        root: str,
        retention_days: int,
        read_only: bool = False,
        profile_name: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.manager = TrashManager(root)
        self.retention_days = retention_days
        self.read_only = read_only
        self.profile_name = profile_name
        self.worker: Worker | None = None
        self.setWindowTitle(tr("回收站", "Trash"))
        self.setObjectName("trashDialog")
        self.resize(900, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(14)
        title = QLabel(tr("回收站", "Trash"), self)
        title.setObjectName("dialogTitle")
        subtitle = QLabel(
            tr("恢复已清理的会话，或永久释放占用空间。", "Restore cleaned sessions or permanently free space."),
            self,
        )
        subtitle.setObjectName("dialogSubtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)
        self.tree = QTreeWidget(self)
        self.tree.setObjectName("trashTree")
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setHeaderLabels(
            [
                tr("标题", "Title"),
                tr("Session ID", "Session ID"),
                tr("删除时间", "Deleted"),
                tr("大小", "Size"),
            ]
        )
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setColumnWidth(0, 300)
        self.tree.setColumnWidth(1, 250)
        layout.addWidget(self.tree, 1)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.restore_button = QPushButton(tr("恢复", "Restore"), self)
        self.restore_button.setProperty("role", "primary")
        self.restore_button.setIcon(semantic_icon("back", "on_primary"))
        self.delete_button = QPushButton(tr("永久删除", "Delete permanently"), self)
        self.delete_button.setProperty("role", "danger")
        self.delete_button.setIcon(semantic_icon("trash", "danger"))
        self.empty_button = QPushButton(tr("清空回收站", "Empty trash"), self)
        self.empty_button.setProperty("role", "danger")
        self.empty_button.setIcon(semantic_icon("trash", "danger"))
        self.auto_button = QPushButton(
            tr("清理过期条目", "Clean expired entries"), self
        )
        self.auto_button.setIcon(semantic_icon("cleanup"))
        self.refresh_button = QPushButton(tr("刷新", "Refresh"), self)
        self.refresh_button.setIcon(semantic_icon("refresh"))
        for button in (
            self.restore_button,
            self.delete_button,
            self.empty_button,
            self.auto_button,
            self.refresh_button,
        ):
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
        close_button.setText(tr("关闭", "Close"))
        close_button.setDefault(True)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
        self.restore_button.clicked.connect(self._restore)
        self.delete_button.clicked.connect(self._delete)
        self.empty_button.clicked.connect(self._empty)
        self.auto_button.clicked.connect(self._auto_clean)
        self.refresh_button.clicked.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        if self.worker:
            return
        self._run(self.manager.list_entries, self._loaded)

    def _run(self, function, callback, *args) -> None:
        self._set_buttons(False)
        worker = Worker(function, *args)
        self.worker = worker
        worker.signals.finished.connect(callback)
        worker.signals.error.connect(self._error)
        QThreadPool.globalInstance().start(worker)

    def _set_buttons(self, enabled: bool) -> None:
        for button in (
            self.restore_button,
            self.delete_button,
            self.empty_button,
            self.auto_button,
            self.refresh_button,
        ):
            button.setEnabled(
                enabled and (not self.read_only or button == self.refresh_button)
            )

    def _loaded(self, entries: list[TrashEntry]) -> None:
        self.worker = None
        self._set_buttons(True)
        self.tree.clear()
        for entry in entries:
            item = QTreeWidgetItem(
                [
                    entry.title,
                    entry.session_id,
                    format_datetime(entry.deleted_at),
                    format_size(entry.size),
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, entry)
            item.setToolTip(0, entry.path)
            self.tree.addTopLevelItem(item)

    def _selected(self) -> list[TrashEntry]:
        return [
            item.data(0, Qt.ItemDataRole.UserRole) for item in self.tree.selectedItems()
        ]

    def _restore(self, overwrite: bool = False) -> None:
        entries = self._selected()
        if not entries:
            return
        answer = QMessageBox.question(
            self,
            tr("恢复会话", "Restore sessions"),
            tr("将恢复 ", "Restore ")
            + f"{len(entries)}"
            + tr(
                " 个回收站条目到原始位置。是否继续？",
                " trash entries to their original locations. Continue?",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._pending_entries = entries
        self._run(self._restore_entries, self._operation_done, entries, overwrite)

    def _delete(self) -> None:
        entries = self._selected()
        if not entries:
            return
        answer = QMessageBox.warning(
            self,
            tr("永久删除", "Permanent deletion"),
            tr("永久删除 ", "Permanently delete ")
            + f"{len(entries)}"
            + tr(
                " 个条目，无法恢复。是否继续？",
                " entries. This cannot be undone. Continue?",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._run(self._delete_many, self._operation_done, entries)

    def _delete_many(self, entries: list[TrashEntry]) -> int:
        for entry in entries:
            self.manager.permanent_delete(entry)
            log_action(
                self.profile_name,
                str(self.manager.root),
                "trash_permanent_delete",
                entry.session_id,
            )
        return len(entries)

    def _empty(self) -> None:
        answer = QMessageBox.warning(
            self,
            tr("清空回收站", "Empty trash"),
            tr(
                "永久删除回收站全部内容，无法恢复。是否继续？",
                "Permanently delete all trash contents. This cannot be undone. Continue?",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._run(self._empty_now, self._operation_done)

    def _empty_now(self) -> None:
        self.manager.empty()
        log_action(self.profile_name, str(self.manager.root), "trash_empty")

    def _auto_clean(self) -> None:
        answer = QMessageBox.warning(
            self,
            tr("清理过期条目", "Clean expired entries"),
            tr("将永久删除超过 ", "Permanently delete entries older than ")
            + str(self.retention_days)
            + tr(" 天的条目。是否继续？", " days. Continue?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._run(self._auto_clean_now, self._operation_done)

    def _auto_clean_now(self) -> int:
        removed = self.manager.auto_clean(self.retention_days)
        log_action(
            self.profile_name,
            str(self.manager.root),
            "trash_auto_clean",
            f"removed={removed}",
        )
        return removed

    def _operation_done(self, _result: object) -> None:
        self.worker = None
        self._pending_entries = []
        self._set_buttons(True)
        self.changed.emit()
        self.refresh()

    def _error(self, error: object) -> None:
        self.worker = None
        self._set_buttons(True)
        if isinstance(error, FileExistsError) and getattr(
            self, "_pending_entries", None
        ):
            answer = QMessageBox.warning(
                self,
                tr("原始位置已存在文件", "Original path exists"),
                str(error)
                + tr("\n是否覆盖冲突文件？", "\nOverwrite conflicting files?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Yes:
                entries = self._pending_entries
                self._run(self._restore_entries, self._operation_done, entries, True)
                return
        QMessageBox.critical(
            self, tr("回收站操作失败", "Trash operation failed"), str(error)
        )

    def _restore_entries(self, entries: list[TrashEntry], overwrite: bool) -> int:
        restored = 0
        for entry in entries:
            if not os.path.lexists(entry.path):
                continue
            self.manager.restore(entry, overwrite=overwrite)
            log_action(
                self.profile_name,
                str(self.manager.root),
                "trash_restore",
                entry.session_id,
            )
            restored += 1
        return restored
