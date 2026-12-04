from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from cc_session_keeper.core.models import Project

from .formatting import format_size
from .i18n import tr


class ProjectTree(QTreeWidget):
    project_selected = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setHeaderLabel(tr("项目", "Projects"))
        self.setRootIsDecorated(False)
        self.setAlternatingRowColors(True)
        self.setMinimumWidth(190)
        self.currentItemChanged.connect(self._selection_changed)

    def set_projects(self, projects: list[Project]) -> None:
        selected = self.selected_project()
        self.blockSignals(True)
        self.clear()
        all_item = QTreeWidgetItem([tr("全部项目", "All projects")])
        all_item.setData(0, Qt.ItemDataRole.UserRole, None)
        self.addTopLevelItem(all_item)
        for project in projects:
            label = f"{project.display_name}  ({project.session_count}, {format_size(project.total_size)})"
            item = QTreeWidgetItem([label])
            item.setData(0, Qt.ItemDataRole.UserRole, project.cwd)
            item.setToolTip(0, project.cwd or project.display_name)
            self.addTopLevelItem(item)
            if selected is not None and project.cwd == selected:
                self.setCurrentItem(item)
        if self.currentItem() is None:
            self.setCurrentItem(all_item)
        self.blockSignals(False)
        self.project_selected.emit(self.selected_project())

    def selected_project(self) -> str | None:
        item = self.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else None

    def _selection_changed(self, current, _previous) -> None:
        self.project_selected.emit(
            current.data(0, Qt.ItemDataRole.UserRole) if current else None
        )
