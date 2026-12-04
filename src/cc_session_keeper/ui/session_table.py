from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QItemSelectionModel,
    QModelIndex,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
from PySide6.QtGui import QAction, QColor, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QMenu, QTableView

from cc_session_keeper.core.models import Session

from .formatting import format_datetime, format_size
from .i18n import tr
from .icons import semantic_icon
from .theme import color

SORT_ROLE = int(Qt.ItemDataRole.UserRole) + 1
SESSION_ROLE = int(Qt.ItemDataRole.UserRole) + 2


class SessionTableModel(QAbstractTableModel):
    HEADERS = (
        ("状态", "Status"),
        ("标题", "Title"),
        ("最后活动", "Last activity"),
        ("创建时间", "Created"),
        ("消息", "Messages"),
        ("大小", "Size"),
        ("模型", "Models"),
        ("分支", "Branch"),
        ("Session ID", "Session ID"),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._sessions: list[Session] = []

    def set_sessions(self, sessions: list[Session]) -> None:
        self.beginResetModel()
        self._sessions = sessions
        self.endResetModel()

    def session_at(self, row: int) -> Session | None:
        return self._sessions[row] if 0 <= row < len(self._sessions) else None

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._sessions)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if (
            orientation == Qt.Orientation.Horizontal
            and role == Qt.ItemDataRole.DisplayRole
        ):
            names = self.HEADERS[section]
            return tr(names[0], names[1])
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        session = self._sessions[index.row()]
        column = index.column()
        if role == SESSION_ROLE:
            return session
        if role == Qt.ItemDataRole.ToolTipRole:
            if column == 1:
                return session.title
            if column == 0 and session.read_failed:
                return session.read_error
        if role == SORT_ROLE:
            if column in (2, 3):
                value = session.last_active if column == 2 else session.created_at
                return value.timestamp() if value else float("-inf")
            if column == 4:
                return session.user_messages + session.assistant_messages
            if column == 5:
                return session.size
            return self.data(index, Qt.ItemDataRole.DisplayRole)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in (4, 5):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole and column == 0:
            if session.read_failed:
                return QColor(color("danger"))
            if session.active:
                return QColor(color("success"))
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if column == 0:
            if session.read_failed:
                return tr("读取失败", "Failed")
            return tr("活跃", "Active") if session.active else ""
        if column == 1:
            return session.title
        if column == 2:
            return format_datetime(session.last_active)
        if column == 3:
            return format_datetime(session.created_at)
        if column == 4:
            total = session.user_messages + session.assistant_messages
            return str(total) if session.deep_scanned else f"≥{total}"
        if column == 5:
            return format_size(session.size)
        if column == 6:
            return ", ".join(sorted(session.models))
        if column == 7:
            return session.git_branch
        if column == 8:
            return session.session_id
        return None


class SessionFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.query = ""
        self.project_cwd: str | None = None
        self.minimum_time: datetime | None = None
        self.minimum_size = 0
        self.hide_empty = False
        self.fulltext_enabled = False
        self.fulltext_matches: set[str] | None = None
        self.setDynamicSortFilter(True)
        self.setSortRole(SORT_ROLE)

    def configure(
        self,
        *,
        query: str | None = None,
        project_cwd: str | None = None,
        minimum_time: datetime | None = None,
        minimum_size: int | None = None,
        hide_empty: bool | None = None,
        fulltext_enabled: bool | None = None,
        fulltext_matches: set[str] | None = None,
    ) -> None:
        if query is not None:
            self.query = query.casefold()
        self.project_cwd = project_cwd
        if minimum_time is not None:
            self.minimum_time = minimum_time
        if minimum_size is not None:
            self.minimum_size = minimum_size
        if hide_empty is not None:
            self.hide_empty = hide_empty
        if fulltext_enabled is not None:
            self.fulltext_enabled = fulltext_enabled
        if fulltext_matches is not None:
            self.fulltext_matches = fulltext_matches
        self.invalidate()

    def clear_time_filter(self) -> None:
        self.minimum_time = None
        self.invalidate()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        if not isinstance(model, SessionTableModel):
            return True
        session = model.session_at(source_row)
        if session is None:
            return False
        if (
            self.project_cwd is not None
            and (session.cwd or session.project_dir) != self.project_cwd
        ):
            return False
        if self.minimum_time and (
            session.last_active is None or session.last_active < self.minimum_time
        ):
            return False
        if session.size < self.minimum_size:
            return False
        if self.hide_empty and session.user_messages == 0:
            return False
        if self.query:
            haystack = " ".join(
                (session.title, session.first_message, session.session_id, session.cwd)
            ).casefold()
            basic_match = self.query in haystack
            full_match = (
                self.fulltext_enabled
                and self.fulltext_matches is not None
                and session.session_id in self.fulltext_matches
            )
            if not basic_match and not full_match:
                return False
        return True


class SessionTableView(QTableView):
    delete_requested = Signal()
    export_requested = Signal()
    open_location_requested = Signal()
    resume_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("sessionTable")
        self.setAccessibleName(tr("会话列表", "Session list"))
        self.model = SessionTableModel(self)
        self.proxy = SessionFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.setModel(self.proxy)
        self.setSortingEnabled(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.setShowGrid(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setHorizontalScrollMode(QTableView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QTableView.ScrollMode.ScrollPerPixel)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(36)
        self.verticalHeader().setMinimumSectionSize(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.setColumnHidden(8, True)
        self.setColumnWidth(0, 88)
        self.setColumnWidth(2, 150)
        self.setColumnWidth(3, 150)
        self.setColumnWidth(4, 65)
        self.setColumnWidth(5, 85)
        self._delete_action = QAction(tr("删除会话", "Delete sessions"), self)
        self._delete_action.setShortcut(QKeySequence.StandardKey.Delete)
        self._delete_action.setShortcutContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        self._delete_action.triggered.connect(self.delete_requested)
        self.addAction(self._delete_action)

    def set_sessions(self, sessions: list[Session]) -> None:
        selected_ids = {item.session_id for item in self.selected_sessions()}
        self.model.set_sessions(sessions)
        self.proxy.sort(2, Qt.SortOrder.DescendingOrder)
        if selected_ids:
            for row in range(self.proxy.rowCount()):
                index = self.proxy.index(row, 0)
                session = self.proxy.data(index, SESSION_ROLE)
                if session and session.session_id in selected_ids:
                    self.selectionModel().select(
                        index,
                        QItemSelectionModel.SelectionFlag.Select
                        | QItemSelectionModel.SelectionFlag.Rows,
                    )

    def selected_sessions(self) -> list[Session]:
        sessions: dict[str, Session] = {}
        for index in self.selectionModel().selectedRows(0):
            session = self.proxy.data(index, SESSION_ROLE)
            if session:
                sessions[session.session_id] = session
        return list(sessions.values())

    def current_session(self) -> Session | None:
        index = self.currentIndex()
        if not index.isValid():
            return None
        return self.proxy.data(self.proxy.index(index.row(), 0), SESSION_ROLE)

    def _context_menu(self, position) -> None:
        if not self.selected_sessions():
            return
        menu = QMenu(self)
        export_action = menu.addAction(
            semantic_icon("export"), tr("导出选中会话…", "Export selected…")
        )
        open_action = menu.addAction(
            semantic_icon("external"), tr("打开所在目录", "Open containing folder")
        )
        resume_action = menu.addAction(
            semantic_icon("terminal"), tr("复制恢复命令", "Copy resume command")
        )
        menu.addSeparator()
        delete_action = menu.addAction(
            semantic_icon("trash", "danger"), tr("移入回收站…", "Move to trash…")
        )
        chosen = menu.exec(self.viewport().mapToGlobal(position))
        if chosen == delete_action:
            self.delete_requested.emit()
        elif chosen == export_action:
            self.export_requested.emit()
        elif chosen == open_action:
            self.open_location_requested.emit()
        elif chosen == resume_action:
            self.resume_requested.emit()
