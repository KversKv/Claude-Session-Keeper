from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QPushButton


_LIGHT = {
    "window": "#F8FAFC",
    "surface": "#FFFFFF",
    "surface_alt": "#F1F5FD",
    "text": "#0F172A",
    "muted_text": "#475569",
    "disabled_text": "#94A3B8",
    "border": "#E4ECFC",
    "control_border": "#CBD5E1",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_pressed": "#1E40AF",
    "on_primary": "#FFFFFF",
    "primary_soft": "#EFF6FF",
    "accent": "#D97706",
    "accent_soft": "#FFFBEB",
    "accent_text": "#92400E",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
    "danger_soft": "#FEF2F2",
    "on_danger": "#FFFFFF",
    "success": "#047857",
    "success_soft": "#ECFDF5",
    "user_message": "#EFF6FF",
    "assistant_message": "#F1F5F9",
    "message_text": "#172033",
    "tool_text": "#92400E",
    "thinking_text": "#64748B",
    "scroll": "#CBD5E1",
    "scroll_hover": "#94A3B8",
}

_DARK = {
    "window": "#0B1120",
    "surface": "#111827",
    "surface_alt": "#182235",
    "text": "#E5EEFB",
    "muted_text": "#A9B4C6",
    "disabled_text": "#64748B",
    "border": "#2D3A4F",
    "control_border": "#475569",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_pressed": "#1E40AF",
    "on_primary": "#FFFFFF",
    "primary_soft": "#172554",
    "accent": "#F59E0B",
    "accent_soft": "#422006",
    "accent_text": "#FDE68A",
    "danger": "#F87171",
    "danger_hover": "#DC2626",
    "danger_soft": "#450A0A",
    "on_danger": "#FFFFFF",
    "success": "#34D399",
    "success_soft": "#022C22",
    "user_message": "#172554",
    "assistant_message": "#1E293B",
    "message_text": "#E5EEFB",
    "tool_text": "#FCD34D",
    "thinking_text": "#A9B4C6",
    "scroll": "#475569",
    "scroll_hover": "#64748B",
}

_colors = _LIGHT.copy()


def color(name: str) -> str:
    return _colors[name]


def style_dialog_button(button: QPushButton, role: str) -> None:
    c = _colors
    button.setProperty("role", role)
    if role == "primary":
        normal = (c["primary"], c["on_primary"], c["primary"])
        hover = (c["primary_hover"], c["on_primary"], c["primary_hover"])
        pressed = c["primary_pressed"]
    elif role == "danger":
        normal = (c["danger_soft"], c["danger"], c["danger"])
        hover = (c["danger_hover"], c["on_danger"], c["danger_hover"])
        pressed = c["danger_hover"]
    else:
        raise ValueError(f"未知按钮角色：{role}")
    button.setStyleSheet(
        f"""
        QPushButton {{
            background: {normal[0]};
            color: {normal[1]};
            border: 1px solid {normal[2]};
            border-radius: 6px;
            min-height: 32px;
            padding: 0px 12px;
        }}
        QPushButton:hover {{
            background: {hover[0]};
            color: {hover[1]};
            border-color: {hover[2]};
        }}
        QPushButton:pressed {{ background: {pressed}; }}
        QPushButton:disabled {{
            background: {c['surface_alt']};
            color: {c['disabled_text']};
            border-color: {c['border']};
        }}
        """
    )


def apply_theme(app: QApplication, mode: str) -> str:
    global _colors
    resolved = mode if mode in {"light", "dark"} else _system_theme(app)
    _colors = (_DARK if resolved == "dark" else _LIGHT).copy()
    app.setProperty("colorTheme", resolved)
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Inter", "Segoe UI", "Microsoft YaHei UI"])
    font.setPointSize(10)
    app.setFont(font)
    app.setPalette(_palette(_colors))
    app.setStyleSheet(_stylesheet(_colors))
    return resolved


def _system_theme(app: QApplication) -> str:
    scheme = app.styleHints().colorScheme()
    return "dark" if scheme == Qt.ColorScheme.Dark else "light"


def _palette(colors: dict[str, str]) -> QPalette:
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: "window",
        QPalette.ColorRole.WindowText: "text",
        QPalette.ColorRole.Base: "surface",
        QPalette.ColorRole.AlternateBase: "surface_alt",
        QPalette.ColorRole.Text: "text",
        QPalette.ColorRole.Button: "surface",
        QPalette.ColorRole.ButtonText: "text",
        QPalette.ColorRole.BrightText: "on_primary",
        QPalette.ColorRole.Highlight: "primary",
        QPalette.ColorRole.HighlightedText: "on_primary",
        QPalette.ColorRole.ToolTipBase: "surface_alt",
        QPalette.ColorRole.ToolTipText: "text",
        QPalette.ColorRole.PlaceholderText: "muted_text",
        QPalette.ColorRole.Link: "primary",
        QPalette.ColorRole.LinkVisited: "primary_hover",
        QPalette.ColorRole.Light: "surface",
        QPalette.ColorRole.Midlight: "surface_alt",
        QPalette.ColorRole.Mid: "control_border",
        QPalette.ColorRole.Dark: "border",
        QPalette.ColorRole.Shadow: "window",
    }
    for role, token in roles.items():
        palette.setColor(role, QColor(colors[token]))
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ):
        palette.setColor(
            QPalette.ColorGroup.Disabled, role, QColor(colors["disabled_text"])
        )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.Button,
        QColor(colors["surface_alt"]),
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.Base,
        QColor(colors["surface_alt"]),
    )
    return palette


def _stylesheet(c: dict[str, str]) -> str:
    return f"""
    QMainWindow, QDialog {{
        background: {c['window']};
        color: {c['text']};
    }}
    QWidget {{
        color: {c['text']};
    }}
    QLabel {{
        background: transparent;
    }}
    QLabel#brandTitle {{
        font-size: 20px;
        font-weight: 700;
    }}
    QLabel#brandSubtitle, QLabel#dialogSubtitle, QLabel#mutedLabel {{
        color: {c['muted_text']};
        font-size: 12px;
    }}
    QLabel#panelTitle, QLabel#sectionTitle {{
        color: {c['text']};
        font-size: 13px;
        font-weight: 600;
    }}
    QLabel#panelMeta {{
        color: {c['muted_text']};
        font-size: 11px;
    }}
    QLabel#dialogTitle {{
        font-size: 20px;
        font-weight: 700;
    }}
    QWidget#appHeader, QWidget#commandBar, QWidget#filterBar {{
        background: {c['surface']};
        border: 1px solid {c['border']};
        border-radius: 8px;
    }}
    QWidget#appHeader {{
        border: none;
        border-bottom: 1px solid {c['border']};
        border-radius: 0px;
    }}
    QLabel#noticeBar {{
        background: {c['accent_soft']};
        color: {c['accent_text']};
        border: 1px solid {c['accent']};
        border-radius: 6px;
        padding: 9px 12px;
    }}
    QWidget#workspacePanel {{
        background: {c['surface']};
        border: 1px solid {c['border']};
        border-radius: 8px;
    }}
    QPushButton, QToolButton {{
        background: {c['surface']};
        color: {c['text']};
        border: 1px solid {c['control_border']};
        border-radius: 6px;
        min-height: 32px;
        padding: 0px 12px;
        font-weight: 500;
    }}
    QPushButton:hover, QToolButton:hover {{
        background: {c['surface_alt']};
        border-color: {c['primary']};
    }}
    QPushButton:pressed, QToolButton:pressed {{
        background: {c['primary_soft']};
        border-color: {c['primary_pressed']};
    }}
    QPushButton:focus, QToolButton:focus {{
        border: 2px solid {c['primary']};
        padding: 0px 11px;
    }}
    QPushButton:disabled, QToolButton:disabled {{
        background: {c['surface_alt']};
        color: {c['disabled_text']};
        border-color: {c['border']};
    }}
    QPushButton[role="primary"], QToolButton[role="primary"] {{
        background: {c['primary']};
        color: {c['on_primary']};
        border-color: {c['primary']};
    }}
    QPushButton[role="primary"]:hover, QToolButton[role="primary"]:hover {{
        background: {c['primary_hover']};
        border-color: {c['primary_hover']};
    }}
    QPushButton[role="primary"]:pressed, QToolButton[role="primary"]:pressed {{
        background: {c['primary_pressed']};
    }}
    QPushButton[role="danger"], QToolButton[role="danger"] {{
        background: {c['danger_soft']};
        color: {c['danger']};
        border-color: {c['danger']};
    }}
    QPushButton[role="danger"]:hover, QToolButton[role="danger"]:hover {{
        background: {c['danger_hover']};
        color: {c['on_danger']};
        border-color: {c['danger_hover']};
    }}
    QToolButton[role="subtle"] {{
        background: transparent;
        border-color: transparent;
    }}
    QToolButton[role="subtle"]:hover {{
        background: {c['surface_alt']};
        border-color: {c['border']};
    }}
    QLineEdit, QComboBox, QSpinBox {{
        background: {c['surface']};
        color: {c['text']};
        border: 1px solid {c['control_border']};
        border-radius: 6px;
        min-height: 32px;
        padding: 0px 10px;
        selection-background-color: {c['primary']};
        selection-color: {c['on_primary']};
    }}
    QLineEdit:hover, QComboBox:hover, QSpinBox:hover {{
        border-color: {c['primary']};
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
        border: 2px solid {c['primary']};
        padding: 0px 9px;
    }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
        background: {c['surface_alt']};
        color: {c['disabled_text']};
        border-color: {c['border']};
    }}
    QLineEdit#searchEdit {{
        min-height: 34px;
        padding-left: 34px;
    }}
    QLineEdit#searchEdit:focus {{
        padding-left: 33px;
    }}
    QComboBox::drop-down {{
        border: none;
        width: 26px;
    }}
    QComboBox QAbstractItemView {{
        background: {c['surface']};
        color: {c['text']};
        border: 1px solid {c['control_border']};
        selection-background-color: {c['primary']};
        selection-color: {c['on_primary']};
        padding: 4px;
    }}
    QCheckBox {{
        spacing: 8px;
        min-height: 28px;
    }}
    QCheckBox:disabled {{
        color: {c['disabled_text']};
    }}
    QTreeWidget, QTreeView, QListWidget, QTableView, QTextBrowser {{
        background: {c['surface']};
        color: {c['text']};
        alternate-background-color: {c['surface_alt']};
        border: 1px solid {c['border']};
        border-radius: 6px;
        padding: 4px;
        selection-background-color: {c['primary']};
        selection-color: {c['on_primary']};
    }}
    QTableView {{
        gridline-color: {c['border']};
    }}
    QTreeView::item, QListWidget::item {{
        min-height: 28px;
        padding: 4px 6px;
        border: none;
    }}
    QTableView::item {{
        padding: 6px;
        border: none;
    }}
    QTreeView::item:hover, QListWidget::item:hover, QTableView::item:hover {{
        background: {c['primary_soft']};
    }}
    QTreeView::item:selected, QListWidget::item:selected, QTableView::item:selected {{
        background: {c['primary']};
        color: {c['on_primary']};
    }}
    QHeaderView::section {{
        background: {c['surface_alt']};
        color: {c['muted_text']};
        border: none;
        border-bottom: 1px solid {c['border']};
        padding: 8px;
        font-size: 11px;
        font-weight: 600;
    }}
    QTextBrowser#sessionDetails {{
        background: {c['surface_alt']};
        border: 1px solid {c['border']};
        padding: 10px;
    }}
    QSplitter::handle {{
        background: transparent;
        width: 6px;
    }}
    QSplitter::handle:hover {{
        background: {c['border']};
    }}
    QMenu {{
        background: {c['surface']};
        color: {c['text']};
        border: 1px solid {c['control_border']};
        border-radius: 6px;
        padding: 5px;
    }}
    QMenu::item {{
        padding: 7px 28px 7px 10px;
        border-radius: 4px;
    }}
    QMenu::item:selected {{
        background: {c['primary']};
        color: {c['on_primary']};
    }}
    QMenu::separator {{
        height: 1px;
        background: {c['border']};
        margin: 5px 8px;
    }}
    QStatusBar {{
        background: {c['surface']};
        color: {c['muted_text']};
        border-top: 1px solid {c['border']};
        padding: 2px 8px;
    }}
    QStatusBar::item {{
        border: none;
    }}
    QProgressBar {{
        background: {c['surface_alt']};
        color: {c['text']};
        border: 1px solid {c['border']};
        border-radius: 5px;
        min-height: 16px;
        text-align: center;
    }}
    QProgressBar::chunk {{
        background: {c['primary']};
        border-radius: 4px;
    }}
    QGroupBox {{
        background: {c['surface']};
        border: 1px solid {c['border']};
        border-radius: 8px;
        margin-top: 14px;
        padding: 14px 12px 12px 12px;
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 12px;
        padding: 0px 5px;
        color: {c['text']};
        background: {c['surface']};
    }}
    QToolTip {{
        background: {c['surface_alt']};
        color: {c['text']};
        border: 1px solid {c['control_border']};
        padding: 6px;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 10px;
        margin: 2px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 10px;
        margin: 2px;
    }}
    QScrollBar::handle {{
        background: {c['scroll']};
        border-radius: 4px;
        min-height: 28px;
        min-width: 28px;
    }}
    QScrollBar::handle:hover {{
        background: {c['scroll_hover']};
    }}
    QScrollBar::add-line, QScrollBar::sub-line {{
        background: none;
        border: none;
        width: 0px;
        height: 0px;
    }}
    QScrollBar::add-page, QScrollBar::sub-page {{
        background: none;
    }}
    QDialogButtonBox QPushButton {{
        min-width: 82px;
    }}
    """
