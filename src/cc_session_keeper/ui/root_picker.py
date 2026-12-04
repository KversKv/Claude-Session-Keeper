from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDir, QThreadPool, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from cc_session_keeper.core.models import ProbeResult
from cc_session_keeper.core.paths import clean_path_input, smart_correct_root
from cc_session_keeper.core.probe import probe_root

from .i18n import tr
from .icons import semantic_icon
from .workers import Worker


class RootPicker(QWidget):
    validation_finished = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.result: ProbeResult | None = None
        self.correction: str | None = None
        self._worker: Worker | None = None
        self.setObjectName("rootPicker")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(12)
        path_row = QHBoxLayout()
        path_row.setSpacing(8)
        self.path_edit = QLineEdit(self)
        self.path_edit.setPlaceholderText(
            tr(
                r"本地路径、Z:\.claude 或 \\server\share\.claude",
                r"Local path, Z:\.claude or \\server\share\.claude",
            )
        )
        self.browse_button = QPushButton(tr("浏览…", "Browse…"), self)
        self.browse_button.setIcon(semantic_icon("folder"))
        self.validate_button = QPushButton(tr("校验目录", "Validate"), self)
        self.validate_button.setProperty("role", "primary")
        self.validate_button.setIcon(semantic_icon("check", "on_primary"))
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(self.browse_button)
        path_row.addWidget(self.validate_button)
        form.addRow(tr("数据目录", "Data directory"), path_row)
        layout.addLayout(form)
        self.status_label = QLabel(
            tr(
                "支持粘贴路径；首尾空格和引号会自动去除。",
                "Paste a path; surrounding spaces and quotes are removed.",
            ),
            self,
        )
        self.status_label.setObjectName("mutedLabel")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.checks_view = QTextBrowser(self)
        self.checks_view.setObjectName("validationChecks")
        self.checks_view.setMaximumHeight(190)
        layout.addWidget(self.checks_view)
        self.browse_button.clicked.connect(self.browse)
        self.validate_button.clicked.connect(self.validate)
        self.path_edit.returnPressed.connect(self.validate)
        self.path_edit.editingFinished.connect(self._clean_input)

    def path(self) -> str:
        return clean_path_input(self.path_edit.text())

    def set_path(self, path: str) -> None:
        self.path_edit.setText(path)
        self.result = None
        self.checks_view.clear()

    def _clean_input(self) -> None:
        self.path_edit.setText(self.path())

    def browse(self) -> None:
        dialog = QFileDialog(
            self, tr("选择 Claude 数据目录", "Select Claude data directory")
        )
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        dialog.setFilter(
            QDir.Filter.AllDirs
            | QDir.Filter.Hidden
            | QDir.Filter.System
            | QDir.Filter.Drives
        )
        if self.path():
            dialog.setDirectory(self.path())
        if dialog.exec() and dialog.selectedFiles():
            self.set_path(dialog.selectedFiles()[0])

    def validate(self) -> None:
        raw = self.path()
        if not raw:
            QMessageBox.warning(
                self,
                tr("路径为空", "Empty path"),
                tr("请输入或选择数据目录。", "Enter or select a data directory."),
            )
            return
        if self._worker is not None:
            self._worker.cancel()
        self.validate_button.setEnabled(False)
        self.status_label.setText(
            tr(
                "正在校验，网络路径可能需要几秒…",
                "Validating; network paths may take a few seconds…",
            )
        )
        worker = Worker(self._do_probe, raw)
        self._worker = worker
        worker.signals.finished.connect(self._validated)
        worker.signals.error.connect(self._validation_error)
        QThreadPool.globalInstance().start(worker)

    @staticmethod
    def _do_probe(raw: str) -> tuple[Path, str | None, ProbeResult]:
        root, correction = smart_correct_root(raw)
        return root, correction, probe_root(root)

    def _validated(self, value: object) -> None:
        root, correction, result = value
        self._worker = None
        self.validate_button.setEnabled(True)
        self.result = result
        self.correction = correction
        self.path_edit.setText(str(root))
        if correction:
            QMessageBox.information(
                self, tr("已智能纠正", "Path corrected"), correction
            )
        labels = {
            "ok": tr("通过", "OK"),
            "warning": tr("注意", "Warning"),
            "error": tr("失败", "Error"),
        }
        lines = []
        for check in result.checks:
            detail = f" — {check.detail}" if check.detail else ""
            status = labels.get(check.status, tr("检查", "Check"))
            lines.append(f"[{status}] {check.label}{detail}")
        self.checks_view.setPlainText("\n".join(lines))
        if result.exists and result.readable:
            mode = (
                tr("只读模式", "Read-only")
                if result.read_only
                else tr("读写模式", "Read/write")
            )
            self.status_label.setText(tr("目录可用：", "Directory available: ") + mode)
        else:
            self.status_label.setText(
                tr(
                    "目录不可访问，请检查路径或网络连接。",
                    "Directory is unavailable; check the path or network connection.",
                )
            )
        self.validation_finished.emit(result)

    def _validation_error(self, error: object) -> None:
        self._worker = None
        self.validate_button.setEnabled(True)
        self.status_label.setText(tr("校验失败：", "Validation failed: ") + str(error))
