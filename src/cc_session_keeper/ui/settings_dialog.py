from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QSpinBox,
    QVBoxLayout,
)

from cc_session_keeper.core.models import Profile
from cc_session_keeper.core.profiles import ProfileStore

from .i18n import tr
from .icons import semantic_icon
from .theme import style_dialog_button


class SettingsDialog(QDialog):
    def __init__(
        self, settings, store: ProfileStore, profile: Profile | None, parent=None
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.store = store
        self.profile = profile
        self.setWindowTitle(tr("设置", "Settings"))
        self.setObjectName("settingsDialog")
        self.resize(560, 680)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(14)
        title = QLabel(tr("偏好设置", "Preferences"), self)
        title.setObjectName("dialogTitle")
        subtitle = QLabel(
            tr("管理全局偏好与当前档案的独立覆盖。", "Manage global and per-profile preferences."),
            self,
        )
        subtitle.setObjectName("dialogSubtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        global_group = QGroupBox(tr("全局设置", "Global settings"), self)
        global_group.setObjectName("globalSettingsGroup")
        form = QFormLayout(global_group)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        self.language = QComboBox(self)
        self.language.addItem("简体中文", "zh")
        self.language.addItem("English", "en")
        self.language.setCurrentIndex(
            0 if settings.value("ui/language", "zh") == "zh" else 1
        )
        self.theme = QComboBox(self)
        for label, value in (
            (tr("跟随系统", "System"), "system"),
            (tr("浅色", "Light"), "light"),
            (tr("深色", "Dark"), "dark"),
        ):
            self.theme.addItem(label, value)
        current_theme = settings.value("ui/theme", "system")
        self.theme.setCurrentIndex(max(0, self.theme.findData(current_theme)))
        form.addRow(
            tr("界面语言（重启生效）", "Language (restart required)"), self.language
        )
        form.addRow(tr("主题（重启生效）", "Theme (restart required)"), self.theme)
        self.active_minutes = self._spin(
            1, 120, int(settings.value("scan/active_minutes", 5))
        )
        self.trash_days = self._spin(
            1, 365, int(settings.value("trash/retention_days", 30))
        )
        self.poll_interval = self._spin(
            0, 3600, int(settings.value("network/poll_interval", 60))
        )
        self.deep_scan = QCheckBox(
            tr(
                "列表显示后在后台补全消息统计",
                "Complete message statistics in background",
            ),
            self,
        )
        self.deep_scan.setChecked(self._bool(settings.value("scan/deep", False)))
        self.fulltext = QCheckBox(
            tr("搜索时扫描会话正文（较慢）", "Search message bodies (slower)"), self
        )
        self.fulltext.setChecked(self._bool(settings.value("search/fulltext", False)))
        form.addRow(
            tr("活跃保护（分钟）", "Active protection (minutes)"), self.active_minutes
        )
        form.addRow(tr("回收站保留（天）", "Trash retention (days)"), self.trash_days)
        form.addRow(
            tr("网络轮询间隔（秒，0 关闭）", "Network poll interval (seconds, 0 off)"),
            self.poll_interval,
        )
        form.addRow(self.deep_scan)
        form.addRow(self.fulltext)
        layout.addWidget(global_group)

        self.override_group = QGroupBox(
            tr("当前档案覆盖", "Override for current profile"), self
        )
        self.override_group.setObjectName("profileSettingsGroup")
        self.override_group.setCheckable(True)
        self.override_group.setChecked(bool(profile and profile.override_settings))
        self.override_group.setEnabled(profile is not None)
        profile_form = QFormLayout(self.override_group)
        profile_form.setHorizontalSpacing(16)
        profile_form.setVerticalSpacing(12)
        self.p_active = self._spin(1, 120, profile.active_minutes if profile else 5)
        self.p_trash = self._spin(
            1, 365, profile.trash_retention_days if profile else 30
        )
        self.p_poll = self._spin(0, 3600, profile.poll_interval if profile else 60)
        self.p_deep = QCheckBox(tr("启用深度扫描", "Enable deep scan"), self)
        self.p_deep.setChecked(bool(profile and profile.deep_scan))
        self.p_fulltext = QCheckBox(tr("启用全文搜索", "Enable full-text search"), self)
        self.p_fulltext.setChecked(bool(profile and profile.full_text_search))
        profile_form.addRow(
            tr("活跃保护（分钟）", "Active protection (minutes)"), self.p_active
        )
        profile_form.addRow(
            tr("回收站保留（天）", "Trash retention (days)"), self.p_trash
        )
        profile_form.addRow(
            tr("网络轮询（秒）", "Network polling (seconds)"), self.p_poll
        )
        profile_form.addRow(self.p_deep)
        profile_form.addRow(self.p_fulltext)
        layout.addWidget(self.override_group)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        save_button.setDefault(True)
        save_button.setObjectName("primaryAction")
        style_dialog_button(save_button, "primary")
        save_button.setText(tr("保存", "Save"))
        save_button.setIcon(semantic_icon("check", "on_primary"))
        cancel_button.setText(tr("取消", "Cancel"))
        cancel_button.setAutoDefault(False)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _bool(value) -> bool:
        return (
            str(value).lower() in {"1", "true", "yes", "on"}
            if not isinstance(value, bool)
            else value
        )

    @staticmethod
    def _spin(minimum: int, maximum: int, value: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        return spin

    def _save(self) -> None:
        self.settings.setValue("ui/language", self.language.currentData())
        self.settings.setValue("ui/theme", self.theme.currentData())
        self.settings.setValue("scan/active_minutes", self.active_minutes.value())
        self.settings.setValue("trash/retention_days", self.trash_days.value())
        self.settings.setValue("network/poll_interval", self.poll_interval.value())
        self.settings.setValue("scan/deep", self.deep_scan.isChecked())
        self.settings.setValue("search/fulltext", self.fulltext.isChecked())
        if self.profile:
            self.profile.override_settings = self.override_group.isChecked()
            self.profile.active_minutes = self.p_active.value()
            self.profile.trash_retention_days = self.p_trash.value()
            self.profile.poll_interval = self.p_poll.value()
            self.profile.deep_scan = self.p_deep.isChecked()
            self.profile.full_text_search = self.p_fulltext.isChecked()
            self.store.save(self.profile)
        self.settings.sync()
        self.accept()
