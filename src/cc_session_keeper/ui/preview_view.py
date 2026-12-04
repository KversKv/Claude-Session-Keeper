from __future__ import annotations

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cc_session_keeper.core.models import MessagePage, PreviewMessage, Session
from cc_session_keeper.core.parser import read_messages

from .formatting import format_datetime
from .i18n import tr
from .icons import semantic_icon
from .theme import color
from .workers import Worker


class PreviewView(QWidget):
    error_occurred = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._session: Session | None = None
        self._offset = 0
        self._generation = 0
        self._workers: set[Worker] = set()
        self._find_results: list[QTreeWidgetItem] = []
        self._find_index = -1

        self.setObjectName("previewView")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.find_bar = QWidget(self)
        self.find_bar.setObjectName("previewFindBar")
        find_layout = QHBoxLayout(self.find_bar)
        find_layout.setContentsMargins(0, 0, 0, 0)
        self.find_edit = QLineEdit(self.find_bar)
        self.find_edit.setObjectName("previewFindEdit")
        self.find_edit.setPlaceholderText(tr("在预览中查找…", "Find in preview…"))
        self.find_edit.addAction(
            semantic_icon("search"), QLineEdit.ActionPosition.LeadingPosition
        )
        self.next_button = QPushButton(tr("下一个", "Next"), self.find_bar)
        self.next_button.setIcon(semantic_icon("next"))
        self.next_button.setCursor(Qt.CursorShape.PointingHandCursor)
        find_layout.addWidget(self.find_edit, 1)
        find_layout.addWidget(self.next_button)
        layout.addWidget(self.find_bar)
        self.find_bar.hide()

        self.placeholder = QLabel(
            tr("选择会话以预览对话", "Select a session to preview"), self
        )
        self.placeholder.setObjectName("mutedLabel")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.placeholder.setMinimumHeight(140)
        layout.addWidget(self.placeholder, 1)
        self.tree = QTreeWidget(self)
        self.tree.setObjectName("previewTree")
        self.tree.setAccessibleName(tr("对话消息预览", "Conversation preview"))
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setWordWrap(True)
        self.tree.setIndentation(16)
        self.tree.setHorizontalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.tree.setVerticalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.tree.hide()
        layout.addWidget(self.tree, 1)
        self.more_button = QPushButton(
            tr("加载更多（每页 200 条）", "Load more (200 per page)"), self
        )
        self.more_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_button.clicked.connect(self._load_page)
        self.more_button.hide()
        layout.addWidget(self.more_button)

        self.find_edit.textChanged.connect(self._find)
        self.find_edit.returnPressed.connect(self._find_next)
        self.next_button.clicked.connect(self._find_next)

    def clear(self) -> None:
        self._generation += 1
        for worker in list(self._workers):
            worker.cancel()
        self._session = None
        self._offset = 0
        self.tree.clear()
        self.tree.hide()
        self.more_button.hide()
        self.placeholder.setText(
            tr("选择会话以预览对话", "Select a session to preview")
        )
        self.placeholder.show()

    def load_session(self, session: Session) -> None:
        self.clear()
        self._session = session
        self.placeholder.setText(tr("正在读取预览…", "Loading preview…"))
        self._load_page()

    def _load_page(self) -> None:
        if self._session is None:
            return
        session = self._session
        generation = self._generation
        worker = Worker(read_messages, session.file_path, self._offset, 200)
        self._workers.add(worker)
        worker.signals.finished.connect(
            lambda page: self._page_loaded(session.session_id, generation, page)
        )
        worker.signals.error.connect(self._page_failed)
        worker.signals.finished.connect(lambda _result: self._discard_worker(worker))
        worker.signals.error.connect(lambda _error: self._discard_worker(worker))
        QThreadPool.globalInstance().start(worker)

    def _discard_worker(self, worker: Worker) -> None:
        self._workers.discard(worker)

    def _page_loaded(self, session_id: str, generation: int, page: MessagePage) -> None:
        if (
            generation != self._generation
            or self._session is None
            or self._session.session_id != session_id
        ):
            return
        self.placeholder.hide()
        self.tree.show()
        for message in page.messages:
            self._append_message(message)
        self._offset = page.next_offset
        self.more_button.setVisible(page.has_more)
        if not page.messages and self.tree.topLevelItemCount() == 0:
            self.tree.hide()
            self.placeholder.setText(
                tr("没有可预览的用户或助手消息", "No previewable messages")
            )
            self.placeholder.show()
        self._find(self.find_edit.text())

    def _page_failed(self, error: object) -> None:
        self.placeholder.setText(tr("预览读取失败：", "Preview failed: ") + str(error))
        if self.tree.topLevelItemCount() == 0:
            self.tree.hide()
            self.placeholder.show()
        self.error_occurred.emit(str(error))

    def _append_message(self, message: PreviewMessage) -> None:
        role = tr("用户", "User") if message.role == "user" else tr("助手", "Assistant")
        suffix = f" · {format_datetime(message.timestamp)}" if message.timestamp else ""
        if message.model:
            suffix += f" · {message.model}"
        if message.sidechain:
            suffix += tr(" · 子代理", " · Sidechain")
        text = "\n\n".join(message.texts).strip()
        if not text and message.image_count:
            text = tr("[图片消息]", "[Image message]")
        item = QTreeWidgetItem([f"{role}{suffix}\n{text}"])
        item.setData(0, Qt.ItemDataRole.UserRole, "message")
        is_user = message.role == "user"
        item.setIcon(
            0, semantic_icon("user" if is_user else "assistant", "primary")
        )
        item.setBackground(
            0, QColor(color("user_message" if is_user else "assistant_message"))
        )
        item.setForeground(0, QColor(color("message_text")))
        item.setToolTip(0, text)
        self.tree.addTopLevelItem(item)
        for tool in message.tools:
            tool_item = QTreeWidgetItem([tr("工具 · ", "Tool · ") + tool])
            tool_item.setIcon(0, semantic_icon("tool", "tool_text"))
            tool_item.setForeground(0, QColor(color("tool_text")))
            item.addChild(tool_item)
        if message.thinking:
            thinking_item = QTreeWidgetItem(
                [tr("思考内容（已折叠）", "Thinking (collapsed)")]
            )
            thinking_item.setIcon(0, semantic_icon("history"))
            thinking_item.setForeground(0, QColor(color("thinking_text")))
            thinking_content = QTreeWidgetItem(["\n".join(message.thinking)])
            thinking_content.setForeground(0, QColor(color("thinking_text")))
            thinking_item.addChild(thinking_content)
            item.addChild(thinking_item)
            thinking_item.setExpanded(False)
        item.setExpanded(True)

    def show_find(self) -> None:
        self.find_bar.show()
        self.find_edit.setFocus()
        self.find_edit.selectAll()

    def _find(self, text: str) -> None:
        self._find_results = []
        self._find_index = -1
        if not text:
            return
        folded = text.casefold()
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            if folded in item.text(0).casefold():
                self._find_results.append(item)
        if self._find_results:
            self._find_next()

    def _find_next(self) -> None:
        if not self._find_results:
            self._find(self.find_edit.text())
            if not self._find_results:
                return
            if self._find_index >= 0:
                return
        self._find_index = (self._find_index + 1) % len(self._find_results)
        item = self._find_results[self._find_index]
        self.tree.setCurrentItem(item)
        self.tree.scrollToItem(item)
