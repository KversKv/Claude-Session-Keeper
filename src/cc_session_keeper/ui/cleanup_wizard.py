from __future__ import annotations

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from cc_session_keeper.core.action_log import log_action
from cc_session_keeper.core.cleaner import CleanupPlanner, execute_plan
from cc_session_keeper.core.models import CleanupPlan, Session
from cc_session_keeper.core.trash import TrashManager

from .formatting import format_size
from .i18n import tr
from .icons import semantic_icon
from .workers import Worker


class CleanupWizard(QDialog):
    completed = Signal()

    def __init__(
        self, sessions: list[Session], root: str, profile_name: str, parent=None
    ) -> None:
        super().__init__(parent)
        self.sessions = sessions
        self.root = root
        self.profile_name = profile_name
        self.plan = CleanupPlan()
        self.worker: Worker | None = None
        self.setWindowTitle(tr("批量清理向导", "Bulk cleanup wizard"))
        self.setObjectName("cleanupWizard")
        self.resize(840, 700)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(14)
        title = QLabel(tr("批量清理", "Bulk cleanup"), self)
        title.setObjectName("dialogTitle")
        self.step_label = QLabel(
            tr("1 / 2 · 配置清理策略", "1 / 2 · Configure cleanup policies"), self
        )
        self.step_label.setObjectName("dialogSubtitle")
        layout.addWidget(title)
        layout.addWidget(self.step_label)

        self.options_widget = QVBoxLayout()
        self.options_container = QTreeWidget(self)
        self.options_container.setHeaderHidden(True)
        self.options_container.hide()
        self.options_box = QVBoxLayout()
        self.options_box.setSpacing(10)
        layout.addLayout(self.options_box)
        hint = QLabel(
            tr(
                "活跃会话始终排除。预览清单冻结后才执行，取消不会回滚已移入回收站的项目。",
                "Active sessions are always excluded. The frozen preview is executed; cancellation keeps completed items in trash.",
            ),
            self,
        )
        hint.setObjectName("noticeBar")
        hint.setWordWrap(True)
        self.options_box.addWidget(hint)
        self.older_check = QCheckBox(
            tr("删除早于以下天数的会话", "Delete sessions older than"), self
        )
        self.older_days = self._spin(1, 3650, 30)
        self.options_box.addLayout(
            self._row(self.older_check, self.older_days, tr("天", "days"))
        )
        self.keep_check = QCheckBox(
            tr(
                "每个项目只保留最近会话",
                "Keep only the most recent sessions per project",
            ),
            self,
        )
        self.keep_count = self._spin(1, 10000, 10)
        self.options_box.addLayout(
            self._row(self.keep_check, self.keep_count, tr("个", "sessions"))
        )
        self.empty_check = QCheckBox(
            tr("删除空会话（无用户消息）", "Delete empty sessions (no user messages)"),
            self,
        )
        self.options_box.addWidget(self.empty_check)
        self.small_check = QCheckBox(
            tr("删除小于以下大小的会话", "Delete sessions smaller than"), self
        )
        self.small_kb = self._spin(1, 102400, 4)
        self.options_box.addLayout(self._row(self.small_check, self.small_kb, "KB"))
        self.orphan_check = QCheckBox(
            tr(
                "清理孤立 todos / file-history 文件",
                "Clean orphan todos / file-history files",
            ),
            self,
        )
        self.options_box.addWidget(self.orphan_check)
        self.project_check = QCheckBox(
            tr(
                "清空勾选项的项目的全部非活跃会话",
                "Delete all non-active sessions in checked projects",
            ),
            self,
        )
        self.options_box.addWidget(self.project_check)
        self.project_list = QListWidget(self)
        self.project_list.setObjectName("cleanupProjectList")
        self.project_list.setAlternatingRowColors(True)
        self.project_list.setMaximumHeight(150)
        projects: dict[str, str] = {}
        for session in sessions:
            projects.setdefault(session.cwd, session.cwd or session.project_dir)
        for cwd, label in sorted(projects.items()):
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, cwd)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.project_list.addItem(item)
        self.options_box.addWidget(self.project_list)
        self.options_box.addStretch(1)

        self.preview_box = QVBoxLayout()
        self.preview_box.setSpacing(10)
        self.preview_label = QLabel(self)
        self.preview_label.setObjectName("noticeBar")
        self.preview_label.setWordWrap(True)
        self.preview_box.addWidget(self.preview_label)
        self.preview_tree = QTreeWidget(self)
        self.preview_tree.setObjectName("cleanupPreviewTree")
        self.preview_tree.setAlternatingRowColors(True)
        self.preview_tree.setHeaderLabels([tr("文件清单", "File list")])
        self.preview_box.addWidget(self.preview_tree, 1)
        self.confirm_check = QCheckBox(
            tr(
                "我已核对清单，确认将以上项目移入回收站",
                "I reviewed the list and confirm moving checked items to trash",
            ),
            self,
        )
        self.preview_box.addWidget(self.confirm_check)
        self.progress = QProgressBar(self)
        self.preview_box.addWidget(self.progress)
        self.progress.hide()
        layout.addLayout(self.preview_box)
        self.preview_label.hide()
        self.preview_tree.hide()
        self.confirm_check.hide()

        buttons = QHBoxLayout()
        self.back_button = QPushButton(tr("返回", "Back"), self)
        self.back_button.setIcon(semantic_icon("back"))
        self.preview_button = QPushButton(tr("预览", "Preview"), self)
        self.preview_button.setProperty("role", "primary")
        self.preview_button.setIcon(semantic_icon("search", "on_primary"))
        self.execute_button = QPushButton(tr("执行", "Execute"), self)
        self.execute_button.setProperty("role", "danger")
        self.execute_button.setIcon(semantic_icon("cleanup", "danger"))
        self.cancel_button = QPushButton(tr("取消", "Cancel"), self)
        self.cancel_button.setIcon(semantic_icon("close"))
        self.preview_button.setDefault(True)
        self.execute_button.setDefault(False)
        self.back_button.setAutoDefault(False)
        self.cancel_button.setAutoDefault(False)
        buttons.addWidget(self.back_button)
        buttons.addStretch(1)
        buttons.addWidget(self.preview_button)
        buttons.addWidget(self.execute_button)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)
        for widget in (self.back_button, self.execute_button):
            widget.hide()
        self.preview_button.clicked.connect(self._preview)
        self.execute_button.clicked.connect(self._execute)
        self.back_button.clicked.connect(self._back)
        self.cancel_button.clicked.connect(self._cancel)
        self.project_check.toggled.connect(self.project_list.setEnabled)
        self.project_list.setEnabled(False)

    @staticmethod
    def _spin(minimum: int, maximum: int, value: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        return spin

    @staticmethod
    def _row(checkbox: QCheckBox, spin: QSpinBox, suffix: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(checkbox)
        row.addWidget(spin)
        row.addWidget(QLabel(suffix))
        row.addStretch(1)
        spin.setEnabled(False)
        checkbox.toggled.connect(spin.setEnabled)
        return row

    def _preview(self) -> None:
        if not any(
            (
                self.older_check.isChecked(),
                self.keep_check.isChecked(),
                self.empty_check.isChecked(),
                self.small_check.isChecked(),
                self.orphan_check.isChecked(),
                self.project_check.isChecked(),
            )
        ):
            QMessageBox.information(
                self,
                tr("未选择策略", "No policy selected"),
                tr("请至少选择一项清理策略。", "Select at least one cleanup policy."),
            )
            return
        projects = []
        if self.project_check.isChecked():
            for index in range(self.project_list.count()):
                item = self.project_list.item(index)
                if item.checkState() == Qt.CheckState.Checked:
                    projects.append(str(item.data(Qt.ItemDataRole.UserRole)))
        planner = CleanupPlanner(self.root)
        self.preview_button.setEnabled(False)
        worker = Worker(
            planner.build,
            self.sessions,
            older_days=self.older_days.value()
            if self.older_check.isChecked()
            else None,
            keep_recent=self.keep_count.value()
            if self.keep_check.isChecked()
            else None,
            delete_empty=self.empty_check.isChecked(),
            min_kb=self.small_kb.value() if self.small_check.isChecked() else 0,
            project_cwds=projects,
            include_orphans=self.orphan_check.isChecked(),
        )
        self.worker = worker
        worker.signals.finished.connect(self._show_plan)
        worker.signals.error.connect(self._error)
        QThreadPool.globalInstance().start(worker)

    def _show_plan(self, plan: CleanupPlan) -> None:
        self.plan = plan
        self.worker = None
        self.step_label.setText(
            tr("2 / 2 · 核对清单并执行", "2 / 2 · Review and execute")
        )
        self.preview_button.setEnabled(True)
        self.preview_tree.clear()
        for item in plan.items:
            top = QTreeWidgetItem(
                [f"{item.title} — {item.reason} — {format_size(item.size)}"]
            )
            top.setData(0, Qt.ItemDataRole.UserRole, item.key)
            top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            top.setCheckState(0, Qt.CheckState.Checked)
            for path in item.paths:
                top.addChild(QTreeWidgetItem([path]))
            self.preview_tree.addTopLevelItem(top)
        self.preview_label.setText(
            tr("将处理 ", "Will process ")
            + f"{len(plan.items)}"
            + tr(" 项、", " items, ")
            + f"{plan.file_count}"
            + tr(" 个文件/目录，释放约 ", " files/directories, freeing approximately ")
            + format_size(plan.total_size)
        )
        self.preview_label.show()
        self.preview_tree.show()
        self.confirm_check.show()
        self.preview_button.hide()
        self.back_button.show()
        self.execute_button.show()
        self.execute_button.setDefault(True)
        self.preview_button.setDefault(False)
        self._set_options_visible(False)
        if not plan.items:
            self.execute_button.setEnabled(False)

    def _set_options_visible(self, visible: bool) -> None:
        for index in range(self.options_box.count()):
            item = self.options_box.itemAt(index)
            if item.widget():
                item.widget().setVisible(visible)
            elif item.layout():
                for subindex in range(item.layout().count()):
                    widget = item.layout().itemAt(subindex).widget()
                    if widget:
                        widget.setVisible(visible)

    def _selected_plan(self) -> CleanupPlan:
        keys = set()
        for index in range(self.preview_tree.topLevelItemCount()):
            item = self.preview_tree.topLevelItem(index)
            if item.checkState(0) == Qt.CheckState.Checked:
                keys.add(str(item.data(0, Qt.ItemDataRole.UserRole)))
        return CleanupPlan([item for item in self.plan.items if item.key in keys])

    def _execute(self) -> None:
        selected = self._selected_plan()
        if not selected.items or not self.confirm_check.isChecked():
            QMessageBox.warning(
                self,
                tr("尚未确认", "Not confirmed"),
                tr("请勾选项目并勾选确认框。", "Check items and the confirmation box."),
            )
            return
        answer = QMessageBox.warning(
            self,
            tr("确认批量清理", "Confirm bulk cleanup"),
            tr("将把 ", "Move ")
            + f"{len(selected.items)}"
            + tr(" 项（", " items (")
            + format_size(selected.total_size)
            + tr("）移入回收站。是否继续？", ") to trash. Continue?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.progress.setRange(0, max(1, len(selected.items)))
        self.progress.setValue(0)
        self.progress.show()
        self.execute_button.setEnabled(False)
        self.back_button.setEnabled(False)
        worker = Worker(
            execute_plan, selected, TrashManager(self.root), with_callbacks=True
        )
        self.worker = worker
        worker.signals.progress.connect(
            lambda done, total: (
                self.progress.setMaximum(total),
                self.progress.setValue(done),
            )
        )
        worker.signals.finished.connect(self._done)
        worker.signals.cancelled.connect(self._cancelled)
        worker.signals.error.connect(self._error)
        QThreadPool.globalInstance().start(worker)

    def _done(self, result: object) -> None:
        self.worker = None
        log_action(
            self.profile_name, self.root, "bulk_cleanup", f"entries={len(result)}"
        )
        self.completed.emit()
        QMessageBox.information(
            self,
            tr("清理完成", "Cleanup complete"),
            tr(
                "选中项目已移入回收站。请在 VS Code 中执行 Developer: Reload Window。",
                "Checked items were moved to trash. Run Developer: Reload Window in VS Code.",
            ),
        )
        self.accept()

    def _cancelled(self) -> None:
        self.worker = None
        log_action(self.profile_name, self.root, "bulk_cleanup_cancelled")
        self.completed.emit()
        QMessageBox.information(
            self,
            tr("已取消", "Cancelled"),
            tr(
                "已处理部分保留在回收站，可单独恢复。",
                "Completed items remain in trash and can be restored.",
            ),
        )
        self.accept()

    def _back(self) -> None:
        self.step_label.setText(
            tr("1 / 2 · 配置清理策略", "1 / 2 · Configure cleanup policies")
        )
        self.preview_label.hide()
        self.preview_tree.hide()
        self.confirm_check.hide()
        self.back_button.hide()
        self.execute_button.hide()
        self.preview_button.show()
        self.preview_button.setDefault(True)
        self.execute_button.setDefault(False)
        self._set_options_visible(True)

    def _cancel(self) -> None:
        if self.worker:
            self.worker.cancel()
            self.cancel_button.setEnabled(False)
        else:
            self.reject()

    def _error(self, error: object) -> None:
        was_executing = self.progress.isVisible()
        self.worker = None
        if was_executing:
            self.progress.hide()
            log_action(
                self.profile_name, self.root, "bulk_cleanup_partial_failure", str(error)
            )
            self.completed.emit()
        self.preview_button.setEnabled(True)
        self.execute_button.setEnabled(True)
        self.back_button.setEnabled(True)
        self.cancel_button.setEnabled(True)
        QMessageBox.critical(self, tr("清理失败", "Cleanup failed"), str(error))
